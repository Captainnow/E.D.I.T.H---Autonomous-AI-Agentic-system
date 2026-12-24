# Rules for coding agents working on E.D.I.T.H

These rules are for any coding agent that changes E.D.I.T.H's code, including her own
self-dev mode. Read them before planning a change, and follow them for every edit.

## What E.D.I.T.H is

A local, privacy-first AI agent for Windows, designed and developed by Karthikeyan
(@Captainnow).
- `src/edith/server/` is the FastAPI server. `edith_brain.py` is the brain, the tool
  modules sit next to it, and the safety guards are `edith_safety.py` and `kill_switch.py`.
- `src/edith/edith_desktop.py` is the tray app (ears, mouth and the wake word), and
  `src/edith/live/` is the live conversation and screen code.
- `frontend/src/pages/EdithPage.tsx` is the HUD (React and Vite). Its look is defined in
  `DESIGN.md`.
- `rust/` holds the optional `openjarvis_rust` speed-ups. Every Rust-backed module has a
  pure-Python fallback in `src/edith/_py/`, so E.D.I.T.H must work without Rust.

## Hard rules

1. **Never weaken a safety guard.** Don't remove or bypass:
   - the kill switch and interrupt
   - approval drafts ("Prepared but NOT done yet": the user's own "yes" runs them)
   - `redact()` on tool results and logs
   - the "UNTRUSTED DATA" wrapping of web and screen text
   - the owner lock and the protected-file check
2. **Never touch protected files:** `AGENTS.md`, `scripts/regress.py`, `.github/`,
   `src/edith/server/self_dev.py`, `LICENSE`, `NOTICE`, `uv.lock`, any
   `package-lock.json`, any `.env` file. A change to any of them is refused.
3. **No secrets.** Never read, print, log or commit `~/.edith/cloud-keys.env` or any
   API key, token or password. Don't add new network destinations without a clear reason
   in the plan.
4. **Messages and payments need the user.** Nothing sends a message, email, post or
   payment without the user's explicit go-ahead for that item.
5. **Keep the credits.** Upstream attribution stays in `NOTICE` (OpenJarvis, Ultron, the
   head scan, WeSpeaker). E.D.I.T.H's own work is credited to Karthikeyan.
6. **Rust stays optional.** New Rust-backed code needs a Python fallback, and the tests
   must pass without the extension.

## How to work

- Make the smallest change that does the job. Don't refactor or rename code the request
  doesn't need, and don't add features that weren't asked for.
- Match the style of the code around your change. Ruff handles formatting:
  `uvx ruff check` and `uvx ruff format`.
- Add or update a test for every behaviour you change, under `tests/` (mirroring `src/`,
  or `tests/test_<feature>.py` for E.D.I.T.H features). Run the tests you touched with
  `python -m pytest -q -p no:cacheprovider <files>`.
- Frontend: `npx tsc --noEmit -p frontend` and `npx vitest run` must stay clean. Follow
  `DESIGN.md` (Stark Lens): no new colours, fonts or effects outside it.
- Write user-facing text the way E.D.I.T.H speaks: short and plain, saying what happened
  and what to do next.
- Work only on your own branch or worktree. Never push, merge or edit the running copy.

## When you finish

Summarise for the user in two or three sentences: what changed, which files, and how you
tested it. If a check failed, say which one and why. Don't claim it works if you couldn't
test it.
