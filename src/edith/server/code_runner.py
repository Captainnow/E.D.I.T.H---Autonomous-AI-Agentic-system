"""EDITH code runner: Open Interpreter's core idea (the model runs code on the PC),
made safe for a voice assistant.

For anything no other tool covers (system details, files, settings, quick maths), the
model can run a short PowerShell command or Python snippet on the user's PC.

Policy, like Open Interpreter's exec policy (allow / ask / forbid):
- forbid: things that could wreck the PC or run code pulled from the internet
  (formatting or wiping drives, boot config, shadow-copy deletion, download-and-run,
  disabling Defender, changing the execution policy). Refused outright.
- allow: read-only PowerShell (Get-*, Test-*, Measure-*, Select-*, Where-*, ...,
  ipconfig, systeminfo, tasklist, ...) with no redirection or .NET calls. Runs at once.
- ask: everything else, and all Python. Prepared here and run by ``execute()`` only
  after the user's next message is a clear yes (the brain holds it, as for close_app).

It runs hidden, in the user's home folder, with a time limit; output is trimmed to
its head and tail so one noisy command can't flood the model's context.
"""

from __future__ import annotations

import base64
import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_CODE = 4000  # characters of code the model may send
MAX_OUTPUT = 4000  # characters of output the model sees (head + tail)
SPOKEN_OUTPUT = 400  # characters read back after an approved run


