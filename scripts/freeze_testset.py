"""
Freeze (or verify) the held-out test set.

    python scripts/freeze_testset.py           # write data/test_set.sha256
    python scripts/freeze_testset.py --check   # exit 1 if data/test changed

The digest file lists the SHA-256 of every file in data/test plus one combined
digest over that list. The evaluation harness refuses to score the test split
if the check fails, so test results always refer to the frozen set.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = ROOT / "data" / "test"
DIGEST_FILE = ROOT / "data" / "test_set.sha256"


def file_digests(folder: Path = TEST_DIR) -> list[tuple[str, str]]:
    rows = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        rows.append((hashlib.sha256(path.read_bytes()).hexdigest(), rel))
    return rows


def combined(rows: list[tuple[str, str]]) -> str:
    listing = "".join(f"{h}  {name}\n" for h, name in rows)
    return hashlib.sha256(listing.encode()).hexdigest()


def render(rows: list[tuple[str, str]]) -> str:
    body = "".join(f"{h}  {name}\n" for h, name in rows)
    return f"# combined {combined(rows)}\n{body}"


def recorded_hash(path: Path = DIGEST_FILE) -> str:
    first = path.read_text(encoding="utf-8").splitlines()[0]
    return first.split()[-1]


def check() -> bool:
    if not DIGEST_FILE.exists():
        print(f"No digest file at {DIGEST_FILE}", file=sys.stderr)
        return False
    actual = render(file_digests())
    expected = DIGEST_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
    if actual != expected:
        print("Test set does NOT match the frozen digest.", file=sys.stderr)
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.check:
        ok = check()
        print("test set OK" if ok else "test set CHANGED")
        return 0 if ok else 1
    rows = file_digests()
    DIGEST_FILE.write_text(render(rows), encoding="utf-8", newline="\n")
    print(f"Froze {len(rows)} files. Combined SHA-256: {combined(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
