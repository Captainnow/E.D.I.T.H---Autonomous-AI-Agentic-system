"""EDITH's neural learner: learn a piece of a task by watching you do it once.

"Edith, learn how to extrude a sketch" opens a click-through recording HUD over
your screen. Every click, drag, scroll and keystroke is stored *without screen
coordinates*: as the ergonomic zone of the app it happened in, the control's
UI Automation signature, and a tiny picture of what was under the pointer.
"Save" compiles the steps into one small ``.eskill`` file (msgpack + zlib).

Learned skills are building blocks, not whole tasks: when you later ask for a
bigger job, EDITH looks up matching skills (skills_index.json, < 10 KB) and runs
them as steps among its other tools. At run time each step is found again by
zone + UIA signature, then the picture (template + ORB), then OCR, then the
workspace landmark, and every run's outcome tunes the skill's weight.

Modules: zones, signature, gestures, eskill, index, recorder (input hooks),
session (start / pause / save), recorder_hud (the overlay, its own small
process), replay, tools (run_skill / list_skills for the brain).
"""
