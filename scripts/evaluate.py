"""
Evaluate a batch run against ground truth.

    python scripts/evaluate.py --split dev  --run runs/dev
    python scripts/evaluate.py --split test --run runs/test

Reads data/<split>/manifest.csv and <id>.truth.json, and <run>/<id>.json
written by batch.py. Writes <run>/metrics.json and <run>/report.md. Every
number in the README comes from a report.md produced by this script.

For the test split the frozen digest is checked first (scripts/freeze_testset.py);
evaluation refuses to run if data/test has changed.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import freeze_testset  # noqa: E402
from src.evaluation import (  # noqa: E402
    THRESHOLDS,
    aggregate,
    caught_errors,
    missed_errors,
    score_invoice,
)
from src.schemas import CANONICAL_FIELDS, ExtractedInvoice  # noqa: E402

GROUPS = [("all", None), ("text", "text"), ("scanned", "scanned")]


def load_scores(split: str, run: Path):
    data = ROOT / "data" / split
    with open(data / "manifest.csv", encoding="utf-8") as fh:
        manifest = list(csv.DictReader(fh))
    scores = []
    missing = []
    for row in manifest:
        out_path = run / f"{row['id']}.json"
        if not out_path.exists():
            missing.append(row["id"])
            continue
        truth = ExtractedInvoice.model_validate_json(
            (data / f"{row['id']}.truth.json").read_text(encoding="utf-8")
        )
        output = json.loads(out_path.read_text(encoding="utf-8"))
        src_path = run / f"{row['id']}.source.txt"
        source = src_path.read_text(encoding="utf-8") if src_path.exists() else None
        scores.append(
            score_invoice(
                row["id"],
                row["kind"],
                output,
                truth,
                tamper_type=row.get("tamper_type", ""),
                source=source,
            )
        )
    if missing:
        raise SystemExit(f"Run {run} is missing outputs for: {', '.join(missing)}")
    return scores


def pct(r: dict, ci: bool = True) -> str:
    if not r["n"]:
        return "n/a (0 invoices)"
    s = f"{r['rate']:.0%} ({r['k']}/{r['n']})"
    if ci and r["ci95"]:
        s += f" [{r['ci95'][0]:.0%}-{r['ci95'][1]:.0%}]"
    return s


def short(value, n=70) -> str:
    if value is None:
        return "null"
    value = str(value).replace("\n", " ").replace("|", "/")
    return value if len(value) <= n else value[: n - 1] + "..."


def render_report(split: str, run: Path, metrics: dict, scores, run_info: dict) -> str:
    g = metrics["groups"]
    lines = [f"# Evaluation report: {split} split", ""]
    if run_info:
        lines += [
            f"- Model: `{run_info.get('model')}` (digest `{run_info.get('model_digest', '?')}`)",
            f"- Pipeline commit: `{run_info.get('git_commit', '?')}`"
            f"{' (uncommitted changes)' if run_info.get('git_dirty') else ''}",
            f"- Run started: {run_info.get('started_at', '?')}",
        ]
    if split == "test":
        lines.append(f"- Test set digest verified: `{metrics['test_set_sha256']}`")
    lines += [
        f"- Invoices: {g['all']['n_invoices']} ({g['text']['n_invoices']} text PDF, "
        f"{g['scanned']['n_invoices']} scanned; {g['all']['tampering']['n_tampered']} of them "
        f"tampered)",
        f"- Processing errors (no output): {g['all']['processing_errors']}",
        "",
        "Rates show k/n and a 95% Wilson confidence interval in brackets.",
        "",
        "## Headline",
        "",
        "| Metric | All | Text PDF | Scanned |",
        "|---|---|---|---|",
        "| Invoice-level accuracy (every field correct) | "
        + " | ".join(pct(g[k]["invoice_accuracy"]) for k, _ in GROUPS)
        + " |",
        "| Field-level accuracy | "
        + " | ".join(pct(g[k]["field_accuracy_overall"], ci=False) for k, _ in GROUPS)
        + " |",
    ]
    for t in THRESHOLDS:
        tk = str(t)
        lines.append(
            f"| Auto-approved at {t} (coverage) | "
            + " | ".join(pct(g[k]["thresholds"][tk]["coverage"]) for k, _ in GROUPS)
            + " |"
        )
        lines.append(
            f"| Precision of auto-approval at {t} (fully correct) | "
            + " | ".join(pct(g[k]["thresholds"][tk]["precision"]) for k, _ in GROUPS)
            + " |"
        )
    lines += [
        "",
        "## Per-field accuracy",
        "",
        "| Field | All | Text PDF | Scanned |",
        "|---|---|---|---|",
    ]
    for name in CANONICAL_FIELDS:
        lines.append(
            f"| {name} | "
            + " | ".join(pct(g[k]["per_field_accuracy"][name], ci=False) for k, _ in GROUPS)
            + " |"
        )
    lines += [
        "",
        "## Verifier: errors caught versus missed",
        "",
        "A wrong field is *caught* if its confidence is below the threshold (the invoice goes "
        "to a human) and *missed* if it is at or above it.",
        "",
        "| Threshold | Wrong fields | Caught | Missed | Catch rate | Auto-approved invoices "
        "with an error | Correct fields flagged anyway |",
        "|---|---|---|---|---|---|---|",
    ]
    for t in THRESHOLDS:
        r = g["all"]["thresholds"][str(t)]
        lines.append(
            f"| {t} | {r['wrong_fields']} | {r['errors_caught']} | {r['errors_missed']} | "
            f"{pct(r['catch_rate'], ci=False)} | {r['auto_approved_with_error']} | "
            f"{r['correct_fields_flagged']} |"
        )
    for name, _ in GROUPS[1:]:
        lines.append("")
        lines.append(
            f"{name}: "
            + "; ".join(
                f"at {t}: caught {g[name]['thresholds'][str(t)]['errors_caught']}, "
                f"missed {g[name]['thresholds'][str(t)]['errors_missed']}"
                for t in THRESHOLDS
            )
        )
    gr = g["all"]["grounding"]
    lines += [
        "",
        "## Quote grounding",
        "",
        f"- Quotes checked: {gr['quotes_checked']}; not found in source: {gr['quotes_not_found']}"
        + (f" ({gr['rate']:.1%})" if gr["rate"] is not None else ""),
        f"- Invoices with at least one ungrounded quote: {gr['invoices_affected']}",
        f"- Of the fields zeroed by grounding: {gr['zeroed_fields_that_were_wrong']} had a wrong "
        f"value, {gr['zeroed_fields_that_were_correct']} had a correct value",
        f"- By field: {', '.join(f'{k} {v}' for k, v in gr['by_field'].items()) or 'none'}",
        f"- For comparison, a strict raw exact-substring test (no normalisation) would reject "
        f"{gr['strict_exact_substring']['quotes_not_found']}/"
        f"{gr['strict_exact_substring']['quotes_checked']} quotes",
        f"- Text PDF: {g['text']['grounding']['quotes_not_found']}/"
        f"{g['text']['grounding']['quotes_checked']} not found; scanned: "
        f"{g['scanned']['grounding']['quotes_not_found']}/"
        f"{g['scanned']['grounding']['quotes_checked']} not found",
        "",
        "## Tampered invoices (planted arithmetic inconsistencies)",
        "",
        "| Group | Tampered | Flagged by arithmetic check | Sent to human at 0.7 | "
        "at 0.8 | at 0.9 | Clean invoices flagged | ...of which all amounts were extracted "
        "correctly (false alarm) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, _ in GROUPS:
        tp = g[name]["tampering"]
        lines.append(
            f"| {name} | {tp['n_tampered']} | {pct(tp['flagged_by_arithmetic_check'], ci=False)} | "
            + " | ".join(pct(tp["sent_to_human"][str(t)], ci=False) for t in THRESHOLDS)
            + f" | {pct(tp['clean_invoices_flagged'], ci=False)} | "
            f"{tp['clean_flagged_amounts_correct']} |"
        )
    lines += [
        "",
        f"Mean processing time: {g['all']['mean_seconds_per_invoice']:.1f} s per invoice "
        f"(text {g['text']['mean_seconds_per_invoice'] or 0:.1f} s, scanned "
        f"{g['scanned']['mean_seconds_per_invoice'] or 0:.1f} s).",
    ]
    lowest = min(THRESHOLDS)
    missed = metrics["missed_errors"]
    lines += [
        "",
        f"## Missed errors (wrong value, confidence >= {lowest})",
        "",
        "Sorted with errors on auto-approved invoices first, then by confidence.",
        "",
    ]
    if not missed:
        lines.append("None.")
    else:
        lines += [
            "| Invoice | Kind | Field | Conf. | Auto-approved at 0.7 | Extracted | Expected |",
            "|---|---|---|---|---|---|---|",
        ]
        for m in missed:
            lines.append(
                f"| {m['id']} | {m['kind']} | {m['field']} | {m['confidence']:.2f} | "
                f"{'yes' if m['invoice_auto_approved'] else 'no'} | {short(m['predicted'])} | "
                f"{short(m['expected'])} |"
            )
    caught = metrics["caught_errors"]
    lines += ["", f"## Caught errors (wrong value, confidence < {lowest}), first 15", ""]
    if not caught:
        lines.append("None.")
    else:
        lines += [
            "| Invoice | Kind | Field | Conf. | Grounded | Extracted | Expected |",
            "|---|---|---|---|---|---|---|",
        ]
        for m in caught[:15]:
            lines.append(
                f"| {m['id']} | {m['kind']} | {m['field']} | {m['confidence']:.2f} | "
                f"{m['grounded']} | {short(m['predicted'])} | {short(m['expected'])} |"
            )
        if len(caught) > 15:
            lines.append(f"\n({len(caught) - 15} more in metrics.json)")
    errors = [s for s in scores if s.error]
    if errors:
        lines += ["", "## Processing errors", ""]
        lines += [f"- {s.id} ({s.kind}): {short(s.error, 200)}" for s in errors]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--run", type=Path, required=True, help="folder written by batch.py")
    args = ap.parse_args()

    metrics: dict = {"split": args.split}
    if args.split == "test":
        if not freeze_testset.check():
            print(
                "Refusing to evaluate: data/test does not match data/test_set.sha256",
                file=sys.stderr,
            )
            return 1
        metrics["test_set_sha256"] = freeze_testset.recorded_hash()

    scores = load_scores(args.split, args.run)
    metrics["groups"] = {
        name: aggregate([s for s in scores if kind is None or s.kind == kind])
        for name, kind in GROUPS
    }
    metrics["missed_errors"] = missed_errors(scores, min(THRESHOLDS))
    metrics["caught_errors"] = caught_errors(scores, min(THRESHOLDS))
    metrics["path_taken"] = {s.id: {"kind": s.kind, "text_path": s.text_path} for s in scores}
    metrics["per_invoice"] = [
        {
            "id": s.id,
            "kind": s.kind,
            "all_correct": s.all_correct,
            "min_confidence": s.min_confidence,
            "wrong_fields": [f.name for f in s.fields if not f.correct],
            "error": s.error,
        }
        for s in scores
    ]
    info_path = args.run / "run_info.json"
    run_info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
    metrics["run_info"] = run_info

    (args.run / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    report = render_report(args.split, args.run, metrics, scores, run_info)
    (args.run / "report.md").write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
