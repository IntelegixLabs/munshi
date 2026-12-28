"""The demo bills trip exactly the checks their guide says they do (no files are written)."""

from __future__ import annotations

import re

from app.schemas.extraction import ExtractionResult
from seeds.make_demo_bills import BILLS, draw_bill, verify
from seeds.make_sample_bills import BUYER_GSTIN


def test_every_demo_bill_trips_only_the_checks_it_is_meant_to(capsys) -> None:
    assert verify(), capsys.readouterr().out


def test_every_saved_reading_is_a_valid_extraction_result() -> None:
    stems = [bill.stem for bill in BILLS]
    assert len(stems) == len(set(stems))
    for bill in BILLS:
        result = ExtractionResult.model_validate(bill.payload())
        assert result.lines, bill.stem
        assert result.total is not None and result.taxable_value is not None


def test_invoice_numbers_avoid_look_alike_letters() -> None:
    # I and l look the same in a plain font. C, K, O, P, S, U, V, W, X and Z differ from their lower-case
    # forms only in size, so an OCR reader may return them in the wrong case (OSP read back as OsP).
    for bill in BILLS:
        assert not re.search(r"[IlCcKkOoPpSsUuVvWwXxZz]", bill.number), bill.number


def test_the_buyer_is_the_seeded_shop_except_where_a_bill_says_otherwise() -> None:
    wrong = [b.stem for b in BILLS if b.printed_buyer_gstin not in (BUYER_GSTIN, None)]
    assert wrong == ["demo_04_wrong_buyer_gstin"]


def test_a_bill_draws_to_one_a4_page() -> None:
    image = draw_bill(BILLS[0])
    assert image.size == (1240, 1754)
