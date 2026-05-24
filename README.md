# invoice-extractor-mini

A small two-agent system that extracts structured data from invoice PDFs and verifies the extraction against the source text.

Built as a focused study in *trustworthy* LLM extraction — the kind of pipeline that would sit inside an accounts-payable automation system, where wrong values cost real money.

## Why two agents instead of one

Single-agent extraction has a quiet failure mode: the LLM returns a confident-looking JSON object that contains hallucinated values, and you have no way to know which fields to trust.

Splitting the work into two agents fixes this:

```
PDF ──► Extractor ──► ExtractedInvoice ──┐
                                         ├──► Verifier ──► VerifiedInvoice
                  Original PDF text ─────┘                  (per-field confidence)
```

- **Extractor** reads the PDF text and produces an `ExtractedInvoice` matching a strict Pydantic schema. Its only job is to extract.
- **Verifier** takes the extracted data *and* the original text, and grades each field on a 0–1 confidence scale. Crucially, it must return a supporting quote from the source for each non-zero confidence — this forces it to ground its assessment in evidence rather than hallucinate one.

Result: every field gets a confidence and a citation. In an AP automation context, you can auto-approve invoices where every field clears (say) 0.9, and route the rest to human review.

## Key design choices

- **Pydantic for schema validation.** The LLM's JSON output is validated against the schema before anything else touches it. Malformed output triggers one automatic retry with the validation error fed back in — a small piece of plumbing that separates "production-ish" from "demo."
- **`Decimal` for money.** Floats have rounding errors that compound; you cannot ship a finance tool using float for currency.
- **JSON schema in the prompt.** The model receives the actual Pydantic-generated JSON schema, not an English description of it. LLMs follow JSON schemas much more reliably than prose specs.
- **Min, not mean, for overall confidence.** One wrong field on an invoice means a wrong payment. The aggregate confidence is the *minimum* across fields, so a single bad value drags the whole invoice into the review queue.
- **Temperature 0.0** for both agents — this is extraction, not creative writing.
- **Verifier requires a quote from the source.** A confidence without an attached quote is fake. The quote can be checked against the source text (a substring check is a planned v2).

## Stack

Python 3.10+ · Ollama (Local LLM) API · Pydantic v2 · pdfplumber

## Quick start

```bash
git clone https://github.com/KrishnanshSood/invoice-extractor-mini
cd invoice-extractor-mini

python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python extract.py samples/invoice_1.pdf
python extract.py samples/invoice_1.pdf --output samples/output/invoice_1.json
```

## Example output

Real output from running on a demo invoice with `llama3.1:8b` via Ollama:
```json
{
  "invoice": {
    "vendor_name": "DEMO - Sliced Invoices",
    "vendor_address": null,
    "invoice_number": "INV-3337",
    "invoice_date": "2016-01-25",
    "due_date": "2016-01-31",
    "line_items": [
      {
        "description": "Web Design",
        "quantity": "1.00",
        "unit_price": "85.00",
        "total": "85.00"
      }
    ],
    "subtotal": "85.00",
    "tax": "8.50",
    "total": "93.50",
    "currency": "USD"
  },
  "confidences": [
    {
      "field_name": "vendor_name",
      "confidence": 1.0,
      "supporting_quote": "DEMO - Sliced Invoices Order Number 12345",
      "reason": "The extracted value exactly matches the source text."
    },
    {
      "field_name": "vendor_address",
      "confidence": 0.3,
      "supporting_quote": "",
      "reason": "No supporting evidence found in the source text for vendor address."
    },
    {
      "field_name": "invoice_number",
      "confidence": 1.0,
      "supporting_quote": "Invoice Number INV-3337",
      "reason": "The extracted value exactly matches the source text."
    },
    {
      "field_name": "invoice_date",
      "confidence": 0.8,
      "supporting_quote": "January 25, 2016",
      "reason": "The extracted value is close to the source text but has a different format."
    },
    {
      "field_name": "due_date",
      "confidence": 0.8,
      "supporting_quote": "January 31, 2016",
      "reason": "The extracted value is close to the source text but has a different format."
    },
    {
      "field_name": "subtotal",
      "confidence": 1.0,
      "supporting_quote": "Sub Total $85.00",
      "reason": "The extracted value exactly matches the source text."
    },
    {
      "field_name": "tax",
      "confidence": 1.0,
      "supporting_quote": "Tax $8.50",
      "reason": "The extracted value exactly matches the source text."
    },
    {
      "field_name": "total",
      "confidence": 1.0,
      "supporting_quote": "Total $93.50",
      "reason": "The extracted value exactly matches the source text."
    },
    {
      "field_name": "currency",
      "confidence": 0.3,
      "supporting_quote": "",
      "reason": "No supporting evidence found in the source text for currency."
    }
  ],
  "overall_confidence": 0.3
}
```

## Limitations (honest ones)

- **Text-based PDFs only.** Scanned image-PDFs would need an OCR fallback (Tesseract). Out of scope for v1.
- **Tested on a small sample** of public invoice PDFs. A real evaluation with a held-out set and accuracy numbers is on the roadmap below.
- **Quote-grounding isn't enforced yet** — the verifier is *asked* to return a substring quote, but we don't yet verify the quote is actually in the source. v2 will add a strict substring check that fails the verification if the quote is fabricated.
- **Single-currency assumption.** Multi-currency invoices (sub-totals in one currency, totals in another) will be parsed but the `currency` field collapses to one value.

## What's next

- Strict quote-grounding check (above)
- Eval set: 50 invoices with ground-truth JSON, measure per-field accuracy
- Adapter for batch processing (folder of PDFs → folder of JSONs)
- Optional OCR fallback via Tesseract for scanned invoices

## Author

[Krishnansh Sood](https://github.com/KrishnanshSood) · BITS Pilani · AI/ML
