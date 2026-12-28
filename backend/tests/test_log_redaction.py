"""Unit tests for API key redaction in logs (requirement 5.14)."""

from __future__ import annotations

import io
import logging

import pytest

from app.log_redaction import REDACTED, SecretRedactionFilter, install_log_redaction

KEY = "sk-very-secret-123456"


def make_logger(name: str, *, with_filter: bool):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger = logging.getLogger(name)
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    if with_filter:
        logger.addFilter(SecretRedactionFilter([KEY]))
    return logger, stream


def test_filter_removes_key_from_message_and_args():
    logger, stream = make_logger("test.redact.args", with_filter=True)
    logger.info("calling with %s", KEY)
    logger.info("header Authorization: Bearer " + KEY)
    out = stream.getvalue()
    assert KEY not in out
    assert out.count(REDACTED) == 2


def test_filter_removes_key_from_dict_args():
    logger, stream = make_logger("test.redact.dict", with_filter=True)
    logger.info("key=%(k)s", {"k": KEY})
    assert KEY not in stream.getvalue()


def test_filter_removes_key_from_tracebacks():
    logger, stream = make_logger("test.redact.exc", with_filter=True)
    try:
        raise RuntimeError(f"request failed for {KEY}")
    except RuntimeError:
        logger.exception("model call failed")
    out = stream.getvalue()
    assert "Traceback" in out
    assert KEY not in out


def test_filter_removes_key_from_extra_attributes():
    logger, stream = make_logger("test.redact.extra", with_filter=True)
    handler = logger.handlers[0]
    handler.setFormatter(logging.Formatter("%(message)s %(detail)s"))
    logger.info("hello", extra={"detail": f"token {KEY}"})
    assert KEY not in stream.getvalue()


def test_empty_secret_changes_nothing():
    logger, stream = make_logger("test.redact.empty", with_filter=False)
    logger.addFilter(SecretRedactionFilter(["", None]))
    logger.info("plain message")
    assert stream.getvalue() == "INFO plain message\n"


def test_unrelated_messages_are_unchanged():
    logger, stream = make_logger("test.redact.plain", with_filter=True)
    logger.info("bill %s read in %d ms", "TI/26-27/0555", 42)
    assert stream.getvalue() == "INFO bill TI/26-27/0555 read in 42 ms\n"


@pytest.fixture
def restore_record_factory():
    import app.log_redaction as module

    factory, installed = logging.getLogRecordFactory(), module._factory_installed
    secrets = module._filter._secrets
    yield
    logging.setLogRecordFactory(factory)
    module._factory_installed = installed
    module._filter._secrets = secrets


def test_install_redacts_records_from_loggers_without_the_filter(restore_record_factory):
    install_log_redaction(KEY)
    logger, stream = make_logger("test.redact.installed", with_filter=False)
    logger.warning("provider rejected key %s", KEY)
    assert KEY not in stream.getvalue()
    assert REDACTED in stream.getvalue()


def test_access_log_args_survive_redaction(restore_record_factory):
    """uvicorn's access formatter unpacks five values from record.args. They must stay."""
    from uvicorn.logging import AccessFormatter

    install_log_redaction(KEY)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter("%(client_addr)s - \"%(request_line)s\" %(status_code)s", use_colors=False))
    logger = logging.getLogger("test.redact.access")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.info('%s - "%s %s HTTP/%s" %d', "172.27.0.1:49530", "POST", "/api/v1/bills", "1.1", 409)
    # uvicorn adds the reason phrase ("409 Conflict"), so match the start only.
    assert stream.getvalue().startswith('172.27.0.1:49530 - "POST /api/v1/bills HTTP/1.1" 409')


def test_args_are_kept_when_no_secret_is_present(restore_record_factory):
    install_log_redaction(KEY)
    records: list[logging.LogRecord] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("test.redact.keep")
    logger.handlers = [Grab()]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.info("bill %s read in %d ms", "TI/1", 42)
    assert records[0].args == ("TI/1", 42)


def test_secret_in_access_path_is_still_removed(restore_record_factory):
    from uvicorn.logging import AccessFormatter

    install_log_redaction(KEY)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter("%(request_line)s %(status_code)s", use_colors=False))
    logger = logging.getLogger("test.redact.access2")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:1", "GET", "/x?k=" + KEY, "1.1", 200)
    out = stream.getvalue()
    assert KEY not in out
    assert "REDACTED" in out or "%5BREDACTED%5D" in out  # uvicorn may percent-encode the path
    assert "GET /x?k=" in out  # the request line still formats, so the arguments were kept
