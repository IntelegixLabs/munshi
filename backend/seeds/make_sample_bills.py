"""Draw the synthetic sample bills and write the saved extraction results for them.

Run from ``backend/``::

    python -m seeds.make_sample_bills

It writes three bill images into ``seeds/sample_bills/`` and one replay JSON file per image
into ``seeds/sample_bills/replay/`` (requirements 29.1 to 29.6):

* ``bill_TI-26-27-0555.png``: the main bill ``TI/26-27/0555``. Five lines at 5% IGST, taxable
  14,068.00, IGST 703.40, round off -0.40, total 14,771.00. Every arithmetic check passes.
* ``bill_TI-26-27-0556.png``: the faulty bill ``TI/26-27/0556``. Same lines and tax, but the
  total is printed as 15,271.00, so the total arithmetic check fails.
* ``bill_TI-26-27-0555_gstin_typo.png``: a copy of the main bill whose supplier GSTIN is
  printed as ``1OQLHFO3278C3ZJ`` (letter O for the digit 0 in the second place).

``replay/manifest.json`` lists the SHA-256 of each image, so the Replay_Extractor can also match a
renamed copy by its bytes. ``--manifest-only`` rewrites only that file from the images on disk.

Every name, GSTIN and number here is synthetic. The replay JSON holds what is printed on each
image and nothing else, so the file ``<image name>.json`` is the saved Extraction_Result the
Replay_Extractor returns for that image. Each file is validated against
``app.schemas.extraction.ExtractionResult`` before it is written.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SEEDS_DIR = Path(__file__).resolve().parent
SAMPLE_DIR = SEEDS_DIR / "sample_bills"
REPLAY_DIR = SAMPLE_DIR / "replay"

SUPPLIER_NAME = "Om Sai Provisions"
SUPPLIER_GSTIN = "10QLHFO3278C3ZJ"
SUPPLIER_GSTIN_TYPO = "1OQLHFO3278C3ZJ"
BUYER_NAME = "Lakshmi Kirana"
BUYER_GSTIN = "36RUCPK1142D2ZQ"
GST_RATE = Decimal("5")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Line:
    name: str
    hsn: str
    quantity: Decimal
    unit: str
    rate: Decimal

    @property
    def amount(self) -> Decimal:
        return (self.quantity * self.rate).quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Bill:
    file_stem: str
    bill_number: str
    bill_date: date
    supplier_gstin: str
    lines: tuple[Line, ...]
    printed_total: Decimal | None = None  # None means the correct total is printed

    @property
    def taxable_value(self) -> Decimal:
        return sum((line.amount for line in self.lines), Decimal("0.00"))

    @property
    def igst(self) -> Decimal:
        return (self.taxable_value * GST_RATE / 100).quantize(CENT, ROUND_HALF_UP)

    @property
    def round_off(self) -> Decimal:
        exact = self.taxable_value + self.igst
        return (exact.quantize(Decimal("1"), ROUND_HALF_UP) - exact).quantize(CENT)

    @property
    def total(self) -> Decimal:
        if self.printed_total is not None:
            return self.printed_total
        return self.taxable_value + self.igst + self.round_off


MAIN_LINES = (
    Line("Moong Dal", "0713", Decimal("12"), "kg", Decimal("118.00")),
    Line("Toor Dal", "0713", Decimal("10"), "kg", Decimal("162.00")),
    Line("Sugar", "1701", Decimal("20"), "kg", Decimal("44.00")),
    Line("Wheat Flour", "1101", Decimal("15"), "kg", Decimal("44.00")),
    Line("Mustard Oil", "1514", Decimal("84"), "L", Decimal("113.00")),
)

BILLS = (
    Bill("bill_TI-26-27-0555", "TI/26-27/0555", date(2026, 10, 3), SUPPLIER_GSTIN, MAIN_LINES),
    Bill(
        "bill_TI-26-27-0556",
        "TI/26-27/0556",
        date(2026, 10, 3),
        SUPPLIER_GSTIN,
        MAIN_LINES,
        printed_total=Decimal("15271.00"),
    ),
    Bill(
        "bill_TI-26-27-0555_gstin_typo",
        "TI/26-27/0555",
        date(2026, 10, 3),
        SUPPLIER_GSTIN_TYPO,
        MAIN_LINES,
    ),
)


def money(value: Decimal) -> str:
    """Format as printed on an Indian bill: ``1,23,456.00`` (lakh grouping)."""
    sign = "-" if value < 0 else ""
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}{whole}.{frac}"


def quantity_text(value: Decimal) -> str:
    return f"{value.normalize():f}"


def replay_payload(bill: Bill) -> dict:
    """The saved Extraction_Result: exactly what is printed, as strings for numbers."""
    return {
        "bill_type": "tax_invoice",
        "supplier_name": SUPPLIER_NAME,
        "supplier_gstin": bill.supplier_gstin,
        "buyer_gstin": BUYER_GSTIN,
        "bill_number": bill.bill_number,
        "bill_date": bill.bill_date.isoformat(),
        "lines": [
            {
                "name": line.name,
                "hsn": line.hsn,
                "quantity": quantity_text(line.quantity),
                "unit": line.unit,
                "rate": f"{line.rate:.2f}",
                "discount": None,
                "amount": f"{line.amount:.2f}",
                "gst_rate": f"{GST_RATE}",
                "mrp": None,
                "expiry": None,
            }
            for line in bill.lines
        ],
        "bill_discount": None,
        "other_charges": None,
        "taxable_value": f"{bill.taxable_value:.2f}",
        "cgst": None,
        "sgst": None,
        "igst": f"{bill.igst:.2f}",
        "round_off": f"{bill.round_off:.2f}",
        "total": f"{bill.total:.2f}",
    }


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    names = (
        ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf")
        if bold
        else ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf")
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def draw_bill(bill: Bill, path: Path) -> None:
    width, height = 1240, 1500
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    title = _load_font(44, bold=True)
    heading = _load_font(28, bold=True)
    body = _load_font(28)
    small = _load_font(24)

    left, right = 70, width - 70
    draw.rectangle([left - 20, 40, right + 20, height - 40], outline="black", width=3)

    draw.text((width // 2, 80), SUPPLIER_NAME.upper(), font=title, fill="black", anchor="mt")
    draw.text((width // 2, 140), "Wholesale Grocers, Sample Market Road, Demo City", font=small, fill="black", anchor="mt")
    draw.text((width // 2, 180), f"GSTIN: {bill.supplier_gstin}", font=heading, fill="black", anchor="mt")
    draw.text((width // 2, 235), "TAX INVOICE", font=heading, fill="black", anchor="mt")
    draw.line([left, 280, right, 280], fill="black", width=2)

    draw.text((left, 300), f"Invoice No: {bill.bill_number}", font=body, fill="black")
    draw.text((right, 300), f"Date: {bill.bill_date.strftime('%d-%m-%Y')}", font=body, fill="black", anchor="ra")
    draw.text((left, 350), f"Buyer: {BUYER_NAME}", font=body, fill="black")
    draw.text((left, 395), f"Buyer GSTIN: {BUYER_GSTIN}", font=body, fill="black")
    draw.line([left, 450, right, 450], fill="black", width=2)

    columns = {"sr": left + 5, "item": left + 70, "hsn": 520, "qty": 700, "rate": 880, "gst": 960, "amount": right - 5}
    y = 470
    draw.text((columns["sr"], y), "Sr", font=heading, fill="black")
    draw.text((columns["item"], y), "Item", font=heading, fill="black")
    draw.text((columns["hsn"], y), "HSN", font=heading, fill="black")
    draw.text((columns["qty"], y), "Qty", font=heading, fill="black")
    draw.text((columns["rate"], y), "Rate", font=heading, fill="black", anchor="ra")
    draw.text((columns["gst"], y), "GST%", font=heading, fill="black")
    draw.text((columns["amount"], y), "Amount", font=heading, fill="black", anchor="ra")
    draw.line([left, y + 45, right, y + 45], fill="black", width=2)

    y += 65
    for number, line in enumerate(bill.lines, start=1):
        draw.text((columns["sr"], y), str(number), font=body, fill="black")
        draw.text((columns["item"], y), line.name, font=body, fill="black")
        draw.text((columns["hsn"], y), line.hsn, font=body, fill="black")
        draw.text((columns["qty"], y), f"{quantity_text(line.quantity)} {line.unit}", font=body, fill="black")
        draw.text((columns["rate"], y), money(line.rate), font=body, fill="black", anchor="ra")
        draw.text((columns["gst"], y), f"{GST_RATE}%", font=body, fill="black")
        draw.text((columns["amount"], y), money(line.amount), font=body, fill="black", anchor="ra")
        y += 55
    draw.line([left, y + 5, right, y + 5], fill="black", width=2)

    y += 30
    label_x, value_x = 700, right - 5
    for label, value in (
        ("Taxable Value", money(bill.taxable_value)),
        ("IGST @ 5%", money(bill.igst)),
        ("Round Off", money(bill.round_off)),
    ):
        draw.text((label_x, y), label, font=body, fill="black")
        draw.text((value_x, y), value, font=body, fill="black", anchor="ra")
        y += 50
    draw.line([label_x, y, right, y], fill="black", width=2)
    y += 15
    draw.text((label_x, y), "TOTAL (Rs.)", font=heading, fill="black")
    draw.text((value_x, y), money(bill.total), font=heading, fill="black", anchor="ra")

    draw.text((left, height - 200), "Terms: Payment within 15 days. Subject to local jurisdiction.", font=small, fill="black")
    draw.text((left, height - 160), "Sample bill with synthetic data. Not a real invoice.", font=small, fill="black")
    draw.text((right, height - 110), f"For {SUPPLIER_NAME}", font=small, fill="black", anchor="ra")

    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")


def _validate(payload: dict) -> None:
    """Fail loudly if a replay file would not parse as an ExtractionResult."""
    backend_dir = SEEDS_DIR.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from app.schemas.extraction import ExtractionResult

    ExtractionResult.model_validate(payload)


def write_manifest() -> Path:
    """Write ``replay/manifest.json``: the SHA-256 of each sample image -> its replay file name.

    The Replay_Extractor matches an upload by this hash first and by file name second, so a
    file with the same bytes is found even when it was renamed. PNG bytes can differ between
    machines. Run ``python -m seeds.make_sample_bills --manifest-only`` after a regenerate on
    another machine to hash the images that are on disk without redrawing them.
    """
    backend_dir = SEEDS_DIR.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from app.extractors.replay_extractor import MANIFEST_NAME, build_manifest

    images = [SAMPLE_DIR / f"{bill.file_stem}.png" for bill in BILLS]
    manifest_path = REPLAY_DIR / MANIFEST_NAME
    manifest_path.write_text(
        json.dumps(build_manifest(images), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest_path


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    if "--manifest-only" not in args:
        for bill in BILLS:
            image_path = SAMPLE_DIR / f"{bill.file_stem}.png"
            draw_bill(bill, image_path)
            payload = replay_payload(bill)
            _validate(payload)
            replay_path = REPLAY_DIR / f"{bill.file_stem}.json"
            replay_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"wrote {image_path.relative_to(SEEDS_DIR.parent)} and {replay_path.relative_to(SEEDS_DIR.parent)}")
    manifest_path = write_manifest()
    print(f"wrote {manifest_path.relative_to(SEEDS_DIR.parent)}")


if __name__ == "__main__":
    main()
