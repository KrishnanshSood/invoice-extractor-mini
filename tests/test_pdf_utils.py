import shutil
from pathlib import Path

import pytest

from src import pdf_utils

DATA = Path(__file__).resolve().parent.parent / "data" / "dev"


def test_text_pdf_uses_text_layer():
    out = pdf_utils.extract_text(str(DATA / "dev_002.pdf"))
    assert out.path == "text_layer"
    assert out.text_layer_chars >= pdf_utils.MIN_USABLE_CHARS


def test_scanned_pdf_falls_back_to_ocr(monkeypatch):
    calls = []
    monkeypatch.setattr(pdf_utils, "ocr_pdf", lambda p: calls.append(p) or "OCR TEXT")
    out = pdf_utils.extract_text(str(DATA / "dev_001.pdf"))  # scanned
    assert out.path == "ocr" and out.text == "OCR TEXT" and calls
    assert out.text_layer_chars == 0


@pytest.mark.skipif(
    not (shutil.which("tesseract") or Path(pdf_utils._WINDOWS_DEFAULT).exists()),
    reason="tesseract not installed",
)
def test_real_ocr_reads_invoice_number():
    text = pdf_utils.ocr_pdf(str(DATA / "dev_001.pdf"))
    assert "INV-38817" in text
