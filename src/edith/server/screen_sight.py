"""EDITH's eyes on the PC screen: see it clearly and find things on it exactly.

Before, "read the screen" only worked with a local model that wasn't installed, and
pointing only worked for controls Windows itself could name, so EDITH guessed.

Now, to find what the user named ("click kolloywood hits"), it tries, in order:
1. Windows' own list of controls (UI Automation), by name: exact, instant.
2. Text on screen, read by Windows' built-in OCR (no download): exact pixel boxes for
   any visible words, even in apps that hide their controls (Electron, games, players).
   Spoken words are matched loosely ("kolloywood" finds "Kollywood").
3. Numbered tags over every clickable control, and a vision model names the tag
   ("set of marks").
4. The vision model gives a box directly, then looks again at a zoomed-in crop
   around it, to land on small targets.
It says it couldn't find it rather than guess: nothing is clicked without a match.

Coordinates: everything is in real screen pixels across all monitors (the server is
per-monitor DPI aware via uiautomation), so pictures and clicks line up on scaled
displays and on second screens.

Privacy: a picture is only taken when the user asks about the screen or to click by
sight, and never while a password box is on screen. EDITH_SCREEN_VISION=local keeps
pictures on the PC (needs Ollama); the default sends them to the user's own vision
provider (Gemini, then NVIDIA) only when there's no local model.
"""

from __future__ import annotations

import base64
import difflib
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

logger = logging.getLogger(__name__)


def ensure_dpi_aware() -> None:
    """Real pixels everywhere: UI Automation rects, screenshots and the mouse must share
    one coordinate space, or clicks land off by the display scale (125%, 150%).
    Per-monitor aware V2; only the first call in a process counts."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if not u32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(-4)
        ):  # PER_MONITOR_AWARE_V2
            ctypes.windll.shcore.SetProcessDpiAwareness(
                2
            )  # already set (fine) or older Windows
    except Exception:
        pass


ensure_dpi_aware()


class Hit(NamedTuple):
    x: int  # screen point to click
    y: int
    how: str  # "ocr", "marks", "vision"
    score: float  # 0..1
    text: str = ""


# -- screen capture ---------------------------------------------------------------


def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of all monitors together, in real pixels."""
    import ctypes

    m = ctypes.windll.user32.GetSystemMetrics
    left, top = m(76), m(77)  # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
    return (
        left,
        top,
        left + m(78),
        top + m(79),
    )  # SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN


