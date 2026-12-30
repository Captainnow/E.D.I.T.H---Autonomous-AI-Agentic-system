"""Asks the Blood and the Python versions the same questions and counts the differences.

    blood build edith.main -o edith
    python tools/compare.py [questions per check] [random seed]

Every module ported to Blood must show 0 different here before EDITH uses it.
"""

# ruff: noqa: E402, E501, E731, E741

import datetime
import importlib.util
import pathlib
import sys
import types

R = pathlib.Path(__file__).resolve().parents[2] / "src" / "edith"


def stub(n, **k):
    m = types.ModuleType(n)
    m.__dict__.update(k)
    sys.modules[n] = m
    return m


p = stub("edith", __path__=[])
stub("edith.core", __path__=[])
stub("edith.core.paths", get_config_dir=lambda: pathlib.Path("/tmp/none"))
stub("edith._rust_bridge", RUST_AVAILABLE=False, get_rust_module=lambda: None)
for k in ("live", "live_voice", "server"):
    stub("edith." + k, __path__=[])


def load(rel):
    n = "edith." + rel.replace("/", ".").replace("_py.", "")
    s = importlib.util.spec_from_file_location(n, R / (rel + ".py"))
    m = importlib.util.module_from_spec(s)
    sys.modules[n] = m
    s.loader.exec_module(m)
    par, _, leaf = n.rpartition(".")
    setattr(sys.modules[par], leaf, m)
    return m


risk = load("live/risk_gate")
instant = load("live/instant")
kill = load("server/kill_switch")
conv = load("live/conversation")
endp = load("live_voice/endpointing")
text = load("live_voice/text")
standby = load("live_voice/standby")
turn = load("live_voice/turn")
latency = load("live/latency")
safety = load("_py/server/edith_safety")
percep = load("live/perception")
memory = load("live/memory")
presence = load("server/presence")


class IndianTime(datetime.datetime):
    """The port is compared in Indian time, whatever this PC's clock says. (Windows
    doesn't understand TZ=Asia/Kolkata, so setting the zone isn't enough.)"""

    @classmethod
    def fromtimestamp(cls, t, tz=None):
        zone = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
        return datetime.datetime.fromtimestamp(t, zone).replace(tzinfo=None)


presence.datetime = IndianTime
import collections
import json
import os
import random
import subprocess

safety._env_secrets = lambda: own[:]
own = []
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4000


def shown(i):
    if i is None:
        return "-"
    k = i.kind
    if k in ("open_url", "open", "type"):
        return f"{k}|{i.text}"
    if k == "press":
        return "press|" + "+".join(i.keys)
    if k == "scroll":
        return f"scroll|{i.direction}|{i.amount}"
    if k == "repeat":
        return f"repeat|{i.direction}|{i.amount}|{int(i.scale == 0.5)}"
    return f"click|{i.button}|{i.count}"


def tell_presence(q):
    """The same day, lived by the Python presence engine (Indian time)."""
    now = [float(q["n"])]
    p = presence.Presence(clock=lambda: now[0])
    out = []
    for e in q["list"]:
        what, _, arg = e.partition(":")
        if what == "+":
            now[0] += float(arg)
        elif what == "app":
            p.observe(arg)
        elif what == "work":
            app, n = arg.split(":")
            for _ in range(int(n)):
                now[0] += 5.0
                p.observe(app)
        elif what == "say":
            p.on_user(arg)
        elif what in ("ok", "bad"):
            p.outcome(what == "ok")
        elif what in ("mood", "hint"):
            out.append(getattr(p, what)())
        elif what == "wake":
            out.append(p.flavor("wake"))
        elif what in ("nudge", "focus"):
            out.append(p.nudge(focus_active=what == "focus") or "-")
        else:
            job, state, age = arg.split(":")
            out.append(
                p.proactive_nudge(
                    self_dev_id=job,
                    self_dev_state=state,
                    self_dev_at=now[0] - float(age),
                )
                or "-"
            )
    return "¦".join(out)


def element(s):
    r, kind, name, x, y = s.split("|")
    return percep.El(r, kind, name, (int(x), int(y), 0, 0), 0)


