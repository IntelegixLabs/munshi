"""Draw printable demo bills for showing Munshi to people.

Run from ``backend/`` (or inside the backend container)::

    python -m seeds.make_demo_bills            # draw everything
    python -m seeds.make_demo_bills --verify   # also run every bill through the rules engine
    python -m seeds.make_demo_bills --check-ocr  # also read every JPG with the OCR reader
    python -m seeds.make_demo_bills --check-ocr=demo_01   # only files whose name has demo_01

Output goes to ``seeds/demo_bills/``:

* ``demo_NN_<name>.pdf`` and ``.jpg``: one A4 bill, ready to upload or print.
* ``demo_01_clean_invoice.png``: the same bill as PNG.
* ``*_photo.jpg``: a phone-photo look (tilt, shadow, noise) for three of the bills.
* ``PRINT_ALL_demo_bills.pdf``: every bill, one per page, for printing and camera scans.
* ``DEMO_GUIDE.md``: what each bill shows and what the app should do with it.
* ``invalid_samples/``: files the upload must refuse.

It also writes one saved reading per bill into ``seeds/sample_bills/replay/`` so the bills work
with ``EXTRACTOR=replay`` when uploaded as files (matched by file name). A bill photographed by
the camera has a new name, so the camera demo needs ``EXTRACTOR=ocr`` or ``EXTRACTOR=ai``.

Everything is synthetic. The buyer is the seeded shop (Lakshmi Kirana) and the main supplier is the
seeded Om Sai Provisions, so the bills fit the demo data. The layout copies the sample bills, which
is the layout the OCR reader is written for.
"""

from __future__ import annotations

import io
import json
import random
import sys
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from seeds.make_sample_bills import (
    BUYER_GSTIN,
    BUYER_NAME,
    REPLAY_DIR,
    SEEDS_DIR,
    SUPPLIER_GSTIN,
    SUPPLIER_NAME,
    _load_font,
    money,
    quantity_text,
)

BACKEND_DIR = SEEDS_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.rules.gstin import check_char, is_valid  # noqa: E402

OUT_DIR = SEEDS_DIR / "demo_bills"
PAGE_W, PAGE_H = 1240, 1754  # A4 at 150 dpi
CENT = Decimal("0.01")
D = Decimal
TODAY = date(2026, 11, 15)  # DEMO_TODAY in .env.example

TaxMode = Literal["igst", "cgst_sgst", "none"]
Kind = Literal["tax_invoice", "bill_of_supply", "kacha"]


def make_gstin(state: str, pan: str, entity: str = "1") -> str:
    """A GSTIN with a correct check character, for a synthetic supplier."""
    base = f"{state}{pan}{entity}Z"
    gstin = base + check_char(base)
    assert is_valid(gstin), gstin
    return gstin


@dataclass(frozen=True)
class Supplier:
    name: str
    address: str
    gstin: str | None


OM_SAI = Supplier(SUPPLIER_NAME, "Wholesale Grocers, Sample Market Road, Demo City", SUPPLIER_GSTIN)
SRI_LAKSHMI = Supplier(
    "Sri Lakshmi Traders", "Kirana Wholesale, Begum Bazaar, Hyderabad", make_gstin("36", "AAHFS2301Q")
)
BALAJI = Supplier(
    "Balaji General Store", "Composition dealer, Gandhi Road, Hyderabad", make_gstin("36", "BKRPB4410N")
)
MANDI = Supplier("Mandi Fresh Traders", "Rythu Bazaar Stall 14, Hyderabad", None)
OTHER_BUYER_GSTIN = make_gstin("36", "AAKCM9871D")  # a valid GSTIN that is not the shop's


@dataclass(frozen=True)
class DLine:
    name: str
    hsn: str
    qty: Decimal
    unit: str
    rate: Decimal
    gst: Decimal | None = D("5")
    printed_amount: Decimal | None = None  # set only to print a wrong line amount

    @property
    def amount(self) -> Decimal:
        if self.printed_amount is not None:
            return self.printed_amount
        return (self.qty * self.rate).quantize(CENT, ROUND_HALF_UP)


