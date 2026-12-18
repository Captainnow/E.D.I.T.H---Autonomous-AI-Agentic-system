"""open_anything: one tool to open (or switch to) anything on the PC.

Apps (desktop and Microsoft Store), .exe files, shortcuts, folders, files,
Windows Settings pages and websites. If it is already open, even minimized,
EDITH restores it and brings it to the front instead of opening another copy.
Whatever opens becomes the window in front, which is the only window EDITH then
works in (the top-window lock).

Only what the user asked for is opened; scripts and installers always ask first.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_anything",
            "description": (
                "Open or switch to anything on the user's PC: an app (desktop or Microsoft Store), a .exe, a shortcut, "
                "a folder (e.g. Downloads, C:\\Projects), a file, a Windows Settings page (e.g. 'bluetooth settings') "
                "or a website. If it is already open or minimized it is restored and brought to the front instead of "
                "opened again. Use it before working in an app the user named that isn't in front."
            ),
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string"}},
                "required": ["target"],
            },
        },
    }
]
NAMES = {"open_anything"}

SETTINGS = {
    "display": "display",
    "screen": "display",
    "resolution": "display",
    "sound": "sound",
    "audio": "sound",
    "volume": "sound",
    "bluetooth": "bluetooth",
    "devices": "bluetooth",
    "wifi": "network-wifi",
    "wi-fi": "network-wifi",
    "network": "network",
    "internet": "network",
    "vpn": "network-vpn",
    "notifications": "notifications",
    "power": "powersleep",
    "sleep": "powersleep",
    "battery": "batterysaver",
    "apps": "appsfeatures",
    "installed apps": "appsfeatures",
    "default apps": "defaultapps",
    "startup apps": "startupapps",
    "startup": "startupapps",
    "privacy": "privacy",
    "camera": "privacy-webcam",
    "microphone": "privacy-microphone",
    "windows update": "windowsupdate",
    "update": "windowsupdate",
    "updates": "windowsupdate",
    "personalization": "personalization",
    "background": "personalization-background",
    "wallpaper": "personalization-background",
    "themes": "themes",
    "colors": "colors",
    "dark mode": "colors",
    "lock screen": "lockscreen",
    "mouse": "mousetouchpad",
    "touchpad": "devices-touchpad",
    "keyboard": "keyboard",
    "printers": "printers",
    "date and time": "dateandtime",
    "time": "dateandtime",
    "language": "regionlanguage",
    "storage": "storagesense",
    "about": "about",
    "accounts": "accounts",
    "sign-in options": "signinoptions",
    "night light": "nightlight",
    "multitasking": "multitasking",
    "gaming": "gaming-gamebar",
    "focus": "quiethours",
    "do not disturb": "quiethours",
    "clipboard": "clipboard",
    "mobile hotspot": "network-mobilehotspot",
}
SAFE_SCHEMES = {
    "ms-settings",
    "mailto",
    "spotify",
    "steam",
    "ms-windows-store",
    "ms-photos",
    "ms-clock",
    "calculator",
    "zoommtg",
    "msteams",
    "whatsapp",
    "tg",
    "discord",
    "ms-screenclip",
    "ms-paint",
    "outlookmail",
    "outlookcal",
}
# Known folders (Windows Known Folder IDs, so OneDrive-redirected ones are right).
FOLDER_IDS = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}
SHELL_FOLDERS = {
    "this pc": "shell:MyComputerFolder",
    "my computer": "shell:MyComputerFolder",
    "recycle bin": "shell:RecycleBinFolder",
    "startup folder": "shell:startup",
    "control panel": "shell:ControlPanelFolder",
}
SCRIPTS = {
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".msi",
    ".scr",
    ".reg",
    ".hta",
    ".com",
    ".pif",
    ".jar",
}
_OPEN_INTENT = re.compile(
    r"\b(open|launch|start|run|go to|goto|show( me)?|bring( up)?|switch to|pull up|load|play|fire up|take me to)\b",
    re.I,
)
_STORE_CACHE: dict[str, Any] = {"at": 0.0, "apps": []}


def kind(target: str) -> str:
    """What *target* is: settings, uri, website, folder, path, app."""
    t = target.strip().strip('"').strip()
    low = t.lower()
    if (
        low.startswith("ms-settings:")
        or low == "settings"
        or low.endswith(" settings")
        or low.startswith("settings for ")
    ):
        return "settings"
    if re.match(r"^[a-z][a-z0-9+.-]{1,30}:", low) and not re.match(
        r"^[a-z]:[\\/]", low
    ):
        return "website" if low.startswith(("http://", "https://")) else "uri"
    if (
        low in FOLDER_IDS
        or low in SHELL_FOLDERS
        or re.sub(r"^(my|the)\s+", "", low).removesuffix(" folder") in FOLDER_IDS
    ):
        return "folder"
    if re.search(r"[\\/]|^~|%[a-z_]+%|^[a-z]:", low):
        return "path"
    if (
        " " not in t
        and re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", low)
        and Path(os.path.expandvars(t)).suffix.lower() not in {".exe", ".lnk"}
    ):
        return "website"
    return "app"


def settings_uri(target: str) -> str:
    low = target.strip().lower()
    if low.startswith("ms-settings:"):
        return low
    page = re.sub(
        r"^settings for |^(windows |the |my )|( settings| page)$", "", low
    ).strip()
    page = re.sub(r"( settings| page)$", "", page).strip()
    if page in ("", "settings", "windows"):
        return "ms-settings:"
    if page in SETTINGS:
        return f"ms-settings:{SETTINGS[page]}"
    near = difflib.get_close_matches(page, list(SETTINGS), n=1, cutoff=0.8)
    return f"ms-settings:{SETTINGS[near[0]]}" if near else "ms-settings:"


def requested(target: str, said: str) -> bool:
    """Only open what the user asked for: an opening verb, or the thing named."""
    if not said:
        return True
    if _OPEN_INTENT.search(said):
        return True
    words = [w for w in re.findall(r"[a-z0-9]+", target.lower()) if len(w) > 2]
    return bool(words) and all(w in said.lower() for w in words)


# -- Windows plumbing (lazy, so the module imports anywhere) --------------------------------


def known_folder(name: str) -> Path:
    key = re.sub(r"^(my|the)\s+", "", name.lower()).removesuffix(" folder")
    try:
        import ctypes
        import uuid
        from ctypes import wintypes as w

        class GUID(ctypes.Structure):
            _fields_ = [
                ("d1", w.DWORD),
                ("d2", w.WORD),
                ("d3", w.WORD),
                ("d4", ctypes.c_ubyte * 8),
            ]

        u = uuid.UUID(FOLDER_IDS[key])
        g = GUID(
            u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:])
        )
        out = ctypes.c_wchar_p()
        if (
            ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(g), 0, None, ctypes.byref(out)
            )
            == 0
        ):
            path = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            return path
    except Exception:
        pass
    return Path.home() / key.capitalize()


def _windows() -> list[tuple[int, str, str, str]]:
    """Visible top-level windows (minimized ones too): (hwnd, title, exe, class)."""
    import ctypes
    from ctypes import wintypes as w

    from edith.server import desktop_control as dc

    u32 = ctypes.windll.user32
    out: list[tuple[int, str, str, str]] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd, _lp):
        if (
            u32.IsWindowVisible(hwnd)
            and u32.GetWindowTextLengthW(hwnd)
            and not dc._ours(hwnd)
            and not u32.GetWindowLongW(hwnd, -20) & 0x80
        ):  # skip tool windows
            title, exe = dc.window_info(hwnd)
            cls = ctypes.create_unicode_buffer(64)
            u32.GetClassNameW(hwnd, cls, 64)
            out.append((hwnd, title, exe, cls.value))
        return True

    u32.EnumWindows(each, 0)
    return out


def _focus(hwnd: int) -> bool:
    from edith.server import desktop_control as dc

    return dc.focus(hwnd)  # ShowWindow(SW_RESTORE) + SetForegroundWindow


def _existing(match: Callable[[str, str, str], bool]) -> int | None:
    for hwnd, title, exe, cls in _windows():
        if match(title, exe, cls):
            return hwnd
    return None


def _start(target: str) -> None:
    os.startfile(target)  # noqa: S606 -- what the user asked to open (checked by the caller)


def _wait_front(match: Callable[[str, str, str], bool], seconds: float = 8.0) -> bool:
    """After launching: wait for its window, then make sure it is the one in front."""
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            if hwnd := _existing(match):
                return _focus(hwnd)
            time.sleep(0.25)
    except (AttributeError, OSError):  # no window system to watch (not Windows)
        pass
    return False


def _is_minimized(hwnd: int) -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.user32.IsIconic(hwnd))
    except (AttributeError, OSError):
        return False


def store_apps() -> list[dict[str, str]]:
    """Every app in the Start menu, Store apps included (Get-StartApps), cached 10 min."""
    if time.monotonic() - _STORE_CACHE["at"] < 600 and _STORE_CACHE["apps"]:
        return _STORE_CACHE["apps"]
    exe = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    try:
        out = subprocess.run(
            [
                str(exe),
                "-NoProfile",
                "-Command",
                "Get-StartApps | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        data = json.loads(out or "[]")
        apps = [
            {"name": a["Name"], "id": a["AppID"]}
            for a in (data if isinstance(data, list) else [data])
        ]
    except Exception:
        apps = []
    _STORE_CACHE.update(at=time.monotonic(), apps=apps)
    return apps


def best_app(key: str, apps: list[dict[str, str]]) -> dict[str, str] | None:
    names = {a["name"].lower(): a for a in apps}
    if key in names:
        return names[key]
    starts = [
        a for n, a in names.items() if n.startswith(key + " ") or n.startswith(key)
    ]
    if starts:
        return min(starts, key=lambda a: len(a["name"]))
    near = difflib.get_close_matches(key, list(names), n=1, cutoff=0.78)
    if near:
        return names[near[0]]
    contains = [a for n, a in names.items() if len(key) >= 4 and key in n]
    return min(contains, key=lambda a: len(a["name"])) if contains else None


# -- the tool -------------------------------------------------------------------------------


def open_anything(target: str, said: str = "") -> str | dict[str, Any]:
    target = (target or "").strip().strip('"').strip()[:300]
    if not target:
        return "Open what?"
    if not requested(target, said):
        return f"The user didn't ask to open {target}, so I didn't. Ask first."
    k = kind(target)
    if k == "settings":
        uri = settings_uri(target)
        if hwnd := _existing(lambda t, e, c: e == "systemsettings"):
            _focus(hwnd)
        _start(uri)  # Settings is single-window: this switches its page
        _wait_front(lambda t, e, c: e == "systemsettings", 5)
        return f"Opened Settings{(' > ' + uri.split(':', 1)[1]) if uri != 'ms-settings:' else ''}."
    if k == "website":
        from edith.server import pc_control

        return pc_control.run(
            "open_website", {"url_or_search": target}, said or f"open {target}"
        )
    if k == "uri":
        scheme = target.split(":", 1)[0].lower()
        if scheme not in SAFE_SCHEMES:
            return {
                "confirm": f"I'd like to open the link {target[:80]}. Say yes to open it, or cancel.",
                "action": "open_url",
                "args": {"url": target},
            }
        _start(target)
        return f"Opened {target.split(':', 1)[0]}."
    if k == "folder":
        low = target.lower()
        if low in SHELL_FOLDERS:
            _start(SHELL_FOLDERS[low])
            return f"Opened {target}."
        return _open_path(known_folder(target), said)
    if k == "path":
        return _open_path(Path(os.path.expandvars(os.path.expanduser(target))), said)
    return open_app(target, said)


def _open_path(p: Path, said: str) -> str | dict[str, Any]:
    if not p.exists():
        return f"I can't find {p}."
    if p.is_dir():
        name = p.name or str(p)
        if hwnd := _existing(
            lambda t, e, c: (
                e == "explorer" and c == "CabinetWClass" and t.lower() == name.lower()
            )
        ):
            _focus(hwnd)
            return f"{name} was already open; I brought it to the front."
        _start(str(p))
        _wait_front(lambda t, e, c: e == "explorer" and t.lower() == name.lower())
        return f"Opened the {name} folder."
    ext = p.suffix.lower()
    if ext in SCRIPTS:  # could run anything: always the user's call
        return {
            "confirm": f"{p.name} is a script or installer. Say yes to run it, or cancel.",
            "action": "open_path",
            "args": {"path": str(p)},
        }
    if ext == ".exe" and p.stem.lower() not in said.lower():
        return {
            "confirm": f"I'd like to run {p.name}. Say yes to run it, or cancel.",
            "action": "open_path",
            "args": {"path": str(p)},
        }
    stem = p.stem.lower()
    exe_name = stem if ext == ".exe" else ""
    if hwnd := _existing(
        lambda t, e, c: (
            (exe_name and e == exe_name)
            or (not exe_name and len(stem) >= 3 and stem in t.lower())
        )
    ):
        _focus(hwnd)
        return f"{p.name} was already open; I brought it to the front."
    _start(str(p))
    _wait_front(
        lambda t, e, c: (
            (exe_name and e == exe_name)
            or (not exe_name and len(stem) >= 3 and stem in t.lower())
        )
    )
    return f"Opened {p.name}."


def open_app(target: str, said: str = "") -> str:
    import importlib

    from edith.server import pc_control

    try:
        dc = importlib.import_module("edith.server.desktop_control")
    except (ImportError, AttributeError, OSError):  # not on Windows
        dc = None
    key = re.sub(
        r"^(the|my)\s+|\s+(browser|app|application|program)$", "", target.lower()
    ).strip()
    exe = (
        getattr(dc, "_APPS", {})
        .get(key, pc_control._ALIASES.get(key, key))
        .removesuffix(".exe")
    )
    # Already open (even minimized)? Restore it rather than start another copy.
    if not re.search(r"\bnew\b|\banother\b", said or "", re.I) and (
        hwnd := pc_control._running(key)
    ):
        minimized = _is_minimized(hwnd)
        if dc is not None:
            dc.focus(hwnd)  # ShowWindow(SW_RESTORE) + SetForegroundWindow
        return f"{target} was {'minimized' if minimized else 'already open'}; I brought it to the front."
    matches = lambda t, e, c: e == exe or key in t.lower()  # noqa: E731
    if key in pc_control._ALIASES:
        _start(pc_control._ALIASES[key])
        _wait_front(matches)
        return f"Opened {target}."
    lnks = pc_control._start_menu_shortcuts()
    if key in lnks:
        _start(str(lnks[key]))
        _wait_front(matches)
        return f"Opened {lnks[key].stem}."
    if app := best_app(
        key, store_apps()
    ):  # Store apps and everything else in the Start menu
        _start(f"shell:AppsFolder\\{app['id']}")
        _wait_front(
            lambda t, e, c: matches(t, e, c) or app["name"].lower() in t.lower()
        )
        return f"Opened {app['name']}."
    hit = next((p for n, p in lnks.items() if key in n), None)
    if hit:
        _start(str(hit))
        _wait_front(matches)
        return f"Opened {hit.stem}."
    return f"I couldn't find an app called {target}."


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "open_anything":
        return open_anything(str(args.get("target", "")), said)
    return f"Unknown tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    """After the user said yes to a script, installer or unknown link."""
    if action == "open_path":
        p = Path(args["path"])
        if not p.exists():
            return f"I can't find {p}."
        _start(str(p))
        return f"Started {p.name}."
    if action == "open_url":
        _start(args["url"])
        return "Opened it."
    return f"Unknown action {action}"
