"""Self-dev (experimental, phase 0): EDITH changes its own code when you ask.

You ask for a feature; a planner model reads the code and writes a short plan;
EDITH reads it to you and waits. Only your own "go" starts the coding. A coder
model then works in a separate git worktree on its own branch (never the running
copy), following AGENTS.md. EDITH runs its own checks (protected files, ruff, the
tests it touched), commits on that branch and tells you what happened. Phase 0
never pushes or merges.

The agent is Claude Code run headless against OmniRoute (Anthropic-format endpoint),
in its own config folder, so it never sees the user's Claude login or settings.
ponytail: one job at a time; a queue when anyone needs two.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from edith.core.paths import get_config_dir

REPO = Path(__file__).resolve().parents[3]
HOME = get_config_dir() / "self-dev"
PLANNER = os.environ.get("EDITH_DEV_PLANNER", "nvidia/moonshotai/kimi-k3.1-pro")
CODER = os.environ.get("EDITH_DEV_CODER", "nvidia/minimaxai/minimax-m3.1-flash")
OMNIROUTE = os.environ.get("EDITH_DEV_GATEWAY", "http://127.0.0.1:20128")


def claude_exe() -> str:
    """Claude Code's real binary ("" if not installed): where the native installer puts
    it, then npm's place. Never the npm .cmd shim: a request passed through cmd.exe
    could inject commands."""
    if own := os.environ.get("EDITH_DEV_CLAUDE"):
        return own
    for p in (
        Path.home() / ".local" / "bin" / "claude.exe",
        Path(os.environ.get("APPDATA", ""))
        / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe",
    ):
        if p.is_file():
            return str(p)
    found = shutil.which("claude.exe") or ""  # e.g. a newer npm install on the PATH
    return found if found.lower().endswith(".exe") else ""


def _gateway_up() -> bool:
    from urllib.parse import urlparse

    u = urlparse(OMNIROUTE)
    try:
        socket.create_connection(
            (u.hostname or "127.0.0.1", u.port or 80), timeout=0.5
        ).close()
        return True
    except OSError:
        return False


def missing_tools() -> list[str]:
    """What this PC still needs before self-dev can run, as plain install steps."""
    need = []
    if not shutil.which("git"):
        need.append("Git (install it from git-scm.com)")
    if not claude_exe():
        need.append(
            "Claude Code (in PowerShell: irm https://claude.ai/install.ps1 | iex)"
        )
    if not _gateway_up():
        need.append(
            f"OmniRoute running at {OMNIROUTE} (npm install -g omniroute, then start "
            "it and add your NVIDIA key in its dashboard)"
        )
    return need


def _not_ready() -> str:
    need = missing_tools()
    if not need:
        return ""
    return (
        "I can't change my own code on this PC yet. It still needs: "
        + "; ".join(need)
        + ". Install that, restart me, and ask again."
    )


# The agent may never change its own rules, the checks, CI, licences or lockfiles.
PROTECTED = re.compile(
    r"^(AGENTS\.md|scripts/regress\.py|\.github/|src/edith/server/self_dev\.py"
    r"|LICENSE|NOTICE|uv\.lock|.*package-lock\.json|.*\.env)"
)
# Only the user's own words can approve: a model or a web page can't say "go" for them.
_GO = re.compile(r"\b(go|go ahead|yes|approve[d]?|proceed|do it|start coding)\b", re.I)
# Requests that clearly name a target surface or concrete behavior skip extra clarifying.
_SURFACE_RE = re.compile(
    r"\b(hud|desktop|tray|voice|mic|microphone|speaker|tts|stt|server|api|route|"
    r"button|panel|orb|overlay|pilot|whatsapp|gmail|calendar|browser|rust|kill\s*switch|"
    r"interrupt|reminder|memory|settings|shortcut|hotkey|theme|dark\s*mode|light\s*mode|"
    r"clock|battery|timer|status|notification|popup|tab|window|sidebar|chat|page|"
    r"file|module|test|endpoint|prompt|persona|presence|self[- ]?dev)\b",
    re.I,
)
_VAGUE_RE = re.compile(
    r"^\W*(?:can you\s+|please\s+|i want(?: you)? to\s+)?"
    r"(?:improve|upgrade|enhance|fix|update|optimize|change|make|add|build|create|"
    r"refactor|tweak|modify|redesign)"
    r"\s+(?:yourself|edith|something|a feature|it|this|things|everything|the app)?\W*$",
    re.I,
)
_SKIP_CLARIFY = re.compile(
    r"\b(just plan|skip questions|you decide|your call|dealer'?s choice|go ahead and plan|surprise me)\b",
    re.I,
)


def enabled() -> bool:
    """Self-dev is opt-in: off unless EDITH_SELF_DEV=1 (in cloud-keys.env or the environment)."""
    return os.environ.get("EDITH_SELF_DEV", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def missing_requirements(request: str) -> list[str]:
    """Return 1-2 short clarifying questions when a self-dev request is underspecified."""
    raw = (request or "").strip()
    if not raw or _SKIP_CLARIFY.search(raw):
        return []
    words = raw.split()
    has_surface = bool(_SURFACE_RE.search(raw))
    questions: list[str] = []
    if _VAGUE_RE.match(raw) or len(words) <= 4:
        if not has_surface:
            questions.append(
                "Which area should I change — the HUD, desktop app, voice, server, or Rust core?"
            )
        questions.append("What exact behavior or outcome do you want when it's done?")
    elif len(words) <= 7 and not has_surface:
        questions.append(
            "Should that live in the HUD, the desktop app, voice, or the backend server?"
        )
    return questions[:2]


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "self_dev",
            "description": (
                "Change EDITH's own code (experimental). action=start with the "
                "feature the user wants in EDITH itself: plans it, reads it out. "
                "action=go only when the user just approved that plan. action=status "
                "for progress of coding or self test, action=stop to cancel, "
                "action=test "
                "to run my regression checks on myself, action=report opens the last "
                "self-test report, action=list says what the self test checks, "
                "action=syscheck scores the PC and EDITH's health, "
                "action=apply merges a "
                "finished change into the running code (only when the user says apply)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "start",
                            "clarify",
                            "go",
                            "status",
                            "stop",
                            "test",
                            "report",
                            "list",
                            "syscheck",
                            "apply",
                            "note",
                        ],
                    },
                    "request": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]
NAMES = {"self_dev"}
REVIEWER = os.environ.get("EDITH_DEV_REVIEWER", PLANNER)
SKILLS = Path.home() / ".claude" / "skills"  # the user's ponytail / Karpathy skills


def _rules(*skills: str) -> str:
    """AGENTS.md plus the named skills, when this machine has them."""
    rules = REPO / "AGENTS.md"
    parts = [rules.read_text(encoding="utf-8") if rules.exists() else ""]
    for name in skills:
        f = SKILLS / name / "SKILL.md"
        if f.exists():
            parts.append(f.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


_job: dict[str, Any] = {}
_lock = threading.Lock()
_SAVED = HOME / "job.json"  # a job waiting on the user survives "restart yourself"


def _save() -> None:
    keep = {k: str(v) if k == "dir" else v for k, v in _job.items() if k != "proc"}
    HOME.mkdir(parents=True, exist_ok=True)
    _SAVED.write_text(json.dumps(keep), encoding="utf-8")


def _load() -> None:
    try:
        saved = json.loads(_SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if saved.get("state") in ("clarifying", "awaiting_go", "done", "failed", "applied"):
        _job.update(saved, dir=Path(saved["dir"]))  # mid-run jobs died with the restart


def _say(text: str) -> None:
    from edith.server import assistant_tools

    _save()  # every milestone is spoken, so every milestone is saved
    assistant_tools.push_event("selfdev", text)


def _git(*args: str, cwd: Path = REPO) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8"
    )
    if out.returncode:
        raise RuntimeError(out.stderr.strip()[:300])
    return out.stdout


def _kill(proc: subprocess.Popen) -> None:
    """End the agent and everything it started (a test run it left behind, say)."""
    if proc.poll() is None:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True
        )


def _claude(
    prompt: str, model: str, tools: str, allowed: str, timeout: int, rules: str
) -> str:
    """One headless Claude Code run inside the job's worktree, on an OmniRoute model."""
    wt = _job["dir"]
    env = {
        **os.environ,
        "ANTHROPIC_BASE_URL": OMNIROUTE,
        "ANTHROPIC_AUTH_TOKEN": "omniroute",
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_SMALL_FAST_MODEL": model,
        "CLAUDE_CONFIG_DIR": str(HOME / "claude-config"),
        "DISABLE_TELEMETRY": "1",
        "PYTHONPATH": str(
            wt / "src"
        ),  # tests import this checkout, not the running one
    }
    for k in [k for k in env if k.endswith(("_API_KEY", "_TOKEN", "_PASSWORD"))]:
        if k != "ANTHROPIC_AUTH_TOKEN":
            env.pop(k)  # the agent never sees the user's secrets
    # Fixed argv, no shell: the prompt is one argument, never parsed by a shell.
    proc = subprocess.Popen(  # nosemgrep
        [  # nosemgrep
            claude_exe() or "claude.exe",
            "-p",
            prompt,
            "--append-system-prompt",
            rules,
            "--permission-mode",
            "acceptEdits",
            "--tools",
            tools,
            "--allowedTools",
            allowed,
            "--max-turns",
            "40",  # a cheap model can loop: cap it
        ],
        cwd=wt,
        env=env,
        stdin=subprocess.DEVNULL,  # else it waits 3 s for piped input
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,  # gateway/model warnings must not be read aloud
        text=True,
        encoding="utf-8",
    )
    _job["proc"] = proc
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        raise RuntimeError(f"the agent ran past {timeout // 60} minutes") from None
    if _job.get("state") == "stopped":
        raise RuntimeError("stopped")
    return out.strip()