@dataclass
class DBill:
    stem: str
    number: str
    bill_date: date
    supplier: Supplier
    lines: tuple[DLine, ...]
    kind: Kind = "tax_invoice"
    tax_mode: TaxMode = "igst"
    printed_supplier_gstin: str | None = None  # defaults to the supplier's GSTIN
    printed_buyer_gstin: str | None = BUYER_GSTIN
    charged_rate: Decimal | None = None  # tax charged at this rate instead of the line rates
    total_error: Decimal = D("0")  # added to the printed total
    copy_label: str = "ORIGINAL FOR RECIPIENT"
    photo: bool = False
    shows: str = ""
    expect_fail: tuple[str, ...] = ()
    expect: str = ""
    fy: str = "2026-27"

    # ---- numbers, always worked out from the printed amounts ----

    @property
    def supplier_gstin_text(self) -> str | None:
        return self.printed_supplier_gstin or self.supplier.gstin

    @property
    def taxable(self) -> Decimal:
        return sum((ln.amount for ln in self.lines), D("0.00"))

    def _rate_of(self, line: DLine) -> Decimal:
        return self.charged_rate if self.charged_rate is not None else (line.gst or D("0"))

    @property
    def tax_total(self) -> Decimal:
        if self.tax_mode == "none":
            return D("0.00")
        return sum((ln.amount * self._rate_of(ln) / 100 for ln in self.lines), D("0")).quantize(
            CENT, ROUND_HALF_UP
        )

    @property
    def half_tax(self) -> Decimal:
        return (self.tax_total / 2).quantize(CENT, ROUND_HALF_UP)

    @property
    def printed_tax(self) -> Decimal:
        """Tax as printed: for CGST/SGST both halves, so their sum can differ by a paisa."""
        return self.half_tax * 2 if self.tax_mode == "cgst_sgst" else self.tax_total

    @property
    def round_off(self) -> Decimal:
        exact = self.taxable + self.printed_tax
        return (exact.quantize(D("1"), ROUND_HALF_UP) - exact).quantize(CENT)

    @property
    def total(self) -> Decimal:
        return self.taxable + self.printed_tax + self.round_off + self.total_error

    @property
    def tax_label_rate(self) -> str | None:
        """'5' when one rate applies to the whole bill, else None (the label has no rate)."""
        rates = {self._rate_of(ln) for ln in self.lines}
        return f"{rates.pop().normalize():f}" if len(rates) == 1 else None

    @property
    def number_label(self) -> str:
        return "Invoice No" if self.kind == "tax_invoice" else "Bill No"

    @property
    def title(self) -> str:
        return {
            "tax_invoice": "TAX INVOICE",
            "bill_of_supply": "BILL OF SUPPLY",
            "kacha": "ESTIMATE (KACHA BILL)",
        }[self.kind]

    # ---- the saved reading (what a perfect reader returns for this bill) ----

    def payload(self) -> dict:
        cgst = sgst = igst = None
        if self.tax_mode == "igst":
            igst = f"{self.tax_total:.2f}"
        elif self.tax_mode == "cgst_sgst":
            cgst = sgst = f"{self.half_tax:.2f}"
        return {
            "bill_type": self.kind,
            "supplier_name": self.supplier.name,
            "supplier_gstin": self.supplier_gstin_text,
            "buyer_gstin": self.printed_buyer_gstin,
            "bill_number": self.number,
            "bill_date": self.bill_date.isoformat(),
            "lines": [
                {
                    "name": ln.name,
                    "hsn": ln.hsn or None,
                    "quantity": quantity_text(ln.qty),
                    "unit": ln.unit,
                    "rate": f"{ln.rate:.2f}",
                    "discount": None,
                    "amount": f"{ln.amount:.2f}",
                    "gst_rate": None if self.tax_mode == "none" else f"{ln.gst:.0f}",
                    "mrp": None,
                    "expiry": None,
                }
                for ln in self.lines
            ],
            "bill_discount": None,
            "other_charges": None,
            "taxable_value": f"{self.taxable:.2f}",
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "round_off": f"{self.round_off:.2f}",
            "total": f"{self.total:.2f}",
        }


# ---- the bills --------------------------------------------------------------------------------