def tell_refer(q):
    m = memory.Memory()
    m.view = percep.View(0, "", "", [element(s) for s in q["list"]])
    m.last = element(q["app"]) if q["app"] else None
    e = m.resolve(q["text"])
    return e.ref if e else "-"


def tell_latency(q):
    latency.TURNS.clear()
    latency._CUR.clear()
    for e in q["list"]:
        name, t = e.split("@")
        latency.mark(name, float(t))
    keys = ("reply_ms", "pause_ms", "hear_ms", "think_ms", "voice_ms", "barge_ms")
    rows = [dict(t) for t in latency.TURNS] + [latency.summary()]
    return ";".join(
        ",".join("-" if r.get(k) is None else str(r[k]) for k in keys) for r in rows
    )


def tell_kill(q):
    c = kill._FallbackKillSwitchCore()
    now, out = [0.0], []
    kill.time = types.SimpleNamespace(time=lambda: now[0])
    for e in q["list"]:
        what, arg, t = e.split("@")
        now[0] = float(t)
        if what in ("begin", "fire", "interrupt"):
            out.append(str(getattr(c, what)(arg)[0]))
        elif what == "killed":
            out.append(c.killed_for(arg) or "-")
        elif what == "aborted":
            out.append(str(int(c.is_aborted(int(float(t))))))
        else:
            out.append(str(int(c.fired_since(float(t)))))
    s = c.snapshot()
    return "¦".join([*out, f"{s[0]}{s[1]}{s[5]}"])


STORIES = {
    "presence": tell_presence,
    "refer": tell_refer,
    "latency": tell_latency,
    "kill": tell_kill,
}


def ref(q):
    global own
    o, t = q["op"], q["text"]
    if o == "commits":
        return str(int(endp.decide(t, q["n"]) == "commit"))
    if o == "interrupts":
        return str(
            int(
                conv.interrupts(
                    named=q["a"], awake=q["b"], voice_interrupt=q["c"], words=t
                )
            )
        )
    if o == "order":
        return kill.classify_voice(t)
    if o == "risk":
        return str(int(risk.is_risky(t)))
    if o == "back":
        return str(int(risk.is_back_out(t)))
    if o == "strip":
        return text.strip_markdown(t)
    if o == "stream":
        s = text.SentenceStream()
        r = [p for d in q["list"] for p in s.feed(d)]
        return "¦".join(r + [s.flush()])
    if o == "turn":
        now = [0.0]
        t_ = turn.LiveTurn(clock=lambda: now[0])
        r = ""
        for e in q["list"]:
            now[0] += 5
            if e in ("quiet", "you", "her"):
                r += (
                    "!"
                    if t_.tick(user_speaking=e == "you", edith_speaking=e == "her")
                    else ""
                )
            else:
                getattr(t_, e)()
            r += {
                "STANDBY": "S",
                "LISTENING": "L",
                "PROCESSING_OR_EXECUTING": "W",
                "SPEAKING": "T",
            }[t_.state.value]
        return r + str(t_.interruptions)
    if o in STORIES:
        return STORIES[o](q)
    if o == "redact":
        own = q["list"]
        return safety.redact(t)
    ls = (0.0, "down" if q["b"] else "up", q["n"]) if q["a"] else None
    return shown(
        instant.match(t, last_scroll=ls, now=16.0 if q["c"] else 1.0, app=q["app"])
    )


import re


# words that matter: every plain word in the patterns, plus noise in many scripts
def words(*rx):
    w = set()
    for r in rx:
        p = r if isinstance(r, str) else r.pattern
        w |= set(re.findall(r"[^\W\d_]{2,}(?:'[a-z]+)?", re.sub(r"\\.", ".", p)))
    return sorted(w)


