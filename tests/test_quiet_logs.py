"""desktop-services.log stays small: no line per successful poll, and rotation past 5 MB."""

from __future__ import annotations

import logging

from edith import edith_desktop as d
from edith.server.daemon import QuietPolls


def _access(path: str, status: int) -> logging.LogRecord:
    # uvicorn's access record: (client, method, path, http version, status)
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", path, "1.1", status),
        None,
    )


def test_successful_polls_are_dropped():
    f = QuietPolls()
    assert f.filter(_access("/v1/edith/presence", 200)) is False
    assert f.filter(_access("/v1/edith/events?client=hud&listening=0", 200)) is False
    assert f.filter(_access("/health", 200)) is False


def test_real_requests_and_failing_polls_are_kept():
    f = QuietPolls()
    assert f.filter(_access("/v1/edith/reply/stream", 200)) is True
    assert f.filter(_access("/v1/edith/stats", 500)) is True
    assert (
        f.filter(
            logging.LogRecord("x", logging.INFO, "", 0, "plain message", None, None)
        )
        is True
    )


def test_big_services_log_is_rotated_once(tmp_path):
    log = tmp_path / "desktop-services.log"
    log.write_bytes(b"x" * 2048)
    assert d._rotated(log, limit=1024) == log
    assert (
        not log.exists()
        and (tmp_path / "desktop-services.log.1").stat().st_size == 2048
    )
    log.write_bytes(b"small")
    d._rotated(log, limit=1024)
    assert log.read_bytes() == b"small"  # under the limit: left alone
    assert d._rotated(tmp_path / "missing.log") == tmp_path / "missing.log"
