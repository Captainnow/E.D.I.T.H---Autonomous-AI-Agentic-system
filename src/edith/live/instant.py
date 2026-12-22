"""Zero-LLM instant commands adapted from Freefall (MIT).

Matches everyday desktop/browser requests in microseconds before calling any
model, returning structured intents that execute through EDITH's normal tools
and safety gate:

    scroll up|down [N]             -> scroll notches (with 15 s repeat memory)
    scroll up|down [half|N] page   -> page-sized scroll
    again | a little more          -> repeat last scroll (1x or 0.5x) within 15 s
    next tab | previous tab        -> ctrl+tab | ctrl+shift+tab
    zoom in | zoom out             -> ctrl+= | ctrl+-
    find | go back | go forward | reload | new tab   (only in a known browser)
    undo                           -> ctrl+z
    press <key chord>              -> press validated chord
    type <text> | type "quoted"    -> literal typing (tasky phrasing goes to LLM)
    open <app|folder|domain>       -> open app, folder, or https:// bare domain
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass

REPEAT_WINDOW_S = 15.0
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_PAGES = 10
MAX_OPEN_CHARS = 60
MAX_TYPE_CHARS = 500
PAGE_NOTCHES = 8  # ~85% of a typical desktop viewport

# Words that signal a multi-step request for the planner rather than an instant action.
_TASKY = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]",
    re.I,
)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_POLITE = re.compile(
    r"^(?:please\s+|hey\s+edith[,\s]+|edith[,\s]+|can\s+you\s+|could\s+you\s+)+",
    re.I,
)
_PLEASE_SUFFIX = re.compile(r"\s+please[.!]*$", re.I)

_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?"
    r"|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_NUM = {"a": 1, "one": 1, "1": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_PAGE_SCROLL = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(
    r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another(?:\s+one)?$",
    re.I,
)
_TAB = re.compile(
    r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I
)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(
    r"^(?:(double|right)[\s-]+)?click(?:\s+(?:here|there|it|that))?$", re.I
)
_REPEAT = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.I,
)

# Exact-phrase app shortcuts (English + Spanish). Browser-only entries only fire
# when the active/target app is a known browser so they never misfire in editors.
_SHORTCUT_PHRASES = {
    "find": (
        r"find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"
        r"|search\s+(?:on\s+)?(?:this|the)\s+page"
        r"|abr[ea]\s+(?:la\s+)?barra\s+de\s+b[uú]squeda|buscar\s+en\s+(?:la|esta)\s+p[aá]gina"
    ),
    "back": (
        r"(?:go\s+)?back|go\s+back\s+a\s+page|(?:ir\s+)?atr[aá]s"
        r"|vuelve\s+atr[aá]s|volver(?:\s+atr[aá]s)?|regresar"
    ),
    "forward": r"go\s+forward|(?:ir\s+)?adelante|avanzar",
    "reload": (
        r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?"
        r"|(?:recarga|recargar|actualiza|actualizar)(?:\s+(?:la|esta)\s+p[aá]gina)?"
    ),
    "new_tab": (
        r"(?:open\s+)?(?:a\s+)?new\s+tab|(?:abr[ea]\s+)?(?:una\s+)?nueva\s+pesta[nñ]a"
    ),
    "undo": r"undo(?:\s+(?:that|it|this))?|deshac(?:er|e)(?:\s+eso)?",
}
_SHORTCUT = re.compile(
    "^(?:"
    + "|".join(f"(?P<{name}>{rx})" for name, rx in _SHORTCUT_PHRASES.items())
    + ")$",
    re.I,
)
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab"})

_BROWSER_NAMES = frozenset(
    {
        "chrome",
        "msedge",
        "edge",
        "arc",
        "orion",
        "zen",
        "zen browser",
        "duckduckgo",
        "librewolf",
        "tor browser",
        "mullvad browser",
        "waterfox",
        "floorp",
        "vivaldi",
        "sigmaos",
        "dia",
        "comet",
        "thorium",
        "yandex",
        "whale",
        "naver whale",
        "epiphany",
        "gnome web",
        "konqueror",
    }
)
_BROWSER_FAMILY = re.compile(
    r"^(?:google\s+chrome|chromium|microsoft\s+edge|mozilla\s+firefox|firefox|safari|brave(?:\s+browser)?|opera)"
    r"(?:\s.*)?$"
)

_COMMON_TLDS = frozenset(
    {
        "com",
        "org",
        "net",
        "edu",
        "gov",
        "io",
        "ai",
        "dev",
        "app",
        "co",
        "me",
        "us",
        "uk",
        "in",
        "de",
        "fr",
        "jp",
        "gg",
        "tv",
        "xyz",
        "info",
        "biz",
        "tech",
        "cloud",
        "sh",
        "to",
        "fm",
        "ly",
    }
)
_BARE_DOMAIN = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,24})(?:[/?#][^\s]*)?$",
    re.I,
)

_MOD_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "win",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "cmd": "ctrl",
    "command": "ctrl",
}
_KEY_ALIASES = {
    "return": "enter",
    "enter": "enter",
    "esc": "esc",
    "escape": "esc",
    "tab": "tab",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "del": "delete",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "pageup": "pageup",
    "pagedown": "pagedown",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "plus": "=",
    "minus": "-",
}
_PRESS_SAFE_KEYS = frozenset(_KEY_ALIASES.values()) | frozenset(
    {f"f{i}" for i in range(1, 13)}
)
# Destructive/OS-level chords always go through the normal safety gate / model.
_DANGEROUS_CHORDS = frozenset({"ctrl+alt+delete", "ctrl+alt+del", "win+l"})


def is_browser(app: str | None) -> bool:
    """True when *app* names a known web browser."""
    if not isinstance(app, str):
        return False
    name = re.sub(r"\.exe$", "", app.strip().lower()).strip()
    # Window titles often end with " - Google Chrome" or " - Microsoft Edge".
    tail = name.rsplit(" - ", 1)[-1].rsplit(" — ", 1)[-1].strip()
    return (
        name in _BROWSER_NAMES
        or bool(_BROWSER_FAMILY.match(name))
        or tail in _BROWSER_NAMES
        or bool(_BROWSER_FAMILY.match(tail))
    )


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "\u201c" and s[-1] == "\u201d":
        return s[1:-1]
    return None


def _bare_link(target: str) -> str | None:
    """Turn a safe bare domain (e.g. ``github.com/trending``) into ``https://...``."""
    s = target.strip()
    if not s or any(c.isspace() for c in s):
        return None
    if s.startswith(("https://", "http://")):
        return s
    m = _BARE_DOMAIN.match(s)
    if m and m.group(1).lower() in _COMMON_TLDS:
        return f"https://{s}"
    return None