def _checks(wt: Path) -> tuple[bool, list[str]]:
    """EDITH's own gate: it never takes the agent's word that the change is fine."""
    changed = [
        line[3:].strip().strip('"')
        for line in _git("status", "--porcelain", "-uall", cwd=wt).splitlines()
    ]
    notes, ok = [f"Changed: {', '.join(changed) or 'nothing'}."], bool(changed)
    bad = [f for f in changed if PROTECTED.match(f)]
    if bad:
        return False, notes + [f"Refused: it touched protected files {bad}."]
    py = [f for f in changed if f.endswith(".py") and (wt / f).exists()]
    py_exe = str(REPO / ".venv" / "Scripts" / "python.exe")
    if py:
        for cmd in (["check"], ["format", "--check"]):
            r = subprocess.run(
                [*_ruff(), *cmd, *py], cwd=wt, capture_output=True, text=True
            )
            ok &= r.returncode == 0
            notes.append(f"ruff {cmd[0]}: {'pass' if not r.returncode else 'FAIL'}")
    tests = [f for f in py if f.startswith("tests/")]
    if tests:
        r = subprocess.run(
            [py_exe, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
            cwd=wt,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(wt / "src")},
        )
        ok &= r.returncode == 0
        tail = (r.stdout.strip().splitlines() or ["?"])[-1]
        notes.append(f"tests: {tail}")
    else:
        notes.append("No test was added or changed.")
    if any(f.startswith("frontend/") for f in changed):
        notes.append("Frontend files changed: not type-checked in phase 0.")
    return ok, notes