noise = "open chrome play the my a music song file it that please now Edith hey is of and then यह करो रुको சென்னை நிறுத்து café naïve ENDÉ İstanbul ılık ſtop K Straße ẞ ΣΑΣ привет 你好 안녕 مرحبا é́ d́ i̇ 12 ４２ ４ ९८७६ \u200b ﬁle 𝐒𝐞𝐧𝐝 Ｓｅｎｄ Ѕеnd S\u200bend \u1100\u1161\u11a8 q\u0323\u0307 q\u0307\u0323 \x1c \x85 \u00a0 😀 'and'".split(
    " "
)
puncts = [" "] * 8 + [
    ", ",
    ". ",
    "! ",
    "...",
    "…",
    "-",
    "; ",
    "  ",
    "\t",
    "\u00a0",
    "\u3000",
    " '",
    '" ',
    "?",
    "\n",
    "",
    "_",
    "\x1f",
]


def mix(vocab, lo, hi, pn=0.3):
    t = "".join(
        rng.choice(vocab if rng.random() < pn or not noise else noise)
        + rng.choice(puncts if rng.random() < 0.4 else [" "])
        for _ in range(rng.randint(lo, hi))
    )
    if rng.random() < 0.7:
        t = t.strip()
    if rng.random() < 0.1:
        t = t.upper()
    if rng.random() < 0.05:
        t = t.title()
    return t


tw = (
    words(kill.KILL, kill.STOP, kill.SLEEP, endp._UNFINISHED)
    + "stop everything|that's all|hold on|good night|never mind|go to sleep|stop all tasks|kill switch|emergency stop|thank you|see you later|i'm done for now|whatever you're doing".split(
        "|"
    )
)
ph = "stop|wait|hold on|stop everything|stop all tasks|kill switch|cancel that|cancel all|abort|go to sleep|thats all|that's all for now|good night|goodnight|bye bye|never mind|ruko|bas|chup|dİsmissed|ſtop|sıt|KILL SWITCH|you can go now|talk to you later|pause|enough".split(
    "|"
)
rw = (
    words(risk.RISKY, risk.RISKY_I18N, risk.RISKY_I18N_PLAIN, risk.BACKS_OUT)
    + risk._RISKY_WORDS.replace("(?:la )?", "").split("|")
    + "रद्द करें|जमा करें|don't send|never mind|not now|place an order|cancel my subscription|sign in|log out|api key|암호화|암호|pagó|SUBMİT".split(
        "|"
    )
)
look = {v: k for k, v in risk._LOOKALIKES.items()}


def disguise(t):
    o = ""
    for c in t:
        r = rng.random()
        if r < 0.15 and c in look:
            o += chr(look[c]) if isinstance(look[c], int) else look[c]
        elif r < 0.25 and "!" <= c <= "~":
            o += chr(ord(c) + 0xFEE0)
        elif r < 0.3:
            o += c + "\u200b"
        elif r < 0.34:
            o += c + "\u0301"
        else:
            o += c
    return o


md = [
    "**bold**",
    "*it*",
    "_x_",
    "__y__",
    "~~z~~",
    "`code`",
    "```py\nx=1\n```",
    "```open",
    "[link](http://a.b)",
    "![img](x.png)",
    "# Title",
    "\n## Two",
    "\n- item",
    "\n1. one",
    "\n2) two",
    "\n> quote",
    "<think>hm\nx</think>",
    "<think>never ends",
    "|a|b|",
    "snake_case_name",
    "**a** b**",
    "2 * 3 * 4",
    "* *",
    "word",
    "Hello, sir.",
    "Right away, sir, opening Chrome now,",
    "नमस्ते। ",
    "done!  ",
    "ok?",
    "…",
    "—",
    " ",
    "\n",
    "\n\n",
    "3.14",
    "www.x.com",
]
al = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
rs = lambda a, b, s=al: "".join(rng.choice(s) for _ in range(rng.randint(a, b)))


def luhn():
    d = [rng.randint(0, 9) for _ in range(rng.choice([12, 13, 14, 15, 15, 15, 18, 19]))]
    c = next(x for x in range(10) if safety._luhn("".join(map(str, d)) + str(x)))
    if rng.random() < 0.3:
        c = (c + 1) % 10
    s = "".join(map(str, d)) + str(c)
    if rng.random() < 0.5:
        s = rng.choice([" ", "-"]).join(s[i : i + 4] for i in range(0, len(s), 4))
    if rng.random() < 0.1:
        s = s.translate({48 + i: 0x966 + i for i in range(10)})
    return s


