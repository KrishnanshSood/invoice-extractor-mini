"""
Pydantic models for invoice extraction.

Why Pydantic and why these fields:

1. Pydantic gives us SCHEMA VALIDATION for free. When the LLM returns JSON,
   Pydantic enforces types (Decimal for money, date for dates), catches missing
   required fields, and rejects malformed output. This is the difference between
   a demo that fails silently and a system that fails LOUDLY where we can catch
   and retry.

2. Decimal (not float) for money. Floats have rounding errors that compound.
   You cannot ship a finance product using float for currency. This is the kind
   of detail that signals "I've thought about production" vs "I followed a tutorial."

3. Confidence is a separate concept from the value itself. The Extractor agent
   produces values; the Verifier agent produces confidences. Keeping them
   separated in the schema lets us reason about reliability per-field, which
   is what an AP automation system actually needs (e.g., "auto-approve invoices
   where every field has confidence > 0.9, route the rest for human review").

4. Optional fields where real invoices vary. Not every invoice has tax broken
   out, a due date, or a vendor address. Making these required would cause
   validation failures on perfectly valid invoices. Optional with None default
   is honest about messy real-world data.
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

# The fields the verifier scores and the evaluation compares. line_items is
# scored as a whole.
CANONICAL_FIELDS = [
    "vendor_name",
    "vendor_address",
    "invoice_number",
    "invoice_date",
    "due_date",
    "line_items",
    "subtotal",
    "tax",
    "total",
    "currency",
]

MISSING_ASSESSMENT_REASON = "verifier returned no assessment for this field"


class LineItem(BaseModel):
    """A single line on an invoice (one product/service)."""

    description: str
    quantity: Decimal
    unit_price: Decimal
    total: Decimal


class ExtractedInvoice(BaseModel):
    """
    Raw output from the Extractor agent. No confidences yet — those are added
    by the Verifier in a separate pass.
    """

    vendor_name: str
    vendor_address: str | None = None
    invoice_number: str
    invoice_date: date
    due_date: date | None = None
    line_items: list[LineItem]
    subtotal: Decimal
    tax: Decimal | None = None
    total: Decimal
    currency: str = "USD"


class FieldConfidence(BaseModel):
    """
    Confidence assessment for one field, produced by the Verifier.

    `supporting_quote` forces the LLM to ground its confidence in the actual
    source text. Without this, the LLM can just hallucinate confidences. With
    it, we can audit every confidence by checking whether the quote is real.
    """

    field_name: str
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_quote: str | None = None
    reason: str
    # Filled in by src.grounding after the verifier runs.
    grounded: bool | None = None
    grounding_note: str | None = None
    original_confidence: float | None = None
    # Filled in by src.checks: deterministic checks that failed for this field.
    check_failures: list[str] = []


class VerifiedInvoice(BaseModel):
    """
    Final output: extracted data plus per-field confidence.
    This is what gets returned to the caller / written to JSON.
    """

    invoice: ExtractedInvoice
    confidences: list[FieldConfidence]
    overall_confidence: float = Field(ge=0.0, le=1.0)

    def low_confidence_fields(self, threshold: float = 0.7) -> list[str]:
        """Convenience: which fields would need human review?"""
        return [c.field_name for c in self.confidences if c.confidence < threshold]
