"""Sanity checks on the generated data: ground truth is internally consistent
and every text-layer PDF actually shows its invoice number."""

import csv
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pdfplumber
import pytest

from src.schemas import ExtractedInvoice

DATA = Path(__file__).resolve().parent.parent / "data"
SPLITS = ["dev", "test"]


def rows(split):
    with open(DATA / split / "manifest.csv", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.mark.parametrize("split", SPLITS)
def test_split_size_and_templates(split):
    manifest = rows(split)
    assert len(manifest) == 33
    assert sum(r["kind"] == "scanned" for r in manifest) == 11
    assert sum(r["tampered"] == "True" for r in manifest) == 3


def test_templates_are_disjoint():
    dev = {r["template"] for r in rows("dev")}
    test = {r["template"] for r in rows("test")}
    assert dev and test and not dev & test


@pytest.mark.parametrize("split", SPLITS)
def test_truth_arithmetic(split):
    """Clean invoices add up; tampered ones break exactly the planted check."""
    for r in rows(split):
        truth = ExtractedInvoice.model_validate_json(
            (DATA / split / f"{r['id']}.truth.json").read_text(encoding="utf-8")
        )
        for item in truth.line_items:
            assert (item.quantity * item.unit_price).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            ) == item.total
        items_ok = sum(i.total for i in truth.line_items) == truth.subtotal
        total_ok = truth.subtotal + (truth.tax or 0) == truth.total
        kind = r["tamper_type"]
        assert items_ok == (kind != "items_vs_subtotal"), r["id"]
        assert total_ok == (kind != "subtotal_tax_total"), r["id"]


@pytest.mark.parametrize("split", SPLITS)
def test_text_pdfs_show_invoice_number(split):
    for r in rows(split):
        if r["kind"] != "text":
            continue
        truth = ExtractedInvoice.model_validate_json(
            (DATA / split / f"{r['id']}.truth.json").read_text(encoding="utf-8")
        )
        with pdfplumber.open(DATA / split / f"{r['id']}.pdf") as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert truth.invoice_number in text, r["id"]