def secret():
    return rng.choice(
        [
            lambda: rng.choice(["sk-", "rk-", "pk-", "sk-or-v1-"]) + rs(12, 30),
            lambda: "nvapi-" + rs(17, 30),
            lambda: "rm-" + rs(14, 20),
            lambda: rng.choice(["ghp_", "gho_", "github_pat_"]) + rs(17, 30, al[:-1]),
            lambda: "AKIA" + rs(16, 17, al[26:62]),
            lambda: "AIza" + rs(34, 36),
            lambda: "xoxb-" + rs(8, 20, al[:62] + "-"),
            lambda: rs(8, 10, "0123456789") + ":AA" + rs(28, 34),
            lambda: "eyJ" + rs(9, 14) + "." + rs(10, 12) + "." + rs(9, 12),
            luhn,
            luhn,
            lambda: (
                rng.choice(
                    [
                        "password",
                        "PIN",
                        "api key",
                        "Api-Key",
                        "access_token",
                        "cvv",
                        "secret",
                        "passwd",
                    ]
                )
                + rng.choice([": ", " is ", "=", "-", " - ", ":\t", " "])
                + rs(3, 10, al + "!@#")
            ),
            lambda: (
                rng.choice(
                    [
                        "Your OTP is ",
                        "verification code: ",
                        "login code ",
                        "sign-in ",
                        "authentisation number ",
                        "one-time code. ",
                        "security ",
                    ]
                )
                + rs(3, 9, "0123456789")
            ),
            lambda: (
                "-----BEGIN RSA PRIVATE KEY-----\n"
                + rs(5, 30)
                + "\n"
                + rng.choice(["", "-----END RSA PRIVATE KEY-----"])
            ),
            lambda: "my-own-secret-1",
            lambda: rng.choice(noise),
            lambda: "Meeting at 10:30 on 12 March 2026",
        ]
    )()


cmds = "scroll down ४ pages|go up १२ pages|scroll down|scroll up 5|scroll down by 12 times|scroll up a little bit|scroll down a lot|scroll more|scroll down 31|scroll down 0|scroll up ४ times|scroll down half a page|go up two pages|move down 11 screens|scroll up by a full page|page down|another page|one more screen|next page|another|another one|next tab|go to the previous tab|switch to prev tab|zoom in|zoom out|click|double click|right-click here|double  click it|again|once more|a little more|tiny bit more|keep scrolling|more|find|find on this page|go back|back|atrás|vuelve atrás|ir adelante|reload|refresh the page|recarga la página|new tab|open a new tab|nueva pestaña|¿nueva pestaña|undo|undo that|deshacer eso|search 'undo'|press ctrl c|press control shift t|press ctrl-alt-delete|press win l|press command s|press f5|press f13|press pgdn|press ctrl plus|press ctrl ctrl a|press é|press ctrl /|press enter|press a b|type hello|type hello world|type \"a and b\"|type the thing|type 'x|type hi\u200b|type café|type “q, r”|type K|open notepad|open the calculator app|open my documents folder|open spotify application|open github.com|open github.com/trending.|open \"github.com/a b\"|open 'example.org'|open https://x.y/z|open foo.bar|open a new tab|open tab|open chrome and play|open one two three four five|open İstanbul|open the my app|open THE Notepad APP|open c++|open C:/x|open app|open the|open the app|open x.co.uk?q=1|open amazon.com..|open naïve café".split(
    "|"
)
apps = [
    "",
    "chrome",
    "Chrome.exe",
    "Inbox - Google Chrome",
    "notes — Brave Browser",
    "notepad",
    "firefox developer edition",
    "Operator",
    "x - Zen Browser",
    " msedge.exe ",
]


