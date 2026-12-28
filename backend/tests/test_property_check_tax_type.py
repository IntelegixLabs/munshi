"""Property test for the tax type check (requirements 9.5, 9.6)."""
from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.rules.checks import ShopContext, tax_type
from app.schemas.extraction import ExtractionResult

# Feature: munshi-app, Property 17: Tax type follows state codes
# **Validates: Requirements 9.5, 9.6**

# Two-digit state codes. Place-of-supply triggers are switched off with exceptions=(), so only
# the state-code rule is under test.
_STATE = st.integers(min_value=1, max_value=99).map(lambda n: f"{n:02d}")
_SUFFIX = st.text(alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ0123456789", min_size=13, max_size=13)
_POSITIVE = st.decimals(
    min_value=Decimal("0.01"), max_value=Decimal("999999.99"), places=2, allow_nan=False
)
# "Not charged" is either missing or zero.
_ABSENT = st.sampled_from([None, Decimal("0"), Decimal("0.00")])
_OPTIONAL_AMOUNT = st.one_of(_ABSENT, _POSITIVE)


@st.composite
def _states(draw, same: bool) -> tuple[str, str]:
    shop_state = draw(_STATE)
    supplier_state = shop_state if same else draw(_STATE.filter(lambda s: s != shop_state))
    return shop_state, supplier_state


def _build(shop_state: str, supplier_state: str, suffix: str, cgst, sgst, igst):
    shop = ShopContext(gstin=shop_state + suffix)
    bill = ExtractionResult(
        supplier_name="Some Supplier",
        supplier_gstin=supplier_state + suffix,
        cgst=cgst,
        sgst=sgst,
        igst=igst,
    )
    return shop, bill


@settings(max_examples=100, deadline=None)
@given(states=_states(same=True), suffix=_SUFFIX, cgst=_OPTIONAL_AMOUNT, sgst=_OPTIONAL_AMOUNT, igst=_ABSENT)
def test_same_state_with_cgst_sgst_only_passes(states, suffix, cgst, sgst, igst) -> None:
    shop, bill = _build(*states, suffix, cgst, sgst, igst)
    outcome = tax_type(bill, shop, exceptions=())
    assert outcome.passed and not outcome.skipped


@settings(max_examples=100, deadline=None)
@given(
    states=_states(same=True),
    suffix=_SUFFIX,
    cgst=_OPTIONAL_AMOUNT,
    sgst=_OPTIONAL_AMOUNT,
    igst=_POSITIVE,
)
def test_same_state_with_igst_fails(states, suffix, cgst, sgst, igst) -> None:
    shop, bill = _build(*states, suffix, cgst, sgst, igst)
    outcome = tax_type(bill, shop, exceptions=())
    assert not outcome.passed
    assert outcome.check == "tax_type"
    assert outcome.field == "igst"
    assert outcome.message_key == "tax_type.cgst_sgst_expected"
    assert outcome.reason_en and outcome.reason_hi


@settings(max_examples=100, deadline=None)
@given(states=_states(same=False), suffix=_SUFFIX, cgst=_ABSENT, sgst=_ABSENT, igst=_OPTIONAL_AMOUNT)
def test_different_state_with_igst_only_passes(states, suffix, cgst, sgst, igst) -> None:
    shop, bill = _build(*states, suffix, cgst, sgst, igst)
    outcome = tax_type(bill, shop, exceptions=())
    assert outcome.passed and not outcome.skipped


@settings(max_examples=100, deadline=None)
@given(
    states=_states(same=False),
    suffix=_SUFFIX,
    split=st.one_of(
        st.tuples(_POSITIVE, _OPTIONAL_AMOUNT),
        st.tuples(_ABSENT, _POSITIVE),
    ),
    igst=_OPTIONAL_AMOUNT,
)
def test_different_state_with_cgst_or_sgst_fails(states, suffix, split, igst) -> None:
    cgst, sgst = split
    shop, bill = _build(*states, suffix, cgst, sgst, igst)
    outcome = tax_type(bill, shop, exceptions=())
    assert not outcome.passed
    assert outcome.check == "tax_type"
    assert outcome.field == ("cgst" if cgst else "sgst")
    assert outcome.message_key == "tax_type.igst_expected"
    assert outcome.reason_en and outcome.reason_hi
