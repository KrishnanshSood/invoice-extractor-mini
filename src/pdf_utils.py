"""
PDF text extraction with an OCR fallback.

Born-digital PDFs have a text layer and pdfplumber reads it directly. Scanned
PDFs are just images: pdfplumber returns nothing useful, so we render each page
with pypdfium2 and run Tesseract on it. Both paths return plain text, and the
rest of the pipeline (extractor, verifier, quote grounding) is identical.

The caller is told which path was taken, because accuracy on OCR text is
materially different and must be reported separately.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from typing import Literal

import pdfplumber
import pypdfium2 as pdfium
from PIL import ImageFilter

TextPath = Literal["text_layer", "ocr"]

# A text layer with fewer alphanumeric characters than this is treated as
# unusable (blank, or a scanned page with a stray header). Real invoices have
# hundreds of characters.
MIN_USABLE_CHARS = 40
OCR_DPI = 300
OCR_CONFIG = "--psm 6 -c preserve_interword_spaces=1"

_WINDOWS_DEFAULT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


@dataclass
class PdfText:
    text: str
    path: TextPath
    text_layer_chars: int


_GAP = re.compile(r" {2,}")


def compact_layout(text: str) -> str:
    """Keep column structure but not the padding.

    pdfplumber's layout mode pads text with spaces to mimic positions. We
    keep a visible column gap (3 spaces) wherever there were 2 or more
    spaces, and drop blank lines and indentation. Single spaces survive, so
    "1 249,89" (a French-formatted number) stays distinguishable from two
    adjacent columns "1   249,89".
    """
    lines = (_GAP.sub("   ", line.strip()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def extract_text_layer(pdf_path: str) -> str:
    """All text from the PDF's text layer, pages separated by a blank line.

    Uses pdfplumber's layout mode: without it, table columns collapse into
    single spaces and numbers in adjacent columns run together.
    """
    chunks: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text(layout=True)
            if page_text and page_text.strip():
                chunks.append(compact_layout(page_text))
    return "\n\n".join(chunks)


def _tesseract_cmd() -> str:
    cmd = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not cmd and os.path.exists(_WINDOWS_DEFAULT):
        cmd = _WINDOWS_DEFAULT
    if not cmd:
        raise RuntimeError(
            "Tesseract is not installed or not on PATH. Install it "
            "(https://github.com/tesseract-ocr/tesseract) or set TESSERACT_CMD."
        )
    return cmd


def ocr_pdf(pdf_path: str, dpi: int = OCR_DPI) -> str:
    """Render every page and OCR it with Tesseract."""
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd()
    chunks: list[str] = []
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        for page in pdf:
            image = page.render(scale=dpi / 72).to_pil().convert("L")
            # A median filter removes scanner speckle before OCR. Chosen on the
            # dev scans: word recall 0.90 (no filter) -> 0.99 (median 5, psm 6).
            image = image.filter(ImageFilter.MedianFilter(5))
            text = pytesseract.image_to_string(image, config=OCR_CONFIG)
            chunks.append(compact_layout(text))
    finally:
        pdf.close()
    return "\n\n".join(c for c in chunks if c)


def usable_chars(text: str) -> int:
    return sum(ch.isalnum() for ch in text)


def extract_text(pdf_path: str) -> PdfText:
    """Text layer if it is usable, otherwise OCR."""
    layer = extract_text_layer(pdf_path)
    n = usable_chars(layer)
    if n >= MIN_USABLE_CHARS:
        return PdfText(text=layer, path="text_layer", text_layer_chars=n)
    return PdfText(text=ocr_pdf(pdf_path), path="ocr", text_layer_chars=n)


def extract_text_from_pdf(pdf_path: str) -> str:
    """Backwards-compatible helper: just the text."""
    return extract_text(pdf_path).text
