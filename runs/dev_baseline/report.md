# Evaluation report: dev split

- Model: `llama3.1` (digest `46e0c10c039e`)
- Pipeline commit: `cf9c3f4`
- Run started: 2026-12-14T17:22:39+00:00
- Invoices: 30 (20 text PDF, 10 scanned)
- Processing errors (no output): 1

Rates show k/n and a 95% Wilson confidence interval in brackets.

## Headline

| Metric | All | Text PDF | Scanned |
|---|---|---|---|
| Invoice-level accuracy (every field correct) | 20% (6/30) [10%-37%] | 25% (5/20) [11%-47%] | 10% (1/10) [2%-40%] |
| Field-level accuracy | 79% (237/300) | 88% (176/200) | 61% (61/100) |
| Auto-approved at 0.7 (coverage) | 7% (2/30) [2%-21%] | 5% (1/20) [1%-24%] | 10% (1/10) [2%-40%] |
| Precision of auto-approval at 0.7 (fully correct) | 0% (0/2) [0%-66%] | 0% (0/1) [0%-79%] | 0% (0/1) [0%-79%] |
| Auto-approved at 0.8 (coverage) | 7% (2/30) [2%-21%] | 5% (1/20) [1%-24%] | 10% (1/10) [2%-40%] |
| Precision of auto-approval at 0.8 (fully correct) | 0% (0/2) [0%-66%] | 0% (0/1) [0%-79%] | 0% (0/1) [0%-79%] |
| Auto-approved at 0.9 (coverage) | 0% (0/30) [0%-11%] | 0% (0/20) [0%-16%] | 0% (0/10) [0%-28%] |
| Precision of auto-approval at 0.9 (fully correct) | n/a (0 invoices) | n/a (0 invoices) | n/a (0 invoices) |

## Per-field accuracy

| Field | All | Text PDF | Scanned |
|---|---|---|---|
| vendor_name | 77% (23/30) | 95% (19/20) | 40% (4/10) |
| vendor_address | 73% (22/30) | 80% (16/20) | 60% (6/10) |
| invoice_number | 80% (24/30) | 85% (17/20) | 70% (7/10) |
| invoice_date | 77% (23/30) | 85% (17/20) | 60% (6/10) |
| due_date | 87% (26/30) | 95% (19/20) | 70% (7/10) |
| line_items | 53% (16/30) | 70% (14/20) | 20% (2/10) |
| subtotal | 87% (26/30) | 95% (19/20) | 70% (7/10) |
| tax | 93% (28/30) | 100% (20/20) | 80% (8/10) |
| total | 87% (26/30) | 100% (20/20) | 60% (6/10) |
| currency | 77% (23/30) | 75% (15/20) | 80% (8/10) |

## Verifier: errors caught versus missed

A wrong field is *caught* if its confidence is below the threshold (the invoice goes to a human) and *missed* if it is at or above it.

| Threshold | Wrong fields | Caught | Missed | Catch rate | Auto-approved invoices with an error | Correct fields flagged anyway |
|---|---|---|---|---|---|---|
| 0.7 | 63 | 32 | 31 | 51% (32/63) | 2 | 52 |
| 0.8 | 63 | 32 | 31 | 51% (32/63) | 2 | 52 |
| 0.9 | 63 | 43 | 20 | 68% (43/63) | 0 | 82 |

text: at 0.7: caught 12, missed 12; at 0.8: caught 12, missed 12; at 0.9: caught 17, missed 7

scanned: at 0.7: caught 20, missed 19; at 0.8: caught 20, missed 19; at 0.9: caught 26, missed 13

## Quote grounding

- Quotes checked: 273; not found in source: 32 (11.7%)
- Invoices with at least one ungrounded quote: 20
- Of the fields zeroed by grounding: 15 had a wrong value, 17 had a correct value
- By field: currency 11, vendor_address 7, line_items 6, subtotal 2, tax 2, total 2, due_date 1, invoice_number 1
- Text PDF: 25/192 not found; scanned: 7/81 not found

Mean processing time: 27.1 s per invoice (text 25.5 s, scanned 30.2 s).

## Missed errors (wrong value, confidence >= 0.7)

Sorted with errors on auto-approved invoices first, then by confidence.