def _plan() -> None:
    _job["plan"] = _claude(
        "Plan this change to EDITH (this repository), do not edit anything: "
        f"{_job['request']}\n\nRead the relevant code first. Reply with at most 6 "
        "short plain-English steps naming the files, then one line with the main risk. "
        "No code blocks: this is read aloud.",
        PLANNER,
        tools="Read,Grep,Glob",
        allowed="Read,Grep,Glob",
        timeout=600,
        rules=_rules("karpathy-guidelines", "ponytail"),
    )
    _job["state"] = "awaiting_go"
    plan = _job["plan"][:900]
    plan = plan[: plan.rfind(".") + 1] or plan  # end on a whole sentence
    _say(f"Here's my plan. {plan} Say go to build it, or stop.")


def _review(wt: Path) -> str:
    """A second model reviews the diff: bugs, security, over-engineering."""
    _git("add", "-N", ".", cwd=wt)  # new files show up in the diff
    diff = _git("diff", cwd=wt)[:30000]
    return _claude(
        f"Review this change to EDITH. The request was: {_job['request']}\n\n"
        "Check it for bugs, security problems (AGENTS.md) and over-engineering "
        "(ponytail-review). Read the code around it if you need to. Reply with "
        "APPROVE on the first line if it is ready, otherwise CHANGES on the first "
        f"line, then at most 5 numbered fixes.\n\n{diff}",
        REVIEWER,
        tools="Read,Grep,Glob",
        allowed="Read,Grep,Glob",
        timeout=900,
        rules=_rules("karpathy-guidelines", "ponytail", "ponytail-review"),
    )