def clamp(
    box: tuple[int, int, int, int], screen: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    l, t, r, b = box
    sl, st, sr, sb = screen
    return max(l, sl), max(t, st), min(r, sr), min(b, sb)


def grab(box: tuple[int, int, int, int] | None = None):
    """A picture of *box* (screen coordinates; default: every monitor). Returns
    (image, (left, top)) so pixel (x, y) in it is screen point (left + x, top + y)."""
    from PIL import ImageGrab

    screen = virtual_screen()
    box = clamp(box or screen, screen)
    # all_screens + a bbox in screen coordinates: Pillow maps it onto the virtual
    # screen itself (whose origin can be negative: a monitor left of the main one).
    img = ImageGrab.grab(bbox=box, all_screens=True)
    STATS["taken"] += 1
    rgb = img.convert("RGB")
    img.close()
    return rgb, (box[0], box[1])


# -- screenshot hygiene -----------------------------------------------------------
# EDITH never keeps a screenshot: pictures live in memory and any file written for OCR
# is deleted (permanently, not to the Recycle Bin) as soon as it is read. After every
# task that took screenshots a sweep also removes any of EDITH's screenshot files left
# behind (a crash, an older version) from the Temp folder and from the Recycle Bin, and
# frees the memory. Only EDITH's own screenshot files are ever touched.

SHOT_FILES = (
    "edith_ocr_*.png",
    "edith_screen_*.png",
    "edith_shot_*.png",
    "edith_shot_*.jpg",
)
# files from one-off OCR debugging on 2026-12-18 (exact names, in Temp only)
OLD_DEBUG_FILES = ("edith_ocr_dbg.png", "dbg_a.png", "dbg_b.png", "dbg_full.png")
SWEEP_AFTER = 3  # a task that took more than this many screenshots is always swept
STATS: dict[str, int] = {"taken": 0}


def _is_ours(name: str) -> bool:
    import fnmatch

    low = name.lower()
    return (
        any(fnmatch.fnmatch(low, pat) for pat in SHOT_FILES) or low in OLD_DEBUG_FILES
    )


def _recycled_name(info: bytes) -> str:
    """Original file name from a Recycle Bin $I record (Windows Vista+ format)."""
    import struct

    if len(info) < 28:
        return ""
    version = struct.unpack_from("<q", info, 0)[0]
    if version == 2:  # Windows 10+: length-prefixed UTF-16 path
        n = struct.unpack_from("<i", info, 24)[0]
        raw = info[28 : 28 + max(0, n) * 2]
    else:  # Vista-8.1: fixed 520-byte UTF-16 path
        raw = info[24 : 24 + 520]
    path = raw.decode("utf-16-le", "ignore").split("\x00", 1)[0]
    return path.replace("/", "\\").rsplit("\\", 1)[-1]


def _purge_recycle_bin(roots: list[Path] | None = None) -> int:
    """Delete EDITH's screenshot files from the Recycle Bin(s): only items whose
    original name is one of EDITH's own (each $I record + its $R content)."""
    import shutil
    import string

    if roots is None:
        if sys.platform != "win32":
            return 0
        roots = [
            Path(f"{d}:\\$Recycle.Bin")
            for d in string.ascii_uppercase
            if Path(f"{d}:\\").exists()
        ]
    n = 0
    for root in roots:
        try:
            bins = [b for b in root.iterdir() if b.is_dir()]
        except OSError:
            continue
        for b in bins:
            try:
                infos = list(b.glob("$I*"))
            except OSError:  # another user's bin
                continue
            for info in infos:
                try:
                    if not _is_ours(_recycled_name(info.read_bytes())):
                        continue
                    content = info.with_name("$R" + info.name[2:])
                    if content.is_dir():
                        shutil.rmtree(content, ignore_errors=True)
                    elif content.exists():
                        content.unlink()
                    info.unlink()
                    n += 1
                except OSError:
                    continue
    return n


def cleanup(temp: Path | None = None, recycle_bin: bool = True) -> int:
    """Permanently delete EDITH's leftover screenshot files (Temp + Recycle Bin)."""
    temp = temp or Path(tempfile.gettempdir())
    n = 0
    try:
        for f in temp.iterdir():
            if f.is_file() and _is_ours(f.name):
                try:
                    f.unlink()  # permanent: unlink never goes through the Recycle Bin
                    n += 1
                except OSError:
                    pass
    except OSError:
        pass
    if recycle_bin:
        n += _purge_recycle_bin()
    return n


def after_task() -> None:
    """A task ended: sweep its screenshots away and give their memory back."""
    import gc

    taken, STATS["taken"] = STATS["taken"], 0
    if not taken:
        return
    removed = cleanup()
    gc.collect()  # the pictures (a few MB each) go now, not whenever Python gets to it
    logger.warning(
        "Screenshots: %d taken in that task%s; %d leftover file%s deleted",
        taken,
        " (more than %d)" % SWEEP_AFTER if taken > SWEEP_AFTER else "",
        removed,
        "" if removed == 1 else "s",
    )


def jpeg_b64(img, max_side: int = 1600, quality: int = 85) -> tuple[str, float]:
    """Base64 JPEG of *img*, shrunk so its long side is at most max_side; and the scale."""
    k = min(1.0, max_side / max(img.size))
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode(), k


# -- OCR (Windows' built-in engine, through Windows PowerShell 5.1) -----------------

_OCR_PS1 = r"""
param([string]$Paths)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
  $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $null = $task.Wait(-1); $task.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {  # e.g. en-IN has no recogniser of its own: try English, then any
  $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US')) }
if ($null -eq $engine) {
  $first = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Select-Object -First 1
  if ($first) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($first) } }
if ($null -eq $engine) { exit }
$i = 0
foreach ($Path in $Paths.Split('|')) {
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  $lines = foreach ($line in $result.Lines) {
    $words = foreach ($w in $line.Words) { $r = $w.BoundingRect
      [ordered]@{ t = $w.Text; x = [int]$r.X; y = [int]$r.Y; w = [int]$r.Width; h = [int]$r.Height } }
    [ordered]@{ text = $line.Text; words = @($words) } }
  $stream.Dispose()
  $json = if ($lines) { ConvertTo-Json -Depth 5 -Compress @($lines) } else { '[]' }
  "IMG$i $json"
  $i++
}
"""


class Word(NamedTuple):
    text: str
    x: int  # box in the picture's pixels
    y: int
    w: int
    h: int


def parse_ocr(raw: str) -> list[list[Word]]:
    """OCR JSON (lines of words) -> lines of Word."""
    try:  # strict=False: Windows OCR can return raw control characters (a bell, \x07)
        data = json.loads(
            raw or "[]", strict=False
        )  # that PowerShell 5.1 leaves unescaped
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for line in data or []:
        words = line.get("words") or []
        if isinstance(words, dict):
            words = [words]
        out.append(
            [
                Word(
                    str(w.get("t", "")),
                    int(w.get("x", 0)),
                    int(w.get("y", 0)),
                    int(w.get("w", 0)),
                    int(w.get("h", 0)),
                )
                for w in words
            ]
        )
    return [ln for ln in out if ln]


MAX_OCR_SIDE = (
    2600  # Windows' OCR refuses bigger pictures (OcrEngine.MaxImageDimension)
)


def tiles(
    width: int, height: int, scale: float, overlap: int = 48
) -> list[tuple[int, int, int, int]]:
    """Boxes covering a width x height picture so each, enlarged by *scale*, fits the
    OCR size limit; neighbours overlap so a word on a seam is whole in one of them."""
    side = max(200, int(MAX_OCR_SIDE / scale))
    out = []
    for top in range(0, height, side - overlap):
        for left in range(0, width, side - overlap):
            out.append((left, top, min(width, left + side), min(height, top + side)))
            if left + side >= width:
                break
        if top + side >= height:
            break
    return out


def ocr(img, upscale: float = 2.0) -> list[list[Word]]:
    """Words on the picture with their boxes (in the picture's pixels). Windows only;
    [] if OCR isn't available. Small UI text reads far better at 2x; big pictures are
    read in tiles (one PowerShell run for all of them)."""
    if sys.platform != "win32":
        return []
    exe = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    tmp = Path(tempfile.gettempdir())
    script = tmp / "edith_ocr.ps1"
    if not script.exists() or script.read_text(encoding="utf-8") != _OCR_PS1:
        script.write_text(_OCR_PS1, encoding="utf-8")
    boxes = tiles(img.width, img.height, upscale)
    pics = []
    for i, (l, t, r, b) in enumerate(boxes):
        part = img.crop((l, t, r, b))
        if upscale != 1:
            part = part.resize(
                (round(part.width * upscale), round(part.height * upscale))
            )
        pic = tmp / f"edith_ocr_{os.getpid()}_{i}.png"
        part.save(pic)
        pics.append(pic)
    try:
        p = subprocess.run(
            [
                str(exe),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Paths",
                "|".join(str(x) for x in pics),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("OCR failed: %s", exc)
        return []
    finally:
        for pic in pics:
            try:
                pic.unlink()
            except OSError:
                pass
    if p.returncode != 0:
        logger.warning("OCR failed: %s", (p.stderr or "")[-300:])
        return []
    return merge_tiles(p.stdout, boxes, upscale)


def merge_tiles(
    stdout: str, boxes: list[tuple[int, int, int, int]], upscale: float
) -> list[list[Word]]:
    """The script's 'IMG<i> <json>' lines -> lines of words in the whole picture's pixels."""
    out: list[list[Word]] = []
    for row in (stdout or "").splitlines():
        m = re.match(r"IMG(\d+) (.*)", row.strip())
        if not m or int(m.group(1)) >= len(boxes):
            continue
        l, t = boxes[int(m.group(1))][:2]
        for ln in parse_ocr(m.group(2)):
            out.append(
                [
                    Word(
                        w.text,
                        l + round(w.x / upscale),
                        t + round(w.y / upscale),
                        round(w.w / upscale),
                        round(w.h / upscale),
                    )
                    for w in ln
                ]
            )
    return out


# -- matching what was said to what is on screen ----------------------------------

_FILLER = re.compile(
    r"\b(the|a|an|on|button|link|tab|icon|option|item|named|called|playlist|song|video|menu)\b",
    re.I,
)


def _norm(s: str) -> str:
    return (
        re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split()
        and " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())
        or ""
    )


def similarity(said: str, seen: str) -> float:
    """0..1: how well the spoken target matches on-screen text, forgiving speech-to-text
    misspellings ("kolloywood hits" ~ "Kollywood Hits")."""
    a, b = _norm(said), _norm(seen)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    whole = difflib.SequenceMatcher(None, a, b).ratio()
    aw, bw = a.split(), b.split()
    # every spoken word should have a close word on screen (order-free)
    per = [max(difflib.SequenceMatcher(None, x, y).ratio() for y in bw) for x in aw]
    words = sum(per) / len(per)
    extra = max(
        0, len(bw) - len(aw)
    )  # long lines that merely contain the words score lower
    return max(whole, words - 0.04 * extra)


def find_text(
    lines: list[list[Word]],
    target: str,
    origin: tuple[int, int] = (0, 0),
    min_score: float = 0.78,
) -> list[Hit]:
    """On-screen text matching *target*, best first (screen coordinates). Considers
    every run of consecutive words in a line as long as the target."""
    want = _norm(_FILLER.sub(" ", target)) or _norm(target)
    n = max(1, len(want.split()))
    hits: list[Hit] = []
    for ln in lines:
        for size in {n, n + 1, max(1, n - 1)}:
            for i in range(0, max(1, len(ln) - size + 1)):
                run = ln[i : i + size]
                text = " ".join(w.text for w in run)
                s = similarity(want, text)
                if s >= min_score:
                    x0 = min(w.x for w in run)
                    y0 = min(w.y for w in run)
                    x1 = max(w.x + w.w for w in run)
                    y1 = max(w.y + w.h for w in run)
                    hits.append(
                        Hit(
                            origin[0] + (x0 + x1) // 2,
                            origin[1] + (y0 + y1) // 2,
                            "ocr",
                            round(s, 3),
                            text,
                        )
                    )
    hits.sort(key=lambda h: -h.score)
    # one hit per place
    out: list[Hit] = []
    for h in hits:
        if all(abs(h.x - o.x) > 8 or abs(h.y - o.y) > 8 for o in out):
            out.append(h)
    return out


# -- vision model ------------------------------------------------------------------

_BOX = re.compile(
    r"\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]"
)


def parse_box(text: str) -> tuple[float, float, float, float] | None:
    """Gemini's box_2d [ymin, xmin, ymax, xmax] on a 0-1000 scale -> (x0, y0, x1, y1)
    as fractions of the picture; None for NONE or anything unusable."""
    if (
        not text
        or re.search(r"\bnone\b|not (found|visible|present)", text, re.I)
        and not _BOX.search(text)
    ):
        return None
    m = _BOX.search(text)
    if not m:
        return None
    ymin, xmin, ymax, xmax = (float(v) for v in m.groups())
    if not (0 <= ymin < ymax <= 1000 and 0 <= xmin < xmax <= 1000):
        return None
    return xmin / 1000, ymin / 1000, xmax / 1000, ymax / 1000


def _providers() -> list[tuple[str, str, str, str]]:
    """(name, chat URL, key, model) for vision, best first: Gemini, NVIDIA NIM,
    then OpenRouter's free vision & omni models. EDITH_SCREEN_MODEL picks Gemini."""
    from edith.server.cloud_router import _load_keys

    keys = _load_keys()
    out = []
    if key := (os.environ.get("GEMINI_API_KEY") or keys.get("GEMINI_API_KEY")):
        # Flash-Lite: the free tier allows far more requests a day than 3.8 Flash, and
        # it supports Gemini's screen tools. EDITH_SCREEN_MODEL=gemini-3.8-flash for more.
        out.append(
            (
                "gemini",
                "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                key,
                os.environ.get("EDITH_SCREEN_MODEL", "gemini-3.5-flash-lite"),
            )
        )
    if key := (os.environ.get("NVIDIA_API_KEY") or keys.get("NVIDIA_API_KEY")):
        for model in (
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
        ):
            out.append(
                (
                    "nvidia",
                    "https://integrate.api.nvidia.com/v1/chat/completions",
                    key,
                    model,
                )
            )
    if key := (os.environ.get("OPENROUTER_API_KEY") or keys.get("OPENROUTER_API_KEY")):
        for model in (
            "nvidia/nemotron-3.5-super-vl:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "google/gemma-4-31b-it:free",
            "openrouter/free",
        ):
            out.append(
                (
                    "openrouter",
                    "https://openrouter.ai/api/v1/chat/completions",
                    key,
                    model,
                )
            )
    return out


def _provider_headers(name: str, key: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {key}"}
    if name == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/edith-ai/edith"
        headers["X-Title"] = "E.D.I.T.H"
    return headers


def _selected_providers(only: str = "") -> list[tuple[str, str, str, str]]:
    all_p = _providers()
    if not only:
        return all_p
    matched = [p for p in all_p if p[0] == only]
    # Keep Gemini strict when configured; if the user only has OpenRouter/NVIDIA,
    # fall back cleanly so control pointing still works instead of returning "".
    return matched if matched else all_p


_DOWN: dict[str, float] = {}  # model -> when it last failed (skipped for a while)


def _vision_body(
    name: str,
    model: str,
    frames_b64: list[str],
    prompt: str,
    max_tokens: int,
    stream: bool = False,
) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    total = len(frames_b64)
    for idx, b64 in enumerate(frames_b64, 1):
        if total > 1:
            label = "Current frame:" if idx == total else f"Frame {idx} (earlier):"
            content.append({"type": "text", "text": label})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }
        )
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": content}],
    }
    if stream:
        body["stream"] = True
    if name == "nvidia":
        body["reasoning_effort"] = "none"
    return body


def ask_vision_frames(
    frames_b64: list[str], prompt: str, max_tokens: int = 300, only: str = ""
) -> str:
    """One or more ordered frames + one question to the first vision model that answers."""
    import httpx

    frames = [f for f in frames_b64 if f]
    if not frames:
        return ""
    for name, url, key, model in _selected_providers(only):
        if time.time() - _DOWN.get(model, 0) < 120:
            continue
        body = _vision_body(name, model, frames, prompt, max_tokens, stream=False)
        try:
            r = httpx.post(
                url, headers=_provider_headers(name, key), json=body, timeout=25
            )
            r.raise_for_status()
            out = (r.json()["choices"][0]["message"].get("content") or "").strip()
            if out:
                return out
        except Exception as exc:  # next provider; never log the key or the picture
            _DOWN[model] = time.time()
            logger.warning("Screen vision %s failed: %s", model, type(exc).__name__)
    return ""


def ask_vision_frames_stream(
    frames_b64: list[str], prompt: str, max_tokens: int = 400, only: str = ""
):
    """Stream text tokens for one or more ordered frames via SSE."""
    import httpx

    frames = [f for f in frames_b64 if f]
    if not frames:
        return
    for name, url, key, model in _selected_providers(only):
        if time.time() - _DOWN.get(model, 0) < 120:
            continue
        body = _vision_body(name, model, frames, prompt, max_tokens, stream=True)
        emitted = False
        try:
            with httpx.stream(
                "POST",
                url,
                headers=_provider_headers(name, key),
                json=body,
                timeout=25,
            ) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    chunk = json.loads(raw)
                    delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get(
                        "content"
                    ) or ""
                    if delta:
                        emitted = True
                        yield delta
            if emitted:
                return
        except Exception as exc:
            if emitted:
                return
            _DOWN[model] = time.time()
            logger.warning(
                "Screen vision stream %s failed: %s", model, type(exc).__name__
            )


def ask_vision(b64: str, prompt: str, max_tokens: int = 300, only: str = "") -> str:
    """One picture + one question to the first vision model that answers."""
    return ask_vision_frames([b64], prompt, max_tokens=max_tokens, only=only)


_BOX_PROMPT = (
    'This is a screenshot{where}. Find exactly this on it: "{t}". '
    'Return only JSON: [{{"box_2d": [ymin, xmin, ymax, xmax], "label": "<the text or a short name of what you found>"}}] '
    "with coordinates normalized to 0-1000. If it is not clearly visible, return [] and nothing else. Never guess."
)
_MARKS_PROMPT = (
    "Small numbered red tags mark the clickable things in this screenshot{where}. "
    'Which tag number is on: "{t}"? Reply with only the number, or NONE if it isn\'t clearly there.'
)


_JUDGE = (
    'Is the centre of the red crosshair exactly on "{t}" (the thing itself, visible and '
    "not covered or greyed out)? Answer only YES or NO."
)


def judge(img, origin: tuple[int, int], hit: Hit, target: str) -> bool:
    """Ground-then-judge: mark the proposed point on a zoomed crop and ask a separate
    yes/no question before clicking (raised grounding scores 56 -> 76 across 15 models
    in ClickWise, 2026). Text found by OCR needs no judge: its pixels are exact."""
    from PIL import ImageDraw

    px, py = hit.x - origin[0], hit.y - origin[1]
    half = 200
    l, t = max(0, px - half), max(0, py - half)
    crop = img.crop(
        (l, t, min(img.width, px + half), min(img.height, py + half))
    ).copy()
    d = ImageDraw.Draw(crop)
    cx, cy = px - l, py - t
    for r in (14, 15):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(255, 0, 0))
    d.line((cx - 22, cy, cx + 22, cy), fill=(255, 0, 0), width=2)
    d.line((cx, cy - 22, cx, cy + 22), fill=(255, 0, 0), width=2)
    b64, _ = jpeg_b64(crop, 800)
    said = ask_vision(b64, _JUDGE.format(t=target), max_tokens=5, only="gemini")
    return said.strip().upper().startswith("Y")


