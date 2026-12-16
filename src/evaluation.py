"""
Scoring pipeline output against ground truth.

Comparison rules (applied identically to prediction and truth):

- Text fields (vendor_name): NFKC, case-folded, whitespace collapsed, commas
  and semicolons treated as spaces, trailing full stop dropped.
- vendor_address: as above, and all other punctuation removed, so a line
  break versus ", " between address lines does not matter.
- invoice_number: case-folded, whitespace removed, a leading "#" dropped
  (it is a label on some layouts, not part of the number).
- Dates: compared as dates (both sides are already ISO-parsed by Pydantic).
- Money and quantities: Decimal equality (1500 == 1500.00).
- tax: null and 0 are equivalent (no tax line means zero tax).
- currency: ISO code, upper-cased and stripped.
- line_items: matched by description similarity, not position (greedy
  best-match on difflib ratio, minimum 0.6). The field is correct only if
  both sides have the same number of items and every matched pair has a
  description similarity of at least 0.9 and exactly equal quantity, unit
  price and line total.

An invoice whose processing failed (no output) counts every field as wrong.
"""

from __future__ import annotations

import difflib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

from src.schemas import CANONICAL_FIELDS, ExtractedInvoice, LineItem

THRESHOLDS = (0.7, 0.8, 0.9)
AMOUNT_FIELDS = ("line_items", "subtotal", "tax", "total")
MATCH_MIN = 0.6
DESC_OK = 0.9

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]")


def norm_text(value: str | None) -> str | None:
    if value is None:
        return None
    s = unicodedata.normalize("NFKC", value).casefold()
    s = re.sub(r"[,;\n]", " ", s)
    s = _WS.sub(" ", s).strip()
    return s.rstrip(".").strip() or None


def norm_address(value: str | None) -> str | None:
    s = norm_text(value)
    if s is None:
        return None
    return _WS.sub(" ", _PUNCT.sub(" ", s)).strip() or None


def norm_invoice_number(value: str | None) -> str | None:
    if value is None:
        return None
    s = _WS.sub("", unicodedata.normalize("NFKC", value).casefold())
    return s.lstrip("#") or None


def norm_currency(value: str | None) -> str | None:
    return value.strip().upper() if value else None


def norm_tax(value: Decimal | None) -> Decimal:
    return value if value is not None else Decimal(0)


def desc_similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm_text(a) or "", norm_text(b) or "").ratio()


