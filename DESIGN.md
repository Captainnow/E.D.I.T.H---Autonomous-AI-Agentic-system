# E.D.I.T.H — Stark Lens design system

The HUD is what you see **through E.D.I.T.H's glasses**: thin overlays that lock onto what
she's working on, on a near-black background. It is a mission-control screen, not a dashboard.
You should always know three things at a glance: what she's doing, what she's done, and
whether she's waiting on you.

## Direction contract

| Block | Decision |
|---|---|
| **Thesis** | An AR lens that shows an agent at work. Precision over spectacle: every line on screen measures, targets or reports something. |
| **Own world** | Stark-tech optics. Hairline corner brackets instead of boxes, a targeting reticle as her core, gold for what is live, warm "lens white" for structure. No logos, armour, characters or film marks. |
| **Story** | Standby: the lens is dim and still. She hears you: the scale lights with your voice. She thinks: the segment ring spins. She acts: the brackets snap shut on a target and the Mission feed lists each step. She needs you: an amber "Your call" card with Yes / No. |
| **First viewport** | Left: Comms (transcript), with Systems under it. Centre: the reticle core, her state, your live words, then the modes. Right: Mission, the live feed of her steps (the focus of the screen), then Self test and Hunt when they're running. Bottom: the command line. |
| **Form** | Square corners (0–2 px). Corner brackets mark panels; there are no filled cards, no glass blur and no glow halos. Shadows only for real layers (drawers, scrims). |
| **Finish** | One authored motion: the lock-on when a tool starts, plus the boot sequence at launch. Everything else is a calm 160–320 ms ease-out. Reduced motion turns off the boot and slows the core. |

## Tokens

| Token | Value | Use |
|---|---|---|
| `--bg` | `#07080A` | Background |
| `--ink` | `#F2EEE6` | Lens white: text, structure, brackets |
| `--muted` | `#A39E93` | Secondary text (7.4:1 on bg) |
| `--faint` | `rgba(242,238,230,.14)` | Hairlines |
| `--acc` | `#E8B45A` (Stark gold, default) | What is live: her lines, active steps, the core |
| `--warn` | `#FF8A3D` | Interrupt, waiting for you |
| `--danger` | `#FF4B3E` | Stop all, failed steps, errors |
| `--ok` | `#7BD88F` | Finished steps, passing checks |

The theme swatches in Settings still change `--acc`. Gold is the default.

## Type

- **Display and labels:** Barlow Condensed 500/600/700, self-hosted (`/fonts/BarlowCondensed-*.woff2`, OFL). Uppercase, tracking .16–.32em.
- **Body:** Segoe UI Variable / system UI, 14–15 px, line-height 1.5.
- **Numbers and data only:** JetBrains Mono 400/500, self-hosted (OFL), tabular figures. Never used as decoration.

## Rules

- No eyebrow labels above headings, no gradient text, no glass blur, no emoji or Unicode glyph icons (use lucide icons).
- Text contrast is at least 4.5:1; focus rings are 2 px in `--acc`.
- Panels can fold; the folded state shows a one-line summary.
- The core is a canvas reticle (`src/lib/starkCore.ts`). It is the only core; the orb, lens, classic and humanoid looks were retired.
