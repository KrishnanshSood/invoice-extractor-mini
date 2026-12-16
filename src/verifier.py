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
   isn't actually in the source text, the confidence is fake: and we can
   detect this with a substring check, implemented in src/grounding.py.

3. SEPARATE LLM CALL. Yes, two passes cost more compute. But:
   - The extractor doesn't see its own output as "ground truth": bias risk.
   - The verifier gets to focus only on supporting evidence.
   - We can swap models per agent without changing the architecture.

4. AGGREGATE CONFIDENCE = MIN, not MEAN. If even ONE field is wrong on an
   invoice, the whole invoice is wrong from a payment perspective. We use
   min() rather than mean() so a single low-confidence field drags the
   overall score down. Domain-specific choice: for, say, review summarization,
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

VERIFIER_SYSTEM_PROMPT = """You are a strict verifier for invoice data extraction.

Given the original invoice text and an extracted invoice, check every field
against the source and say how confident you are that the extracted value is
exactly right. A wrong value that you score highly causes a wrong payment, so
be sceptical: look for the value yourself and compare digit by digit.

For each field return:
- field_name
- confidence (0.0 to 1.0) that the extracted value is exactly correct
- supporting_quote: ONE line copied character-for-character from the source
  that shows the value (at most about 80 characters). Copy it; do not
  reformat dates or numbers, do not join several lines. Use "" only when the
  field is absent from the document.
- reason: one sentence

How to score:
- Value found in the source and matches exactly (after converting the date
  to ISO or the number to plain digits) -> 0.9 to 1.0.
- Plausible but you had to guess (ambiguous day/month order, unclear which
  party is the seller, text looks garbled by OCR) -> 0.4 to 0.7.
- Value differs from the source, or you cannot find it -> 0.0 to 0.3.
- Extracted value is null AND the document does not print that field: this
  is CORRECT, so give confidence 0.95 with an empty quote, e.g.
  {"field_name": "due_date", "confidence": 0.95, "supporting_quote": "",
   "reason": "No due date is printed on the invoice."}
- Extracted value is null but the document does print the field -> 0.0.

Field notes:
- vendor_name/vendor_address must belong to the seller, not the customer
  ("Bill to", "Invoiced to", "Customer"...). The address must include all of
  the seller's address lines; quote just one of those lines.
- currency: quote the line with the invoice total exactly as printed,
  including its currency symbol or code.
- line_items: quote the first item's line. Check that the number of items and
  every quantity, unit price and line total match the source.
- tax: if several tax lines are printed, the value should be their sum.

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
