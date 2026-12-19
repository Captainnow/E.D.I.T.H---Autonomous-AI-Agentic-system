<div align="center">

<img width="1280" height="400" alt="edith-banner" src="https://github.com/user-attachments/assets/9384ea80-a938-4a93-850b-81974e778f21" />


# E.D.I.T.H — Autonomous AI Agentic System

### Say "Hey Edith" once. Then just talk. She answers, and she does the work.

A free, open-source assistant for your Windows PC: a voice you can talk to like a person, an AI that drives your mouse and keyboard, and a learning mode that maps the controls of any app so your commands hit the exact button, every time.

| 🎙️ **Talk to it** | 🖱️ **Let it take the mouse** |
| :---: | :---: |
| <img src="assets/edith-demo.png" alt="The E.D.I.T.H Optic-cyan neural core in standby mode" width="400"> | <img src="assets/pilot-demo.png" alt="Pilot mode active in the E.D.I.T.H HUD with the Pilot status pill and speaking core" width="400"> |
| *"Hey Edith."* … *"What's the weather, and when's my first meeting?"* … *"Remind me to call Mom at 7."*<br>One wake word, then a normal conversation. | *"Pilot mode. Add 12 and 30."* Then: *"Now multiply 7 by 8."*<br>An AI cursor clicks it all. Nobody touches the mouse. |

**One repo. $0. Windows 10/11. Your voice, your PC, your keys.**