def vision_box(
    img, origin: tuple[int, int], target: str, where: str = ""
) -> Hit | None:
    """The vision model's box for *target*, refined on a zoomed crop around it."""
    b64, _k = jpeg_b64(img, 1600)
    said = ask_vision(b64, _BOX_PROMPT.format(t=target, where=where), only="gemini")
    box = parse_box(said)
    if box is None:
        return None
    x0, y0, x1, y1 = (
        box[0] * img.width,
        box[1] * img.height,
        box[2] * img.width,
        box[3] * img.height,
    )
    # Look again, zoomed: a crop 3x the box (at least 240 px) around it, at full detail.
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    half_w, half_h = max(120, (x1 - x0) * 1.5), max(120, (y1 - y0) * 1.5)
    cl, ct = max(0, int(cx - half_w)), max(0, int(cy - half_h))
    cr, cb = min(img.width, int(cx + half_w)), min(img.height, int(cy + half_h))
    crop = img.crop((cl, ct, cr, cb))
    zb64, _ = jpeg_b64(crop, 1024)
    fine = parse_box(
        ask_vision(
            zb64,
            _BOX_PROMPT.format(t=target, where=" (a zoomed-in part of the screen)"),
            only="gemini",
        )
    )
    if fine is not None:
        x0, y0 = cl + fine[0] * crop.width, ct + fine[1] * crop.height
        x1, y1 = cl + fine[2] * crop.width, ct + fine[3] * crop.height
    label = ""
    if m := re.search(r'"label"\s*:\s*"([^"]{0,80})"', said):
        label = m.group(1)
    return Hit(
        origin[0] + round((x0 + x1) / 2),
        origin[1] + round((y0 + y1) / 2),
        "vision",
        0.8 if fine else 0.65,
        label,
    )