SAY = "thanks|that's wrong|it is not working|nailed it|haha good one|i'm tired|should i buy it?|open chrome|open chrome and then find my notes about the trip|miss my friends|हैलो|play|ok|what do you think|great job|why did you|we shipped it, finally|let's go|the budget is due friday|".split(
    "|"
)
APPS = ["Word", "Discord", "VS Code", "Netflix", "Chrome", "Terminal", "Steam"]


def story():
    out = []
    for _ in range(rng.randint(4, 22)):
        r = rng.random()
        if r < 0.32:
            out.append(f"work:{rng.choice(APPS)}:{rng.choice([3, 30, 150, 241, 400])}")
        elif r < 0.4:
            for i in range(rng.randint(5, 40)):
                out += [f"app:{APPS[i % len(APPS)]}", f"+:{rng.choice([5, 10, 30])}"]
        elif r < 0.5:
            out.append(f"+:{rng.choice([1, 89, 91, 299, 301, 4000, 10800, 90000])}")
        elif r < 0.64:
            out.append("say:" + rng.choice(SAY))
        elif r < 0.7:
            out.append(rng.choice(["ok", "bad", "bad", "app:"]))
        elif r < 0.8:
            out.append(
                f"check:{rng.choice('ab')}:{rng.choice(['clarifying', 'awaiting_go', 'done', 'coding', ''])}:{rng.choice([10, 179, 181, 900])}"
            )
        else:
            out.append(
                rng.choice(["mood", "hint", "hint", "wake", "nudge", "nudge", "focus"])
            )
    return out


NAMES = "Play|Play next|Search|Save|Save as|Settings|Send|Shuffle play|Reels|My files|Файл|सेव|PLAY|İptal|Next page|".split(
    "|"
)
KINDS = sorted({t for v in memory.TYPE_WORDS.values() for t in v} | {"Slider"})
SPEC = [
    *memory.ORDINALS,
    *memory.TYPE_WORDS,
    *memory._THAT,
    *memory._FILL,
    *"last play next save search settings buttons links results shuffle file सेव e1 e2 #3 7 e12 #e4 ४ glasses".split(),
]


def element_text(i):
    return f"e{i}|{rng.choice(KINDS)}|{rng.choice(NAMES)}|{rng.randint(0, 9)}|{rng.randint(0, 9)}"


def turn_marks():
    t, out = 100.0, []
    for _ in range(rng.randint(1, 30)):
        for name in ("speech_end", "commit", "heard", "first_token", "first_audio"):
            t += rng.random() * 2
            if rng.random() < 0.85:
                out.append(f"{name}@{t:.4f}")
        if rng.random() < 0.3:
            out += [f"barge_in@{t:.4f}", f"silent@{t + rng.random():.4f}"]
    return out


