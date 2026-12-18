<div align="center">

<img width="1280" height="400" alt="edith-banner" src="https://github.com/user-attachments/assets/9384ea80-a938-4a93-850b-81974e778f21" />

# E.D.I.T.H — Autonomous AI Agentic System

### Talk to your PC. It answers. Then it does the work.

One free, open-source Windows app: a full voice assistant **and** Pilot, an AI that drives your PC by voice. A free alternative to OpenAI's Skydive.

| 🎙️ **Ask it anything** | 🖱️ **Let it take the mouse** |
| :---: | :---: |
| <img src="assets/edith-demo.png" alt="The E.D.I.T.H Optic-cyan neural core in standby mode" width="400"> | <img src="assets/pilot-demo.png" alt="Pilot mode active in the E.D.I.T.H HUD with the Pilot status pill and speaking core" width="400"> |
| *"EDITH, what's the weather, and when's my first meeting?"*<br>A spoken answer in a second or two. | *"EDITH, pilot mode. Add 12 and 30."* Then: *"Now multiply 7 by 8."*<br>An AI cursor clicks it all. Nobody touches the mouse. |

**One repo. $0. Windows 10/11. With Voice ID, it answers to you, not the TV.**

[![License](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)](#quick-start)
[![Price](https://img.shields.io/badge/price-%240-brightgreen)](#is-it-really-free)
[![Local-first](https://img.shields.io/badge/servers-127.0.0.1%20only-red)](#privacy)

**[⚡ Quick start](#quick-start)** · [What you can say](#what-you-can-say) · [vs. Skydive](#pilot-vs-openai-skydive) · [All features](#everything-it-does) · [Privacy](#privacy)

</div>

---

## What you can say

Wake it with **"EDITH"**. Ask, and it answers out loud. Say **"pilot mode"**, and it takes the mouse.

| You say | What happens |
|---|---|
| 🌦️ *"EDITH, what's the weather, and when's my first meeting?"* | Answers out loud from your Google Calendar and the forecast. |
| ⏰ *"EDITH, remind me to call Mom at 7."* | Sets the reminder. You get it at 7. |
| 👀 *"EDITH, what's on my screen?"* | A **local** vision model looks and explains. The screenshot never leaves your PC. |
| 📧 *"EDITH, any new mail from my boss?"* | Reads your Gmail and can draft a reply. It never sends mail on its own. |
| 🎟️ *(example)* *"Pilot mode. Find flights from Hyderabad to Delhi this Friday."* | Opens the travel site, types the cities and date, hits **Search**. You pick the seat and pay. |
| ✍️ *(example)* *"Pilot mode. Post on X: I just taught my PC to listen to me."* | Writes the post in your open X tab, then waits for your **"yes"** before it hits Post. |
| 🎵 *(example)* *"Pilot mode. Open YouTube and play lo-fi music."* | Switches to YouTube, searches, clicks play. |

<sub>The Pilot rows marked "example" are things you can ask; how far it gets on a busy website depends on the site and the free model you use.</sub>

**No internet?** The voice assistant keeps working on a local model. **Someone else talking?** It ignores them: Voice ID only answers you.

---

## Why one repo beats three apps

You don't need a voice assistant from one project, a "computer use" agent from another and a paid plan for the good model. EDITH is all of it, in one install:

- 🎙️ **A real voice assistant.** Offline "EDITH" wake word, offline speech-to-text, spoken answers in a second or two, reminders, calendar, Gmail, web search, memory.
- 🖱️ **An AI that drives your PC.** Pilot reads the buttons on screen by name, the way a screen reader does, and clicks them for you. It's a free alternative to OpenAI's Skydive, and it runs on Windows today.
- 💸 **Free.** Free NVIDIA and OpenRouter models, or a local model on your own PC. No credit card, no subscription.
- 🔐 **It answers to you.** Voice ID learns your voice on your PC and ignores voices it doesn't recognise as yours, like the TV, a YouTube video or a friend shouting "EDITH".
- 🛑 **You stay in charge.** Press **Esc twice** or move your mouse and Pilot stops. It asks before anything that deletes, sends, buys or installs, and it refuses to type passwords or card numbers.
- 🧑‍💻 **Open source.** Apache 2.0. Read every line, change anything, ship your own.

If you want AI that works for you and not for a subscription, **a ⭐ is how more people find it.**

---

## Pilot vs. OpenAI Skydive

| | OpenAI Skydive | **EDITH** |
|---|---|---|
| Price | Paid ChatGPT Pro or Business Premium plan | **Free** |
| Runs on | macOS (Windows "soon") | **Windows 10/11** |
| Region limits | Pro: not yet in the EEA, UK or Switzerland | **None from us** |
| Open source | No | **Yes, Apache 2.0** |
| Works without internet | Not stated | **The voice assistant does** (local model). Pilot needs a model to plan clicks. |
| How it sees your screen | Live video of your whole desktop | Button and field names as text, plus one picture of a window only when an icon has no name |
| Asks before risky actions | Yes | Yes |
| Stop it | Esc twice, or take the mouse | Esc twice, or move the mouse |
| Ignores other voices | Not stated | **Yes** |

<sub>Skydive details from [OpenAI's announcement](https://openai.com/index/meet-skydive/), checked December 17, 2026. We haven't raced them, so we don't claim Pilot is faster. EDITH is not affiliated with OpenAI.</sub>

---

## Quick start

You need **Windows 10/11**, [uv](https://docs.astral.sh/uv/getting-started/installation/), [Node.js 22+](https://nodejs.org) and a microphone.

```bash
git clone https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system.git
cd E.D.I.T.H---Autonomous-AI-Agentic-system
uv sync --extra desktop --extra voice --extra edith-desktop --extra browser
cd frontend && npm install && cd ..
```

Grab a free key at **[build.nvidia.com](https://build.nvidia.com)** (starts with `nvapi-`) and set up the free model router in [steps 3 and 4](#3-free-nvidia-nemotron-api-key). Then double-click **`Start EDITH.cmd`** and try:

> **"EDITH, what's the weather?"** … then **"EDITH, pilot mode. Open Calculator and add 12 and 30."**

Pilot looks at up to 8 screens per request. For a long job it stops and asks; say *"keep going"* and it carries on.

---

## Everything it does

- 🎙️ **Hands-free.** Offline "EDITH" wake word, offline speech-to-text, a deep metallic voice.
- ⚡ **Instant commands.** Time, volume, media, brightness, lock and opening apps run in about 0.1 s with no AI call at all.
- 🧰 **Real tools.** Weather, web search, reminders and a morning brief, Google Calendar, Gmail (read and draft), memory, files, clipboard, browser automation, "what's on my screen".
- 🖱️ **Pilot mode.** Drives any Windows app or website by voice, reusing the windows and tabs you already have open.
- 🏠 **Works offline.** No internet? It falls back to a local [Ollama](https://ollama.com) model that runs on a 4 GB GPU.
- 🆓 **Any brain you like.** Free NVIDIA Nemotron and OpenRouter models by default, or your own key for Gemini, OpenAI, Claude, GLM, DeepSeek or any OpenAI-compatible service.
- 📱 **Telegram.** Send a text or a voice note from your phone, get a voice reply back.
- 💠 **Looks the part.** A full-screen sci-fi HUD with a live neural orb. Prefer a face? Say *"humanoid mode"*.

<div align="center">
<img src="assets/edith-looks.png" alt="The E.D.I.T.H HUD: the Optic-cyan neural core on the left, the humanoid Sentinel hologram on the right" width="820">
</div>

---

## Privacy

- Everything listens on `127.0.0.1` only. Telemetry from upstream is switched off.
- Your wake word, speech-to-text and voiceprint stay on your PC. Only the text of your request goes to the AI model you chose, and the voice assistant can run fully local.
- API keys, one-time codes and card numbers are scrubbed before anything reaches a cloud model.
- "What's on my screen" uses a **local** vision model; those screenshots never leave your PC.
- When you ask about your mail, calendar or the web, that text goes to the model you chose, like any request.
- Pilot's driver is a free cloud model by default; you can point `EDITH_PILOT_MODEL` at another one. Pilot sends the AI the **names** of the buttons on screen. Only to click an icon with no name does it send one picture of that one window to a free cloud vision model, never while a password field is showing, and EDITH doesn't log the picture. That model provider's own policy applies.

Full write-up: [SECURITY-ASSESSMENT.md](SECURITY-ASSESSMENT.md). Found a vulnerability? Please open a private security advisory instead of a public issue.

---

<details>
<summary><b>📖 Full setup guide</b> (local models, free API keys, model router, keys file, running on macOS/Linux)</summary>

## How it fits together

```
 you ──voice──▶ E.D.I.T.H HUD ──▶ EDITH server (127.0.0.1:8000)
                                   │
                                   ├──▶ OmniRoute (127.0.0.1:20128) ──▶ NVIDIA Nemotron (free)
                                   │                                 └─▶ OpenRouter :free models
                                   └──▶ Ollama (127.0.0.1:11434) ── local fallback + vision
```

## Requirements

| | |
|---|---|
| OS | Windows 10/11 for the desktop app, Pilot and PC control. The server, CLI and HUD also run on macOS/Linux. |
| Python | 3.11 – 3.13 |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Python package manager |
| [Node.js](https://nodejs.org) 22+ | HUD frontend + OmniRoute |
| [Ollama](https://ollama.com/download) | Local models (optional but recommended) |
| [Rust](https://rustup.rs) | Only for the native extension (`--group desktop-native`) |
| A microphone | For voice |

## 1. Install

> For a non-interactive / agent-driven setup checklist, see [`docs/getting-started/voice-assistant.md`](docs/getting-started/voice-assistant.md).

```bash
git clone https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system.git
cd E.D.I.T.H---Autonomous-AI-Agentic-system
uv sync --extra desktop --extra voice --extra edith-desktop --extra browser --group desktop-native
cd frontend && npm install && cd ..
```

Drop `--group desktop-native` if you do not have Rust installed; everything still works, a little slower.

## 2. Local LLM (Ollama)

1. Install Ollama from [ollama.com/download](https://ollama.com/download) and start it.
2. Pull the default fallback model (≈2 GB, runs on 4 GB VRAM or CPU):

   ```bash
   ollama pull qwen3.5:2b
   ```

3. Check it answers:

   ```bash
   ollama run qwen3.5:2b "Say hi in five words"
   ```

Want a different local model? Pull it and set `OMNIROUTE_LOCAL_FALLBACK=<model>` (step 5). The same model is used for "what's on my screen" unless you set `EDITH_VISION_MODEL`.

**Fully offline?** Skip steps 3–4. EDITH answers from Ollama whenever OmniRoute is unreachable. Expect slower replies (≈2–3 s to first word on a mid-range GPU vs. under 1 s on the cloud).

## 3. Free NVIDIA Nemotron API key

NVIDIA hosts Nemotron models for free (rate-limited) on its developer API.

1. Go to **[build.nvidia.com](https://build.nvidia.com)** and sign in or create a free NVIDIA Developer account.
2. Search for **Nemotron** and open a model page.
3. Click **Get API Key** (sometimes shown as *Generate API Key*) and copy the key. It starts with `nvapi-`.
4. Keep it somewhere safe. You will paste it into OmniRoute in the next step, and optionally into `cloud-keys.env`.

**Optional second provider: OpenRouter.** Sign in at [openrouter.ai](https://openrouter.ai), open **Keys** → **Create Key** (starts with `sk-or-`). Models whose name ends in `:free` cost nothing. Having two providers means one being rate-limited does not stop EDITH.

> Free tiers change. If a model disappears, pick another free one in OmniRoute; no code changes needed.

## 4. OmniRoute (free model router)

OmniRoute is a local OpenAI-compatible gateway. EDITH sends every chat to it, and it tries your free models in order, falling back automatically.

1. Install and start it:

   ```bash
   npm install -g omniroute
   omniroute --no-open
   ```

   On Windows, set `OMNIROUTE_SERVER_HOST=127.0.0.1` first so it only listens locally (the desktop app does this for you).

2. Open the dashboard at **http://127.0.0.1:20128**.
3. Under providers, add **NVIDIA** with your `nvapi-…` key, and **OpenRouter** with your `sk-or-…` key if you have one.
4. Create a **combo** named exactly **`edith-free`** and add models in this order:
   1. an NVIDIA Nemotron model (fast "lightning"/"nano" variants first, bigger ones second)
   2. one or two OpenRouter `:free` models
5. Keep client API-key auth **off** for local use. EDITH calls OmniRoute from the same machine without a key.

> **Keep OmniRoute's storage key stable.** OmniRoute encrypts saved provider keys. Put a fixed `STORAGE_ENCRYPTION_KEY` in `~/.omniroute/.env` (any long random string, e.g. `openssl rand -hex 32`). Without it, your saved keys become unreadable after a restart.

Using a different combo name? Set `OMNIROUTE_MODELS=<name>`. Pilot uses a free NVIDIA model through OmniRoute by default; set `EDITH_PILOT_MODEL` to pick another.

### Or skip OmniRoute: use Gemini, OpenAI, Claude, GLM or any other AI directly

Put two lines in your keys file (step 5) and EDITH talks to that provider itself:

```ini
EDITH_PROVIDER=gemini
GEMINI_API_KEY=your-key
```

| `EDITH_PROVIDER` | Key name | Default model |
|---|---|---|
| `gemini` | `GEMINI_API_KEY` ([Google AI Studio](https://aistudio.google.com/apikey)) | `gemini-3.8-flash` |
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` |
| `claude` | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` |
| `glm` | `ZAI_API_KEY` ([Z.ai](https://z.ai)) | `glm-5.3-flash` |
| `deepseek` | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| `openrouter` | `OPENROUTER_API_KEY` | `nvidia/nemotron-3.5-lightning:free` |
| `nvidia` | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| `custom` | `EDITH_API_KEY`, plus `EDITH_API_BASE=https://…/v1` | set `EDITH_BRAIN_MODEL` |

`custom` covers any other OpenAI-compatible service (Groq, Mistral, Together, LM Studio and so on). `EDITH_BRAIN_MODEL=<model>` picks another model from your provider. If the provider fails, EDITH falls back to your local Ollama model. One provider at a time: for automatic failover between several, use OmniRoute.

## 5. Your keys file

Create `~/.edith/cloud-keys.env` (on Windows: `C:\Users\<you>\.edith\cloud-keys.env`). The desktop app loads it at start and never logs the values. It lives outside the repo, so it can never be committed.

```ini
# Required for the cloud brain (also stored in OmniRoute)
NVIDIA_API_KEY=nvapi-xxxxxxxx
OPENROUTER_API_KEY=sk-or-xxxxxxxx

# Optional: your name. Swapped in on THIS PC only, never sent to a cloud model.
EDITH_CREATOR=YourName

# Optional: Telegram bot (get a token from @BotFather)
TELEGRAM_BOT_TOKEN=

# Optional: Gmail read + draft (use a Google "App password", not your real password)
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=

# Optional: Google Calendar secret iCal URL (Calendar settings → "Secret address in iCal format")
GOOGLE_CALENDAR_ICS=

# Optional tuning
EDITH_HOME_CITY=
OMNIROUTE_LOCAL_FALLBACK=qwen3.5:2b
```

Then set the model in `~/.edith/config.toml`:

```toml
[intelligence]
default_model = "edith-free"
```

## 6. Run it

**Windows (desktop app + HUD):**

```powershell
.venv\Scripts\pythonw.exe -m edith.edith_desktop --open
```

or double-click **`Start EDITH.cmd`**. This starts OmniRoute and the EDITH server hidden, adds a tray icon near the clock, and opens the HUD. The background listener runs only while the EDITH interface is active; closing the interface shuts it down. Right-click the tray icon for options (mute mic, private offline voice, quit).

**Any OS (server + HUD in the browser):**

```bash
uv run edith gui
```

Then open **http://localhost:5173/edith**.

**Talk to it:** say **"EDITH"**, then your question. Or click the core in the HUD. Say **"pilot mode"** (or press **PILOT** in the HUD) to let it drive.

> Only one listener runs at a time. While the HUD's mic is on, the background listener pauses itself so you are not answered twice, and when the EDITH interface closes, background listening stops.

## More about the voice assistant

- **Voice ID.** On first start EDITH asks you to read three short sentences and learns your voice. The voiceprint is a small file in `~/.edith`, made by a local model, and never leaves your PC. Say "learn my voice" to redo it, or "forget my voice" to turn it off (both are also in Settings → Your voice).
- **The neural orb.** The HUD's core is a live WebGL2 dust cloud: it ripples as you talk, folds tighter the harder EDITH thinks, spins two rings while a tool runs and pulses as it speaks. Open `/edith?orbdemo` to tour every state; Settings → Core switches back to the classic sphere.
- **Two looks.** Say *"EDITH, humanoid mode"* (or *"back to the orb"*), or pick it in Settings → Look. Your choice is remembered.
- **Safety.** Approval gates on side effects, an action log, CSRF + DNS-rebinding protection. Your name is swapped in on your PC after the reply comes back, never sent to the model.
- **The whole framework.** Agents, skills, presets, memory backends, evals and the learning loop are all still here via the `edith` CLI:

  ```bash
  uv run edith                     # chat in the terminal
  uv run edith init --preset deep-research --force
  uv run edith ask "Summarize this repo"
  uv run edith doctor              # check your setup
  ```

  Presets (`morning-digest-*`, `deep-research`, `code-assistant`, `scheduled-monitor`, `chat-simple`), skills, memory, agents and evals are documented in [`docs/`](docs/).

## Troubleshooting

| Symptom | Fix |
|---|---|
| EDITH doesn't react to "EDITH" | A HUD tab is listening (see the note above), the HUD interface isn't open, or the wrong mic is picked. Check `~/.edith/desktop.log` for `Listening on …` and `Wake check:` lines. |
| "Network error" opening the HUD | Vite listens on `localhost` (IPv6 on some PCs). Use `http://localhost:5173`, not `127.0.0.1`. |
| Empty replies from Nemotron | Leave `OMNIROUTE_REASONING` unset (default `none`). Reasoning mode spends the whole reply on hidden thinking. |
| Provider keys "expired" after restart | Set a fixed `STORAGE_ENCRYPTION_KEY` in `~/.omniroute/.env` and re-enter the keys once. |
| Slow first local reply | Normal: the model loads into memory once (10–20 s), then stays warm. |
| `edith gui` won't start after an update | Close any open `edith chat` window (it locks `edith.exe`) and run `uv sync` again. |
| "Pilot mode needs desktop control" | Pilot runs on Windows only, and needs `EDITH_DISABLE_DESKTOP_CONTROL` unset. |

Logs: `~/.edith/desktop.log` (desktop app) and `~/.edith/server.log` (server).

</details>

---

## FAQ

**Is Pilot like OpenAI's Skydive?** Same idea: you say what you want and an AI operates your computer. Pilot is free, open source and runs on Windows today; Skydive is part of paid ChatGPT plans and runs on macOS. See the [comparison](#pilot-vs-openai-skydive).

**Will it pay for things on its own?** No. It asks for your "yes" before clicks that buy, send, delete or install, and it never types passwords, PINs or card numbers. Paying is yours.

**Is it safe to leave on?** With Voice ID on, it answers only voices it recognises as yours. It stops when you press Esc twice or touch the mouse, and switches Pilot off after 5 quiet minutes. It still clicks real buttons, so watch it the first few times.

**Does Pilot work on macOS or Linux?** Not yet. It uses Windows UI Automation. A port is the most wanted contribution.

<a id="is-it-really-free"></a>
**Is it really free?** Yes. NVIDIA and OpenRouter both offer free, rate-limited tiers, and Ollama is free and fully local. You never need a credit card to run EDITH. Pilot uses the same free key as the assistant, so there's no extra account.

**Does it need a GPU?** No. Speech-to-text runs on the CPU. A 4 GB GPU makes the local fallback model faster.

**Why "EDITH"?** Named after Tony Stark's tactical assistant—*Even Dead, I'm The Hero*—an autonomous AI agentic system that runs locally on your PC under the `edith` package.

---

## Contributing

```bash
uv sync --extra dev
uv run pytest tests/ -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Most wanted: **Pilot on macOS/Linux**, more instant commands, new wake-word variants, translations, new voices.

## Roadmap

- [x] Pilot mode: EDITH drives your Windows PC
- [ ] One-click Windows installer
- [ ] Pilot on macOS and Linux
- [ ] macOS + Linux desktop app
- [ ] Custom wake words from the settings drawer
- [ ] More free providers in the default OmniRoute combo

---

## Designer and license

**EDITH by Karthikeyan.**

Released under the [Apache License 2.0](LICENSE). Third-party notices and attributions are listed in [NOTICE](NOTICE).