def match_line_items(pred: list[LineItem], truth: list[LineItem]) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching on description similarity."""
    pairs = sorted(
        (
            (desc_similarity(p.description, t.description), i, j)
            for i, p in enumerate(pred)
            for j, t in enumerate(truth)
        ),
        reverse=True,
    )
    used_p: set[int] = set()
    used_t: set[int] = set()
    matches = []
    for sim, i, j in pairs:
        if sim < MATCH_MIN:
            break
        if i in used_p or j in used_t:
            continue
        used_p.add(i)
        used_t.add(j)
        matches.append((i, j, sim))
    return matches


@dataclass
class LineItemScore:
    correct: bool
    n_pred: int
    n_truth: int
    n_items_correct: int
    detail: str


def score_line_items(pred: list[LineItem], truth: list[LineItem]) -> LineItemScore:
    matches = match_line_items(pred, truth)
    good = 0
    problems = []
    for i, j, sim in matches:
        p, t = pred[i], truth[j]
        ok = (
            sim >= DESC_OK
            and p.quantity == t.quantity
            and p.unit_price == t.unit_price
            and p.total == t.total
        )
        good += ok
        if not ok:
            problems.append(
                f"item '{t.description[:40]}': got qty={p.quantity} unit={p.unit_price} "
                f"total={p.total} (desc sim {sim:.2f}), expected qty={t.quantity} "
                f"unit={t.unit_price} total={t.total}"
            )
    if len(pred) != len(truth):
        problems.insert(0, f"{len(pred)} items extracted, {len(truth)} expected")
    unmatched = len(truth) - len(matches)
    if unmatched and len(pred) == len(truth):
        problems.insert(0, f"{unmatched} items could not be matched by description")
    correct = len(pred) == len(truth) and good == len(truth)
    return LineItemScore(correct, len(pred), len(truth), good, "; ".join(problems))


def compare_field(name: str, pred: ExtractedInvoice, truth: ExtractedInvoice) -> tuple[bool, str]:
    """(correct, human-readable detail when wrong)."""
    if name == "line_items":
        s = score_line_items(pred.line_items, truth.line_items)
        return s.correct, s.detail
    p, t = getattr(pred, name), getattr(truth, name)
    if name == "vendor_name":
        ok = norm_text(p) == norm_text(t)
    elif name == "vendor_address":
        ok = norm_address(p) == norm_address(t)
    elif name == "invoice_number":
        ok = norm_invoice_number(p) == norm_invoice_number(t)
    elif name == "currency":
        ok = norm_currency(p) == norm_currency(t)
    elif name == "tax":
        ok = norm_tax(p) == norm_tax(t)
    else:  # dates and money
        ok = p == t
    return ok, "" if ok else f"got {p!r}, expected {t!r}"


# --------------------------------------------------------------------------
# Per-invoice and aggregate scoring
# --------------------------------------------------------------------------


@dataclass
class FieldOutcome:
    name: str
    correct: bool
    confidence: float
    detail: str = ""
    predicted: str | None = None
    expected: str | None = None
    quote: str | None = None
    reason: str | None = None
    grounded: bool | None = None


@dataclass
class InvoiceScore:
    id: str
    kind: str  # text / scanned (from the manifest)
    text_path: str | None
    error: str | None
    fields: list[FieldOutcome]
    grounding_checked: int = 0
    grounding_failed: int = 0
    grounding_failed_fields: list[str] = field(default_factory=list)
    seconds: float = 0.0
    tamper_type: str = ""  # planted arithmetic inconsistency, from the manifest
    arithmetic_flag: bool = False  # pipeline said the amounts do not add up
    strict_checked: int = 0  # quotes checked by grounding ...
    strict_failed: int = 0  # ... that are not a raw, exact substring of the source

    @property
    def tampered(self) -> bool:
        return bool(self.tamper_type)

    @property
    def all_correct(self) -> bool:
        return all(f.correct for f in self.fields)

    @property
    def min_confidence(self) -> float:
        return min((f.confidence for f in self.fields), default=0.0)

    def auto_approved(self, threshold: float) -> bool:
        return self.error is None and self.min_confidence >= threshold


def _display(name: str, inv: ExtractedInvoice) -> str:
    if name == "line_items":
        return "; ".join(
            f"{i.description} | {i.quantity} x {i.unit_price} = {i.total}" for i in inv.line_items
        )
    v = getattr(inv, name)
    return None if v is None else str(v)


def score_invoice(
    inv_id: str,
    kind: str,
    output: dict,
    truth: ExtractedInvoice,
    tamper_type: str = "",
    source: str | None = None,
) -> InvoiceScore:
    score = _score_fields(inv_id, kind, output, truth)
    score.tamper_type = tamper_type
    score.arithmetic_flag = bool(output.get("arithmetic_problems"))
    if source is not None and output.get("result"):
        # The pipeline grounds quotes with a normalised match. Also count how
        # many would fail a strict, raw exact-substring test.
        for c in output["result"]["confidences"]:
            if c.get("grounded") is None:
                continue
            score.strict_checked += 1
            quote = c.get("supporting_quote") or ""
            score.strict_failed += not (quote and quote in source)
    return score


def _score_fields(inv_id: str, kind: str, output: dict, truth: ExtractedInvoice) -> InvoiceScore:
    """`output` is a batch.py JSON (InvoiceResult) as a dict."""
    result = output.get("result")
    error = output.get("error")
    grounding = output.get("grounding") or {}
    if not result:
        fields = [
            FieldOutcome(n, False, 0.0, f"no output ({error})", None, _display(n, truth))
            for n in CANONICAL_FIELDS
        ]
        return InvoiceScore(
            inv_id,
            kind,
            output.get("text_path"),
            error or "no result",
            fields,
            seconds=output.get("elapsed_seconds", 0.0),
        )
    pred = ExtractedInvoice.model_validate(result["invoice"])
    confs = {c["field_name"]: c for c in result["confidences"]}
    fields = []
    for n in CANONICAL_FIELDS:
        ok, detail = compare_field(n, pred, truth)
        c = confs.get(n, {})
        fields.append(
            FieldOutcome(
                name=n,
                correct=ok,
                confidence=float(c.get("confidence", 0.0)),
                detail=detail,
                predicted=_display(n, pred),
                expected=_display(n, truth),
                quote=c.get("supporting_quote"),
                reason=c.get("reason"),
                grounded=c.get("grounded"),
            )
        )
    return InvoiceScore(
        inv_id,
        kind,
        output.get("text_path"),
        None,
        fields,
        grounding_checked=grounding.get("checked", 0),
        grounding_failed=grounding.get("failed", 0),
        grounding_failed_fields=grounding.get("failed_fields", []),
        seconds=output.get("elapsed_seconds", 0.0),
    )


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for k successes out of n."""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "rate": (k / n) if n else None,
        "ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None,
    }


