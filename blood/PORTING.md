# EDITH in Blood

EDITH is being rewritten in [Blood](https://github.com/anomalyco/blood), one module at a time.
The Python keeps running her until a Blood module has proved itself.

## The rule

1. Port one module, with its own tests.
2. Add it to `tools/compare.py`. It must show **0 different** answers against the Python.
3. Build it on Windows and run the comparison there.
4. Only then switch EDITH to it, with the Python kept as a fallback.

Safety modules fail closed: if a check can't finish, the action needs a yes and the text is
hidden.

## Done: batch 1, the rules (30 December 2026)

| Blood | Python it matches | What it decides |
| --- | --- | --- |
| `turn.blood` | `live_voice/endpointing.py`, `standby.py`, `turn.py`, `live/conversation.py`, phrases in `server/kill_switch.py` | When you've finished, who may interrupt, stop, sleep, stop everything |
| `speech.blood` | `live_voice/text.py` | What is read aloud, and in which pieces |
| `risk.blood` | `live/risk_gate.py` | What needs your yes first |
| `redact.blood` | `redact()` in `_py/server/edith_safety.py` | Hiding keys, codes, cards and passwords |
| `instant.blood` | `live/instant.py` | Commands that need no AI model |
| `norm.blood`, `py.blood`, `unicode_data.blood` | parts of Python itself | Unicode and text rules Blood doesn't have yet |

Checked with Blood 0.0.28 on Linux: 0 different in 360,000 random questions, plus 3,000 for the
turn states. EDITH does not use any of it yet.

The Python these replace is about 1,000 lines. EDITH's daily core (`server`, `live`, `live_voice`,
`edith_desktop.py`, `edith_voice.py`) is about 34,000.

## Next

| Batch | What | Needs |
| --- | --- | --- |
| 2 | Kill switch core, presence, reminders, settings, latency, action log | Blood's SQLite package |
| 3 | The brain: model calls, streaming, tool loop, approvals | An audited TLS library (`tls.awslc`), checked on Windows |
| 4 | The local web server the HUD talks to | Batch 3 |
| 5 | Mouse, keyboard, windows, UI Automation, screenshots | Hand-written Windows bindings |
| 6 | Microphone, Whisper, voice check, speech | C libraries (whisper.cpp, ONNX Runtime) behind Blood |
| 7 | The HUD | Can stay as it is |

Not planned: the research code EDITH doesn't run day to day (`evals`, `learning`, `mining`,
`bench`, `neural_learner`): about 59,000 of the 215,000 lines in `src/edith`, with nothing to gain here.

## Build it on Windows

Blood on Windows is experimental. It needs LLVM (Clang 16 or newer, with `lld-link`), Visual
Studio Build Tools with the C++ workload, and a Windows SDK. Then, in this folder:

    blood test
    blood build edith.main -o edith.exe
    python tools/compare.py

Blood changes often and promises no compatibility before 1.0, so stay on one version until a
batch is finished.
