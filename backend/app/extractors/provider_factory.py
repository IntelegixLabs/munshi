"""The single place where AI provider differences live.

Switching provider needs only ``.env`` changes (requirement 5). ``build_client`` reads
``AI_PROVIDER``, ``AI_MODEL``, ``AI_API_KEY``, ``AI_BASE_URL`` and ``AI_TIMEOUT_SECONDS``
and returns a ``ProviderClient`` with one method, ``complete_json``.

* ``bharatgen``, ``openai``, ``gemini`` and ``huggingface`` use the OpenAI SDK with chat
  completions. Each image is an ``image_url`` part holding a base64 data URL, next to a
  ``text`` part (requirements 5.2, 5.5).
* ``anthropic`` uses the Anthropic SDK. Each image is an ``image`` block with a base64
  ``source`` and its ``media_type``, and ``max_tokens`` is always set (requirements 5.3, 5.6).
* Structured output is used where the provider has it: a JSON schema ``response_format``
  for ``openai`` and ``gemini``, and a forced tool call for ``anthropic``. ``bharatgen``
  and ``huggingface`` get a JSON instruction in the prompt instead (requirements 5.7, 5.8).
  The caller still validates the text with Pydantic.
* A timeout or a rate limit is retried with exponential backoff, 3 attempts in all. After
  that ``ProviderCallError`` is raised with a message that is safe to store on a bill
  (requirement 5.11).
* Every call to the provider is reported to an optional ``on_call`` callback with the
  input hash, raw output, latency, provider and model. ``DbModelCallRecorder`` writes those
  to ``model_calls``. The API key is never part of a record, a message or an error
  (requirements 5.13, 5.14).

The request builders are pure functions, so tests need no network.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic
import openai

from app.config import Settings

logger = logging.getLogger(__name__)

PROVIDERS: tuple[str, ...] = ("bharatgen", "openai", "gemini", "huggingface", "anthropic")
OPENAI_SDK_PROVIDERS: frozenset[str] = frozenset({"bharatgen", "openai", "gemini", "huggingface"})

# ``None`` means "use the SDK default". The BharatGen value is the one in ``.env.example``.
DEFAULT_BASE_URLS: dict[str, str | None] = {
    "bharatgen": "https://api-fnvaqy8u.bharatgen.com/v1",
    "openai": None,
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "huggingface": "https://router.huggingface.co/v1",
    "anthropic": None,
}

# Providers whose chat completions accept a ``response_format`` JSON schema.
JSON_SCHEMA_PROVIDERS: frozenset[str] = frozenset({"openai", "gemini"})

MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 1.0  # waits of 1 s, then 2 s between the three attempts
ANTHROPIC_MAX_TOKENS = 4096  # accepted by every current Claude model
SCHEMA_NAME = "extraction_result"
ANTHROPIC_TOOL_NAME = "record_extraction"
ALLOWED_MEDIA_TYPES: frozenset[str] = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif"}
)

JSON_ONLY_INSTRUCTION = (
    "Reply with one JSON object only. Do not add any text before or after it and do not "
    "use markdown code fences."
)


# --------------------------------------------------------------------------- errors


class ProviderConfigError(Exception):
    """The provider settings cannot build a client (for example a missing API key)."""


class ProviderCallError(Exception):
    """A model call failed for good.

    ``message`` never contains the API key or any text from the provider, so it can be
    stored in ``bills.failure_message`` and shown to the user.
    """

    def __init__(self, message: str, *, attempts: int, retryable: bool) -> None:
        super().__init__(message)
        self.message = message
        self.attempts = attempts
        self.retryable = retryable


# ------------------------------------------------------------------- result and logging


@dataclass(frozen=True)
class RawModelOutput:
    """Text returned by the model, with what is needed to log and show it."""

    text: str
    provider: str
    model: str
    latency_ms: int
    input_hash: str


@dataclass(frozen=True)
class ModelCallRecord:
    """One call to the provider. There is deliberately no field for the API key."""

    provider: str
    model: str
    input_hash: str
    raw_output: str | None
    latency_ms: int
    ok: bool


ModelCallSink = Callable[[ModelCallRecord], None]


class ProviderClient(Protocol):
    provider: str
    model: str

    def complete_json(
        self,
        *,
        prompt: str,
        images: Sequence[bytes],
        media_types: Sequence[str],
        schema: dict[str, Any] | None = None,
    ) -> RawModelOutput: ...


class DbModelCallRecorder:
    """``ModelCallSink`` that inserts one ``model_calls`` row per call.

    It uses its own short session so the row survives a rollback of the caller's work.
    A failure to write the row is logged and does not break extraction.
    """

    def __init__(self, shop_id: int, bill_id: int | None = None) -> None:
        self.shop_id = shop_id
        self.bill_id = bill_id

    def __call__(self, record: ModelCallRecord) -> None:
        from app.db import get_sessionmaker
        from app.models.bills import ModelCall

        try:
            with get_sessionmaker()() as session:
                session.add(
                    ModelCall(
                        shop_id=self.shop_id,
                        bill_id=self.bill_id,
                        provider=record.provider,
                        model=record.model,
                        input_hash=record.input_hash,
                        raw_output=record.raw_output,
                        latency_ms=record.latency_ms,
                        ok=record.ok,
                    )
                )
                session.commit()
        except Exception:
            logger.exception("Could not write the model_calls row for %s", record.provider)


# ----------------------------------------------------------------- pure request builders


def resolve_base_url(provider: str, configured: str | None) -> str | None:
    """Return ``AI_BASE_URL`` when set, else the provider default (``None`` = SDK default)."""
    _require_known_provider(provider)
    configured = (configured or "").strip()
    return configured or DEFAULT_BASE_URLS[provider]


def compute_input_hash(
    prompt: str, images: Sequence[bytes], schema: dict[str, Any] | None = None
) -> str:
    """SHA-256 over the prompt, the schema and every image, each length-prefixed."""
    digest = hashlib.sha256()
    parts: list[bytes] = [prompt.encode("utf-8")]
    parts.append(json.dumps(schema, sort_keys=True).encode("utf-8") if schema else b"")
    parts.extend(images)
    for part in parts:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def data_url(image: bytes, media_type: str) -> str:
    return f"data:{media_type};base64,{base64.b64encode(image).decode('ascii')}"


def with_json_instruction(prompt: str, schema: dict[str, Any] | None = None) -> str:
    """Append the "JSON only" instruction (and the schema, when given) to a prompt."""
    text = f"{prompt}\n\n{JSON_ONLY_INSTRUCTION}"
    if schema:
        text += "\nThe JSON must follow this JSON schema:\n" + json.dumps(schema, sort_keys=True)
    return text


def _check_images(images: Sequence[bytes], media_types: Sequence[str]) -> None:
    if len(images) != len(media_types):
        raise ValueError("images and media_types must have the same length")
    for media_type in media_types:
        if media_type not in ALLOWED_MEDIA_TYPES:
            raise ValueError(f"Unsupported image media type: {media_type!r}")


def build_openai_messages(
    prompt: str, images: Sequence[bytes], media_types: Sequence[str]
) -> list[dict[str, Any]]:
    """Chat-completions messages: one ``text`` part and one ``image_url`` part per image."""
    _check_images(images, media_types)
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image, media_type in zip(images, media_types):
        content.append({"type": "image_url", "image_url": {"url": data_url(image, media_type)}})
    return [{"role": "user", "content": content}]


def build_anthropic_messages(
    prompt: str, images: Sequence[bytes], media_types: Sequence[str]
) -> list[dict[str, Any]]:
    """Messages API input: one base64 ``image`` block per image, then the ``text`` block."""
    _check_images(images, media_types)
    content: list[dict[str, Any]] = [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": media_type,
                "data": base64.b64encode(image).decode("ascii"),
            },
        }
        for image, media_type in zip(images, media_types)
    ]
    content.append({"type": "text", "text": prompt})
    return [{"role": "user", "content": content}]


def build_openai_request(
    *,
    provider: str,
    model: str,
    prompt: str,
    images: Sequence[bytes],
    media_types: Sequence[str],
    schema: dict[str, Any] | None = None,
    structured: bool | None = None,
) -> dict[str, Any]:
    """Keyword arguments for ``client.chat.completions.create``.

    With ``structured`` left as ``None`` the provider decides: ``openai`` and ``gemini``
    get a JSON schema ``response_format`` when a schema is given. Every other case asks for
    JSON in the prompt (requirements 5.7, 5.8).
    """
    if provider not in OPENAI_SDK_PROVIDERS:
        raise ValueError(f"{provider!r} does not use the OpenAI SDK")
    if structured is None:
        structured = schema is not None and provider in JSON_SCHEMA_PROVIDERS
    if structured and schema is None:
        raise ValueError("structured output needs a schema")
    text = prompt if structured else with_json_instruction(prompt, schema)
    request: dict[str, Any] = {
        "model": model,
        "messages": build_openai_messages(text, images, media_types),
    }
    if structured:
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": SCHEMA_NAME, "schema": schema, "strict": False},
        }
    return request


def build_anthropic_request(
    *,
    model: str,
    prompt: str,
    images: Sequence[bytes],
    media_types: Sequence[str],
    schema: dict[str, Any] | None = None,
    max_tokens: int = ANTHROPIC_MAX_TOKENS,
) -> dict[str, Any]:
    """Keyword arguments for ``client.messages.create``. ``max_tokens`` is always set.

    With a schema the model is forced to call one tool whose input schema is the
    extraction schema. Without a schema the prompt asks for JSON.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": build_anthropic_messages(
            prompt if schema else with_json_instruction(prompt), images, media_types
        ),
    }
    if schema:
        request["tools"] = [
            {
                "name": ANTHROPIC_TOOL_NAME,
                "description": "Record the fields read from the bill.",
                "input_schema": schema,
            }
        ]
        request["tool_choice"] = {"type": "tool", "name": ANTHROPIC_TOOL_NAME}
    return request


