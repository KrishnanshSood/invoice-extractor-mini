# Evaluation report: dev split

- Model: `llama3.1` (digest `46e0c10c039e`)
- Pipeline commit: `257e545`
- Run started: 2026-12-16T07:19:23+00:00
- Invoices: 33 (22 text PDF, 11 scanned; 3 of them tampered)
- Processing errors (no output): 0

Rates show k/n and a 95% Wilson confidence interval in brackets.

## Headline

| Metric | All | Text PDF | Scanned |
|---|---|---|---|
| Invoice-level accuracy (every field correct) | 45% (15/33) [30%-62%] | 64% (14/22) [43%-80%] | 9% (1/11) [2%-38%] |
| Field-level accuracy | 93% (306/330) | 96% (211/220) | 86% (95/110) |
| Auto-approved at 0.7 (coverage) | 33% (11/33) [20%-50%] | 50% (11/22) [31%-69%] | 0% (0/11) [0%-26%] |
| Precision of auto-approval at 0.7 (fully correct) | 100% (11/11) [74%-100%] | 100% (11/11) [74%-100%] | n/a (0 invoices) |
| Auto-approved at 0.8 (coverage) | 30% (10/33) [17%-47%] | 45% (10/22) [27%-65%] | 0% (0/11) [0%-26%] |
| Precision of auto-approval at 0.8 (fully correct) | 100% (10/10) [72%-100%] | 100% (10/10) [72%-100%] | n/a (0 invoices) |
| Auto-approved at 0.9 (coverage) | 30% (10/33) [17%-47%] | 45% (10/22) [27%-65%] | 0% (0/11) [0%-26%] |
| Precision of auto-approval at 0.9 (fully correct) | 100% (10/10) [72%-100%] | 100% (10/10) [72%-100%] | n/a (0 invoices) |

## Per-field accuracy

| Field | All | Text PDF | Scanned |
|---|---|---|---|
| vendor_name | 88% (29/33) | 95% (21/22) | 73% (8/11) |
| vendor_address | 76% (25/33) | 95% (21/22) | 36% (4/11) |
| invoice_number | 100% (33/33) | 100% (22/22) | 100% (11/11) |
| invoice_date | 100% (33/33) | 100% (22/22) | 100% (11/11) |
| due_date | 100% (33/33) | 100% (22/22) | 100% (11/11) |
| line_items | 70% (23/33) | 73% (16/22) | 64% (7/11) |
| subtotal | 97% (32/33) | 95% (21/22) | 100% (11/11) |
| tax | 100% (33/33) | 100% (22/22) | 100% (11/11) |
| total | 97% (32/33) | 100% (22/22) | 91% (10/11) |
| currency | 100% (33/33) | 100% (22/22) | 100% (11/11) |

## Verifier: errors caught versus missed

A wrong field is *caught* if its confidence is below the threshold (the invoice goes to a human) and *missed* if it is at or above it.

| Threshold | Wrong fields | Caught | Missed | Catch rate | Auto-approved invoices with an error | Correct fields flagged anyway |
|---|---|---|---|---|---|---|
| 0.7 | 24 | 21 | 3 | 88% (21/24) | 0 | 24 |
| 0.8 | 24 | 21 | 3 | 88% (21/24) | 0 | 25 |
| 0.9 | 24 | 21 | 3 | 88% (21/24) | 0 | 25 |

text: at 0.7: caught 9, missed 0; at 0.8: caught 9, missed 0; at 0.9: caught 9, missed 0

scanned: at 0.7: caught 12, missed 3; at 0.8: caught 12, missed 3; at 0.9: caught 12, missed 3

## Quote grounding

- Quotes checked: 317; not found in source: 13 (4.1%)
- Invoices with at least one ungrounded quote: 9
- Of the fields zeroed by grounding: 4 had a wrong value, 9 had a correct value
- By field: vendor_address 5, vendor_name 3, line_items 3, tax 1, currency 1
- For comparison, a strict raw exact-substring test (no normalisation) would reject 22/317 quotes
- Text PDF: 4/211 not found; scanned: 9/106 not found

