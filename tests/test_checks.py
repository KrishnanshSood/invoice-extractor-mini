from datetime import date
from decimal import Decimal

from src.checks import (
    CHECK_CAP,
    absent_field_support,
    all_dates,
    apply_checks,
    day_first,
    in_customer_block,
    normalise_dates,
    run_checks,
    source_numbers,
)
from src.schemas import CANONICAL_FIELDS, ExtractedInvoice, FieldConfidence, VerifiedInvoice

SOURCE = """Lucas SARL
Invoice no : 2025/147
Issued   : 05/09/2025
Due   : 20/10/2025
Data migration   2   1 249,89   2 499,78
Laptop stand   10   1 161,00   11 610,00
Subtotal   14 109,78
TVA (10%)   1 410,98
Total EUR   15 520,76"""


def inv(**kw):
    base = dict(
        vendor_name="Lucas SARL",
        invoice_number="2025/147",
        invoice_date=date(2025, 9, 5),
        due_date=date(2025, 10, 20),
        line_items=[
            {
                "description": "Data migration",
                "quantity": 2,
                "unit_price": "1249.89",
                "total": "2499.78",
            },
            {
                "description": "Laptop stand",
                "quantity": 10,
                "unit_price": "1161.00",
                "total": "11610.00",
            },
        ],
        subtotal=Decimal("14109.78"),
        tax=Decimal("1410.98"),
        total=Decimal("15520.76"),
        currency="EUR",
    )
    base.update(kw)
    return ExtractedInvoice(**base)


def test_source_numbers_reads_space_and_comma_formats():
    nums = source_numbers(SOURCE)
    for v in ["1249.89", "2499.78", "14109.78", "15520.76", "2"]:
        assert Decimal(v) in nums
    assert Decimal("1234.56") in source_numbers("1,234.56 and 1.234,56 and CHF 1'234.56")
    assert Decimal("123456.78") in source_numbers("Rs. 1,23,456.78")


def test_clean_invoice_passes():
    assert run_checks(inv(), SOURCE) == {}


def test_mistyped_digit_is_caught():
    bad = inv(
        line_items=[
            {
                "description": "Data migration",
                "quantity": 2,
                "unit_price": "249.89",
                "total": "2499.78",
            },
            {
                "description": "Laptop stand",
                "quantity": 10,
                "unit_price": "1161.00",
                "total": "11610.00",
            },
        ]
    )
    problems = run_checks(bad, SOURCE)
    assert "line_items" in problems and "subtotal" not in problems


def test_total_mismatch_flags_amount_fields():
    problems = run_checks(inv(total=Decimal("15502.76")), SOURCE)
    assert {"subtotal", "tax", "total"} <= problems.keys()


def test_day_month_order():
    assert day_first(SOURCE, "EUR")
    assert not day_first("Date: 03/25/2024", "EUR")
    assert not day_first("Date: 03/04/2024", "USD")
    swapped, notes = normalise_dates(inv(invoice_date=date(2025, 5, 9)), SOURCE)
    assert swapped.invoice_date == date(2025, 9, 5) and notes
    assert "invoice_date" in run_checks(inv(invoice_date=date(2025, 5, 9)), SOURCE)


def test_textual_dates_found():
    src = SOURCE.replace("05/09/2025", "September 5, 2025").replace("20/10/2025", "20 Oct 2025")
    assert run_checks(inv(), src) == {}


def test_apply_checks_caps_confidence():
    confs = [
        FieldConfidence(field_name=f, confidence=1.0, supporting_quote="x", reason="r")
        for f in CANONICAL_FIELDS
    ]
    v = VerifiedInvoice(
        invoice=inv(total=Decimal("1.00")), confidences=confs, overall_confidence=1.0
    )
    out = apply_checks(v, SOURCE)
    by = {c.field_name: c for c in out.confidences}
    assert by["total"].confidence == CHECK_CAP and by["total"].check_failures
    assert by["total"].original_confidence == 1.0
    assert by["vendor_name"].confidence == 1.0
    assert out.overall_confidence == CHECK_CAP


def test_bad_line_does_not_blame_correct_subtotal():
    bad = inv(
        line_items=[
            {
                "description": "Data migration",
                "quantity": 2,
                "unit_price": "1249.89",
                "total": "2599.78",
            },
            {
                "description": "Laptop stand",
                "quantity": 10,
                "unit_price": "1161.00",
                "total": "11610.00",
            },
        ]
    )
    problems = run_checks(bad, SOURCE)
    assert "line_items" in problems and "subtotal" not in problems


def test_vendor_taken_from_customer_block_is_flagged():
    src = "Brown   Group   Invoice\nBILLED TO   INVOICE NUMBER\nEvans Ltd   RE-99770\n" + SOURCE
    assert "vendor_name" in run_checks(inv(vendor_name="Evans Ltd"), src)
    assert "vendor_name" not in run_checks(inv(vendor_name="Brown Group"), src)
    minimal = "To:   Rodriguez SAS\n44 rue Leger\nFrom: Lucas SARL\n76 rue de Vallet"
    assert not in_customer_block("Lucas SARL", minimal)
    assert in_customer_block("Rodriguez SAS", minimal)


def test_absent_field_support():
    no_tax_no_due = "Lucas SARL\nIssued : 05/09/2025\nSubtotal 14 109,78\nTotal 14 109,78"
    v = inv(tax=None, due_date=None, total=Decimal("14109.78"))
    support = absent_field_support(v, no_tax_no_due)
    assert set(support) == {"tax", "due_date"}
    assert absent_field_support(v, SOURCE) == {}  # TVA printed, second date printed
    assert all_dates("Due 20 Oct 2025 and March 3, 2024", True) == {
        date(2025, 10, 20),
        date(2024, 3, 3),
    }