def extract_openai_text(response: Any) -> str | None:
    """Text of the first choice of a chat completion, or ``None`` if there is none."""
    choices = getattr(response, "choices", None) or []
    if not choices:
        return None
    content = getattr(choices[0].message, "content", None)
    return content if isinstance(content, str) and content.strip() else None


def extract_anthropic_text(response: Any) -> str | None:
    """Tool input (as JSON text) when the model called the tool, else the text blocks."""
    blocks = getattr(response, "content", None) or []
    for block in blocks:
        if getattr(block, "type", None) == "tool_use":
            return json.dumps(block.input)
    text = "".join(
        block.text for block in blocks if getattr(block, "type", None) == "text"
    )
    return text if text.strip() else None


# ------------------------------------------------------------------------ clients


def _describe_failure(exc: Exception, sdk: Any) -> tuple[str, bool]:
    """Return (safe message, retryable). Never includes the provider's own error text."""
    if isinstance(exc, sdk.APITimeoutError):
        return "The AI provider timed out.", True
    if isinstance(exc, sdk.RateLimitError):
        return "The AI provider rate limit was reached.", True
    if isinstance(exc, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
        return "The AI provider rejected the API key. Check AI_API_KEY and AI_PROVIDER.", False
    if isinstance(exc, sdk.NotFoundError):
        return "The AI provider did not find the model or URL. Check AI_MODEL and AI_BASE_URL.", False
    if isinstance(exc, sdk.APIConnectionError):
        return "Could not reach the AI provider. Check AI_BASE_URL and the network.", False
    if isinstance(exc, sdk.APIStatusError):
        return f"The AI provider returned an error (HTTP {exc.status_code}).", False
    return "The AI provider call failed.", False


# Runs one provider call with logging: takes the call, returns (text, latency_ms).
_Timed = Callable[[Callable[[], "str | None"]], "tuple[str, int]"]


class _BaseClient:
    """Shared retry, timing and logging. Subclasses implement ``_call_once``."""

    sdk: Any

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        on_call: ModelCallSink | None,
        sleep: Callable[[float], None],
    ) -> None:
        self.provider = provider
        self.model = model
        self._on_call = on_call
        self._sleep = sleep

    def _record(self, input_hash: str, raw: str | None, latency_ms: int, ok: bool) -> None:
        if self._on_call is None:
            return
        self._on_call(
            ModelCallRecord(
                provider=self.provider,
                model=self.model,
                input_hash=input_hash,
                raw_output=raw,
                latency_ms=latency_ms,
                ok=ok,
            )
        )

    def _timed_call(self, input_hash: str, call: Callable[[], str | None]) -> tuple[str, int]:
        """Run one provider call and log it. Return (text, latency) or raise the SDK error."""
        started = time.perf_counter()
        try:
            text = call()
        except Exception:
            self._record(input_hash, None, _elapsed_ms(started), ok=False)
            raise
        latency = _elapsed_ms(started)
        self._record(input_hash, text, latency, ok=text is not None)
        if text is None:
            raise _EmptyResponse()
        return text, latency

    def _complete(self, input_hash: str, make_attempt: Callable[[_Timed], tuple[str, int]]) -> RawModelOutput:
        """Call the provider up to ``MAX_ATTEMPTS`` times, retrying timeouts and rate limits."""
        last_message = "The AI provider call failed."
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                text, latency_ms = make_attempt(lambda call: self._timed_call(input_hash, call))
            except _EmptyResponse:
                raise ProviderCallError(
                    "The AI provider returned an empty answer.", attempts=attempt, retryable=False
                ) from None
            except Exception as exc:
                if not isinstance(exc, self.sdk.APIError):
                    raise
                message, retryable = _describe_failure(exc, self.sdk)
                last_message = message
                logger.warning(
                    "Model call failed (%s, %s, attempt %d of %d): %s",
                    self.provider,
                    self.model,
                    attempt,
                    MAX_ATTEMPTS,
                    message,
                )
                if not retryable:
                    raise ProviderCallError(message, attempts=attempt, retryable=False) from None
                if attempt < MAX_ATTEMPTS:
                    self._sleep(BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
                continue
            return RawModelOutput(
                text=text,
                provider=self.provider,
                model=self.model,
                latency_ms=latency_ms,
                input_hash=input_hash,
            )
        raise ProviderCallError(
            f"{last_message} Gave up after {MAX_ATTEMPTS} attempts.",
            attempts=MAX_ATTEMPTS,
            retryable=True,
        )


class _EmptyResponse(Exception):
    """The provider answered with no usable text."""


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class OpenAICompatibleClient(_BaseClient):
    """``bharatgen``, ``openai``, ``gemini`` and ``huggingface`` through the OpenAI SDK."""

    sdk = openai

    def __init__(self, sdk_client: Any, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._client = sdk_client

    def complete_json(
        self,
        *,
        prompt: str,
        images: Sequence[bytes],
        media_types: Sequence[str],
        schema: dict[str, Any] | None = None,
    ) -> RawModelOutput:
        input_hash = compute_input_hash(prompt, images, schema)
        request = build_openai_request(
            provider=self.provider,
            model=self.model,
            prompt=prompt,
            images=images,
            media_types=media_types,
            schema=schema,
        )

        def attempt(timed: _Timed) -> tuple[str, int]:
            def create(req: dict[str, Any]) -> Callable[[], str | None]:
                return lambda: extract_openai_text(self._client.chat.completions.create(**req))

            try:
                return timed(create(request))
            except openai.BadRequestError:
                if "response_format" not in request:
                    raise
                # The endpoint refused the JSON schema. Ask for JSON in the prompt instead.
                logger.warning(
                    "%s refused response_format; retrying with JSON in the prompt", self.provider
                )
                plain = build_openai_request(
                    provider=self.provider,
                    model=self.model,
                    prompt=prompt,
                    images=images,
                    media_types=media_types,
                    schema=schema,
                    structured=False,
                )
                return timed(create(plain))

        return self._complete(input_hash, attempt)


class AnthropicClient(_BaseClient):
    """``anthropic`` through the Anthropic SDK, with tool use for structured output."""

    sdk = anthropic

    def __init__(self, sdk_client: Any, *, max_tokens: int = ANTHROPIC_MAX_TOKENS, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._client = sdk_client
        self._max_tokens = max_tokens

    def complete_json(
        self,
        *,
        prompt: str,
        images: Sequence[bytes],
        media_types: Sequence[str],
        schema: dict[str, Any] | None = None,
    ) -> RawModelOutput:
        input_hash = compute_input_hash(prompt, images, schema)
        request = build_anthropic_request(
            model=self.model,
            prompt=prompt,
            images=images,
            media_types=media_types,
            schema=schema,
            max_tokens=self._max_tokens,
        )

        def attempt(timed: _Timed) -> tuple[str, int]:
            return timed(lambda: extract_anthropic_text(self._client.messages.create(**request)))

        return self._complete(input_hash, attempt)


# ---------------------------------------------------------------------------- factory


def _require_known_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise ProviderConfigError(
            f"Unknown AI_PROVIDER {provider!r}. Use one of: {', '.join(PROVIDERS)}."
        )


def build_client(
    settings: Settings,
    *,
    on_call: ModelCallSink | None = None,
    sdk_client: Any | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ProviderClient:
    """Build the client for ``settings.ai_provider``.

    ``on_call`` receives a ``ModelCallRecord`` for every call to the provider.
    ``sdk_client`` replaces the real OpenAI or Anthropic client (used by tests), and
    ``sleep`` replaces the backoff wait.
    """
    provider = settings.ai_provider
    _require_known_provider(provider)
    common: dict[str, Any] = {
        "provider": provider,
        "model": settings.ai_model,
        "on_call": on_call,
        "sleep": sleep,
    }
    if sdk_client is None:
        if not settings.ai_api_key:
            raise ProviderConfigError("AI_API_KEY is required to call the AI provider.")
        base_url = resolve_base_url(provider, settings.ai_base_url)
        # max_retries=0: this module owns the retry policy, so the SDK must not add its own.
        sdk_kwargs: dict[str, Any] = {
            "api_key": settings.ai_api_key,
            "timeout": float(settings.ai_timeout_seconds),
            "max_retries": 0,
        }
        if base_url is not None:
            sdk_kwargs["base_url"] = base_url
        sdk_client = (
            anthropic.Anthropic(**sdk_kwargs)
            if provider == "anthropic"
            else openai.OpenAI(**sdk_kwargs)
        )
    if provider == "anthropic":
        return AnthropicClient(sdk_client, **common)
    return OpenAICompatibleClient(sdk_client, **common)
