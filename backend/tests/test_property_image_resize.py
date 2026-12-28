"""Property test for image resizing (requirement 6.10)."""

from __future__ import annotations

import io

from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from app.extractors.imaging import MAX_LONG_SIDE, resize_image, resized_size

# Feature: munshi-app, Property 10: Resize keeps size bound and aspect ratio
# **Validates: Requirements 6.10**


def _assert_bound_and_ratio(
    width: int, height: int, new_width: int, new_height: int, limit: int
) -> None:
    assert 1 <= new_width and 1 <= new_height
    assert max(new_width, new_height) <= limit
    if max(width, height) <= limit:
        assert (new_width, new_height) == (width, height)
        return
    # The long side is set to the limit, the short side is the exact scaled value rounded.
    scale = limit / max(width, height)
    assert max(new_width, new_height) == limit
    assert abs(new_width - width * scale) <= 1
    assert abs(new_height - height * scale) <= 1


@settings(max_examples=100, deadline=None)
@given(
    width=st.integers(min_value=1, max_value=20_000),
    height=st.integers(min_value=1, max_value=20_000),
    limit=st.one_of(st.just(MAX_LONG_SIDE), st.integers(min_value=1, max_value=5_000)),
)
def test_resized_size_keeps_bound_and_aspect_ratio(width: int, height: int, limit: int) -> None:
    new_width, new_height = resized_size(width, height, limit)
    _assert_bound_and_ratio(width, height, new_width, new_height, limit)


@settings(max_examples=100, deadline=None)
@given(
    width=st.integers(min_value=1, max_value=120),
    height=st.integers(min_value=1, max_value=120),
    limit=st.integers(min_value=4, max_value=80),
    fmt=st.sampled_from([("PNG", "image/png"), ("JPEG", "image/jpeg")]),
)
def test_resize_image_keeps_bound_and_aspect_ratio(
    width: int, height: int, limit: int, fmt: tuple[str, str]
) -> None:
    pil_format, media_type = fmt
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 120, 40)).save(buffer, format=pil_format)
    original = buffer.getvalue()

    data, out_type = resize_image(original, media_type, limit)

    with Image.open(io.BytesIO(data)) as result:
        new_width, new_height = result.size
    _assert_bound_and_ratio(width, height, new_width, new_height, limit)
    if max(width, height) <= limit:
        assert data == original
        assert out_type == media_type
    else:
        assert out_type == media_type  # PNG stays PNG, JPEG stays JPEG
