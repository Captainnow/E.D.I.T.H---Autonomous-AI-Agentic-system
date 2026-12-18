"""The desktop launcher starts OmniRoute only when EDITH is configured to use it."""

from __future__ import annotations

import pytest

edith_desktop = pytest.importorskip("edith.edith_desktop")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (None, True),
        ("http://127.0.0.1:20128", True),
        ("http://localhost:20128/", True),
        ("http://127.0.0.1:4000", False),
        ("http://router.example:20128", False),
        ("https://api.example.com/201280", False),
    ],
)
def test_uses_local_omniroute(monkeypatch, url, expected):
    if url is None:
        monkeypatch.delenv("OMNIROUTE_URL", raising=False)
    else:
        monkeypatch.setenv("OMNIROUTE_URL", url)
    assert edith_desktop._uses_local_omniroute() is expected
