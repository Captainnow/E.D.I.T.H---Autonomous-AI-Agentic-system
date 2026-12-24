"""Standalone, on-demand change-gated live Windows screen stream.

Captures a short in-memory stream of changed window frames whenever needed to
track dynamic UIs (menus, animations, loading spinners, moving windows) and
identify controls accurately, without streaming continuously or writing pictures
to disk.

Privacy rules match the rest of EDITH live:
- Never captures or sends pixels from password fields or secrets windows.
- Static/unchanged frames are dropped locally via ``ChangeGate`` so free-tier
  OpenRouter/NVIDIA quotas are protected.
- Window bounds are tracked per sample so coordinates always map back to the
  latest window position even if the window moved or resized mid-stream.

Note on transport: OpenRouter and NVIDIA NIM expose HTTP chat completions
(discrete multimodal frames in, SSE text tokens out), not WebRTC video streams.
This module bridges that gap with a low-latency, change-gated frame burst +
SSE token streaming.
"""

from __future__ import annotations

import base64
import logging
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from edith.live.frame_gate import ChangeGate, downscale, encode_jpeg
from edith.live.perception import SECRET_TITLE

logger = logging.getLogger(__name__)

Box = tuple[int, int, int, int]
Origin = tuple[int, int]


@dataclass
class StreamFrame:
    """One kept frame in the in-memory live screen ring buffer."""

    img: Any
    b64: str
    origin: Origin
    size: tuple[int, int]
    t: float
    changed: bool
    score: float


@dataclass
class StreamBurst:
    """Summary of an on-demand live screen capture burst."""

    frames: list[StreamFrame]
    settled: bool
    window_moved: bool
    elapsed_ms: float
    private: bool = False

    @property
    def latest(self) -> StreamFrame | None:
        return self.frames[-1] if self.frames else None

    def b64_frames(self) -> list[str]:
        return [f.b64 for f in self.frames]


def _default_rect(hwnd: int) -> Box | None:
    from edith.server import screen_sight

    return screen_sight.window_rect(hwnd)


def _default_grab(box: Box | None) -> tuple[Any, Origin]:
    from edith.server import screen_sight

    return screen_sight.grab(box)


def _default_title(hwnd: int) -> str:
    try:
        import ctypes

        u32 = ctypes.WinDLL("user32")
        n = u32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return ""


def _default_foreground() -> int:
    try:
        import ctypes

        return int(ctypes.WinDLL("user32").GetForegroundWindow() or 0)
    except Exception:
        return 0