def _parse_chord(raw: str) -> tuple[str, ...] | None:
    parts = [p.strip().lower() for p in re.split(r"[\s+\-]+", raw.strip()) if p.strip()]
    if not parts or len(parts) > 4:
        return None
    out: list[str] = []
    for i, part in enumerate(parts):
        if i < len(parts) - 1:
            mod = _MOD_ALIASES.get(part)
            if not mod or mod in out:
                return None
            out.append(mod)
        else:
            key = _KEY_ALIASES.get(part, part)
            if len(key) == 1 and key.isascii() and (key.isalnum() or key in "=-[]/.,;"):
                out.append(key)
            elif key in _PRESS_SAFE_KEYS:
                out.append(key)
            else:
                return None
    chord = "+".join(out)
    if chord in _DANGEROUS_CHORDS:
        return None
    return tuple(out)


def _shortcut_keys(name: str) -> tuple[str, ...]:
    if name == "back":
        return ("alt", "left")
    if name == "forward":
        return ("alt", "right")
    key = {"find": "f", "reload": "r", "new_tab": "t", "undo": "z"}[name]
    return ("ctrl", key)


@dataclass(frozen=True)
class Intent:
    """Structured instant action ready to execute without an LLM call."""

    kind: str  # open | open_url | scroll | press | click | type | repeat
    text: str = ""
    keys: tuple[str, ...] = ()
    direction: str = ""  # "up" | "down" for scroll
    amount: int = 0  # scroll notches (>0)
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat multiplier: 1.0 ("again"), 0.5 ("a little more")


# Per-conversation last scroll: conv -> (monotonic_time, direction, amount).
_LAST_SCROLL: dict[str, tuple[float, str, int]] = {}


def record_scroll(
    conv: str, direction: str, amount: int, now: float | None = None
) -> None:
    """Remember the latest scroll so 'again' / 'a little more' work for 15 s."""
    t = time.monotonic() if now is None else now
    _LAST_SCROLL[conv] = (t, direction, max(1, int(amount)))


def get_last_scroll(conv: str) -> tuple[float, str, int] | None:
    return _LAST_SCROLL.get(conv)