def marks_pick(
    img, origin: tuple[int, int], marks: list[Any], target: str, where: str = ""
) -> Hit | None:
    """Numbered tags over the window's controls; the vision model names the tag."""
    from PIL import ImageDraw, ImageFont

    if not marks:
        return None
    tagged = img.copy()
    draw, font = ImageDraw.Draw(tagged), ImageFont.load_default(size=15)
    for n, e in enumerate(marks, 1):
        # top-left corner of the control: a tag on its centre hid small icons
        x, y = e.x - e.w // 2 - origin[0], e.y - e.h // 2 - origin[1]
        tw = draw.textlength(str(n), font=font)
        draw.rectangle((x, y, x + tw + 4, y + 16), fill=(220, 0, 0))
        draw.text((x + 2, y), str(n), fill="white", font=font)
    b64, _ = jpeg_b64(tagged, 1600)
    said = ask_vision(
        b64, _MARKS_PROMPT.format(t=target, where=where), max_tokens=20, only="gemini"
    )
    m = re.search(r"\d+", said or "")
    if not m or not 1 <= int(m[0]) <= len(marks):
        return None
    e = marks[int(m[0]) - 1]
    return Hit(e.x, e.y, "marks", 0.75, e.name)


_ORDINAL = {
    "first": 0,
    "1st": 0,
    "second": 1,
    "2nd": 1,
    "third": 2,
    "3rd": 2,
    "fourth": 3,
    "4th": 3,
    "fifth": 4,
    "5th": 4,
    "last": -1,
}
_ORD_RE = re.compile(
    r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b\s*", re.I
)


