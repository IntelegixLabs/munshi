"""Plain-English and Hindi reasons for every check (requirement 9.20).

A failed check carries a message key and params. ``render`` turns them into text in one
language, and ``render_both`` returns English and Hindi together. Templates use ``str.format``
fields. Two extra format specs exist:

* ``{amount:inr}`` formats a number as rupees with Indian grouping, ``₹14,771.00``.
* ``{rate:pct}`` formats a percent without trailing zeros, ``5%``.

A missing param raises ``KeyError`` and an unknown key raises ``KeyError``, so a typo in a check
shows up in tests instead of reaching a shopkeeper.
"""

from __future__ import annotations

import string
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

Lang = Literal["en", "hi"]

CHECK_IDS: tuple[str, ...] = (
    "gstin_checksum",
    "buyer_gstin",
    "tax_type",
    "line_math",
    "taxable_sum",
    "tax_rate",
    "total_math",
    "bill_number",
    "future_date",
    "duplicate",
)


@dataclass(frozen=True)
class Message:
    en: str
    hi: str


MESSAGES: dict[str, Message] = {
    # gstin_checksum: params gstin, label ("supplier" or "buyer")
    "gstin_checksum.bad_format": Message(
        en="The {label} GSTIN {gstin} is not in the right format. A GSTIN has 15 letters and digits.",
        hi="{label} का GSTIN {gstin} सही रूप में नहीं है। GSTIN में 15 अक्षर और अंक होते हैं।",
    ),
    "gstin_checksum.bad_checksum": Message(
        en="The {label} GSTIN {gstin} has a wrong last character. It should be {expected}. A digit may have been misread.",
        hi="{label} के GSTIN {gstin} का आख़िरी अक्षर गलत है। यह {expected} होना चाहिए। हो सकता है कोई अंक गलत पढ़ा गया हो।",
    ),
    "gstin_checksum.missing": Message(
        en="The {label} GSTIN is missing on this bill.",
        hi="इस बिल पर {label} का GSTIN नहीं मिला।",
    ),
    "gstin_checksum.auto_fixed": Message(
        en="The {label} GSTIN was read as {original} and corrected to {fixed} because a letter and a digit were mixed up.",
        hi="{label} का GSTIN {original} पढ़ा गया था और उसे {fixed} किया गया, क्योंकि अक्षर और अंक आपस में बदल गए थे।",
    ),
    # buyer_gstin: params gstin, shop_gstin
    "buyer_gstin.mismatch": Message(
        en="The buyer GSTIN {gstin} is not your shop's GSTIN {shop_gstin}. You cannot claim tax credit on this bill.",
        hi="खरीदार का GSTIN {gstin} आपकी दुकान के GSTIN {shop_gstin} से अलग है। इस बिल पर टैक्स क्रेडिट नहीं मिलेगा।",
    ),
    "buyer_gstin.missing": Message(
        en="The buyer GSTIN is missing, so your shop's GSTIN {shop_gstin} cannot be matched. You cannot claim tax credit on this bill.",
        hi="खरीदार का GSTIN नहीं मिला, इसलिए आपकी दुकान के GSTIN {shop_gstin} से मिलान नहीं हो सका। इस बिल पर टैक्स क्रेडिट नहीं मिलेगा।",
    ),
    # tax_type: params supplier_state, buyer_state
    "tax_type.igst_expected": Message(
        en="The supplier is in state {supplier_state} and you are in state {buyer_state}, so the bill should charge IGST. It charges CGST or SGST.",
        hi="सप्लायर राज्य {supplier_state} में है और आप राज्य {buyer_state} में हैं, इसलिए बिल में IGST लगना चाहिए। बिल में CGST या SGST लगा है।",
    ),
    "tax_type.cgst_sgst_expected": Message(
        en="The supplier and you are both in state {supplier_state}, so the bill should charge CGST and SGST. It charges IGST.",
        hi="सप्लायर और आप दोनों राज्य {supplier_state} में हैं, इसलिए बिल में CGST और SGST लगना चाहिए। बिल में IGST लगा है।",
    ),
    # params description_en, description_hi (from the place-of-supply exception)
    "tax_type.place_of_supply_review": Message(
        en="The tax type may differ from the usual state rule because of {description_en}. Please check it.",
        hi="{description_hi} के कारण टैक्स का प्रकार सामान्य राज्य नियम से अलग हो सकता है। कृपया जाँच लें।",
    ),
    # line_math: params line (1-based), quantity, rate, discount, expected, actual
    "line_math.mismatch": Message(
        en="Line {line}: {quantity} × {rate:inr} less {discount:inr} discount is {expected:inr}, but the bill shows {actual:inr}.",
        hi="लाइन {line}: {quantity} × {rate:inr} में से {discount:inr} छूट घटाने पर {expected:inr} बनता है, पर बिल में {actual:inr} लिखा है।",
    ),
    "line_math.incomplete": Message(
        en="Line {line}: quantity, rate or amount could not be read, so the line cannot be checked.",
        hi="लाइन {line}: मात्रा, दर या रकम पढ़ी नहीं जा सकी, इसलिए लाइन की जाँच नहीं हो सकती।",
    ),
    # taxable_sum: params expected, actual
    "taxable_sum.mismatch": Message(
        en="The lines, less the bill discount and plus taxable charges, add up to {expected:inr}, but the bill shows taxable value {actual:inr}.",
        hi="लाइनों का जोड़, बिल की छूट घटाकर और टैक्स वाले खर्च जोड़कर, {expected:inr} बनता है, पर बिल में टैक्सेबल वैल्यू {actual:inr} लिखी है।",
    ),
    # taxable_sum: no params. Used when line amounts or the taxable value are missing.
    "taxable_sum.unreadable": Message(
        en="The line amounts or the taxable value could not be read, so the taxable value cannot be checked.",
        hi="लाइनों की रकम या टैक्सेबल वैल्यू पढ़ी नहीं जा सकी, इसलिए टैक्सेबल वैल्यू की जाँच नहीं हो सकती।",
    ),
    # tax_rate: params rate, taxable, expected, actual
    "tax_rate.mismatch": Message(
        en="At {rate:pct} on {taxable:inr}, the tax should be {expected:inr}, but the bill shows {actual:inr}.",
        hi="{taxable:inr} पर {rate:pct} के हिसाब से टैक्स {expected:inr} होना चाहिए, पर बिल में {actual:inr} लिखा है।",
    ),
    "tax_rate.missing_rate": Message(
        en="No GST rate is printed or on file for this group, so the tax cannot be checked.",
        hi="इस समूह के लिए कोई GST दर छपी या दर्ज नहीं है, इसलिए टैक्स की जाँच नहीं हो सकती।",
    ),
    # total_math: params expected, actual
    "total_math.mismatch": Message(
        en="Taxable value, plus tax, plus round off adds up to {expected:inr}, but the bill total is {actual:inr}.",
        hi="टैक्सेबल वैल्यू, टैक्स और राउंड ऑफ का जोड़ {expected:inr} बनता है, पर बिल का कुल {actual:inr} है।",
    ),
    # total_math: no params. Used when the taxable value or the total is missing.
    "total_math.unreadable": Message(
        en="The taxable value or the total could not be read, so the total cannot be checked.",
        hi="टैक्सेबल वैल्यू या कुल रकम पढ़ी नहीं जा सकी, इसलिए कुल की जाँच नहीं हो सकती।",
    ),
    # total_math: params round_off
    "total_math.round_off_too_large": Message(
        en="The round off of {round_off:inr} is more than ₹1, which is too large for rounding.",
        hi="राउंड ऑफ {round_off:inr} है, जो ₹1 से ज़्यादा है। इतना राउंड ऑफ नहीं हो सकता।",
    ),
    # bill_number: params bill_number
    "bill_number.no_digit": Message(
        en="The bill number {bill_number} has no digit. A real bill number has at least one number in it.",
        hi="बिल नंबर {bill_number} में कोई अंक नहीं है। असली बिल नंबर में कम से कम एक अंक होता है।",
    ),
    "bill_number.missing": Message(
        en="The bill number could not be read.",
        hi="बिल नंबर पढ़ा नहीं जा सका।",
    ),
    # future_date: params bill_date, today
    "future_date.after_today": Message(
        en="The bill date {bill_date} is after today ({today}).",
        hi="बिल की तारीख {bill_date} आज ({today}) के बाद की है।",
    ),
    "future_date.missing": Message(
        en="The bill date could not be read.",
        hi="बिल की तारीख पढ़ी नहीं जा सकी।",
    ),
    # duplicate: params bill_number, financial_year
    "duplicate.exists": Message(
        en="You already have bill {bill_number} from this supplier in financial year {financial_year}.",
        hi="इस सप्लायर का बिल {bill_number} वित्त वर्ष {financial_year} में आपके पास पहले से है।",
    ),
}

