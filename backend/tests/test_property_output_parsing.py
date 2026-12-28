"""Property test for model output parsing (requirement 5.9)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.extractors.parsing import ExtractionParseError, parse_extraction, strip_code_fences
from app.schemas.extraction import ExtractionResult, LineItem

# Feature: munshi-app, Property 8: Model output parsing round trip
# **Validates: Requirements 5.9**

# --- Strategies -------------------------------------------------------------------------------

# Text the schema keeps as written: not blank and with no outer whitespace (the schema strips it).
# Braces, quotes, backslashes and backticks are included because they appear on real bills and
# must not confuse the fence stripper or the JSON parser.
_text = (
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs", "Cc", "Zl", "Zp")),
        min_size=1,
        max_size=30,
    )
    .filter(lambda s: s == s.strip() and s != "")
)
_opt_text = st.none() | _text

# Money, quantity and rate values: up to 3 decimal places, up to 11 whole digits, signed.
_money = st.none() | st.decimals(
    min_value=Decimal("-99999999999.999"),
    max_value=Decimal("99999999999.999"),
    allow_nan=False,
    allow_infinity=False,
    places=3,
)
_opt_date = st.none() | st.dates()

_line_items = st.builds(
    LineItem,
    name=_opt_text,
    hsn=_opt_text,
    quantity=_money,
    unit=_opt_text,
    rate=_money,
    discount=_money,
    amount=_money,
    gst_rate=_money,
    mrp=_money,
    expiry=_opt_date,
)

_results = st.builds(
    ExtractionResult,
    bill_type=st.sampled_from([None, "tax_invoice", "bill_of_supply", "kacha"]),
    supplier_name=_opt_text,
    supplier_gstin=_opt_text,
    buyer_gstin=_opt_text,
    bill_number=_opt_text,
    bill_date=_opt_date,
    lines=st.lists(_line_items, max_size=5),
    bill_discount=_money,
    other_charges=_money,
    taxable_value=_money,
    cgst=_money,
    sgst=_money,
    igst=_money,
    round_off=_money,
    total=_money,
)

_whitespace = st.text(alphabet=" \t\r\n", max_size=4)
_fence_tags = st.sampled_from(["", "json", "JSON", "Json", "json5", "my-lang_1"])
_newlines = st.sampled_from(["\n", "\r\n"])


@st.composite
def _model_replies(draw: st.DrawFn) -> tuple[ExtractionResult, str]:
    """An ExtractionResult and the text a model might send back for it."""
    result = draw(_results)
    # Money goes out as strings (Decimal in JSON mode), as the prompt asks the model to do.
    data = result.model_dump(mode="json", exclude_none=draw(st.booleans()))
    body = json.dumps(
        data,
        indent=draw(st.sampled_from([None, 2])),
        ensure_ascii=draw(st.booleans()),
    )
    outer_before, outer_after = draw(_whitespace), draw(_whitespace)

    if not draw(st.booleans()):
        return result, f"{outer_before}{body}{outer_after}"

    tag = draw(_fence_tags)
    # A language tag must be followed by a line break, otherwise it would merge with the JSON.
    open_break = draw(_newlines) if tag else draw(st.sampled_from(["", "\n", "\r\n"]))
    close_break = draw(st.sampled_from(["", "\n", "\r\n"]))
    inner_pad = draw(st.sampled_from(["", " ", "\t"]))
    fenced = f"```{tag}{inner_pad}{open_break}{body}{close_break}{inner_pad}```"
    return result, f"{outer_before}{fenced}{outer_after}"


# --- Property ---------------------------------------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(reply=_model_replies())
def test_property_8_model_output_parsing_round_trip(
    reply: tuple[ExtractionResult, str],
) -> None:
    # Feature: munshi-app, Property 8: Model output parsing round trip
    original, text = reply

    parsed = parse_extraction(text)

    assert parsed == original
    # Fence stripping leaves JSON that carries the same content.
    assert ExtractionResult.model_validate_json(strip_code_fences(text)) == original


# --- Examples ---------------------------------------------------------------------------------


def test_fenced_json_with_and_without_tag_parses_to_the_same_result() -> None:
    body = '{"bill_number": "TI/26-27/0555", "total": "2530.30", "lines": []}'
    expected = ExtractionResult(bill_number="TI/26-27/0555", total=Decimal("2530.30"))

    assert parse_extraction(body) == expected
    assert parse_extraction(f"```json\n{body}\n```") == expected
    assert parse_extraction(f"\n  ```\n{body}\n```  \n") == expected


def test_non_json_text_is_rejected() -> None:
    with pytest.raises(ExtractionParseError):
        parse_extraction("```json\nsorry, I cannot read this bill\n```")