def locate(
    img,
    origin: tuple[int, int],
    target: str,
    marks: list[Any] | None = None,
    where: str = "",
) -> tuple[Hit | None, list[Hit]]:
    """Where *target* is: (best hit or None, other close candidates). Text first (exact
    pixels), then tags, then the model's own box, each vision answer checked. Never a guess."""
    t0 = time.time()
    m = _ORD_RE.search(target)
    nth = _ORDINAL[m.group(1).lower()] if m else None
    bare = _ORD_RE.sub("", target).strip() if m else target
    hits = find_text(ocr(img), bare, origin)
    if hits and nth is not None:
        good = [h for h in hits if h.score >= hits[0].score - 0.05]
        good.sort(
            key=lambda h: (round(h.y / 12), h.x)
        )  # reading order: rows, then left to right
        if -len(good) <= nth < len(good):
            pick = good[nth]
            logger.warning(
                "Sight: OCR picked %r #%s at %s,%s", pick.text, nth, pick.x, pick.y
            )
            return pick, []
    if hits:
        best, rest = hits[0], [h for h in hits[1:] if h.score >= hits[0].score - 0.03]
        logger.warning(
            "Sight: OCR found %r at %s,%s (%.2f) in %.1f s",
            best.text,
            best.x,
            best.y,
            best.score,
            time.time() - t0,
        )
        return best, rest
    for step in (
        lambda: marks_pick(img, origin, marks or [], target, where),
        lambda: vision_box(img, origin, target, where),
    ):
        hit = step()
        if hit is None:
            continue
        if not judge(img, origin, hit, target):
            logger.warning(
                "Sight: %s proposed %s,%s for %r but the check said no",
                hit.how,
                hit.x,
                hit.y,
                target,
            )
            continue
        logger.warning(
            "Sight: %s found %r at %s,%s in %.1f s",
            hit.how,
            target,
            hit.x,
            hit.y,
            time.time() - t0,
        )
        return hit, []
    logger.warning("Sight: couldn't find %r (%.1f s)", target, time.time() - t0)
    return None, []


