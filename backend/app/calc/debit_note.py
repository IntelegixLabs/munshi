"""English and Hindi debit note text, and the wa.me link helper (Requirements 14.1, 14.5).

Nothing is sent from here. `whatsapp_link` only builds a URL that the user opens
and sends themselves.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence
from urllib.parse import quote


@dataclass(frozen=True)
class DebitNoteItem:
    name: str
    quantity: Decimal
    unit: str = ""


@dataclass(frozen=True)
class DebitNoteData:
    supplier_name: str
    bill_number: str
    items: Sequence[DebitNoteItem]
    amount: Decimal
    kind: str = "short"  # short, damage, extra, missing_invoice


_KIND_LABELS = {
    "en": {
        "short": "short supply",
        "damage": "damaged goods",
        "extra": "extra supply",
        "missing_invoice": "missing invoice",
    },
    "hi": {
        "short": "कम माल मिला",
        "damage": "खराब माल",
        "extra": "ज़्यादा माल आया",
        "missing_invoice": "बिल नहीं मिला",
    },
}


def _fmt_qty(q: Decimal) -> str:
    text = format(Decimal(str(q)).normalize(), "f")
    return text


def _fmt_amount(a: Decimal) -> str:
    return f"₹{Decimal(str(a)).quantize(Decimal('0.01'), ROUND_HALF_UP):,.2f}"


def _item_line(item: DebitNoteItem) -> str:
    qty = f"{_fmt_qty(item.quantity)} {item.unit}".strip()
    return f"- {item.name}: {qty}"


def render(dispute: DebitNoteData, lang: str = "en") -> str:
    """Return the debit note text in `en` or `hi`. Unknown languages use English."""
    lang = lang if lang in _KIND_LABELS else "en"
    reason = _KIND_LABELS[lang].get(dispute.kind, dispute.kind)
    items = "\n".join(_item_line(i) for i in dispute.items)
    amount = _fmt_amount(dispute.amount)
    if lang == "hi":
        return (
            f"नमस्ते {dispute.supplier_name},\n"
            f"डेबिट नोट: बिल नं. {dispute.bill_number} ({reason})\n"
            f"{items}\n"
            f"कुल राशि: {amount}\n"
            "कृपया क्रेडिट नोट भेजें या राशि समायोजित करें। धन्यवाद।"
        )
    return (
        f"Hello {dispute.supplier_name},\n"
        f"Debit note for bill no. {dispute.bill_number} ({reason})\n"
        f"{items}\n"
        f"Total amount: {amount}\n"
        "Please send a credit note or adjust this amount. Thank you."
    )


def whatsapp_link(phone: str, text: str) -> str:
    """Return `https://wa.me/{digits}?text={urlencoded}`.

    A bare 10-digit Indian number gets the 91 country code. The user taps send.
    """
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(text, safe='')}"