DAL_LINES = (
    DLine("Moong Dal", "0713", D("12"), "kg", D("118.00")),  # the seeded bill paid 112.00
    DLine("Chana Dal", "0713", D("25"), "kg", D("96.00")),
    DLine("Sugar", "1701", D("40"), "kg", D("44.00")),
    DLine("Wheat Flour", "1101", D("30"), "kg", D("42.00")),
    DLine("Mustard Oil", "1514", D("60"), "L", D("118.00")),
)
RICE_LINES = (
    DLine("Toor Dal", "0713", D("20"), "kg", D("160.00")),
    DLine("Sugar", "1701", D("50"), "kg", D("45.00")),
    DLine("Wheat Flour", "1101", D("40"), "kg", D("43.00")),
    DLine("Mustard Oil", "1514", D("36"), "L", D("120.00")),
)
LOCAL_LINES = (
    DLine("Toor Dal", "0713", D("15"), "kg", D("158.00")),
    DLine("Sugar", "1701", D("30"), "kg", D("44.00")),
    DLine("Wheat Flour", "1101", D("25"), "kg", D("42.50")),
)

BILLS: tuple[DBill, ...] = (
    DBill(
        "demo_01_clean_invoice", "HAR/26-27/0601", date(2026, 11, 2), OM_SAI, DAL_LINES, photo=True,
        shows="A clean interstate tax invoice (IGST 5%). Start here.",
        expect="Reads and posts with every check passing. Moong Dal is 118.00 against 112.00 on the "
        "seeded bill TI/26-27/0498, a price rise that Price Watch can flag if it has the earlier price.",
    ),
    DBill(
        "demo_02_wrong_total", "HAR/26-27/0602", date(2026, 11, 3), OM_SAI, RICE_LINES, photo=True,
        total_error=D("500"),
        shows="The total printed is Rs. 500 too high.",
        expect="Goes to review. The total check fails and highlights the total. Edit it, or post "
        "with an override and a reason.",
        expect_fail=("total_math",),
    ),
    DBill(
        "demo_03_gstin_typo", "HAR/26-27/0603", date(2026, 11, 4), OM_SAI, LOCAL_LINES,
        printed_supplier_gstin="I0" + SUPPLIER_GSTIN[2:],
        shows="The supplier GSTIN starts with the letter I where the digit 1 belongs.",
        expect="The GSTIN is repaired by position (I becomes 1) and the repair is logged. The bill "
        "posts. The audit log shows the correction.",
    ),
    DBill(
        "demo_04_wrong_buyer_gstin", "HAR/26-27/0604", date(2026, 11, 5), OM_SAI, RICE_LINES,
        printed_buyer_gstin=OTHER_BUYER_GSTIN,
        shows="The bill is made out to another business's GSTIN, not Lakshmi Kirana's.",
        expect="Goes to review. The buyer GSTIN check fails, so the tax credit is not claimable.",
        expect_fail=("buyer_gstin",),
    ),
    DBill(
        "demo_05_local_supplier_cgst_sgst", "LTR/26-27/118", date(2026, 11, 6), SRI_LAKSHMI,
        LOCAL_LINES, tax_mode="cgst_sgst", photo=True,
        shows="A supplier in the same state (Telangana), so CGST 2.5% plus SGST 2.5%.",
        expect="Posts. A new supplier is created from the bill. Tax type and tax rate pass.",
    ),
    DBill(
        "demo_06_wrong_tax_type", "LTR/26-27/119", date(2026, 11, 7), SRI_LAKSHMI, LOCAL_LINES,
        tax_mode="igst",
        shows="A Telangana supplier charging IGST on a Telangana shop.",
        expect="Goes to review. The tax type check says CGST plus SGST was expected.",
        expect_fail=("tax_type",),
    ),
    DBill(
        "demo_07_wrong_tax_rate", "HAR/26-27/0607", date(2026, 11, 8), OM_SAI, RICE_LINES,
        charged_rate=D("12"),
        shows="Every line says GST 5%, but the tax charged at the bottom is 12%.",
        expect="Goes to review. The tax rate check shows the tax it expected at 5% against the "
        "tax printed.",
        expect_fail=("tax_rate",),
    ),
    DBill(
        "demo_08_future_date", "HAR/26-27/0608", date(2026, 12, 5), OM_SAI, LOCAL_LINES,
        shows="The bill is dated 5 December 2026. The demo date is 15 November 2026.",
        expect="Goes to review. The future date check fails and highlights the date.",
        expect_fail=("future_date",),
    ),
    DBill(
        "demo_09_wrong_line_amount", "HAR/26-27/0609", date(2026, 11, 9), OM_SAI,
        (
            RICE_LINES[0],
            DLine("Sugar", "1701", D("50"), "kg", D("45.00"), printed_amount=D("2350.00")),
            *RICE_LINES[2:],
        ),
        shows="Sugar: 50 kg at 45.00 is 2,250.00, but 2,350.00 is printed.",
        expect="Goes to review. The line arithmetic check fails on line 2 and highlights the amount.",
        expect_fail=("line_math",),
    ),
    DBill(
        "demo_10_same_invoice_again", "HAR/26-27/0601", date(2026, 11, 2), OM_SAI, DAL_LINES,
        copy_label="TRIPLICATE FOR SUPPLIER",
        shows="The same invoice as bill 01 on another copy (the transporter or supplier copy).",
        expect="Upload it after bill 01 is posted. The file uploads without any error. It goes to "
        "review because the duplicate check finds supplier, number and year already on file. "
        "Reject it.",
        expect_fail=("duplicate",),
    ),
    DBill(
        "demo_11_bill_of_supply", "BRT/118", date(2026, 11, 10), BALAJI,
        (
            DLine("Toor Dal", "0713", D("10"), "kg", D("162.00"), gst=None),
            DLine("Sugar", "1701", D("20"), "kg", D("45.00"), gst=None),
            DLine("Besan", "1106", D("12"), "kg", D("78.00"), gst=None),
        ),
        kind="bill_of_supply", tax_mode="none",
        shows="A bill of supply from a composition dealer. No tax is charged.",
        expect="Posts with the GST checks skipped. No tax credit is claimed on it.",
    ),
    DBill(
        "demo_12_kacha_estimate", "H-77", date(2026, 11, 11), MANDI,
        (
            DLine("Onion", "", D("20"), "kg", D("28.00"), gst=None),
            DLine("Potato", "", D("30"), "kg", D("24.00"), gst=None),
            DLine("Tomato", "", D("15"), "kg", D("36.00"), gst=None),
            DLine("Green Chilli", "", D("5"), "kg", D("60.00"), gst=None),
        ),
        kind="kacha", tax_mode="none", printed_buyer_gstin=None,
        shows="A plain estimate from a mandi stall: no GSTIN, no tax.",
        expect="Posts as a non-GST purchase with the GST checks skipped and no tax credit.",
    ),
    DBill(
        "demo_13_mixed_gst_rates", "HAR/26-27/0613", date(2026, 11, 12), OM_SAI,
        (
            DLine("Moong Dal", "0713", D("10"), "kg", D("118.00")),
            DLine("Tea Powder", "0902", D("8"), "kg", D("380.00")),
            DLine("Glucose Biscuit", "1905", D("24"), "pkt", D("52.00"), gst=D("18")),
            DLine("Detergent Pwd", "3402", D("12"), "pkt", D("96.00"), gst=D("18")),
        ),
        shows="One bill with 5% and 18% lines and a single IGST amount.",
        expect="Posts. The tax rate check works out the tax for each rate and adds them up.",
    ),
)


