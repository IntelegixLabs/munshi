"""Place-of-supply exceptions (requirement 9.7).

Normally the first two digits of the supplier and buyer GSTINs decide CGST plus SGST (same
state) or IGST (different states). A short list of cases breaks that rule. When one may apply,
``tax_type`` is flagged for review instead of passing or failing on state codes alone.

The list is data, not code. ``DEFAULT_EXCEPTIONS`` is the documented starting set. A deployment
can pass its own tuple to ``find_exception``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class PlaceOfSupplyException:
    """One case that may override the state-code rule.

    ``key`` is a stable id used in message params. ``state_codes`` match when the supplier or
    buyer GSTIN starts with one of them. ``keywords`` match as whole words or phrases in the
    printed bill text, ignoring case. Either kind of match flags the exception.
    """

    key: str
    description_en: str
    description_hi: str
    state_codes: frozenset[str] = frozenset()
    keywords: tuple[str, ...] = ()


DEFAULT_EXCEPTIONS: tuple[PlaceOfSupplyException, ...] = (
    PlaceOfSupplyException(
        key="special_state_code",
        description_en="a GSTIN with state code 96, 97 or 99 (outside India, other territory or centre)",
        description_hi="राज्य कोड 96, 97 या 99 वाला GSTIN (भारत से बाहर, अन्य क्षेत्र या केंद्र)",
        state_codes=frozenset({"96", "97", "99"}),
    ),
    PlaceOfSupplyException(
        key="sez",
        description_en="a supply to or from a Special Economic Zone",
        description_hi="विशेष आर्थिक क्षेत्र (SEZ) को या वहाँ से माल की आपूर्ति",
        keywords=("sez", "special economic zone"),
    ),
    PlaceOfSupplyException(
        key="bill_to_ship_to",
        description_en="a bill-to ship-to sale, where goods go to a different place than the bill",
        description_hi="बिल-टू शिप-टू बिक्री, जहाँ माल बिल के पते से अलग जगह जाता है",
        keywords=("bill to ship to", "bill-to-ship-to", "bill to - ship to"),
    ),
    PlaceOfSupplyException(
        key="import_export",
        description_en="an import, an export or a sale on the high seas",
        description_hi="आयात, निर्यात या हाई सीज़ पर बिक्री",
        keywords=("import", "export", "deemed export", "high seas"),
    ),
)


def _state_code(gstin: str | None) -> str | None:
    if gstin and len(gstin) >= 2 and gstin[:2].isdigit():
        return gstin[:2]
    return None


def _keyword_found(keyword: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(keyword.casefold())}(?!\w)", text) is not None


def find_exception(
    supplier_gstin: str | None,
    buyer_gstin: str | None,
    text_hints: Iterable[str] = (),
    exceptions: Iterable[PlaceOfSupplyException] = DEFAULT_EXCEPTIONS,
) -> PlaceOfSupplyException | None:
    """First exception that may apply to this bill, or None.

    ``text_hints`` is the printed text worth scanning, such as the supplier name and item names.
    """
    codes = {c for c in (_state_code(supplier_gstin), _state_code(buyer_gstin)) if c}
    text = " ".join(h for h in text_hints if h).casefold()
    for exception in exceptions:
        if codes & exception.state_codes:
            return exception
        if text and any(_keyword_found(k, text) for k in exception.keywords):
            return exception
    return None
