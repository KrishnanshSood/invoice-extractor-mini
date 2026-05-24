"""
PDF text extraction.

Why pdfplumber instead of PyPDF2 or pdf2image+OCR:

- PyPDF2 mangles layout-heavy documents (and invoices are very layout-heavy).
- pdf2image + Tesseract OCR is slow and only needed for scanned/image PDFs.
- pdfplumber preserves position information and handles most "born-digital"
  invoices well, which covers ~80% of real invoices businesses send.

The OCR fallback is a TODO we mention in the README as a known limitation,
not a feature we're shipping today. Being honest about scope > pretending we
cover every edge case.
"""

import pdfplumber


def extract_text_from_pdf(pdf_path: str) -> str:
    """
    Extract all text from a PDF as a single string.

    We concatenate pages with double newlines to preserve page boundaries.
    The LLM can use page-break cues to understand document structure
    (e.g., "vendor info usually on page 1, line items can span pages").
    """
    text_chunks: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text_chunks.append(page_text)
    return "\n\n".join(text_chunks)
