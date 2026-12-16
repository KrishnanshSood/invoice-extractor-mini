"""
End-to-end processing of one invoice PDF:

    PDF -> text (text layer, or OCR fallback) -> extractor
        -> date-order repair -> verifier -> quote grounding
        -> deterministic checks -> routing decision

Every result records which text path was taken, how long it took, how many
supporting quotes failed grounding, and whether the invoice would be
auto-approved or sent to a human at the given confidence threshold.
Failures are captured in the result (and routed to a human) instead of
aborting a batch.
"""

from __future__ import annotations

import time
from pathlib import Path

from pydantic import BaseModel

from src.checks import apply_checks, normalise_dates
from src.checks import arithmetic_problems as find_arithmetic_problems
from src.extractor import extract_invoice
from src.grounding import apply_grounding
from src.pdf_utils import extract_text
from src.schemas import VerifiedInvoice
from src.verifier import verify_invoice

DEFAULT_MODEL = "llama3.1"
DEFAULT_THRESHOLD = 0.9


class GroundingSummary(BaseModel):
    checked: int = 0
    failed: int = 0
    failed_fields: list[str] = []


class InvoiceResult(BaseModel):
    file: str
    model: str
    text_path: str | None = None
    elapsed_seconds: float
    threshold: float
    routed_to_human: bool
    overall_confidence: float
    grounding: GroundingSummary = GroundingSummary()
    date_corrections: list[str] = []
    checks_failed_fields: list[str] = []
    # Amounts on the document do not add up (possible error or tampering).
    arithmetic_problems: list[str] = []
    error: str | None = None
    result: VerifiedInvoice | None = None


def grounding_summary(verified: VerifiedInvoice) -> GroundingSummary:
    checked = [c for c in verified.confidences if c.grounded is not None]
    failed = [c.field_name for c in checked if c.grounded is False]
    return GroundingSummary(checked=len(checked), failed=len(failed), failed_fields=failed)


def process_invoice(
    pdf_path: str | Path,
    model: str = DEFAULT_MODEL,
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[InvoiceResult, str]:
    """Returns (result, source_text). Never raises for per-invoice failures."""
    start = time.perf_counter()
    source = ""
    text_path = None
    try:
        pdf_text = extract_text(str(pdf_path))
        source, text_path = pdf_text.text, pdf_text.path
        extracted = extract_invoice(source, model=model)
        extracted, date_notes = normalise_dates(extracted, source)
        verified = verify_invoice(extracted, source, model=model)
        verified = apply_grounding(verified, source)
        verified = apply_checks(verified, source)
    except Exception as exc:  # noqa: BLE001 - a batch must survive one bad file
        return (
            InvoiceResult(
                file=Path(pdf_path).name,
                model=model,
                text_path=text_path,
                elapsed_seconds=round(time.perf_counter() - start, 2),
                threshold=threshold,
                routed_to_human=True,
                overall_confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            ),
            source,
        )
    return (
        InvoiceResult(
            file=Path(pdf_path).name,
            model=model,
            text_path=text_path,
            elapsed_seconds=round(time.perf_counter() - start, 2),
            threshold=threshold,
            routed_to_human=verified.overall_confidence < threshold,
            overall_confidence=verified.overall_confidence,
            grounding=grounding_summary(verified),
            date_corrections=date_notes,
            checks_failed_fields=[c.field_name for c in verified.confidences if c.check_failures],
            arithmetic_problems=find_arithmetic_problems(verified.invoice),
            result=verified,
        ),
        source,
    )
