"""Property test for provider request building (requirements 5.5 and 5.6)."""

from __future__ import annotations

import base64
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from app.extractors.provider_factory import (
    ALLOWED_MEDIA_TYPES,
    OPENAI_SDK_PROVIDERS,
    build_anthropic_messages,
    build_anthropic_request,
    build_openai_messages,
    build_openai_request,
)

# Feature: munshi-app, Property 7: Provider request building round trip
# **Validates: Requirements 5.5, 5.6**

_DATA_URL = re.compile(r"^data:(?P<media>[^;]+);base64,(?P<data>.*)$", re.DOTALL)

_prompts = st.text(max_size=200)
_media_types = st.sampled_from(sorted(ALLOWED_MEDIA_TYPES))


@st.composite
def _images_with_types(draw: st.DrawFn) -> tuple[list[bytes], list[str]]:
    """Zero or more images (arbitrary bytes, so any base64 padding) with media types."""
    pairs = draw(
        st.lists(st.tuples(st.binary(max_size=300), _media_types), min_size=0, max_size=5)
    )
    return [p[0] for p in pairs], [p[1] for p in pairs]


def _decode_openai(messages: list[dict]) -> tuple[str, list[tuple[bytes, str]]]:
    assert len(messages) == 1 and messages[0]["role"] == "user"
    texts = [p for p in messages[0]["content"] if p["type"] == "text"]
    images = [p for p in messages[0]["content"] if p["type"] == "image_url"]
    assert len(texts) + len(images) == len(messages[0]["content"])
    assert len(texts) == 1
    decoded = []
    for part in images:
        match = _DATA_URL.match(part["image_url"]["url"])
        assert match is not None
        decoded.append((base64.b64decode(match["data"], validate=True), match["media"]))
    return texts[0]["text"], decoded


def _decode_anthropic(messages: list[dict]) -> tuple[str, list[tuple[bytes, str]]]:
    assert len(messages) == 1 and messages[0]["role"] == "user"
    texts = [b for b in messages[0]["content"] if b["type"] == "text"]
    images = [b for b in messages[0]["content"] if b["type"] == "image"]
    assert len(texts) + len(images) == len(messages[0]["content"])
    assert len(texts) == 1
    decoded = []
    for block in images:
        source = block["source"]
        assert source["type"] == "base64"
        decoded.append((base64.b64decode(source["data"], validate=True), source["media_type"]))
    return texts[0]["text"], decoded


@settings(max_examples=100, deadline=None)
@given(prompt=_prompts, data=_images_with_types())
def test_property_7_openai_messages_round_trip(prompt: str, data) -> None:
    # Feature: munshi-app, Property 7: Provider request building round trip
    images, media_types = data
    text, decoded = _decode_openai(build_openai_messages(prompt, images, media_types))
    assert text == prompt
    assert len(decoded) == len(images)  # part counts match
    assert [d[0] for d in decoded] == images
    assert [d[1] for d in decoded] == media_types


@settings(max_examples=100, deadline=None)
@given(prompt=_prompts, data=_images_with_types())
def test_property_7_anthropic_messages_round_trip(prompt: str, data) -> None:
    # Feature: munshi-app, Property 7: Provider request building round trip
    images, media_types = data
    text, decoded = _decode_anthropic(build_anthropic_messages(prompt, images, media_types))
    assert text == prompt
    assert len(decoded) == len(images)
    assert [d[0] for d in decoded] == images
    assert [d[1] for d in decoded] == media_types


@settings(max_examples=100, deadline=None)
@given(
    provider=st.sampled_from(sorted(OPENAI_SDK_PROVIDERS)),
    prompt=_prompts,
    data=_images_with_types(),
    with_schema=st.booleans(),
)
def test_property_7_openai_request_keeps_images(
    provider: str, prompt: str, data, with_schema: bool
) -> None:
    # Feature: munshi-app, Property 7: Provider request building round trip
    images, media_types = data
    schema = {"type": "object", "properties": {"a": {"type": "string"}}} if with_schema else None
    request = build_openai_request(
        provider=provider,
        model="m",
        prompt=prompt,
        images=images,
        media_types=media_types,
        schema=schema,
    )
    text, decoded = _decode_openai(request["messages"])
    assert prompt in text  # the prompt may be followed by a JSON instruction
    assert decoded == list(zip(images, media_types))


@settings(max_examples=100, deadline=None)
@given(
    prompt=_prompts,
    data=_images_with_types(),
    with_schema=st.booleans(),
    max_tokens=st.integers(min_value=1, max_value=100_000),
)
def test_property_7_anthropic_request_keeps_images_and_sets_max_tokens(
    prompt: str, data, with_schema: bool, max_tokens: int
) -> None:
    # Feature: munshi-app, Property 7: Provider request building round trip
    images, media_types = data
    schema = {"type": "object", "properties": {"a": {"type": "string"}}} if with_schema else None
    request = build_anthropic_request(
        model="m",
        prompt=prompt,
        images=images,
        media_types=media_types,
        schema=schema,
        max_tokens=max_tokens,
    )
    assert request["max_tokens"] == max_tokens
    text, decoded = _decode_anthropic(request["messages"])
    assert prompt in text
    assert decoded == list(zip(images, media_types))
