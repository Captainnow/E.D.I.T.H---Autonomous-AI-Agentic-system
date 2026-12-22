"""Screenshots never pile up: EDITH's own screenshot files are deleted after each task
(Temp folder and Recycle Bin, permanently) and their memory freed; nothing else is
touched."""

from __future__ import annotations

import struct

import pytest

from edith.server import screen_sight as ss
from edith.server import task_runner as tr


def _info_v2(path: str) -> bytes:
    name = (path + "\x00").encode("utf-16-le")
    return struct.pack("<qqqi", 2, 1234, 0, len(name) // 2) + name


def _info_v1(path: str) -> bytes:
    name = path.encode("utf-16-le").ljust(520, b"\x00")
    return struct.pack("<qqq", 1, 1234, 0) + name


def test_recycle_bin_records_give_the_original_name():
    assert (
        ss._recycled_name(
            _info_v2(r"C:\Users\ASUS\AppData\Local\Temp\edith_ocr_42_0.png")
        )
        == "edith_ocr_42_0.png"
    )
    assert (
        ss._recycled_name(_info_v1(r"C:\Temp\edith_screen_ab.png"))
        == "edith_screen_ab.png"
    )
    assert ss._recycled_name(b"short") == ""


def test_only_ediths_screenshots_leave_the_recycle_bin(tmp_path):
    bin_ = tmp_path / "$Recycle.Bin" / "S-1-5-21-1"
    bin_.mkdir(parents=True)
    (bin_ / "$IABC123.png").write_bytes(_info_v2(r"C:\Temp\edith_ocr_7_0.png"))
    (bin_ / "$RABC123.png").write_bytes(b"png")
    (bin_ / "$IUSER01.png").write_bytes(_info_v2(r"C:\Users\ASUS\Pictures\holiday.png"))
    (bin_ / "$RUSER01.png").write_bytes(b"png")
    assert ss._purge_recycle_bin([tmp_path / "$Recycle.Bin"]) == 1
    left = sorted(p.name for p in bin_.iterdir())
    assert left == ["$IUSER01.png", "$RUSER01.png"]  # the user's own file stays


def test_temp_sweep_deletes_only_ediths_screenshots(tmp_path):
    for name in (
        "edith_ocr_9_0.png",
        "edith_screen_x.png",
        "dbg_full.png",
        "holiday.png",
        "edith_ocr.ps1",
    ):
        (tmp_path / name).write_bytes(b"x")
    assert ss.cleanup(tmp_path, recycle_bin=False) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "edith_ocr.ps1",
        "holiday.png",
    ]


def test_a_finished_task_sweeps_its_screenshots(monkeypatch):
    swept = []
    monkeypatch.setattr(ss, "cleanup", lambda *a, **k: swept.append(1) or 0)
    monkeypatch.setattr(tr.sys, "platform", "linux")
    tr.STATE.update(running=False, conv="", since=0.0, stop="")
    ss.STATS["taken"] = 4  # more than three screenshots in this task
    tr.start("c")
    tr.finish()
    assert swept == [1] and ss.STATS["taken"] == 0


def test_a_task_without_screenshots_does_no_sweep(monkeypatch):
    swept = []
    monkeypatch.setattr(ss, "cleanup", lambda *a, **k: swept.append(1) or 0)
    ss.STATS["taken"] = 0
    ss.after_task()
    assert swept == []


def test_grab_counts_screenshots(monkeypatch):
    pytest.importorskip("PIL")
    from PIL import Image, ImageGrab

    monkeypatch.setattr(ss, "virtual_screen", lambda: (0, 0, 100, 100))
    monkeypatch.setattr(
        ImageGrab,
        "grab",
        lambda bbox=None, all_screens=False: Image.new("RGBA", (100, 100)),
    )
    ss.STATS["taken"] = 0
    img, origin = ss.grab()
    assert ss.STATS["taken"] == 1 and img.mode == "RGB" and origin == (0, 0)
