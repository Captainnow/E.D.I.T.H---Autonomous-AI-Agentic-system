"""EDITH live: one conversation after one "Hey Edith", interruptible by voice or tap,
with the screen read structurally and every action checked before the next.

Privacy first: nothing streams. The screen is read as UI Automation text on the PC;
a picture is taken only to check that an action changed something (compared on the
PC, never sent) or when a control can only be found by sight (the existing
screen_sight path, which refuses when a password box is on screen). EDITH keeps her
own voice: speech in is local Whisper, speech out is her Edge / cloned voice.

  prefs         awake period and "interrupt by voice", shared by the desktop app and HUD
  conversation  sleep phrases and when talking over EDITH interrupts her
  latency       per-turn timings (speech end -> first word, tool round trips)
  models        load a speech model when needed, unload it when idle (RAM)
  perception    the front window as pruned UI elements with short refs (e1, e2...)
  memory        what was on screen and done last, so "the second one" / "that" resolve
  executor      ui_look / ui_act: act on a ref, wait for the window to settle, report back
  instant       zero-LLM instant commands with 15 s scroll repeat memory (from Freefall)
  frame_gate    change-gated screen thumbnails to skip duplicate frames (from Freefall)
  clocks        six-clock per-action latency telemetry with p50/p95 stats (from Freefall)
  app_notes     locked per-app instructions stored in ~/.edith/app-notes.json (from Freefall)
  risk_gate     NFKC/homoglyph/multilingual offline risk classifier (from Freefall)
"""
