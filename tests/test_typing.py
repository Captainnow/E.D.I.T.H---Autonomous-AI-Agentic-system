"""Typing that apps can keep up with: long text pasted (your clipboard put back),
short text keyed with each press and release together, and Stop all halts it."""

from __future__ import annotations

import ctypes
import ctypes.wintypes  # noqa: F401 - the module under test needs it
import importlib
import sys
import types

import pytest


class _FakeWindows:
    """Just enough of user32/kernel32 for typing and the clipboard."""

    def __init__(self, clip: dict[int, str] | None = None) -> None:
        self.clip = dict(clip or {})  # format -> text ("" for non-text formats)
        self.typed: list[str] = []
        self.keys: list[tuple[int, int]] = []
        self.pastes: list[str] = []
        self.pairs: list[int] = []
        self._mem: dict[int, ctypes.Array] = {}
        self._next = 100

    # user32
    def SendInput(self, n, arr, _size):  # noqa: N802
        self.pairs.append(n)
        for i in range(n):
            ki = arr[i].u.ki
            if not ki.dwFlags & 0x0002:
                self.typed.append(chr(ki.wScan))
        return n

    def keybd_event(self, vk, _scan, flags, _extra):
        self.keys.append((vk, flags))
        if vk == 0x56 and not flags and (0x11, 0) in self.keys[-3:]:  # Ctrl+V
            self.pastes.append(self.clip.get(13, ""))

    def OpenClipboard(self, _h):  # noqa: N802
        return 1

    def CloseClipboard(self):  # noqa: N802
        return 1

    def EmptyClipboard(self):  # noqa: N802
        self.clip.clear()
        return 1

    def EnumClipboardFormats(self, fmt):  # noqa: N802
        fmts = sorted(self.clip)
        nxt = [f for f in fmts if f > fmt]
        return nxt[0] if nxt else 0

    def GetClipboardData(self, fmt):  # noqa: N802
        if fmt not in self.clip:
            return 0
        return self._alloc_text(self.clip[fmt])

    def SetClipboardData(self, fmt, h):  # noqa: N802
        self.clip[fmt] = ctypes.wstring_at(ctypes.addressof(self._mem[h]))
        return h

    # kernel32
    def _alloc_text(self, text: str) -> int:
        h = self.GlobalAlloc(2, (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar))
        ctypes.memmove(
            ctypes.addressof(self._mem[h]),
            ctypes.create_unicode_buffer(text),
            (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar),
        )
        return h

    def GlobalAlloc(self, _flags, size):  # noqa: N802
        self._next += 1
        self._mem[self._next] = (ctypes.c_byte * size)()
        return self._next

    def GlobalLock(self, h):  # noqa: N802
        return ctypes.addressof(self._mem[h])

    def GlobalUnlock(self, _h):  # noqa: N802
        return 1

    def GlobalFree(self, _h):  # noqa: N802
        return 0


@pytest.fixture
def dc(monkeypatch):
    fake = _FakeWindows()

    def fn(
        name,
    ):  # plain functions: the module sets argtypes on them, as on real ctypes ones
        bound = getattr(fake, name)
        return lambda *a: bound(*a)

    names = [n for n in dir(fake) if n[0].isupper() or n == "keybd_event"]
    user32 = types.SimpleNamespace(**{n: fn(n) for n in names})
    kernel32 = types.SimpleNamespace(
        **{
            n: fn(n)
            for n in ("GlobalAlloc", "GlobalLock", "GlobalUnlock", "GlobalFree")
        },
        GetCurrentThreadId=lambda: 1,
        GetCurrentProcessId=lambda: 1,
    )
    monkeypatch.setattr(
        ctypes,
        "windll",
        types.SimpleNamespace(user32=user32, kernel32=kernel32),
        raising=False,
    )
    sys.modules.pop("edith.server.desktop_control", None)
    mod = importlib.import_module("edith.server.desktop_control")
    monkeypatch.setattr(mod, "TYPE_GAP_S", 0)
    monkeypatch.setattr(mod, "ENTER_GAP_S", 0)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(mod, "_stopped", lambda _since: False)
    mod._fake = fake
    yield mod
    sys.modules.pop("edith.server.desktop_control", None)


LONG = "EDITH Upgrade Requirements:\n1. Enhanced real-time contextual awareness and predictive multitasking."


def test_long_text_is_pasted_and_your_clipboard_comes_back(dc):
    dc._fake.clip = {13: "what you had copied"}
    dc.type_text(LONG)
    assert dc._fake.pastes == [
        LONG.replace("\n", "\r\n")
    ]  # one paste, exactly the text
    assert dc._fake.typed == []  # no flood of keys
    assert dc._fake.clip == {13: "what you had copied"}  # put back


def test_a_picture_or_files_on_the_clipboard_are_never_touched(dc):
    dc._fake.clip = {2: "", 15: ""}  # CF_BITMAP, CF_HDROP
    dc.type_text(LONG)
    assert dc._fake.pastes == [] and dc._fake.clip == {2: "", 15: ""}
    assert "".join(dc._fake.typed) == LONG.replace(
        "\n", ""
    )  # typed instead, every letter once


def test_short_text_is_keyed_with_press_and_release_together(dc):
    dc.type_text("Roots Industries")
    assert "".join(dc._fake.typed) == "Roots Industries"
    assert set(dc._fake.pairs) == {2}  # one SendInput per letter: down and up together


def test_stop_all_halts_typing_mid_text(dc, monkeypatch):
    calls = {"n": 0}

    def stopped(_since):
        calls["n"] += 1
        return calls["n"] > 1  # pressed after the first few letters

    monkeypatch.setattr(dc, "_stopped", stopped)
    monkeypatch.setattr(dc, "PASTE_OVER", 10_000)
    dc.type_text("x" * 100)
    assert 0 < len(dc._fake.typed) < 100
