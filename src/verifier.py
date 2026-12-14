"""
Verifier agent (Ollama version).

Responsibility: Given an ExtractedInvoice AND the original PDF text, produce
a per-field confidence score grounded in supporting quotes from the source.

Design choices to defend in an interview:

1. THE VERIFIER IS THE WHOLE POINT. An extractor alone is just an LLM with
   extra steps. The verifier is what makes the system trustworthy enough to
   act on. In an AP automation context, you'd auto-approve high-confidence
   invoices and route low-confidence ones to a human. Without the verifier,
   every invoice has to be reviewed by a human, defeating the purpose.

2. GROUNDING VIA QUOTES. The verifier doesn't just score each field; it must
   return the exact supporting quote from the source text. This forces the
   LLM to find evidence rather than hallucinate a confidence. If the quote
   isn't actually in the source text, the confidence is fake — and we can
   detect this with a substring check (TODO in v2).

3. SEPARATE LLM CALL. Yes, two passes cost more compute. But:
   - The extractor doesn't see its own output as "ground truth" — bias risk.
   - The verifier gets to focus only on supporting evidence.
   - We can swap models per agent without changing the architecture.

4. AGGREGATE CONFIDENCE = MIN, not MEAN. If even ONE field is wrong on an
   invoice, the whole invoice is wrong from a payment perspective. We use
   min() rather than mean() so a single low-confidence field drags the
   overall score down. Domain-specific choice — for, say, review summarization,
   mean would be correct.

NOTE: Make sure Ollama is running locally:
    ollama serve
    ollama pull llama3
"""

import json

import ollama
from pydantic import ValidationError

from src.schemas import (
    CANONICAL_FIELDS,
    MISSING_ASSESSMENT_REASON,
    ExtractedInvoice,
    FieldConfidence,
    VerifiedInvoice,
)

VERIFIER_SYSTEM_PROMPT = """You are a verifier for invoice data extraction.

Given an extracted invoice and the original invoice text, you assess whether
each extracted field is correct by finding supporting evidence in the source.

For each field, return:
- field_name: the name of the field being verified
- confidence (0.0 to 1.0): how confident you are that the extracted value is correct
- supporting_quote: the exact text from the source that supports the value
  (use empty string if you cannot find supporting text)
- reason: one sentence explaining your confidence

Rules:
- If the extracted value EXACTLY matches what's in the source → confidence 0.9-1.0
- If the value is close but slightly off (e.g., formatting) → 0.6-0.8
- If you cannot find ANY supporting evidence → 0.0-0.3
- Never give 1.0 unless you found an exact quote
- supporting_quote must be a verbatim substring of the source text

Return ONLY a valid JSON object with a "confidences" array.
"""


def normalise_confidences(confidences: list[FieldConfidence]) -> list[FieldConfidence]:
    """One assessment per canonical field, in canonical order.

    A field the verifier did not assess gets confidence 0: silence is not
    evidence. Duplicates keep the first assessment; unknown names are dropped.
    """
    by_name: dict[str, FieldConfidence] = {}
    for c in confidences:
        by_name.setdefault(c.field_name, c)
    return [
        by_name.get(name)
        or FieldConfidence(
            field_name=name,
            confidence=0.0,
            supporting_quote=None,
            reason=MISSING_ASSESSMENT_REASON,
        )
        for name in CANONICAL_FIELDS
    ]


def verify_invoice(
    extracted: ExtractedInvoice,
    pdf_text: str,
    model: str = "llama3.1",
) -> VerifiedInvoice:
    """
    Score each field in the extracted invoice for confidence,
    grounded in the source text.
    """
    extracted_json = extracted.model_dump_json(indent=2)

    user_message = (
        f"Source invoice text:\n```\n{pdf_text}\n```\n\n"
        f"Extracted data:\n```json\n{extracted_json}\n```\n\n"
        f"For each top-level field (vendor_name, vendor_address, invoice_number, "
        f"invoice_date, due_date, subtotal, tax, total, currency, and line_items "
        f"as a whole), return a confidence assessment.\n\n"
        f'Format: {{"confidences": [{{"field_name": "...", "confidence": 0.0-1.0, '
        f'"supporting_quote": "...", "reason": "..."}}]}}'
    )

    response = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": VERIFIER_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        format="json",
        options={"temperature": 0.0},
    )

    raw = response["message"]["content"]
    data = json.loads(raw)

    parsed: list[FieldConfidence] = []
    for item in data.get("confidences", []) if isinstance(data, dict) else []:
        try:
            parsed.append(FieldConfidence.model_validate(item))
        except ValidationError:
            continue  # malformed assessment -> treated as missing (confidence 0)
    confidences = normalise_confidences(parsed)

    # See design note #4: min, not mean. One bad field = bad invoice.
    overall = min((c.confidence for c in confidences), default=0.0)

    return VerifiedInvoice(
        invoice=extracted,
        confidences=confidences,
        overall_confidence=overall,
    )
