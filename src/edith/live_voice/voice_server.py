"""EDITH's local cloned-voice server. Runs in .venv-voice, NOT in EDITH's own Python.

    .venv-voice\\Scripts\\python.exe src\\edith\\live_voice\\voice_server.py --port 8011

POST /tts {"text": "...", "ref": "<path to edith_ref.wav>"} -> audio/wav
GET  /health

Engines, best first: Chatterbox (exaggeration 0.35, cfg_weight 0.5, FP16 on CUDA),
then F5-TTS. The model loads on first use and is unloaded after 180 s idle
(gc.collect + torch.cuda.empty_cache), so it only holds GPU memory while EDITH talks.
Only standard-library imports at the top: this file must not need EDITH's packages.
"""

from __future__ import annotations

import argparse
import gc
import io
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("edith.voice_server")
IDLE_UNLOAD_S = 180.0


class Engine:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model = None
        self.kind = ""
        self.last_used = 0.0

    def _load(self) -> None:
        import torch

        device = "cuda" if torch.cuda.is_available() else "cpu"
        try:
            from chatterbox.tts import ChatterboxTTS

            self.model, self.kind = (
                ChatterboxTTS.from_pretrained(device=device),
                "chatterbox",
            )
        except Exception as exc:  # not installed or failed: try F5-TTS
            log.warning("Chatterbox unavailable (%s); trying F5-TTS", exc)
            from f5_tts.api import F5TTS

            self.model, self.kind = F5TTS(device=device), "f5"
        log.info("Loaded %s on %s", self.kind, device)

    def speak(self, text: str, ref: str):
        import numpy as np
        import torch

        with self.lock:
            if self.model is None:
                self._load()
            self.last_used = time.monotonic()
            if self.kind == "chatterbox":
                fp16 = torch.cuda.is_available()
                with (
                    torch.inference_mode(),
                    torch.autocast("cuda", dtype=torch.float16, enabled=fp16),
                ):
                    wav = self.model.generate(
                        text, audio_prompt_path=ref, exaggeration=0.35, cfg_weight=0.5
                    )
                audio, sr = wav.squeeze().float().cpu().numpy(), self.model.sr
            else:
                audio, sr, _ = self.model.infer(
                    ref_file=ref, ref_text="", gen_text=text
                )
            self.last_used = time.monotonic()
            return np.asarray(audio, np.float32), int(sr)

    def unload_if_idle(self) -> None:
        with self.lock:
            if (
                self.model is not None
                and time.monotonic() - self.last_used > IDLE_UNLOAD_S
            ):
                self.model, self.kind = None, ""
                gc.collect()
                try:
                    import torch

                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
                log.info("Voice model unloaded after %.0f s idle", IDLE_UNLOAD_S)


ENGINE = Engine()


def _engine_installed() -> bool:
    """PyTorch and at least one TTS engine are importable (a half-finished install has neither)."""
    from importlib.util import find_spec

    return find_spec("torch") is not None and (
        find_spec("chatterbox") is not None or find_spec("f5_tts") is not None
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            ok = _engine_installed()
            body = json.dumps({"ok": ok, "loaded": ENGINE.kind or None}).encode()
            # 503 when PyTorch or every TTS engine is missing, so callers use the online voice
            self._send(200 if ok else 503, body, "application/json")
        else:
            self._send(404, b"", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/tts" or self.client_address[0] != "127.0.0.1":
            self._send(404, b"", "text/plain")
            return
        try:
            req = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}"
            )
            text, ref = str(req["text"])[:1500], str(req["ref"])
            audio, sr = ENGINE.speak(text, ref)
            import soundfile as sf

            out = io.BytesIO()
            sf.write(out, audio, sr, format="WAV", subtype="PCM_16")
            self._send(200, out.getvalue(), "audio/wav")
        except Exception as exc:
            log.warning("TTS failed: %s", exc)
            self._send(500, str(exc).encode()[:500], "text/plain")


def _janitor() -> None:
    while True:
        time.sleep(15)
        ENGINE.unload_if_idle()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8011)
    args = ap.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    threading.Thread(target=_janitor, daemon=True).start()
    log.info("EDITH voice server on 127.0.0.1:%d", args.port)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
