"""
Quote grounding: is the verifier's supporting quote really in the source?

The verifier is asked to back every confidence with a verbatim quote. LLMs
sometimes "quote" text that is not there (a reformatted date, a paraphrase,
an invented line). A confidence backed by a fabricated quote is worthless, so
after the verifier runs we check each quote against the source text and set
the field's confidence to 0 when it cannot be found.

Matching is a normalised substring test. Both quote and source are:
  - Unicode NFKC-normalised and case-folded,
  - stripped of currency symbols ($ £ € ¥ ₹),
  - stripped of all whitespace (line breaks and column gaps in PDF text and
    OCR output rarely survive in a quote exactly).
A quote spanning several lines is also accepted when every one of its lines
is found on its own (the lines may not be adjacent in the extracted text). A
quote that is only a currency symbol is accepted if that symbol is printed.

Fields whose extracted value is null are not checked: there is nothing to
quote for an absent field. Fields the verifier did not assess at all already
have confidence 0 and are not counted as grounding failures.
"""

from __future__ import annotations

import re
import unicodedata

from src.schemas import MISSING_ASSESSMENT_REASON, FieldConfidence, VerifiedInvoice

_CURRENCY = re.compile(r"[$£€¥₹¢]")
_SPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _CURRENCY.sub("", text)
    return _SPACE.sub("", text)


def quote_in_source(quote: str | None, source: str) -> tuple[bool, str]:
    """(found, note)."""
    if quote is None or not quote.strip():
        return False, "no supporting quote given"
    q = normalise(quote)
    if not q:
        # A bare currency symbol is valid evidence for the currency field.
        if quote.strip() in source:
            return True, "currency symbol found in source"
        return False, "quote is only whitespace or currency symbols"
    src = normalise(source)
    if q in src:
        return True, "quote found in source"
    lines = [normalise(line) for line in quote.splitlines() if normalise(line)]
    if len(lines) > 1 and all(line in src for line in lines):
        return True, "each line of the quote found in source"
    return False, "quote not found in source text"


def _value_is_null(verified: VerifiedInvoice, field: str) -> bool:
    if field == "line_items":
        return not verified.invoice.line_items
    return getattr(verified.invoice, field, None) is None


def apply_grounding(verified: VerifiedInvoice, source: str) -> VerifiedInvoice:
    """Return a copy where ungrounded confidences are zeroed and annotated."""
    updated: list[FieldConfidence] = []
    for conf in verified.confidences:
        conf = conf.model_copy()
        if _value_is_null(verified, conf.field_name):
            conf.grounded = None
            conf.grounding_note = "not checked: extracted value is null"
        elif conf.reason == MISSING_ASSESSMENT_REASON:
            conf.grounded = None  # already confidence 0; not a quote failure
            conf.grounding_note = "not checked: verifier gave no assessment"
        else:
            found, note = quote_in_source(conf.supporting_quote, source)
            conf.grounded = found
            conf.grounding_note = note
            if not found:
                conf.original_confidence = conf.confidence
                conf.confidence = 0.0
        updated.append(conf)
    overall = min((c.confidence for c in updated), default=0.0)
    return verified.model_copy(update={"confidences": updated, "overall_confidence": overall})