def _build() -> None:
    wt = _job["dir"]
    py_exe = (REPO / ".venv" / "Scripts" / "python.exe").as_posix()
    task = f"Implement this change: {_job['request']}\n\nAgreed plan:\n{_job['plan']}"
    for round_ in range(2):  # code, review, one round of fixes, review again
        _job["state"] = "coding"
        _job["agent"] = _claude(
            f"{task}\n\nAdd or update one small test as tests/test_<name>.py. Run "
            f"it with: {py_exe} -m pytest -q -p no:cacheprovider <test file> "
            "(PYTHONPATH already points here; never edit sys.path). Run only that "
            "test file, never the whole suite: EDITH runs the rest of the checks "
            "itself. Finish with a 3-line summary.",
            CODER,
            tools="Read,Edit,Write,Grep,Glob,Bash",
            allowed=(
                "Read,Edit,Write,Grep,Glob,Bash(uvx ruff:*),"
                f"Bash({py_exe} -m pytest -q -p no:cacheprovider tests/test_:*)"
            ),
            timeout=1500,
            rules=_rules("karpathy-guidelines", "ponytail"),
        )
        _job["state"] = "reviewing"
        _job["review"] = _review(wt)
        if _job["review"].lstrip().upper().startswith("APPROVE") or round_:
            break
        task = (
            "A reviewer asked for these fixes to your change (already in the working "
            f"tree) for: {_job['request']}\n\n{_job['review']}"
        )
    approved = _job["review"].lstrip().upper().startswith("APPROVE")
    _job["state"] = "checking"
    ok, notes = _checks(wt)
    notes.append("Reviewer approved." if approved else "Reviewer still wants changes.")
    _job["checks"] = notes
    if ok:
        _git("add", "-A", cwd=wt)
        _git("commit", "-qm", f"Self-dev: {_job['request'][:60]}", cwd=wt)
    _job["state"] = "done" if ok and approved else "failed"
    _job["ended"] = time.time()
    _say(
        f"{'Done' if ok and approved else 'Finished, but it is not ready'}. "
        f"{' '.join(notes)} It's on branch {_job['branch']}, not pushed."
    )


def _run(step) -> None:
    try:
        step()
    except Exception as exc:
        if _job.get("state") != "stopped":
            _job["state"] = "failed"
            _job["error"] = str(exc)
            _job["ended"] = time.time()
            _say(f"Self-dev stopped: {exc}")


def _ruff() -> list[str]:
    """EDITH's own ruff (in its .venv) when there is one, else uvx's."""
    own = REPO / ".venv" / "Scripts" / "ruff.exe"
    if own.is_file():
        return [str(own)]
    return [found] if (found := shutil.which("ruff")) else ["uvx", "ruff"]


