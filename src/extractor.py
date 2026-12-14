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

import ollama
from pydantic import ValidationError

from src.schemas import ExtractedInvoice

EXTRACTOR_SYSTEM_PROMPT = """You extract structured data from invoice documents.

You will be given the raw text of an invoice. Return a JSON object matching
the provided schema exactly. Do not add fields. Do not omit required fields.
Columns in the text are separated by three or more spaces; a single space can
be part of a number (for example "1 249,89" is one amount).

Field rules:
- vendor_name / vendor_address: the business that ISSUED the invoice (the
  seller), never the customer under "Bill to", "Billed to", "Invoiced to",
  "To", "Customer" or "Prepared for". vendor_address is the seller's full
  postal address with every line (street, town/city, postcode), joined with
  ", ". Phone numbers and e-mail addresses are not part of the address. If the
  seller's postal address is not printed, use null.
- invoice_number: only the invoice/document/bill number itself, exactly as
  printed. Do not include labels or neighbouring values such as a customer ID.
- invoice_date / due_date: ISO format YYYY-MM-DD. For numeric dates decide the
  day/month order from the document: a part greater than 12 must be the day;
  invoices in USD normally use month/day, most other countries day/month. Use
  the same order for every date in the document. due_date is null if no due
  date is printed (payment terms like "Net 30" alone are not a date).
- Money and quantities: plain numbers as strings with "." as the decimal
  point and no thousands separators or currency symbols ("1.234,56" and
  "1 234,56" both become "1234.56"; "1,234.56" becomes "1234.56"). Copy every
  digit exactly as printed; do not recompute or round.
- line_items: one entry per product/service line, in order. A description
  that wraps over several lines is ONE item; join its lines with a space.
  Never include subtotal, tax or total rows as items.
- subtotal: the amount before tax. tax: the total tax amount; if several tax
  lines are printed (e.g. CGST and SGST) add them up; null if no tax line is
  printed. total: the final amount payable.
- currency: ISO 4217 code. Infer it from symbols and codes on the document:
  "$" alone = USD, "A$" = AUD, "C$" = CAD, "£" = GBP, "€" = EUR, "Rs." or
  "₹" = INR, "CHF" = CHF. A printed code ("All amounts in AUD") wins.
- Never fabricate. If a required value is truly absent, give your best
  reading of the document.

Return ONLY a valid JSON object. No prose, no markdown, no explanations.
"""


def extract_invoice(
    pdf_text: str,
    model: str = "llama3.1",
    max_retries: int = 2,
) -> ExtractedInvoice:
    """
    Extract structured invoice data from PDF text.

    Raises:
        ValueError: if the LLM cannot produce valid output after retries.
    """
    schema_json = json.dumps(ExtractedInvoice.model_json_schema(), indent=2)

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

    last_error: str | None = None

    for _attempt in range(max_retries + 1):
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
            messages.append({"role": "assistant", "content": raw_output})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"That output failed validation:\n{last_error}\n\n"
                        f"Return a corrected JSON object matching the schema."
                    ),
                }
            )

    raise ValueError(f"Extractor failed after {max_retries + 1} attempts. Last error: {last_error}")