def match(
    text: str,
    *,
    last_scroll: tuple[float, str, int] | None = None,
    now: float | None = None,
    app: str | None = None,
) -> Intent | None:
    """Match *text* against the zero-LLM instant grammar, or return ``None``."""
    if (
        not isinstance(text, str)
        or "\n" in text.strip()
        or len(text) > MAX_TYPE_CHARS + 16
    ):
        return None
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")

    # Bare web links before stripping trailing sentence dots ("Open Amazon.com.").
    if match_open := re.fullmatch(r"open\s+(.+)", request, re.I):
        rest = match_open[1].strip()
        quoted = _quoted(rest)
        candidate = quoted if quoted is not None else rest
        if quoted is not None or not any(c.isspace() for c in candidate):
            link = _bare_link(candidate)
            if (
                link is None
                and quoted is None
                and candidate.endswith(".")
                and not any(c in candidate for c in "/#?")
            ):
                link = _bare_link(candidate[:-1])
            if link:
                return Intent("open_url", text=link)

    s = request.replace("\u2019", "'").rstrip(" .!").strip()
    if not s:
        return None
    low = s.lower()
    verb_match = re.match(r"^(\S+)(?:\s+(.*))?$", s, re.S)
    if verb_match is None:
        return None
    verb = verb_match.group(1).lower()
    rest = (verb_match.group(2) or "").strip()

    # Exact-phrase shortcuts (never match quoted text like `search 'undo'`).
    if not any(q in s for q in "\"'\u201c\u201d\u2018\u00ab\u00bb"):
        normalized = unicodedata.normalize("NFC", low).lstrip("\u00a1\u00bf").strip()
        if m := _SHORTCUT.match(normalized):
            group = m.lastgroup
            if group:
                if group in BROWSER_ONLY and not is_browser(app):
                    return None
                return Intent("press", keys=_shortcut_keys(group))

    if verb == "type" and rest:
        q = _quoted(rest)
        if q is not None:
            body = q
        else:
            body = rest
            if _ARTICLE.match(body) or _TASKY.search(body):
                return None
        if (
            not body
            or len(body) > MAX_TYPE_CHARS
            or "\n" in body
            or not body.isprintable()
        ):
            return None
        return Intent("type", text=body)

    if verb == "open" and rest:
        name = re.sub(r"^(the|my)\s+", "", rest, flags=re.I).strip()
        name = re.sub(r"\s+(app|application|folder)$", "", name, flags=re.I).strip()
        if (
            not name
            or len(name) > MAX_OPEN_CHARS
            or len(name.split()) > 4
            or not _OPEN_NAME.match(name)
            or _ARTICLE.match(name)
            or _TASKY.search(name)
            or name.lower()
            in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
        ):
            return None
        return Intent("open", text=name)

    if m := _SCROLL.match(low):
        direction = m.group(1)
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            mod = m.group(3).lower()
            if "lot" in mod:
                notches = 8
            elif "bit" in mod or "little" in mod:
                notches = 1
            else:
                notches = DEFAULT_NOTCHES
        return Intent("scroll", direction=direction, amount=notches)

    if m := _PAGE_SCROLL.match(low):
        direction = m.group(1)
        if m.group(2):
            amount = max(1, PAGE_NOTCHES // 2)
        else:
            raw_n = m.group(3).lower()
            pages = _NUM.get(raw_n) if raw_n in _NUM else int(raw_n)
            if not 1 <= pages <= MAX_PAGES:
                return None
            amount = pages * PAGE_NOTCHES
        return Intent("scroll", direction=direction, amount=amount)

    if m := _PAGE_KEY.match(low):
        return Intent("scroll", direction=m.group(1), amount=PAGE_NOTCHES)

    if _ANOTHER_PAGE.match(low):
        cur_t = time.monotonic() if now is None else now
        if last_scroll and (cur_t - last_scroll[0]) <= REPEAT_WINDOW_S:
            return Intent("scroll", direction=last_scroll[1], amount=last_scroll[2])
        return Intent("scroll", direction="down", amount=PAGE_NOTCHES)

    if m := _TAB.match(low):
        if m.group(1).lower() == "next":
            return Intent("press", keys=("ctrl", "tab"))
        return Intent("press", keys=("ctrl", "shift", "tab"))

    if m := _ZOOM.match(low):
        return Intent("press", keys=("ctrl", "=" if m.group(1) == "in" else "-"))

    if verb == "press" and rest:
        chord = _parse_chord(rest)
        if chord:
            return Intent("press", keys=chord)
        return None

    if m := _CLICK.match(low):
        kind = (m.group(1) or "").lower()
        if kind == "double":
            return Intent("click", button="left", count=2)
        if kind == "right":
            return Intent("click", button="right", count=1)
        return Intent("click", button="left", count=1)

    if m := _REPEAT.match(low):
        cur_t = time.monotonic() if now is None else now
        if last_scroll and (cur_t - last_scroll[0]) <= REPEAT_WINDOW_S:
            scale = 0.5 if m.group(2) else 1.0
            amt = max(1, round(last_scroll[2] * scale))
            return Intent("repeat", direction=last_scroll[1], amount=amt, scale=scale)
        return None

    return None
