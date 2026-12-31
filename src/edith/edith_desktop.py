"""EDITH desktop app: a tray icon that runs alongside the EDITH interface
and listens for "EDITH" only while the interface is active.

Run:  .venv\\Scripts\\pythonw.exe -m edith.edith_desktop --open
(the tray menu can also make it start with Windows).

Privacy by design:
- Microphone audio never leaves this PC. The wake word (openWakeWord) and
  speech-to-text (faster-whisper) both run locally. Only the sentence you say
  after "EDITH" is sent, as text, to the EDITH server on 127.0.0.1.
- After a reply EDITH listens for a follow-up for a few seconds only, so
  nearby conversation isn't transcribed and sent to the cloud.
- "Private voice" in the tray speaks with the offline Windows voice, so reply
  text isn't sent to Microsoft's online neural voice either.
- The mic pauses while the HUD page is listening (no double answers) or when
  the EDITH interface is not active, and "Listening" in the tray turns it off
  completely.
"""

from __future__ import annotations

import collections
import ctypes
import functools
import json
import logging
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

import httpx
import numpy as np

from edith import voice_id
from edith.core.paths import get_config_dir
from edith.live_voice import early_ears
from edith.live_voice.sound import LiveSound

ROOT = Path(__file__).resolve().parents[2]
HOME_DIR = get_config_dir()
KEYS = HOME_DIR / "cloud-keys.env"
SETTINGS = HOME_DIR / "desktop.json"
API = "http://127.0.0.1:8000"
HUD_PORT = 5173  # ensure_services moves API/HUD to free ports if other apps hold these
HUD = "http://localhost:5173/edith"  # vite binds IPv6 localhost; 127.0.0.1 gives a network error
SR = 16000
CHUNK = 1280  # 80 ms, openWakeWord's frame size
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

log = logging.getLogger("edith.desktop")

_DEFAULTS = {
    "listening": True,
    "private_voice": False,
    "mic": "",
    "voice": "",  # "" = EDITH voice
    "wake_threshold": 0.5,
    "follow_up_s": 15,  # genuine silence before standby
    "pause_s": 1.1,
}
_HALLUCINATION = re.compile(
    r"^\W*(thank you|thanks for watching|you|bye|\.+|okay)\W*$", re.I
)
_STOP = re.compile(
    r"^\W*(stop|wait|enough|quiet|shut up|cancel|ruko|bas|chup)\b\W*$", re.I
)
# ponytail: speech-to-text spellings of "Edith"; add more here if it misses you.
_EDITH = r"(edith|ediths|edyth|eddith|adith|idith|e\.? ?d\.? ?i\.? ?t\.? ?h\.?)"
# "edit" / "Eddie" alone are everyday words, so they only wake her after "hey".
_EDITH_AFTER_HEY = r"(hey|hi|okay|ok)\W+(edit|eddie|eddy|ed it)"
_WAKE_PREFIX = re.compile(
    r"^\W*(?:(?:hey|hi|he|okay|ok)?\W*" + _EDITH + r"|" + _EDITH_AFTER_HEY + r")\b\W*",
    re.I,
)
_WAKE_ANY = re.compile(
    r"\b(?:" + _EDITH + r"|" + _EDITH_AFTER_HEY + r")\b", re.I
)  # detection: "Edith" anywhere in the burst
_STT_HINTS = "Edith, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, reminder, YouTube, Chrome."
_VIRTUAL = re.compile(
    r"virtual|oculus|vad|stereo mix|sound mapper|hands-free|cable|voicemeeter", re.I
)


# -- settings / environment --------------------------------------------------------


def load_settings() -> dict:
    try:
        s = {**_DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
        if s["voice"] in ("en-GB-RyanNeural", "en-US-ChristopherNeural"):  # old voices
            s["voice"] = ""
        if s["follow_up_s"] == 8:  # the old default: EDITH waits 15 s of real silence
            s["follow_up_s"] = 15
        return s
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s: dict) -> None:
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def load_env() -> None:
    """Same environment as 'Start EDITH.cmd' (keys stay in memory, never logged)."""
    for k, v in {
        "OMNIROUTE_SERVER_HOST": "127.0.0.1",
        "EDITH_NUM_CTX": "8192",
        "EDITH_NUM_GPU": "999",
        "UV_NO_SYNC": "1",
        "EDITH_SELF_DEV": "1",
        "EDITH_PROACTIVE": "1",
    }.items():
        os.environ.setdefault(k, v)
    # Never route local loopback (127.0.0.1 / localhost) through an HTTP proxy.
    for np_key in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(np_key, "")
        parts = [p.strip() for p in cur.split(",") if p.strip()]
        for local in ("127.0.0.1", "localhost", "::1"):
            if local not in parts:
                parts.append(local)
        os.environ[np_key] = ",".join(parts)
    os.environ["PATH"] += os.pathsep + r"C:\Program Files\eSpeak NG"
    try:
        for line in KEYS.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ[k.strip()] = v.strip()
    except OSError:
        log.warning("No key file at %s", KEYS)


def _port_open(port: int) -> bool:
    # Check both 127.0.0.1 and localhost (IPv4 and IPv6) quickly.
    for host in ("127.0.0.1", "localhost"):
        try:
            socket.create_connection((host, port), 0.5).close()
            return True
        except OSError:
            continue
    return False


_CHILDREN: list[subprocess.Popen] = []


def _is_edith(port: int) -> bool:
    try:
        with httpx.Client(trust_env=False, timeout=2) as c:
            return (
                "available" in c.get(f"http://127.0.0.1:{port}/v1/speech/health").json()
            )
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _hud_host(port: int) -> str | None:
    """Return the responsive loopback host ('127.0.0.1' or 'localhost') for EDITH's HUD."""
    with httpx.Client(trust_env=False, timeout=2) as c:
        for host in ("127.0.0.1", "localhost"):
            try:
                if "<title>EDITH</title>" in c.get(f"http://{host}:{port}/").text:
                    return host
            except httpx.HTTPError:
                continue
    return None


def _is_hud(port: int) -> bool:
    return _hud_host(port) is not None


def _pick_port(first: int, ours, env: str) -> int:
    """`first`, unless another app already holds it: then the next free port. `env` pins it."""
    if os.environ.get(env, "").isdigit():
        return int(os.environ[env])
    for port in range(first, first + 10):
        if not _port_open(port) or ours(port):
            return port
    return first


def _api_port() -> int:
    return _pick_port(8000, _is_edith, "EDITH_API_PORT")


def _uses_local_omniroute() -> bool:
    """False when OMNIROUTE_URL points elsewhere or EDITH_PROVIDER skips OmniRoute."""
    if os.environ.get("EDITH_PROVIDER"):
        return False
    url = urlparse(os.environ.get("OMNIROUTE_URL", "http://127.0.0.1:20128"))
    return url.hostname in ("127.0.0.1", "localhost", "::1") and url.port == 20128


SERVICES_LOG_MAX = 5 * 1024 * 1024


def _rotated(path: Path, limit: int = SERVICES_LOG_MAX) -> Path:
    """Past ``limit`` bytes, keep the old log as ``<name>.1`` (one copy) and start afresh."""
    try:
        if path.stat().st_size > limit:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass  # missing, or still open in a running server: rotate on a later start
    return path