def aggregate(scores: list[InvoiceScore], thresholds=THRESHOLDS) -> dict:
    n = len(scores)
    out: dict = {"n_invoices": n}
    out["processing_errors"] = sum(1 for s in scores if s.error)
    out["per_field_accuracy"] = {
        name: rate(sum(1 for s in scores for f in s.fields if f.name == name and f.correct), n)
        for name in CANONICAL_FIELDS
    }
    all_fields = [f for s in scores for f in s.fields]
    out["field_accuracy_overall"] = rate(sum(f.correct for f in all_fields), len(all_fields))
    out["invoice_accuracy"] = rate(sum(s.all_correct for s in scores), n)

    out["thresholds"] = {}
    for t in thresholds:
        auto = [s for s in scores if s.auto_approved(t)]
        wrong = [f for s in scores for f in s.fields if not f.correct]
        caught = [f for f in wrong if f.confidence < t]
        missed = [f for f in wrong if f.confidence >= t]
        out["thresholds"][str(t)] = {
            "auto_approved": len(auto),
            "sent_to_human": n - len(auto),
            "coverage": rate(len(auto), n),
            "precision": rate(sum(s.all_correct for s in auto), len(auto)),
            "auto_approved_with_error": sum(1 for s in auto if not s.all_correct),
            "wrong_fields": len(wrong),
            "errors_caught": len(caught),
            "errors_missed": len(missed),
            "catch_rate": rate(len(caught), len(wrong)),
            "correct_fields_flagged": sum(1 for f in all_fields if f.correct and f.confidence < t),
        }
    checked = sum(s.grounding_checked for s in scores)
    failed = sum(s.grounding_failed for s in scores)
    by_field: dict[str, int] = {}
    for s in scores:
        for name in s.grounding_failed_fields:
            by_field[name] = by_field.get(name, 0) + 1
    out["grounding"] = {
        "quotes_checked": checked,
        "quotes_not_found": failed,
        "rate": (failed / checked) if checked else None,
        "invoices_affected": sum(1 for s in scores if s.grounding_failed),
        "by_field": dict(sorted(by_field.items(), key=lambda kv: -kv[1])),
    }
    # Did zeroing ungrounded confidences hit wrong values or right ones?
    ungrounded = [f for f in all_fields if f.grounded is False]
    out["grounding"]["zeroed_fields_that_were_wrong"] = sum(1 for f in ungrounded if not f.correct)
    out["grounding"]["zeroed_fields_that_were_correct"] = sum(1 for f in ungrounded if f.correct)
    strict_checked = sum(s.strict_checked for s in scores)
    strict_failed = sum(s.strict_failed for s in scores)
    out["grounding"]["strict_exact_substring"] = {
        "quotes_checked": strict_checked,
        "quotes_not_found": strict_failed,
        "rate": (strict_failed / strict_checked) if strict_checked else None,
    }

    tampered = [s for s in scores if s.tampered]
    clean = [s for s in scores if not s.tampered and not s.error]
    out["tampering"] = {
        "n_tampered": len(tampered),
        "flagged_by_arithmetic_check": rate(
            sum(s.arithmetic_flag for s in tampered), len(tampered)
        ),
        "clean_invoices_flagged": rate(sum(s.arithmetic_flag for s in clean), len(clean)),
        # A flag on a clean document is right to fire when the extraction got
        # an amount wrong; it is a false alarm only if every amount was correct.
        "clean_flagged_amounts_correct": sum(
            1
            for s in clean
            if s.arithmetic_flag and all(f.correct for f in s.fields if f.name in AMOUNT_FIELDS)
        ),
        "sent_to_human": {
            str(t): rate(sum(not s.auto_approved(t) for s in tampered), len(tampered))
            for t in thresholds
        },
        "by_invoice": [
            {
                "id": s.id,
                "kind": s.kind,
                "tamper_type": s.tamper_type,
                "arithmetic_flag": s.arithmetic_flag,
                "min_confidence": s.min_confidence,
                "error": s.error,
            }
            for s in tampered
        ],
    }
    out["mean_seconds_per_invoice"] = (sum(s.seconds for s in scores) / n) if n else None
    return out


def missed_errors(scores: list[InvoiceScore], threshold: float) -> list[dict]:
    """Wrong fields the verifier was confident about, worst first."""
    rows = []
    for s in scores:
        for f in s.fields:
            if not f.correct and f.confidence >= threshold:
                rows.append(
                    {
                        "id": s.id,
                        "kind": s.kind,
                        "field": f.name,
                        "confidence": f.confidence,
                        "predicted": f.predicted,
                        "expected": f.expected,
                        "detail": f.detail,
                        "quote": f.quote,
                        "reason": f.reason,
                        "invoice_auto_approved": s.auto_approved(threshold),
                    }
                )
    return sorted(rows, key=lambda r: (-r["invoice_auto_approved"], -r["confidence"], r["id"]))


def caught_errors(scores: list[InvoiceScore], threshold: float) -> list[dict]:
    rows = []
    for s in scores:
        for f in s.fields:
            if not f.correct and f.confidence < threshold and not s.error:
                rows.append(
                    {
                        "id": s.id,
                        "kind": s.kind,
                        "field": f.name,
                        "confidence": f.confidence,
                        "predicted": f.predicted,
                        "expected": f.expected,
                        "quote": f.quote,
                        "reason": f.reason,
                        "grounded": f.grounded,
                    }
                )
    return rows
