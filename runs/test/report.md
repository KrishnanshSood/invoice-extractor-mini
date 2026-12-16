# Evaluation report: test split

- Model: `llama3.1` (digest `46e0c10c039e`)
- Pipeline commit: `4ba448e`
- Run started: 2026-12-16T07:31:54+00:00
- Test set digest verified: `eb62d7fb2fc33d7b1575e595806937c724d337c74c4c2b36141e7a0df89e9fa0`
- Invoices: 33 (22 text PDF, 11 scanned; 3 of them tampered)
- Processing errors (no output): 0

Rates show k/n and a 95% Wilson confidence interval in brackets.

## Headline

| Metric | All | Text PDF | Scanned |
|---|---|---|---|
| Invoice-level accuracy (every field correct) | 42% (14/33) [27%-59%] | 50% (11/22) [31%-69%] | 27% (3/11) [10%-57%] |
| Field-level accuracy | 88% (292/330) | 93% (204/220) | 80% (88/110) |
| Auto-approved at 0.7 (coverage) | 27% (9/33) [15%-44%] | 27% (6/22) [13%-48%] | 27% (3/11) [10%-57%] |
| Precision of auto-approval at 0.7 (fully correct) | 89% (8/9) [56%-98%] | 100% (6/6) [61%-100%] | 67% (2/3) [21%-94%] |
| Auto-approved at 0.8 (coverage) | 27% (9/33) [15%-44%] | 27% (6/22) [13%-48%] | 27% (3/11) [10%-57%] |
| Precision of auto-approval at 0.8 (fully correct) | 89% (8/9) [56%-98%] | 100% (6/6) [61%-100%] | 67% (2/3) [21%-94%] |
| Auto-approved at 0.9 (coverage) | 27% (9/33) [15%-44%] | 27% (6/22) [13%-48%] | 27% (3/11) [10%-57%] |
| Precision of auto-approval at 0.9 (fully correct) | 89% (8/9) [56%-98%] | 100% (6/6) [61%-100%] | 67% (2/3) [21%-94%] |

## Per-field accuracy

| Field | All | Text PDF | Scanned |
|---|---|---|---|
| vendor_name | 91% (30/33) | 100% (22/22) | 73% (8/11) |
| vendor_address | 70% (23/33) | 77% (17/22) | 55% (6/11) |
| invoice_number | 88% (29/33) | 95% (21/22) | 73% (8/11) |
| invoice_date | 97% (32/33) | 100% (22/22) | 91% (10/11) |
| due_date | 91% (30/33) | 95% (21/22) | 82% (9/11) |
| line_items | 55% (18/33) | 64% (14/22) | 36% (4/11) |
| subtotal | 100% (33/33) | 100% (22/22) | 100% (11/11) |
| tax | 97% (32/33) | 95% (21/22) | 100% (11/11) |
| total | 97% (32/33) | 100% (22/22) | 91% (10/11) |
| currency | 100% (33/33) | 100% (22/22) | 100% (11/11) |

## Verifier: errors caught versus missed

A wrong field is *caught* if its confidence is below the threshold (the invoice goes to a human) and *missed* if it is at or above it.

| Threshold | Wrong fields | Caught | Missed | Catch rate | Auto-approved invoices with an error | Correct fields flagged anyway |
|---|---|---|---|---|---|---|
| 0.7 | 38 | 25 | 13 | 66% (25/38) | 1 | 16 |
| 0.8 | 38 | 25 | 13 | 66% (25/38) | 1 | 16 |
| 0.9 | 38 | 25 | 13 | 66% (25/38) | 1 | 16 |

text: at 0.7: caught 13, missed 3; at 0.8: caught 13, missed 3; at 0.9: caught 13, missed 3

scanned: at 0.7: caught 12, missed 10; at 0.8: caught 12, missed 10; at 0.9: caught 12, missed 10

## Quote grounding

- Quotes checked: 317; not found in source: 15 (4.7%)
- Invoices with at least one ungrounded quote: 12
- Of the fields zeroed by grounding: 9 had a wrong value, 6 had a correct value
- By field: vendor_address 6, line_items 3, tax 2, total 1, vendor_name 1, due_date 1, invoice_number 1
- For comparison, a strict raw exact-substring test (no normalisation) would reject 21/317 quotes
- Text PDF: 8/215 not found; scanned: 7/102 not found

## Tampered invoices (planted arithmetic inconsistencies)

| Group | Tampered | Flagged by arithmetic check | Sent to human at 0.7 | at 0.8 | at 0.9 | Clean invoices flagged | ...of which all amounts were extracted correctly (false alarm) |
|---|---|---|---|---|---|---|---|
| all | 3 | 100% (3/3) | 100% (3/3) | 100% (3/3) | 100% (3/3) | 37% (11/30) | 0 |
| text | 2 | 100% (2/2) | 100% (2/2) | 100% (2/2) | 100% (2/2) | 35% (7/20) | 0 |
| scanned | 1 | 100% (1/1) | 100% (1/1) | 100% (1/1) | 100% (1/1) | 40% (4/10) | 0 |

