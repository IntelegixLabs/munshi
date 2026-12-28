"""Keep the AI API key out of every log record.

``SecretRedactionFilter`` replaces each secret with ``[REDACTED]`` in the message,
its arguments, the formatted traceback and any extra string attributes.
``install_log_redaction`` applies it to every record created by any logger, so
handlers added later are covered too.
"""

from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Iterable

REDACTED = "[REDACTED]"

def _clean(secrets: Iterable[str | None]) -> frozenset[str]:
    # An empty secret must never be used: replacing "" would corrupt every message.
    return frozenset(s for s in secrets if s)


class SecretRedactionFilter(logging.Filter):
    """Logging filter that removes the given secrets from records."""

    def __init__(self, secrets: Iterable[str | None] = ()) -> None:
        super().__init__()
        self._secrets: frozenset[str] = _clean(secrets)

    def add_secret(self, secret: str | None) -> None:
        self._secrets = self._secrets | _clean([secret])

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, REDACTED)
        return text

    def _scrub_value(self, value: Any) -> Any:
        return self._scrub(value) if isinstance(value, str) else value

    def _holds_secret(self, value: Any) -> bool:
        """True when ``value`` shows a secret through ``str`` or ``repr``."""
        if value is None or isinstance(value, (bool, int, float)):
            return False
        try:
            texts = (value,) if isinstance(value, str) else (str(value), repr(value))
        except Exception:
            return True  # cannot be inspected, so do not trust it
        return any(secret in text for text in texts for secret in self._secrets)

    def _args_hold_secret(self, args: Any) -> bool:
        if isinstance(args, tuple):
            return any(self._holds_secret(a) for a in args)
        if isinstance(args, dict):
            return any(self._holds_secret(k) or self._holds_secret(v) for k, v in args.items())
        return self._holds_secret(args)

    def _scrub_args(self, record: logging.LogRecord) -> None:
        """Clean the message and the arguments, keeping the arguments' shape."""
        record.msg = self._scrub_value(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._scrub_arg(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: self._scrub_arg(v) for k, v in record.args.items()}

    def _scrub_arg(self, value: Any) -> Any:
        return self._scrub(str(value)) if self._holds_secret(value) else value

    def _redact_message(self, record: logging.LogRecord) -> None:
        # Other code reads ``record.args`` (uvicorn's access log unpacks five values from it),
        # so keep them whenever that is safe. Only when a secret is present are they rewritten.
        if record.args and not self._args_hold_secret(record.args):
            try:
                message = record.getMessage()
            except Exception:
                message = None
            if message is not None and not any(s in message for s in self._secrets):
                if not self._holds_secret(record.msg):
                    return
        if record.args:
            self._scrub_args(record)
            try:
                if not any(s in record.getMessage() for s in self._secrets):
                    return
            except Exception:
                pass
        # Format first, then store the clean text, so a secret passed as a %-argument
        # cannot be rebuilt by later formatting.
        try:
            message = record.getMessage()
        except Exception:
            record.msg = self._scrub_value(record.msg)
            if isinstance(record.args, tuple):
                record.args = tuple(self._scrub_value(a) for a in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: self._scrub_value(v) for k, v in record.args.items()}
        else:
            record.msg = self._scrub(message)
            record.args = None

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        self._redact_message(record)
        if record.exc_info and record.exc_info[0] is not None and not record.exc_text:
            record.exc_text = "".join(traceback.format_exception(*record.exc_info)).rstrip("\n")
        # Covers exc_text, stack_info and any string passed through ``extra=``.
        for key, value in list(record.__dict__.items()):
            if key not in ("msg", "args", "exc_info") and isinstance(value, str):
                record.__dict__[key] = self._scrub(value)
        return True


_lock = threading.Lock()
_filter = SecretRedactionFilter()
_factory_installed = False


def install_log_redaction(*secrets: str | None) -> SecretRedactionFilter:
    """Redact ``secrets`` from every log record. Safe to call more than once."""
    global _factory_installed
    with _lock:
        for secret in secrets:
            _filter.add_secret(secret)
        if not _factory_installed:
            previous = logging.getLogRecordFactory()

            def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
                record = previous(*args, **kwargs)
                _filter.filter(record)
                return record

            logging.setLogRecordFactory(factory)

            # ``extra=`` attributes are added after the record factory has run, so scrub
            # the finished record once more. Scrubbing twice is harmless.
            previous_make_record = logging.Logger.makeRecord

            def make_record(self: logging.Logger, *args: Any, **kwargs: Any) -> logging.LogRecord:
                record = previous_make_record(self, *args, **kwargs)
                _filter.filter(record)
                return record

            logging.Logger.makeRecord = make_record  # type: ignore[method-assign]
            _factory_installed = True
    return _filter
