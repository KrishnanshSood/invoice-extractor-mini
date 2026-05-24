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

Python 3.10+ · OpenAI API · Pydantic v2 · pdfplumber

## Quick start

```bash
git clone https://github.com/KrishnanshSood/invoice-extractor-mini
cd invoice-extractor-mini

python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export OPENAI_API_KEY=sk-...

python extract.py samples/invoice_1.pdf
python extract.py samples/invoice_1.pdf --output samples/outputs/invoice_1.json
```

## Example output

```json
{
  "invoice": {
    "vendor_name": "Acme Corp",
    "invoice_number": "INV-2024-0042",
    "invoice_date": "2024-03-15",
    "due_date": "2024-04-14",
    "line_items": [
      {
        "description": "Consulting services",
        "quantity": "10",
        "unit_price": "150.00",
        "total": "1500.00"
      }
    ],
    "subtotal": "1500.00",
    "tax": "150.00",
    "total": "1650.00",
    "currency": "USD"
  },
  "confidences": [
    {
      "field_name": "vendor_name",
      "confidence": 0.98,
      "supporting_quote": "Acme Corp\n123 Main St",
      "reason": "Vendor name appears verbatim in the document header."
    },
    {
      "field_name": "tax",
      "confidence": 0.65,
      "supporting_quote": "Tax: 150",
      "reason": "Amount is present but currency was inferred from subtotal context."
    }
  ],
  "overall_confidence": 0.65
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