class ScreenStream:
    """On-demand change-gated Windows screen stream kept strictly in memory."""

    def __init__(
        self,
        hwnd: int | None = None,
        *,
        max_frames: int = 4,
        max_edge: int = 1280,
        quality: int = 80,
        threshold: float = 1.5,
        heartbeat_s: float = 1.5,
        interval_s: float = 0.12,
        still_s: float = 0.45,
        grab_fn: Callable[[Box | None], tuple[Any, Origin]] = _default_grab,
        rect_fn: Callable[[int], Box | None] = _default_rect,
        title_fn: Callable[[int], str] = _default_title,
        private_fn: Callable[[int], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.hwnd = hwnd
        self.max_frames = max(1, max_frames)
        self.max_edge = max_edge
        self.quality = quality
        self.interval_s = interval_s
        self.still_s = still_s
        self.gate = ChangeGate(threshold=threshold, heartbeat_s=heartbeat_s)
        self._grab = grab_fn
        self._rect = rect_fn
        self._title = title_fn
        self._private_fn = private_fn
        self._clock = clock
        self._sleep = sleep
        self._buf: deque[StreamFrame] = deque(maxlen=self.max_frames)
        self.latest_rect: Box | None = None
        self.window_moved: bool = False

    def __enter__(self) -> ScreenStream:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Drop and close all buffered images immediately."""
        for f in self._buf:
            try:
                f.img.close()
            except Exception:
                pass
        self._buf.clear()

    def is_private(self) -> bool:
        """True if the tracked window is a password box or secrets window."""
        hwnd = self.hwnd
        if hwnd is None:
            return False
        title = self._title(hwnd) or ""
        if SECRET_TITLE.search(title):
            return True
        if self._private_fn is not None:
            try:
                return bool(self._private_fn(hwnd))
            except Exception:
                return False
        return False

    def frames(self) -> list[StreamFrame]:
        return list(self._buf)

    def _current_box(self) -> Box | None:
        if not self.hwnd:
            return None
        rect = self._rect(self.hwnd)
        if rect is None:
            return None
        if self.latest_rect is not None and rect != self.latest_rect:
            self.window_moved = True
        self.latest_rect = rect
        return rect

    def step(self) -> StreamFrame | None:
        """Sample the screen once; keep the frame only if changed or on heartbeat."""
        if self.is_private():
            return None
        box = self._current_box()
        img, origin = self._grab(box)
        now = self._clock()
        keep, changed, score = self.gate.check(img, now)
        if not keep:
            try:
                img.close()
            except Exception:
                pass
            return None
        scaled = downscale(img, self.max_edge)
        b64 = base64.b64encode(encode_jpeg(scaled, quality=self.quality)).decode(
            "ascii"
        )
        if scaled is not img:
            try:
                scaled.close()
            except Exception:
                pass
        frame = StreamFrame(
            img=img,
            b64=b64,
            origin=origin,
            size=(img.width, img.height),
            t=now,
            changed=changed,
            score=score,
        )
        if len(self._buf) >= self.max_frames:
            old = self._buf[0]
            try:
                old.img.close()
            except Exception:
                pass
        self._buf.append(frame)
        return frame

    def capture_burst(
        self,
        *,
        max_duration_s: float = 2.0,
        wait_for_settle: bool = True,
    ) -> StreamBurst:
        """Run an on-demand capture loop until the window settles or time runs out."""
        t0 = self._clock()
        self.window_moved = False
        if self.is_private():
            return StreamBurst(
                [], settled=False, window_moved=False, elapsed_ms=0.0, private=True
            )

        kept_any_change = False
        last_change_t = t0
        settled = False
        while True:
            frame = self.step()
            now = self._clock()
            if frame is not None and len(self._buf) > 1 and frame.changed:
                kept_any_change = True
                last_change_t = now
            elapsed = now - t0
            if not wait_for_settle and len(self._buf) >= 1:
                break
            if wait_for_settle and self._buf and (now - last_change_t) >= self.still_s:
                settled = True
                break
            if elapsed >= max_duration_s:
                settled = not kept_any_change
                break
            self._sleep(self.interval_s)
        return StreamBurst(
            frames=self.frames(),
            settled=settled,
            window_moved=self.window_moved,
            elapsed_ms=(self._clock() - t0) * 1000.0,
        )

    def ask_stream(
        self,
        prompt: str,
        *,
        max_duration_s: float = 1.5,
        max_tokens: int = 400,
        only: str = "",
    ) -> Iterator[str]:
        """Capture a changed-frame burst and stream the vision model's answer."""
        from edith.server import screen_sight

        burst = self.capture_burst(max_duration_s=max_duration_s)
        if burst.private:
            yield "A password box or secrets window is in front, so I won't stream it."
            return
        if not burst.frames:
            return
        yield from screen_sight.ask_vision_frames_stream(
            burst.b64_frames(), prompt, max_tokens=max_tokens, only=only
        )

    def locate_control(
        self,
        target: str,
        marks: list[Any] | None = None,
        where: str = "",
        *,
        max_duration_s: float = 1.8,
        skip_single_frame_locate: bool = False,
    ) -> tuple[Any | None, list[Any]]:
        """Track the window until settled, then locate *target* on the latest frame.

        Uses OCR first (exact pixels); when OCR misses, hands the ordered burst of
        changed frames to the vision model so transient/animated UI states resolve
        more reliably, and always maps coordinates back to the latest window origin.
        When *skip_single_frame_locate* is True, only triggers vision if the burst
        captured at least 2 distinct changed frames (avoids repeating a failed static call).
        """
        from edith.server import screen_sight

        burst = self.capture_burst(max_duration_s=max_duration_s)
        if burst.private or burst.latest is None:
            return None, []
        latest = burst.latest
        if not skip_single_frame_locate:
            # First try standard OCR -> marks -> single-frame vision box + judge.
            hit, others = screen_sight.locate(
                latest.img, latest.origin, target, marks=marks, where=where
            )
            if hit is not None or others or len(burst.frames) < 2:
                return hit, others
        elif len(burst.frames) < 2:
            return None, []
        # Multi-frame fallback when the window changed/animated during tracking.
        prompt = (
            f"These are {len(burst.frames)} ordered frames from a live Windows window"
            f"{where} (the last one is the current frame). Track where the UI moved or "
            f'changed, and locate "{target}" on the CURRENT (last) frame. '
            'Return only JSON: [{"box_2d": [ymin, xmin, ymax, xmax], "label": "<name>"}] '
            "normalized to 0-1000. If not clearly visible in the current frame, return []."
        )
        said = screen_sight.ask_vision_frames(
            burst.b64_frames(), prompt, max_tokens=200
        )
        box = screen_sight.parse_box(said)
        if box is None:
            return None, []
        x0, y0, x1, y1 = (
            box[0] * latest.img.width,
            box[1] * latest.img.height,
            box[2] * latest.img.width,
            box[3] * latest.img.height,
        )
        candidate = screen_sight.Hit(
            latest.origin[0] + round((x0 + x1) / 2),
            latest.origin[1] + round((y0 + y1) / 2),
            "stream_vision",
            0.7,
            target,
        )
        if not screen_sight.judge(latest.img, latest.origin, candidate, target):
            return None, []
        return candidate, []


def main() -> None:
    """Quick standalone CLI: python -m edith.live.screen_stream [--ask ...|--target ...]."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Standalone live Windows screen stream"
    )
    parser.add_argument(
        "--hwnd", type=int, default=0, help="Window handle (0 = active)"
    )
    parser.add_argument("--ask", default="", help="Stream an answer about what changed")
    parser.add_argument("--target", default="", help="Locate a UI control on screen")
    parser.add_argument("--duration", type=float, default=2.0, help="Max burst seconds")
    args = parser.parse_args()

    hwnd = args.hwnd or _default_foreground() or None
    with ScreenStream(hwnd=hwnd) as stream:
        if args.target:
            hit, others = stream.locate_control(
                args.target, max_duration_s=args.duration
            )
            print({"hit": hit, "others": others, "frames": len(stream.frames())})
        else:
            prompt = args.ask or "Describe what is visible and anything that changed."
            for chunk in stream.ask_stream(prompt, max_duration_s=args.duration):
                print(chunk, end="", flush=True)
            print()


if __name__ == "__main__":
    main()
