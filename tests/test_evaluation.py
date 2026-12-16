from datetime import date
from decimal import Decimal

from src.evaluation import (
    aggregate,
    compare_field,
    match_line_items,
    missed_errors,
    score_invoice,
    score_line_items,
    wilson,
)
from src.schemas import CANONICAL_FIELDS, ExtractedInvoice, LineItem


def item(desc, q, p, t):
    return LineItem(description=desc, quantity=Decimal(q), unit_price=Decimal(p), total=Decimal(t))


TRUTH = ExtractedInvoice(
    vendor_name="Gimenez Pelletier S.A.R.L.",
    vendor_address="439, avenue Marine Lecomte, 42548 Sainte Léon-les-Bains",
    invoice_number="#10234",
    invoice_date=date(2024, 9, 5),
    due_date=None,
    line_items=[
        item("Office chair", "5", "1112.00", "5560.00"),
        item("UX design workshop", "24", "1787.96", "42911.04"),
    ],
    subtotal=Decimal("48471.04"),
    tax=None,
    total=Decimal("48471.04"),
    currency="EUR",
)


def test_line_items_matched_by_description_not_position():
    pred = [
        item("UX Design Workshop", "24", "1787.96", "42911.04"),
        item("office chair", "5.00", "1112", "5560"),
    ]
    assert sorted((i, j) for i, j, _ in match_line_items(pred, TRUTH.line_items)) == [
        (0, 1),
        (1, 0),
    ]
    assert score_line_items(pred, TRUTH.line_items).correct


def test_line_items_wrong_amount_or_count():
    pred = [item("Office chair", "5", "1112.00", "5560.00")]
    s = score_line_items(pred, TRUTH.line_items)
    assert not s.correct and "1 items extracted, 2 expected" in s.detail
    pred = [
        item("Office chair", "5", "1112.00", "5560.00"),
        item("UX design workshop", "24", "1787.96", "42911.40"),
    ]
    assert not score_line_items(pred, TRUTH.line_items).correct


def test_field_normalisation():
    pred = TRUTH.model_copy(
        update={
            "vendor_name": "  GIMENEZ PELLETIER S.A.R.L ",
            "vendor_address": "439 avenue Marine Lecomte\n42548 Sainte Léon-les-Bains",
            "invoice_number": "10234",
            "tax": Decimal("0.00"),
            "currency": "eur",
            "total": Decimal("48471.0400"),
        }
    )
    for name in CANONICAL_FIELDS:
        ok, detail = compare_field(name, pred, TRUTH)
        assert ok, (name, detail)
    wrong = TRUTH.model_copy(update={"due_date": date(2024, 9, 5), "currency": "USD"})
    assert not compare_field("due_date", wrong, TRUTH)[0]
    assert not compare_field("currency", wrong, TRUTH)[0]


def _output(pred: ExtractedInvoice, confs: dict[str, float]):
    return {
        "text_path": "text_layer",
        "elapsed_seconds": 2.0,
        "error": None,
        "grounding": {"checked": 8, "failed": 0, "failed_fields": []},
        "result": {
            "invoice": pred.model_dump(mode="json"),
            "confidences": [
                {
                    "field_name": f,
                    "confidence": confs.get(f, 1.0),
                    "supporting_quote": "q",
                    "reason": "r",
                }
                for f in CANONICAL_FIELDS
            ],
            "overall_confidence": min(confs.values(), default=1.0),
        },
    }


def test_aggregate_precision_coverage_and_missed():
    good = score_invoice("a", "text", _output(TRUTH, {}), TRUTH)
    wrong_total = TRUTH.model_copy(update={"total": Decimal("1.00")})
    missed = score_invoice("b", "text", _output(wrong_total, {"total": 0.95}), TRUTH)
    caught = score_invoice("c", "scanned", _output(wrong_total, {"total": 0.2}), TRUTH)
    failed = score_invoice("d", "scanned", {"error": "boom", "result": None}, TRUTH)
    m = aggregate([good, missed, caught, failed])
    t9 = m["thresholds"]["0.9"]
    assert t9["auto_approved"] == 2 and t9["sent_to_human"] == 2
    assert t9["precision"]["k"] == 1 and t9["precision"]["n"] == 2
    assert t9["errors_missed"] == 1
    assert t9["errors_caught"] == 1 + len(CANONICAL_FIELDS)  # failed invoice: all fields wrong
    assert m["invoice_accuracy"]["k"] == 1
    assert m["per_field_accuracy"]["total"]["k"] == 1
    rows = missed_errors([good, missed, caught], 0.7)
    assert [(r["id"], r["field"]) for r in rows] == [("b", "total")]
    assert rows[0]["invoice_auto_approved"]


def test_wilson_interval():
    lo, hi = wilson(28, 30)
    assert 0.77 < lo < 0.80 and 0.97 < hi < 0.99
    assert wilson(0, 0) is None


def test_tampering_and_strict_grounding_metrics():
    out = _output(TRUTH, {})
    out["arithmetic_problems"] = ["subtotal 1 + tax 0 != total 2"]
    flagged = score_invoice(
        "t", "text", out, TRUTH, tamper_type="subtotal_tax_total", source="no quotes here"
    )
    clean = score_invoice("c", "text", _output(TRUTH, {}), TRUTH, source="q q")
    m = aggregate([flagged, clean])
    assert m["tampering"]["n_tampered"] == 1
    assert m["tampering"]["flagged_by_arithmetic_check"]["k"] == 1
    assert m["tampering"]["clean_invoices_flagged"]["k"] == 0
    assert m["tampering"]["sent_to_human"]["0.9"]["k"] == 0  # all confidences 1.0
    # quotes "q" are exact substrings of the clean source but not the other one
    strict = m["grounding"]["strict_exact_substring"]
    assert strict["quotes_not_found"] == 0  # grounded flag absent in _output -> not checked