def start(request: str, *, skip_clarify: bool = False) -> str:
    with _lock:
        state = _job.get("state")
        if state == "clarifying" and not skip_clarify:
            # Answering the clarifying questions directly via start() moves to planning.
            return clarify(request)
        if state in (
            "planning",
            "awaiting_go",
            "coding",
            "reviewing",
            "checking",
        ):
            return "I'm already working on one change. Ask for its status, or stop it."
        questions = [] if skip_clarify else missing_requirements(request)
        jid = time.strftime("%Y%m%d-%H%M%S")
        slug = re.sub(r"[^a-z0-9]+", "-", request.lower())[:30].strip("-") or "change"
        wt = HOME / "jobs" / jid
        branch = f"edith-self/{slug}-{jid}"
        if questions:
            _job.clear()
            _job.update(
                id=jid,
                request=request,
                dir=wt,
                branch=branch,
                state="clarifying",
                questions=questions,
                at=time.time(),
            )
            _save()
            prompt = (
                "Before I plan that, quick requirement check: "
                + " ".join(questions)
                + " Or say 'just plan it' to let me propose the default."
            )
            return prompt
        if why := _not_ready():
            return why
        wt.parent.mkdir(parents=True, exist_ok=True)
        _git("worktree", "add", "-q", "-b", branch, str(wt), "HEAD")
        _job.clear()
        _job.update(
            id=jid,
            request=request,
            dir=wt,
            branch=branch,
            state="planning",
            at=time.time(),
        )
    threading.Thread(target=_run, args=(_plan,), daemon=True, name="self-dev").start()
    return "Planning that change now; I'll read you the plan in a minute or two."


def clarify(answer: str) -> str:
    """Fold the user's requirement answers into a clarifying job and start planning."""
    with _lock:
        if _job.get("state") != "clarifying":
            return "I'm not waiting for requirements right now."
        extra = (answer or "").strip()
        if extra and not _SKIP_CLARIFY.search(extra):
            _job["request"] = f"{_job['request']} Requirements: {extra[:500]}"
        if why := _not_ready():
            return why
        wt = Path(_job["dir"])
        branch = _job["branch"]
        wt.parent.mkdir(parents=True, exist_ok=True)
        _git("worktree", "add", "-q", "-b", branch, str(wt), "HEAD")
        _job.pop("questions", None)
        _job["state"] = "planning"
        _job["at"] = time.time()
        _save()
    threading.Thread(target=_run, args=(_plan,), daemon=True, name="self-dev").start()
    return "Got it — planning that change now with your requirements. I'll read you the plan shortly."


def clarifying() -> bool:
    return _job.get("state") == "clarifying"


def go(said: str) -> str:
    if _job.get("state") != "awaiting_go":
        return "There's no plan waiting for approval."
    if not _GO.search(said or ""):
        return "I need you to say go yourself before I change my code."
    if why := _not_ready():
        return why
    _job["state"] = "coding"
    _save()
    threading.Thread(target=_run, args=(_build,), daemon=True, name="self-dev").start()
    return "Building it now in a separate copy of my code. I'll report when it's done."


def note(text: str) -> str:
    """Add the user's extra wish to the change before it is coded."""
    if _job.get("state") not in ("planning", "awaiting_go"):
        return "There's no change waiting to be coded."
    _job["request"] += f" Also: {text[:300]}"
    return "Noted; I'll follow that when I code it."


def apply(said: str) -> str:
    """Merge a finished, checked job into the running code: only on the user's word."""
    if _job.get("state") != "done":
        return "There's no finished change to apply."
    if not re.search(r"\b(apply|merge|install|yes)\b", said or "", re.I):
        return "I need you to say apply it yourself before I change my running code."
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        return "My running code has uncommitted changes, so I won't merge over them."
    _git(
        "merge",
        "--no-ff",
        "-qm",
        f"Apply self-dev: {_job['request'][:60]}",
        _job["branch"],
    )
    _job["state"] = "applied"
    _job["ended"] = time.time()
    _save()
    try:  # every change goes in EDITH's own change log, so it can tell you about it
        from edith.server import self_report

        self_report.record(
            _job["request"][:80],
            f"Built and checked by my own self-development: {_job['request']}",
        )
    except Exception:
        pass
    return "Applied to my running code. Say restart yourself to load it."


