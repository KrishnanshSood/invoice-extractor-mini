# invoice-extractor-mini

A local, two-agent invoice extractor (an LLM extractor plus an LLM verifier, with deterministic checks behind them). For each field it returns a confidence and a quote from the source, then decides whether the invoice can be auto-approved or should go to a person.

This README reports what happened when the pipeline ran once on a held-out test set of 33 synthetic invoices. All the data is synthetic, and the same person wrote the generator, the pipeline and the test layouts (see [Limitations](#limitations)). Every number here is copied from [runs/test/report.md](runs/test/report.md) or [runs/dev/report.md](runs/dev/report.md), and `python reproduce.py` regenerates both reports.

## Results on the held-out test set

**Routing.** Of 33 test invoices, 9 were auto-approved and 8 of those 9 had every field correct. The other 24 were sent to a person.

**Tampering.** The test set includes 3 tampered invoices whose printed amounts do not add up. The arithmetic check flagged 3 of 3, and all 3 were sent to a person. The check also flagged 11 clean invoices. In each of those 11, at least one amount had been extracted wrongly, so every one of those flags caught a real extraction error. There were no false arithmetic alarms on invoices whose amounts were extracted correctly.

**Accuracy.** Invoice-level accuracy (every field correct) was 42% (14 of 33), and field-level accuracy was 88% (292 of 330). Scanned invoices did worse than text PDFs.

| Test set, threshold 0.9 | All (33) | Text PDF (22) | Scanned (11) |
|---|---|---|---|
| Auto-approved | 9 of 33 | 6 of 22 | 3 of 11 |
| Auto-approved and fully correct | 8 of 9 | 6 of 6 | 2 of 3 |
| Sent to a person | 24 of 33 | 16 of 22 | 8 of 11 |
| Invoice-level accuracy | 14 of 33 (42%) | 11 of 22 (50%) | 3 of 11 (27%) |
| Field-level accuracy | 292 of 330 (88%) | 204 of 220 (93%) | 88 of 110 (80%) |
| Wrong fields given low confidence (caught) | 25 of 38 | 13 of 16 | 12 of 22 |
| Tampered invoices flagged | 3 of 3 | 2 of 2 | 1 of 1 |
| Clean invoices flagged by the arithmetic check | 11 of 30 | 7 of 20 | 4 of 10 |
| ...of which every amount was extracted correctly | 0 | 0 | 0 |

These are small samples, and the intervals are wide. The 95% Wilson intervals are:

- Precision of auto-approval: 8 of 9 is 56% to 98%.
- Auto-approval rate: 9 of 33 is 15% to 44%.
- Invoice-level accuracy: 14 of 33 is 27% to 59%.

On the test set, thresholds 0.7, 0.8 and 0.9 gave identical results. Confidences cluster at 0, at 0.5 (the cap applied when a deterministic check fails) and at 0.9 to 1.0, so very few fields fall between the thresholds. The scores are therefore not a calibrated probability. They behave more like three bands: confident, failed a check, or unsupported.

### Dev and test side by side

Prompts and checks were tuned on the dev split only. The test split uses four page layouts that were never used for tuning.

| Threshold 0.9 | Dev (33) | Test (33) |
|---|---|---|
| Auto-approved | 10 of 33 | 9 of 33 |
| Auto-approved and fully correct | 10 of 10 | 8 of 9 |
| Invoice-level accuracy | 15 of 33 (45%) | 14 of 33 (42%) |
| Field-level accuracy | 306 of 330 (93%) | 292 of 330 (88%) |
| Text PDF invoice-level accuracy | 14 of 22 | 11 of 22 |
| Scanned invoice-level accuracy | 1 of 11 | 3 of 11 |
| Scanned invoices auto-approved | 0 of 11 | 3 of 11 |
| Wrong fields caught | 21 of 24 | 25 of 38 |
| Tampered invoices flagged | 3 of 3 | 3 of 3 |
| Clean invoices flagged, all amounts correct (false alarms) | 0 of 9 flagged | 0 of 11 flagged |

On dev, thresholds made a difference of one invoice: 11 were auto-approved at 0.7 (all correct) and 10 at 0.9. On test there was no difference.

For reference, the untuned pipeline on the original 30 dev invoices got 6 of 30 invoices fully correct and auto-approved none at 0.9 ([runs/dev_baseline/report.md](runs/dev_baseline/report.md)).

### Quote check

After the verifier runs, each supporting quote is checked against the source text. A quote that is not found sets that field's confidence to 0. The pipeline uses a normalised substring match: case-folded, all whitespace removed, and currency symbols removed. On the test set, 15 of 317 checked quotes were not found (4.7%). For comparison, a strict raw exact-substring test would have rejected 21 of 317. Of the 15 fields zeroed this way, 9 had a wrong value and 6 had a correct value. Fields whose extracted value is null are not checked, since there is nothing to quote.

## Five failures from the test set

Four of these five invoices reached a person anyway, but for an unrelated reason, not because the failing field was caught. That was luck.

1. **test_019 (scanned) is the one wrong invoice that was auto-approved.** OCR turned a horizontal rule into junk text ("SOS 2 Re Ala a ee Sede See Y ...") and the model appended it to the line-item description. Every number was right, so the arithmetic and amount checks passed, and the verifier gave the field 0.9. No check looks at description text.
2. **test_020 (text PDF): wrong invoice number at confidence 1.0.** In this sidebar layout the extracted text interleaves columns. The model took "054", the vendor's street number, instead of "94033" printed under REFERENCE. Its quote "054" really is in the source, so the quote check passed. A separate line-item error sent the invoice to a person.
3. **test_028 (scanned): wrong invoice date at confidence 1.0.** OCR lost the white-on-dark "DATED 29/02/2024", so the model used the settle-by date 14/04/2024, which is printed. A rule that confirms a missing due date then fired wrongly, because the only date left in the text was the misread invoice date. A low-confidence address sent the invoice to a person.
4. **test_032 (scanned, tampered): the customer was taken as the vendor, at 0.95.** OCR lost the vendor name "Seguin" from the dark sidebar, and the model picked the customer "Rousset Ferrand S.A.S". The customer-block check did not fire, because this layout's customer label ("Prepared for") is not in its generic label list. The tampered total sent the invoice to a person.
5. **test_029 (text PDF): an address invented for a vendor that prints none, at 0.9.** The model filled the vendor address with the customer's address joined to the vendor's phone number. The customer-block check compares only the first comma-separated part ("Tel +41 ..."), so it did not match. A line-item arithmetic error sent the invoice to a person.

## How the data and the test split were built

`scripts/generate_invoices.py` renders invoices with reportlab and Faker and writes the exact ground truth (`<id>.truth.json`) next to each PDF:

- **Templates.** There are 8 visually different templates. Dev uses classic, modern, minimal and letterhead. Test uses boxed, receipt, grid and sidebar. The split is by template, so test layouts were never seen during tuning.
- **Locales.** 8 locale profiles cover USD, GBP, EUR (German and French number formats), INR with CGST + SGST split tax, AUD, CAD and CHF, with varied date formats.
- **Variety.** Vendor address, due date and tax are sometimes omitted, and some line-item descriptions wrap over several lines.
- **Scans.** 11 of the 33 documents per split are "scanned": rasterised at 120 to 200 DPI, rotated up to 1.8 degrees, with noise, blur and JPEG artefacts, and no text layer.
- **Tampering.** 3 of the 33 per split (about 9%) are tampered. Either line items do not sum to the subtotal (with subtotal and total inflated together), or subtotal + tax does not equal the total. Ground truth records the amounts as printed, so a correct extraction copies them and the arithmetic check has to notice they do not add up.
- **Reproducibility.** Output is byte-reproducible for a given seed.

The test set was frozen before any tuning, with a SHA-256 digest of every file in `data/test_set.sha256`. It was re-frozen once, before its only run, to append the 3 tampered invoices (`test_031` to `test_033`). The original 30 files are byte-identical to the first freeze. `scripts/evaluate.py` refuses to score the test split if the digest does not match.

The pipeline was run on the test split exactly once, after tuning finished. Tuning finished at commit `257e545` and the test run is recorded in commit `dd97b21`. The test run used llama3.1 8B (Q4_K_M) through Ollama.

## How it works

```
PDF -> text layer (pdfplumber, layout mode)  or  OCR (Tesseract) if there is no usable text layer
    -> extractor (LLM) -> day/month repair -> verifier (LLM, per-field confidence + quote)
    -> quote check -> deterministic checks -> auto-approve if every field >= threshold
```

- **Extractor.** Returns JSON validated against a Pydantic schema, with `Decimal` for money. Invalid output is retried with the validation error fed back.
- **Verifier.** A separate LLM call that scores each field and must quote the source.
- **Quote check.** A quote not found in the source sets that field's confidence to 0.
- **Deterministic checks.** A failed check caps the field at 0.5. The checks are:
  - quantity x unit price = line total;
  - line totals sum to the subtotal;
  - subtotal + tax = total;
  - money values and dates must appear in the source;
  - vendor name and address must not sit under a customer label such as "Bill to".
- **Absent fields.** A null tax or due date is raised to 0.9 when the text confirms the absence: no tax keyword anywhere, or no date other than the invoice date.
- **Routing.** The overall confidence is the minimum over fields, so one doubtful field sends the whole invoice to a person.

## Reproduce in one command

```bash
python reproduce.py            # verify the frozen test set and re-score the committed runs (no LLM, seconds)
python reproduce.py --rerun    # also re-run the models on dev and test (about 12 minutes per split on a laptop GPU)
```

A rerun writes to `runs/rerun_dev` and `runs/rerun_test`. Even at temperature 0, LLM output can differ across machines, so a rerun may not match the committed numbers exactly.

Setup:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
ollama pull llama3.1
# Tesseract OCR: install it and put it on PATH, or set TESSERACT_CMD
```

Process your own files:

```bash
python extract.py invoice.pdf -o result.json          # one invoice
python batch.py path/to/folder --out runs/my_batch    # one JSON per invoice + summary.csv
```

Example input and output: `samples/sample_invoice_6.pdf` and `samples/output/sample_invoice_6.json` (the output was produced by an earlier version of the pipeline, so it lacks the routing and quote-check fields).

`summary.csv` has one row per invoice with these columns:

- file
- path taken (`text_layer` or `ocr`)
- overall confidence
- routed to human (yes or no)
- seconds
- quote-check counts
- fields that failed a check
- arithmetic flag
- error

Each `<name>.json` holds the extracted values plus, for every field, the confidence, the quote, the verifier's reason, the quote-check result and any failed checks.

## Limitations

- **Synthetic data, one author.** The same person wrote the invoice generator, the extraction pipeline and the held-out test templates. The test layouts were unseen during tuning, but their author knew their label words. Real invoices are messier (multi-page documents, handwriting, stamps, poor scans, unusual layouts), and real-world accuracy will differ, probably for the worse.
- **Small sample.** 33 test invoices give wide intervals. 8 of 9 correct auto-approvals is consistent with a true precision anywhere from about 56% to 98%.
- **Confidence is not calibrated.** Scores cluster in three bands, so the threshold does almost nothing. Choosing a threshold here does not trade coverage against precision in a meaningful way.
- **Scanned documents are the weak spot.** Invoice-level accuracy on scans was 3 of 11. OCR loses white text on dark backgrounds and turns rules and shading into junk text.
- **Unchecked fields.** Description text is unchecked, and nothing compares descriptions with the source beyond the LLM verifier (failure 1).
- **A quote can be real and still be about the wrong thing.** The quote check confirms the quote exists, not that it supports the value (failure 2).
- **The deterministic checks have gaps.**
  - The customer-block check uses a short generic label list and only the first part of the address (failures 4 and 5).
  - The absence rule can be misled when another field is already wrong (failure 3).
- **Tampering detection is narrow.** Only two simple arithmetic tamper types were tested. A forged invoice whose numbers are all consistent would not be caught by these checks.
- **Rendering quirk.** One dev template ("letterhead") can overlap the "Payment due by" label with a long date in the text layer. The checks route those invoices to a person.
- **One model, one machine.** All results come from llama3.1 8B (Q4_K_M) via Ollama, at about 20 seconds per invoice on a laptop GPU. Other models were not evaluated.
- **Scope.** Single-page invoices and a single currency per invoice only.

## What's next

- Check description text against the source, not just the amounts.
- Calibrate confidence (for example, map the verifier score plus check results to an empirical error rate measured on dev).
- Improve OCR on inverted (light-on-dark) regions.
- Evaluate on real, consented invoices and on more models.

## Stack

Python 3.10+, Ollama (local LLM), Pydantic v2, pdfplumber, pypdfium2, Tesseract (pytesseract), reportlab and Faker (data generation only).

## Author

[Krishnansh Sood](https://github.com/KrishnanshSood) · BITS Pilani · AI/ML