def ensure_services() -> bool:
    """Start OmniRoute and the EDITH server (hidden) unless already running.

    Returns whether the server answers, so start-up never claims to be online
    when the brain is down."""
    global API, HUD, HUD_PORT
    out = open(_rotated(HOME_DIR / "desktop-services.log"), "ab")  # noqa: SIM115 -- lives as long as the children
    if _uses_local_omniroute() and not _port_open(20128):
        omni = Path(os.environ.get("APPDATA", "")) / "npm" / "omniroute.cmd"
        log.info("Starting OmniRoute")
        _CHILDREN.append(
            subprocess.Popen(
                [str(omni), "--no-open"],  # nosemgrep
                cwd=Path.home(),
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    port = _api_port()
    API = f"http://127.0.0.1:{port}"
    HUD_PORT = _pick_port(5173, _is_hud, "EDITH_HUD_PORT")
    HUD = f"http://localhost:{HUD_PORT}/edith"
    if (port, HUD_PORT) != (8000, 5173):
        log.info(
            "Default ports are used by another app; EDITH uses API %d, HUD %d",
            port,
            HUD_PORT,
        )
    # The server runs straight from EDITH's own Python, and hands out the window's page
    # too when it is built. Without Node or with OmniRoute (whose fallback route needs
    # Vite's proxy) the page comes from the developer server, `edith gui --no-server`.
    from edith.server import hud_static

    built = False
    if not _port_open(port):
        built = (
            not _uses_local_omniroute()
            and not _port_open(HUD_PORT)
            and hud_static.prepare(ROOT / "frontend")
        )
        env = {**os.environ, "EDITH_WINDOW_PORT": str(HUD_PORT) if built else ""}
        log.info("Starting EDITH server%s", " with her window" if built else "")
        _CHILDREN.append(
            subprocess.Popen(
                [
                    str(ROOT / ".venv" / "Scripts" / "python.exe"),
                    "-m",
                    "edith.cli_serve",
                ]
                + ["serve", "--port", str(port)],
                cwd=ROOT,
                env=env,
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    _start_voice_server(out)
    if not built and not _is_hud(HUD_PORT):
        log.info("Starting EDITH HUD")
        _CHILDREN.append(
            subprocess.Popen(
                [
                    # through Python itself: works before edith.exe is (re)installed
                    str(ROOT / ".venv" / "Scripts" / "python.exe"),
                    "-m",
                    "edith.cli",
                    "gui",
                    "--no-browser",
                    "--no-server",
                    "--api-port",
                    str(port),
                    "--frontend-port",
                    str(HUD_PORT),
                ],
                cwd=ROOT,
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    need_omni = (
        _uses_local_omniroute()
    )  # a direct provider (EDITH_PROVIDER) needs no OmniRoute
    for _ in range(180):
        if (not need_omni or _port_open(20128)) and _port_open(port):
            return True
        time.sleep(1)
    log.warning("Services did not come up in time")
    return False


def _start_voice_server(out) -> None:
    """The cloned voice runs in its own Python (.venv-voice, made by "Install EDITH Voice.cmd").
    Not installed: nothing to start, and EDITH uses the online voice."""
    from edith.live_voice import tts_client

    venv = ROOT / ".venv-voice"
    py = venv / "Scripts" / "python.exe"
    site = venv / "Lib" / "site-packages"
    # A voice install that stopped half-way leaves python.exe but no PyTorch/TTS engine:
    # starting the server then would only fail on every sentence.
    engine = (site / "chatterbox").is_dir() or (site / "f5_tts").is_dir()
    if not py.is_file() or not (site / "torch").is_dir() or not engine:
        if py.is_file():
            log.warning(
                'Cloned voice not fully installed; run "Install EDITH Voice.cmd" again'
            )
        return
    if _port_open(tts_client.PORT):
        return
    log.info("Starting EDITH voice server")
    _CHILDREN.append(
        subprocess.Popen(
            [
                str(py),
                str(ROOT / "src" / "edith" / "live_voice" / "voice_server.py"),
                "--port",
                str(tts_client.PORT),
            ],
            cwd=ROOT,
            stdout=out,
            stderr=out,
            creationflags=NOWIN,
        )
    )


def keep_server(done=lambda: False) -> None:
    """Start the API server again whenever it stops (crash, kill, stale entry).

    ensure_services() runs only at start-up, so a server that died later left
    the window saying "not connected" until EDITH was restarted by hand.
    Waits ~30 s before acting (a restart may already be on its way) and gives
    up after 3 tries in 10 minutes so a broken server can't loop forever.
    """
    port = int(API.rsplit(":", 1)[1])
    down, tries = 0, []
    while not done():
        time.sleep(10)
        if _port_open(port):
            down = 0
            continue
        down += 1
        if down < 3:
            continue
        now = time.time()
        tries = [t for t in tries if now - t < 600]
        if len(tries) >= 3:
            if down == 3:
                log.error("EDITH server keeps stopping; see desktop-services.log")
            continue
        if done():
            return
        log.warning("EDITH server is not answering; starting it again")
        tries.append(now)
        down = 0
        ensure_services()


def stop_server() -> None:
    """Stop EDITH's own server on its port (to load new code), whoever started it."""
    import psutil

    port = int(API.rsplit(":", 1)[1])
    for c in psutil.net_connections("tcp"):
        if c.laddr and c.laddr.port == port and c.status == "LISTEN" and c.pid:
            try:
                proc = psutil.Process(c.pid)
                if "edith.cli" in " ".join(proc.cmdline()):  # never another app's
                    for parent in proc.parents():  # the venv launcher above it
                        if "edith.cli" in " ".join(parent.cmdline()):
                            parent.terminate()
                    for child in proc.children(recursive=True):  # e.g. a self-dev agent
                        child.terminate()
                    proc.terminate()
            except psutil.Error:
                pass


def stop_services() -> None:
    import psutil

    for p in _CHILDREN:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.terminate()
            p.terminate()
        except psutil.Error:
            pass


def set_autostart(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
            winreg.SetValueEx(
                k, "EDITH", 0, winreg.REG_SZ, f'"{exe}" -m edith.edith_desktop'
            )
        else:
            try:
                winreg.DeleteValue(k, "EDITH")
            except FileNotFoundError:
                pass


def autostart_on() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "EDITH")
            return True
    except OSError:
        return False


# -- presence ------------------------------------------------------------------------------


def report_state(state: str) -> None:
    """Tell the API our voice state, so the humanoid look in the EDITH window follows it."""

    def post():
        from edith.live import latency

        try:
            body = {
                "state": state,
                "latency": {
                    k: v for k, v in latency.summary().items() if v is not None
                },
            }
            httpx.post(f"{API}/v1/edith/presence", json=body, timeout=2)
        except Exception:
            pass

    threading.Thread(target=post, daemon=True).start()


def report_caption(who: str, text: str) -> None:
    """Send the words just heard ("you") or being said ("edith") to the HUD's captions."""

    def post():
        try:
            body = {"caption": {"who": who, "text": text}}
            httpx.post(f"{API}/v1/edith/presence", json=body, timeout=2)
        except Exception:
            pass

    threading.Thread(target=post, daemon=True).start()


# -- voice out ------------------------------------------------------------------------

# PortAudio is reset after a mic error; playback must not run while that happens.
AUDIO_LOCK = threading.Lock()


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2]


def is_echo(heard: str, said: list[str]) -> bool:
    """Most of what was heard is words EDITH just spoke."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 2 and sum(w in spoken for w in words) >= 0.7 * len(words)


def is_barge_in(heard: str, said: list[str]) -> bool:
    """The user talking over EDITH: 3+ real words, under 30% of them its own. Whisper
    invents words from short noise ("I'm sorry, I'm sorry"), so two isn't enough."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 3 and sum(w in spoken for w in words) < 0.3 * len(words)


# Said from memory while a slow answer is on its way, and while you pause mid-sentence.
ACKS = ("One moment, sir.", "Let me see.", "Checking, sir.")
ACK_AFTER_S = 2.5
HUM = "Mm-hm."
_HUM_HEARD = re.compile(r"\b(?:mm+-?\s?hm+|mhm+|uh-huh)\b[.,!]?\s*", re.I)


def _warm_server() -> None:
    try:
        httpx.post(f"{API}/v1/edith/warm", timeout=5)
    except httpx.HTTPError:
        pass


@functools.lru_cache(maxsize=1)
def _tls():
    """One TLS setup for every request: httpx otherwise rebuilds it (~80 ms) each time."""
    return httpx.create_ssl_context()


class Mouth:
    """Speaks sentences in order on its own thread; stop() cuts it off at once."""

    def __init__(self, settings: dict):
        self.s = settings
        self.q: queue.Queue[tuple[int, str]] = queue.Queue()
        # Sentences are synthesized one ahead of playback, so there's no gap between them;
        # each starts playing on its first piece of audio (LiveSound).
        self.ready: queue.Queue[tuple[int, str, LiveSound]] = queue.Queue()
        self.gen = 0
        self.busy = False
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)  # (time, sentence)
        self._sapi = None
        from edith import edith_voice
        from edith.live_voice.player import Player

        # One voice at a time (shares the PortAudio-reset lock), stopped in < 50 ms.
        self.player = Player(lock=AUDIO_LOCK)
        edith_voice.warm()  # so the first reply isn't held up by scipy's import
        if not self.s.get("private_voice"):
            from edith.server import presence

            stock = (*ACKS, HUM, *presence.lines("wake"))
            edith_voice.prime(stock, self.s.get("voice") or None)
        threading.Thread(target=self._synth, daemon=True, name="edith-voice").start()
        threading.Thread(target=self._loop, daemon=True, name="edith-mouth").start()

    def say(self, text: str) -> None:
        text = re.sub(
            r"\bE\.?D\.?I\.?T\.?H\b\.?", "Edith", text
        )  # said as a name, not spelled
        if re.search(r"[a-z0-9]", text, re.I):
            self.q.put((self.gen, text))

    def aside(self, text: str) -> bool:
        """A stock line said while you wait or talk ("One moment, sir", "Mm-hm"): only
        from memory, only when she's silent, and never counted as her answer."""
        from edith import edith_voice

        line = edith_voice.cached(text, self.s.get("voice") or None)
        if line is None or self.speaking or self.s["private_voice"]:
            return False
        sound = LiveSound(edith_voice.EDGE_SR, aside=True)
        sound.feed(line)
        sound.close()
        self.ready.put((self.gen, text, sound))
        return True

    def stop(self) -> None:
        """Hard flush: the voice stops within one 20 ms block; queued sentences are drained."""
        self.gen += 1
        self.player.stop()
        # Drain stale queued items immediately so no ghost sentences linger after stop/kill.
        for dq in (self.q, self.ready):
            while True:
                try:
                    dq.get_nowait()
                except queue.Empty:
                    break
        if self._sapi is not None:
            try:
                self._sapi.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak
            except Exception:
                pass

    def echo(self, heard: str) -> bool:
        """True when the mic only caught EDITH's own recent words (the desktop mic has no echo cancelling)."""
        return is_echo(heard, [t for at, t in self.said if time.time() - at < 20])

    @property
    def speaking(self) -> bool:
        return self.busy or not self.q.empty() or not self.ready.empty()

    @property
    def level(self) -> float:
        """How loud EDITH's voice is right now (for the echo gate)."""
        return self.player.level

    def _local(self, text: str, gen: int) -> None:
        import comtypes.client

        if self._sapi is None:
            self._sapi = comtypes.client.CreateObject("SAPI.SpVoice")
        self._sapi.Speak(text, 1)  # async
        while gen == self.gen and not self._sapi.WaitUntilDone(100):
            pass

    def _synth(self) -> None:
        while True:
            gen, text = self.q.get()
            if gen != self.gen:
                continue
            from edith import edith_voice

            sound = LiveSound(edith_voice.EDGE_SR)
            self.ready.put((gen, text, sound))  # playing may start before it's complete
            if not self.s["private_voice"]:
                try:
                    edith_voice.stream(
                        text,
                        self.s.get("voice") or None,
                        sound.feed,
                        alive=lambda g=gen: g == self.gen,
                    )
                except Exception as exc:
                    log.warning(
                        "Online voice failed (%s); using the offline voice",
                        type(exc).__name__,
                    )
            sound.close()

    def _loop(self) -> None:
        import comtypes

        comtypes.CoInitialize()
        while True:
            gen, text, sound = self.ready.get()
            if gen != self.gen:
                continue
            self.busy = True
            self.said.append((time.time(), text))
            from edith.live import latency

            def started(aside=sound.aside, line=text) -> None:
                report_caption("edith", line)
                if not aside:
                    latency.mark("first_audio")  # only the turn's first sentence counts

            def alive(g=gen) -> bool:
                return g == self.gen

            try:
                if sound.wait_start(alive):
                    self.player.ready()
                    self.player.play(sound, sound.sr, alive=alive, on_start=started)
                elif alive():
                    started()
                    self._local(text, gen)
            except Exception:
                log.warning("Speaking failed", exc_info=True)
            finally:
                self.busy = False
                self.last_spoke = time.time()


# -- brain --------------------------------------------------------------------------------


def _persona(text: str) -> str:
    from edith.engine.openai_compat_engines import OmniRouteEngine

    text = OmniRouteEngine._persona(text)
    # EDITH is designed by Karthikeyan; EDITH_CREATOR can override the name.
    creator = os.environ.get("EDITH_CREATOR", "").strip() or "Karthikeyan"
    if creator:  # swapped in on this PC only, right before speaking
        text = re.sub(
            r"\bcreated by (my|your) creator\b",
            f"designed and built by {creator}",
            text,
            flags=re.I,
        )
    return text


class Brain:
    SYSTEM = (
        "You are EDITH, a tactical AI partner in the spirit of EDITH and JARVIS, created by your creator "
        "and loyal to them: warm, quick and quietly witty. You are talking out loud with someone you know."
    )

    def __init__(self, mouth: Mouth, turn=None):
        self.mouth = mouth
        self.turn = turn
        self.history: list[dict] = []
        self.busy = False
        self._interrupted = False
        self._acks = 0

    def interrupt(self) -> None:
        """The user talked over the answer: stop it and note that in the context."""
        self._interrupted = True

    def _ack(self, gen: int, answered: threading.Event) -> None:
        """The answer is slow to start (a task, a search): say so instead of dead air."""
        from edith.live import prefs

        if (
            not answered.is_set()
            and gen == self.mouth.gen
            and prefs.load()["quick_ack"]
        ):
            self._acks += 1
            self.mouth.aside(ACKS[self._acks % len(ACKS)])

    def ask(self, text: str, on_text=None) -> str:
        self.history.append({"role": "user", "content": text})
        messages = [
            {"role": "system", "content": self.SYSTEM},
            {"role": "user", "content": "Who are you, and are you made by NVIDIA?"},
            {
                "role": "assistant",
                "content": "I am EDITH, sir, an Artificial Intelligence created by your creator.",
            },
            *self.history[-20:],
        ]
        from edith.live import latency
        from edith.live_voice.text import SentenceStream

        gen = self.mouth.gen
        full = ""
        verify = _tls()  # one-time SSL setup must not count as a slow answer
        answered = threading.Event()
        waiting = threading.Timer(ACK_AFTER_S, self._ack, args=(gen, answered))
        waiting.daemon = True
        waiting.start()
        pieces = SentenceStream()  # the first clause goes to the voice early
        self.busy, self._interrupted = True, False
        if self.turn is not None:
            self.turn.committed()
        try:
            with httpx.stream(
                "POST",
                f"{API}/v1/edith/reply/stream",
                verify=verify,
                timeout=180,
                json={"conversation_id": "desktop", "messages": messages},
            ) as r:
                r.raise_for_status()
                for delta in r.iter_text():
                    if gen != self.mouth.gen:  # interrupted
                        break
                    if not full and delta.strip():
                        answered.set()
                        waiting.cancel()
                        latency.mark("first_token")
                    full += delta
                    for piece in pieces.feed(delta):
                        if self.turn is not None:
                            self.turn.speaking()
                        self.mouth.say(_persona(piece))
        except Exception as exc:
            log.warning("Brain request failed: %s", exc)
            if not full:
                full = "Sorry sir, I can't reach my brain right now."
                pieces.feed(full + " ")
        finally:
            answered.set()
            waiting.cancel()
        if gen == self.mouth.gen:
            if rest := pieces.flush():
                self.mouth.say(_persona(rest))
        said = full.strip()
        if self._interrupted:
            who = os.environ.get("EDITH_CREATOR", "").strip() or "Karthikeyan"
            said = f"{said} [interrupted by {who}]".strip()
        self.history.append({"role": "assistant", "content": said})
        self.busy = False
        if self.turn is not None:
            self.turn.done()
        return full


# -- ears ------------------------------------------------------------------------------------


def pick_mic(wanted: str) -> int | None:
    import sounddevice as sd

    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    mics = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and d["hostapi"] == mme
    ]
    if wanted:
        hit = next((i for i, n in mics if wanted.lower() in n.lower()), None)
        if hit is not None:
            return hit
    default = sd.default.device[0]
    if (
        default is not None
        and default >= 0
        and not _VIRTUAL.search(sd.query_devices(default)["name"])
    ):
        return default
    return next((i for i, n in mics if not _VIRTUAL.search(n)), None)


def list_mics() -> list[str]:
    import sounddevice as sd

    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    return [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"] > 0
        and d["hostapi"] == mme
        and not _VIRTUAL.search(d["name"])
    ]


# "Learn my voice" opens the voice setup in the window (recording there, never by ear:
# by ear it learned EDITH's own prompts). The server answers it and "forget my voice".
EARLY_LOOK = 9  # frames (~0.7 s) of someone talking over her before the first check
ARMED_S = (
    8.0  # after a bare "Edith", the next words are hers for this long (one command)
)
_LEARN = re.compile(r"\b(learn|train on|record|set up|remember) my voice\b", re.I)


class Ears:
    def __init__(self, app: EdithApp):
        self.app = app
        self.restart = threading.Event()

    def _models(self):
        from edith.core.light_import import faster_whisper

        WhisperModel = faster_whisper().WhisperModel
        # No ready-made offline "EDITH" detector exists, so a tiny Whisper model checks the
        # first moment of every burst of speech (~0.3 s on an idle CPU), then base.en hears the rest.
        from edith.live.models import Lazy

        wake = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=2)
        # The bigger model is only needed while you talk to EDITH: loaded on the wake
        # word, dropped after EDITH_STT_IDLE_MIN (5) quiet minutes to give its RAM back.
        stt = Lazy(
            lambda: WhisperModel(
                os.environ.get("EDITH_DESKTOP_STT", "base.en"),
                device="cpu",
                compute_type="int8",
            ),
            idle_s=float(os.environ.get("EDITH_STT_IDLE_MIN", "5")) * 60,
            name="speech-to-text",
        )
        return wake, stt

    # Less speech than this in a loud burst is noise, not "Edith" (about a syllable).
    BURST_SPEECH_MS = 120

    def _has_voice(self, frames: list) -> bool:
        """Is there a voice in this burst? Asked before Whisper, which costs far more."""
        vad = getattr(self, "burst_vad", None)
        if vad is None:
            return True  # no speech detector on this PC: let Whisper decide
        try:
            ms = vad.speech_ms(np.concatenate(frames))
        except Exception:  # noqa: BLE001 - a detector hiccup must never cost a real "Edith"
            return True
        if ms < self.BURST_SPEECH_MS:
            log.debug("Burst skipped: %d ms of voice", ms)
            return False
        return True

    @staticmethod
    def burst_text(wake, audio: np.ndarray) -> str:
        segs, _ = wake.transcribe(
            audio,
            language="en",
            beam_size=1,
            hotwords="Edith",
            without_timestamps=True,
        )
        heard = " ".join(seg.text for seg in segs)
        log.info("Burst: %r", heard.strip()[:80])
        return heard

    def run(self) -> None:
        import sounddevice as sd

        wake, stt = self._models()
        self.wake = wake  # also used for the quick end-of-turn check
        from edith.live_voice.vad import EchoGate, SileroVAD

        self.vad = SileroVAD.load()
        # A second detector for wake bursts, so checking one never disturbs barge-in.
        self.burst_vad = SileroVAD.load()
        self.echo = EchoGate()
        log.info("Ears ready (speech detector: %s)", "Silero" if self.vad else "energy")
        voice_id.ensure_model()  # first start: fetch it now, for the voice setup
        while not getattr(self.app, "done", False):
            self.restart.clear()
            # Pause while the HUD page has the mic or while the EDITH interface is inactive.
            while not getattr(self.app, "done", False) and (
                not getattr(self.app, "interface_active", True)
                or self.app.hud_listening
            ):
                self.app.set_state("paused")
                time.sleep(0.5)
            if getattr(self.app, "done", False):
                return
            dev = pick_mic(self.app.s["mic"])
            try:
                with sd.InputStream(
                    samplerate=SR,
                    channels=1,
                    dtype="int16",
                    blocksize=CHUNK,
                    device=dev,
                ) as stream:
                    log.info(
                        "Listening on %s",
                        sd.query_devices(dev)["name"]
                        if dev is not None
                        else "default mic",
                    )
                    self._loop(stream, wake, stt)
            except Exception:
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                self.app.set_state("error")
                time.sleep(5)
                while (
                    self.app.hud_listening
                ):  # the HUD took the mic: wait until it lets go
                    time.sleep(0.5)
                # A dead stream (device reset, sleep, a mic unplugged) leaves PortAudio in a bad
                # state; reopening on top of it can corrupt memory and kill the app. Start it fresh.
                try:
                    with AUDIO_LOCK:
                        sd._terminate()
                        sd._initialize()
                except Exception:
                    log.warning("Audio reset failed", exc_info=True)

    def _barge_in(self, chunk: np.ndarray, noise: float, onset) -> bool:
        """While EDITH talks: has the user started speaking over her (>120 ms)?"""
        from edith.live_voice.vad import frames, rms

        mouth = self.app.mouth
        prob = self.vad.feed(chunk) if self.vad is not None else 1.0
        hit = False
        for f in frames(chunk):
            lv, out = rms(f), mouth.level
            if self.echo.is_user(lv, out, noise) and prob > 0.5:
                hit = onset.feed(True) or hit
            else:
                onset.feed(False)
                if out > 0:
                    self.echo.learn(lv, out)
        return hit

    def _loop(self, stream, wake, stt) -> None:
        from edith.live import prefs
        from edith.live_voice.turn import State
        from edith.live_voice.vad import Onset

        s = self.app.s
        mouth = self.app.mouth
        turn = self.app.turn
        # After one "Hey Edith" she stays awake until "go to sleep" or the awake period
        # (live.json, 10 min) of genuine silence: no name needed in front of commands.
        turn.gate.window_s = prefs.awake_s()
        next_check = time.time() + 2
        onset = Onset()
        noise = 300.0
        # The 0.4 s before the trigger: the soft start of "Edith" is under the
        # loudness bar, and Whisper hears nothing without it.
        pre: collections.deque = collections.deque(maxlen=5)
        while not self.restart.is_set() and not getattr(self.app, "done", False):
            if (
                not getattr(self.app, "interface_active", True)
                or self.app.hud_listening
            ):  # hand the mic to the HUD page or pause when the interface is inactive
                self.app.set_state("paused")
                return
            chunk = stream.read(CHUNK)[0][:, 0]
            if not s["listening"]:
                self.app.set_state("paused")
                continue
            if time.time() >= next_check:  # the HUD may have changed the awake period
                next_check = time.time() + 2
                turn.gate.window_s = prefs.awake_s()
                if turn.state is State.STANDBY:
                    stt.sweep()  # asleep and idle: give the big model's RAM back
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            if mouth.speaking and self._barge_in(chunk, noise, onset):
                # A voice over EDITH: duck her at once (one 20 ms block) and check, from the
                # words, whether it was "Edith, ...". Only then does she stop and listen;
                # anyone or anything else (a video) gets her full voice back.
                onset.reset()
                self._talked_over(stream, wake, stt, [*pre, chunk], noise)
                pre.clear()
                continue
            if not mouth.speaking:
                onset.reset()
            # 15 s of genuine silence (nobody talking, no task running) ends the conversation.
            if (
                turn.tick(
                    user_speaking=level > max(noise * 3, 500),
                    edith_speaking=mouth.speaking,
                )
                is State.STANDBY
            ):
                self.app.conversing = False
                log.info("Standby: %.0f s of silence", turn.gate.window_s)
            if getattr(self.app, "arm_after_speech", False) and not mouth.speaking:
                self.app.armed_until = (
                    time.time() + ARMED_S
                )  # counted from her "Yes, sir?"
                self.app.arm_after_speech = False
            # Awake (one wake word per conversation): your words are hers, no name needed.
            awake = turn.state is not State.STANDBY
            follow = not mouth.speaking and (
                awake or time.time() < self.app.armed_until
            )
            # While EDITH talks (and for the room's echo just after) its own voice reaches the
            # mic, so only a much louder voice counts.
            echoing = mouth.speaking or time.time() - mouth.last_spoke < 0.6
            loud = level > max(noise * (6 if echoing else 3), 500)
            if follow and loud:
                self.app.set_state("hearing")
                self._hear(
                    stream, stt, [*pre, chunk], noise, wake_word=False, armed=True
                )
                pre.clear()
            elif loud:
                frames, quiet, peak = [chunk], 0, level
                # Up to 1.6 s, or until 0.48 s of silence. Staying in needs a lower bar than
                # getting in: a quiet laptop mic dips below the trigger level mid-word.
                while len(frames) < 20 and quiet < 6:
                    c = stream.read(CHUNK)[0][:, 0]
                    frames.append(c)
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = quiet + 1 if lv < max(noise * 1.8, 250) else 0
                audio = np.concatenate([*pre, *frames]).astype(np.float32) / 32768.0
                audio = np.concatenate(
                    [audio, np.zeros(SR // 4, np.float32)]
                )  # Whisper mishears clipped endings
                log.info(
                    "Wake burst %.2fs, peak %.0f, noise %.0f",
                    len(audio) / SR,
                    peak,
                    noise,
                )
                frames = [*pre, *frames]
                pre.clear()
                if not self._has_voice(frames):
                    continue  # a door, a cough, the fan: no voice, so Whisper never runs
                heard = self.burst_text(wake, audio)
                if _WAKE_ANY.search(heard) and voice_id.is_owner(audio):
                    mouth.stop()
                    turn.woke()
                    stt.warm()  # loading while you finish the sentence
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=True)
                elif heard.strip():
                    log.info("Ignored: no wake word")
            else:
                pre.append(chunk)
                noise = noise * 0.98 + level * 0.02 if not mouth.speaking else noise
                self.app.set_state(
                    "speaking"
                    if mouth.speaking
                    else "follow"
                    if follow
                    else "standby"
                    if turn.state is State.STANDBY
                    else "idle"
                )

    def _talked_over(self, stream, wake, stt, frames, noise) -> None:
        """EDITH is speaking and a voice started: was it "Edith, ..."?"""
        mouth = self.app.mouth
        mouth.player.duck(True)
        quiet = 0
        looked = False
        while len(frames) < 22 and quiet < 6:  # up to ~1.8 s, or a short pause
            c = stream.read(CHUNK)[0][:, 0]
            frames.append(c)
            quiet = (
                quiet + 1
                if float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                < max(noise * 2, 300)
                else 0
            )
            if len(frames) >= EARLY_LOOK and not looked:
                # Don't make them finish the sentence: if the first words already say
                # it's for her, she stops now. Unsure? Keep listening, judge it at the end.
                looked = True
                if self._interrupting(stream, wake, stt, frames, noise, final=False):
                    return
        if not self._interrupting(stream, wake, stt, frames, noise, final=True):
            mouth.player.duck(False)

    def _interrupting(self, stream, wake, stt, frames, noise, *, final: bool) -> bool:
        """Do these words stop her? If so she stops, and the rest of them is heard."""
        mouth = self.app.mouth
        audio = (
            np.concatenate([*frames, np.zeros(SR // 4, np.int16)]).astype(np.float32)
            / 32768.0
        )
        heard = self.burst_text(wake, audio)
        from edith.live import conversation, latency, prefs
        from edith.live_voice.turn import State

        named = bool(_WAKE_ANY.search(heard))
        awake = self.app.turn.state is not State.STANDBY
        words = heard.strip()
        if not (
            final or named or conversation.is_stop(words) or len(words.split()) > 2
        ):
            return False  # too little to tell yet: her own echo, or a word misheard
        by_voice = (
            not named
            and words
            and not mouth.echo(words)  # her own voice coming back through the mic
            and not _HALLUCINATION.match(words)
            and conversation.interrupts(
                named=False,
                awake=awake,
                voice_interrupt=prefs.load()["voice_interrupt"],
                words=words,
            )
        )
        if (named or by_voice) and voice_id.is_owner(audio, follow_up=not named):
            log.info("Barge-in%s: %r", "" if named else " (voice)", words[:60])
            latency.mark("barge_in")
            mouth.stop()
            latency.mark("silent")
            self.app.brain.interrupt()
            self.app.turn.interrupted()
            self.app.set_state("hearing")
            self._hear(stream, stt, frames, noise, wake_word=named, armed=not named)
            return True
        if final and words:
            log.info("Ignored while speaking (no wake word): %r", words[:60])
        return False

    @staticmethod
    def _transcribe(stt, frames) -> str:
        """The words in these frames, with the bigger model."""
        # Whisper mishears clipped endings, so the audio always ends in a little silence.
        audio = np.concatenate([*frames, np.zeros(SR // 4, np.int16)])
        # beam 5 + the words EDITH hears most: as fast as greedy here, fewer mishearings
        # ("bug boundary"). For more accuracy set EDITH_DESKTOP_STT=small (about 4x slower on CPU).
        model = stt.get() if hasattr(stt, "get") else stt  # Lazy, or a model as is
        segs, _ = model.transcribe(
            audio.astype(np.float32) / 32768.0,
            language="en",
            beam_size=5,
            vad_filter=True,
            initial_prompt=_STT_HINTS,
            hotwords=os.environ.get("EDITH_STT_HOTWORDS", "").strip() or None,
        )
        return " ".join(seg.text for seg in segs).strip()

    def _hear(
        self, stream, stt, frames, noise, wake_word: bool, armed: bool = False
    ) -> None:
        """Hear the rest of a command. It runs only if it was addressed to EDITH: the
        wake word was heard (wake_word), or it is the one command after a bare "Edith"
        (armed), or the words themselves start with her name."""
        from edith.live import conversation, latency, prefs
        from edith.live_voice import endpointing

        if armed:
            self.app.armed_until = 0.0  # one command only

        start = last_voice = time.time()
        key = 0.0
        voiced = bool(frames)
        # Whisper starts on your first quiet moment, not after the whole pause: by the time
        # the turn is judged over, the words are usually ready.
        early = early_ears.EarlyText(lambda f: self._transcribe(stt, f))
        used, soft = 0, False  # frames in the early text; quiet speech after them?
        hums = prefs.load()["listening_sounds"]
        self._get_ready(stt)
        hummed = 0.0
        while time.time() - start < 20 and not getattr(self.app, "done", False):
            if not getattr(self.app, "interface_active", True):
                return
            chunk = stream.read(CHUNK)[0][:, 0]
            frames.append(chunk)
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            if level > max(noise * 2.5, 400) and time.time() - hummed > 0.7:
                last_voice, voiced = time.time(), True
            elif level > max(noise * 1.8, 280):
                soft = True
            silence_ms = (time.time() - last_voice) * 1000
            if voiced and silence_ms >= early_ears.START_MS:
                if used == 0 or key != last_voice:
                    key, used, soft = last_voice, len(frames), False
                    early.start(key, list(frames))
            if voiced and silence_ms >= endpointing.COMMIT_MS:
                # ~450 ms for a finished command; up to 1.35 s after "and...", "um..."
                so_far = early.peek(last_voice)
                if endpointing.decide(so_far or "", silence_ms) == "commit":
                    break
                if (
                    hums
                    and so_far
                    and len(so_far.split()) >= 5
                    and time.time() - hummed > 8
                    and self.app.mouth.aside(HUM)
                ):
                    hummed = time.time()  # "Mm-hm": still with you, go on
            if not voiced and time.time() - start > 5:
                self.app.set_state("idle")
                if wake_word:
                    self._arm()
                return
        now = time.monotonic()
        latency.mark("speech_end", now - (time.time() - last_voice))
        latency.mark("commit", now)
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        self.app.set_state("thinking")
        text = None if soft else early.result(last_voice)
        if text is None:  # no early text, or a soft last word came after it
            text = self._transcribe(stt, frames)
        if hummed:
            text = _HUM_HEARD.sub("", text).strip()  # her own "Mm-hm", not your words
        latency.mark("heard")
        named = bool(_WAKE_PREFIX.match(text))
        text = _WAKE_PREFIX.sub("", text).strip()
        log.info("Heard: %s", text[:200])
        if not (wake_word or armed or named):
            log.info("Ignored: no wake word")
            return
        if not text or _HALLUCINATION.match(text):
            if wake_word or named:
                self._arm()
            return
        if not voice_id.is_owner(audio, follow_up=armed):
            log.info("Ignored: not the owner's voice")
            return
        report_caption("you", text)
        if _LEARN.search(text):
            open_hud()
        if self.app.mouth.echo(text):
            log.info("Ignored: EDITH's own voice")
            return
        from edith.server import kill_switch

        vc = kill_switch.classify_voice(text)
        if vc == "kill":  # "stop everything": right here, not via the brain
            self.app._kill()
            return
        if vc == "sleep" or conversation.is_sleep(
            text
        ):  # "go to sleep", "that's all": the conversation ends
            self.app.mouth.stop()
            self.app.conversing = False
            self.app.turn.standby()
            self.app.mouth.say(conversation.GOING_QUIET)
            return
        if vc == "stop" or _STOP.match(text) or conversation.is_stop(text):
            # "stop" / "wait": she stops talking and stops the task, and keeps listening.
            self.app.interrupt(say=False)
            return
        self.app.conversing = True
        self.app.turn.woke()  # every command keeps the conversation awake
        # The latest command wins: stop what EDITH is saying (and drop that answer's
        # stream) before asking. A task already running on the server keeps going (only
        # Esc twice stops it); the server holds this command until it ends.
        self.app.mouth.stop()
        threading.Thread(target=self._ask, args=(text,), daemon=True).start()

    def _get_ready(self, stt) -> None:
        """While you're still talking: load Whisper if it was unloaded, and have the
        server reopen its connections, so neither is waited for once you finish."""
        if hasattr(stt, "warm"):
            stt.warm()
        now = time.monotonic()
        if now - getattr(self, "_warmed", -1e9) < 90:  # connections stay open 2 min
            return
        self._warmed = now
        threading.Thread(target=_warm_server, args=(), daemon=True).start()

    def _ask(self, text: str) -> None:
        """Ask the brain. When EDITH answers with a question ("Is that exactly right?"),
        the reply needs no wake word: one command, within 8 s of her finishing."""
        reply = self.app.brain.ask(text) or ""
        if reply.strip().endswith("?"):
            self.app.armed_until = time.time() + ARMED_S
            self.app.arm_after_speech = True

    def _arm(self) -> None:
        """A bare "Edith": she answers dynamically, and your next words (within 8 s of her
        answer ending) need no name."""
        from edith.server import presence

        line = presence.flavor("wake") or "Yes, sir?"
        self.app.mouth.say(line)
        self.app.armed_until = time.time() + ARMED_S
        self.app.arm_after_speech = True
        self.app.conversing = True


# -- HUD window + Pilot overlay --------------------------------------------------------------------

EDGE = next(
    (
        p
        for p in (
            Path(os.environ.get("ProgramFiles(x86)", ""))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", ""))
            / "Microsoft/Edge/Application/msedge.exe",
        )
        if p.is_file()
    ),
    None,
)


def _hud_window() -> int:
    """The open HUD app window (Edge, titled just "EDITH"), or 0."""
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []

    def check(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64)
        user32.GetClassNameW(hwnd, cls, 64)
        if title.value == "EDITH" and cls.value == "Chrome_WidgetWin_1":
            found.append(hwnd)
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(check)
    user32.EnumWindows(proc, 0)
    return found[0] if found else 0


def open_hud() -> None:
    """Open the HUD in its own app window (no tabs, no address bar) once the web server
    is up, or bring the one already open to the front."""
    if hwnd := _hud_window():
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Windows only lets a background app raise a window right after a key press.
        user32.keybd_event(0x12, 0, 0, 0)  # Alt down
        user32.keybd_event(0x12, 0, 2, 0)  # Alt up
        user32.SetForegroundWindow(hwnd)
        return

    def go():
        # Wait for EDITH's own HUD. Check 127.0.0.1 first so Windows doesn't stall
        # on IPv6 ::1 when Vite binds strictly to 127.0.0.1.
        url = HUD
        for _ in range(120):
            env = os.environ.get("EDITH_HUD_PORT", "")
            ports = [int(env)] if env.isdigit() else range(5173, 5183)
            found = next(
                (
                    (p, h)
                    for p in ports
                    if _port_open(p) and (h := _hud_host(p)) is not None
                ),
                None,
            )
            if found:
                port, host = found
                url = f"http://{host}:{port}/edith?app=1"  # app=1: the page can float
                break
            time.sleep(1)
        log.info("Opening EDITH HUD window at %s (edge=%s)", url, bool(EDGE))
        if EDGE:  # fixed exe paths, arg lists, no shell (semgrep false positive)
            profile = HOME_DIR / "hud-profile"
            profile.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [
                    str(EDGE),
                    f"--user-data-dir={profile}",
                    f"--app={url}",
                    "--window-size=1280,820",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-extensions",  # memory and disk her window doesn't need
                    "--disk-cache-size=52428800",
                ],  # nosemgrep
                creationflags=NOWIN,
            )
        else:
            webbrowser.open(url)

    threading.Thread(target=go, daemon=True, name="edith-open-hud").start()


_HUD_RECT: list[int] = []  # where the HUD window was before it floated


def float_hud(on: bool) -> None:
    """Vision mode while EDITH works on the PC: shrink the HUD window to a small camera
    that stays on top of every app (drag it by its title bar), then put it back."""
    from ctypes import wintypes

    user32, hwnd = ctypes.windll.user32, _hud_window()
    if not hwnd or on == bool(_HUD_RECT):
        return
    flags = 0x0010 | 0x0040  # SWP_NOACTIVATE | SWP_SHOWWINDOW: never steal focus
    pos = (
        ctypes.WINFUNCTYPE(  # typed, so HWND_TOPMOST (-1) reaches Windows as a pointer
            wintypes.BOOL,
            wintypes.HWND,
            wintypes.HWND,
            *[ctypes.c_int] * 4,
            wintypes.UINT,
        )(("SetWindowPos", user32))
    )
    if on:
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        _HUD_RECT[:] = [r.left, r.top, r.right - r.left, r.bottom - r.top]
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE: un-maximize first
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        k = user32.GetDpiForSystem() / 96
        w, h = round(400 * k), round(290 * k)
        x, y = work.right - w - round(16 * k), work.bottom - h - round(16 * k)
        pos(hwnd, -1, x, y, w, h, flags)  # HWND_TOPMOST
    else:
        pos(hwnd, -2, *_HUD_RECT, flags)  # HWND_NOTOPMOST
        _HUD_RECT.clear()


class PilotOverlay:
    """Hidden Tk host for Pilot mode's top-center status pill (visible only while Pilot runs)."""

    KEY = "#010203"  # this colour is see-through on Windows
    SIZE = 96

    def __init__(self, app: EdithApp):
        import tkinter as tk

        self.app = app
        self.SIZE = round(
            96 * ctypes.windll.user32.GetDpiForSystem() / 96
        )  # same look at any display scale
        self.root = tk.Tk()
        self.root.withdraw()
        self.tick = 0
        sw = self.root.winfo_screenwidth()
        self._pill_init(tk, sw)
        self._frame()

    def _pill_init(self, tk, sw: int) -> None:  # noqa: ANN001
        """Pilot mode's pill (drawn by pilot_pill): top centre, see-through to clicks."""
        from edith import pilot_pill

        self.pill_k = self.SIZE / 96
        w, h = round(pilot_pill.W * self.pill_k), round(pilot_pill.H * self.pill_k)
        self.pill = tk.Toplevel(self.root)
        self.pill.overrideredirect(True)
        self.pill.attributes("-topmost", True, "-transparentcolor", self.KEY)
        self.pill.configure(bg=self.KEY)
        self.pill_label = tk.Label(self.pill, bg=self.KEY, bd=0, highlightthickness=0)
        self.pill_label.pack()
        self.pill.geometry(f"{w}x{h}+{(sw - w) // 2}+{round(10 * self.pill_k)}")
        self.pill.withdraw()
        self.pill_shown = False
        self.pill_last: tuple = ()
        self.pill.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.pill.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE: layered, click-through
        user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)

    def _pill_frame(self) -> None:
        from PIL import ImageTk

        from edith import pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if bool(status) != self.pill_shown:
            (self.pill.deiconify if status else self.pill.withdraw)()
            self.pill_shown = bool(status)
        if not status:
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        secs = (
            time.time() - info["since"] if working and info["since"] else info["took"]
        )
        frame = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if frame == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = frame
        self.pill.attributes("-topmost", True)
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.pill_k)
        self.pill_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.pill_label.configure(image=self.pill_img)

    def _frame(self):
        if self.app.done:
            self.root.destroy()
            return
        self.tick += 1
        self._pill_frame()
        self.root.after(70, self._frame)

    def run(self):
        self.root.mainloop()


# -- tray app -----------------------------------------------------------------------------------


class EdithApp:
    COLORS = {
        # Optic: white when waiting, cyan when live
        "idle": (234, 244, 255),
        "follow": (94, 231, 255),
        "hearing": (94, 231, 255),
        "thinking": (143, 233, 255),
        "speaking": (94, 231, 255),
        "paused": (110, 110, 110),
        "standby": (70, 90, 110),
        "error": (180, 0, 200),
        "starting": (110, 110, 110),
    }
    TIPS = {
        "idle": 'EDITH: say "EDITH"',
        "follow": "EDITH: listening for your follow-up",
        "hearing": "EDITH: hearing you",
        "thinking": "EDITH: thinking",
        "speaking": "EDITH: speaking",
        "paused": "EDITH: microphone off",
        "standby": 'EDITH: standby (say "Edith")',
        "error": "EDITH: microphone problem (see desktop.log)",
        "starting": "EDITH: starting up",
    }

    # Her idle colour follows her mood (presence.py); "composed" keeps the Optic white.
    MOOD_IDLE = {
        "bright": (170, 255, 230),
        "watchful": (255, 214, 150),
        "concerned": (255, 150, 140),
        "quiet": (140, 160, 200),
    }

    def __init__(self):
        self.started = time.time()
        self.mood = ""
        self.s = load_settings()
        from edith.live_voice.turn import LiveTurn

        self.mouth = Mouth(self.s)
        self.turn = LiveTurn(float(self.s.get("follow_up_s") or 15))
        self.brain = Brain(self.mouth, self.turn)
        self.ears = Ears(self)
        self.hud_listening = False
        self.hud_active = False
        self._hud_seen = False
        self._hud_down_since = 0.0
        self._boot_at = 0.0
        self._hud_reopened = False
        self.pilot = ""  # Pilot mode's status while it is on ("" = off)
        self.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
        self.conversing = False
        self.armed_until = (
            0.0  # after a bare "Edith": one command without her name until then
        )
        self.arm_after_speech = False
        self.kill_seen = -1.0  # the last kill switch press this app has acted on
        self.interrupt_seen = -1.0  # the last interrupt (HUD tap) this app has acted on
        self.state = ""
        self.icon = None
        self.done = False

    @property
    def interface_active(self) -> bool:
        """True while the EDITH HUD window or /edith web interface is open."""
        return bool(self.hud_active or _hud_window())

    def _image(self, rgb):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((4, 4, 60, 60), outline=rgb + (255,), width=6)
        d.ellipse((22, 22, 42, 42), fill=rgb + (255,))
        return img

    def set_state(self, state: str) -> None:
        if state == self.state or self.icon is None:
            return
        self.state = state
        report_state(state)
        idle = state == "idle" and self.mood in self.MOOD_IDLE
        self.icon.icon = self._image(
            self.MOOD_IDLE[self.mood] if idle else self.COLORS[state]
        )
        self.icon.title = self.TIPS[state] + (f" ({self.mood})" if self.mood else "")

    def _events(self) -> None:
        """Speak reminders / morning brief while the interface is active, and shut
        down once the EDITH interface is closed."""
        vision = False
        while not self.done:
            active = False
            try:
                d = httpx.get(
                    f"{API}/v1/edith/events", params={"client": "desktop"}, timeout=5
                ).json()
                self.hud_listening = bool(d.get("hud_listening"))
                self.hud_active = bool(d.get("hud_active"))
                active = self.interface_active
                if active:
                    self._hud_seen = True
                    self._hud_down_since = 0.0
                kill_at = float(d.get("kill_at") or 0)
                if self.kill_seen >= 0 and kill_at > self.kill_seen:
                    self._silence()
                self.kill_seen = kill_at
                int_at = float(d.get("interrupt_at") or 0)
                if self.interrupt_seen >= 0 and int_at > self.interrupt_seen:
                    self.mouth.stop()  # the HUD's Interrupt: quiet here too, still awake
                    self.brain.interrupt()
                self.interrupt_seen = int_at
                if (mood := d.get("mood") or "") != self.mood:
                    self.mood = mood
                    if self.state == "idle":  # repaint the orb now
                        self.state = ""
                        self.set_state("idle")
                vision = bool(d.get("vision_on"))
                float_hud(vision and bool(d.get("vision_mini")))
                self.pilot = (
                    (d.get("pilot_status") or "ready") if d.get("pilot_on") else ""
                )
                self.pilot_info = {
                    k: d.get(f"pilot_{k}") or 0 for k in ("step", "since", "took")
                }
                if d.get("restart_at", 0) > self.started:  # "EDITH, restart yourself"
                    self._restart()
                if active:
                    for ev in d.get("events", []):
                        if (
                            time.time() - ev.get("ts", 0) < 600
                        ):  # don't read out stale reminders
                            self.mouth.say(_persona(ev["text"]))
                            if self.icon is not None:
                                self.icon.notify(ev["text"][:250], "EDITH")
            except Exception:
                active = self.interface_active
                if active:
                    self._hud_seen = True
                    self._hud_down_since = 0.0

            if not active:
                now = time.time()
                if self._hud_seen:
                    if not self._hud_down_since:
                        self._hud_down_since = now
                    elif now - self._hud_down_since >= 6:
                        log.info("EDITH interface closed; shutting down")
                        self.shutdown()
                        return
                elif self._boot_at and now - self._boot_at >= 120:
                    if not self._hud_reopened:
                        # A slow start: the window failed, or was closed while she was
                        # still loading. She is ready now, so open it again before giving up.
                        log.info("No EDITH window after 2 minutes; opening it again")
                        self._hud_reopened = True
                        self._boot_at = now
                        open_hud()
                        continue
                    log.info("EDITH interface did not become active; shutting down")
                    self.shutdown()
                    return

            # the float and Pilot's pill follow quickly
            time.sleep(1 if vision or self.pilot else 2)

    def _restart(self) -> None:
        """Finish speaking, stop the services this app started, and exit: the watchdog
        starts a fresh copy, which starts the server again on the current code.
        ponytail: a server this app didn't start keeps running its old code."""
        end = time.time() + 15
        while self.mouth.speaking and time.time() < end:
            time.sleep(0.2)
        log.info("Restarting on request")
        stop_services()
        stop_server()
        os._exit(3)  # nonzero: the watchdog restarts us

    def _silence(self) -> None:
        """The kill switch: stop talking and drop the answer being streamed."""
        self.mouth.stop()
        self.brain.interrupt()
        self.armed_until, self.arm_after_speech = 0.0, False
        self.conversing = False
        self.turn.standby()

    def interrupt(self, *_a, say: bool = True) -> None:
        """Tap to interrupt: stop talking and stop the current task, keep listening
        (still awake). The tray item, Ctrl+Alt+I, the HUD's Interrupt button and "stop"."""
        from edith.live import latency

        latency.mark("barge_in")
        self.mouth.stop()
        latency.mark("silent")
        self.brain.interrupt()
        if self.turn.state.name != "STANDBY":
            self.turn.interrupted()

        def tell() -> None:
            try:
                r = httpx.post(f"{API}/v1/edith/interrupt", timeout=4)
                r.raise_for_status()
                d = r.json()
                self.interrupt_seen = float(d.get("at") or self.interrupt_seen)
                if say and d.get("say") and d["say"] != "Okay.":
                    self.mouth.say(d["say"])
            except Exception:
                log.warning("Interrupt: the server didn't answer", exc_info=True)

        threading.Thread(target=tell, daemon=True, name="edith-interrupt").start()

    def _kill(self, *_a) -> None:
        """The kill switch (tray, Ctrl+Alt+K, "stop everything"). Silent at once; the
        signal file reaches the server even when its routes don't answer; the route
        then says what was stopped."""
        self._silence()
        from edith.server import kill_switch

        try:
            p = kill_switch.signal_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            log.warning("Kill switch: couldn't write the signal file", exc_info=True)
        try:
            r = httpx.post(f"{API}/v1/edith/kill", timeout=4)
            r.raise_for_status()
            d = r.json()
            self.kill_seen = float(d.get("at") or self.kill_seen)
            self.mouth.say(d.get("say") or "Stopped.")
        except Exception:
            log.warning("Kill switch: the server's route didn't answer", exc_info=True)
            self.mouth.say(
                "Stopping. If anything keeps going, press Escape twice, then restart me."
            )

    def _control_watch(self) -> None:
        """Long-poll the Rust condvar endpoint so kill/interrupt reacts in milliseconds."""
        seen_seq = 0
        while not self.done:
            try:
                r = httpx.get(
                    f"{API}/v1/edith/control/wait",
                    params={"seq": seen_seq, "timeout_ms": 25000},
                    timeout=30,
                )
                if not r.is_success:
                    time.sleep(0.5)
                    continue
                d = r.json()
                seq = int(d.get("seq") or 0)
                if d.get("changed") and seq > seen_seq:
                    seen_seq = seq
                    kind = d.get("kind")
                    if kind == "kill":
                        self.kill_seen = max(
                            self.kill_seen, float(d.get("kill_at") or 0)
                        )
                        self._silence()
                    elif kind == "interrupt":
                        self.interrupt_seen = max(
                            self.interrupt_seen, float(d.get("interrupt_at") or 0)
                        )
                        self.mouth.stop()
                        self.brain.interrupt()
                elif seq > seen_seq:
                    seen_seq = seq
            except Exception:
                time.sleep(0.5)

    def _hotkey(self) -> None:
        """Ctrl+Alt+K / Ctrl+Alt+I anywhere: polled every 15 ms (no global hook to get stuck)."""
        u = ctypes.windll.user32
        was = was_tap = False
        while not self.done:
            down = all(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0x12, 0x4B))
            if down and not was:
                log.info("Kill switch: Ctrl+Alt+K")
                threading.Thread(target=self._kill, daemon=True).start()
            was = down
            tap = all(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0x12, 0x49))
            if tap and not was_tap:
                log.info("Interrupt: Ctrl+Alt+I")
                self.interrupt()
            was_tap = tap
            time.sleep(0.015)

    @staticmethod
    def _voice_interrupt() -> bool:
        from edith.live import prefs

        return bool(prefs.load()["voice_interrupt"])

    def _toggle_voice_interrupt(self, *_a) -> None:
        from edith.live import prefs

        prefs.save({"voice_interrupt": not self._voice_interrupt()})

    def _set_pilot(self, on: bool) -> None:
        try:
            r = httpx.post(f"{API}/v1/edith/pilot", params={"on": on}, timeout=5)
            self.pilot = ("ready" if r.json().get("on") else "") if r.is_success else ""
            self.mouth.say(r.json().get("say", ""))
        except Exception:
            log.warning("Couldn't switch Pilot mode", exc_info=True)

    def _toggle(self, key: str):
        def fn(_icon, _item):
            self.s[key] = not self.s[key]
            save_settings(self.s)
            if key == "listening" and not self.s[key]:
                self.mouth.stop()

        return fn

    def _set_mic(self, name: str):
        def fn(_icon, _item):
            self.s["mic"] = name
            save_settings(self.s)
            self.ears.restart.set()

        return fn

    def menu(self):
        import pystray
        from pystray import MenuItem as Item

        mics = [
            Item(
                n,
                self._set_mic(n),
                checked=lambda _i, n=n: self.s["mic"] == n,
                radio=True,
            )
            for n in list_mics()
        ]
        return pystray.Menu(
            Item("EDITH", lambda *_: open_hud(), default=True),
            Item("Interrupt (stop talking and the task, Ctrl+Alt+I)", self.interrupt),
            Item("Stop everything (kill switch, Ctrl+Alt+K)", self._kill),
            Item(
                "Interrupt by voice (talk over EDITH)",
                self._toggle_voice_interrupt,
                checked=lambda _i: self._voice_interrupt(),
            ),
            pystray.Menu.SEPARATOR,
            Item(
                'Listening ("EDITH")',
                self._toggle("listening"),
                checked=lambda _i: self.s["listening"],
            ),
            Item(
                "Private voice (offline, robotic)",
                self._toggle("private_voice"),
                checked=lambda _i: self.s["private_voice"],
            ),
            Item("Microphone", pystray.Menu(*mics)),
            Item(
                "Start with Windows",
                lambda *_: set_autostart(not autostart_on()),
                checked=lambda _i: autostart_on(),
            ),
            Item(
                "Pilot mode (I drive the PC)",
                lambda *_: self._set_pilot(not self.pilot),
                checked=lambda _i: bool(self.pilot),
            ),
            pystray.Menu.SEPARATOR,
            Item(
                "Support EDITH",
                lambda *_: webbrowser.open(
                    "https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system"
                ),
            ),
            Item("Quit EDITH", self.quit),
        )

    def shutdown(self) -> None:
        if self.done:
            return
        self.done = True
        self.mouth.stop()
        stop_services()
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass

    def quit(self, icon, _item) -> None:
        self.shutdown()

    def _boot(self) -> None:
        self.set_state("starting")
        up = ensure_services()
        self._boot_at = time.time()
        # Online as soon as the brain answers; the voice models keep loading in the background.
        self.set_state("idle" if up else "error")
        threading.Thread(target=self._events, daemon=True, name="edith-events").start()
        threading.Thread(
            target=self._control_watch, daemon=True, name="edith-control-watch"
        ).start()
        threading.Thread(
            target=self._hotkey, daemon=True, name="edith-kill-hotkey"
        ).start()
        threading.Thread(target=self.ears.run, daemon=True, name="edith-ears").start()
        threading.Thread(
            target=keep_server,
            args=(lambda: self.done,),
            daemon=True,
            name="edith-server-keeper",
        ).start()
        if up:
            self.mouth.say(
                "EDITH online. Self-dev mode is armed — what are we building, sir?"
            )
        else:  # the server keeper below keeps trying and logs why
            self.mouth.say(
                "My brain is not connected yet. I'm still trying to start it."
            )

    def run(self) -> None:
        import pystray

        self.icon = pystray.Icon(
            "edith",
            self._image(self.COLORS["starting"]),
            "EDITH: starting up",
            self.menu(),
        )
        threading.Thread(target=self._boot, daemon=True, name="edith-boot").start()
        self.icon.run_detached()  # tray runs in the background; Pilot's overlay needs the main thread
        PilotOverlay(self).run()


def watchdog() -> None:
    """Run the app in a child process and start it again if it crashes.

    The audio and tray libraries are native code; a crash there (Windows heap corruption)
    can't be caught in Python. Quit from the tray exits with 0 and ends this too.
    """
    args = [a for a in sys.argv[1:] if a != "--child"]
    crashes: list[float] = []
    while True:
        rc = subprocess.call(
            [sys.executable, "-m", "edith.edith_desktop", "--child", *args]
        )
        if rc == 0:
            return
        now = time.time()
        crashes = [t for t in crashes if now - t < 300] + [now]
        log.error("EDITH desktop exited with code %#x; restarting", rc & 0xFFFFFFFF)
        if len(crashes) > 5:  # crashing over and over: stop instead of looping forever
            log.error("EDITH desktop keeps crashing; giving up")
            return
        time.sleep(3)


def main() -> None:
    HOME_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        filename=HOME_DIR / "desktop.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per 4-second poll
    if "--child" not in sys.argv:
        watchdog()
        return
    # One copy only (a second one would answer every question twice).
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\EdithDesktop")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        if "--open" in sys.argv:  # already running: the shortcut just opens the window
            open_hud()
            time.sleep(3)
        return
    try:  # draw Pilot's pill at real pixels (sharp) instead of letting Windows stretch it
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    load_env()
    open_hud()  # always open the EDITH interface on launch or restart
    try:
        EdithApp().run()
    except Exception:
        log.exception("EDITH desktop crashed")
        raise


if __name__ == "__main__":
    if "--check" in sys.argv:  # quick self-check, no mic or tray
        assert (
            _WAKE_PREFIX.sub("", "Hey EDITH, what's the time?").strip()
            == "what's the time?"
        )
        assert (
            _WAKE_PREFIX.match(" He Edith")
            and _WAKE_PREFIX.match("Hey, Eddie.")
            and not _WAKE_ANY.search("Edit this document")
        )
        assert _HALLUCINATION.match("Thank you.") and not _HALLUCINATION.match(
            "thank you for the help"
        )
        assert _STOP.match("stop") and not _STOP.match("stop the music")
        print("mic:", pick_mic(""), list_mics())
        print("desktop checks ok")
    else:
        main()