def enabled() -> bool:
    return os.environ.get("EDITH_RUN_CODE", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _timeout() -> int:
    try:
        return max(5, min(300, int(os.environ.get("EDITH_RUN_TIMEOUT", "30"))))
    except ValueError:
        return 30


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_code",
            "description": (
                "Run a short PowerShell command (default) or Python snippet on the user's Windows PC, "
                "for tasks no other tool covers: system details, files and folders, network info, "
                "settings, quick calculations. Read-only PowerShell (Get-*, Test-*, ipconfig, ...) runs "
                "at once and returns its output; anything that changes something, and all Python, is "
                "shown to the user first and runs only after they say yes. Prefer one command; print "
                "only what is needed (e.g. Select-Object -First 10)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "language": {"type": "string", "enum": ["powershell", "python"]},
                    "code": {
                        "type": "string",
                        "description": "The command or script to run.",
                    },
                    "purpose": {
                        "type": "string",
                        "description": "A few words on what it does, read to the user when asking to run it.",
                    },
                },
                "required": ["code"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

# -- policy ----------------------------------------------------------------------

_FORBID = [
    (r"\bformat(-volume)?\b\s+(-\w+\s+)*['\"]?[a-z]:", "formatting a drive"),
    (
        r"\bformat-volume\b|\bclear-disk\b|\binitialize-disk\b|\bdiskpart\b",
        "disk partitioning",
    ),
    (r"\bbcdedit\b|\bbootrec\b", "changing how Windows boots"),
    (
        r"\b(vssadmin|wbadmin)\b.*\bdelete\b|\bwmic\b.*shadowcopy.*delete",
        "deleting backups",
    ),
    (r"\bcipher\b\s+/w", "wiping free space"),
    (
        r"(invoke-webrequest|invoke-restmethod|\biwr\b|\birm\b|downloadstring|downloadfile|\bcurl\b|\bwget\b)"
        r"[^\n]*(\|\s*(iex|invoke-expression)\b|;\s*(iex|invoke-expression)\b)",
        "running code downloaded from the internet",
    ),
    (r"\bset-executionpolicy\b", "changing the script execution policy"),
    (
        r"\bset-mppreference\b[^\n]*-disable|\badd-mppreference\b[^\n]*-exclusion",
        "weakening Windows Defender",
    ),
    (
        r"\bnet\s+user\b[^\n]*\s/(add|delete)\b|\bnew-localuser\b|\bremove-localuser\b",
        "adding or removing user accounts",
    ),
    (
        r"\breg(\.exe)?\s+delete\s+hklm|remove-item(property)?\b[^\n]*hklm:",
        "deleting system registry keys",
    ),
    (
        r"\b(remove-item|rm|del|erase|rd|rmdir|ri)\b[^\n]*\s['\"]?([a-z]:\\?(windows|program files[^\\'\"]*)?\\?)['\"]?(\s|$)",
        "deleting a drive root or a Windows system folder",
    ),
    (
        r"\bshutil\.rmtree\(\s*['\"]?[a-z]:[\\/]*['\"]?\s*\)|\brm\s+-rf\s+/(\s|$)",
        "deleting a whole drive",
    ),
    (
        r"\b(stop-computer|restart-computer)\b|\bshutdown(\.exe)?\s+/[srp]\b",
        "shutting down (use the power tool)",
    ),
]
_FORBID_RE = [(re.compile(p, re.I), why) for p, why in _FORBID]

_READ_VERBS = {
    "get",
    "test",
    "measure",
    "select",
    "where",
    "sort",
    "format",
    "group",
    "out",
    "convertto",
    "compare",
    "resolve",
    "find",
    "search",
    "join",
    "split",
    "foreach",
    "write",
}
_OUT_OK = {"out-string", "out-host", "out-default", "out-null"}
_READ_EXES = {
    "ipconfig",
    "systeminfo",
    "whoami",
    "hostname",
    "tasklist",
    "nslookup",
    "netstat",
    "driverquery",
    "ver",
    "where.exe",
    "ping",
    "getmac",
    "route",
    "arp",
    "powercfg",
    "dir",
    "ls",
    "gci",
    "gps",
    "gsv",
    "gcm",
    "gc",
    "cat",
    "type",
    "echo",
    "pwd",
    "date",
}
_WRITE_WORDS = re.compile(
    r"(?<![\w-])(rm|del|erase|rd|rmdir|ri|mv|move|mi|cp|copy|cpi|ni|md|mkdir|sc|spps|kill|"
    r"saps|start|iex|iwr|irm|curl|wget|reg|regedit|net|netsh|sc\.exe|taskkill|schtasks|wmic|"
    r"shutdown|powershell|pwsh|cmd|python|py|msiexec|winget|choco|set|sv|clc|clv|rv|cd|sl|"
    r"attrib|icacls|takeown|cacls|robocopy|xcopy)(?![\w-])",
    re.I,
)
_UNSAFE_SYNTAX = re.compile(
    r">|::|&|`|\binvoke-|\.(kill|delete|remove|moveto|copyto|start|exec|invoke)\s*\(|\$\(|@\(",
    re.I,
)
_CMDLET = re.compile(r"(?<![\w$.-])([a-z]+)-([a-z]+)\b", re.I)


def forbidden(code: str) -> str | None:
    """Why this code is never run, or None."""
    for rx, why in _FORBID_RE:
        if rx.search(code):
            return why
    return None


# Static .NET calls that only compute or read ([math]::Round, a folder's path, the time).
_SAFE_STATIC = re.compile(
    r"\[(system\.)?(math|environment|datetime|timespan|int|long|double|decimal|string|convert)\]::"
    r"(?!(exit|setenvironmentvariable|failfast)\b)\w+",
    re.I,
)
_SAFE_SUBEXPR = re.compile(
    r"\$\(\$[\w.]+\)"
)  # "...$($uptime.Days)..." reads a property
_FIRST = re.compile(r"[^\s)}\],]+")


def read_only(language: str, code: str) -> bool:
    """True for PowerShell that only reads (safe to run without asking). Conservative:
    anything it can't vouch for needs the user's yes."""
    if language != "powershell" or not code.strip():
        return False
    raw = _SAFE_SUBEXPR.sub("x", _SAFE_STATIC.sub("x", code))
    if _UNSAFE_SYNTAX.search(raw):  # on the raw code: catches $( ) inside "strings" too
        return False
    # Words inside quotes are data ("*Wi-Fi*", 'rm'), not commands: scan without them.
    code = re.sub(r"'[^']*'|\"[^\"]*\"", "''", raw)
    if _WRITE_WORDS.search(code):
        return False
    # ForEach-Object / % with a bare member name calls that method on every item
    # ("ForEach-Object Delete" deletes files): only a { script block } is allowed.
    if re.search(r"(foreach-object|(?<![\w$])%)\s+(?!\{)(-\w+\s+)*[a-z]", code, re.I):
        return False
    # PowerShell runs a command where a statement, pipeline stage, ( ) or { } starts.
    # Each of those must be a read-only cmdlet, a known read-only program, or a value.
    for segment in re.split(r"[|;{(\n]|\$[\w:]+\s*=", code):
        m = _FIRST.match(segment.strip())
        if not m:
            continue
        first = m.group().lower()
        if (
            first.startswith(("$", "''", "-", "+", "[", "@'"))
            or first[0].isdigit()
            or first == "x"
        ):
            continue
        if first in _READ_EXES:
            continue
        cmd = _CMDLET.fullmatch(first)
        if not cmd:
            return False
        verb, noun = cmd.group(1), f"{cmd.group(1)}-{cmd.group(2)}"
        if verb not in _READ_VERBS:
            return False
        if verb == "out" and noun not in _OUT_OK:
            return False  # Out-File, Out-Printer, ...
        if verb == "write" and noun not in ("write-output", "write-host"):
            return False
    if re.search(r"\bping\b", code, re.I) and not re.search(r"\s-n\s+[1-4]\b", code):
        return False  # endless or long pings
    return True


# -- running ---------------------------------------------------------------------


def clip(text: str, limit: int = MAX_OUTPUT) -> str:
    """Head and tail of long output, as Open Interpreter does: the start says what it is,
    the end usually holds the answer or the error."""
    text = text.strip()
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    tail = limit - head
    return (
        f"{text[:head]}\n... [{len(text) - limit} characters cut] ...\n{text[-tail:]}"
    )


def _command(language: str, code: str) -> list[str]:
    if language == "python":
        return [sys.executable, "-I", "-c", code]
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        raise RuntimeError("PowerShell isn't available on this PC")
    script = (
        "$ProgressPreference='SilentlyContinue'; "
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + code
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def run_now(language: str, code: str) -> dict[str, Any]:
    """Run it (no policy checks here: callers check first). Returns exit code and output."""
    timeout = _timeout()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(
            _command(language, code),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(Path.home()),
            creationflags=flags,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ""
        if isinstance(partial, bytes):  # TimeoutExpired keeps raw bytes on some Pythons
            partial = partial.decode("utf-8", "replace")
        return {
            "exit": None,
            "output": clip(partial),
            "note": f"stopped after the {timeout} s time limit",
        }
    out = p.stdout or ""
    err = plain_errors(p.stderr or "")
    if err.strip():
        out += ("\n[errors]\n" if out.strip() else "") + err
    return {"exit": p.returncode, "output": clip(out) or "(no output)"}


def plain_errors(text: str) -> str:
    """PowerShell run with -EncodedCommand writes its errors as CLIXML when they are
    captured. Turn that back into the message a person reads."""
    if "CLIXML" not in text:
        return text
    parts = re.findall(r'<S S="(?:Error|Warning)">(.*?)</S>', text, re.S)
    if not parts:
        return re.sub(r"#?<\s*CLIXML\s*", "", text)
    msg = "".join(parts)
    msg = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m.group(1), 16)), msg)
    lines = [ln.rstrip() for ln in html.unescape(msg).splitlines() if ln.strip()]
    noise = re.compile(
        r"^\s*(At line:\d+|\+\s|\+\s*(CategoryInfo|FullyQualifiedErrorId))"
    )
    return "\n".join([ln for ln in lines if not noise.match(ln)] or lines)


# "Start-Process inzx": only opening an app by its name. The launcher does that better
# (Start menu, Store apps, the browser for sites) and needs no PowerShell or approval.
_LAUNCH = re.compile(
    r"""^\s*(?:Start-Process|start|saps|Invoke-Item|ii)\s+(?:-FilePath\s+)?(?P<q>["']?)"""
    r"""(?P<t>[^"';|&\r\n$`(){}]+?)(?P=q)(?:\s+-(?:ErrorAction|WindowStyle)\s+\w+)*\s*;?\s*$""",
    re.I,
)


def launch_target(language: str, code: str) -> str | None:
    """The app a script only opens by name, or None (a path, a URL or anything more)."""
    if language != "powershell":
        return None
    m = _LAUNCH.match(code or "")
    if not m:
        return None
    t = m.group("t").strip()
    if re.search(r"[\\/:%]", t) or re.search(
        r"\.(exe|lnk|bat|cmd|ps1|msi|vbs)$", t, re.I
    ):
        return None  # a real path or program file: that stays a script, shown first
    return t or None


def _open(target: str, said: str) -> Any:
    from edith.server import launcher

    return launcher.open_anything(target, said or f"open {target}")


def _language(args: dict[str, Any]) -> str:
    lang = str(args.get("language") or "powershell").strip().lower()
    return "python" if lang in ("python", "py", "python3") else "powershell"


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """Run a tool. Returns a result, or {"confirm": text, "action": ..., "args": ...}."""
    if name != "run_code":
        return f"Unknown tool {name}"
    code = str(args.get("code") or "").strip()
    language = _language(args)
    if not code:
        return "No code was given."
    if len(code) > MAX_CODE:
        return f"That script is too long ({len(code)} characters, limit {MAX_CODE}). Use a shorter one."
    if why := forbidden(code):
        return f"Refused: that would mean {why}, which EDITH never does. Tell the user it's blocked for safety."
    if target := launch_target(language, code):
        return _open(target, said)  # opening an app: the launcher, not a script
    if read_only(language, code):
        return {
            "untrusted": "a command run on the user's PC",
            "data": {"command": code, **run_now(language, code)},
        }
    purpose = str(args.get("purpose") or "").strip().rstrip(".") or "do that"
    if purpose[:1].isupper() and not purpose[1:2].isupper():
        purpose = purpose[0].lower() + purpose[1:]  # "To get ...", not "To Get ..."
    shown = code if len(code) <= 200 else code[:200] + " ..."
    label = "Python" if language == "python" else "PowerShell"
    return {
        "confirm": f"To {purpose}, I'd run this {label} on your PC: {shown}  Say yes to run it, or cancel.",
        "action": "run_code",
        "args": {"language": language, "code": code},
    }


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved script prepared by run(). The result goes to the user, not the model."""
    if action != "run_code":
        return "That action is unknown."
    code = str(args.get("code") or "")
    if why := forbidden(code):  # checked again: the held draft is data too
        return f"Refused: that would mean {why}."
    if target := launch_target(_language(args), code):
        out = _open(target, f"open {target}")  # the user said yes to opening it
        return out if isinstance(out, str) else f"Opening {target}."
    res = run_now(_language(args), code)
    output = clip(res["output"], SPOKEN_OUTPUT)
    if res.get("note"):
        return f"It {res['note']}. {output}"
    if res["exit"] == 0:
        if output in ("", "(no output)"):
            return "Done."
        from edith.server.talk import speakable

        return f"Done. {speakable(output)}"
    return f"It failed (exit code {res['exit']}). {output}"
