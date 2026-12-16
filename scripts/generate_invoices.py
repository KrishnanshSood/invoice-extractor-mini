"""
Synthetic invoice generator with exact ground truth.

    python scripts/generate_invoices.py --split dev  --out data/dev
    python scripts/generate_invoices.py --split test --out data/test

Every invoice is rendered to <id>.pdf and its exact ground truth is written to
<id>.truth.json (validated against src.schemas.ExtractedInvoice). A manifest.csv
records the template, locale profile and whether the document is a "scanned"
image-only PDF.

Templates are split by layout: the dev templates are the only ones anyone looks
at while tuning prompts; the test templates are held out, so the test set
measures generalisation to layouts the prompts were never tuned on.

Output is deterministic for a given --seed (reportlab invariant mode, seeded
Faker / random / numpy), so the frozen test set can be regenerated and
re-hashed to prove it has not changed.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from faker import Faker
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.schemas import ExtractedInvoice  # noqa: E402

CENT = Decimal("0.01")

DEV_TEMPLATES = ["classic", "modern", "minimal", "letterhead"]
TEST_TEMPLATES = ["boxed", "receipt", "grid", "sidebar"]
SPLIT_TEMPLATES = {"dev": DEV_TEMPLATES, "test": TEST_TEMPLATES}

# --------------------------------------------------------------------------
# Locale profiles: currency, number format, date formats, tax regime.
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    name: str
    locale: str
    currency: str
    symbol: str
    symbol_after: bool
    thousands: str
    decimal: str
    date_formats: tuple[str, ...]
    tax_label: str
    tax_rates: tuple[str, ...]
    page: tuple[float, float]
    split_tax: tuple[tuple[str, str], ...] = ()  # e.g. CGST + SGST
    indian_grouping: bool = False
    currency_note: bool = False  # print "All amounts in XXX"


PROFILES = [
    Profile(
        "US",
        "en_US",
        "USD",
        "$",
        False,
        ",",
        ".",
        ("%m/%d/%Y", "%B %d, %Y", "%b %d, %Y"),
        "Sales Tax",
        ("6.25", "7", "8.25"),
        letter,
    ),
    Profile(
        "UK",
        "en_GB",
        "GBP",
        "£",
        False,
        ",",
        ".",
        ("%d/%m/%Y", "%d %B %Y", "%d %b %Y"),
        "VAT",
        ("20",),
        A4,
    ),
    Profile("DE", "de_DE", "EUR", "€", True, ".", ",", ("%d.%m.%Y",), "MwSt.", ("19", "7"), A4),
    Profile("FR", "fr_FR", "EUR", "€", True, " ", ",", ("%d/%m/%Y",), "TVA", ("20", "10"), A4),
    Profile(
        "IN",
        "en_IN",
        "INR",
        "Rs.",
        False,
        ",",
        ".",
        ("%d-%m-%Y", "%d %b %Y"),
        "GST",
        ("18",),
        A4,
        split_tax=(("CGST", "9"), ("SGST", "9")),
        indian_grouping=True,
        currency_note=True,
    ),
    Profile(
        "AU",
        "en_AU",
        "AUD",
        "A$",
        False,
        ",",
        ".",
        ("%d/%m/%Y", "%d %B %Y"),
        "GST",
        ("10",),
        A4,
        currency_note=True,
    ),
    Profile(
        "CA",
        "en_CA",
        "CAD",
        "C$",
        False,
        ",",
        ".",
        ("%Y-%m-%d", "%B %d, %Y"),
        "HST",
        ("13",),
        letter,
        currency_note=True,
    ),
    Profile("CH", "de_CH", "CHF", "CHF", False, "'", ".", ("%d.%m.%Y",), "MWST", ("8.1",), A4),
]

SHORT_ITEMS = [
    "Consulting services",
    "Website maintenance",
    "Cloud hosting (monthly)",
    "UX design workshop",
    "Data migration",
    "Laptop stand",
    "USB-C docking station",
    "Office chair",
    "Printer toner cartridge",
    "Copywriting",
    "SEO audit",
    "Security review",
    "Onsite support visit",
    "Training session",
    "Logo design",
    "Translation services",
    "Bookkeeping",
    "Payroll processing",
    "Courier delivery",
    "Domain renewal",
    "SSL certificate",
    "Network switch 24-port",
    "Monitor 27 inch",
    "Software licence",
    "Project management",
    "Photography (half day)",
]

LONG_ITEMS = [
    "Annual software licence renewal for the project management suite, 25 named seats, "
    "billed upfront for the period of twelve months",
    "Quarterly preventive maintenance of air conditioning units on floors 2 and 3, "
    "including filter replacement and refrigerant check",
    "Discovery and requirements workshop with finance stakeholders, "
    "including written summary of findings and recommendations",
    "Migration of legacy customer database to managed cloud instance with "
    "validation scripts and rollback plan",
    "Design and print of trade show banners (2 x roll-up, 1 x backdrop), delivered to venue",
    "Emergency call-out for server room power fault outside business hours, "
    "engineer time and parts",
]

TERMS = ["Net 7", "Net 14", "Net 30", "Net 45", "Net 60"]


# --------------------------------------------------------------------------
# Invoice model used for rendering (superset of the ground truth).
# --------------------------------------------------------------------------


@dataclass
class Item:
    description: str
    quantity: Decimal
    unit_price: Decimal
    total: Decimal
    sku: str = ""


@dataclass
class Invoice:
    id: str
    template: str
    profile: Profile
    vendor_name: str
    vendor_lines: list[str] | None  # None -> vendor address omitted
    vendor_extra: list[str]
    customer_name: str
    customer_lines: list[str]
    invoice_number: str
    invoice_date: date
    due_date: date | None
    items: list[Item]
    subtotal: Decimal
    taxes: list[tuple[str, Decimal]]  # (label, amount); empty -> no tax
    total: Decimal
    date_fmt: str
    terms: str
    customer_id: str
    extra: dict = field(default_factory=dict)

    @property
    def tax(self) -> Decimal | None:
        if not self.taxes:
            return None
        return sum((t for _, t in self.taxes), Decimal("0"))

    def truth(self) -> ExtractedInvoice:
        return ExtractedInvoice(
            vendor_name=self.vendor_name,
            vendor_address=", ".join(self.vendor_lines) if self.vendor_lines else None,
            invoice_number=self.invoice_number,
            invoice_date=self.invoice_date,
            due_date=self.due_date,
            line_items=[
                {
                    "description": it.description,
                    "quantity": it.quantity,
                    "unit_price": it.unit_price,
                    "total": it.total,
                }
                for it in self.items
            ],
            subtotal=self.subtotal,
            tax=self.tax,
            total=self.total,
            currency=self.profile.currency,
        )

    # ---- formatting helpers -------------------------------------------
    def d(self, value: date) -> str:
        return value.strftime(self.date_fmt)

    def num(self, value: Decimal, places: int = 2) -> str:
        p = self.profile
        q = value.quantize(Decimal(1).scaleb(-places)) if places else value
        sign = "-" if q < 0 else ""
        s = f"{abs(q):f}"
        intpart, _, frac = s.partition(".")
        if p.indian_grouping and len(intpart) > 3:
            head, tail = intpart[:-3], intpart[-3:]
            groups = []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            intpart = ",".join(groups + [tail])
        else:
            groups = []
            while len(intpart) > 3:
                groups.insert(0, intpart[-3:])
                intpart = intpart[:-3]
            groups.insert(0, intpart)
            intpart = p.thousands.join(groups)
        return sign + intpart + (p.decimal + frac if frac else "")

    def money(self, value: Decimal) -> str:
        p = self.profile
        n = self.num(value)
        if p.symbol_after:
            return f"{n} {p.symbol}"
        if p.symbol.isalpha():
            return f"{p.symbol} {n}"
        return f"{p.symbol}{n}"

    def qty(self, value: Decimal) -> str:
        if value == value.to_integral_value():
            return str(int(value))
        return self.num(value, 2).rstrip("0").rstrip(self.profile.decimal)


# --------------------------------------------------------------------------
# Random invoice content
# --------------------------------------------------------------------------


def cp1252(s: str) -> str:
    """Keep text renderable with the standard PDF fonts (WinAnsi)."""
    return s.encode("cp1252", errors="replace").decode("cp1252").replace("?", "")


def make_invoice(inv_id: str, template: str, rng: random.Random, fakers: dict) -> Invoice:
    profile = rng.choice(PROFILES)
    fk: Faker = fakers[profile.locale]

    vendor_name = cp1252(fk.company())
    vendor_lines = [cp1252(x.strip()) for x in fk.address().split("\n") if x.strip()]
    if rng.random() < 0.2:
        vendor_lines = None
    vendor_extra = []
    if rng.random() < 0.7:
        vendor_extra.append(f"Tel {cp1252(fk.phone_number())}")
    if rng.random() < 0.6:
        vendor_extra.append(f"accounts@{fk.domain_name()}")
    customer_name = cp1252(fk.company())
    customer_lines = [cp1252(x.strip()) for x in fk.address().split("\n") if x.strip()]

    prefix = rng.choice(["INV-", "INV", "#", "A-", "", "RE-", "FAC-", "BL"])
    year = rng.randint(2024, 2025)
    number_style = rng.random()
    if number_style < 0.35:
        invoice_number = f"{prefix}{year}-{rng.randint(1, 9999):04d}"
    elif number_style < 0.7:
        invoice_number = f"{prefix}{rng.randint(1000, 99999)}"
    else:
        invoice_number = f"{year}/{rng.randint(1, 999):03d}"

    invoice_date = date(year, 1, 1) + timedelta(days=rng.randint(0, 333))
    terms = rng.choice(TERMS)
    due_date = invoice_date + timedelta(days=int(terms.split()[1]))
    if rng.random() < 0.25:
        due_date = None

    max_items = {"sidebar": 5, "receipt": 6}.get(template, 8)
    n_items = rng.randint(1, max_items)
    items: list[Item] = []
    used = set()
    for _ in range(n_items):
        if rng.random() < 0.22:
            desc = rng.choice(LONG_ITEMS)
        else:
            desc = rng.choice(SHORT_ITEMS)
        if desc in used:
            desc = f"{desc} - phase {len(used) + 1}"
        used.add(desc)
        if rng.random() < 0.35:
            quantity = Decimal(rng.choice(["0.5", "1.5", "2.25", "7.5", "12.5", "3.75"]))
        else:
            quantity = Decimal(rng.choice([1, 1, 1, 2, 3, 4, 5, 10, 12, 24]))
        unit_price = (Decimal(rng.randint(500, 250000)) / 100).quantize(CENT)
        if rng.random() < 0.3:
            unit_price = unit_price.to_integral_value().quantize(CENT)
        total = (quantity * unit_price).quantize(CENT, ROUND_HALF_UP)
        sku = f"{rng.choice('ABCDEFGHKLMNPRST')}{rng.randint(100, 9999)}"
        items.append(Item(desc, quantity, unit_price, total, sku))

    subtotal = sum((it.total for it in items), Decimal("0"))
    taxes: list[tuple[str, Decimal]] = []
    if rng.random() >= 0.2:
        if profile.split_tax:
            for label, rate in profile.split_tax:
                amount = (subtotal * Decimal(rate) / 100).quantize(CENT, ROUND_HALF_UP)
                taxes.append((f"{label} {rate}%", amount))
        else:
            rate = rng.choice(profile.tax_rates)
            amount = (subtotal * Decimal(rate) / 100).quantize(CENT, ROUND_HALF_UP)
            taxes.append((f"{profile.tax_label} ({rate}%)", amount))
    total = subtotal + sum((t for _, t in taxes), Decimal("0"))

    return Invoice(
        id=inv_id,
        template=template,
        profile=profile,
        vendor_name=vendor_name,
        vendor_lines=vendor_lines,
        vendor_extra=vendor_extra,
        customer_name=customer_name,
        customer_lines=customer_lines,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        due_date=due_date,
        items=items,
        subtotal=subtotal,
        taxes=taxes,
        total=total,
        date_fmt=rng.choice(profile.date_formats),
        terms=terms,
        customer_id=f"C{rng.randint(10000, 99999)}",
        extra={
            "bank": f"{rng.randint(10, 99)}-{rng.randint(1000, 9999)}-{rng.randint(10**5, 10**6)}"
        },
    )


# --------------------------------------------------------------------------
# Drawing helpers
# --------------------------------------------------------------------------


class Pen:
    def __init__(self, c: canvas.Canvas):
        self.c = c

    def t(self, x, y, s, font="Helvetica", size=10, align="left", color=colors.black):
        self.c.setFont(font, size)
        self.c.setFillColor(color)
        if align == "right":
            self.c.drawRightString(x, y, s)
        elif align == "center":
            self.c.drawCentredString(x, y, s)
        else:
            self.c.drawString(x, y, s)

    def lines(
        self, x, y, rows, font="Helvetica", size=10, leading=None, align="left", color=colors.black
    ) -> float:
        leading = leading or size * 1.3
        for row in rows:
            self.t(x, y, row, font, size, align, color)
            y -= leading
        return y

    @staticmethod
    def wrap(s, font, size, width) -> list[str]:
        return simpleSplit(s, font, size, width)

    def hline(self, x1, x2, y, width=0.5, color=colors.black):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.line(x1, y, x2, y)

    def rect(self, x, y, w, h, fill=None, stroke=colors.black, width=0.5):
        self.c.setLineWidth(width)
        self.c.setStrokeColor(stroke or colors.white)
        if fill is not None:
            self.c.setFillColor(fill)
        self.c.rect(x, y, w, h, stroke=1 if stroke else 0, fill=1 if fill is not None else 0)


def tax_rows(inv: Invoice) -> list[tuple[str, str]]:
    return [(label, inv.money(amount)) for label, amount in inv.taxes]


def currency_note(inv: Invoice) -> str | None:
    if inv.profile.currency_note:
        return f"All amounts in {inv.profile.currency}"
    return None


# --------------------------------------------------------------------------
# Dev templates
# --------------------------------------------------------------------------


def tpl_classic(c, inv: Invoice, w, h):
    p = Pen(c)
    m = 50
    p.t(m, h - 60, inv.vendor_name, "Helvetica-Bold", 16)
    p.lines(m, h - 78, (inv.vendor_lines or []) + inv.vendor_extra, size=9)
    p.t(w - m, h - 62, "INVOICE", "Helvetica-Bold", 26, "right", colors.HexColor("#888888"))
    meta = [("Invoice #:", inv.invoice_number), ("Date:", inv.d(inv.invoice_date))]
    if inv.due_date:
        meta.append(("Due Date:", inv.d(inv.due_date)))
    y = h - 90
    for k, v in meta:
        p.t(w - m - 110, y, k, "Helvetica-Bold", 9, "right")
        p.t(w - m, y, v, size=9, align="right")
        y -= 13
    y = h - 190
    p.t(m, y, "BILL TO", "Helvetica-Bold", 10)
    p.lines(m, y - 14, [inv.customer_name] + inv.customer_lines, size=9)

    y = h - 280
    cols = [m, w - m - 210, w - m - 130, w - m]
    p.rect(m, y - 4, w - 2 * m, 18, fill=colors.HexColor("#dddddd"))
    p.t(cols[0] + 4, y, "Description", "Helvetica-Bold", 9)
    p.t(cols[1] + 30, y, "Qty", "Helvetica-Bold", 9, "right")
    p.t(cols[2] + 60, y, "Unit Price", "Helvetica-Bold", 9, "right")
    p.t(cols[3] - 4, y, "Amount", "Helvetica-Bold", 9, "right")
    y -= 20
    for it in inv.items:
        rows = p.wrap(it.description, "Helvetica", 9, cols[1] - cols[0] - 10)
        p.lines(cols[0] + 4, y, rows, size=9, leading=11)
        p.t(cols[1] + 30, y, inv.qty(it.quantity), size=9, align="right")
        p.t(cols[2] + 60, y, inv.num(it.unit_price), size=9, align="right")
        p.t(cols[3] - 4, y, inv.num(it.total), size=9, align="right")
        y -= 11 * len(rows) + 5
        p.hline(m, w - m, y + 8, 0.3, colors.HexColor("#bbbbbb"))
    y -= 10
    rows = [("Subtotal", inv.money(inv.subtotal))] + tax_rows(inv)
    rows.append(("TOTAL", inv.money(inv.total)))
    for i, (k, v) in enumerate(rows):
        bold = i == len(rows) - 1
        font = "Helvetica-Bold" if bold else "Helvetica"
        p.t(w - m - 120, y, k, font, 10, "right")
        p.t(w - m - 4, y, v, font, 10, "right")
        y -= 15
    note = currency_note(inv)
    foot = [f"Payment terms: {inv.terms}", f"Bank account: {inv.extra['bank']}"]
    if note:
        foot.insert(0, note)
    p.lines(m, 90, foot, size=8, color=colors.HexColor("#555555"))


def tpl_modern(c, inv: Invoice, w, h):
    p = Pen(c)
    accent = colors.HexColor("#1f4e79")
    p.rect(0, h - 110, w, 110, fill=accent, stroke=None)
    p.t(40, h - 55, inv.vendor_name, "Helvetica-Bold", 18, color=colors.white)
    if inv.vendor_lines:
        p.t(40, h - 75, ", ".join(inv.vendor_lines), size=8, color=colors.white)
    if inv.vendor_extra:
        p.t(40, h - 88, "  |  ".join(inv.vendor_extra), size=8, color=colors.white)
    p.t(w - 40, h - 60, "Invoice", "Helvetica", 28, "right", colors.white)

    y = h - 150
    p.t(40, y, "BILLED TO", "Helvetica-Bold", 8, color=accent)
    p.lines(40, y - 14, [inv.customer_name] + inv.customer_lines, size=9)
    x2 = w / 2 + 20
    p.t(x2, y, "INVOICE NUMBER", "Helvetica-Bold", 8, color=accent)
    p.t(x2, y - 13, inv.invoice_number, size=10)
    p.t(x2, y - 34, "DATE OF ISSUE", "Helvetica-Bold", 8, color=accent)
    p.t(x2, y - 47, inv.d(inv.invoice_date), size=10)
    if inv.due_date:
        p.t(x2 + 130, y - 34, "PAYMENT DUE", "Helvetica-Bold", 8, color=accent)
        p.t(x2 + 130, y - 47, inv.d(inv.due_date), size=10)
    p.t(x2 + 130, y, "CUSTOMER ID", "Helvetica-Bold", 8, color=accent)
    p.t(x2 + 130, y - 13, inv.customer_id, size=10)

    y = h - 260
    p.hline(40, w - 40, y + 14, 1.5, accent)
    xs = [44, w - 240, w - 160, w - 44]
    p.t(xs[0], y, "Item", "Helvetica-Bold", 9, color=accent)
    p.t(xs[1] + 40, y, "Rate", "Helvetica-Bold", 9, "right", accent)
    p.t(xs[2] + 30, y, "Qty", "Helvetica-Bold", 9, "right", accent)
    p.t(xs[3], y, "Line Total", "Helvetica-Bold", 9, "right", accent)
    y -= 18
    for i, it in enumerate(inv.items):
        rows = p.wrap(it.description, "Helvetica", 9, xs[1] - xs[0] - 20)
        hrow = 12 * len(rows) + 6
        if i % 2 == 0:
            p.rect(40, y - hrow + 12, w - 80, hrow, fill=colors.HexColor("#eef3f8"), stroke=None)
        p.lines(xs[0], y, rows, size=9, leading=12)
        p.t(xs[1] + 40, y, inv.money(it.unit_price), size=9, align="right")
        p.t(xs[2] + 30, y, inv.qty(it.quantity), size=9, align="right")
        p.t(xs[3], y, inv.money(it.total), size=9, align="right")
        y -= hrow
    y -= 16
    for k, v in [("Subtotal", inv.money(inv.subtotal))] + tax_rows(inv):
        p.t(w - 150, y, k, size=10, align="right")
        p.t(w - 44, y, v, size=10, align="right")
        y -= 15
    y -= 8
    p.rect(w - 260, y - 8, 220, 24, fill=accent, stroke=None)
    p.t(w - 250, y, "Amount Due", "Helvetica-Bold", 11, color=colors.white)
    p.t(w - 48, y, inv.money(inv.total), "Helvetica-Bold", 11, "right", colors.white)
    note = currency_note(inv)
    if note:
        p.t(40, 80, note, size=8)
    p.t(40, 66, f"Terms: {inv.terms}. Thank you for your business.", size=8)


def tpl_minimal(c, inv: Invoice, w, h):
    p = Pen(c)
    f, fb = "Courier", "Courier-Bold"
    m = 60
    y = h - 70
    p.t(m, y, "TAX INVOICE", fb, 14)
    y -= 30
    meta = [("Invoice no", inv.invoice_number), ("Issued", inv.d(inv.invoice_date))]
    if inv.due_date:
        meta.append(("Due", inv.d(inv.due_date)))
    meta.append(("Terms", inv.terms))
    for k, v in meta:
        p.t(m, y, f"{k:<12}: {v}", f, 10)
        y -= 13
    y -= 14
    p.t(m, y, "To:", fb, 10)
    y = p.lines(m + 40, y, [inv.customer_name] + inv.customer_lines, f, 10, 12)
    y -= 8
    p.t(m, y, "From:", fb, 10)
    y = p.lines(
        m + 40, y, [inv.vendor_name] + (inv.vendor_lines or []) + inv.vendor_extra, f, 10, 12
    )
    y -= 18
    width = w - 2 * m
    p.t(m, y, "-" * int(width / 5.4), f, 9)
    y -= 12
    p.t(m, y, "DESCRIPTION", fb, 9)
    p.t(m + width - 190, y, "QTY", fb, 9, "right")
    p.t(m + width - 100, y, "PRICE", fb, 9, "right")
    p.t(m + width, y, "AMOUNT", fb, 9, "right")
    y -= 12
    p.t(m, y, "-" * int(width / 5.4), f, 9)
    y -= 13
    for it in inv.items:
        rows = p.wrap(it.description, f, 9, width - 230)
        p.lines(m, y, rows, f, 9, 11)
        p.t(m + width - 190, y, inv.qty(it.quantity), f, 9, "right")
        p.t(m + width - 100, y, inv.num(it.unit_price), f, 9, "right")
        p.t(m + width, y, inv.num(it.total), f, 9, "right")
        y -= 11 * len(rows) + 4
    p.t(m, y, "-" * int(width / 5.4), f, 9)
    y -= 14
    rows = [("Subtotal", inv.num(inv.subtotal))] + [(k, inv.num(v)) for k, v in inv.taxes]
    rows.append((f"Total {inv.profile.currency}", inv.num(inv.total)))
    for k, v in rows:
        p.t(m + width - 150, y, k, f, 10, "right")
        p.t(m + width, y, v, f, 10, "right")
        y -= 13


def tpl_letterhead(c, inv: Invoice, w, h):
    p = Pen(c)
    f, fb, fi = "Times-Roman", "Times-Bold", "Times-Italic"
    p.t(w / 2, h - 60, inv.vendor_name.upper(), fb, 18, "center")
    y = h - 78
    if inv.vendor_lines:
        p.t(w / 2, y, " - ".join(inv.vendor_lines), fi, 10, "center")
        y -= 13
    if inv.vendor_extra:
        p.t(w / 2, y, "   ".join(inv.vendor_extra), f, 9, "center")
        y -= 13
    p.hline(60, w - 60, y - 4, 1.2)
    p.t(w / 2, y - 40, "Invoice", fb, 20, "center")
    y -= 80
    p.t(70, y, "Invoiced to:", fb, 11)
    p.lines(70, y - 15, [inv.customer_name] + inv.customer_lines, f, 11, 14)
    meta = [("Number", inv.invoice_number), ("Invoice date", inv.d(inv.invoice_date))]
    if inv.due_date:
        meta.append(("Payment due by", inv.d(inv.due_date)))
    yy = y
    for k, v in meta:
        p.t(w - 220, yy, k, fb, 11)
        p.t(w - 70, yy, v, f, 11, "right")
        yy -= 15
    y -= 100
    p.hline(70, w - 70, y + 14, 0.6)
    p.t(70, y, "Particulars", fb, 11)
    p.t(w - 70, y, "Amount", fb, 11, "right")
    y -= 8
    p.hline(70, w - 70, y, 0.6)
    y -= 16
    for it in inv.items:
        rows = p.wrap(it.description, f, 11, w - 260)
        y = p.lines(80, y, rows, f, 11, 13)
        p.t(96, y, f"{inv.qty(it.quantity)} x {inv.money(it.unit_price)}", fi, 10)
        p.t(w - 70, y, inv.money(it.total), f, 11, "right")
        y -= 20
    p.hline(w - 260, w - 70, y + 8, 0.6)
    y -= 8
    rows = [("Sub-total", inv.money(inv.subtotal))] + tax_rows(inv)
    rows.append(("Total payable", inv.money(inv.total)))
    for i, (k, v) in enumerate(rows):
        font = fb if i == len(rows) - 1 else f
        p.t(w - 250, y, k, font, 11)
        p.t(w - 70, y, v, font, 11, "right")
        y -= 15
    note = currency_note(inv)
    tail = [f"Settlement terms: {inv.terms}"]
    if note:
        tail.append(note)
    p.lines(70, 80, tail, fi, 9)


# --------------------------------------------------------------------------
# Held-out test templates
# --------------------------------------------------------------------------


def tpl_boxed(c, inv: Invoice, w, h):
    p = Pen(c)
    m = 36
    small, f, fb = 7, "Helvetica", "Helvetica-Bold"
    # vendor box
    p.rect(m, h - 150, w / 2 - m - 10, 110)
    p.t(m + 8, h - 56, "SUPPLIER", fb, small)
    y = p.lines(m + 8, h - 72, [inv.vendor_name], fb, 11)
    p.lines(m + 8, y, (inv.vendor_lines or []) + inv.vendor_extra, f, 8, 10)
    # meta grid
    gx, gw = w / 2 + 10, w / 2 - m - 10
    due = inv.d(inv.due_date) if inv.due_date else "-"
    cells = [
        ("Document No.", inv.invoice_number),
        ("Document date", inv.d(inv.invoice_date)),
        ("Due", due),
        ("Currency", inv.profile.currency),
    ]
    for i, (k, v) in enumerate(cells):
        cx = gx + (i % 2) * gw / 2
        cy = h - 40 - (i // 2 + 1) * 40
        p.rect(cx, cy, gw / 2, 40)
        p.t(cx + 6, cy + 28, k, f, small, color=colors.HexColor("#666666"))
        p.t(cx + 6, cy + 10, v, fb, 10)
    p.t(gx, h - 140, "INVOICE", fb, 18)
    # customer box
    p.rect(m, h - 250, w / 2 - m - 10, 88)
    p.t(m + 8, h - 175, "CUSTOMER", fb, small)
    p.lines(m + 8, h - 190, [inv.customer_name] + inv.customer_lines, f, 9, 11)
    p.rect(gx, h - 250, gw, 88)
    p.t(gx + 8, h - 175, "CUSTOMER NO.", fb, small)
    p.t(gx + 8, h - 190, inv.customer_id, f, 10)
    p.t(gx + 8, h - 215, "PAYMENT TERMS", fb, small)
    p.t(gx + 8, h - 230, inv.terms, f, 10)
    # items
    y = h - 280
    xs = [m, m + 60, w - m - 210, w - m - 140, w - m - 70, w - m]
    p.rect(m, y - 6, w - 2 * m, 20, fill=colors.HexColor("#f0f0f0"))
    for x, label, al in [
        (xs[0] + 4, "Art. no.", "left"),
        (xs[1] + 4, "Description", "left"),
        (xs[3] - 6, "Quantity", "right"),
        (xs[4] - 6, "Unit price", "right"),
        (xs[5] - 6, "Net amount", "right"),
    ]:
        p.t(x, y, label, fb, 8, al)
    y -= 6
    for it in inv.items:
        rows = p.wrap(it.description, f, 8, xs[2] - xs[1] + 20)
        hrow = 10 * len(rows) + 8
        p.rect(m, y - hrow, w - 2 * m, hrow)
        ty = y - 12
        p.t(xs[0] + 4, ty, it.sku, f, 8)
        p.lines(xs[1] + 4, ty, rows, f, 8, 10)
        p.t(xs[3] - 6, ty, inv.qty(it.quantity), f, 8, "right")
        p.t(xs[4] - 6, ty, inv.num(it.unit_price), f, 8, "right")
        p.t(xs[5] - 6, ty, inv.num(it.total), f, 8, "right")
        y -= hrow
    # totals box
    rows = [("Net total", inv.money(inv.subtotal))] + tax_rows(inv)
    rows.append(("Gross total", inv.money(inv.total)))
    bh = 16 * len(rows) + 8
    p.rect(w - m - 220, y - 14 - bh, 220, bh)
    ty = y - 28
    for i, (k, v) in enumerate(rows):
        font = fb if i == len(rows) - 1 else f
        p.t(w - m - 212, ty, k, font, 9)
        p.t(w - m - 8, ty, v, font, 9, "right")
        ty -= 16
    p.t(m, 50, f"Bank details: {inv.extra['bank']}", f, 7)


def tpl_receipt(c, inv: Invoice, w, h):
    p = Pen(c)
    f, fb = "Helvetica", "Helvetica-Bold"
    cx = w / 2
    colw = 260
    left, right = cx - colw / 2, cx + colw / 2
    p.rect(
        left - 20,
        60,
        colw + 40,
        h - 120,
        fill=colors.HexColor("#fbfbf5"),
        stroke=colors.HexColor("#cccccc"),
    )
    y = h - 100
    p.t(cx, y, inv.vendor_name, fb, 13, "center")
    y -= 15
    for line in (inv.vendor_lines or []) + inv.vendor_extra:
        p.t(cx, y, line, f, 8, "center")
        y -= 10
    y -= 10
    p.t(cx, y, "* * *  BILL  * * *", fb, 10, "center")
    y -= 20
    meta = [("Bill No.", inv.invoice_number), ("Issued", inv.d(inv.invoice_date))]
    if inv.due_date:
        meta.append(("Pay by", inv.d(inv.due_date)))
    meta.append(("Customer", inv.customer_name))
    for k, v in meta:
        p.t(left, y, k, f, 9)
        p.t(right, y, v, fb, 9, "right")
        y -= 12
    y -= 6
    p.t(cx, y, "." * 70, f, 8, "center")
    y -= 14
    for it in inv.items:
        y = p.lines(left, y, p.wrap(it.description, f, 9, colw), f, 9, 11)
        p.t(left + 12, y, f"{inv.qty(it.quantity)} @ {inv.num(it.unit_price)}", f, 8)
        p.t(right, y, inv.num(it.total), f, 9, "right")
        y -= 15
    p.t(cx, y, "." * 70, f, 8, "center")
    y -= 14
    rows = [("Items total", inv.num(inv.subtotal))] + [(k, inv.num(v)) for k, v in inv.taxes]
    for k, v in rows:
        p.t(left, y, k, f, 9)
        p.t(right, y, v, f, 9, "right")
        y -= 12
    y -= 4
    p.t(left, y, f"TO PAY ({inv.profile.currency})", fb, 11)
    p.t(right, y, inv.money(inv.total), fb, 11, "right")
    y -= 30
    p.t(cx, y, "Thank you!", f, 9, "center")


def tpl_grid(c, inv: Invoice, w, h):
    p = Pen(c)
    f, fb = "Helvetica", "Helvetica-Bold"
    m = 45
    teal = colors.HexColor("#0f766e")
    c.setFillColor(teal)
    c.circle(m + 22, h - 70, 22, stroke=0, fill=1)
    p.t(m + 22, h - 75, inv.vendor_name[:1], fb, 16, "center", colors.white)
    p.t(w - m, h - 58, inv.vendor_name, fb, 14, "right")
    p.lines(w - m, h - 74, (inv.vendor_lines or []) + inv.vendor_extra, f, 8, 10, "right")
    p.t(m, h - 140, "Statement / Invoice", fb, 16, color=teal)
    # 4-column meta grid
    y = h - 185
    headers = ["Invoice No", "Issue Date", "Due Date", "Customer ID"]
    vals = [
        inv.invoice_number,
        inv.d(inv.invoice_date),
        inv.d(inv.due_date) if inv.due_date else "-",
        inv.customer_id,
    ]
    cw = (w - 2 * m) / 4
    for i, (k, v) in enumerate(zip(headers, vals, strict=True)):
        p.rect(m + i * cw, y - 12, cw, 34, fill=colors.HexColor("#e6f2f1"), stroke=teal)
        p.t(m + i * cw + 6, y + 10, k, f, 7, color=teal)
        p.t(m + i * cw + 6, y - 4, v, fb, 9)
    y -= 45
    p.t(m, y, "Account:", fb, 9)
    p.t(m + 50, y, inv.customer_name + ", " + ", ".join(inv.customer_lines), f, 8)
    y -= 30
    xs = [m, m + 22, w - m - 200, w - m - 120, w - m]
    for x, label, al in [
        (xs[0], "#", "left"),
        (xs[1], "Description", "left"),
        (xs[2] + 40, "Hours/Qty", "right"),
        (xs[3] + 50, "Rate", "right"),
        (xs[4], "Amount", "right"),
    ]:
        p.t(x, y, label, fb, 9, al, teal)
    p.hline(m, w - m, y - 5, 1, teal)
    y -= 18
    for n, it in enumerate(inv.items, 1):
        rows = p.wrap(it.description, f, 9, xs[2] - xs[1])
        p.t(xs[0], y, str(n), f, 9)
        p.lines(xs[1], y, rows, f, 9, 11)
        p.t(xs[2] + 40, y, inv.qty(it.quantity), f, 9, "right")
        p.t(xs[3] + 50, y, inv.num(it.unit_price), f, 9, "right")
        p.t(xs[4], y, inv.num(it.total), f, 9, "right")
        y -= 11 * len(rows) + 6
    p.hline(m, w - m, y + 6, 0.5, teal)
    y -= 12
    rows = [("Total before tax", inv.money(inv.subtotal))] + tax_rows(inv)
    for k, v in rows:
        p.t(m, y, k, f, 9)
        p.t(m + 200, y, v, f, 9, "right")
        y -= 13
    p.t(m, y - 4, "Balance Due", fb, 11, color=teal)
    p.t(m + 200, y - 4, inv.money(inv.total), fb, 11, "right", teal)
    note = currency_note(inv)
    if note:
        p.t(w - m, y - 4, note, f, 8, "right")
    p.t(m, 50, f"Remit to account {inv.extra['bank']} within {inv.terms.lower()} days.", f, 7)


def tpl_sidebar(c, inv: Invoice, w, h):
    p = Pen(c)
    f, fb = "Helvetica", "Helvetica-Bold"
    sw = 210
    dark = colors.HexColor("#2d2a32")
    p.rect(0, 0, sw, h, fill=dark, stroke=None)
    y = h - 60
    for line in p.wrap(inv.vendor_name, fb, 15, sw - 40):
        p.t(24, y, line, fb, 15, color=colors.white)
        y -= 18
    y -= 4
    for line in (inv.vendor_lines or []) + inv.vendor_extra:
        for sub in p.wrap(line, f, 8, sw - 40):
            p.t(24, y, sub, f, 8, color=colors.HexColor("#d0d0d0"))
            y -= 10
    y -= 30
    meta = [("REFERENCE", inv.invoice_number), ("DATED", inv.d(inv.invoice_date))]
    if inv.due_date:
        meta.append(("SETTLE BY", inv.d(inv.due_date)))
    meta.append(("TERMS", inv.terms))
    for k, v in meta:
        p.t(24, y, k, fb, 7, color=colors.HexColor("#f4b860"))
        p.t(24, y - 13, v, f, 10, color=colors.white)
        y -= 34
    x0 = sw + 40
    p.t(x0, h - 70, "INVOICE", fb, 30, color=dark)
    p.t(x0, h - 105, "Prepared for", f, 8, color=colors.HexColor("#777777"))
    p.lines(x0, h - 119, [inv.customer_name] + inv.customer_lines, f, 9, 11)
    y = h - 200
    xs = [x0, w - 240, w - 160, w - 40]
    for x, label, al in [
        (xs[0], "Service", "left"),
        (xs[1] + 20, "Units", "right"),
        (xs[2] + 50, "Price/unit", "right"),
        (xs[3], "Total", "right"),
    ]:
        p.t(x, y, label, fb, 9, al, dark)
    p.hline(x0, w - 40, y - 6, 1.2, dark)
    y -= 22
    for it in inv.items:
        rows = p.wrap(it.description, f, 9, xs[1] - xs[0] - 20)
        p.lines(xs[0], y, rows, f, 9, 11)
        p.t(xs[1] + 20, y, inv.qty(it.quantity), f, 9, "right")
        p.t(xs[2] + 50, y, inv.money(it.unit_price), f, 9, "right")
        p.t(xs[3], y, inv.money(it.total), f, 9, "right")
        y -= 11 * len(rows) + 7
    p.hline(x0, w - 40, y + 4, 0.4)
    y -= 12
    rows = [("Subtotal", inv.money(inv.subtotal))] + tax_rows(inv)
    for k, v in rows:
        p.t(w - 170, y, k, f, 9, "right")
        p.t(w - 40, y, v, f, 9, "right")
        y -= 13
    p.t(w - 170, y - 4, "Total due", fb, 12, "right")
    p.t(w - 40, y - 4, inv.money(inv.total), fb, 12, "right")
    note = currency_note(inv)
    if note:
        p.t(x0, 40, note, f, 8)


TEMPLATES = {
    "classic": tpl_classic,
    "modern": tpl_modern,
    "minimal": tpl_minimal,
    "letterhead": tpl_letterhead,
    "boxed": tpl_boxed,
    "receipt": tpl_receipt,
    "grid": tpl_grid,
    "sidebar": tpl_sidebar,
}


def render_pdf(inv: Invoice, path: Path) -> None:
    pagesize = inv.profile.page
    if inv.template == "sidebar":
        pagesize = landscape(pagesize)
    c = canvas.Canvas(str(path), pagesize=pagesize, invariant=1)
    c.setTitle(f"Invoice {inv.invoice_number}")
    w, h = pagesize
    TEMPLATES[inv.template](c, inv, w, h)
    c.showPage()
    c.save()


def scan_pdf(src: Path, dst: Path, rng: random.Random) -> dict:
    """Rasterise a PDF page and degrade it like a cheap office scan."""
    dpi = rng.choice([120, 150, 150, 200])
    angle = rng.uniform(-1.8, 1.8)
    noise = rng.uniform(6, 16)
    np_rng = np.random.default_rng(rng.randint(0, 2**31))

    pdf = pdfium.PdfDocument(str(src))
    img = pdf[0].render(scale=dpi / 72).to_pil().convert("L")
    pdf.close()
    img = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=245)
    arr = np.asarray(img, dtype=np.float32)
    arr = arr * rng.uniform(0.88, 0.97) + rng.uniform(5, 18)  # grey paper, faded ink
    arr += np_rng.normal(0, noise, arr.shape)
    speckle = np_rng.random(arr.shape) < 0.0015
    arr[speckle] = 0
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.8)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=rng.randint(45, 70))
    buf.seek(0)
    fixed = time.gmtime(1735689600)  # 2025-01-01; pin PDF metadata so output is byte-reproducible
    Image.open(buf).save(dst, "PDF", resolution=dpi, creationDate=fixed, modDate=fixed)
    return {"dpi": dpi, "rotation_deg": round(angle, 2), "noise_sigma": round(noise, 1)}


TAMPER_TYPES = ("items_vs_subtotal", "subtotal_tax_total")


def tamper(inv: Invoice, kind: str, rng: random.Random) -> None:
    """Make the printed amounts inconsistent, the way an altered invoice would be.

    items_vs_subtotal: subtotal and total are both inflated by the same amount,
        so subtotal + tax = total still holds but the line items no longer sum
        to the subtotal.
    subtotal_tax_total: only the total is inflated, so subtotal + tax != total.

    Ground truth records the amounts as printed: a correct extraction copies
    them, and it is the arithmetic check's job to notice they do not add up.
    """
    delta = Decimal(rng.choice(["100.00", "250.00", "1000.00", "1500.00", "90.00", "4000.00"]))
    if kind == "items_vs_subtotal":
        inv.subtotal += delta
        inv.total += delta
    elif kind == "subtotal_tax_total":
        inv.total += delta
    else:
        raise ValueError(kind)


def generate(split: str, out: Path, n: int, n_scanned: int, seed: int, n_tampered: int = 0) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    fakers = {}
    for prof in PROFILES:
        fk = Faker(prof.locale)
        fk.seed_instance(seed)
        fakers[prof.locale] = fk
    templates = SPLIT_TEMPLATES[split]
    # Scanned documents are spread evenly over the templates.
    scanned_idx = set(range(0, n, max(1, n // n_scanned))[:n_scanned]) if n_scanned else set()

    # Tampered invoices are appended after the first n, so adding them does not
    # change the random sequence (or the files) of invoices 1..n. The middle
    # tampered document is scanned, the others are text PDFs.
    tampered_idx = {n + k: TAMPER_TYPES[k % len(TAMPER_TYPES)] for k in range(n_tampered)}
    if n_tampered:
        scanned_idx.add(n + n_tampered // 2)

    manifest = []
    for i in range(n + n_tampered):
        inv_id = f"{split}_{i + 1:03d}"
        template = templates[i % len(templates)]
        inv = make_invoice(inv_id, template, rng, fakers)
        tamper_type = tampered_idx.get(i, "")
        if tamper_type:
            tamper(inv, tamper_type, rng)
        truth = inv.truth()
        pdf_path = out / f"{inv_id}.pdf"
        scanned = i in scanned_idx
        scan_info: dict = {}
        if scanned:
            tmp = out / f"_{inv_id}_clean.pdf"
            render_pdf(inv, tmp)
            scan_info = scan_pdf(tmp, pdf_path, rng)
            tmp.unlink()
        else:
            render_pdf(inv, pdf_path)
        (out / f"{inv_id}.truth.json").write_text(
            truth.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        manifest.append(
            {
                "id": inv_id,
                "template": template,
                "kind": "scanned" if scanned else "text",
                "profile": inv.profile.name,
                "currency": inv.profile.currency,
                "date_format": inv.date_fmt,
                "n_items": len(inv.items),
                "has_vendor_address": inv.vendor_lines is not None,
                "has_due_date": inv.due_date is not None,
                "n_tax_lines": len(inv.taxes),
                "scan": json.dumps(scan_info) if scan_info else "",
                "tampered": bool(tamper_type),
                "tamper_type": tamper_type,
            }
        )
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(manifest[0]))
        writer.writeheader()
        writer.writerows(manifest)
    print(
        f"Wrote {n + n_tampered} invoices ({len(scanned_idx)} scanned, "
        f"{n_tampered} tampered) to {out}"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--split", choices=sorted(SPLIT_TEMPLATES), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--scanned", type=int, default=10, help="how many documents to 'scan'")
    ap.add_argument("--tampered", type=int, default=3, help="extra invoices with bad arithmetic")
    ap.add_argument("--seed", type=int, default=None, help="default: 101 for dev, 202 for test")
    args = ap.parse_args()
    seed = args.seed if args.seed is not None else {"dev": 101, "test": 202}[args.split]
    generate(args.split, args.out, args.n, args.scanned, seed, args.tampered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