## Tampered invoices (planted arithmetic inconsistencies)

| Group | Tampered | Flagged by arithmetic check | Sent to human at 0.7 | at 0.8 | at 0.9 | Clean invoices flagged | ...of which all amounts were extracted correctly (false alarm) |
|---|---|---|---|---|---|---|---|
| all | 3 | 100% (3/3) | 100% (3/3) | 100% (3/3) | 100% (3/3) | 30% (9/30) | 0 |
| text | 2 | 100% (2/2) | 100% (2/2) | 100% (2/2) | 100% (2/2) | 25% (5/20) | 0 |
| scanned | 1 | 100% (1/1) | 100% (1/1) | 100% (1/1) | 100% (1/1) | 40% (4/10) | 0 |

Mean processing time: 22.3 s per invoice (text 22.0 s, scanned 22.8 s).

## Missed errors (wrong value, confidence >= 0.7)

Sorted with errors on auto-approved invoices first, then by confidence.

| Invoice | Kind | Field | Conf. | Auto-approved at 0.7 | Extracted | Expected |
|---|---|---|---|---|---|---|
| dev_016 | scanned | vendor_address | 0.90 | no | 15/08, Andra Path, Phusro-062412, Tel 05972784280 accounts(@)bhatti.o... | 15/05, Andra Path, Phusro-062412 |
| dev_028 | scanned | vendor_address | 0.90 | no | 3, avenue Franck Aubry 01344 Fabre | null |
| dev_032 | scanned | vendor_address | 0.90 | no | 42, rue Auguste Roche - 66832 DumasBourg, Tel +33 (0)4 79 82 97 21 | 42, rue Auguste Roche, 66832 DumasBourg |

## Caught errors (wrong value, confidence < 0.7), first 15

| Invoice | Kind | Field | Conf. | Grounded | Extracted | Expected |
|---|---|---|---|---|---|---|
| dev_001 | scanned | line_items | 0.50 | True | Quarterly preventive maintenance of air conditioning units on floors ... | Quarterly preventive maintenance of air conditioning units on floors ... |
| dev_004 | scanned | total | 0.50 | True | 116151.09 | 111651.09 |
| dev_006 | text | line_items | 0.50 | True | Migration of legacy customer database to managed cloud instance with ... | Migration of legacy customer database to managed cloud instance with ... |
| dev_007 | scanned | vendor_name | 0.00 | False | Riiegg GmbH | Rüegg GmbH |
| dev_007 | scanned | vendor_address | 0.50 | True | Wuthrichstrasse 26, 7607 Uster | null |
| dev_008 | text | line_items | 0.50 | True | Project management / 3 x 560.09 = 1680.27; Migration of legacy custom... | Project management / 3 x 560.09 = 1680.27; Migration of legacy custom... |
| dev_010 | scanned | vendor_name | 0.50 | True | Pearson PLC | Boone, Kerr and Ryan |
| dev_010 | scanned | vendor_address | 0.00 | False | 63/16 Smith Pass, East Michael, ACT, 2975 | Apt. 839 473 Maddox Broadway, Jamesland, WA, 4537 |
| dev_011 | text | vendor_address | 0.50 | True | 66/316, Modi Chowk, Bhubaneswar 466361 | null |
| dev_013 | scanned | vendor_address | 0.00 | False | accounts@richard.fr | null |
| dev_017 | text | line_items | 0.50 | True | UX design workshop with validation scripts and rollback plan / 2.25 x... | UX design workshop / 2.25 x 1676.96 = 3773.16; Laptop stand / 1 x 180... |
| dev_017 | text | subtotal | 0.50 | True | 52195.55 | 52095.55 |
| dev_018 | text | vendor_name | 0.50 | True | Evans Ltd | Brown Group |
| dev_019 | scanned | line_items | 0.50 | True | Courier delivery / 3.75 x 2065.71 = 7746.41; Consulting services — / ... | Courier delivery / 3.75 x 2065.71 = 7746.41; Consulting services / 3 ... |
| dev_022 | scanned | vendor_name | 0.50 | True | Flores, Lowe and Navarro | Little-Mcgee |

(6 more in metrics.json)
