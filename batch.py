"""
Batch mode: a folder of invoice PDFs -> one JSON per invoice + summary.csv.

    python batch.py data/dev --out runs/dev
    python batch.py data/dev --out runs/dev --threshold 0.8 --model llama3.1

For each <name>.pdf this writes:
    <out>/<name>.json          full result (extracted values, per-field
                               confidence, quotes, grounding, timing, path)
    <out>/<name>.source.txt    the text the models saw (text layer or OCR)
and one <out>/summary.csv with:
    file, path_taken, overall_confidence, routed_to_human, seconds,
    grounding_checked, grounding_failed, checks_failed,
    arithmetic_flag (amounts on the document do not add up), error

--resume skips PDFs that already have a JSON in <out>.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from src.pipeline import DEFAULT_MODEL, DEFAULT_THRESHOLD, InvoiceResult, process_invoice

SUMMARY_FIELDS = [
    "file",
    "path_taken",
    "overall_confidence",
    "routed_to_human",
    "seconds",
    "grounding_checked",
    "grounding_failed",
    "checks_failed",
    "arithmetic_flag",
    "error",
]


def summary_row(r: InvoiceResult) -> dict:
    return {
        "file": r.file,
        "path_taken": r.text_path or "",
        "overall_confidence": f"{r.overall_confidence:.2f}",
        "routed_to_human": "yes" if r.routed_to_human else "no",
        "seconds": f"{r.elapsed_seconds:.1f}",
        "grounding_checked": r.grounding.checked,
        "grounding_failed": r.grounding.failed,
        "checks_failed": ";".join(r.checks_failed_fields),
        "arithmetic_flag": "yes" if r.arithmetic_problems else "no",
        "error": r.error or "",
    }


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).resolve().parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _model_digest(model: str) -> str:
    try:
        import ollama

        for m in ollama.list().models:
            name = m.model or ""
            if name == model or name.split(":")[0] == model:
                return (m.digest or "")[:12]
    except Exception:  # noqa: BLE001 - metadata only
        pass
    return ""


def run_info(folder: Path, model: str, threshold: float) -> dict:
    return {
        "input_folder": folder.as_posix(),
        "model": model,
        "model_digest": _model_digest(model),
        "threshold": threshold,
        "git_commit": _git("rev-parse", "--short", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain", "--", "src", "batch.py")),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def run_batch(
    folder: Path, out: Path, model: str, threshold: float, resume: bool = False
) -> list[InvoiceResult]:
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"No PDFs found in {folder}")
    out.mkdir(parents=True, exist_ok=True)
    info = run_info(folder, model, threshold)
    info_path = out / "run_info.json"
    if resume and info_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8"))
    results: list[InvoiceResult] = []
    for i, pdf in enumerate(pdfs, 1):
        json_path = out / f"{pdf.stem}.json"
        if resume and json_path.exists():
            result = InvoiceResult.model_validate_json(json_path.read_text(encoding="utf-8"))
        else:
            result, source = process_invoice(pdf, model=model, threshold=threshold)
            json_path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
            (out / f"{pdf.stem}.source.txt").write_text(source, encoding="utf-8")
        results.append(result)
        status = "ERROR" if result.error else ("human" if result.routed_to_human else "auto")
        print(
            f"[{i}/{len(pdfs)}] {pdf.name}: {result.text_path or '-'} "
            f"conf={result.overall_confidence:.2f} -> {status} ({result.elapsed_seconds:.1f}s)",
            file=sys.stderr,
        )

    info["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    info_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        writer.writerows(summary_row(r) for r in results)

    checked = sum(r.grounding.checked for r in results)
    failed = sum(r.grounding.failed for r in results)
    hit = sum(1 for r in results if r.grounding.failed)
    auto = sum(1 for r in results if not r.routed_to_human)
    errors = sum(1 for r in results if r.error)
    print(
        f"\n{len(results)} invoices | auto-approved {auto}, to human {len(results) - auto} "
        f"(threshold {threshold}) | errors {errors}\n"
        f"Quote grounding: {failed}/{checked} quotes not found in source "
        f"({failed / checked:.1%} of checked); {hit} invoices affected"
        if checked
        else "Quote grounding: nothing checked",
        file=sys.stderr,
    )
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("folder", type=Path, help="folder containing invoice PDFs")
    ap.add_argument("--out", "-o", type=Path, required=True, help="output folder")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    run_batch(args.folder, args.out, args.model, args.threshold, args.resume)
    return 0


if __name__ == "__main__":
    sys.exit(main())
