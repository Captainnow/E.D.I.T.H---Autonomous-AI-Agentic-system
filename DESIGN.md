# E.D.I.T.H — Holo Command design system

The HUD is E.D.I.T.H's command centre: a holographic blue room where every ring, arc and
gauge reports something real. It's a mission-control screen. At a glance you should know
what she's doing, what she's done, whether she's waiting on you, and how your PC is.

## Direction contract

| Block | Decision |
|---|---|
| **Thesis** | A holographic command centre that shows an agent at work. Spectacle is welcome, but every moving part carries live data or her state. |
| **Own world** | Deep navy room with a faint light grid, holographic blue for what's live, cool white for reading. Circular gauges, a reactor core of rings, arcs fanned around it, panels with two cut corners, and a dock of round buttons. No logos, characters, suits or film marks. |
| **Story** | Standby: the reactor drifts slowly. She hears you: the tick scale and level arc follow your voice. She thinks: the segment ring sweeps and the spokes turn. She acts: the four brackets lock on, the hex core lights, and Mission lists each step. She needs you: an amber "Your call" card with Yes / No. |
| **First viewport** | Left: clock ring (seconds), Disk / Battery / Download gauges, Comms. Centre: the reactor with System diagnostics fanned left (CPU, RAM, GPU, VRAM, Health) and Modes fanned right (Vision, Pilot, Learn), then her state and the command line. Right: Mission, Brain, Log, plus Self test and Hunt when they run. Top: name, the day by the hour, the brain chip. Bottom: the dock (Mic, Activity, Interrupt, **Stop all**, Settings, Pause motion). |
| **Form** | Square edges with two 14 px cut corners on panels. Thin lit frames. Glow only on live elements (numbers, the core, active modes), never as a default shadow. |
| **Finish** | Boot sequence, rings that turn, gauges that fill smoothly, the lock-on when a tool starts, hover motion on modes and the dock. All of it sits behind `prefers-reduced-motion`, and the dock's Pause motion button stops every ambient loop (WCAG 2.2.2). |

## Tokens

| Token | Value | Use |
|---|---|---|
| `--bg` | `#020a14` | Room |
| `--ink` | `#d6f3ff` | Text and structure |
| `--muted` | `#86aec6` | Secondary text (over 6:1 on the panels) |
| `--acc` | `#2ec5ff` (Holo blue, default) | What is live: rings, bars, her lines, active modes |
| `--faint` / `--hair` | accent at 26% / 12% | Frames and tracks |
| `--warn` | `#ffb020` | Interrupt, waiting for you, high load |
| `--danger` | `#ff4d4d` | Stop all, failed steps, errors |
| `--ok` | `#5ef2a6` | Finished steps, passing checks, link up |

The theme swatches in Settings still change `--acc`.

## Type

- **Labels and display:** Barlow Condensed 500/600/700, self-hosted (OFL). Uppercase, tracking .12–.42em.
- **Reading:** Segoe UI Variable / system UI, 14–16 px.
- **Numbers and data only:** JetBrains Mono 400/500, self-hosted (OFL), tabular figures.

## Components

- **Gauge:** a native `<progress>` ring (conic gradient; `@property --value` for smooth fills; mask fallback where `background-clip: border-area` is missing). The value and unit sit inside, the label and one detail line below.
- **Reactor:** a canvas (`src/lib/holoCore.ts`) inside three slowly turning SVG orbits. It's the only core.
- **Arcs:** list items placed with CSS `sin()` / `cos()` around the reactor. Below 1200 px they become a row.
- **Dock:** round buttons with a dashed outer ring that turns on hover. Stop all is the largest, in red, and pulses while a task or Pilot runs.

## Rules

- No eyebrow labels above headings, no gradient text, no emoji or Unicode glyph icons (use lucide icons).
- Every animation runs only under `prefers-reduced-motion: no-preference` and pauses with `.jv-still`.
- Live data or nothing: a gauge with no data shows "—", never a made-up number. Without a battery, the Power gauge shows "AC".