def stop() -> str:
    stopped_any: list[str] = []
    if _job and _job.get("state") not in ("done", "failed", "stopped"):
        _job["state"] = "stopped"
        if p := _job.pop("proc", None):
            _kill(p)
        stopped_any.append(f"The work so far stays on branch {_job['branch']}.")
    if _test.get("state") == "running":
        _test["state"] = "stopped"
        if tp := _test.pop("proc", None):
            _kill(tp)
        stopped_any.append("Self test stopped.")
    if not stopped_any:
        return "Nothing is running."
    return "Stopped. " + " ".join(stopped_any)


REPORT = HOME / "last-self-test.txt"
_test: dict[str, Any] = {}  # the running or last self-test


def _last_total() -> int:
    """Checks in the last run: the yardstick for a real percentage."""
    try:
        return int(re.search(r"(\d+) checks", REPORT.read_text("utf-8"))[1])
    except (OSError, TypeError):
        return 0


def selftest() -> str:
    """Run the quick regression check on the running code; progress and a report."""
    if _test.get("state") == "running":
        return test_line()
    _test.clear()
    _test.update(
        state="running", at=time.time(), done=0, failed=[], section="start", checks=[]
    )
    _test["total"] = _last_total()

    def work() -> None:
        lines: list[str] = []
        try:
            proc = subprocess.Popen(
                [str(REPO / ".venv" / "Scripts" / "python.exe"), "-u"]
                + ["scripts/regress.py", "--quick"],
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            _test["proc"] = proc
            for line in proc.stdout or []:
                lines.append(line.rstrip())
                item = line.strip()
                if item.startswith(("PASS", "FAIL")):
                    _test["done"] += 1
                    _test["checks"].append(
                        {
                            "name": item[4:].strip().split("  ")[0],
                            "ok": item.startswith("PASS"),
                            "section": _test["section"],
                        }
                    )
                    if item.startswith("FAIL"):
                        _test["failed"].append(item[4:].strip())
                elif item and not line.startswith(" "):
                    _test["section"] = item  # "Sanity", "Live (running EDITH)"
            ok = proc.wait() == 0
        except Exception as exc:
            ok = False
            _test["failed"].append(f"could not run: {exc}")
        took = time.time() - _test["at"]
        _test.update(state="passed" if ok else "failed", took=took, end=time.time())
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(
            f"Self test {time.ctime()}: {_test['done']} checks, "
            f"{len(_test['failed'])} failed, {took:.0f} s\n\n" + "\n".join(lines),
            encoding="utf-8",
        )
        _say(test_line())

    threading.Thread(target=work, daemon=True, name="self-test").start()
    total = _test["total"]
    return (
        f"Running my regression checks now, about {total} of them; "
        "ask me for the progress any time."
        if total
        else "Running my regression checks now; ask me for the progress any time."
    )


def test_line() -> str:
    """The self-test in one spoken sentence: progress while running, then the report."""
    if not _test:
        return ""
    t, done, bad = _test, _test["done"], _test["failed"]
    if t["state"] == "running":
        pct = f", about {min(99, 100 * done // t['total'])}%" if t["total"] else ""
        return (
            f"My self test is running: {done} checks done{pct}, now on "
            f"{t['section']}, {time.time() - t['at']:.0f} seconds in."
        )
    if t["state"] == "passed":
        return (
            f"Self test passed: all {done} checks good in {t['took']:.0f} seconds "
            "(lint, format, types, imports, and the live server). "
            "Say show the report to see every check."
        )
    return (
        f"Self test failed: {len(bad)} of {done} checks failed: "
        f"{'; '.join(bad[:3])}. Say show the report to see every check."
    )


def checklist() -> str:
    """What the self test checks, from the last run (or the script's groups)."""
    groups: dict[str, list[str]] = {}
    section = ""
    try:
        for line in REPORT.read_text("utf-8").splitlines()[2:]:
            item = line.strip()
            if item.startswith(("PASS", "FAIL")):
                name = re.sub(r"\s+@ \w+.*|^GET ", "", item[4:].strip().split("  ")[0])
                groups.setdefault(section, []).append(name)
            elif item and not line.startswith(" ") and item != "ALL GOOD":
                section = re.sub(r"\s*\(.*\)", "", item)
    except OSError:
        pass
    if not groups:
        return (
            "My self test checks GitHub CI, then lint, formatting, TypeScript types "
            "and imports, then the live server: health, the HUD, its endpoints, the "
            "security guards, the brain and the voice. Say run it to start."
        )
    total = sum(len(v) for v in groups.values())
    parts = [f"{k}: {', '.join(v)}" for k, v in groups.items()]
    return (
        f"I run {total} checks in {len(groups)} groups. "
        + ". ".join(parts)
        + ". Say run the self test to start."
    )


_health: dict[str, Any] = {}  # the last system check


def _room(free: float, enough: float, trouble: float) -> float:
    """100 with *enough* free, 0 at *trouble*, in between a straight line. Health is
    "is anything wrong", not "how empty is the PC": a full-ish disk or a busy moment is
    fine until it starts to hurt."""
    return max(0.0, min(100.0, 100 * (free - trouble) / (enough - trouble)))


def memory_users(limit: int = 3) -> list[tuple[str, float]]:
    """The programs using the most memory, biggest first: (name, GB). All of EDITH's own
    processes (server, voice, HUD) count as one, so she can't hide behind the others."""
    import psutil

    from edith.server.app_tracker import _NAMES

    used: dict[str, float] = {}
    for proc in psutil.process_iter(["name", "memory_info"]):
        info = proc.info
        if not info["name"] or info["memory_info"] is None:
            continue
        exe = info["name"].lower().removesuffix(".exe")
        name = _NAMES.get(exe, info["name"].removesuffix(".exe"))
        if exe in ("python", "pythonw", "node", "msedge", "edith"):
            try:
                line = " ".join(proc.cmdline()).lower()
            except (psutil.Error, OSError):
                line = ""
            if "edith" in line or "e.d.i.t.h" in line:
                name = "EDITH"
        used[name] = used.get(name, 0.0) + info["memory_info"].rss / 2**30
    if "svchost" in used:
        used["Windows services"] = used.pop("svchost")
    system = {"System", "System Idle Process", "Registry", "Memory Compression"}
    system.add("MemCompression")  # squeezed pages of other programs, not a program
    rows = [(n, gb) for n, gb in used.items() if n not in system]
    return sorted(rows, key=lambda r: r[1], reverse=True)[:limit]


def syscheck() -> str:
    """Score the PC and EDITH itself (0-100 each) and say the weakest spot."""
    import psutil

    from edith.server import edith_brain

    st = edith_brain.machine_stats(sample=0.5)
    items = [
        ("CPU", _room(100 - st["cpu"], 30, 0), f"{st['cpu']:.0f}% busy"),
        (
            "Memory",
            _room(100 - 100 * st["ram_used"] / st["ram_total"], 25, 3),
            f"{st['ram_used']} of {st['ram_total']} GB used",
        ),
    ]
    if gpu := st.get("gpu"):
        items.append(
            ("GPU", _room(100 - gpu["util"], 10, 0), f"{gpu['util']:.0f}% busy")
        )
        items.append(
            (
                "GPU memory",
                _room(100 - 100 * gpu["vram_used"] / gpu["vram_total"], 10, 0),
                f"{gpu['vram_used']} of {gpu['vram_total']} GB used",
            )
        )
    disk = psutil.disk_usage(Path.home().anchor)
    free_gb = disk.free / 2**30
    items.append(("Disk", _room(free_gb, 20, 2), f"{free_gb:.0f} GB free"))
    if (bat := psutil.sensors_battery()) is not None:
        level = 100 if bat.power_plugged else _room(bat.percent, 30, 5)
        plugged = ", charging" if bat.power_plugged else ""
        items.append(("Battery", level, f"{bat.percent:.0f}% charged{plugged}"))
    try:  # check configured cloud API pool first, then OmniRoute if no direct keys
        score, detail = edith_brain.brain_health_summary()
        if score > 0:
            items.append(("Brain link", score, detail))
        else:
            import httpx

            if httpx.get(f"{OMNIROUTE}/v1/models", timeout=3).status_code >= 500:
                raise RuntimeError  # any answer (even 401: needs a key) means it's up
            items.append(("Brain link", 100, "OmniRoute up"))
    except Exception:
        items.append(("Brain link", 0, "No cloud API key & OmniRoute down"))
    if ms := st["reply_ms"]:
        items.append(
            (
                "Brain speed",
                max(0, min(100, 100 - (ms - 1500) / 100)),
                f"{ms / 1000:.1f} s",
            )
        )
    if _test.get("done") and _test["state"] != "running":
        ok = sum(c["ok"] for c in _test.get("checks", [])) or (
            _test["done"] - len(_test["failed"])
        )
        items.append(("Self test", 100 * ok / _test["done"], _test["state"]))
    scored = [
        {"name": n, "score": round(max(0, min(100, v))), "detail": d}
        for n, v, d in items
    ]
    overall = round(sum(i["score"] for i in scored) / len(scored))
    _health.clear()
    _health.update(score=overall, items=scored, at=time.time())
    weak = min(scored, key=lambda i: i["score"])
    memory = next(i for i in scored if i["name"] == "Memory")
    if memory["score"] < 60:
        try:
            top = ", ".join(f"{n} {gb:.1f} GB" for n, gb in memory_users())
        except Exception:  # a detail: never let it spoil the check
            top = ""
        if top:
            memory["detail"] += f"; using the most: {top}"
    return (
        f"System check: {overall}% healthy across {len(scored)} checks. "
        + (
            f"Weakest is {weak['name'].lower()}, scoring {weak['score']} out of 100: "
            f"{weak['detail']}."
            if weak["score"] < 60
            else "Everything looks good."
        )
        + " The details are on the System panel."
    )


def activity() -> str:
    """What EDITH is doing in the background right now, for its own prompt."""
    parts = []
    # A job that failed or was applied is news for an hour, not for days.
    ended = _job.get("state") in ("failed", "applied")
    old = time.time() - _job.get("ended", _job.get("at", 0)) > 3600
    if _job.get("state") and not (ended and old):
        parts.append(
            f"Self-dev job '{_job.get('request', '')[:80]}' is {_job['state']}"
            + (f" ({_job['error']})" if _job.get("error") else "")
            + "."
        )
    if _test and (_test["state"] == "running" or time.time() - _test["end"] < 3600):
        parts.append(test_line())
    return " ".join(parts)


def waiting() -> bool:
    return _job.get("state") == "awaiting_go"


def board() -> dict[str, Any]:
    """Self test and system check, for the HUD."""
    test = {k: v for k, v in _test.items() if k != "failed"} if _test else None
    return {"test": test, "health": _health or None}


def status() -> dict[str, Any]:
    keys = (
        "id",
        "request",
        "state",
        "branch",
        "plan",
        "review",
        "checks",
        "questions",
        "error",
    )
    out = {k: _job[k] for k in keys if k in _job}
    out["enabled"] = enabled()
    return out


def run(name: str, args: dict[str, Any], said: str) -> str:
    action = args.get("action")
    if action == "start":
        return start(str(args.get("request") or said)[:500])
    if action == "clarify":
        return clarify(str(args.get("request") or said)[:500])
    if action == "go":
        return go(said)
    if action == "apply":
        return apply(said)
    if action == "note":
        return note(str(args.get("request") or said))
    if action == "stop":
        return stop()
    if action == "test":
        return selftest()
    if action == "list":
        return checklist()
    if action == "syscheck":
        return syscheck()
    if action == "report" and REPORT.exists():
        os.startfile(REPORT)  # our own report file, in Notepad
        return test_line() or "Opened my last self-test report."
    return activity() or "Nothing is running right now."


_load()
