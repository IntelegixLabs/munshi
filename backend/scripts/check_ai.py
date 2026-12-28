"""Check that the configured AI provider works (requirement 27).

Run it with::

    docker compose exec backend python -m scripts.check_ai

It sends two requests through the provider built by ``app.extractors.provider_factory``:

1. a text request (requirement 27.1), and
2. a sample bill image with the real extraction prompt (requirement 27.2).

It prints the provider, the model and both results, and exits with 0. When a request fails
it prints the provider, the model and a clear error message, and exits with 1
(requirement 27.3). The API key is never printed: output text is scrubbed of the key as a
second line of defence, and log redaction is installed before any request (requirement 27.4).

``run_check`` holds the logic. It takes the settings and an optional ready-made client, so
tests can pass a fake client and read the output streams and the exit code.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TextIO

from app.config import ConfigurationError, Settings, get_settings
from app.extractors.base import ImageInput
from app.extractors.imaging import ImageError, prepare_images
from app.extractors.parsing import ExtractionParseError, parse_extraction
from app.extractors.prompts import build_extraction_prompt
from app.extractors.provider_factory import (
    ProviderCallError,
    ProviderClient,
    ProviderConfigError,
    build_client,
)
from app.log_redaction import REDACTED

EXIT_OK = 0
EXIT_FAILED = 1

BACKEND_DIR = Path(__file__).resolve().parents[1]
SAMPLE_BILL = BACKEND_DIR / "seeds" / "sample_bills" / "bill_TI-26-27-0555.png"

TEXT_PROMPT = (
    "This is a connectivity check. Reply with one JSON object only, with the key "
    '"status" set to "ok" and the key "message" set to a short greeting.'
)

_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class CheckFailed(Exception):
    """One of the requests failed. ``message`` is safe to print."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(message)
        self.step = step
        self.message = message


def _scrub(text: str, settings: Settings) -> str:
    """Remove the API key from text that is about to be printed."""
    key = settings.ai_api_key
    return text.replace(key, REDACTED) if key else text


def _summary(text: str) -> str:
    """Pretty-print JSON text. Return the text unchanged when it is not JSON."""
    try:
        return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except ValueError:
        return text


def _text_request(client: ProviderClient) -> str:
    try:
        output = client.complete_json(prompt=TEXT_PROMPT, images=[], media_types=[])
    except ProviderCallError as exc:
        raise CheckFailed("text request", exc.message) from None
    return output.text


def _image_request(client: ProviderClient, image_path: Path) -> str:
    media_type = _MEDIA_TYPES.get(image_path.suffix.lower())
    if media_type is None:
        raise CheckFailed("image request", f"Unsupported sample bill type: {image_path.name}.")
    try:
        data = image_path.read_bytes()
    except OSError:
        raise CheckFailed(
            "image request", f"Cannot read the sample bill at {image_path}."
        ) from None
    try:
        [image] = prepare_images([ImageInput(data, media_type, image_path.name)])
    except ImageError as exc:
        raise CheckFailed("image request", str(exc)) from None
    try:
        output = client.complete_json(
            prompt=build_extraction_prompt(),
            images=[image.data],
            media_types=[image.media_type],
        )
    except ProviderCallError as exc:
        raise CheckFailed("image request", exc.message) from None
    try:
        parse_extraction(output.text)
    except ExtractionParseError as exc:
        # Show what the model said, because that is what the developer needs to see.
        raise CheckFailed(
            "image request",
            f"The model answered, but not with bill data ({exc}). Its reply was:\n{output.text}",
        ) from None
    return output.text


def run_check(
    settings: Settings,
    client: ProviderClient | None = None,
    *,
    image_path: Path | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run both requests. Return 0 when both work and 1 when anything fails.

    ``client`` replaces the client built from ``settings`` (used by tests). Normal output
    goes to ``stdout`` and failures go to ``stderr``. Nothing printed contains the API key.
    """
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    provider, model = settings.ai_provider, settings.ai_model

    def say(text: str = "") -> None:
        print(_scrub(text, settings), file=out)

    def fail(message: str) -> int:
        print(
            _scrub(f"AI check FAILED. Provider: {provider}. Model: {model}. {message}", settings),
            file=err,
        )
        return EXIT_FAILED

    if client is None:
        try:
            client = build_client(settings)
        except ProviderConfigError as exc:
            say(f"Provider: {provider}")
            say(f"Model: {model}")
            return fail(str(exc))
    provider, model = client.provider, client.model

    say(f"Provider: {provider}")
    say(f"Model: {model}")
    try:
        say()
        say("1. Text request")
        say(_summary(_text_request(client)))
        say()
        say(f"2. Sample bill image ({(image_path or SAMPLE_BILL).name})")
        say(_summary(_image_request(client, image_path or SAMPLE_BILL)))
    except CheckFailed as exc:
        return fail(f"The {exc.step} failed: {exc.message}")
    except Exception as exc:  # anything unexpected still ends in a clear message and exit 1
        return fail(f"Unexpected error ({type(exc).__name__}): {exc}")
    say()
    say("AI check passed.")
    return EXIT_OK


def main() -> int:
    try:
        settings = get_settings()  # also turns on log redaction for the API key
    except ConfigurationError as exc:
        print(f"AI check FAILED. {exc}", file=sys.stderr)
        return EXIT_FAILED
    return run_check(settings)


if __name__ == "__main__":
    raise SystemExit(main())
