# E.D.I.T.H — Ribbon Orb design system

The HUD is E.D.I.T.H's command centre: a black room lit by one orb of interlaced light
ribbons, where every arc and gauge around it reports something real. It's a mission-control screen. At a glance you should know
what she's doing, what she's done, whether she's waiting on you, and how your PC is.

## Direction contract

| Block | Decision |
|---|---|
| **Thesis** | A command centre that shows an agent at work, lit by the orb that is her. Spectacle is welcome, but every moving part carries live data or her state. |
| **Own world** | Black room. The orb is a ring of electric blue and violet ribbons with thin amber strands, a dark hollow centre, blue light pooled in its lower inside and small amber glints. Its blue marks what's live, amber marks a task in hand, cool white is for reading. Circular gauges, arcs fanned around the orb, panels with two cut corners, and a dock of round buttons. No logos, characters, suits or film marks. |
| **Story** | Standby: the ribbons drift slowly. She hears you: the ribbons and the fine scale move with your voice, and your words appear under the orb. She thinks: the ribbons turn, faster for harder questions, and the glints light. She acts: the ribbons pull tight, four amber marks lock on, and Mission lists each step. She speaks: the ribbons swell, rings ripple out, and the sentence she is saying is captioned. She needs you: an amber "Your call" card with Yes / No. |
| **First viewport** | Left: clock ring (seconds), Disk / Battery / Download gauges, a small Transcript. Centre: the orb with System diagnostics fanned left (CPU, RAM, GPU, VRAM, Health) and Modes fanned right (Vision, Pilot, Learn), then her state, the captions and the command line. Right: Mission, Brain, Log, plus Self test and Hunt when they run. Top: name, the day by the hour, the brain chip. Bottom: the dock (Mic, Activity, Interrupt, **Stop all**, Settings, Pause motion). |
| **Form** | Square edges with two 14 px cut corners on panels. Thin lit frames. Glow only on live elements (numbers, the core, active modes), never as a default shadow. |
| **Finish** | Boot sequence (three loops draw in), ribbons that turn, gauges that fill smoothly, the lock-on when a tool starts, hover motion on modes and the dock. All of it sits behind `prefers-reduced-motion`, and the dock's Pause motion button stops every ambient loop (WCAG 2.2.2). |

## Tokens

| Token | Value | Use |
|---|---|---|
| `--bg` | `#020207` | Room |
| `--ink` | `#e6e9ff` | Text and structure |
| `--muted` | `#9aa2cc` | Secondary text (over 6:1 on the panels) |
| `--acc` | `#8ea2ff` (Orb blue, default) | What is live: bars, her lines, active modes |
| `--amber` | `#ffc56b` | A task in hand: status, lock-on marks |
| `--faint` / `--hair` | accent at 26% / 12% | Frames and tracks |
| `--warn` | `#ffb020` | Interrupt, waiting for you, high load |
| `--danger` | `#ff4d4d` | Stop all, failed steps, errors |
| `--ok` | `#5ef2a6` | Finished steps, passing checks, link up |

The theme swatches in Settings still change `--acc`, and the orb recolours to match. Only Orb blue keeps the full
blue, violet and amber palette.

## Type

- **Labels and display:** Barlow Condensed 500/600/700, self-hosted (OFL). Uppercase, tracking .12–.42em.
- **Reading:** Segoe UI Variable / system UI, 14–16 px.
- **Numbers and data only:** JetBrains Mono 400/500, self-hosted (OFL), tabular figures.

## Components

- **Gauge:** a native `<progress>` ring (conic gradient; `@property --value` for smooth fills; mask fallback where `background-clip: border-area` is missing). The value and unit sit inside, the label and one detail line below.
- **Orb:** a 2D canvas (`src/lib/holoCore.ts`). Each ribbon is a sheet of thin lines between two bent loops; the bloom is the same picture drawn at 56 px and enlarged. At most 30 frames a second, 15 in standby, none while the window is hidden.
- **Captions:** your line, then the sentence she is saying (`src/lib/captions.ts`). They cover this window's voice and the desktop app's, stay for the turn plus reading time, and can be switched off in Settings. Hidden from screen readers, because the Transcript is the one live region.
- **Transcript:** 196 px tall by default, with buttons to make it tall, trim, clear or fold it.
- **Arcs:** list items placed with CSS `sin()` / `cos()` around the orb. Below 1200 px they become a row.
- **Dock:** round buttons with a dashed outer ring that turns on hover. Stop all is the largest, in red, and pulses while a task or Pilot runs.

## Rules

- No eyebrow labels above headings, no gradient text, no emoji or Unicode glyph icons (use lucide icons).
- Every animation runs only under `prefers-reduced-motion: no-preference` and pauses with `.jv-still`.
- Live data or nothing: a gauge with no data shows "—", never a made-up number. Without a battery, the Power gauge shows "AC".
