"""Property test for non-GST purchases (requirements 11.2, 11.3, 11.4)."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.rules import checks, gstin
from app.rules.checks import ExistingBillKey, ShopContext
from app.rules.engine import (
    GST_ONLY_CHECKS,
    failing_checks,
    fields_to_reread,
    is_non_gst_purchase,
    run_checks,
)
from app.rules.financial_year import financial_year
from app.rules.messages import CHECK_IDS
from app.schemas.extraction import ExtractionResult, LineItem

# Feature: munshi-app, Property 28: Non-GST purchases
# **Validates: Requirements 11.2, 11.3, 11.4**

TODAY = date(2026, 11, 15)
SHOP = ShopContext(gstin="36RUCPK1142D2ZQ")
OTHER_CHECKS = tuple(c for c in CHECK_IDS if c not in GST_ONLY_CHECKS)

NON_GST_TYPES = ("bill_of_supply", "kacha")
BILL_TYPES = ("tax_invoice", *NON_GST_TYPES)
REGISTRATIONS = ("regular", "composition", "unregistered")


def money(paise: int) -> Decimal:
    return Decimal(paise).scaleb(-2)


# ---- generators ---------------------------------------------------------------------------


@st.composite
def valid_gstins(draw) -> str:
    """A GSTIN with a correct check character."""
    state = draw(st.integers(min_value=1, max_value=37).map(lambda n: f"{n:02d}"))
    pan = draw(st.text("ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=5, max_size=5))
    digits = draw(st.text("0123456789", min_size=4, max_size=4))
    pan_check = draw(st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
    entity = draw(st.sampled_from("123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
    body = f"{state}{pan}{digits}{pan_check}{entity}Z"
    return body + gstin.check_char(body)


# A real valid GSTIN, the same one with an O/0 type mix-up, a wrong check character, and junk.
_supplier_gstin = st.one_of(
    st.none(),
    st.just(""),
    st.just("10QLHFO3278C3ZJ"),
    st.just("1OQLHFO3278C3ZJ"),
    st.just("10QLHFO3278C3ZX"),
    st.just("NOT-A-GSTIN"),
    valid_gstins(),
)
_buyer_gstin = st.one_of(st.none(), st.just(SHOP.gstin), st.just("10QLHFO3278C3ZJ"), valid_gstins())

_line = st.builds(
    LineItem,
    name=st.sampled_from(["Moong Dal", "Rice", "Oil"]),
    hsn=st.sampled_from(["0713", "1006", "1512"]),
    quantity=st.one_of(st.none(), st.integers(1, 100_000).map(lambda n: Decimal(n).scaleb(-3))),
    rate=st.one_of(st.none(), st.integers(1, 100_000).map(money)),
    discount=st.one_of(st.none(), st.integers(0, 5_000).map(money)),
    amount=st.one_of(st.none(), st.integers(0, 5_000_000).map(money)),
    gst_rate=st.one_of(st.none(), st.sampled_from([Decimal(r) for r in (0, 5, 12, 18, 28)])),
)

_bill_number = st.one_of(
    st.none(),
    st.just(""),
    st.sampled_from(["TI/26-27/0555", "ABC", "0555", "A-1"]),
    st.text("ABC/-0123456789", min_size=1, max_size=8),
)

_optional_money = st.one_of(st.none(), st.integers(0, 5_000_000).map(money))


@st.composite
def extractions(draw) -> ExtractionResult:
    return ExtractionResult(
        bill_type=draw(st.sampled_from([None, *BILL_TYPES])),
        supplier_name=draw(st.sampled_from([None, "Om Sai Provisions", "Other Traders"])),
        supplier_gstin=draw(_supplier_gstin),
        buyer_gstin=draw(_buyer_gstin),
        bill_number=draw(_bill_number),
        bill_date=draw(
            st.one_of(st.none(), st.integers(-400, 60).map(lambda d: TODAY + timedelta(days=d)))
        ),
        lines=draw(st.lists(_line, min_size=0, max_size=3)),
        bill_discount=draw(_optional_money),
        other_charges=draw(_optional_money),
        taxable_value=draw(_optional_money),
        cgst=draw(_optional_money),
        sgst=draw(_optional_money),
        igst=draw(_optional_money),
        round_off=draw(st.one_of(st.none(), st.integers(-250, 250).map(money))),
        total=draw(_optional_money),
    )


@st.composite
def bundles(draw) -> tuple[ExtractionResult, list[ExistingBillKey]]:
    """A bill and the bills on file: unrelated ones, plus (sometimes) one that makes it a duplicate."""
    extraction = draw(extractions())
    keys = [
        ExistingBillKey(
            supplier_gstin="10QLHFO3278C3ZJ",
            supplier_name="Om Sai Provisions",
            bill_number="TI/26-27/0001",
            financial_year="2026-27",
        )
    ]
    if draw(st.booleans()) and extraction.bill_number and extraction.bill_date:
        keys.append(
            ExistingBillKey(
                supplier_gstin=extraction.supplier_gstin,
                supplier_name=extraction.supplier_name,
                bill_number=extraction.bill_number,
                financial_year=financial_year(extraction.bill_date),
            )
        )
    return extraction, keys


_non_gst_reason = st.one_of(
    # a bill type other than tax_invoice, with any supplier registration
    st.tuples(st.sampled_from(NON_GST_TYPES), st.sampled_from(REGISTRATIONS)),
    # a tax invoice from an unregistered or composition supplier
    st.tuples(st.just("tax_invoice"), st.sampled_from(("composition", "unregistered"))),
)


def _direct_other_checks(extraction: ExtractionResult, existing) -> dict[str, checks.CheckOutcome]:
    """The six checks that still run, called one by one on the extraction as read."""
    return {
        "line_math": checks.line_math(extraction),
        "taxable_sum": checks.taxable_sum(extraction),
        "total_math": checks.total_math(extraction),
        "bill_number": checks.bill_number(extraction),
        "future_date": checks.future_date(extraction, TODAY),
        "duplicate": checks.duplicate(extraction, existing),
    }


# ---- properties ---------------------------------------------------------------------------


@settings(max_examples=200, deadline=None)
@given(bundle=bundles(), reason=_non_gst_reason)
# A bill that fails every GST check: the skipped outcomes must still pass.
@example(
    bundle=(ExtractionResult(bill_type="kacha", supplier_gstin="NOT-A-GSTIN", buyer_gstin=None), []),
    reason=("kacha", "unregistered"),
)
def test_non_gst_skips_gst_checks_and_keeps_the_rest(bundle, reason):
    extraction, existing = bundle
    kind, registration = reason

    outcomes = run_checks(
        extraction, SHOP, existing, [], TODAY, bill_type=kind, supplier_registration=registration
    )

    # One outcome per check id, in order (11.2, 11.3).
    assert [o.check for o in outcomes] == list(CHECK_IDS)
    by_id = {o.check: o for o in outcomes}

    # 11.2: the four GST-only checks are skipped. A skip is a pass with no field and no reason,
    # so no GST credit flag is raised and the bill is never blocked for missing GST details.
    for check_id in GST_ONLY_CHECKS:
        outcome = by_id[check_id]
        assert outcome.skipped and outcome.passed
        assert outcome.field is None and outcome.reason_en is None and outcome.reason_hi is None
        assert outcome.fix is None

    # 11.3: the other six still run and equal the individual checks. (A check may skip itself
    # when its own input is unreadable, so equality is the right test, not ``not skipped``.)
    direct = _direct_other_checks(extraction, existing)
    for check_id in OTHER_CHECKS:
        assert by_id[check_id] == direct[check_id]

    # The only failures are among the six checks that still run, and only they feed Reread.
    failed = {o.check for o in failing_checks(outcomes)}
    assert failed <= set(OTHER_CHECKS)
    assert failed == {c for c in OTHER_CHECKS if not direct[c].passed}
    reread = fields_to_reread(outcomes)
    assert "buyer_gstin" not in reread
    # The supplier GSTIN is not re-read for a non-GST purchase unless the duplicate check asks.
    if "duplicate" not in failed:
        assert "supplier_gstin" not in reread

    # 11.4: no GSTIN repair is applied to a non-GST purchase.
    assert all(o.fix is None for o in outcomes)


@settings(max_examples=200, deadline=None)
@given(bundle=bundles(), registration=st.sampled_from(REGISTRATIONS))
def test_non_gst_results_equal_gst_results_for_the_six_checks(bundle, registration):
    """Same bill as a tax invoice and as a non-GST purchase: the six shared checks agree.

    Only a GSTIN type repair (O/0, I/1) may change what a GST run feeds to the six checks, and
    only ``duplicate`` reads the supplier GSTIN. Those runs are left out of the comparison.
    """
    extraction, existing = bundle
    as_gst = run_checks(
        extraction, SHOP, existing, [], TODAY, bill_type="tax_invoice", supplier_registration="regular"
    )
    as_kacha = run_checks(
        extraction, SHOP, existing, [], TODAY, bill_type="kacha", supplier_registration=registration
    )
    gst = {o.check: o for o in as_gst}
    non_gst = {o.check: o for o in as_kacha}

    repaired = gst["gstin_checksum"].fix is not None
    for check_id in OTHER_CHECKS:
        if repaired and check_id == "duplicate":
            continue
        assert non_gst[check_id] == gst[check_id]

    # The GST run always judges the GSTIN and buyer GSTIN. The non-GST run skips all four.
    assert not gst["gstin_checksum"].skipped and not gst["buyer_gstin"].skipped
    for check_id in GST_ONLY_CHECKS:
        assert non_gst[check_id].skipped and non_gst[check_id].passed


@settings(max_examples=100, deadline=None)
@given(
    supplier=st.sampled_from(["NOT-A-GSTIN", "10QLHFO3278C3ZX", None]),
    buyer=st.sampled_from([None, "10QLHFO3278C3ZJ"]),
    kind=st.sampled_from(NON_GST_TYPES),
)
def test_gst_failures_on_a_tax_invoice_become_skips_on_a_non_gst_bill(supplier, buyer, kind):
    """The same bad GST details fail a tax invoice and do not count against a non-GST bill."""
    bad = ExtractionResult(supplier_gstin=supplier, buyer_gstin=buyer, bill_number="1")
    gst = {o.check: o for o in run_checks(bad, SHOP, [], [], TODAY, bill_type="tax_invoice")}
    non_gst = {o.check: o for o in run_checks(bad, SHOP, [], [], TODAY, bill_type=kind)}

    assert not gst["gstin_checksum"].passed
    assert not gst["buyer_gstin"].passed
    for check_id in ("gstin_checksum", "buyer_gstin", "tax_type", "tax_rate"):
        assert non_gst[check_id].skipped and non_gst[check_id].passed
    assert {"gstin_checksum", "buyer_gstin"}.isdisjoint(
        o.check for o in failing_checks(non_gst.values())
    )


@settings(max_examples=100, deadline=None)
@given(
    bill_type=st.sampled_from([None, *BILL_TYPES]),
    registration=st.sampled_from([None, *REGISTRATIONS]),
)
def test_is_non_gst_purchase_classification(bill_type, registration):
    expected = (bill_type is not None and bill_type != "tax_invoice") or registration in (
        "composition",
        "unregistered",
    )
    assert is_non_gst_purchase(bill_type, registration) is expected


@settings(max_examples=100, deadline=None)
@given(extraction=extractions())
def test_bill_type_defaults_to_the_extracted_type(extraction):
    """Without an explicit ``bill_type``, the type read from the bill decides."""
    outcomes = {o.check: o for o in run_checks(extraction, SHOP, [], [], TODAY)}
    skipped = {c for c, o in outcomes.items() if o.skipped and c in GST_ONLY_CHECKS}
    if extraction.bill_type in NON_GST_TYPES:
        assert skipped == set(GST_ONLY_CHECKS)
    else:
        assert not skipped or skipped <= {"tax_type", "tax_rate"}
        assert not outcomes["gstin_checksum"].skipped
        assert not outcomes["buyer_gstin"].skipped