| Invoice | Kind | Field | Conf. | Auto-approved at 0.7 | Extracted | Expected |
|---|---|---|---|---|---|---|
| dev_004 | scanned | vendor_name | 0.90 | yes | BOONE, KERR ANDRYAN | Boone, Kerr and Ryan |
| dev_004 | scanned | total | 0.90 | yes | 105083.38 | 111651.09 |
| dev_004 | scanned | line_items | 0.80 | yes | Website maintenance. / 5 x 2474.07 = 2474.07; Consulting services / 1... | Website maintenance / 12 x 2474.07 = 29688.84; Consulting services / ... |
| dev_015 | text | line_items | 0.80 | yes | Emergency call-out for server room power fault outside business hours... | Emergency call-out for server room power fault outside business hours... |
| dev_001 | scanned | vendor_name | 1.00 | no | Gimenez Pelletier S.A.R.L. eae | Gimenez Pelletier S.A.R.L. |
| dev_006 | text | invoice_number | 1.00 | no | 2024/502 C28397 | 2024/502 |
| dev_017 | text | subtotal | 1.00 | no | 52195.55 | 52095.55 |
| dev_018 | text | vendor_name | 1.00 | no | Evans Ltd | Brown Group |
| dev_022 | scanned | invoice_number | 1.00 | no | 2024/413 C21870 | 2024/413 |
| dev_030 | text | invoice_number | 1.00 | no | Lane LLC 2024/806 C89217 | 2024/806 |
| dev_001 | scanned | vendor_address | 0.90 | no | 439, avenue Marine Lecomte ; sath ie treaty ; r 42548 Sainte Léon-les... | 439, avenue Marine Lecomte, 42548 Sainte Léon-les-Bains |
| dev_007 | scanned | vendor_name | 0.90 | no | Riilegg GmbH | Rüegg GmbH |
| dev_009 | text | vendor_address | 0.90 | no | accounts@alvarez.com | null |
| dev_014 | text | invoice_date | 0.90 | no | 2024-06-10 | 2024-10-06 |
| dev_014 | text | due_date | 0.90 | no | 2024-05-12 | 2024-12-05 |
| dev_016 | scanned | vendor_address | 0.90 | no | 15/05, Andra Path, Phusro-0624 12 | 15/05, Andra Path, Phusro-062412 |
| dev_019 | scanned | vendor_name | 0.90 | no | Rose. Fliegner AG | Rose Fliegner AG |
| dev_028 | scanned | vendor_name | 0.90 | no | pears j Way | Rousset |
| dev_028 | scanned | invoice_date | 0.90 | no | 2025-03-30 | 2025-01-02 |
| dev_028 | scanned | due_date | 0.90 | no | 2025-04-07 | 2025-01-09 |
| dev_028 | scanned | subtotal | 0.90 | no | 51944.88 | 75105.89 |
| dev_028 | scanned | total | 0.90 | no | 51944.88 | 90127.07 |
| dev_001 | scanned | invoice_date | 0.80 | no | 2024-05-09 | 2024-09-05 |
| dev_001 | scanned | line_items | 0.80 | no | Quarterly preventive maintenance of air conditioning Units on floors ... | Quarterly preventive maintenance of air conditioning units on floors ... |
| dev_003 | text | invoice_date | 0.80 | no | 2024-11-10 | 2024-10-11 |
| dev_007 | scanned | vendor_address | 0.80 | no | Withrichstrasse 26, 7607 Uster | null |
| dev_008 | text | invoice_date | 0.80 | no | 2024-06-01 | 2024-01-06 |
| dev_008 | text | line_items | 0.80 | no | Project management / 3 x 560.09 = 1680.27; Migration of legacy custom... | Project management / 3 x 560.09 = 1680.27; Migration of legacy custom... |
| dev_019 | scanned | line_items | 0.80 | no | Consulting services / 4 x 223.63 = 223.63; Payroll processing / 12 x ... | Courier delivery / 3.75 x 2065.71 = 7746.41; Consulting services / 3 ... |
| dev_022 | scanned | line_items | 0.80 | no | Discovery and requirements workshop with finance stakeholders, includ... | Discovery and requirements workshop with finance stakeholders, includ... |
| dev_027 | text | line_items | 0.80 | no | Discovery and requirements workshop with finance stakeholders, includ... | Discovery and requirements workshop with finance stakeholders, includ... |

## Caught errors (wrong value, confidence < 0.7), first 15

| Invoice | Kind | Field | Conf. | Grounded | Extracted | Expected |
|---|---|---|---|---|---|---|
| dev_002 | text | currency | 0.00 | False | USD | GBP |
| dev_006 | text | line_items | 0.00 | False | Migration of legacy customer database to managed cloud instance with ... | Migration of legacy customer database to managed cloud instance with ... |
| dev_007 | scanned | invoice_date | 0.60 | True | 2024-10-27 | 2024-09-12 |
| dev_007 | scanned | due_date | 0.00 | None | null | 2024-10-27 |
| dev_007 | scanned | line_items | 0.00 | None | Annual software licence renewal for the . ices Seed / 1 x 1758.00 = 1... | Annual software licence renewal for the project management suite, 25 ... |
| dev_007 | scanned | subtotal | 0.00 | False | 41758.00 | 1758.00 |
| dev_007 | scanned | total | 0.00 | False | 41758.00 | 1758.00 |
| dev_007 | scanned | currency | 0.00 | False | USD | CHF |
| dev_013 | scanned | line_items | 0.60 | True | Printer toner. cartridge / 5 x 901.00 = 4505.00; Laptop stand ee / 14... | Printer toner cartridge / 5 x 901.00 = 4505.00; Laptop stand / 0.5 x ... |
| dev_014 | text | currency | 0.00 | False | USD | GBP |
| dev_017 | text | vendor_address | 0.00 | False | Flat 56z, Gerald Path, N15 7HQ | Flat 56z, Gerald Path, East Seanville, N15 7HQ |
| dev_017 | text | currency | 0.00 | False | USD | GBP |
| dev_018 | text | vendor_address | 0.00 | False | 322 Lucy Dam, East Georgiahaven, E98 5WF | 00 Butler Crossing, New Barbaramouth, E2H 1LA |
| dev_018 | text | currency | 0.00 | False | USD | GBP |
| dev_021 | text | vendor_address | 0.00 | False | Studio 99, Henry Lodge, M8 1NN | Studio 99, Henry Lodge, Lake Darren, M8 1NN |

(7 more in metrics.json)

## Processing errors

- dev_025 (scanned): ValueError: Extractor failed after 3 attempts. Last error: 2 validation errors for ExtractedInvoice line_items.1.quantity   Decimal input should be an integer, float, string or Decimal object [type=d...
