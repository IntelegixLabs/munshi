"""Property test for the buyer GSTIN check (requirement 9.4)."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import ShopContext, buyer_gstin
from app.schemas.extraction import ExtractionResult

# Feature: munshi-app, Property 16: Buyer GSTIN check
# **Validates: Requirements 9.4**

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# GSTIN-shaped text: 15 upper-case letters and digits. The check compares text, so the
# strings do not need a valid checksum.
gstins = st.text(alphabet=_ALPHABET, min_size=15, max_size=15)


@st.composite
def shop_and_buyer(draw: st.DrawFn) -> tuple[str, str]:
    """A shop GSTIN and a buyer GSTIN that is equal about half the time."""
    shop = draw(gstins)
    buyer = draw(st.one_of(st.just(shop), gstins))
    return shop, buyer


def _extraction(buyer: str | None) -> ExtractionResult:
    return ExtractionResult(buyer_gstin=buyer)


@settings(max_examples=200, deadline=None)
@given(pair=shop_and_buyer())
def test_buyer_gstin_passes_iff_equal_and_failure_blocks_credit(pair: tuple[str, str]) -> None:
    shop_gstin, buyer = pair
    outcome = buyer_gstin(_extraction(buyer), ShopContext(gstin=shop_gstin))

    assert outcome.check == "buyer_gstin"
    assert outcome.passed == (buyer == shop_gstin)
    if outcome.passed:
        assert not outcome.skipped
        assert outcome.reason_en is None and outcome.reason_hi is None
    else:
        # A failed buyer_gstin is what marks the tax credit as not eligible. It names the field
        # to highlight and carries a reason in both languages (requirement 9.20).
        assert outcome.field == "buyer_gstin"
        assert outcome.message_key == "buyer_gstin.mismatch"
        assert outcome.reason_en and outcome.reason_hi
        assert outcome.params == {"gstin": buyer, "shop_gstin": shop_gstin}


@settings(max_examples=100, deadline=None)
@given(shop_gstin=gstins, blank=st.sampled_from([None, "", "   "]))
def test_missing_buyer_gstin_fails(shop_gstin: str, blank: str | None) -> None:
    outcome = buyer_gstin(_extraction(blank), ShopContext(gstin=shop_gstin))

    assert not outcome.passed
    assert outcome.field == "buyer_gstin"
    assert outcome.reason_en and outcome.reason_hi
