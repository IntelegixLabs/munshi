"""Voice assistant: keyword intents and answer templates (requirement 23).

Everything here is a pure function. The route reads the numbers from the database and passes
them in, so an answer never contains a number that was not queried. No model is called.
Each builder returns ``(english, hindi)``.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from typing import Any

MAX_LISTED = 5

# Checked in this order; the first intent with a matching phrase wins. Phrases are matched as
# substrings of the normalised question (lowercase, no punctuation), so Hindi, English and
# Hinglish spellings can sit side by side.
INTENT_PHRASES: list[tuple[str, tuple[str, ...]]] = [
    ("overdue_bills", ("overdue", "over due", "past due", "late bill", "due ho gaye", "due ho gaya",
                       "samay nikal", "ओवरड्यू", "देर से", "समय निकल")),
    ("credit_at_risk", ("credit at risk", "credit risk", "gst credit", " itc ", "at risk", "khatre",
                        "khatra", "क्रेडिट", "खतरे", "ख़तरे", "जोखिम")),
    ("stock", ("stock", "maal", "inventory", "reorder", "स्टॉक", "माल", "सामान")),
    ("owed_to_me", ("owes me", "owe me", "owed to me", "udhaar", "udhar", "kisne", "milna", "milne",
                    "lene hain", "lena hai", "lene hai", "receivable", "customer", "उधार", "किसने",
                    "मिलना", "लेना", "लेने")),
    ("owe_suppliers", ("i owe", "owe", "dene hain", "dene hai", "dena hai", "dena hain", "kisko paise",
                       "kisko paisa", "payable", "supplier", "pay ", "देने", "देना", "किसको", "किसे",
                       "भुगतान")),
    ("headline", ("today", "aaj", "attention", "kya karna", "what should i do", "आज", "ध्यान", "क्या करना")),
]

SUPPORTED_QUESTIONS_EN = [
    "Kisko paise dene hain? (who do I owe)",
    "Which bills are overdue?",
    "What is my GST credit at risk?",
    "How much stock do I have?",
    "Who owes me? (udhaar)",
    "What needs my attention today?",
]
SUPPORTED_QUESTIONS_HI = [
    "किसको पैसे देने हैं?",
    "कौन से बिल ओवरड्यू हैं?",
    "मेरा GST क्रेडिट कितना खतरे में है?",
    "स्टॉक कितना है?",
    "मुझे किससे उधार लेना है?",
    "आज किस पर ध्यान देना है?",
]


def normalise(text: str) -> str:
    """Lowercase, drop punctuation, collapse spaces. Devanagari letters and marks are kept."""
    text = unicodedata.normalize("NFC", text or "").lower()
    kept = "".join(ch if (ch.isalnum() or unicodedata.category(ch).startswith("M")) else " " for ch in text)
    return re.sub(r"\s+", " ", kept).strip()


def match_intent(question: str) -> str | None:
    """The intent name for a question, or ``None`` when it is not supported."""
    padded = f" {normalise(question)} "
    if not padded.strip():
        return None
    for intent, phrases in INTENT_PHRASES:
        if any(phrase in padded for phrase in phrases):
            return intent
    return None


def has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text or "")


def pick_language(question: str, lang: str | None) -> str:
    if lang in ("en", "hi"):
        return lang
    return "hi" if has_devanagari(question) else "en"


def rs(amount: Decimal | str | int | float | None) -> str:
    return f"₹{Decimal(str(amount or 0)):,.2f}"


def _lines(rows: list[str]) -> str:
    return "\n".join(f"- {r}" for r in rows)


def _more(total: int, en: bool) -> list[str]:
    extra = total - MAX_LISTED
    if extra <= 0:
        return []
    return [f"+ {extra} more" if en else f"+ {extra} और"]


def owe_suppliers_answer(suppliers: list[dict[str, Any]], total: Decimal) -> tuple[str, str]:
    """``suppliers``: dicts with ``name``, ``open_amount`` (Decimal) and ``due_date`` (date), earliest due first."""
    if not suppliers:
        return "You do not owe any supplier right now.", "अभी किसी सप्लायर को कुछ देना बाकी नहीं है।"
    shown = suppliers[:MAX_LISTED]
    en = [f"{s['name']}: {rs(s['open_amount'])}, due {s['due_date']}" for s in shown] + _more(len(suppliers), True)
    hi = [f"{s['name']}: {rs(s['open_amount'])}, देय तारीख {s['due_date']}" for s in shown] + _more(len(suppliers), False)
    return (f"You owe {rs(total)} to {len(suppliers)} supplier(s):\n{_lines(en)}",
            f"आपको {len(suppliers)} सप्लायर को कुल {rs(total)} देना है:\n{_lines(hi)}")


def overdue_answer(bills: list[dict[str, Any]], total: Decimal) -> tuple[str, str]:
    """``bills``: dicts with ``name``, ``bill_number``, ``open_amount``, ``days_overdue``."""
    if not bills:
        return "No bill is overdue.", "कोई बिल ओवरड्यू नहीं है।"
    shown = bills[:MAX_LISTED]
    en = [f"{b['name'] or 'Supplier'} bill {b['bill_number'] or '-'}: {rs(b['open_amount'])}, {b['days_overdue']} days late"
          for b in shown] + _more(len(bills), True)
    hi = [f"{b['name'] or 'सप्लायर'} बिल {b['bill_number'] or '-'}: {rs(b['open_amount'])}, {b['days_overdue']} दिन देर"
          for b in shown] + _more(len(bills), False)
    return (f"{len(bills)} bill(s) are overdue, {rs(total)} in all:\n{_lines(en)}",
            f"{len(bills)} बिल ओवरड्यू हैं, कुल {rs(total)}:\n{_lines(hi)}")


def credit_at_risk_answer(amount: Decimal, period: str | None) -> tuple[str, str]:
    if period is None:
        return ("No GSTR-2B file has been uploaded yet, so I cannot tell your credit at risk.",
                "अभी कोई GSTR-2B फ़ाइल अपलोड नहीं हुई है, इसलिए खतरे में क्रेडिट नहीं बता सकता।")
    return (f"Your GST credit at risk for {period} is {rs(amount)}.",
            f"{period} के लिए आपका GST क्रेडिट {rs(amount)} खतरे में है।")


def stock_answer(items: list[dict[str, Any]], low: list[dict[str, Any]]) -> tuple[str, str]:
    """``items``: dicts with ``name``, ``quantity``, ``unit``. ``low``: the low-stock subset."""
    if not items:
        return "There are no items in stock records yet.", "स्टॉक में अभी कोई आइटम दर्ज नहीं है।"
    shown = low[:MAX_LISTED]
    names = ", ".join("{} ({})".format(i["name"], i["quantity"]) for i in shown)
    en_low = f" Low stock: {names}." if shown else " No item is low."
    hi_low = f" कम स्टॉक: {names}।" if shown else " कोई आइटम कम नहीं है।"
    return (f"You track {len(items)} item(s).{en_low}", f"आप {len(items)} आइटम का स्टॉक रखते हैं।{hi_low}")


def owed_to_me_answer(customers: list[dict[str, Any]], total: Decimal) -> tuple[str, str]:
    """``customers``: dicts with ``name`` and ``open_total``, largest first."""
    if not customers:
        return "No customer owes you anything.", "किसी ग्राहक का उधार बाकी नहीं है।"
    shown = customers[:MAX_LISTED]
    rows = [f"{c['name']}: {rs(c['open_total'])}" for c in shown]
    return (f"Customers owe you {rs(total)}:\n{_lines(rows + _more(len(customers), True))}",
            f"ग्राहकों से आपको कुल {rs(total)} लेना है:\n{_lines(rows + _more(len(customers), False))}")


def headline_answer(total: Decimal, count: int) -> tuple[str, str]:
    return (f"Money needing your attention today is {rs(total)} across {count} action(s).",
            f"आज ध्यान देने लायक रकम {rs(total)} है, {count} काम।")


def fallback_answer() -> tuple[str, str]:
    return ("Sorry, I cannot answer that. You can ask:\n" + _lines(SUPPORTED_QUESTIONS_EN),
            "माफ़ कीजिए, मैं इसका जवाब नहीं दे सकता। आप ये पूछ सकते हैं:\n" + _lines(SUPPORTED_QUESTIONS_HI))