def make():
    q = []
    A = lambda op, t, **k: q.append(
        dict(op=op, text=t, app="", n=0, a=False, b=False, c=False, list=[]) | k
    )
    for _ in range(N):
        A("commits", mix(tw, 0, 5), n=rng.choice([449, 450, 900, 1349, 1350]))
        A(
            "interrupts",
            mix(tw, 0, 3),
            a=rng.random() < 0.1,
            b=rng.random() < 0.9,
            c=rng.random() < 0.9,
        )
        A(
            "order",
            rng.choice(["", "edith ", "hey edith, ", "ok, ", "thanks, "])
            + rng.choice(ph)
            + rng.choice(
                [
                    "",
                    " now",
                    " please",
                    "!",
                    " edith",
                    ".  ",
                    " it",
                    " the music",
                    "\u0301",
                ]
            )
            if rng.random() < 0.6
            else mix(tw, 1, 4, 0.85),
        )
        t = mix(rw, 1, 4, 0.4)
        t = disguise(t) if rng.random() < 0.4 else t
        A("risk", t)
        A(
            "back",
            t
            if rng.random() < 0.5
            else rng.choice(
                risk.BACKS_OUT.pattern[2:-2]
                .replace("(", "")
                .replace(")", "")
                .split("|")
            )
            .replace("\\b.*", "")
            .replace("['\\u2019]?", "'")
            + rng.choice(["", "", " ", "!", " now", " sending"]),
        )
        A(
            "strip",
            rng.choice(["", "", " "]).join(
                rng.choice(md) for _ in range(rng.randint(1, 7))
            ),
        )
        s = "".join(
            rng.choice(md + noise[:20]) + " " for _ in range(rng.randint(1, 12))
        )
        ds = []
        while s:
            k = rng.randint(1, 12)
            ds.append(s[:k])
            s = s[k:]
        A("stream", "", list=ds)
        A(
            "turn",
            "",
            list=[
                rng.choice(
                    ["quiet"] * 9
                    + [
                        "you",
                        "her",
                        "woke",
                        "woke",
                        "committed",
                        "speaking",
                        "done",
                        "done",
                        "interrupted",
                        "standby",
                    ]
                )
                for _ in range(rng.randint(3, 25))
            ],
        )
        if len(q) % 3 == 0:
            A("presence", "", n=1798600000 + rng.randint(0, 200000), list=story())
        A(
            "refer",
            " ".join(rng.choice(SPEC) for _ in range(rng.randint(0, 4)))
            + rng.choice(["", "", ".", "?!", " "]),
            list=[element_text(i) for i in range(1, rng.randint(1, 9))],
            app=element_text(3) if rng.random() < 0.5 else "",
        )
        A("latency", "", list=turn_marks())
        A(
            "kill",
            "",
            list=[
                f"{rng.choice(['begin', 'begin', 'fire', 'interrupt', 'killed', 'killed', 'aborted', 'since'])}@{rng.choice(['voice', 'chat', 'hud'])}@{rng.randint(0, 9)}"
                for _ in range(rng.randint(1, 20))
            ],
        )
        A(
            "redact",
            rng.choice([" ", "\n", ", ", ""]).join(
                secret() for _ in range(rng.randint(1, 4))
            ),
            list=rng.choice([[], ["my-own-secret-1"]]),
        )
        c = rng.choice(cmds)
        r = rng.random()
        if r < 0.15:
            c = (
                rng.choice(
                    [
                        "please ",
                        "hey edith, ",
                        "Edith ",
                        "can you ",
                        "could you please ",
                    ]
                )
                + c
            )
        if rng.random() < 0.15:
            c += rng.choice(
                [" please", ", please.", ".", " !", "!!", "?", "  ", "\u00a0"]
            )
        if rng.random() < 0.1:
            c = c.upper()
        if rng.random() < 0.1:
            c = " ".join(rng.sample(c.split(" "), len(c.split(" "))))
        if rng.random() < 0.05:
            c = c + " " + rng.choice(noise)
        A(
            "instant",
            c,
            app=rng.choice(apps),
            n=rng.randint(1, 30),
            a=rng.random() < 0.5,
            b=rng.random() < 0.5,
            c=rng.random() < 0.3,
        )
    return q


qs = make()
exe = (
    sys.argv[3]
    if len(sys.argv) > 3
    else str(
        pathlib.Path(__file__).resolve().parents[1]
        / ("edith.exe" if os.name == "nt" else "edith")
    )
)
r = subprocess.run(
    [exe], input="\n".join(json.dumps(q) for q in qs).encode(), capture_output=True
)
if r.returncode:
    print("failed:", r.stderr[:300].decode())
got = [json.loads(l) for l in r.stdout.decode().split("\n") if l]
tot = collections.Counter()
bad = collections.defaultdict(list)
kinds = collections.defaultdict(collections.Counter)
for q, g in zip(qs, got):
    w = ref(q)
    tot[q["op"]] += 1
    kinds[q["op"]][
        w if len(w) < 8 else "text" if q["op"] != "instant" else w.split("|")[0]
    ] += 1
    if w != g:
        bad[q["op"]].append((q["text"] or q["list"], q["app"], w, g))
for o in tot:
    print(
        f"{o:11} {tot[o]:7} compared, {len(bad[o]):5} different   answers seen: {dict(kinds[o].most_common(6))}"
    )
    for b in bad[o][:5]:
        print("      ", ascii(b)[:330])
print("answers", len(got), "of", len(qs))
sys.exit(1 if r.returncode or len(got) != len(qs) or any(bad.values()) else 0)