#: Words for the party named in GSTIN messages, so the sentence reads naturally in each language.
PARTY_LABELS: dict[str, Message] = {
    "supplier": Message(en="supplier", hi="सप्लायर"),
    "buyer": Message(en="buyer", hi="खरीदार"),
}


def _group_indian(integer_digits: str) -> str:
    if len(integer_digits) <= 3:
        return integer_digits
    head, tail = integer_digits[:-3], integer_digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def format_inr(value: Decimal | int | str) -> str:
    """``Decimal("14771")`` becomes ``₹14,771.00``. Indian grouping, two decimals, half-up."""
    amount = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if amount < 0 else ""
    whole, _, fraction = f"{abs(amount):f}".partition(".")
    return f"{sign}₹{_group_indian(whole)}.{fraction}"


def format_percent(value: Decimal | int | str) -> str:
    """``Decimal("5.00")`` becomes ``5%`` and ``Decimal("2.50")`` becomes ``2.5%``."""
    text = f"{Decimal(value):f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}%"


class _Formatter(string.Formatter):
    def format_field(self, value: Any, format_spec: str) -> str:
        if format_spec == "inr":
            return format_inr(value)
        if format_spec == "pct":
            return format_percent(value)
        if isinstance(value, Decimal) and not format_spec:
            return f"{value:f}"
        if isinstance(value, date) and not format_spec:
            return value.strftime("%d-%m-%Y")
        return super().format_field(value, format_spec)


_FORMATTER = _Formatter()


def render(key: str, params: Mapping[str, Any], lang: Lang) -> str:
    """Text of message ``key`` in ``lang`` (``"en"`` or ``"hi"``) with ``params`` filled in.

    A ``label`` param of ``"supplier"`` or ``"buyer"`` is translated into the target language.
    """
    message = MESSAGES[key]
    template = message.en if lang == "en" else message.hi
    values = dict(params)
    label = values.get("label")
    if isinstance(label, str) and label in PARTY_LABELS:
        party = PARTY_LABELS[label]
        values["label"] = party.en if lang == "en" else party.hi
    return _FORMATTER.vformat(template, (), values)


def render_both(key: str, params: Mapping[str, Any]) -> tuple[str, str]:
    """``(english, hindi)`` text for message ``key``."""
    return render(key, params, "en"), render(key, params, "hi")