[![License](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)](#quick-start)
[![Price](https://img.shields.io/badge/price-%240-brightgreen)](#is-it-really-free)
[![Local-first](https://img.shields.io/badge/servers-127.0.0.1%20only-red)](#privacy)

**[⚡ Quick start](#quick-start)** · [What you can say](#what-you-can-say) · [Learn mode](#learn-mode) · [Interrupt and stop](#interrupt-and-stop) · [All features](#everything-it-does) · [Privacy](#privacy)

</div>

---

## What you can say

Say **"Hey Edith"** once. She stays awake and everything you say after that is for her, with no name in front, until you say **"go to sleep"** or the room has been quiet for 10 minutes.

| You say | What happens |
|---|---|
| 👋 *"Hey Edith."* | *"Yes, sir?"* She's awake now. Just talk. |
| 🌦️ *"What's the weather, and when's my first meeting?"* | A spoken answer from the forecast and your Google Calendar. |
| ⏰ *"Remind me to call Mom at 7."* | Sets the reminder. You hear it at 7. |
| 🎵 *"Open Inzx and play Believer."* | Opens your music app, types the song into **the search bar you taught her**, plays it. |
| ⏭️ *"Next."* · *"Pause."* · *"Previous song."* | Clicks the exact buttons you mapped in that app. No AI round trip, no guessing. |
| 💬 *"WhatsApp Mohit saying I'm on my way."* | Types it into Mohit's chat and reads it back. **Nothing is sent until you say "send".** |
| 🖱️ *"Pilot mode. Find flights from Hyderabad to Delhi this Friday."* | Opens the site, types the cities and date, presses **Search**. You pick the seat and pay. |
| ✋ *"Stop."* | She stops talking and stops the task, and keeps listening. |
| 😴 *"That's all, thanks."* | *"Going quiet, sir. Say Hey Edith when you need me."* |

<sub>How far Pilot gets on a busy website depends on the site and the model you use.</sub>

---

## Why it's different

- 🗣️ **A conversation, not a command line.** One wake word, then talk normally. Talk over her and she stops (or switch that off and tap instead).
- 🎯 **Precise, because you taught it.** Learn mode maps an app's controls by name: *"this is the search bar"*, click. *"This is next"*, click. From then on "next" clicks exactly that button in a fraction of a second, even in apps that hide their buttons from Windows.
- 🖱️ **An AI that drives your PC.** Pilot reads the buttons on screen by name, the way a screen reader does, and clicks them for you. Every action is checked against what changed on screen before the next one.
- 🔐 **It answers to you.** Voice ID learns your voice on your PC and ignores the TV, a video or a friend shouting "Edith".
- 🛑 **You stay in charge.** A tap interrupts her, **Stop all** stops everything, and she asks before anything that deletes, sends, buys or installs. She never types passwords or card numbers.
- 💸 **Free.** Free NVIDIA and OpenRouter models, your own Gemini key, or a local model on your own PC. No credit card, no subscription.
- 🧑‍💻 **Open source.** Apache 2.0. Read every line, change anything.

If you want AI that works for you and not for a subscription, **a ⭐ is how more people find it.**

---

## Quick start

You need **Windows 10/11**, a microphone and an internet connection for the first install.

1. **Get the code.** [Download the ZIP](https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system/archive/refs/heads/main.zip) and unzip it, or:

   ```bash
   git clone https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system.git
   ```

2. **Double-click `Setup EDITH.cmd`.** It installs Node.js and [uv](https://docs.astral.sh/uv/) if they're missing, installs EDITH, and opens your keys file in Notepad.
3. **Paste a free key.** Get one at **[build.nvidia.com](https://build.nvidia.com)** (it starts with `nvapi-`), paste it after `NVIDIA_API_KEY=`, save. Prefer Gemini or another AI? See [Choose your AI](#choose-your-ai).
4. **For Learn mode**, double-click **`Install EDITH Learning.cmd`** (about 40 MB).
5. **Double-click `Start EDITH.cmd`** and say:

   > **"Hey Edith."** … **"What's the weather?"** … **"Pilot mode. Open Calculator and add 12 and 30."**

The first time, she asks you to read three short sentences so she learns your voice. Do it: it's what stops other voices from giving her commands while she's awake.

<details>
<summary>Install by hand instead</summary>

```bash
git clone https://github.com/Captainnow/E.D.I.T.H---Autonomous-AI-Agentic-system.git
cd E.D.I.T.H---Autonomous-AI-Agentic-system
uv sync --extra desktop --extra voice --extra edith-desktop --extra browser
uv pip install "msgpack>=1.0" "opencv-python-headless>=4.9"   # Learn mode
cd frontend && npm install && cd ..
```

Then create `~/.edith/cloud-keys.env` ([what goes in it](#your-keys-file)) and run `.venv\Scripts\pythonw.exe -m edith.edith_desktop --open`.

</details>

### The Windows scripts

| Double-click | When |
|---|---|
| **`Setup EDITH.cmd`** | Once, on a new PC. |
| **`Start EDITH.cmd`** | To open EDITH (it also starts with Windows once set up). |
| **`Install EDITH.cmd`** | After you update the code: reinstalls the package, rebuilds the HUD and restarts EDITH. |
| **`Restart EDITH Clean.cmd`** | When something seems stuck: stops every copy of EDITH and starts one fresh. |
| **`Install EDITH Learning.cmd`** | Adds what Learn mode needs (msgpack and OpenCV). |
| **`Install EDITH Voice.cmd`** | Optional: a cloned voice (Chatterbox / F5-TTS) on your GPU, in its own Python. 4–6 GB. |

---

## Everything it does

### 🗣️ Conversation

- **One wake word.** "Hey Edith" (or just "Edith") wakes her. After that, every sentence is for her until you say *"go to sleep"*, *"that's all"*, *"bye Edith"* or *"good night"*, or after 10 minutes of genuine silence. Set 1–60 minutes in **Settings → Stay awake after "Hey Edith"**.
- **A bare "Edith"** gets *"Yes, sir?"* and she waits for the rest.
- **Voice ID.** While she's awake, only your voice counts. She ignores her own voice coming back through the speakers.
- **Fast answers.** She starts speaking at the first finished sentence, not the end of the reply. Time, volume, media, brightness, lock and opening apps answer in about 0.1 s with no AI call at all.
- **Two voices.** Her online voice (Edge, Jenny), or your cloned voice from `Install EDITH Voice.cmd`. Offline she falls back to Windows' own voice.

<a id="interrupt-and-stop"></a>

### ✋ Interrupt and stop

| | What stops | How |
|---|---|---|
| **Interrupt** | Her speech and the task she's on. She keeps listening. Pilot stays on; anything waiting for your "yes" stays waiting. | The amber **Interrupt** button, tapping the orb while she works, **Ctrl+Alt+I**, the tray menu, or saying *"stop"* / *"wait"* / *"never mind"*. |
| **Interrupt by voice** | Talking over her stops her while she's awake. Two or more real words count; a cough doesn't. | On by default. Turn it off in **Settings** or the tray to make interrupting tap-only (handy in a noisy room). Her name always interrupts. |
| **Stop all** (kill switch) | Everything: the task, Pilot, skill replays, answers waiting for "yes", unsent WhatsApp drafts. Held keys are released; a learning session is paused, not lost. | The red **Stop all** button, **Ctrl+Alt+K**, the tray menu, *"stop everything"* / *"emergency stop"*, or **Esc twice**. |

<a id="learn-mode"></a>

### 🎓 Learn mode: teach it any app

Most apps show their buttons to Windows by name, and Pilot uses those. Some (Flutter apps like Inzx, games, custom players) show nothing. Learn mode fixes that: you map the app once, and from then on your commands hit the exact control.

1. **Learn mode → An app → "Inzx"** in the HUD (or say *"learn the Inzx app"*). EDITH brings the app forward; a frame hugs its window.
2. **Name a control, then click it.** Say or type *"search bar"*, click it. *"Next"*, click. *"Previous"*, click. *"Play"*, click. Naming it a moment after the click works too. Clicks in other apps are ignored.
3. **Teach a task from the controls** (optional). Say *"task play song"*, then do it: click the search bar, type any song, press Enter, click the first result. Say *"done"*. What you typed becomes what your command fills in.
4. **Say "save".** *"Undo"* takes back the last control or step at any time.

Then:

| You say | She does |
|---|---|
| *"Next"*, *"skip"* | Clicks the control you named **next**. |
| *"Pause"*, *"resume"* | Clicks **play**: one toggle button serves both. |
| *"Play Believer in Inzx"* | Runs your **play song** task with "Believer" typed in. |
| *"Open Inzx and play Believer"* | Opens Inzx first, then the same. |
| *"Search Arijit Singh"* | Even with no task taught: types it into the mapped search bar and presses Enter (and clicks the **first result** to play, if you mapped one). |

Commands without the app's name go to the app in front, or to one you used in the last 45 minutes that's still open. Otherwise "pause" and "next" stay ordinary media keys for YouTube and everything else. A mapped control is found by its identity where you taught it, then by its picture nearby, then by its place in the window, measured from the window edge it sits next to, so resizing and maximising don't break it. Maps live in `~/.edith/app_maps/`, one small file per app.

**Or record one task**: **Learn mode → One task**, do it once, save. The recording (with what you said while doing it) becomes a skill EDITH replays and uses as a step in bigger jobs. Skills live in `~/.edith/neural_skills/`.

### 🖱️ Pilot mode

Say *"pilot mode"* (or press **Pilot mode** in the HUD) and tell her what to do. She reads the window's buttons and fields by name, writes one action per line, and each line runs the moment it's written. She works in the windows and tabs you already have open, looks at up to 8 screens per request, and asks *"keep going?"* on long jobs. Move your mouse or press Esc twice and she stops. Pilot switches itself off after 5 quiet minutes.

### ✅ Every action is checked

When EDITH acts in a window she reads it first as a short list of its controls (`e1 Button 'Play'`, `e2 Edit 'Search'`…), acts on one, then waits until the window has changed and stopped changing (at most 1.5 s) and reads it again. The next step is decided on what's really on screen, and *"nothing changed"* is reported, not hidden. *"Click the second one"*, *"the play button"* and *"open that"* resolve against what she just saw.

### 💬 WhatsApp, with your yes

*"WhatsApp Mohit saying I'm on my way"* (or *"message Mohit on WhatsApp"*, then the text): EDITH opens the chat, checks it's Mohit's, types the message and reads it back. Correct it as often as you like (*"no, make it 'running 10 minutes late'"*). She only presses Enter when you say **"send"**, after checking the chat and the text again.

### 💠 Presence

- **Moods.** A light mood (bright, composed, watchful, concerned, quiet) shapes how she talks and colours the tray icon. She greets you after time away.
- **Wellbeing nudges.** A break after 90 minutes of work, a word if it's 1–5 am, and a nudge if you're switching windows constantly or drifting into distracting apps. At most one nudge every 20 minutes. `EDITH_CARE=0` turns the nudges off, `EDITH_PRESENCE=0` all of it, and `EDITH_DISTRACTING=app1,app2` sets your own list.

### 🔊 Sound and looks

- **A live sound aura.** A soft texture while she listens, a pulse while she works, and distinct cues for wake, each tool step, done, "waiting for your yes", error and stop. The orb sounds crystalline; the humanoid look sounds deep and mechanical. **Settings → Interface sounds** has an on/off switch and a volume slider.
- **Two looks.** The neural orb ripples as you talk, tightens as she thinks, spins two rings while a tool runs and pulses as she speaks. Prefer a face? Say *"humanoid mode"* (or *"back to the orb"*).

<div align="center">
<img src="assets/edith-looks.png" alt="The E.D.I.T.H HUD: the Optic-cyan neural core on the left, the humanoid Sentinel hologram on the right" width="820">
</div>

### 🧰 Tools

Weather, web search, reminders and a morning brief, Google Calendar, Gmail (read and draft, never sends by itself), memory, files, clipboard, media and volume, brightness, lock, opening any app or site, browser automation, "what's on my screen", and short PowerShell or Python scripts: one that only reads runs at once, one that changes anything is shown to you first and runs only after your "yes". Opening an app needs no script: her launcher finds it in the Start menu. **Telegram:** text or voice-note EDITH from your phone and get a voice reply.

---

## Choose your AI

Put two lines in your [keys file](#your-keys-file) and EDITH talks to that provider directly:

```ini
EDITH_PROVIDER=gemini
GEMINI_API_KEY=your-key
```

| `EDITH_PROVIDER` | Key name | Default model |
|---|---|---|
| `nvidia` (what Setup writes) | `NVIDIA_API_KEY` ([build.nvidia.com](https://build.nvidia.com), free) | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| `gemini` | `GEMINI_API_KEY` ([Google AI Studio](https://aistudio.google.com/apikey)) | `gemini-3.8-flash` |
| `openrouter` | `OPENROUTER_API_KEY` (`:free` models cost nothing) | `nvidia/nemotron-3.5-lightning:free` |
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` |
| `claude` | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` |
| `glm` | `ZAI_API_KEY` ([Z.ai](https://z.ai)) | `glm-5.3-flash` |
| `deepseek` | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| `custom` | `EDITH_API_KEY`, plus `EDITH_API_BASE=https://…/v1` | set `EDITH_BRAIN_MODEL` |

- `EDITH_BRAIN_MODEL=<model>` picks another model from your provider.
- `EDITH_FALLBACK_PROVIDER=nvidia` (with its key) takes over when the first is down or out of quota.
- `custom` covers any OpenAI-compatible service: Groq, Mistral, Together, LM Studio, or a local Ollama (`EDITH_API_BASE=http://localhost:11434/v1`, `EDITH_API_KEY=ollama`, `EDITH_BRAIN_MODEL=qwen3.5:4b`).

### A local model (offline, and private screen reading)

Install [Ollama](https://ollama.com/download) and pull the default local model (about 3.4 GB; a 4 GB GPU or the CPU is enough):

```bash
ollama pull qwen3.5:4b
```

EDITH uses it to answer when the cloud can't, and to read your screen on your PC when you set `EDITH_SCREEN_VISION=local`. With 16 GB of RAM or more, a bigger model (`qwen3.5:9b`) is noticeably smarter; set `OMNIROUTE_LOCAL_FALLBACK` and `EDITH_VISION_MODEL` to its name.

<details>
<summary>Automatic failover between several free providers (OmniRoute)</summary>

[OmniRoute](https://www.npmjs.com/package/omniroute) is a local OpenAI-compatible router that tries your free models in order. Use it instead of `EDITH_PROVIDER` (leave that line out of the keys file):

1. `npm install -g omniroute`, then `omniroute --no-open` (the desktop app starts it for you afterwards, on `127.0.0.1` only).
2. Open **http://127.0.0.1:20128**, add **NVIDIA** with your `nvapi-…` key and **OpenRouter** with your `sk-or-…` key.
3. Create a combo named exactly **`edith-free`**: fast Nemotron models first, then one or two OpenRouter `:free` models.
4. Put a fixed `STORAGE_ENCRYPTION_KEY` (any long random string) in `~/.omniroute/.env`, or your saved keys become unreadable after a restart.

With OmniRoute, Pilot tries its own model first (`EDITH_PILOT_MODEL`, a free NVIDIA model by default).

</details>

### Your keys file

`~/.edith/cloud-keys.env` (on Windows `C:\Users\<you>\.edith\cloud-keys.env`). The desktop app loads it at start and never logs the values. It lives outside the repo, so it can't be committed by accident.

```ini
EDITH_PROVIDER=nvidia
NVIDIA_API_KEY=nvapi-xxxxxxxx

# Optional: your name. Swapped in on THIS PC only, never sent to a cloud model.
EDITH_CREATOR=YourName

# Optional: Telegram bot (token from @BotFather)
TELEGRAM_BOT_TOKEN=

# Optional: Gmail read + draft (a Google "App password", not your real password)
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=

# Optional: Google Calendar's secret iCal address (Calendar settings)
GOOGLE_CALENDAR_ICS=

# Optional tuning
EDITH_HOME_CITY=
OMNIROUTE_LOCAL_FALLBACK=qwen3.5:4b
```

---

## Privacy

- **Local servers only.** Everything listens on `127.0.0.1`. Upstream telemetry is switched off.
- **Your voice stays home (desktop app).** The wake word, speech-to-text and your voiceprint run on your PC. Only the text of what you ask goes to the AI you chose, and that can be a local model.
- **The HUD's own mic** uses your browser's speech service by default (Edge sends audio to Microsoft, Chrome to Google) because it's instant. **Settings → Speech recognition → Private** switches it to local Whisper.
- **Nothing is streamed.** EDITH reads the window in front as text on your PC; the AI gets the names of its buttons and fields, not a picture. To check that an action worked she compares tiny fingerprints of the window on your PC, never sent or kept.
- **Pictures only when needed.** A picture of the one window you're working in goes to your vision provider (Gemini, then NVIDIA) only when you ask *"what's on my screen?"* or when Pilot must click an icon that has no name. Never while a password box or a secrets file is on screen, and EDITH doesn't keep it. Set `EDITH_SCREEN_VISION=local` and those pictures stay on your PC (local model needed). In Vision mode, one webcam frame goes with each question you ask there.
- **Learn mode** keeps small pictures of the controls you mapped, on your PC only (`~/.edith`).
- **Scrubbed.** API keys, tokens, private keys, one-time codes, card numbers and passwords are hidden (`[hidden]`) in everything EDITH's tools read (web pages, mail, files, screen text, her memory) before it reaches a cloud model, and in her action log. What you say yourself is sent as you said it, so don't read secrets out to her. EDITH never types passwords, PINs or card numbers.
- **Your data, one folder.** Settings, history, maps, skills and the voiceprint live in `~/.edith`.

Full write-up: [SECURITY-ASSESSMENT.md](SECURITY-ASSESSMENT.md). Found a vulnerability? Please open a private security advisory instead of a public issue.

---

## Pilot vs. OpenAI Skydive

| | OpenAI Skydive | **EDITH** |
|---|---|---|
| Price | Paid ChatGPT Pro or Business Premium plan | **Free** |
| Runs on | macOS (Windows "soon") | **Windows 10/11** |
| Region limits | Pro: not yet in the EEA, UK or Switzerland | **None from us** |
| Open source | No | **Yes, Apache 2.0** |
| Works without internet | Not stated | **The voice assistant does** (local model). Pilot needs a model to plan clicks. |
| How it sees your screen | Live video of your whole desktop | Button and field names as text; one picture of one window only when an icon has no name |
| Asks before risky actions | Yes | Yes |
| Stop it | Esc twice, or take the mouse | Esc twice, move the mouse, Interrupt or Stop all |
| Ignores other voices | Not stated | **Yes** (Voice ID) |

<sub>Skydive details from [OpenAI's announcement](https://openai.com/index/meet-skydive/), checked December 17, 2026. We haven't raced them, so we don't claim Pilot is faster. EDITH is not affiliated with OpenAI.</sub>

---

<details>
<summary><b>🧭 How it fits together</b></summary>

```
 you ──voice──▶ desktop app (tray)                 HUD (localhost:5173/edith)
                 wake word · Voice ID · speech-to-text · her voice · interrupts
                        │                                   │
                        └──────────────┬────────────────────┘
                                       ▼
                    EDITH server (127.0.0.1:8000)
                    ├─ instant commands (no AI call)
                    ├─ mapped app controls and tasks  (~/.edith/app_maps)
                    ├─ taught skills                   (~/.edith/neural_skills)
                    ├─ brain ──▶ your provider (NVIDIA, Gemini, …) or OmniRoute (127.0.0.1:20128)
                    │            └─▶ Ollama (127.0.0.1:11434): offline fallback + local vision
                    ├─ tools: PC control, launcher, browser, mail, calendar, WhatsApp …
                    │         every action: look → act → wait to settle → look again
                    └─ kill switch / interrupt: every running step checks it
```

| Folder | What's there |
|---|---|
| `src/edith/edith_desktop.py` | The desktop app: tray, wake word, Voice ID, speech in and out, interrupts |
| `src/edith/live/` | One-wake-word conversations, interrupt rules, latency log, window perception, the look-act-check loop |
| `src/edith/live_voice/` | Turn-taking, end-of-speech detection, echo gate, the player that stops in under 50 ms |
| `src/edith/neural_learner/` | Learn mode: app control maps (`app_map.py`, `mapper.py`) and recorded skills |
| `src/edith/server/` | The brain (`edith_brain.py`), desktop control, Pilot, WhatsApp, presence, kill switch |
| `frontend/` | The HUD (React + Vite) |

**Speed, measured.** Every spoken turn is timed and written to `~/.edith/desktop.log`, for example `latency: reply 1.42 s = hear 0.31 + think 0.86 + voice 0.25`, along with how long each interrupt and each on-screen action took.

**Memory, kept small.** The tiny wake-word model stays loaded; the bigger speech-to-text model loads when you say "Hey Edith" and unloads after 5 quiet minutes while she's asleep (`EDITH_STT_IDLE_MIN`). For more accurate hearing, set `EDITH_DESKTOP_STT=small` (about 4× slower on a CPU).

**The whole framework is still here.** Agents, skills, presets, memory backends, evals and the learning loop, through the `edith` command:

```bash
uv run edith                     # chat in the terminal
uv run edith ask "Summarize this repo"
uv run edith doctor              # check your setup
uv run edith gui                 # server + HUD on macOS/Linux (no desktop control)
```

See [`docs/`](docs/) for presets, skills, memory, agents and evals.

</details>

<details>
<summary><b>🛠️ Troubleshooting</b></summary>

| Symptom | Fix |
|---|---|
| She doesn't react to "Hey Edith" | The HUD tab may have the mic (only one listener runs at a time), the EDITH window may be closed, or the wrong mic is picked (tray → Microphone). `~/.edith/desktop.log` shows `Listening on …` and `Burst: …` lines. |
| She answers voices that aren't yours | Say *"learn my voice"* (or Settings → Your voice). Until a voice is learned, any voice counts while she's awake. |
| She cuts herself off while talking | Her voice is reaching the mic. Lower the speakers, use headphones, or turn **Interrupt by voice** off and tap to interrupt. |
| **Stop all** says "Restart needed" | The server is running older code. Run `Restart EDITH Clean.cmd`. |
| Learn mode won't start | Run `Install EDITH Learning.cmd` once. |
| "Play X" only searches | Map the app's **first result** too: Learn mode → the app → say *"first result"*, click the top song, save. |
| A mapped click lands in the wrong place | The app's layout changed. Teach that control again: the new one replaces the old. |
| Changes don't show after an update | Run `Install EDITH.cmd` (rebuilds the HUD, then restarts). For server-only changes, `Restart EDITH Clean.cmd` is enough. |
| "Network error" opening the HUD | Use `http://localhost:5173/edith`, not `127.0.0.1` (Vite listens on IPv6 on some PCs). |
| Slow first local reply | The local model loads into memory once (10–20 s), then stays warm. |
| "Pilot mode needs desktop control" | Pilot runs on Windows only, with `EDITH_DISABLE_DESKTOP_CONTROL` unset. |

Logs: `~/.edith/desktop.log` (desktop app), `~/.edith/server.log` (server), `~/.edith/clean-restart.log` (Restart EDITH Clean).

</details>

---

## FAQ

**Does she listen all the time?** The desktop app checks for her wake word on your PC with a small local model. Until you say "Hey Edith", nothing you say goes anywhere. Once she's awake, your words go as text to your AI until she sleeps again (*"go to sleep"*, or 10 quiet minutes). The HUD's own mic is different: see [Privacy](#privacy).

**Will it pay for things or send messages on its own?** No. She asks for your "yes" before clicks that buy, send, delete or install, WhatsApp messages wait for "send", Gmail only drafts, and she never types passwords, PINs or card numbers.

**Is it safe to leave on?** With Voice ID on, she answers only your voice. A tap, *"stop"*, **Stop all**, Esc twice or moving the mouse stops her. She still clicks real buttons, so watch her the first few times.

**Why teach controls when Pilot can read the screen?** Pilot reads names, and some apps have none. A taught control is also faster: no AI call, no screenshot, just the click.

**Does it work on macOS or Linux?** The server, the `edith` CLI and the HUD do (`uv run edith gui`). The desktop app, Pilot and Learn mode use Windows UI Automation, so they're Windows-only for now. A port is the most wanted contribution.

<a id="is-it-really-free"></a>
**Is it really free?** Yes. NVIDIA and OpenRouter have free, rate-limited tiers, Gemini has a free tier, and Ollama is free and fully local. You never need a credit card.

**Does it need a GPU?** No. Speech-to-text runs on the CPU. A GPU makes the local model and the cloned voice faster.

**Why "EDITH"?** After Tony Stark's tactical AI, *Even Dead, I'm The Hero*: an autonomous agentic system that runs on your own PC.

---

## Contributing

```bash
uv sync --extra dev
uv run pytest tests/ -q
cd frontend && npx tsc -b && npx vitest run
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Most wanted: **Pilot and Learn mode on macOS/Linux**, more instant commands, translations, new voices.

## Roadmap

- [x] Pilot mode: EDITH drives your Windows PC
- [x] One wake word per conversation, with sleep phrases
- [x] Interrupt by voice or tap; a kill switch that stops everything
- [x] Learn mode: app control maps and tasks built from them
- [x] Look → act → check on every on-screen action
- [x] WhatsApp messages that wait for your "send"
- [ ] One-click Windows installer
- [ ] Streaming speech-to-text, so she starts thinking while you're still talking
- [ ] Pilot and Learn mode on macOS and Linux
- [ ] Custom wake words from the settings drawer

---

## Designer and license

**E.D.I.T.H is designed and developed by Karthikeyan ([@Captainnow](https://github.com/Captainnow)).**

Released under the [Apache License 2.0](LICENSE). E.D.I.T.H builds on open-source projects; their licences and credits are kept in [NOTICE](NOTICE), as the Apache License requires.
