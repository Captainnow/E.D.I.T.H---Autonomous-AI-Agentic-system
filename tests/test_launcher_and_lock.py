"""Phase 3: open_anything (universal launcher) and the top-window lock (Windows stubbed)."""

from __future__ import annotations

import sys
import types

import pytest

from edith.server import launcher


@pytest.fixture
def dc(monkeypatch):
    """A stand-in for desktop_control: two windows, Notepad in front, Chrome behind."""
    m = types.ModuleType("edith.server.desktop_control")
    m._APPS = {
        "chrome": "chrome",
        "google chrome": "chrome",
        "notepad": "notepad",
        "edge": "msedge",
        "microsoft edge": "msedge",
        "calculator": "calculatorapp",
    }
    m.windows = {
        1: ("Untitled - Notepad", "notepad"),
        2: ("GitHub - Google Chrome", "chrome"),
    }
    m.front = 1
    m.focused = []
    m._front = lambda: m.front
    m.window_info = lambda h: m.windows.get(h, ("", ""))
    m._find_hwnd = lambda want, alias, min_rank=1: next(
        (h for h, (t, e) in m.windows.items() if alias in e), None
    )
    m.app_window = lambda app: m._find_hwnd(app, m._APPS.get(app, app))
    import edith.server.pc_control as pc

    monkeypatch.setattr(pc, "_running", m.app_window)
    m._ours = lambda h: False

    def focus(h):
        m.focused.append(h)
        m.front = h
        return True

    m.focus = focus
    monkeypatch.setitem(sys.modules, "edith.server.desktop_control", m)
    import edith.server as pkg

    monkeypatch.setattr(pkg, "desktop_control", m, raising=False)
    return m


# -- top-window lock --------------------------------------------------------------------


def test_window_in_front_is_always_allowed(dc):
    from edith.server import window_lock

    assert window_lock.check("", "click save") == ("", "")
    assert window_lock.check("active", "type hello") == ("", "")
    assert window_lock.check("Notepad", "type hello") == ("", "")  # it IS in front


def test_background_app_is_refused_unless_the_user_named_it(dc):
    from edith.server import window_lock

    use, why = window_lock.check("chrome", "click the first result")
    assert use is None and "Top-window lock" in why and "Notepad" in why
    assert window_lock.check("chrome", "in Chrome, click the first result") == (
        "chrome",
        "",
    )
    assert window_lock.check("edge", "switch to Microsoft Edge and scroll down") == (
        "edge",
        "",
    )
    assert (
        window_lock.bring_forward("chrome") == 2 and dc.front == 2
    )  # ShowWindow + SetForegroundWindow


# -- launcher: what a target is ----------------------------------------------------------


@pytest.mark.parametrize(
    "target,kind",
    [
        ("bluetooth settings", "settings"),
        ("Settings", "settings"),
        ("ms-settings:display", "settings"),
        ("https://github.com", "website"),
        ("github.com", "website"),
        ("spotify:track:1", "uri"),
        ("Downloads", "folder"),
        ("my documents", "folder"),
        ("recycle bin", "folder"),
        (r"C:\Projects\report.docx", "path"),
        ("~/notes.txt", "path"),
        ("%APPDATA%\\x", "path"),
        ("Spotify", "app"),
        ("Fusion 360", "app"),
        ("WhatsApp", "app"),
    ],
)
def test_kind(target, kind):
    assert launcher.kind(target) == kind


def test_settings_pages():
    assert launcher.settings_uri("bluetooth settings") == "ms-settings:bluetooth"
    assert (
        launcher.settings_uri("Windows Update settings") == "ms-settings:windowsupdate"
    )
    assert launcher.settings_uri("settings") == "ms-settings:"
    assert launcher.settings_uri("dark mode settings") == "ms-settings:colors"


def test_only_what_the_user_asked_for_is_opened():
    assert launcher.requested("Spotify", "open spotify and play lofi")
    assert launcher.requested("Downloads", "show me my downloads")
    assert not launcher.requested("Steam", "what's the weather today")
    assert launcher.open_anything("Steam", "what's the weather today").startswith(
        "The user didn't ask"
    )


def test_store_app_matching():
    apps = [
        {"name": "WhatsApp", "id": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"},
        {"name": "Microsoft Store", "id": "Microsoft.WindowsStore_8wekyb3d8bbwe!App"},
        {"name": "Spotify", "id": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"},
    ]
    assert launcher.best_app("whatsapp", apps)["name"] == "WhatsApp"
    assert launcher.best_app("whatsap", apps)["name"] == "WhatsApp"
    assert launcher.best_app("store", apps)["name"] == "Microsoft Store"
    assert launcher.best_app("photoshop", apps) is None


# -- launcher: open or restore ------------------------------------------------------------


@pytest.fixture
def started(monkeypatch, dc):
    log = []
    monkeypatch.setattr(launcher, "_start", lambda t: log.append(t))
    monkeypatch.setattr(launcher, "_wait_front", lambda match, seconds=8.0: True)
    monkeypatch.setattr(
        launcher,
        "_windows",
        lambda: [(h, t, e, "Chrome_WidgetWin_1") for h, (t, e) in dc.windows.items()],
    )
    import edith.server.pc_control as pc

    monkeypatch.setattr(pc, "_start_menu_shortcuts", lambda: {})
    monkeypatch.setattr(
        launcher, "store_apps", lambda: [{"name": "WhatsApp", "id": "WA!App"}]
    )
    monkeypatch.setattr(launcher, "_is_minimized", lambda h: True)
    return log


def test_open_app_restores_instead_of_duplicating(started, dc):
    out = launcher.open_anything("Chrome", "open chrome")
    assert (
        out == "Chrome was minimized; I brought it to the front."
        and dc.front == 2
        and started == []
    )


def test_open_store_app_and_settings_page(started, dc):
    assert launcher.open_anything("WhatsApp", "open whatsapp") == "Opened WhatsApp."
    assert started == ["shell:AppsFolder\\WA!App"]
    assert (
        launcher.open_anything("bluetooth settings", "open bluetooth settings")
        == "Opened Settings > bluetooth."
    )
    assert started[-1] == "ms-settings:bluetooth"


def test_scripts_and_unknown_links_ask_first(tmp_path, started):
    bat = tmp_path / "setup.bat"
    bat.write_text("echo hi")
    out = launcher.open_anything(str(bat), "run setup.bat")
    assert isinstance(out, dict) and "confirm" in out and started == []
    out = launcher.open_anything("weird-scheme:payload", "open it")
    assert isinstance(out, dict) and out["action"] == "open_url"


def test_open_folder_and_file(tmp_path, started, dc):
    d = tmp_path / "Projects"
    d.mkdir()
    f = d / "report.txt"
    f.write_text("x")
    assert (
        launcher.open_anything(str(d), "open the projects folder")
        == "Opened the Projects folder."
    )
    assert launcher.open_anything(str(f), "open report.txt") == "Opened report.txt."
    dc.windows[3] = ("report.txt - Notepad", "notepad")
    assert (
        launcher.open_anything(str(f), "open report.txt")
        == "report.txt was already open; I brought it to the front."
    )
