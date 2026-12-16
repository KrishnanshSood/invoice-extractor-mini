"""
Reproduce the README numbers.

    python reproduce.py            # re-score the committed runs (seconds, no LLM)
    python reproduce.py --rerun    # re-run the models on dev and test first

Default: verifies the frozen test set and re-scores runs/dev and runs/test,
rewriting their report.md / metrics.json from the committed per-invoice
outputs. --rerun regenerates nothing; it runs batch.py on data/dev and
data/test into runs/rerun_dev and runs/rerun_test (needs Ollama with
llama3.1 and Tesseract) and scores those. LLM output can vary slightly
between machines, so a rerun may not match the committed numbers exactly.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

PY = sys.executable


def run(*args: str) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run([PY, *args], check=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--rerun", action="store_true", help="run the models again (slow)")
    args = ap.parse_args()

    run("scripts/freeze_testset.py", "--check")
    runs = {"dev": "runs/dev", "test": "runs/test"}
    if args.rerun:
        runs = {"dev": "runs/rerun_dev", "test": "runs/rerun_test"}
        for split, out in runs.items():
            run("batch.py", f"data/{split}", "--out", out)
    for split, out in runs.items():
        run("scripts/evaluate.py", "--split", split, "--run", out)
    print(f"\nReports: {runs['dev']}/report.md and {runs['test']}/report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