# ---- drawing ----------------------------------------------------------------------------------


def draw_bill(bill: DBill) -> Image.Image:
    image = Image.new("RGB", (PAGE_W, PAGE_H), "white")
    draw = ImageDraw.Draw(image)
    title = _load_font(44, bold=True)
    heading = _load_font(28, bold=True)
    body = _load_font(28)
    small = _load_font(24)
    left, right = 70, PAGE_W - 70
    centre = PAGE_W // 2
    draw.rectangle([left - 20, 40, right + 20, PAGE_H - 40], outline="black", width=3)

    draw.text((centre, 80), bill.supplier.name.upper(), font=title, fill="black", anchor="mt")
    draw.text((centre, 140), bill.supplier.address, font=small, fill="black", anchor="mt")
    y = 180
    if bill.supplier_gstin_text:
        draw.text((centre, y), f"GSTIN: {bill.supplier_gstin_text}", font=heading, fill="black", anchor="mt")
    draw.text((centre, 235), bill.title, font=heading, fill="black", anchor="mt")
    draw.line([left, 280, right, 280], fill="black", width=2)

    draw.text((left, 300), f"{bill.number_label}: {bill.number}", font=body, fill="black")
    draw.text((right, 300), f"Date: {bill.bill_date.strftime('%d-%m-%Y')}", font=body, fill="black", anchor="ra")
    draw.text((left, 350), f"Buyer: {BUYER_NAME}", font=body, fill="black")
    if bill.printed_buyer_gstin:
        draw.text((left, 395), f"Buyer GSTIN: {bill.printed_buyer_gstin}", font=body, fill="black")
    draw.line([left, 450, right, 450], fill="black", width=2)

    cols = {"sr": left + 5, "item": left + 70, "hsn": 520, "qty": 700, "rate": 880, "gst": 960, "amount": right - 5}
    gst_column = bill.tax_mode != "none"
    y = 470
    draw.text((cols["sr"], y), "Sr", font=heading, fill="black")
    draw.text((cols["item"], y), "Item", font=heading, fill="black")
    draw.text((cols["hsn"], y), "HSN", font=heading, fill="black")
    draw.text((cols["qty"], y), "Qty", font=heading, fill="black")
    draw.text((cols["rate"], y), "Rate", font=heading, fill="black", anchor="ra")
    if gst_column:
        draw.text((cols["gst"], y), "GST%", font=heading, fill="black")
    draw.text((cols["amount"], y), "Amount", font=heading, fill="black", anchor="ra")
    draw.line([left, y + 45, right, y + 45], fill="black", width=2)

    y += 65
    for number, ln in enumerate(bill.lines, start=1):
        draw.text((cols["sr"], y), str(number), font=body, fill="black")
        draw.text((cols["item"], y), ln.name, font=body, fill="black")
        draw.text((cols["hsn"], y), ln.hsn or "-", font=body, fill="black")
        draw.text((cols["qty"], y), f"{quantity_text(ln.qty)} {ln.unit}", font=body, fill="black")
        draw.text((cols["rate"], y), money(ln.rate), font=body, fill="black", anchor="ra")
        if gst_column:
            draw.text((cols["gst"], y), f"{ln.gst.normalize():f}%", font=body, fill="black")
        draw.text((cols["amount"], y), money(ln.amount), font=body, fill="black", anchor="ra")
        y += 55
    draw.line([left, y + 5, right, y + 5], fill="black", width=2)

    y += 30
    label_x, value_x = 700, right - 5
    rows: list[tuple[str, str]] = [("Taxable Value", money(bill.taxable))]
    rate = bill.tax_label_rate
    if bill.tax_mode == "igst":
        rows.append((f"IGST @ {rate}%" if rate else "IGST", money(bill.tax_total)))
    elif bill.tax_mode == "cgst_sgst":
        half = f"{(D(rate) / 2).normalize():f}" if rate else None
        rows.append((f"CGST @ {half}%" if half else "CGST", money(bill.half_tax)))
        rows.append((f"SGST @ {half}%" if half else "SGST", money(bill.half_tax)))
    rows.append(("Round Off", money(bill.round_off)))
    for label, value in rows:
        draw.text((label_x, y), label, font=body, fill="black")
        draw.text((value_x, y), value, font=body, fill="black", anchor="ra")
        y += 50
    draw.line([label_x, y, right, y], fill="black", width=2)
    y += 15
    draw.text((label_x, y), "TOTAL (Rs.)", font=heading, fill="black")
    draw.text((value_x, y), money(bill.total), font=heading, fill="black", anchor="ra")

    # Footer. Words such as total, tax or discount stay out of it so the OCR reader keeps to the table.
    draw.line([left, PAGE_H - 420, right, PAGE_H - 420], fill="black", width=1)
    draw.text((left, PAGE_H - 400), "Bank: Demo Bank, Sample Branch   A/c: XXXX 1234   IFSC: DEMO0001234", font=small, fill="black")
    draw.text((left, PAGE_H - 360), "Payment within 15 days. Subject to local jurisdiction.", font=small, fill="black")
    draw.text((left, PAGE_H - 320), "Goods once sold will not be taken back.", font=small, fill="black")
    draw.text((left, PAGE_H - 250), "Sample bill with synthetic data. Not a real invoice.", font=small, fill="black")
    draw.text((right, PAGE_H - 180), f"For {bill.supplier.name}", font=small, fill="black", anchor="ra")
    draw.text((right, PAGE_H - 110), "Authorised Signatory", font=small, fill="black", anchor="ra")
    draw.text((left, PAGE_H - 110), bill.copy_label, font=small, fill="black")
    return image


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def phone_photo(sheet: Image.Image, seed: int) -> Image.Image:
    """Make the bill look photographed on a table: tilt, shadow, uneven light, blur and noise."""
    import numpy as np

    rng = random.Random(seed)
    canvas_w, canvas_h = 1700, 2300
    table = Image.new("RGB", (canvas_w, canvas_h), (88, 70, 56))
    t = ImageDraw.Draw(table)
    for row in range(0, canvas_h, 5):  # faint wood grain
        shade = rng.randint(-9, 9)
        t.line([(0, row), (canvas_w, row)], fill=(88 + shade, 70 + shade, 56 + shade), width=5)

    paper = sheet.convert("RGB")
    light = Image.linear_gradient("L").resize(paper.size).point(lambda v: 205 + v * 50 // 255).convert("RGB")
    paper = ImageChops.multiply(paper, light).convert("RGBA")
    bicubic = Image.Resampling.BICUBIC
    paper = paper.transform(paper.size, Image.Transform.AFFINE, (1, 0.025, -20, 0, 1, 0), bicubic)
    paper = paper.rotate(rng.choice((-1, 1)) * rng.uniform(1.2, 2.2), expand=True, resample=bicubic)
    x = (canvas_w - paper.width) // 2 + rng.randint(-20, 20)
    y = (canvas_h - paper.height) // 2 + rng.randint(-20, 20)

    shadow = Image.new("RGBA", paper.size, (0, 0, 0, 0))
    shadow.putalpha(paper.getchannel("A").point(lambda v: 150 if v else 0))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    table.paste(shadow, (x + 14, y + 18), shadow)
    table.paste(paper, (x, y), paper)

    table = table.filter(ImageFilter.GaussianBlur(0.8))
    array = np.asarray(table).astype("float32")
    noise = np.random.default_rng(seed).normal(0, 4.0, array.shape)
    return Image.fromarray(np.clip(array + noise, 0, 255).astype("uint8"))


def write_pdf(pages: list[bytes], path: Path, title: str) -> None:
    import fitz  # PyMuPDF

    document = fitz.open()
    for page_png in pages:
        page = document.new_page(width=595.28, height=841.89)  # A4 in points
        page.insert_image(page.rect, stream=page_png)
    document.set_metadata({"title": title, "author": "Munshi demo (synthetic data)"})
    document.save(str(path), deflate=True)
    document.close()


# ---- guide ------------------------------------------------------------------------------------


def guide_text(files: dict[str, list[str]]) -> str:
    rows = []
    for bill in BILLS:
        names = ", ".join(f"`{n}`" for n in files[bill.stem])
        rows.append(f"| {bill.stem[5:7]} | {bill.shows} | {bill.expect} | {names} |")
    table = "\n".join(rows)
    return f"""# Munshi demo bills

Synthetic bills for the seeded shop **Lakshmi Kirana** (GSTIN `{BUYER_GSTIN}`). Nothing here is a real
invoice. The demo date is **15 November 2026** (`DEMO_TODAY`), and the main supplier is the seeded
**{SUPPLIER_NAME}** (`{SUPPLIER_GSTIN}`).

Folder: `backend/seeds/demo_bills/`. Regenerate any time with
`docker compose exec backend python -m seeds.make_demo_bills` (add `--verify` to re-check every bill
against the rules engine).

## Before the demo

```bash
cd backend
docker compose up -d
docker compose exec backend alembic upgrade head
docker compose exec backend python -m seeds.seed
```

Log in as `lakshmi` with `SEED_DEMO_PASSWORD` from `backend/.env`. Start the frontend with
`npm run dev` in `frontend/`.

## Which reader reads the bills

| `EXTRACTOR` in `backend/.env` | Uploaded files (PDF, JPG, PNG) | Printed bill filmed with the camera |
|---|---|---|
| `replay` (your current setting) | Works. Each bill is matched by its file name, so do not rename it. | Does not work. A camera photo has a new name and new bytes. |
| `ocr` | Works. Runs offline on this computer and is built for this layout. | Works if the page is flat, lit evenly and fills the frame. Expect some empty fields to fill in. |
| `ai` | Works. Needs `AI_API_KEY`. | Works best, even with a tilted or shadowed page. |

For the camera demo, set `EXTRACTOR=ocr` (or `ai`) in `backend/.env`, then
`docker compose up -d backend` from the `backend/` folder.

## Printing and scanning

1. Print `PRINT_ALL_demo_bills.pdf` on A4. It has one bill per page, in the order below.
2. In the app open **Scan** and point the camera at the page. Keep the whole page in the frame and
   avoid shadows across the table.
3. The `*_photo.jpg` files look like a phone photo (tilt, shadow, noise). Upload them to try a
   camera-style image without printing.

## Suggested order

1. **01** posts cleanly. 2. **05** and **13** post too (new supplier, mixed rates).
3. **02, 03, 04, 06, 07, 08, 09** each trip one check. Fix or override one on the review screen.
4. **10** goes after 01 is posted: it uploads fine, and the duplicate check catches it.
5. **11** and **12** show non-GST bills.
6. Upload `01` again as a file: it is accepted (every upload is stored under its own name), and
   the duplicate check handles the repeat.
7. Try `invalid_samples/`: both files are refused with a clear message.

## The bills

| # | What is on the bill | What the app should do | Files |
|---|---|---|---|
{table}

## Notes

- Checks run on what is printed. A bill that passes is not a statement that the goods were
  delivered or the tax is correct in law. Munshi does not file anything on the GST portal.
- Bill 01 uses Moong Dal at Rs. 118.00. The seeded bill TI/26-27/0498 has it at Rs. 112.00.
- Bill 03 is repaired automatically only because the letter I sits where a digit must be. A GSTIN
  that merely fails the checksum is never changed by the app.
- Bill 05 and 06 use a supplier in Telangana (state code 36), the same state as the shop.
- Invoice numbers on these bills use only letters that look different in capitals and lower case
  (`HAR/...`, not `TI/...` or `OSP/...`). In a plain font a camera or OCR reader cannot tell
  I from l, or S from s, so a number such as `OSP/...` can be read back as `OsP/...`.
- With the `ocr` reader, bill 03 comes back without a supplier GSTIN (the OCR rule needs digits in
  the first two places), and photographed pages may miss a line or a field. Fill them in on the
  review screen. The `ai` reader reads both.
"""


# ---- main -------------------------------------------------------------------------------------


def write_all() -> dict[str, list[str]]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    pages: list[bytes] = []
    files: dict[str, list[str]] = {}

    for index, bill in enumerate(BILLS):
        image = draw_bill(bill)
        page_png = png_bytes(image)
        pages.append(page_png)
        names = [f"{bill.stem}.pdf", f"{bill.stem}.jpg"]
        write_pdf([page_png], OUT_DIR / names[0], f"{bill.supplier.name} {bill.number}")
        image.save(OUT_DIR / names[1], format="JPEG", quality=92, dpi=(150, 150))
        if index == 0:
            (OUT_DIR / f"{bill.stem}.png").write_bytes(page_png)
            names.append(f"{bill.stem}.png")
        stems = [bill.stem]
        if bill.photo:
            photo_name = f"{bill.stem}_photo.jpg"
            phone_photo(image, seed=index + 1).save(OUT_DIR / photo_name, format="JPEG", quality=80)
            names.append(photo_name)
            stems.append(f"{bill.stem}_photo")
        files[bill.stem] = names
        for stem in stems:  # one saved reading per file stem, for EXTRACTOR=replay
            (REPLAY_DIR / f"{stem}.json").write_text(
                json.dumps(bill.payload(), indent=2) + "\n", encoding="utf-8", newline="\n"
            )

    write_pdf(pages, OUT_DIR / "PRINT_ALL_demo_bills.pdf", "Munshi demo bills (synthetic data)")
    (OUT_DIR / "DEMO_GUIDE.md").write_text(guide_text(files), encoding="utf-8", newline="\n")

    invalid = OUT_DIR / "invalid_samples"
    invalid.mkdir(exist_ok=True)
    (invalid / "not_a_bill.txt").write_text("This is a text file, not a bill.\n", encoding="utf-8")
    (invalid / "fake_bill.png").write_text("This text file is named .png but is not an image.\n", encoding="utf-8")
    return files


def verify() -> bool:
    """Run every bill through the real rules engine and compare with what it should trip."""
    from app.rules.checks import ExistingBillKey, ShopContext
    from app.rules.engine import failing_checks, run_checks
    from app.schemas.extraction import ExtractionResult

    class Rate:
        def __init__(self, hsn_prefix: str, rate: str, effective_from: date, category: str) -> None:
            self.hsn_prefix, self.rate, self.category = hsn_prefix, D(rate), category
            self.effective_from, self.effective_to = effective_from, None

    rates = [
        Rate("0713", "5.00", date(2022, 7, 18), "Pulses (pre-packed)"),
        Rate("1101", "5.00", date(2022, 7, 18), "Wheat flour (pre-packed)"),
        Rate("1514", "5.00", date(2017, 7, 1), "Mustard oil"),
        Rate("1701", "5.00", date(2017, 7, 1), "Sugar"),
    ]
    shop = ShopContext(gstin=BUYER_GSTIN)
    seeded = ExistingBillKey(SUPPLIER_GSTIN, SUPPLIER_NAME, "TI/26-27/0498", "2026-27")
    first = BILLS[0]
    posted_first = ExistingBillKey(first.supplier.gstin, first.supplier.name, first.number, "2026-27")

    ok = True
    print(f"{'bill':36} {'trips':22} expected")
    for bill in BILLS:
        extraction = ExtractionResult.model_validate(bill.payload())
        existing = [seeded] + ([posted_first] if bill.stem == "demo_10_same_invoice_again" else [])
        outcomes = run_checks(extraction, ShopContext(gstin=shop.gstin), existing, rates, TODAY)
        failed = tuple(o.check for o in failing_checks(outcomes))
        fixed = any(o.fix is not None for o in outcomes)
        matches = failed == bill.expect_fail
        ok = ok and matches
        note = " (GSTIN auto-fixed)" if fixed else ""
        print(f"{bill.stem:36} {','.join(failed) or 'none':22} {'OK' if matches else 'MISMATCH ' + ','.join(bill.expect_fail)}{note}")
    return ok


def check_ocr(only: str = "") -> None:
    """Read each JPG with the OCR reader and report which key fields it got right.

    ``--check-ocr=demo_01`` reads only the files whose name contains ``demo_01``.
    """
    from app.extractors.base import ImageInput
    from app.extractors.ocr_extractor import OcrExtractor

    reader = OcrExtractor()
    names = [p.name for p in sorted(OUT_DIR.glob("demo_*.jpg")) if only in p.name]
    print(f"{'file':52} fields right")
    for name in names:
        stem = Path(name).stem
        expected = json.loads((REPLAY_DIR / f"{stem}.json").read_text(encoding="utf-8"))
        data = (OUT_DIR / name).read_bytes()
        got = reader.extract([ImageInput(data, "image/jpeg", name)]).result.model_dump(mode="json")
        keys = ["bill_number", "bill_date", "supplier_gstin", "buyer_gstin", "taxable_value", "igst", "cgst", "sgst", "total"]
        def same(key: str) -> bool:
            a, b = expected.get(key), got.get(key)
            if a is None or b is None:
                return a == b
            try:
                return D(str(a)) == D(str(b))
            except Exception:
                return str(a) == str(b)
        wrong = [f"{k} (printed {expected.get(k)!r}, read {got.get(k)!r})" for k in keys if not same(k)]
        lines_ok = len(got.get("lines") or []) == len(expected["lines"])
        print(f"{name:52} {len(keys) - len(wrong)}/{len(keys)}  lines {'ok' if lines_ok else 'WRONG COUNT'}  {('wrong: ' + ','.join(wrong)) if wrong else ''}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    files = write_all()
    print(f"wrote {sum(len(v) for v in files.values())} bill files, the print pack and the guide to {OUT_DIR}")
    ok = True
    if "--verify" in args:
        ok = verify()
    for arg in args:
        if arg == "--check-ocr" or arg.startswith("--check-ocr="):
            check_ocr(arg.partition("=")[2])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
