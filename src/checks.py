"""
Deterministic checks that do not rely on the LLM.

The verifier is an LLM judging an LLM; on the dev set it gave 0.8-1.0
confidence to values with a single mistyped digit. Invoices carry their own
redundancy, so we check it directly:

  arithmetic   quantity x unit price = line total (to the cent);
               line totals sum to the subtotal; subtotal + tax = total.
  presence     subtotal, total and every unit price / line total must appear
               as a number somewhere in the source text (any common
               thousands/decimal convention).
  dates        the extracted date must be printed in the source.

A failed check caps the confidence of the fields involved at CHECK_CAP, which
is below every auto-approval threshold, and is recorded on the field.

Separately, normalise_dates() runs on the extractor output BEFORE the
verifier: numeric dates such as 05/09/2024 are ambiguous, so we decide the
document's day/month order from its own dates (a part > 12 settles it) or,
failing that, from the currency (USD -> month first, otherwise day first), and
swap an extracted date that only matches the other order.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from src.schemas import ExtractedInvoice, VerifiedInvoice

CHECK_CAP = 0.5
CENT = Decimal("0.01")

_NUM_TOKEN = re.compile(r"\d(?:[\d.,'’]| (?=\d))*")
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)")
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------
# Numbers in the source
# --------------------------------------------------------------------------


def _parse_variants(s: str) -> set[Decimal]:
    s = s.replace("'", "").replace("’", "").strip(".,")
    out: set[Decimal] = set()
    for thousands, decimal in ((",", "."), (".", ",")):
        t = s.replace(thousands, "").replace(decimal, ".")
        if t.count(".") > 1:
            continue
        try:
            out.add(Decimal(t))
        except InvalidOperation:
            pass
    return out


def source_numbers(text: str) -> set[Decimal]:
    """Every number that can be read from the text, under either convention.

    A run like "2 129,00" may be one French-formatted number or two columns,
    so every contiguous group of space-separated parts is tried.
    """
    numbers: set[Decimal] = set()
    for token in _NUM_TOKEN.findall(text):
        parts = token.split(" ")
        for i in range(len(parts)):
            for j in range(i + 1, min(len(parts), i + 4) + 1):
                numbers |= _parse_variants("".join(parts[i:j]))
    return numbers


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------


def day_first(source: str, currency: str | None) -> bool:
    """Does this document write numeric dates day/month/year?"""
    for a, b, _ in _NUMERIC_DATE.findall(source):
        if int(a) > 12:
            return True
        if int(b) > 12:
            return False
    return (currency or "").upper() != "USD"


def _numeric_dates(source: str, dayfirst: bool) -> set[date]:
    found = set()
    for a, b, y in _NUMERIC_DATE.findall(source):
        d, m = (int(a), int(b)) if dayfirst else (int(b), int(a))
        try:
            found.add(date(int(y), m, d))
        except ValueError:
            pass
    for y, m, d in _ISO_DATE.findall(source):
        try:
            found.add(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return found


def _textual_forms(d: date) -> list[str]:
    forms = []
    for month in (d.strftime("%B"), d.strftime("%b")):
        forms += [
            f"{d.day} {month} {d.year}",
            f"{d.day:02d} {month} {d.year}",
            f"{month} {d.day}, {d.year}",
            f"{month} {d.day:02d}, {d.year}",
        ]
    return [f.casefold() for f in forms]


def date_in_source(d: date, source: str, dayfirst: bool) -> bool:
    if d in _numeric_dates(source, dayfirst):
        return True
    flat = _WS.sub(" ", source.casefold())
    return any(f in flat for f in _textual_forms(d))


def normalise_dates(inv: ExtractedInvoice, source: str) -> tuple[ExtractedInvoice, list[str]]:
    """Swap day/month on dates that only match the opposite convention."""
    dayfirst = day_first(source, inv.currency)
    notes = []
    updates = {}
    for name in ("invoice_date", "due_date"):
        d = getattr(inv, name)
        if d is None or date_in_source(d, source, dayfirst):
            continue
        try:
            swapped = date(d.year, d.day, d.month)
        except ValueError:
            continue
        if date_in_source(swapped, source, dayfirst):
            updates[name] = swapped
            notes.append(
                f"{name}: {d} -> {swapped} (document uses "
                f"{'day/month' if dayfirst else 'month/day'} order)"
            )
    return (inv.model_copy(update=updates) if updates else inv), notes


# --------------------------------------------------------------------------
# Consistency checks
# --------------------------------------------------------------------------


def arithmetic_checks(inv: ExtractedInvoice) -> dict[str, list[str]]:
    """field name -> arithmetic inconsistencies in the extracted amounts.

    On an invoice whose amounts were copied correctly, any failure here means
    the document itself does not add up (an error or an altered invoice).
    """
    problems: dict[str, list[str]] = {}

    def flag(field: str, msg: str) -> None:
        problems.setdefault(field, []).append(msg)

    for n, item in enumerate(inv.line_items, 1):
        expected = (item.quantity * item.unit_price).quantize(CENT, ROUND_HALF_UP)
        if abs(expected - item.total) > CENT:
            flag(
                "line_items",
                f"item {n}: {item.quantity} x {item.unit_price} = {expected}, not {item.total}",
            )
    if inv.line_items:
        items_sum = sum((i.total for i in inv.line_items), Decimal(0))
        if abs(items_sum - inv.subtotal) > CENT:
            msg = f"line totals sum to {items_sum}, subtotal is {inv.subtotal}"
            flag("line_items", msg)
            # A line that fails its own arithmetic already explains the
            # mismatch; only blame the subtotal when every line is consistent.
            if len(problems.get("line_items", [])) == 1:
                flag("subtotal", msg)
    tax = inv.tax or Decimal(0)
    if abs(inv.subtotal + tax - inv.total) > CENT:
        msg = f"subtotal {inv.subtotal} + tax {tax} != total {inv.total}"
        for f in ("subtotal", "tax", "total"):
            flag(f, msg)
    return problems


def arithmetic_problems(inv: ExtractedInvoice) -> list[str]:
    """Distinct arithmetic inconsistencies, in order."""
    seen: list[str] = []
    for msgs in arithmetic_checks(inv).values():
        seen += [m for m in msgs if m not in seen]
    return seen


def run_checks(inv: ExtractedInvoice, source: str) -> dict[str, list[str]]:
    """field name -> list of failed checks (arithmetic, presence, dates)."""
    problems = arithmetic_checks(inv)

    def flag(field: str, msg: str) -> None:
        problems.setdefault(field, []).append(msg)

    numbers = source_numbers(source)
    for f in ("subtotal", "total"):
        if getattr(inv, f) not in numbers:
            flag(f, f"{getattr(inv, f)} does not appear in the source")
    for n, item in enumerate(inv.line_items, 1):
        for attr in ("unit_price", "total"):
            if getattr(item, attr) not in numbers:
                flag("line_items", f"item {n} {attr} {getattr(item, attr)} not in the source")

    dayfirst = day_first(source, inv.currency)
    for f in ("invoice_date", "due_date"):
        d = getattr(inv, f)
        if d is not None and not date_in_source(d, source, dayfirst):
            flag(f, f"{d} is not printed in the source")
    return problems


def apply_checks(verified: VerifiedInvoice, source: str) -> VerifiedInvoice:
    problems = run_checks(verified.invoice, source)
    updated = []
    for conf in verified.confidences:
        conf = conf.model_copy()
        if conf.field_name in problems:
            conf.check_failures = problems[conf.field_name]
            if conf.confidence > CHECK_CAP:
                if conf.original_confidence is None:
                    conf.original_confidence = conf.confidence
                conf.confidence = CHECK_CAP
        updated.append(conf)
    overall = min((c.confidence for c in updated), default=0.0)
    return verified.model_copy(update={"confidences": updated, "overall_confidence": overall})
