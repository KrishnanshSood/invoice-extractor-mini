"""
Extractor agent (Ollama version).

Responsibility: Read PDF text, output a validated ExtractedInvoice object.

Design choices to defend in an interview:

1. SINGLE-RESPONSIBILITY. This agent ONLY extracts. It does not verify, score,
   or flag. Verification is a separate agent because:
   (a) Extraction and verification are two different reasoning tasks. Asking
       one LLM call to do both produces worse results on each.
   (b) Separating them gives us two independent failure modes. If a value is
       wrong we know it's an extraction failure; if the confidence is wrong
       we know it's a verification failure. Debuggability matters.

2. RETRY-ON-VALIDATION-FAILURE. The LLM occasionally returns malformed JSON
   or invalid types. Local Llama 3 fails this way more often than gpt-4o-mini,
   so this retry loop matters MORE in the Ollama version, not less. Instead of
   crashing, we feed the error back to the LLM and ask it to fix the output.

3. PROMPT INCLUDES THE SCHEMA. Instead of writing "return JSON with these
   fields..." in English, we send the LLM the actual Pydantic JSON schema.
   LLMs follow JSON schemas more reliably than English descriptions.

4. OLLAMA'S `format="json"` MODE. Ollama supports a JSON-output mode similar
   to OpenAI's `response_format={"type": "json_object"}`. It forces the model
   to produce parseable JSON. This is essential — without it, Llama 3 frequently
   wraps JSON in markdown fences (```json ... ```) and breaks parsing.

5. LOW TEMPERATURE (0.0). For structured extraction we want deterministic
   output, not creative output.

NOTE: Make sure Ollama is running locally before running this:
    ollama serve
    ollama pull llama3
"""

import json
from typing import Optional

import ollama
from pydantic import ValidationError

from src.schemas import ExtractedInvoice


EXTRACTOR_SYSTEM_PROMPT = """You extract structured data from invoice documents.

You will be given the raw text of an invoice. Return a JSON object matching
the provided schema exactly. Do not add fields. Do not omit required fields.

Rules:
- If a field is not present in the invoice, omit it (for optional fields) or
  return your best inference (for required fields). Never fabricate.
- Money values: numbers only as strings (e.g. "1500.00"), no currency symbols.
- Dates: ISO format (YYYY-MM-DD).
- Line items: extract every line, even if some look like subtotals or fees.

Return ONLY a valid JSON object. No prose, no markdown, no explanations.
"""


def extract_invoice(
    pdf_text: str,
    model: str = "llama3",
    max_retries: int = 2,
) -> ExtractedInvoice:
    """
    Extract structured invoice data from PDF text.

    Raises:
        ValueError: if the LLM cannot produce valid output after retries.
    """
    schema_json = json.dumps(
        ExtractedInvoice.model_json_schema(), indent=2
    )

    messages = [
        {"role": "system", "content": EXTRACTOR_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Schema:\n```json\n{schema_json}\n```\n\n"
                f"Invoice text:\n```\n{pdf_text}\n```\n\n"
                f"Return the JSON object."
            ),
        },
    ]

    last_error: Optional[str] = None

    for attempt in range(max_retries + 1):
        response = ollama.chat(
            model=model,
            messages=messages,
            format="json",
            options={"temperature": 0.0},
        )
        raw_output = response["message"]["content"]

        try:
            data = json.loads(raw_output)
            return ExtractedInvoice.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as e:
            last_error = str(e)
            # Feed the error back so the LLM can self-correct on retry.
            messages.append(
                {"role": "assistant", "content": raw_output}
            )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"That output failed validation:\n{last_error}\n\n"
                        f"Return a corrected JSON object matching the schema."
                    ),
                }
            )

    raise ValueError(
        f"Extractor failed after {max_retries + 1} attempts. "
        f"Last error: {last_error}"
    )