Mean processing time: 20.2 s per invoice (text 19.6 s, scanned 21.6 s).

## Missed errors (wrong value, confidence >= 0.7)

Sorted with errors on auto-approved invoices first, then by confidence.

| Invoice | Kind | Field | Conf. | Auto-approved at 0.7 | Extracted | Expected |
|---|---|---|---|---|---|---|
| test_019 | scanned | line_items | 0.90 | yes | UX design workshop SOS 2 Re Ala a ee Sede See Y   ES eh pa OF OS oon ... | UX design workshop / 24 x 1316.43 = 31594.32 |
| test_020 | text | invoice_number | 1.00 | no | 054 | 94033 |
| test_028 | scanned | invoice_date | 1.00 | no | 2024-04-14 | 2024-02-29 |
| test_032 | scanned | vendor_name | 0.95 | no | Rousset Ferrand S.A.S | Seguin |
| test_001 | scanned | due_date | 0.90 | no | null | 2024-03-19 |
| test_004 | scanned | invoice_number | 0.90 | no | Markburgh | A-82026 |
| test_016 | scanned | vendor_address | 0.90 | no | Kesslerstrasse 3 | null |
| test_016 | scanned | invoice_number | 0.90 | no | INVOICE | 2025/137 |
| test_016 | scanned | line_items | 0.90 | no | Photography (half day) / 12 x 338.63 = 4063.56; Ney Migration of lega... | Photography (half day) / 12 x 338.63 = 4063.56; Migration of legacy c... |
| test_020 | text | vendor_address | 0.90 | no | Smithton, NL N7G1C8 | 054 Harris Divide, Smithton, NL N7G1C8 |
| test_025 | scanned | vendor_address | 0.90 | no | 2916 Donna Missian Suite 244, Nguyenborough, KS 98900 | 2916 Donna Mission Suite 244, Nguyenborough, KS 98900 |
| test_028 | scanned | due_date | 0.90 | no | null | 2024-04-14 |
| test_029 | text | vendor_address | 0.90 | no | Tel +41 21 713 92 00 Probststrasse 86 1846 Küssnacht | null |

## Caught errors (wrong value, confidence < 0.7), first 15

| Invoice | Kind | Field | Conf. | Grounded | Extracted | Expected |
|---|---|---|---|---|---|---|
| test_001 | scanned | line_items | 0.50 | True | Migration of legacy customer database to managed cloud instance with ... | Domain renewal / 12 x 508.92 = 6107.04; Migration of legacy customer ... |
| test_004 | scanned | vendor_address | 0.00 | False | Pew iteteer, Smith, Smith and Jones Flat 2 lan Light A-82026 L15 3HS | 606 Barton Camp, Reecebury, RG98 6PU |
| test_004 | scanned | line_items | 0.00 | False | potest isnsinonrpnpeenoeioaripeeens neice pte en / 4 x 900.57 = 3602.... | USB-C docking station / 4 x 900.57 = 3602.28; Discovery and requireme... |
| test_006 | text | line_items | 0.50 | True | Monitor 27 inch / 1 x 527.74 = 527.74; Discovery and requirements wor... | Monitor 27 inch / 1 x 527.74 = 527.74; Discovery and requirements wor... |
| test_008 | text | line_items | 0.50 | True | SSL certificate / 24 x 2424.43 = 2424.43; Data migration / 1 x 1171.8... | SSL certificate / 24 x 2424.43 = 58186.32; Data migration / 1 x 1171.... |
| test_009 | text | vendor_address | 0.50 | True | 3453 Carter Way, Brightbury, MI 08022 | null |
| test_012 | text | line_items | 0.00 | False | Courier delivery / 7.5 x 715.36 = 5365.20; Payroll processing / 3 x 1... | Courier delivery / 7.5 x 715.36 = 5365.20; Payroll processing / 3 x 1... |
| test_012 | text | tax | 0.00 | False | 3052.98 | 3102.98 |
| test_013 | scanned | vendor_name | 0.00 | False | Nguyen Gomez SARL | Cohen |
| test_013 | scanned | vendor_address | 0.00 | True | 64, rue Adéle Lecog, 08727 Jacob | null |
| test_013 | scanned | line_items | 0.00 | True | Docurnent Gate / 6 x 850.99 = 382.43 | Project management / 5 x 393.75 = 1968.75; Printer toner cartridge / ... |
| test_013 | scanned | total | 0.00 | True | 39110.6 | 8351.18 |
| test_016 | scanned | vendor_name | 0.00 | True | Moser Hauser AG | Stadelmann Meili & Co. |
| test_017 | text | vendor_address | 0.50 | True | Silke-Gutknecht-Gasse 42/73, 45344 Mittweida | null |
| test_020 | text | line_items | 0.50 | True | Data migration / 1 x 1376.00 = 1376.00; Annual software licence renew... | Data migration / 1 x 1376.00 = 1376.00; Annual software licence renew... |

(10 more in metrics.json)
