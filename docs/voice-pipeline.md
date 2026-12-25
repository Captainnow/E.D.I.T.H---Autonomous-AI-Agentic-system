# How EDITH's voice works, and what it borrows from PersonaPlex

[NVIDIA PersonaPlex](https://github.com/NVIDIA/personaplex) is one 7B model that hears and
speaks at once. It can't run beside EDITH on a 4 GB graphics card, and it can't use tools. So
EDITH keeps her own parts (Whisper, the brain with its tools, her voice) and copies the *way*
PersonaPlex works: nothing waits for the step before it to finish. No PersonaPlex code or
weights are used; this is a reimplementation of the ideas.

## Module by module

| PersonaPlex | What it does there | In EDITH | Where |
| --- | --- | --- | --- |
| `recv_loop`, 80 ms frames | Takes your audio in, always | The mic is read in 80 ms blocks, also while she talks | `edith_desktop.Ears` |
| Mimi encoder | Turns each frame into tokens as it lands | Whisper starts in your first quiet moment, not after the pause | `live_voice/early_ears.py` |
| `lm_gen.step` (32-layer model) | Predicts what to say every frame | The brain streams words; it can also run tools | `server/edith_brain.py` |
| Text stream ("inner monologue") | Words slightly ahead of the sound | Reply text, spoken a sentence at a time | `live_voice/text.py` |
| Mimi decoder, `send_loop` | Sends sound frame by frame | The voice plays while the rest is still arriving | `live_voice/sound.py`, `player.py`, `/v1/edith/speak/stream` |
| Turn-taking (learned) | Knows when you're done | Pause length plus how the sentence sounds | `live_voice/endpointing.py`, `lib/turnEnd.ts` |
| Interruptions (learned) | Stops when you cut in | Ducks at once, stops on your first clear words | `Ears._talked_over` |
| Backchannels (learned) | "Mm-hm" while you talk | Optional soft "Mm-hm" when you pause mid-sentence | `listening_sounds` |
| `warmup()` | Runs dummy frames at start | Whisper loads and connections reopen while you speak | `Ears._get_ready`, `/v1/edith/warm` |
| Saved voice prompt | Voice prepared ahead | Stock lines ("Yes, sir?") kept in memory | `edith_voice.prime` |
| Text prompt (persona) | Sets who it is | EDITH's persona and system prompt | `server/edith_brain.py` |
| One session lock | One talker at a time | One speaker at a time | `live_voice/player.py` |

## One turn

```
you talk ............ last word | pause
                                |--- Whisper already working ---|
                                |--- is the turn over? ---------|
                                                                | brain streams ....
                                                                   | first sentence -> voice
                                                                       | first sound plays
                                                                       | rest still arriving
```

Text heard early is only a draft. It never reaches the brain until the turn is over, because
the brain can act: half a sentence must not open, send or delete anything.

## Speed

`python scripts/bench_reply_latency.py` runs the real code with pretend services that take as
long as the real ones did in `desktop.log` (the online voice's first piece is assumed to come
halfway through its total time). Last word to first sound, 12 turns:

| | median | fastest | slowest |
| --- | --- | --- | --- |
| One step after another | 4.52 s | 3.48 s | 5.27 s |
| Overlapped | 3.18 s | 2.38 s | 3.95 s |

In the HUD window, the wait after a finished sentence drops from a fixed 1.6 s to 0.6 s once
the browser has settled on the words (1.1 s if it hasn't).

Your real figures are in `~/.edith/desktop.log`:

```
latency: reply 2.41 s = pause 0.48 + hear 0.32 + think 0.86 + voice 0.75
```

The clock now starts at your last word. Older lines started after the pause, so they look
about half a second better than they were.

## What can't be copied

PersonaPlex reports about 0.2 s between turns, because there is no handover between hearing,
thinking and speaking. EDITH hands over twice, and most of what is left is the model's
thinking time. Learned behaviour (laughing along, talking over you naturally) needs a model
trained for it.
