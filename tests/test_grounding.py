from datetime import date
from decimal import Decimal

from src.grounding import apply_grounding, normalise, quote_in_source
from src.schemas import ExtractedInvoice, FieldConfidence, VerifiedInvoice
from src.verifier import normalise_confidences

SOURCE = """ACME Supplies Ltd
Invoice #: INV-2024-0042
Date: 05/09/2024
Office chair      2   1,197.49   2,394.98
Subtotal          £2,394.98
TOTAL             £2,873.98"""


def test_normalise_strips_case_space_and_currency():
    assert normalise("  TOTAL   £2,873.98\n") == "total2,873.98"
    assert normalise("€ 1 234,56") == "1234,56"


def test_quote_found_despite_whitespace_case_and_symbol():
    assert quote_in_source("total 2,873.98", SOURCE)[0]
    assert quote_in_source("Invoice #:\nINV-2024-0042", SOURCE)[0]
    assert quote_in_source("Subtotal $2,394.98", SOURCE)[0]


def test_quote_not_found_or_empty():
    assert quote_in_source("2024-09-05", SOURCE) == (False, "quote not found in source text")
    assert quote_in_source("", SOURCE) == (False, "no supporting quote given")
    assert quote_in_source(None, SOURCE)[0] is False
    assert quote_in_source(" ¥ ", SOURCE)[0] is False  # symbol not printed


def _verified(confs):
    inv = ExtractedInvoice(
        vendor_name="ACME Supplies Ltd",
        invoice_number="INV-2024-0042",
        invoice_date=date(2024, 9, 5),
        line_items=[
            {
                "description": "Office chair",
                "quantity": 2,
                "unit_price": "1197.49",
                "total": "2394.98",
            }
        ],
        subtotal=Decimal("2394.98"),
        total=Decimal("2873.98"),
        currency="GBP",
    )
    confs = normalise_confidences(confs)
    return VerifiedInvoice(invoice=inv, confidences=confs, overall_confidence=0)


def test_apply_grounding_zeroes_fabricated_quote_and_keeps_good_one():
    v = _verified(
        [
            FieldConfidence(
                field_name="invoice_number",
                confidence=1.0,
                supporting_quote="Invoice #: INV-2024-0042",
                reason="exact",
            ),
            FieldConfidence(
                field_name="invoice_date",
                confidence=0.95,
                supporting_quote="Invoice date 2024-09-05",
                reason="exact",
            ),
            FieldConfidence(field_name="tax", confidence=0.9, supporting_quote="", reason="absent"),
        ]
    )
    g = apply_grounding(v, SOURCE)
    by = {c.field_name: c for c in g.confidences}
    assert by["invoice_number"].confidence == 1.0 and by["invoice_number"].grounded is True
    assert by["invoice_date"].confidence == 0.0 and by["invoice_date"].grounded is False
    assert by["invoice_date"].original_confidence == 0.95
    # tax is null in the extraction: not checked, confidence untouched
    assert by["tax"].grounded is None and by["tax"].confidence == 0.9
    # fields the verifier skipped are present with confidence 0
    assert by["vendor_name"].confidence == 0.0
    assert g.overall_confidence == 0.0


def test_normalise_confidences_orders_and_dedupes():
    out = normalise_confidences(
        [
            FieldConfidence(field_name="total", confidence=0.9, reason="a"),
            FieldConfidence(field_name="total", confidence=0.1, reason="dup"),
            FieldConfidence(field_name="bogus", confidence=1.0, reason="x"),
        ]
    )
    assert [c.field_name for c in out][-2:] == ["total", "currency"]
    assert len(out) == 10
    assert next(c for c in out if c.field_name == "total").confidence == 0.9


def test_multiline_quote_and_bare_symbol():
    assert quote_in_source("ACME Supplies Ltd\nOffice chair      2", SOURCE)[0]
    assert quote_in_source("£", SOURCE)[0]
    assert not quote_in_source("€", SOURCE)[0]
    assert not quote_in_source("ACME Supplies Ltd, Leeds", SOURCE)[0]