# -- describing the screen --------------------------------------------------------

_DESCRIBE = (
    'This is a screenshot of the user\'s PC screen. The user asks: "{q}". Answer from what is '
    "visible, exactly: read any text that matters word for word, name apps, pages, buttons and "
    "numbers precisely, and say clearly if something isn't visible. Plain text, under 90 words."
)


def locate_tracked(
    hwnd: int | None,
    target: str,
    marks: list[Any] | None = None,
    where: str = "",
    *,
    max_duration_s: float = 1.8,
    skip_single_frame_locate: bool = False,
) -> tuple[Hit | None, list[Hit]]:
    """Run an on-demand change-gated live screen burst to track and locate *target*."""
    from edith.live.screen_stream import ScreenStream

    with ScreenStream(hwnd=hwnd) as stream:
        return stream.locate_control(
            target,
            marks=marks,
            where=where,
            max_duration_s=max_duration_s,
            skip_single_frame_locate=skip_single_frame_locate,
        )


def describe(question: str, box: tuple[int, int, int, int] | None = None) -> str:
    """Answer a question about the screen (or one window) from a fresh picture."""
    img, _origin = grab(box)
    mode = os.environ.get("EDITH_SCREEN_VISION", "auto").strip().lower()
    b64, _ = jpeg_b64(img, 1920, 88)  # big enough to read UI text
    img.close()  # the picture is not kept; only its compressed copy goes to the model
    prompt = _DESCRIBE.format(q=(question or "What is on my screen?").strip()[:300])
    if mode != "local":
        if out := ask_vision(b64, prompt, max_tokens=400):
            return out
    if mode == "cloud":
        return ""
    from edith.server import vision_mode

    try:  # the local model (Ollama), if installed
        return vision_mode.look(
            b64, question, prompt=prompt, local=True, prefer="__none__"
        )
    except Exception:
        return ""


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """The visible frame of window *hwnd* (left, top, right, bottom) in real pixels,
    clipped to its monitor: only the top window is photographed, never the rest."""
    import ctypes
    import ctypes.wintypes as w

    r = w.RECT()
    try:  # DWMWA_EXTENDED_FRAME_BOUNDS: without the invisible resize border
        ok = (
            ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(
                w.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)
            )
            == 0
        )
    except Exception:
        ok = False
    if not ok and not ctypes.WinDLL("user32").GetWindowRect(
        w.HWND(hwnd), ctypes.byref(r)
    ):
        return None
    box = (r.left, r.top, r.right, r.bottom)
    mon = monitor_rect(hwnd)
    if mon:
        box = (
            max(box[0], mon[0]),
            max(box[1], mon[1]),
            min(box[2], mon[2]),
            min(box[3], mon[3]),
        )
    if box[2] - box[0] < 8 or box[3] - box[1] < 8:
        return None
    return box


def monitor_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """The monitor showing window *hwnd* (left, top, right, bottom), in real pixels."""
    import ctypes
    import ctypes.wintypes as w

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", w.DWORD),
            ("rcMonitor", w.RECT),
            ("rcWork", w.RECT),
            ("dwFlags", w.DWORD),
        ]

    u32 = ctypes.WinDLL("user32")
    u32.MonitorFromWindow.argtypes, u32.MonitorFromWindow.restype = (
        [w.HWND, w.DWORD],
        w.HMONITOR,
    )
    u32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MONITORINFO)]
    mon = u32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not mon or not u32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return None
    r = info.rcMonitor
    return r.left, r.top, r.right, r.bottom
