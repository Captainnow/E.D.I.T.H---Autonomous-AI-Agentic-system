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

## Done: batches 1 and 2 (30 December 2026)

| Blood | Python it matches | What it decides |
| --- | --- | --- |
| `turn.blood` | `live_voice/endpointing.py`, `standby.py`, `turn.py`, `live/conversation.py`, phrases in `server/kill_switch.py` | When you've finished, who may interrupt, stop, sleep, stop everything |
| `speech.blood` | `live_voice/text.py` | What is read aloud, and in which pieces |
| `risk.blood` | `live/risk_gate.py` | What needs your yes first |
| `redact.blood` | `redact()` in `_py/server/edith_safety.py` | Hiding keys, codes, cards and passwords |
| `instant.blood` | `live/instant.py` | Commands that need no AI model |
| `presence.blood` | mood, breaks, greetings and check-ins in `server/presence.py` | When she speaks up, and in what mood |
| `refer.blood` | `resolve()` in `live/memory.py` | "The second one", "that", "the play button" |
| `kill.blood` | the core in `server/kill_switch.py` | Which work a stop has ended |
| `latency.blood` | `live/latency.py` | Where the time goes in a reply |
| `norm.blood`, `py.blood`, `unicode_data.blood` | parts of Python itself | Unicode and text rules Blood doesn't have yet |

Checked with Blood 0.0.28: 0 different answers in 202,500 random questions on Linux, and in
135,000 on the Windows build (run under Wine). EDITH does not use any of it yet: first it has
to pass on her own PC. Double-click `Check Blood.cmd` for that.

Not in these ports: saving to disk, and the waiting and locking around the kill switch. The
Python side still does both.

EDITH's daily core (`server`, `live`, `live_voice`, `edith_desktop.py`, `edith_voice.py`) is
about 34,000 lines of Python. These ports cover about 1,700 of them.

## Next

| Batch | What | Needs |
| --- | --- | --- |
| 3 | Settings, reminders, action log, notes | Blood's SQLite package |
| 4 | The brain: model calls, streaming, tool loop, approvals | An audited TLS library (`tls.awslc`), checked on Windows |
| 5 | The local web server the HUD talks to | Batch 4 |
| 6 | Mouse, keyboard, windows, UI Automation, screenshots | Hand-written Windows bindings |
| 7 | Microphone, Whisper, voice check, speech | C libraries (whisper.cpp, ONNX Runtime) behind Blood |
| 8 | The HUD | Can stay as it is |

Not planned: the research code EDITH doesn't run day to day (`evals`, `learning`, `mining`,
`bench`, `neural_learner`): about 59,000 of the 215,000 lines in `src/edith`, with nothing to gain here.

## Building the Windows program

`edith.exe` is built on Linux or WSL with `tools/build_windows.sh`. It doesn't need Visual
Studio: `tools/windows/` stands in for the few pieces of Microsoft's start-up code it uses,
and the rest is already part of Windows 10 and 11. This is our own shortcut, not a build
the Blood project supports.

Blood changes often and promises no compatibility before 1.0, so stay on one version until a
batch is finished.
