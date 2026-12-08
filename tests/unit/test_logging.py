import io
import logging

from salfeld_mcp.logging_setup import SecretFilter, setup_logging


def _logger_with_stream(secrets):
    stream = io.StringIO()
    logger = logging.getLogger("salfeld_mcp.test")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel("DEBUG")
    handler = logging.StreamHandler(stream)
    handler.addFilter(SecretFilter(secrets))
    logger.addHandler(handler)
    return logger, stream


def test_masks_secret_in_message_and_args():
    logger, stream = _logger_with_stream(["hunter2-pass", "me@example.com"])
    logger.info("login for %s with hunter2-pass", "me@example.com")
    out = stream.getvalue()
    assert "hunter2-pass" not in out and "me@example.com" not in out
    assert "***" in out


def test_exception_details_are_dropped():
    logger, stream = _logger_with_stream(["topsecret"])
    try:
        raise RuntimeError("boom topsecret")
    except RuntimeError:
        logger.exception("failed")
    out = stream.getvalue()
    assert "topsecret" not in out
    assert "RuntimeError" in out


def test_setup_logging_writes_to_stderr_not_stdout(capsys):
    setup_logging("INFO", secrets=["abcdef"])
    logging.getLogger("salfeld_mcp.x").info("value abcdef here")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "abcdef" not in captured.err
    assert "***" in captured.err
