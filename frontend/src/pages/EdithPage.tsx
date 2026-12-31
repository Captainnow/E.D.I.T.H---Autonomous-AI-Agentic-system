import { useCallback, useEffect, useRef, useState } from 'react';
import type React from 'react';
import { Check, ChevronDown, CircleDashed, Crosshair, Eye, GraduationCap, Hand, History, Maximize2, Mic, MicOff, Minimize2, OctagonX, Pause, Play, RefreshCw, Send, Settings2, Square, Trash2, TriangleAlert, X } from 'lucide-react';
import { authHeaders, synthesizeSpeech, transcribeAudio } from '../lib/api';
import { checkLink, clearHistory, fetchHistory, hub, isSynced, listenOnce, loadLink, logTurn, onPhone, saveLink, speakNative, stopNative, type PhoneLink } from '../lib/phone';
import { fetchBrainStatus, probeBrainProviders, saveBrainKey, setBrainConfig, type BrainRaceMode, type BrainStatus } from '../lib/brain';
import { LiveVoice } from '../lib/liveVoice';
import { endWait } from '../lib/turnEnd';
import { isPastEcho, tooShortToJudge } from '../lib/echo';
import { monthStats } from '../lib/supportStats';
import { useSupporter } from '../lib/early';
import { checkKey, saveKey } from '../lib/license';
import { Earcons, cueForDesktop, modeForDesktop, type Cue, type Mode } from '../lib/earcons';
import { captionShown, type Caption } from '../lib/captions';
import { HoloCore, ORB_BLUE } from '../lib/holoCore';
import { EdithTour, VOICE } from '../components/EdithTour';
import { IN_APP, VisionMode, visionFrame } from '../components/VisionMode';
import { resolveOrbState, splitStatusFrames, type Effort, type OrbEvent } from '../lib/orbStates';

/**
 * EDITH voice mode — a holographic HUD around a reactive core.
 * Loop: listen (browser VAD) -> transcribe -> stream reply (OmniRoute cloud
 * combo, local model as backup) -> speak sentence by sentence -> listen.
 * Rings are SVG rotated by CSS (GPU, crisp at any DPI); the core is the v3
 * neural orb (WebGL, lib/neuralOrb.ts), with the classic canvas web as fallback.
 */

const CREATOR = 'Karthikeyan'; // EDITH's designer: shown on screen and said aloud, never sent to the cloud

type Phase = 'idle' | 'listening' | 'thinking' | 'speaking';
type Look = 'orb' | 'humanoid';
type Line = { role: 'user' | 'edith' | 'system'; text: string; meta?: string };

const ACCENTS = {
  orb: { label: 'Orb blue', c: ORB_BLUE },
  holo: { label: 'Holo blue', c: '#2ec5ff' },
  stark: { label: 'Stark gold', c: '#e8b45a' },
  optic: { label: 'Optic cyan', c: '#5ee7ff' },
  edith: { label: 'Red', c: '#ff2a1f' },
  neon: { label: 'Neon blue', c: '#2f9bff' },
  arc: { label: 'Arc cyan', c: '#3ee6ff' },
  crimson: { label: 'Crimson', c: '#ff4d5e' },
  gold: { label: 'Gold', c: '#ffc247' },
  emerald: { label: 'Emerald', c: '#3dffa8' },
  violet: { label: 'Violet', c: '#b388ff' },
} as const;
type Accent = keyof typeof ACCENTS;

const KOKORO_VOICES = [
  ['bm_george', 'George — British male'],
  ['bm_lewis', 'Lewis — British male'],
  ['bf_emma', 'Emma — British female'],
  ['bf_isabella', 'Isabella — British female'],
  ['am_adam', 'Adam — American male'],
  ['am_michael', 'Michael — American male'],
  ['af_heart', 'Heart — American female'],
  ['af_bella', 'Bella — American female'],
] as const;

type Settings = {
  accent: Accent;
  ears: 'browser' | 'whisper'; // browser = Edge/Chrome cloud recognition, live + fast
  lang: 'en-IN' | 'en-GB' | 'en-US' | 'hi-IN';
  engine: 'edith' | 'browser' | 'kokoro';
  browserVoice: string; // '' = best British voice available
  kokoroVoice: string;
  rate: number;
  model: 'edith-free' | 'qwen3.5:2b';
  replyStyle: 'short' | 'detailed';
  callMe: string;
  creator: string; // used only on this PC, never sent to the cloud model
  wakeWord: boolean;
  sensitivity: number; // 1 (noisy room) .. 5 (quiet room)
  pauseMs: number; // silence that ends your sentence
  bargeIn: boolean; // talking while EDITH speaks interrupts it
  orb: 'lens' | 'neural' | 'classic'; // lens = optical reticle, neural = particle orb (WebGL), classic = filament web
  captions: boolean; // your words and hers under the orb
  sounds: boolean; // interface cues: listening, working, task done, waiting for your yes
  soundVolume: number; // 0..1
};

const DEFAULTS: Settings = {
  accent: 'orb',
  ears: 'browser',
  lang: 'en-IN',
  engine: 'edith',
  browserVoice: '',
  kokoroVoice: 'af_heart',
  rate: 1.05,
  model: 'edith-free',
  replyStyle: 'short',
  callMe: 'sir',
  creator: '',
  wakeWord: false,
  sensitivity: 3,
  pauseMs: 1600,
  bargeIn: true,
  orb: 'lens',
  captions: true,
  sounds: true,
  soundVolume: 0.5,
};

const LOCAL_MODEL = 'qwen3.5:2b';
const ONSET_MS = 120;
const MAX_UTTERANCE_MS = 20000;
const IDLE_RECORDER_RESET_MS = 12000;
const HISTORY_LIMIT = 20;
const FRESH_KEY = 'edith.freshFrom'; // history before this (unix s) isn't sent to the model
const NEW_CHAT = /^\W*(?:(?:hey|hi|ok|okay)\s+)?(?:edith\W+)?(?:please\s+)?(?:(?:clear|wipe|erase|delete|reset)\s+(?:the\s+|my\s+|this\s+)?(?:chat|transcript|history|conversation)|(?:start\s+(?:a\s+)?)?(?:new|fresh)\s+(?:conversation|chat)|fresh\s+start|start\s+over|forget\s+(?:this|our|the)\s+(?:conversation|chat))(?:\s+please)?\W*$/i;
// Saying just one of these while EDITH talks stops it, with no reply.
const LEARN_VOICE = /\b(learn|train on|record|set up|remember) my voice\b/i;
// Voice is only for EDITH when it starts with her name: "Edith, ..." / "Hey Edith, ...".
// Speech-to-text spellings of "Edith"; "edit"/"Eddie" only count after "hey".
const WAKE_START = /^\W*(?:(?:hey|hi|ok|okay)\W+)?(?:edith|ediths|edyth|eddith|adith|idith|e\.?\s?d\.?\s?i\.?\s?t\.?\s?h\.?)\b|^\W*(?:hey|hi|ok|okay)\W+(?:edit|eddie|eddy)\b/i;
const ARMED_MS = 8000; // after a bare "Edith": one command without saying her name again
// Same words as the server's kill_switch.KILL.
const KILL_WORDS =
  /^\W*(kill switch|emergency stop|stop (everything|all|it all|all tasks?|all of it|whatever you'?re doing)|cancel (everything|all( tasks)?|all of it)|abort( everything| all)?)(\W+(now|please|right now))*\W*$/i;
const STOP_WORDS = /^\s*(stop|wait|hold on|enough|shut up|quiet|never ?mind|cancel( that)?|ruko|bas|chup)\b[\s.!,]*(please|now|it|that)?[\s.!]*$/i;
// Same words as the server's live.conversation.SLEEP: the conversation ends, she goes quiet.
const SLEEP_WORDS =
  /^\W*((ok(ay)?|alright|thanks|thank you|cool)[\s,.!]+)*((hey\s+)?edith[\s,.!]+)?(go to sleep|sleep( now)?|go to standby|standby|that'?s all( for now)?|that will be all|that'?s it for now|you can (rest|sleep|go)( now)?|stop listening|bye( bye)?|good ?bye|good ?night|dismissed|see you( later)?|talk (to you )?later|i'?m done( for now)?)([\s,.!]+(edith|sir|now|please|for now|thanks|thank you|bye))*\W*$/i;
const GOING_QUIET = 'Going quiet, sir. Say Hey Edith when you need me.';
const THRESHOLDS = [0.035, 0.026, 0.018, 0.012, 0.008];

type Ring = { buf: Float32Array; pos: number; rate: number; stop: () => void };

/** Ask the server whether samples [from, to) of the ring are the owner talking.
 * Raw 16-bit PCM, no encoding: the check takes ~0.3 s. Fails open. */
async function isOwnerVoice(ring: Ring, from: number, to: number): Promise<boolean> {
  const n = Math.min(Math.max(0, Math.floor(to - from)), ring.buf.length);
  if (n < ring.rate * 0.8) return true; // too short to judge
  const pcm = new Int16Array(n);
  for (let i = 0; i < n; i++) {
    const v = ring.buf[(Math.floor(from) + i) % ring.buf.length];
    pcm[i] = Math.max(-1, Math.min(1, v)) * 32767;
  }
  try {
    const r = await fetch(`${hub()}/v1/edith/voice/check?rate=${ring.rate}`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/octet-stream' }),
      body: pcm,
    });
    const d = await r.json();
    console.info('[edith] voice check', d.score);
    return d.owner !== false;
  } catch {
    return true;
  }
}

function loadSettings(): Settings {
  try {
    const saved = JSON.parse(localStorage.getItem('edith.settings') || '{}');
    // Move older saved settings onto EDITH's voice, Optic colour and lens core once.
    if (![3, 4, 5, 6].includes(saved.edith)) Object.assign(saved, { engine: 'edith', orb: 'lens' });
    // Stark Lens redesign: gold once, then the user's own choice sticks.
    if (![4, 5, 6].includes(saved.edith)) Object.assign(saved, { edith: 4 });
    // Ribbon orb redesign: its blue once, then the user's own choice sticks.
    if (saved.edith !== 6) Object.assign(saved, { edith: 6, accent: 'orb' });
    // An older build saved the humanoid as an orb style; it is a separate look now.
    if (!['lens', 'neural', 'classic'].includes(saved.orb)) delete saved.orb;
    if (!(saved.accent in ACCENTS)) delete saved.accent;
    return { ...DEFAULTS, ...saved };
  } catch {
    return DEFAULTS;
  }
}

function systemPrompt(s: Settings): string {
  const length =
    s.replyStyle === 'short'
      ? 'Keep it short by default, the way people do when they talk, and say more when it matters or when asked.'
      : 'Explain things fully, but the way you would out loud to a friend.';
  const language =
    s.lang === 'hi-IN'
      ? 'Reply in simple spoken Hindi written in Devanagari script (keep English tech words in Latin letters).'
      : // Hindi in Latin letters ("haan sir") goes to the English voice and comes out mangled.
        'Reply in English. If the user speaks Hindi or Hinglish, reply in simple Hindi written in Devanagari script ' +
        '(keep English tech words in Latin letters). Never write Hindi words in Latin letters: the voice cannot say them.';
  return (
    'Your name is EDITH: a warm, quick, quietly witty AI partner in the spirit of EDITH and JARVIS, loyal to your creator. ' +
    'You are talking out loud with someone you know well: answer what they said first, use everyday words, have an opinion, ' +
    'and never recite your abilities or use help-desk phrases. ' +
    'Never call yourself Nemotron, Qwen, Gemma or any model name, and never mention NVIDIA, Google or who trained you. ' +
    'If asked who you are or who made you, say exactly: I am EDITH, an Artificial Intelligence created by your creator. ' +
    // Without this it gave that line to every question about OmniRoute, models or speed.
    'Questions about your setup are not that question: say plainly that you run on free cloud models through OmniRoute, ' +
    'and if asked for something you have no tool for (like testing model speeds), say so in one sentence. ' +
    'Speech-to-text can mishear; if a request looks garbled, briefly ask the user to repeat it. ' +
    `${language} ${length} Never use markdown, lists, code blocks or emoji. ` +
    (s.callMe ? `Call the user "${s.callMe}" now and then, the way a friend uses a name, not in every reply. ` : '') +
    `The current time is ${new Date().toLocaleString()}.`
  );
}

function cleanForSpeech(text: string, creator = ''): string {
  const by = creator ? `designed and built by ${creator}` : 'created by my creator';
  return text
    .replace(/<think>[\s\S]*?(<\/think>|$)/g, '')
    // ponytail: Nemotron ignores persona prompts (verified against NVIDIA's API
    // directly), so rename it in the output. Swap models if this ever leaks.
    .replace(/\b(a |an )?(large )?language model (called |named )?Nemotron\b/gi, 'EDITH')
    .replace(/\bNemotron\b/gi, 'EDITH')
    .replace(/\b(a |an )?(large )?language model\b/gi, 'an Artificial Intelligence')
    .replace(/\b(trained|created|made|developed|built) by (the )?(researchers |team )?(from |at )?NVIDIA( researchers| team)?/gi, by)
    // Creator name is applied here, on this PC only; the cloud model never sees it.
    .replace(/\b(created |made |built )?by (your|my|the user's) creator\b/gi, by)
    .replace(/\bbuilt on EDITH\b/gi, by)
    .replace(/\bEDITH\b/g, 'Edith') // said as a name, not spelled out
    .replace(/[*_#`>~]/g, '')
    .replace(/\[(.*?)\]\(.*?\)/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Yields content deltas (and the serving model) from an OpenAI-style SSE stream. */
async function* streamTokens(url: string, body: object, signal: AbortSignal, headers: HeadersInit = {}) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify({ ...body, stream: true }),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(`${url} → ${res.status}`);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buf += dec.decode(value, { stream: true });
    const lines = buf.split('\n');
    buf = lines.pop() || '';
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      const data = line.slice(6).trim();
      if (data === '[DONE]') return;
      try {
        const j = JSON.parse(data);
        if (j.error) throw new Error(j.error.message || 'stream error');
        const delta = j.choices?.[0]?.delta?.content;
        if (delta) yield { delta: delta as string };
      } catch (e) {
        if (e instanceof SyntaxError) continue;
        throw e;
      }
    }
  }
}

/** EDITH's voice from the local server (deep neural voice + metallic effect). */
async function edithSpeech(text: string, signal?: AbortSignal): Promise<Blob | LiveVoice> {
  const r = await fetch(hub() + '/v1/edith/speak/stream', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ text: text.slice(0, 1500) }),
    signal,
  });
  if (!r.ok || !r.body) throw new Error(`voice ${r.status}`);
  return new LiveVoice(r.body); // plays while the rest is still arriving
}

function pickBrowserVoice(name: string): SpeechSynthesisVoice | undefined {
  const voices = speechSynthesis.getVoices();
  if (name) return voices.find((v) => v.name === name);
  // Edge ships natural neural voices; prefer EDITH's own (Jenny), then any US female voice.
  return (
    voices.find((v) => /Jenny.*Natural|Aria.*Natural/i.test(v.name)) ||
    voices.find((v) => /en-US/i.test(v.lang) && /Natural/i.test(v.name)) ||
    voices.find((v) => /Jenny|Aria|Zira/i.test(v.name)) ||
    voices.find((v) => /en-US/i.test(v.lang)) ||
    voices.find((v) => /^en/i.test(v.lang))
  );
}

type LearnStatus = {
  on: boolean;
  task?: string;
  state?: 'rec' | 'paused';
  steps?: number;
  // Mapping an app: its controls by name, and tasks built from them.
  mode?: 'map';
  app?: string;
  controls?: string[];
  tasks?: string[];
  pending?: string | null;
  teaching?: string | null;
  task_steps?: number;
};
type LearnAction = 'map' | 'name' | 'task' | 'endtask' | 'start' | 'pause' | 'play' | 'undo' | 'save' | 'cancel';
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

export function EdithPage() {
  const [settings, setSettings] = useState<Settings>(loadSettings);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const [showSettings, setShowSettings] = useState(false);
  const [brain, setBrain] = useState<BrainStatus | null>(null);
  const [brainBusy, setBrainBusy] = useState(false);
  const [brainMsg, setBrainMsg] = useState('');
  const [showKeys, setShowKeys] = useState(false);
  const [showMap, setShowMap] = useState(false);
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [manualModel, setManualModel] = useState('');
  const refreshBrain = useCallback(async () => {
    const st = await fetchBrainStatus();
    if (st) {
      setBrain(st);
      if (st.model) setManualModel(st.model);
    }
  }, []);
  useEffect(() => {
    if (showSettings && isSynced()) void refreshBrain();
  }, [showSettings, refreshBrain]);
  // First run: the setup tour (step VOICE records the owner's voice). null = closed.
  const [tour, setTour] = useState<number | null>(() =>
    // The tour is about the PC (and records your voice in the browser): not on the phone.
    onPhone() || localStorage.getItem('edith.toured') ? null : 0,
  );
  const tourRef = useRef(tour);
  // A short "your month with EDITH" card each time EDITH starts (a new window); one click closes it.
  const [support, setSupport] = useState(() => !onPhone() && !sessionStorage.getItem('edith.support'));
  const closeSupport = () => (sessionStorage.setItem('edith.support', '1'), setSupport(false));
  const [month, setMonth] = useState({ done: 0, days: 0 });
  useEffect(() => {
    if (!support) return;
    // ponytail: the newest 500 actions (the route's cap); a heavy user's days count only those
    fetch(hub() + '/v1/edith/actions?limit=500', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : { actions: [] }))
      .then((d) => setMonth(monthStats(d.actions)))
      .catch(() => undefined);
  }, [support]);
  const voiceSetupSeen = useRef(-1); // -1: not polled yet
  // Vision mode: the webcam fills the screen and each question carries one frame.
  const [vision, setVision] = useState(false);
  // Pilot mode: EDITH drives the PC; the server owns it, so this only mirrors and switches it.
  const [pilot, setPilot] = useState('');
  const [focusOn, setFocusOn] = useState(''); // the window EDITH is working in
  const togglePilot = () =>
    fetch(`${hub()}/v1/edith/pilot?on=${!pilot}`, { method: 'POST', headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        setPilot(d.on ? 'ready' : '');
        void announce(d.say);
      })
      .catch(() => undefined);
  // Learning mode: EDITH watches you do a task once (hands and voice) and keeps it as a
  // skill. The server owns the session; the recording frame hugs the app you work in.
  const [learn, setLearn] = useState<LearnStatus>({ on: false });
  // The kill switch: one press stops every task, Pilot and skill replay (like Esc twice).
  const [taskOn, setTaskOn] = useState(false);
  const killSeen = useRef(-1);
  const taskSeen = useRef(false);
  const confirmSeen = useRef(false);
  const cuedAt = useRef(0); // this window just cued its own reply's end (done / confirm)
  const [killing, setKilling] = useState(false);
  // The server is older than this window (no kill switch yet): say so before it's needed.
  const [killReady, setKillReady] = useState(true);
  const [learnAsk, setLearnAsk] = useState(false);
  const [learnKind, setLearnKind] = useState<'app' | 'task'>('app'); // map an app, or record one task
  const [mapKind, setMapKind] = useState<'name' | 'task'>('name'); // while mapping: name a control, or teach a task
  const learnAct = (action: LearnAction, task = '') =>
    fetch(`${hub()}/v1/edith/learn?action=${action}&task=${encodeURIComponent(task)}`, {
      method: 'POST',
      headers: authHeaders(),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        const { say: said, ...status } = d;
        setLearn({ ...status, on: !!d.on });
        void announce(said);
      })
      .catch(() => undefined);
  const visionRef = useRef(false);
  visionRef.current = vision;
  const [visionFloat, setVisionFloat] = useState<'none' | 'pip' | 'page' | 'app'>('none');
  const visionMini = useRef<(() => void) | null>(null);
  useEffect(() => {
    // the desktop app floats its window small and on top while vision is minimized
    if (IN_APP)
      void fetch(`${hub()}/v1/edith/vision?on=${vision}&mini=${vision && visionFloat === 'app'}`, {
        method: 'POST',
        headers: authHeaders(),
      }).catch(() => undefined);
  }, [vision, visionFloat]);
  const visionSeen = useRef(-1);
  const pollRef = useRef<(() => void) | null>(null);
  tourRef.current = tour;
  const closeTour = useCallback(() => {
    localStorage.setItem('edith.toured', '1');
    setTour(null);
  }, []);
  type Action = { ts: number; channel: string; tool: string; args: string; result: string };
  const [actions, setActions] = useState<Action[] | null>(null);
  const openActions = useCallback(() => {
    setActions([]);
    fetch(hub() + '/v1/edith/actions?limit=150', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : { actions: [] }))
      .then((d) => setActions(d.actions))
      .catch(() => setActions([]));
  }, []);

  const [phase, setPhase] = useState<Phase>('idle');
  const [log, setLog] = useState<Line[]>([]);
  // Phone app: 'synced' = the PC answers (its brain, voice, history); else 'standalone'.
  const [link, setLinkState] = useState<'pc' | 'synced' | 'standalone'>(onPhone() ? 'standalone' : 'pc');
  const [phoneLink, setPhoneLink] = useState<PhoneLink>(loadLink);
  const [pairing, setPairing] = useState<{ key: string; address: string | null } | null>(null);
  // Sponsorware: a supporter key opens new features a few weeks before everyone gets them.
  const [supporter, setSupporter] = useSupporter();
  const [supKey, setSupKey] = useState('');
  const [supError, setSupError] = useState('');
  const addKey = async () => {
    const lic = await checkKey(supKey);
    if (!lic) return setSupError('That key is not valid, or it has run out.');
    saveKey(supKey);
    setSupporter(lic);
    setSupKey('');
  };
  const relink = useCallback(async () => {
    const ok = await checkLink();
    if (onPhone()) setLinkState(ok ? 'synced' : 'standalone');
    // Shared chat: show where you left off (on the PC or the phone), and remember it.
    const past = await fetchHistory();
    setLog((l) => (l.length ? l : past.map((e) => ({ role: e.role, text: e.text, meta: e.from === 'phone' ? 'phone' : undefined }))));
    const fresh = Number(localStorage.getItem(FRESH_KEY) || 0); // "new conversation"
    if (!historyRef.current.length)
      historyRef.current = past.filter((e) => e.ts > fresh).slice(-10).map((e) => ({ role: e.role === 'edith' ? 'assistant' : 'user', content: e.text }));
  }, []);
  useEffect(() => {
    void relink();
    if (!onPhone()) return;
    const id = setInterval(() => void checkLink().then((ok) => setLinkState(ok ? 'synced' : 'standalone')), 15000);
    return () => clearInterval(id);
  }, [relink]);
  const [draft, setDraft] = useState('');
  // Owner lock: when on, only this window can change or restart EDITH.
  const [locked, setLocked] = useState(() => !!localStorage.getItem('edith.owner'));
  const toggleOwner = useCallback((on: boolean) => {
    if (on) {
      void fetch(hub() + '/v1/edith/owner', { method: 'POST', headers: authHeaders() })
        .then((r) => r.json())
        .then((d) => {
          if (d.key) localStorage.setItem('edith.owner', d.key);
          setLocked(true);
        })
        .catch(() => undefined);
    } else {
      void fetch(hub() + '/v1/edith/owner', { method: 'DELETE', headers: authHeaders() })
        .then(() => {
          localStorage.removeItem('edith.owner');
          setLocked(false);
        })
        .catch(() => undefined);
    }
  }, []);
  type Finding = { severity: string; title: string; target: string; detail: string };
  type Bounty = { active: string | null; recent?: boolean; in_scope?: string[]; counts?: Record<string, number>; findings?: Finding[] };
  const [bounty, setBounty] = useState<Bounty>({ active: null });

  // Active bug-bounty session + findings, refreshed often (they grow during recon).
  useEffect(() => {
    const load = () =>
      fetch(hub() + '/v1/edith/bugbounty', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => d && setBounty(d))
        .catch(() => undefined);
    load();
    const id = setInterval(load, 15000);
    return () => clearInterval(id);
  }, []);

  // Live machine + brain stats for the System card; CPU history drives its sparkline.
  type Stats = {
    cpu: number; ram_used: number; ram_total: number; model: string; reply_ms: number; uptime_s: number;
    provider?: string; race_mode?: string; ready_count?: number; configured_count?: number;
    gpu?: { name: string; util: number; vram_used: number; vram_total: number };
    disk?: { used: number; total: number };
    net?: { down: number; up: number };
    power?: { pct: number; plugged: boolean };
    test?: { state: string; done: number; total: number; section: string; at: number; end?: number; took?: number;
      checks?: { name: string; ok: boolean; section: string }[] } | null;
    activity?: string;
    actions?: { ts: number; tool: string; args: string; result: string }[];
    health?: { score: number; at: number; items: { name: string; score: number; detail: string }[] } | null;
  };
  const [stats, setStats] = useState<Stats | null>(null);
  const [cpuHist, setCpuHist] = useState<number[]>([]);
  useEffect(() => {
    const load = () =>
      fetch(hub() + '/v1/edith/stats', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d: Stats | null) => {
          if (!d) return;
          setStats(d);
          setCpuHist((h) => [...h, d.cpu].slice(-40));
        })
        .catch(() => undefined);
    load();
    const id = setInterval(load, 2500);
    return () => clearInterval(id);
  }, []);

  const [now, setNow] = useState(() => new Date());
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);

  const canvasRef = useRef<HTMLCanvasElement>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const phaseRef = useRef<Phase>('idle');
  const levelRef = useRef(0);
  // What the orb reacts to beyond the phase: effort and tools from the brain's
  // status frames, and one-off beats (performance.now() times).
  const orbRef = useRef({ effort: 'easy' as Effort, tools: 0, wakeAt: -Infinity, doneAt: -Infinity, errorAt: -Infinity });
  // A task or Pilot is running: the core stays locked on between tool calls.
  const actingRef = useRef(false);
  actingRef.current = taskOn || !!pilot;
  // The dock's pause button stops the ambient motion (WCAG 2.2.2); state changes still show.
  const [still, setStill] = useState(() => {
    try { return localStorage.getItem('edith.still') === '1'; } catch { return false; }
  });
  const stillRef = useRef(still);
  stillRef.current = still;
  const toggleStill = () => setStill((v) => {
    try { localStorage.setItem('edith.still', v ? '0' : '1'); } catch { /* not saved */ }
    return !v;
  });
  // The live mission: what you asked this turn and each tool step as it starts and ends.
  type Step = { id: number; name: string; state: 'run' | 'done' | 'fail' };
  const [mission, setMission] = useState<{ ask: string; at: number; steps: Step[]; done: boolean } | null>(null);
  const stepIdRef = useRef(0);
  // Interface sounds, in the voice of the current look (orb or humanoid).
  const earRef = useRef(new Earcons());
  const cueRef = useRef<(c: Cue) => void>(() => undefined);
  const orbBeat = useCallback((beat: 'wakeAt' | 'doneAt' | 'errorAt') => {
    orbRef.current[beat] = performance.now();
    if (beat === 'errorAt') cueRef.current('error');
  }, []);

  const ctxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const phoneEarsRef = useRef(false); // Android: mic on (the phone's own recognizer)
  const resumeRef = useRef<() => void>(() => {});
  const micAnalyserRef = useRef<AnalyserNode | null>(null);
  const pcmRef = useRef<Ring | null>(null); // the last 20 s of mic audio, for the voice check
  const outAnalyserRef = useRef<AnalyserNode | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const vadRef = useRef({ floor: 0.01, aboveSince: 0, belowSince: 0, speech: false, speechStart: 0, recStart: 0 });

  const abortRef = useRef<AbortController | null>(null);
  const sourceRef = useRef<{ stop: () => void } | null>(null);
  const historyRef = useRef<Array<{ role: string; content: string }>>([]);
  const replyRef = useRef(''); // the reply so far, kept if a new question cuts it off
  const runIdRef = useRef(0);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const recogRef = useRef<any>(null);
  const heardRef = useRef<(said: string) => void>(() => {});
  const awakeRef = useRef(0); // after a bare "Edith": the next words are hers until this time
  // One "Hey Edith" per conversation: until this time (refreshed by every command) your
  // words are hers without her name. 0 = asleep. Ended by "go to sleep" / "that's all".
  const convoRef = useRef(0);
  const [convoUntil, setConvoUntil] = useState(0);
  // Shared with the desktop app (live.json on the server): interrupt by voice, awake period.
  const [voiceInterrupt, setVoiceInterrupt] = useState(true);
  const [quickAck, setQuickAck] = useState(true);
  const [listeningSounds, setListeningSounds] = useState(false);
  const voiceIntRef = useRef(true);
  voiceIntRef.current = voiceInterrupt;
  const [awakeMin, setAwakeMin] = useState(10);
  const awakeMinRef = useRef(10);
  awakeMinRef.current = awakeMin;
  const keepAwake = () => {
    convoRef.current = Date.now() + awakeMinRef.current * 60_000;
    setConvoUntil(convoRef.current);
  };
  const goSleep = () => {
    convoRef.current = 0;
    setConvoUntil(0);
  };
  const saveLive = (patch: { voice_interrupt?: boolean; quick_ack?: boolean; listening_sounds?: boolean; awake_min?: number }) => {
    if ('quick_ack' in patch) setQuickAck(!!patch.quick_ack);
    if ('listening_sounds' in patch) setListeningSounds(!!patch.listening_sounds);
    if ('voice_interrupt' in patch) setVoiceInterrupt(!!patch.voice_interrupt);
    if (patch.awake_min) setAwakeMin(patch.awake_min);
    void fetch(`${hub()}/v1/edith/live/prefs`, {
      method: 'POST',
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }).catch(() => undefined);
  };
  const interruptSeen = useRef(-1);
  const interruptTaskRef = useRef<() => void>(() => undefined);
  const spokenRef = useRef(''); // reply currently being spoken (echo filter)
  const spokeAtRef = useRef(0); // when EDITH last finished speaking
  const saidRef = useRef<{ at: number; text: string }[]>([]); // everything said in the last 20 s
  /** EDITH just finished (or was cut off): remember the words, like the desktop app does. */
  const markSpoke = () => {
    spokeAtRef.current = Date.now();
    saidRef.current = [...saidRef.current.filter((x) => Date.now() - x.at < 20000), { at: Date.now(), text: spokenRef.current }];
  };
  const warmedRef = useRef(0);
  const netErrRef = useRef(0); // consecutive "network" errors from the recognizer
  const bargeRef = useRef<() => void>(() => {}); // stop speaking + listen (set below)
  const [awakeUntil, setAwakeUntil] = useState(0);
  const [heardLive, setHeardLive] = useState('');
  // Captions: the last thing you said and the sentence she is saying now (this window's voice or the desktop app's).
  const [youSaid, setYouSaid] = useState<Caption | null>(null);
  const [sheSays, setSheSays] = useState<Caption | null>(null);

  const update = (patch: Partial<Settings>) =>
    setSettings((s) => {
      const next = { ...s, ...patch };
      try {
        localStorage.setItem('edith.settings', JSON.stringify(next));
      } catch {
        /* private mode: settings just don't persist */
      }
      return next;
    });

  // EDITH's look (orb or humanoid) is saved on the server, so a voice command, this panel and the
  // Settings page agree. It is kept apart from the orb settings: switching must not restart the mic loop.
  const [look, setLookState] = useState<Look>('orb');
  const lookRef = useRef<Look>('orb');
  lookRef.current = look;
  cueRef.current = (c: Cue) => {
    const e = earRef.current;
    e.enabled = settingsRef.current.sounds !== false;
    e.volume = settingsRef.current.soundVolume ?? 0.5;
    e.play(c, lookRef.current === 'humanoid' ? 'humanoid' : 'orb');
  };
  // The living aura under the moments: it answers her state, not single events.
  // Her own phase in this window wins; the desktop app's wake-word voice fills in when this window is idle.
  const deskModeRef = useRef<Mode>('idle');
  // The desktop app's voice, for the orb and status while this window's own voice is idle.
  const [online, setOnline] = useState(false); // has the server answered yet?
  const onlineRef = useRef(false);
  const [deskPhase, setDeskPhase] = useState<Phase>('idle');
  const deskPhaseRef = useRef<Phase>('idle');
  const bedRef = useRef<() => void>(() => undefined);
  bedRef.current = () => {
    const e = earRef.current;
    e.enabled = settingsRef.current.sounds !== false;
    e.volume = settingsRef.current.soundVolume ?? 0.5;
    const p = phaseRef.current;
    const mode: Mode =
      p === 'thinking' ? 'processing'
      : p === 'speaking' ? 'speaking'
      : awakeRef.current > Date.now() ? 'listening' // after "Yes, sir?": she is waiting on your words
      : deskModeRef.current;
    e.setMode(mode, lookRef.current === 'humanoid' ? 'humanoid' : 'orb');
  };
  useEffect(() => bedRef.current(), [settings.sounds, settings.soundVolume, look]);
  useEffect(() => () => earRef.current.setMode('idle'), []); // leaving the page: silence
  // Browsers keep audio off until the first click or key on the page.
  // Unlock both the UI sound-effects context AND the speech playback context.
  useEffect(() => {
    const unlock = () => {
      earRef.current.unlock();
      if (ctxRef.current?.state === 'suspended') {
        void ctxRef.current.resume().catch(() => undefined);
      }
    };
    window.addEventListener('pointerdown', unlock, { passive: true });
    window.addEventListener('keydown', unlock, { passive: true });
    return () => {
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('keydown', unlock);
    };
  }, []);
  // The desktop app's ears (wake word): listening and working cues for them too.
  useEffect(() => {
    let prev = 'idle';
    const capSeen = { you: 0, edith: 0 };
    const PHASES: Record<string, Phase> = { hearing: 'listening', follow: 'listening', thinking: 'thinking', speaking: 'speaking' };
    const follow = (state: string) => {
      deskPhaseRef.current = PHASES[state] ?? 'idle';
      setDeskPhase(deskPhaseRef.current);
    };
    const id = setInterval(() => {
      fetch(hub() + '/v1/edith/presence', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          const next = String(d?.state ?? 'idle');
          // What the desktop app heard or is saying, shown while this window isn't the one talking.
          for (const [who, set] of [['you', setYouSaid], ['edith', setSheSays]] as const) {
            const cap = d?.captions?.[who];
            if (!cap || cap.seq === capSeen[who]) continue;
            capSeen[who] = cap.seq;
            if (phaseRef.current === 'thinking' || phaseRef.current === 'speaking') continue;
            if (who === 'you') setSheSays(null); // a new turn
            set({ text: String(cap.text), at: Date.now() });
          }
          const c = cueForDesktop(prev, next);
          if (c) cueRef.current(c);
          deskModeRef.current = modeForDesktop(next);
          follow(next);
          prev = next;
        })
        .catch(() => {
          follow('idle');
          deskModeRef.current = 'idle'; // server gone: no texture left humming
        });
      bedRef.current(); // also ends the listening aura when the armed window runs out
    }, 400);
    return () => clearInterval(id);
  }, []);
  const setLook = (v: Look) => {
    setLookState(v);
    fetch(`${hub()}/v1/edith/sentinel?on=${v === 'humanoid'}`, { method: 'POST', headers: authHeaders() }).catch(() => undefined);
  };

  // The humanoid follows this window's voice, or the desktop app's wake-word voice when this window is idle.
  // It runs from the other local host name, so the browser gives it its own process: its heavy start-up
  // and rendering never stall this window.
  const humanoidRef = useRef<HTMLIFrameElement>(null);
  // Phone: same origin is fine (the sandbox already gives the frame an opaque origin).
  const humanoidOrigin = onPhone() ? '' : `${location.protocol}//${location.hostname === 'localhost' ? '127.0.0.1' : 'localhost'}:${location.port}`;
  useEffect(() => {
    if (look !== 'humanoid') return;
    const DESKTOP: Record<string, string> = { hearing: 'listening', follow: 'listening', thinking: 'thinking', speaking: 'speaking' };
    let desktop = 'idle';
    let sent = '';
    const push = (force = false) => {
      const p = phaseRef.current;
      const state = p !== 'idle' ? p : desktop;
      if (state !== sent || force) {
        sent = state;
        humanoidRef.current?.contentWindow?.postMessage({ state }, '*'); // sandboxed: no origin to name; it only carries a state
      }
    };
    const fast = setInterval(push, 150);
    const slow = setInterval(() => {
      fetch(hub() + '/v1/edith/presence', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => { desktop = DESKTOP[d?.state] ?? 'idle'; push(true); })
        .catch(() => undefined);
    }, 700);
    return () => { clearInterval(fast); clearInterval(slow); };
  }, [look, humanoidOrigin]);
  // Which side panels are folded away, remembered between visits.
  const [folded, setFolded] = useState<Record<string, boolean>>(() => {
    try { return JSON.parse(localStorage.getItem('edith.folded') || '{}'); } catch { return {}; }
  });
  const fold = (k: string) => setFolded((f) => {
    const next = { ...f, [k]: !f[k] };
    try { localStorage.setItem('edith.folded', JSON.stringify(next)); } catch { /* not saved */ }
    return next;
  });

  const go = useCallback((p: Phase) => {
    phaseRef.current = p;
    setPhase(p);
    bedRef.current();
  }, []);

  const say = useCallback((line: Line) => setLog((l) => [...l.slice(-60), line]), []);

  // ---------------------------------------------------------------- recording
  const startRecorder = useCallback(() => {
    const stream = streamRef.current;
    if (!stream) return;
    const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : '';
    const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    chunksRef.current = [];
    rec.ondataavailable = (e) => e.data.size && chunksRef.current.push(e.data);
    rec.start();
    recorderRef.current = rec;
    Object.assign(vadRef.current, { speech: false, aboveSince: 0, belowSince: 0, recStart: performance.now() });
  }, []);

  const stopRecorder = useCallback(
    () =>
      new Promise<Blob | null>((resolve) => {
        recogRef.current?.abort();
        recogRef.current = null;
        const rec = recorderRef.current;
        recorderRef.current = null;
        if (!rec || rec.state === 'inactive') return resolve(null);
        rec.onstop = () => resolve(new Blob(chunksRef.current, { type: rec.mimeType || 'audio/webm' }));
        rec.stop();
      }),
    [],
  );

  /**
   * True when *heard* is most likely EDITH's own voice coming back through
   * the mic: it overlaps the reply being spoken (or just spoken).
   * ponytail: word-overlap heuristic; headphones avoid echo entirely.
   */
  const isEcho = useCallback((heard: string): boolean => {
    const recent = phaseRef.current === 'speaking' || phaseRef.current === 'thinking' || Date.now() - spokeAtRef.current < 1500;
    if (!recent) {
      // Later on, only a clear repeat of what EDITH said in the last 20 s is echo.
      return isPastEcho(heard, saidRef.current.filter((x) => Date.now() - x.at < 20000).map((x) => x.text));
    }
    // After EDITH stops, a short answer like "send"/"cancel" is the user,
    // even though the draft read-back contains those words.
    if (phaseRef.current === 'listening' && /^\s*(send|yes|yeah|ok|cancel|no|nope|haan|nahi|stop)\b/i.test(heard)) return false;
    const reply: string[] = spokenRef.current.toLowerCase().match(/[a-z0-9']+/g) ?? [];
    const all: string[] = heard.toLowerCase().match(/[a-z0-9']+/g) ?? [];
    // Ignore little words ("the", "to", "it") that match any reply.
    const words = all.filter((w) => w.length > 3);
    if (!words.length) return all.length > 0 && all.every((w) => reply.includes(w));
    if (!reply.length) return false;
    // Loose match: recognizers mishear our own voice ("Draft saved" -> "Draft
    // safe"), so a word counts if a reply word shares its first 4 letters.
    const inReply = (w: string) => reply.some((r) => r === w || (w.length >= 4 && r.startsWith(w.slice(0, 4))));
    return words.filter(inReply).length / words.length >= 0.5;
  }, []);

  /**
   * Cut EDITH's own words out of what was heard, keeping the user's. isEcho
   * judges the whole utterance, so when you talk over the tail of a reply the
   * mix ("…I said bug bounty. Could you please repeat the request…") slips
   * through. Any run of 3+ words that also runs in the reply is echo.
   */
  const stripEcho = useCallback((heard: string): string => {
    const recent = phaseRef.current === 'speaking' || phaseRef.current === 'thinking' || Date.now() - spokeAtRef.current < 4000;
    if (!recent) return heard;
    const norm = (w: string) => w.toLowerCase().replace(/[^a-z0-9']/g, '');
    const reply = (spokenRef.current.match(/\S+/g) ?? []).map(norm).filter(Boolean);
    const toks = heard.match(/\S+/g) ?? [];
    const words = toks.map(norm);
    const same = (a: string, b: string) => a === b || (a.length >= 4 && b.startsWith(a.slice(0, 4)));
    const cut = new Array(toks.length).fill(false);
    for (let i = 0; i < toks.length; i++) {
      for (let j = 0; j < reply.length; j++) {
        let k = 0;
        while (i + k < toks.length && j + k < reply.length && same(words[i + k], reply[j + k])) k++;
        if (k >= 3) for (let n = i; n < i + k; n++) cut[n] = true;
      }
    }
    return toks.filter((_, n) => !cut[n]).join(' ');
  }, []);

  /**
   * Always-on browser speech recognition (Edge: Azure, Chrome: Google): one
   * continuous session for as long as the mic is on, also while EDITH talks.
   * Words accumulate until you pause for `pauseMs`, so a short breath mid-
   * sentence doesn't cut you off. Returns false when unsupported (→ Whisper).
   */
  const startRecognition = useCallback((): boolean => {
    if (recogRef.current) return true; // already listening
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const w = window as any;
    const SR = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!SR) return false;
    const r = new SR();
    r.lang = settingsRef.current.lang;
    r.interimResults = true;
    r.continuous = true;
    let final = '';
    let interim = '';
    let failed = false;
    let retryMs = 0;
    let timer: number | undefined;
    let waited = 0; // the pause that ended this sentence
    let uttFrom = -1; // where this sentence starts in the mic ring buffer
    const commit = () => {
      timer = undefined;
      const said = stripEcho(`${final} ${interim}`.replace(/\s+/g, ' ').trim());
      final = '';
      interim = '';
      setHeardLive('');
      const ring = pcmRef.current;
      const from = uttFrom;
      uttFrom = -1;
      if (!said || isEcho(said)) return;
      if (!ring || from < 0 || tooShortToJudge(said)) return heardRef.current(said);
      // Only the owner's voice gets answered (a no-op until a voice is learned).
      const to = ring.pos - ring.rate * (waited / 1000 - 0.3);
      void isOwnerVoice(ring, from, to).then((ok) =>
        ok ? heardRef.current(said) : setLog((l) => [...l, { role: 'system', text: `Ignored “${said}” (not your voice).` }]),
      );
    };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onresult = (e: any) => {
      const ring = pcmRef.current;
      // results arrive ~1 s after you start talking: start the clip that much earlier
      if (!final && Date.now() - warmedRef.current > 90_000) {
        // You started talking: have the server reopen its connections meanwhile.
        warmedRef.current = Date.now();
        void fetch(`${hub()}/v1/edith/warm`, { method: 'POST', headers: authHeaders() }).catch(() => undefined);
      }
      if (uttFrom < 0 && ring) uttFrom = Math.max(0, ring.pos - ring.rate);
      interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) final += ` ${t}`;
        else interim += t;
      }
      const live = `${final} ${interim}`.replace(/\s+/g, ' ').trim();
      if (isEcho(live)) {
        final = '';
        interim = '';
        uttFrom = -1;
        return;
      }
      netErrRef.current = 0;
      setHeardLive(live);
      // Barge-in: her name always stops her. While awake, with "Interrupt by voice" on, so
      // do your words (two or more: a cough never does); her own echo was filtered above.
      const p = phaseRef.current;
      if (p === 'speaking' || p === 'thinking') {
        const awake = Date.now() < convoRef.current;
        if (WAKE_START.test(live) || (voiceIntRef.current && awake && live.split(/\s+/).length >= 2)) bargeRef.current();
      }
      window.clearTimeout(timer);
      waited = endWait(live, !interim.trim(), settingsRef.current.pauseMs);
      timer = window.setTimeout(commit, waited);
    };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onerror = (e: any) => {
      console.warn('[edith] speech recognition error:', e.error, e.message);
      if (!['no-speech', 'aborted'].includes(e.error)) {
        setLog((l) => [...l, { role: 'system', text: `Speech recognition: ${e.error}${e.message ? ` (${e.message})` : ''}` }]);
      }
      if (e.error === 'network' && ++netErrRef.current < 3) {
        retryMs = 1000; // internet blip: retry the browser recognizer first
        return;
      }
      if (['not-allowed', 'service-not-allowed', 'network', 'language-not-supported'].includes(e.error)) {
        failed = true;
        setLog((l) => [...l, { role: 'system', text: `Browser speech recognition unavailable (${e.error}); using local Whisper.` }]);
        setSettings((s) => ({ ...s, ears: 'whisper' }));
        settingsRef.current = { ...settingsRef.current, ears: 'whisper' };
      }
    };
    r.onend = () => {
      if (recogRef.current === r) recogRef.current = null;
      if (!streamRef.current) {
        window.clearTimeout(timer);
        setHeardLive('');
        return;
      }
      if (failed) {
        if (phaseRef.current === 'listening') startRecorder();
        return;
      }
      // Browsers end even "continuous" sessions now and then: restart right
      // away. Words already heard stay pending; the pause timer still fires.
      window.setTimeout(() => startRecognitionRef.current(), retryMs);
      retryMs = 0;
    };
    r.onstart = () => console.info('[edith] speech recognition listening', r.lang);
    try {
      r.start();
    } catch (e) {
      console.warn('[edith] speech recognition failed to start:', e);
      return false;
    }
    recogRef.current = r;
    return true;
  }, [isEcho, stripEcho, startRecorder]);
  const startRecognitionRef = useRef(startRecognition);
  startRecognitionRef.current = startRecognition;

  /** Back to listening if the mic is live, else standby. */
  const resume = useCallback(() => {
    if (onPhone()) {
      // Android: the phone's recognizer, one sentence at a time, while the mic is on.
      if (!phoneEarsRef.current) return go('idle');
      go('listening');
      void listenOnce(settingsRef.current.lang).then(
        (said) => {
          if (!phoneEarsRef.current || phaseRef.current !== 'listening') return;
          if (said) heardRef.current(said);
          else resumeRef.current();
        },
        (e) => {
          phoneEarsRef.current = false;
          go('idle');
          setLog((l) => [...l, { role: 'system', text: `Microphone: ${(e as Error)?.message ?? e}` }]);
        },
      );
      return;
    }
    if (!streamRef.current) return go('idle');
    go('listening');
    if (settingsRef.current.ears === 'whisper' || !startRecognition()) startRecorder();
  }, [go, startRecognition, startRecorder]);
  resumeRef.current = resume;

  // ----------------------------------------------------------------- speaking
  const playKokoro = useCallback(async (blob: Blob | LiveVoice, runId: number) => {
    const ctx = ctxRef.current ?? new AudioContext();
    ctxRef.current = ctx;
    if (ctx.state === 'suspended') {
      await Promise.race([
        ctx.resume(),
        new Promise<never>((_, reject) => setTimeout(() => reject(new Error('AudioContext suspended')), 1500)),
      ]);
    }
    if (!outAnalyserRef.current || outAnalyserRef.current.context !== ctx) {
      const out = ctx.createAnalyser();
      out.fftSize = 1024;
      out.connect(ctx.destination);
      outAnalyserRef.current = out;
    }
    if (blob instanceof LiveVoice) {
      sourceRef.current = blob;
      await blob.play(ctx, outAnalyserRef.current, () => runId === runIdRef.current);
      sourceRef.current = null;
      return;
    }
    const buf = await ctx.decodeAudioData(await blob.arrayBuffer());
    if (runId !== runIdRef.current) return;
    await new Promise<void>((resolve) => {
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(outAnalyserRef.current!);
      src.onended = () => resolve();
      sourceRef.current = src;
      src.start();
    });
    sourceRef.current = null;
  }, []);

  const playBrowser = useCallback(
    (text: string, runId: number) =>
      new Promise<void>((resolve) => {
        if (runId !== runIdRef.current) return resolve();
        const s = settingsRef.current;
        // Hindi needs a Hindi voice: an English one mangles it
        const hindi = /[\u0900-\u097f]/.test(text);
        // Android's WebView has no speechSynthesis: the phone's own voice instead.
        if (onPhone()) return void speakNative(text, hindi ? 'hi-IN' : s.lang).catch(() => undefined).then(resolve);
        const u = new SpeechSynthesisUtterance(text);
        const v = hindi ? speechSynthesis.getVoices().find((x) => x.lang === 'hi-IN') : pickBrowserVoice(s.browserVoice);
        if (v) u.voice = v;
        if (hindi) u.lang = 'hi-IN';
        u.rate = s.rate;
        u.onend = u.onerror = () => resolve();
        speechSynthesis.speak(u);
      }),
    [],
  );

  const interruptRef = useRef<() => void>(() => undefined);
  const killRef = useRef<() => void>(() => undefined);
  // Ctrl+Alt+K: the kill switch from the keyboard (the desktop app also catches it anywhere).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.altKey && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        killRef.current();
      } else if (e.ctrlKey && e.altKey && e.key.toLowerCase() === 'i') {
        e.preventDefault();
        interruptTaskRef.current(); // tap to interrupt from the keyboard
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const interrupt = useCallback(() => {
    runIdRef.current++;
    orbRef.current.tools = 0;
    orbRef.current.effort = 'easy';
    markSpoke(); // keep filtering echo of the cut-off reply
    abortRef.current?.abort();
    abortRef.current = null;
    if (onPhone()) stopNative();
    else speechSynthesis.cancel();
    try {
      sourceRef.current?.stop();
    } catch {
      /* already stopped */
    }
    sourceRef.current = null;
  }, []);

  // ------------------------------------------------------------- conversation
  const doClearChat = useCallback(async (keepLast = 0) => {
    const res = await clearHistory(keepLast);
    if (keepLast > 0) {
      const kept = await fetchHistory(keepLast);
      setLog(kept.map((e) => ({ role: e.role, text: e.text, meta: e.from === 'phone' ? 'phone' : undefined })));
      historyRef.current = kept.slice(-HISTORY_LIMIT).map((e) => ({ role: e.role === 'edith' ? 'assistant' : 'user', content: e.text }));
      setLog((l) => [...l, { role: 'system', text: `Trimmed ${res?.cleared ?? 0} older messages (kept ${kept.length}).` }]);
    } else {
      historyRef.current = [];
      replyRef.current = '';
      localStorage.setItem(FRESH_KEY, String(Date.now() / 1000));
      setLog([{ role: 'system', text: res?.cleared ? `Cleared ${res.cleared} messages (backup saved). Fresh start.` : 'Chat cleared. Fresh start.' }]);
    }
  }, []);
  const respond = useCallback(
    async (text: string) => {
      const runId = ++runIdRef.current;
      const abort = new AbortController();
      abortRef.current = abort;
      const s = settingsRef.current;
      orbRef.current.effort = 'easy';
      orbRef.current.tools = 0;
      go('thinking');
      cueRef.current('process'); // the command was taken: she's on it
      let acted = false; // did this reply act on the PC (a task)?
      say({ role: 'user', text });
      setYouSaid({ text, at: Date.now() });
      setSheSays(null);
      setMission({ ask: text, at: Date.now(), steps: [], done: false });
      if (LEARN_VOICE.test(text)) setTour(VOICE);

      if (NEW_CHAT.test(text)) {
        await doClearChat(0);
        abortRef.current = null;
        return resume();
      }
      // The last reply was cut off by this question: keep what it said, so the model
      // knows that turn happened (otherwise it redoes old requests).
      const h = historyRef.current;
      if (h.length && h[h.length - 1].role === 'user')
        h.push({ role: 'assistant', content: `${replyRef.current} (cut off: the user spoke again)`.trim() });
      replyRef.current = '';
      historyRef.current.push({ role: 'user', content: text });
      // A worked example pins the persona harder than the system prompt alone:
      // Nemotron otherwise falls back to "I'm a model trained by NVIDIA".
      const persona = [
        { role: 'user', content: 'Who are you, and are you Nemotron or made by NVIDIA?' },
        { role: 'assistant', content: `I am EDITH, ${s.callMe || 'sir'}, an Artificial Intelligence created by your creator.` },
      ];
      const messages = [{ role: 'system', content: systemPrompt(s) }, ...persona, ...historyRef.current.slice(-HISTORY_LIMIT)];

      // Sentences are voiced as soon as they complete, in order, so speech
      // starts long before the whole reply has been generated.
      let playing: Promise<void> = Promise.resolve();
      // Phone away from the PC: no PC voice, so Android's own (playBrowser -> native).
      const engine = isSynced() ? s.engine : 'browser';
      const speak = (sentence: string) => {
        const clean = cleanForSpeech(sentence, s.creator || CREATOR);
        if (!/[a-z0-9\u0900-\u097f]/i.test(clean)) return; // Hindi-only sentences are speech too
        const audio =
          engine === 'kokoro'
            ? synthesizeSpeech(clean, { voiceId: s.kokoroVoice, speed: s.rate, signal: abort.signal }).catch(() => null)
            : engine === 'edith'
              ? edithSpeech(clean, abort.signal).catch(() => null)
              : null;
        playing = playing.then(async () => {
          if (runId !== runIdRef.current) return;
          const blob = await audio;
          if (runId !== runIdRef.current) return;
          if (phaseRef.current !== 'speaking') go('speaking');
          setSheSays({ text: clean, at: Date.now() });
          if (engine !== 'browser' && blob) {
            try {
              await playKokoro(blob, runId);
            } catch (err) {
              console.warn('EDITH audio playback failed; falling back to browser voice', err);
              await playBrowser(clean, runId);
            }
          } else {
            await playBrowser(clean, runId);
          }
        });
      };

      const body = { model: s.model, messages, temperature: 0.6, max_tokens: s.replyStyle === 'short' ? 300 : 900 };
      const link = loadLink();
      const routes: Array<[string, object, HeadersInit]> = !isSynced()
        ? // Standalone phone: the user's own cloud key, straight from the phone.
          [[`${link.cloudBase.replace(/\/+$/, '')}/chat/completions`, { ...body, model: link.cloudModel }, { Authorization: `Bearer ${link.cloudKey}` }]]
        : onPhone()
          ? [[`${hub()}/v1/chat/completions`, { ...body, model: LOCAL_MODEL }, authHeaders()]] // /omni is the PC's dev proxy only
          : s.model === LOCAL_MODEL
          ? [['/v1/chat/completions', body, authHeaders()]]
          : [
              // reasoning_effort none: Nemotron otherwise "thinks" silently first
              // (~1.7s vs 0.6s to first word); every combo model accepts it.
              ['/omni/v1/chat/completions', { ...body, reasoning_effort: 'none' }, {}],
              // ponytail: local fallback only if the cloud fails before the first token.
              ['/v1/chat/completions', { ...body, model: LOCAL_MODEL }, authHeaders()],
            ];

      if (!isSynced() && !link.cloudKey) {
        historyRef.current.pop();
        say({ role: 'system', text: 'Not linked to your PC, and no cloud key yet: add one in Settings > Phone.' });
        abortRef.current = null;
        return resume();
      }

      let full = '';
      let pending = '';
      say({ role: 'edith', text: '' });
      // Show and voice text as it arrives, one finished sentence at a time.
      const feed = (delta: string) => {
        full += delta;
        pending += delta;
        const shown = cleanForSpeech(full, s.creator || CREATOR);
        spokenRef.current = shown;
        replyRef.current = cleanForSpeech(full);
        setLog((l) => [...l.slice(0, -1), { role: 'edith', text: shown }]);
        let m: RegExpMatchArray | null;
        while ((m = pending.match(/^([\s\S]*?[.!?…।])(\s+)/))) {
          speak(m[1]);
          pending = pending.slice(m[0].length);
        }
      };
      // The brain adds live data, Gmail, PC control, memory and reminders,
      // streamed so speech starts on the first sentence. If it fails before
      // answering, we fall back to plain streaming chat below.
      if (s.model !== LOCAL_MODEL && isSynced()) {
        try {
          const r = await fetch(hub() + '/v1/edith/reply/stream', {
            method: 'POST',
            headers: authHeaders({ 'Content-Type': 'application/json' }),
            // events: status frames (effort, tool use) for the orb, mixed into the text
            body: JSON.stringify({
              conversation_id: 'voice',
              messages,
              events: true,
              image: (visionRef.current && visionFrame.grab()) || undefined,
            }),
            signal: abort.signal,
          });
          if (!r.ok || !r.body) throw new Error(`brain ${r.status}`);
          const reader = r.body.getReader();
          const dec = new TextDecoder();
          let partial = '';
          const onEvent = (ev: OrbEvent) => {
            if (runId !== runIdRef.current) return;
            const o = orbRef.current;
            if (ev.type === 'effort') o.effort = ev.level;
            else if (ev.type === 'tool') {
              o.tools = Math.max(0, o.tools + (ev.phase === 'start' ? 1 : -1));
              if (ev.phase === 'start') {
                acted = true;
                cueRef.current('tick');
                const id = ++stepIdRef.current;
                setMission((m) => (m ? { ...m, steps: [...m.steps, { id, name: ev.name, state: 'run' as const }].slice(-12) } : m));
              } else {
                setMission((m) => {
                  if (!m) return m;
                  const i = m.steps.findIndex((x) => x.state === 'run' && x.name === ev.name);
                  if (i < 0) return m;
                  const steps = m.steps.slice();
                  steps[i] = { ...steps[i], state: 'done' as const };
                  return { ...m, steps };
                });
              }
              // EDITH is about to drive the PC: shrink the camera to a floating window.
              if (ev.phase === 'start' && visionRef.current && /^(browser_|desktop_|open_app|open_website)/.test(ev.name))
                visionMini.current?.();
            }
            else if (ev.type === 'clear_chat') {
              historyRef.current = [];
              replyRef.current = '';
              localStorage.setItem(FRESH_KEY, String(Date.now() / 1000));
              setLog((l) => l.slice(-1));
            }
            else if (ev.type === 'error') {
              orbBeat('errorAt');
              setMission((m) => (m ? { ...m, steps: m.steps.map((x) => (x.state === 'run' ? { ...x, state: 'fail' as const } : x)) } : m));
            }
          };
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            const { text: chunk, events, rest } = splitStatusFrames(partial + dec.decode(value, { stream: true }));
            partial = rest;
            events.forEach(onEvent);
            if (chunk) feed(chunk);
          }
        } catch {
          if (runId !== runIdRef.current) return;
        } finally {
          orbRef.current.tools = 0;
          pollRef.current?.(); // "vision mode" and similar commands show at once
        }
      }
      for (const [url, req, headers] of full ? [] : routes) {
        try {
          for await (const { delta } of streamTokens(url, req, abort.signal, headers)) feed(delta);
          break;
        } catch (e) {
          if (runId !== runIdRef.current) return;
          if (full) break; // never splice a reply from two models
          // Insert the notice above the (still empty) reply line that deltas fill.
          const note: Line = { role: 'system', text: `Cloud unavailable, using local model (${(e as Error).message}).` };
          setLog((l) => [...l.slice(0, -1), note, l[l.length - 1]]);
        }
      }
      if (!full && runId === runIdRef.current) {
        // An empty answer means the server heard EDITH's own voice (from this or the
        // desktop app) and dropped it: take the misheard line back out, quietly.
        // (Real failures never come back empty: they say sorry or use the local model.)
        historyRef.current.pop();
        setLog((l) => [...l.slice(0, -2), { role: 'system', text: `Ignored “${text}” (my own voice).` }]);
      }
      speak(pending);
      await playing;

      if (runId !== runIdRef.current) return;
      if (full) orbBeat('doneAt');
      setMission((m) => (m ? { ...m, done: true, steps: m.steps.map((x) => (x.state === 'run' ? { ...x, state: 'done' as const } : x)) } : m));
      orbRef.current.effort = 'easy';
      // History goes back to the cloud, so store it without the creator's name.
      historyRef.current.push({ role: 'assistant', content: cleanForSpeech(full) });
      if (full) void logTurn(text, cleanForSpeech(full, s.creator || CREATOR)); // PC and phone share it
      markSpoke();
      abortRef.current = null;
      if (/\?\s*$/.test(full)) cueRef.current('confirm'); // waiting for your answer
      else if (acted) cueRef.current('done'); // the task is finished
      cuedAt.current = Date.now();
      if (/\?\s*$/.test(full)) {
        // She asked something ("Is that exactly right?"): the answer needs no "Edith",
        // one command within 8 s of her finishing.
        awakeRef.current = Date.now() + ARMED_MS;
        setAwakeUntil(awakeRef.current);
      }
      resume();
    },
    [doClearChat, go, orbBeat, playBrowser, playKokoro, resume, say],
  );

  /** Speak a server event (fired reminder, morning brief) without asking the model. */
  const announce = useCallback(
    async (text: string) => {
      const runId = ++runIdRef.current;
      const s = settingsRef.current;
      const shown = cleanForSpeech(text, s.creator || CREATOR);
      say({ role: 'edith', text: shown });
      spokenRef.current = shown;
      go('speaking');
      for (const part of shown.match(/[^.!?…।]+[.!?…।]*\s*/g) || [shown]) {
        if (runId !== runIdRef.current) return;
        setSheSays({ text: part.trim(), at: Date.now() });
        if (s.engine !== 'browser') {
          const blob = await (s.engine === 'edith'
            ? edithSpeech(part)
            : synthesizeSpeech(part, { voiceId: s.kokoroVoice, speed: s.rate })).catch(() => null);
          if (blob) await playKokoro(blob, runId);
          else await playBrowser(part, runId);
        } else await playBrowser(part, runId);
      }
      markSpoke();
      if (runId === runIdRef.current) resume();
    },
    [go, playBrowser, playKokoro, resume, say],
  );

  // Reminders and the morning brief. While this page is listening it speaks
  // them and the background desktop app keeps its mic off (no double answers).
  useEffect(() => {
    const tick = () => {
      // While the setup records your voice the desktop app must not answer it either.
      const listening = streamRef.current || tourRef.current !== null ? 1 : 0;
      fetch(`${hub()}/v1/edith/events?client=hud&listening=${listening}`, { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (d && !onlineRef.current) {
            onlineRef.current = true;
            setOnline(true);
            void relink(); // the window opens before the server is ready: load the chat now
          }
          // One core now (Stark Lens): a saved humanoid look is switched back off.
          if (d?.look === 'humanoid') setLook('orb');
          setPilot(d?.pilot_on ? d.pilot_status || 'ready' : '');
          if (d?.learn) setLearn(d.learn); // also started or stopped by voice, or from the dock
          const wasOn = taskSeen.current;
          taskSeen.current = !!d?.task_on;
          setTaskOn(!!d?.task_on);
          if (d) setKillReady('kill_at' in d);
          const ka = d?.kill_at ?? 0;
          const killedNow = killSeen.current >= 0 && ka > killSeen.current;
          if (killedNow) {
            interruptRef.current();
            cueRef.current('stop');
          }
          killSeen.current = ka;
          const ia = d?.interrupt_at ?? 0;
          if (interruptSeen.current >= 0 && ia > interruptSeen.current) interruptRef.current(); // tapped elsewhere
          interruptSeen.current = ia;
          if (d?.live && typeof d.live.voice_interrupt === 'boolean') {
            setVoiceInterrupt(d.live.voice_interrupt);
            setQuickAck(d.live.quick_ack !== false);
            setListeningSounds(!!d.live.listening_sounds);
            if (d.live.awake_min) setAwakeMin(d.live.awake_min);
          }
          // Cues for work started anywhere (this window or the desktop app's voice).
          const mine = Date.now() - cuedAt.current < 6000 || phaseRef.current !== 'idle';
          if (wasOn && !d?.task_on && !killedNow && !mine) cueRef.current('done');
          if (d?.confirm_wait && !confirmSeen.current && !mine) cueRef.current('confirm');
          confirmSeen.current = !!d?.confirm_wait;
          setFocusOn(typeof d?.focus === 'string' ? d.focus : '');
          // "learn my voice" said to the desktop app: open the voice setup here
          const at = d?.voice_setup_at ?? 0;
          if (voiceSetupSeen.current >= 0 && at > voiceSetupSeen.current) setTour(VOICE);
          voiceSetupSeen.current = at;
          // "vision mode" / "exit vision mode", said here or to the desktop app
          const va = d?.vision_at ?? 0;
          if (visionSeen.current >= 0 && va > visionSeen.current) setVision(!!d?.vision_on);
          visionSeen.current = va;
          for (const ev of d?.events ?? []) {
            if (phaseRef.current === 'idle' || phaseRef.current === 'listening') void announce(ev.text);
            else say({ role: 'system', text: ev.text });
          }
        })
        .catch(() => undefined);
    };
    pollRef.current = tick;
    tick(); // at once, so the saved look (orb or humanoid) shows on open
    const id = setInterval(tick, 4000);
    const soon = setInterval(() => (onlineRef.current ? clearInterval(soon) : tick()), 1000);
    return () => {
      clearInterval(id);
      clearInterval(soon);
    };
  }, [announce, relink, say]);

  // Instant control channel: long-poll the server's Rust condvar so kill/interrupt
  // fired from the desktop app, hotkey, voice, or signal file stops the HUD in <5 ms
  // instead of waiting up to 4 s for the next /v1/edith/events poll.
  useEffect(() => {
    let alive = true;
    let seenSeq = 0;
    let ctrl: AbortController | null = null;
    const loop = async () => {
      while (alive) {
        ctrl = new AbortController();
        try {
          const r = await fetch(`${hub()}/v1/edith/control/wait?seq=${seenSeq}&timeout_ms=25000`, {
            headers: authHeaders(),
            signal: ctrl.signal,
          });
          if (!r.ok) {
            await new Promise((res) => setTimeout(res, 1000));
            continue;
          }
          const d = await r.json();
          const seq = Number(d?.seq ?? 0);
          if (d?.changed && seq > seenSeq) {
            seenSeq = seq;
            if (d.kind === 'kill') {
              killSeen.current = Math.max(killSeen.current, Number(d.kill_at ?? 0));
              interruptRef.current();
              cueRef.current('stop');
              setTaskOn(false);
              setPilot('');
            } else if (d.kind === 'interrupt') {
              interruptSeen.current = Math.max(interruptSeen.current, Number(d.interrupt_at ?? 0));
              interruptRef.current();
            }
          } else if (seq > seenSeq) {
            seenSeq = seq;
          }
        } catch {
          if (!alive) break;
          await new Promise((res) => setTimeout(res, 1000));
        }
      }
    };
    void loop();
    return () => {
      alive = false;
      ctrl?.abort();
    };
  }, []);

  /** Shared by both ears: filter noise, apply the wake word, then answer. */
  const handleHeard = useCallback(
    async (raw: string) => {
      let said = raw.trim();
      console.info('[edith] heard:', JSON.stringify(said));
      // Only words that start with "Edith" are for EDITH (or one command right after a bare
      // "Edith"). Everything else the mic hears (a video, people talking) is ignored.
      const awake = Date.now() < convoRef.current;
      const armed = Date.now() < awakeRef.current || awake;
      const named = WAKE_START.test(said);
      if (phaseRef.current === 'thinking' || phaseRef.current === 'speaking') {
        // Talking over EDITH: her name always counts; your words too while awake with
        // "Interrupt by voice" on. Otherwise only a tap (Interrupt / Ctrl+Alt+I) stops her.
        if (!(named || (voiceIntRef.current && awake))) return;
        interrupt();
      }
      const ignore = (why: string) => {
        if (said) setLog((l) => [...l, { role: 'system', text: `Ignored “${said}” (${why}).` }]);
        resume();
      };
      // Whisper hallucinates short filler on near-silence; ignore it.
      if (said.length < 2 || /^(thank you\.?|you\.?|bye\.?|\.+)$/i.test(said)) return ignore('sounded like noise');
      if (!named && !armed) return ignore('EDITH is asleep: say “Hey Edith” first');
      orbBeat('wakeAt');
      said = said.replace(WAKE_START, '').replace(/^[\s,.!?]+/, '');
      awakeRef.current = 0; // the armed window is used up by this command
      setAwakeUntil(0);
      if (KILL_WORDS.test(said)) return killRef.current(); // "stop everything": the kill switch
      if (SLEEP_WORDS.test(said)) {
        // "go to sleep" / "that's all": the conversation ends until the next "Hey Edith".
        goSleep();
        await announce(GOING_QUIET);
        return;
      }
      if (STOP_WORDS.test(said)) return interruptTaskRef.current(); // "stop": quiet, task stopped, still awake
      keepAwake(); // every command keeps the conversation going
      if (!said) {
        // A bare "Edith": she answers at once (no trip to the model), and the next words,
        // within 8 s of her answer ending, are hers without her name.
        await announce('Yes, sir?');
        cueRef.current('listen');
        awakeRef.current = Date.now() + ARMED_MS;
        setAwakeUntil(awakeRef.current);
        bedRef.current();
        return;
      }
      await respond(said);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [announce, interrupt, orbBeat, respond, resume],
  );
  heardRef.current = (said) => void handleHeard(said);
  interruptRef.current = interrupt;
  const killAll = () => {
    if (killing) return;
    interrupt(); // silent at once, before the server answers
    cueRef.current('stop');
    setKilling(true);
    const failed = (why: string) => {
      // Never fail quietly: say what happened and what still stops it.
      void fetch(`${hub()}/v1/edith/pilot?on=false`, { method: 'POST', headers: authHeaders() }).catch(() => undefined);
      say({ role: 'system', text: `Kill switch: ${why} Press Esc twice to stop a running task, then run “Restart EDITH Clean”.` });
      void announce('The kill switch did not reach my server. Press Escape twice.');
    };
    fetch(`${hub()}/v1/edith/kill`, { method: 'POST', headers: authHeaders(), signal: AbortSignal.timeout(4000) })
      .then(async (r) => {
        if (!r.ok) {
          return failed(
            r.status === 404 || r.status === 405
              ? 'EDITH’s server is running older code without it.'
              : `the server answered ${r.status}.`,
          );
        }
        const d = await r.json();
        killSeen.current = d.at ?? killSeen.current;
        setTaskOn(false);
        setPilot('');
        setKillReady(true);
        void announce(d.say);
      })
      .catch(() => failed('the EDITH server did not answer.'))
      .finally(() => setKilling(false));
  };
  killRef.current = killAll;
  bargeRef.current = () => {
    interrupt();
    resume();
  };
  /** Tap to interrupt: she stops talking (here and on the desktop) and stops the task she
   * is on, and keeps listening. Unlike Stop all, Pilot stays on and nothing waiting for
   * your yes is dropped. */
  const interruptTask = () => {
    interrupt();
    resume();
    cueRef.current('stop');
    fetch(`${hub()}/v1/edith/interrupt`, { method: 'POST', headers: authHeaders(), signal: AbortSignal.timeout(4000) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return;
        interruptSeen.current = d.at ?? interruptSeen.current;
        if (d.say && d.say !== 'Okay.') void announce(d.say);
      })
      .catch(() => undefined);
  };
  interruptTaskRef.current = interruptTask;

  const finishUtterance = useCallback(async () => {
    go('thinking');
    const blob = await stopRecorder();
    console.info('[edith] utterance recorded:', blob?.size ?? 0, 'bytes');
    if (!blob || blob.size < 2000) return resume();
    try {
      const { text } = await transcribeAudio(blob, 'utterance.webm');
      await handleHeard(text || '');
    } catch (e) {
      orbBeat('errorAt');
      say({ role: 'system', text: `Didn't catch that: ${(e as Error).message}` });
      resume();
    }
  }, [go, handleHeard, orbBeat, resume, say, stopRecorder]);

  // ---------------------------------------------------------------- session
  const startMic = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const ctx = ctxRef.current ?? new AudioContext();
      ctxRef.current = ctx;
      await ctx.resume().catch(() => undefined); // created suspended in some browsers
      const mic = ctx.createAnalyser();
      mic.fftSize = 1024;
      const src = ctx.createMediaStreamSource(stream);
      src.connect(mic);
      // Keep the last 20 s of raw mic audio, so the voice check gets exactly the
      // sentence the browser ears heard. ponytail: ScriptProcessor is deprecated but
      // needs no extra worklet file; AudioWorklet if browsers ever drop it.
      const tap = ctx.createScriptProcessor(4096, 1, 1);
      const mute = ctx.createGain();
      mute.gain.value = 0;
      const ring: Ring = {
        buf: new Float32Array(ctx.sampleRate * 20),
        pos: 0,
        rate: ctx.sampleRate,
        stop: () => (src.disconnect(), tap.disconnect()),
      };
      tap.onaudioprocess = (e) => {
        const x = e.inputBuffer.getChannelData(0);
        for (let i = 0; i < x.length; i++) ring.buf[(ring.pos + i) % ring.buf.length] = x[i];
        ring.pos += x.length;
      };
      src.connect(tap);
      tap.connect(mute);
      mute.connect(ctx.destination);
      pcmRef.current?.stop();
      pcmRef.current = ring;
      streamRef.current = stream;
      micAnalyserRef.current = mic;
      vadRef.current.floor = 0.01;
      if (phaseRef.current === 'idle') resume();
    } catch (e) {
      orbBeat('errorAt');
      say({ role: 'system', text: `Microphone unavailable: ${(e as Error).message}` });
    }
  }, [orbBeat, resume, say]);

  const stopMic = useCallback(() => {
    void stopRecorder();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    pcmRef.current?.stop();
    pcmRef.current = null;
    micAnalyserRef.current = null;
    if (phaseRef.current === 'listening') go('idle');
  }, [go, stopRecorder]);

  const shutdown = useCallback(() => {
    interrupt();
    stopMic();
    void ctxRef.current?.close();
    ctxRef.current = null;
    outAnalyserRef.current = null;
    go('idle');
  }, [go, interrupt, stopMic]);

  /** Core / Space: start listening, stop listening, or interrupt a reply. */
  const onCore = useCallback(() => {
    const p = phaseRef.current;
    if (p === 'thinking' || p === 'speaking') {
      interruptTaskRef.current(); // tapping the orb while she works: tap to interrupt
    } else if (onPhone()) {
      phoneEarsRef.current = !phoneEarsRef.current;
      if (!phoneEarsRef.current) stopNative();
      resume();
    } else if (streamRef.current) stopMic();
    else {
      cueRef.current('listen');
      void startMic();
    }
  }, [interrupt, resume, startMic, stopMic]);

  const sendTyped = (e: React.FormEvent) => {
    e.preventDefault();
    const t = draft.trim();
    if (!t) return;
    setDraft('');
    interrupt();
    void stopRecorder();
    void respond(t);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.closest('input, textarea, select');
      if (e.code === 'Space' && !typing) {
        e.preventDefault();
        onCore();
      } else if (e.key === 'Escape') {
        if (showSettings) setShowSettings(false);
        else if (actions) setActions(null);
        else shutdown();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [actions, onCore, showSettings, shutdown]);

  useEffect(() => () => shutdown(), [shutdown]);
  // The setup's sentences start with "EDITH": don't answer them.
  useEffect(() => {
    if (tour !== null) {
      interrupt();
      stopMic();
    }
  }, [tour, interrupt, stopMic]);

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    if (typeof speechSynthesis === 'undefined') return () => clearInterval(id); // Android WebView
    const loadVoices = () => setVoices(speechSynthesis.getVoices());
    loadVoices();
    speechSynthesis.addEventListener('voiceschanged', loadVoices);
    return () => {
      clearInterval(id);
      speechSynthesis.removeEventListener('voiceschanged', loadVoices);
    };
  }, []);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [log]);

  // ------------------------------------------------------- VAD + spectrum loop
  useEffect(() => {
    const canvas = canvasRef.current!;
    // One core: the ring of light ribbons (2D canvas, no WebGL needed).
    const core = new HoloCore();
    const g = canvas.getContext('2d');
    const buf = new Float32Array(1024);
    let raf = 0;
    let auraAt = 0; // last time the aura was given the live level

    const rms = (a: AnalyserNode | null) => {
      if (!a) return 0;
      a.getFloatTimeDomainData(buf);
      let s = 0;
      for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
      return Math.sqrt(s / buf.length);
    };

    const frame = (t: number) => {
      cancelAnimationFrame(raf); // the background ticker may call this too
      raf = requestAnimationFrame(frame);
      const p = phaseRef.current;
      const micLevel = rms(micAnalyserRef.current);

      if (p === 'listening' && recorderRef.current) {
        const v = vadRef.current;
        const thr = Math.max(THRESHOLDS[settingsRef.current.sensitivity - 1] ?? 0.018, v.floor * 3);
        if (!v.speech) v.floor = v.floor * 0.98 + Math.min(micLevel, 0.05) * 0.02;
        if (micLevel > thr) {
          v.belowSince = 0;
          if (!v.aboveSince) v.aboveSince = t;
          if (!v.speech && t - v.aboveSince > ONSET_MS) {
            v.speech = true;
            v.speechStart = t;
          }
        } else {
          v.aboveSince = 0;
          if (!v.belowSince) v.belowSince = t;
        }
        if (v.speech && ((v.belowSince && t - v.belowSince > settingsRef.current.pauseMs) || t - v.speechStart > MAX_UTTERANCE_MS)) {
          void finishUtterance();
        } else if (!v.speech && t - v.recStart > IDLE_RECORDER_RESET_MS) {
          void stopRecorder().then(() => phaseRef.current === 'listening' && startRecorder());
        }
      }

      // Browser voices expose no audio stream, so animate a synthetic level.
      const speakingLevel = outAnalyserRef.current && sourceRef.current
        ? rms(outAnalyserRef.current) * 4
        : 0.35 + 0.25 * Math.sin(t / 90) * Math.sin(t / 233);
      const shown = p === 'idle' ? deskPhaseRef.current : p;
      const target = shown === 'speaking' ? speakingLevel : p === 'listening' ? micLevel * 6 : 0;
      levelRef.current += (Math.min(target, 1) - levelRef.current) * 0.25;
      const lvl = levelRef.current;
      if (t - auraAt > 50) {
        auraAt = t; // the aura breathes with your voice, and with hers
        earRef.current.level(lvl);
      }

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const size = canvas.clientWidth;
      if (canvas.width !== Math.round(size * dpr)) {
        canvas.width = canvas.height = Math.round(size * dpr);
      }

      if (!g || document.hidden) return; // voice detection goes on in a hidden tab; drawing doesn't
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      const o = orbRef.current;
      core.draw(g, size, {
        t,
        state: resolveOrbState({ phase: shown, effort: o.effort, tools: o.tools, wakeAt: o.wakeAt, doneAt: o.doneAt, errorAt: o.errorAt, now: t }),
        level: lvl,
        acting: actingRef.current,
        accent: ACCENTS[settingsRef.current.accent].c,
        still: stillRef.current,
      });
    };
    raf = requestAnimationFrame(frame);
    // Animation frames stop in a background tab, which would stop voice detection
    // too. A worker's timer keeps running there.
    const ticker = new Worker(new URL('../lib/ticker.worker.ts', import.meta.url), { type: 'module' });
    ticker.onmessage = () => {
      if (document.hidden) frame(performance.now());
    };
    return () => {
      ticker.terminate();
      cancelAnimationFrame(raf);
    };
  }, [finishUtterance, startRecorder, stopRecorder]);

  // ------------------------------------------------------------------- view
  const accent = ACCENTS[settings.accent].c;
  const listening = (!!streamRef.current || phoneEarsRef.current) && phase !== 'idle';
  const statusText = {
    idle: online || onPhone() ? 'Standby' : 'Waking up',
    listening:
      now.getTime() < awakeUntil
        ? `Listening · ${Math.max(0, Math.ceil((awakeUntil - now.getTime()) / 1000))}s`
        : now.getTime() < convoUntil
          ? 'Awake · just talk'
          : 'Say “Hey Edith”',
    thinking: 'Processing',
    speaking: 'Speaking',
  }[phase];
  const shownPhase = phase === 'idle' ? deskPhase : phase;
  const shownStatus = phase === 'idle' && deskPhase !== 'idle' ? { listening: 'Listening', thinking: 'Processing', speaking: 'Speaking' }[deskPhase] : statusText;
  const busy = phase === 'thinking' || phase === 'speaking' || taskOn;
  const acting = taskOn || !!pilot;
  const missionState: 'live' | 'done' | 'stopped' = !mission ? 'done' : mission.done && !taskOn ? 'done' : busy ? 'live' : 'stopped';
  // The newest action is a draft that waits for your yes (power, commands, messages): offer the answer as buttons.
  const latest = stats?.actions?.[0];
  const awaiting = latest && /NOT done yet/i.test(latest.result) && Date.now() / 1000 - latest.ts < 600 ? latest : null;

  return (
    <div
      className={`jv jv-${shownPhase} ${acting ? 'jv-acting' : ''} ${still ? 'jv-still' : ''} ${vision && visionFloat === 'none' ? 'jv-vision-full' : ''} ${vision && visionFloat === 'app' ? 'jv-vision-mini' : ''}`}
      style={{ '--acc': accent } as React.CSSProperties}
    >
      {vision && (
        <VisionMode
          onExit={() => setVision(false)}
          onFloat={setVisionFloat}
          miniRef={visionMini}
          busy={phase === 'thinking' || phase === 'speaking'}
          onGesture={(g) => {
            if (g === 'stop') interrupt(); // open palm held while EDITH talks
            else void respond('What is this?'); // finger held up: ask about what's in view
          }}
        />
      )}
      {vision && visionFloat === 'none' && settings.captions && (
        <div className="jv-captions" aria-live="polite">
          {[...log]
            .filter((l) => l.role !== 'system')
            .slice(-2)
            .map((l, i) => (
              <p key={i} className={`jv-cap jv-cap-${l.role}`}>
                {l.text || '···'}
              </p>
            ))}
        </div>
      )}
      <style>{CSS}</style>
      {/* Boot: the rings draw in and lock, then the credit. On every launch and in every screen recording. */}
      <div className="jv-splash" aria-hidden>
        <svg viewBox="0 0 200 200" className="jv-boot">
          <ellipse cx="100" cy="100" rx="74" ry="64" className="jv-boot-ring" />
          <ellipse cx="100" cy="100" rx="74" ry="64" className="jv-boot-ring jv-boot-ring2" />
          <ellipse cx="100" cy="100" rx="74" ry="64" className="jv-boot-ring jv-boot-ring3" />
        </svg>
        <div className="jv-brand">E.D.I.T.H</div>
        <div className="jv-sub">Designed by {CREATOR}</div>
      </div>

      <header className="jv-top">
        <div className="jv-id">
          <div className="jv-brand">E.D.I.T.H</div>
          <div className="jv-sub">
            <span className={`jv-link jv-link-${link}`} />
            {link === 'pc' ? 'Linked to your PC' : link === 'synced' ? 'Phone · linked to PC' : 'Phone · standalone'}
            <span className="jv-sep" />
            <span className="jv-credit">Designed by {CREATOR}</span>
          </div>
        </div>
        <ol className="jv-hours" aria-label="Today by the hour">
          {Array.from({ length: 24 }, (_, h) => (
            <li key={h} className={h === now.getHours() ? 'jv-hour-now' : h < now.getHours() ? 'jv-hour-past' : ''} aria-current={h === now.getHours() ? 'time' : undefined}>
              {String(h).padStart(2, '0')}
            </li>
          ))}
        </ol>
        <div className="jv-brainchip" title={stats?.model ? `${stats.provider ? `${stats.provider} / ` : ''}${stats.model}` : undefined}>
          <span className={`jv-pulse ${busy ? 'jv-pulse-on' : ''}`} />
          <span>{stats?.model ? stats.model.split('/').pop() : settings.model !== 'edith-free' ? 'Local only' : 'Brain warming up'}</span>
          {!!stats?.reply_ms && <b className="jv-num">{(stats.reply_ms / 1000).toFixed(1)} s</b>}
        </div>
      </header>

      <main className="jv-stage">
        <section className="jv-col jv-col-l">
          <div className="jv-clockring">
            <Gauge label="Seconds" pct={(now.getSeconds() / 60) * 100} value={String(now.getDate()).padStart(2, '0')} size="xl" quiet />
            <div className="jv-clock-text">
              <b className="jv-num">{now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</b>
              <span>{now.toLocaleDateString([], { weekday: 'long' })}</span>
              <span>{now.toLocaleDateString([], { month: 'long', year: 'numeric' })}</span>
            </div>
          </div>
          <div className="jv-gauges">
            {stats?.disk ? (
              <Gauge label="Disk" detail={`${stats.disk.total - stats.disk.used} GB free`} pct={(100 * stats.disk.used) / stats.disk.total} value={`${Math.round((100 * stats.disk.used) / stats.disk.total)}%`} sub="used" warn={stats.disk.used / stats.disk.total > 0.9} />
            ) : (
              <Gauge label="Disk" pct={0} value="—" sub="used" />
            )}
            {stats?.power ? (
              <Gauge label="Battery" detail={stats.power.plugged ? 'charging' : 'on battery'} pct={stats.power.pct} value={`${stats.power.pct}%`} sub={stats.power.plugged ? 'on AC' : 'left'} warn={!stats.power.plugged && stats.power.pct < 20} />
            ) : (
              <Gauge label="Power" detail="no battery" pct={100} value="AC" sub="mains" />
            )}
            <Gauge
              label="Download"
              detail={stats?.net ? `↑ ${rate(stats.net.up).join(' ')}` : undefined}
              pct={stats?.net ? Math.min(100, (Math.log10(1 + stats.net.down) / 4) * 100) : 0}
              value={stats?.net ? rate(stats.net.down)[0] : '—'}
              sub={stats?.net ? rate(stats.net.down)[1] : 'KB/s'}
            />
          </div>

          <aside className={`jv-panel jv-log ${folded.log ? 'jv-folded' : ''} ${folded.logTall ? 'jv-tall' : ''}`} aria-label="Transcript">
            <div className="jv-log-head">
              <button className="jv-fold" onClick={() => fold('log')} aria-expanded={!folded.log}>
                <h2>Transcript</h2>
                {folded.log && <span className="jv-sum">{[...log].reverse().find((l) => l.role !== 'system' && l.text)?.text ?? 'No messages yet'}</span>}
                <ChevronDown className="jv-chev" size={16} aria-hidden />
              </button>
              {!folded.log && log.some((l) => l.role !== 'system') && (
                <div className="jv-log-acts">
                  <button
                    className="jv-mini-btn"
                    title={folded.logTall ? 'Make the transcript small' : 'Make the transcript tall'}
                    aria-label="Tall transcript"
                    aria-pressed={!!folded.logTall}
                    onClick={() => fold('logTall')}
                  >
                    {folded.logTall ? <Minimize2 size={12} aria-hidden /> : <Maximize2 size={12} aria-hidden />}
                  </button>
                  {log.filter((l) => l.role !== 'system').length > 12 && (
                    <button className="jv-mini-btn" title="Keep only the last 10 messages" onClick={() => void doClearChat(10)}>
                      Trim
                    </button>
                  )}
                  <button className="jv-mini-btn" title="Clear the chat and archive the transcript" aria-label="Clear chat" onClick={() => void doClearChat(0)}>
                    <Trash2 size={12} aria-hidden />
                  </button>
                </div>
              )}
            </div>
            <div className="jv-body" inert={folded.log}>
              <div ref={logRef} className="jv-log-body" aria-live="polite">
                {!log.some((l) => l.role !== 'system') && (
                  <p className="jv-hint">Say “Hey Edith”, press Space or tap the core, then speak. Or type below.</p>
                )}
                {log.map((l, i) => (l.role !== 'system' || l.text.endsWith('(not your voice).') || l.text.startsWith('Cleared ') || l.text.startsWith('Chat cleared') || l.text.startsWith('Trimmed ')) && (
                  <p key={i} className={`jv-line jv-${l.role}`}>
                    <b>{l.role === 'user' ? 'You' : l.role === 'edith' ? 'EDITH' : 'System'}</b>
                    {l.text || <span className="jv-dots" aria-label="thinking">···</span>}
                  </p>
                ))}
              </div>
            </div>
          </aside>
        </section>

        <section className="jv-center">
          <div className="jv-reactor">
            <button className="jv-core" onClick={onCore} aria-label={phase === 'idle' ? 'Start listening' : phase === 'listening' ? 'Stop listening' : 'Interrupt'}>
              <canvas ref={canvasRef} className="jv-canvas" />
            </button>

            <ul className="jv-arc jv-arc-l" aria-label="System diagnostics">
              {[
                { k: 'CPU', p: stats?.cpu, v: stats ? `${Math.round(stats.cpu)}%` : '—' },
                { k: 'RAM', p: stats ? (100 * stats.ram_used) / stats.ram_total : undefined, v: stats ? `${stats.ram_used}/${stats.ram_total} GB` : '—' },
                { k: 'GPU', p: stats?.gpu?.util, v: stats?.gpu ? `${Math.round(stats.gpu.util)}%` : 'none' },
                { k: 'VRAM', p: stats?.gpu ? (100 * stats.gpu.vram_used) / stats.gpu.vram_total : undefined, v: stats?.gpu ? `${stats.gpu.vram_used}/${stats.gpu.vram_total} GB` : '—' },
                { k: 'Health', p: stats?.health?.score, v: stats?.health ? `${Math.round(stats.health.score)}%` : '—', low: true },
              ].map((m, i) => {
                const p = Math.max(0, Math.min(100, m.p ?? 0));
                const hot = m.p !== undefined && (m.low ? p < 60 : p > 85);
                return (
                  <li key={m.k} className={`jv-diag ${hot ? 'jv-hot' : ''}`} style={{ '--i': i } as React.CSSProperties}>
                    <span>{m.k}</span>
                    <i style={{ '--v': `${p}%` } as React.CSSProperties} />
                    <b className="jv-num">{m.v}</b>
                  </li>
                );
              })}
            </ul>

            <ul className="jv-arc jv-arc-r" aria-label="Modes">
              <li style={{ '--i': 0 } as React.CSSProperties}>
                <button className={`jv-mode ${vision ? 'jv-on' : ''}`} onClick={() => setVision((v) => !v)} aria-pressed={vision} title="Vision mode: show EDITH anything through your webcam">
                  <Eye size={16} aria-hidden /> <span>Vision</span> <small>{vision ? 'on' : 'off'}</small>
                </button>
              </li>
              {!onPhone() && (
                <li style={{ '--i': 1 } as React.CSSProperties}>
                  <button
                    className={`jv-mode ${pilot ? 'jv-on' : ''}`}
                    onClick={togglePilot}
                    disabled={learn.on}
                    aria-pressed={!!pilot}
                    title="Pilot mode: tell EDITH what to do and it drives your mouse and keyboard. Esc twice stops it."
                  >
                    <Crosshair size={16} aria-hidden /> <span>Pilot</span> <small>{pilot ? 'on' : 'off'}</small>
                  </button>
                </li>
              )}
              {!onPhone() && (
                <li style={{ '--i': 2 } as React.CSSProperties}>
                  <button
                    className={`jv-mode ${learn.on || learnAsk ? 'jv-on' : ''}`}
                    onClick={() => !learn.on && setLearnAsk((v) => !v)}
                    aria-expanded={learn.on || learnAsk}
                    title="Learning mode: teach EDITH an app's controls (search bar, play, next…) and the tasks built from them."
                  >
                    <GraduationCap size={16} aria-hidden /> <span>Learn</span> <small>{learn.on ? (learn.state === 'paused' ? 'paused' : 'on') : 'off'}</small>
                  </button>
                </li>
              )}
            </ul>
          </div>

          <div className="jv-readout">
            <div className="jv-status" role="status">
              <span className="jv-dot" />
              {acting && shownPhase !== 'speaking' ? (pilot ? 'Pilot engaged' : 'Executing') : shownStatus}
            </div>
            {acting && (focusOn || pilot) && <div className="jv-target">Target · {pilot ? pilot.slice(0, 40) : focusOn}</div>}
            {settings.captions && (
              // The transcript is the one live region for screen readers; these lines repeat it for the eyes.
              <div className="jv-cc" aria-hidden>
                <p className={`jv-cc-you ${heardLive ? 'jv-cc-now' : ''}`}>
                  {(heardLive || captionShown(youSaid, shownPhase, now.getTime())) && <><b>You</b>{heardLive || youSaid?.text}</>}
                </p>
                <p className="jv-cc-edith">
                  {captionShown(sheSays, shownPhase, now.getTime()) && <span key={sheSays?.at}><b>EDITH</b>{sheSays?.text}</span>}
                </p>
              </div>
            )}
          </div>
          {(learn.on || learnAsk) && !onPhone() && (
            <div className="jv-learnbox">
            {!onPhone() &&
              (learn.on && learn.mode === 'map' ? (
                <div className="jv-learn jv-map" role="group" aria-label={`Learning ${learn.app ?? 'an app'}`}>
                  <div className="jv-learn">
                    <span className={`jv-vis-pill jv-on ${learn.state === 'paused' ? 'jv-learn-paused' : ''}`} role="status">
                      <span className="jv-learn-dot" aria-hidden />
                      {learn.state === 'paused' ? 'Paused' : 'Learning'} {learn.app} · {plural(learn.controls?.length ?? 0, 'control')}
                      {learn.tasks?.length ? ` · ${plural(learn.tasks.length, 'task')}` : ''}
                    </span>
                    <button
                      type="button"
                      className="jv-vis-pill"
                      onClick={() => void learnAct('undo')}
                      disabled={!learn.steps}
                      title="Take back the last control or step. You can also say: undo that."
                    >
                      Undo
                    </button>
                    <button type="button" className="jv-vis-pill" onClick={() => void learnAct(learn.state === 'paused' ? 'play' : 'pause')}>
                      {learn.state === 'paused' ? 'Resume' : 'Pause'}
                    </button>
                    <button type="button" className="jv-vis-pill" onClick={() => void learnAct('save')}>
                      Save map
                    </button>
                    <button type="button" className="jv-vis-pill jv-learn-quiet" onClick={() => void learnAct('cancel')}>
                      Discard
                    </button>
                  </div>
                  {learn.teaching ? (
                    <div className="jv-learn">
                      <span className="jv-map-note" role="status">
                        Teaching <b>{learn.teaching}</b> · {plural(learn.task_steps ?? 0, 'step')}. Do it in {learn.app}: click its controls, type an
                        example, press Enter.
                      </span>
                      <button type="button" className="jv-vis-pill jv-on" onClick={() => void learnAct('endtask')}>
                        Finish task
                      </button>
                    </div>
                  ) : (
                    <form
                      className="jv-learn-form"
                      onSubmit={(e) => {
                        e.preventDefault(); // native submit only: browsers hold it back while an IME composes
                        const what = String(new FormData(e.currentTarget).get('what') ?? '').trim();
                        if (!what) return;
                        e.currentTarget.reset();
                        void learnAct(mapKind === 'name' ? 'name' : 'task', what);
                      }}
                    >
                      <div className="jv-seg" role="group" aria-label="What to teach">
                        <button type="button" aria-pressed={mapKind === 'name'} onClick={() => setMapKind('name')}>
                          Control
                        </button>
                        <button type="button" aria-pressed={mapKind === 'task'} onClick={() => setMapKind('task')}>
                          Task
                        </button>
                      </div>
                      <input
                        name="what"
                        type="text"
                        required
                        maxLength={60}
                        autoComplete="off"
                        enterKeyHint="go"
                        aria-label={mapKind === 'name' ? 'Control name' : 'Task name'}
                        placeholder={mapKind === 'name' ? 'next, search bar, play…' : 'play song'}
                      />
                      <button type="submit" className="jv-vis-pill">
                        {mapKind === 'name' ? 'Name it' : 'Start task'}
                      </button>
                    </form>
                  )}
                  <p className="jv-map-hint" aria-live="polite">
                    {learn.pending
                      ? `Now click “${learn.pending}” in ${learn.app}.`
                      : learn.teaching
                        ? 'Say done when the task is finished.'
                        : `Say or type a control's name, then click it in ${learn.app}. Or say: task play song.`}
                  </p>
                  {!!learn.controls?.length && (
                    <ul className="jv-map-chips" aria-label={`Controls mapped in ${learn.app}`}>
                      {learn.controls.map((c) => (
                        <li key={c}>{c}</li>
                      ))}
                      {learn.tasks?.map((t) => (
                        <li key={`task-${t}`} className="jv-map-task">
                          task · {t}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : learn.on ? (
                <div className="jv-learn" role="group" aria-label="Learning mode">
                  <span className={`jv-vis-pill jv-on ${learn.state === 'paused' ? 'jv-learn-paused' : ''}`} role="status" title={learn.task}>
                    <span className="jv-learn-dot" aria-hidden />
                    {learn.state === 'paused' ? 'Paused' : 'Learning'} · {plural(learn.steps ?? 0, 'step')}
                  </span>
                  <button
                    type="button"
                    className="jv-vis-pill"
                    onClick={() => void learnAct('undo')}
                    disabled={!learn.steps}
                    title="Remove the last step (a stray click). You can also say: undo that."
                  >
                    Undo step
                  </button>
                  <button type="button" className="jv-vis-pill" onClick={() => void learnAct(learn.state === 'paused' ? 'play' : 'pause')}>
                    {learn.state === 'paused' ? 'Resume' : 'Pause'}
                  </button>
                  <button type="button" className="jv-vis-pill" onClick={() => void learnAct('save')}>
                    Save skill
                  </button>
                  <button type="button" className="jv-vis-pill jv-learn-quiet" onClick={() => void learnAct('cancel')}>
                    Discard
                  </button>
                </div>
              ) : learnAsk ? (
                <form
                  className="jv-learn-form"
                  onSubmit={(e) => {
                    e.preventDefault(); // native submit only: browsers hold it back while an IME composes
                    const what = String(new FormData(e.currentTarget).get('task') ?? '').trim();
                    if (!what) return;
                    setLearnAsk(false);
                    void learnAct(learnKind === 'app' ? 'map' : 'start', what);
                  }}
                  onKeyDown={(e) => e.key === 'Escape' && setLearnAsk(false)}
                >
                  <div className="jv-seg" role="group" aria-label="What to teach">
                    <button type="button" aria-pressed={learnKind === 'app'} onClick={() => setLearnKind('app')}>
                      An app
                    </button>
                    <button type="button" aria-pressed={learnKind === 'task'} onClick={() => setLearnKind('task')}>
                      One task
                    </button>
                  </div>
                  <label htmlFor="jv-learn-task">{learnKind === 'app' ? 'Teach EDITH the app' : 'Teach EDITH to'}</label>
                  <input
                    id="jv-learn-task"
                    name="task"
                    type="text"
                    required
                    maxLength={80}
                    autoComplete="off"
                    enterKeyHint="go"
                    placeholder={learnKind === 'app' ? 'Inzx' : 'export the report as PDF'}
                    autoFocus
                  />
                  <button type="submit" className="jv-vis-pill">
                    Start
                  </button>
                  <button type="button" className="jv-icon jv-learn-close" onClick={() => setLearnAsk(false)} aria-label="Close">
                    <X size={16} aria-hidden />
                  </button>
                </form>
              ) : null)}
            </div>
          )}

          <form className="jv-bar" onSubmit={sendTyped}>
            <label className="sr-only" htmlFor="jv-input">Message EDITH</label>
            <input id="jv-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Give EDITH a command…" autoComplete="off" />
            <kbd className="jv-kbd" aria-hidden>Enter</kbd>
            <button type="submit" className="jv-icon jv-send" aria-label="Send" disabled={!draft.trim()}>
              <Send size={18} />
            </button>
          </form>
        </section>

        <section className="jv-col jv-col-r">
          <aside className={`jv-panel jv-mission ${folded.now ? 'jv-folded' : ''} ${busy ? 'jv-mission-live' : ''}`} aria-label="Mission: what EDITH is doing" aria-live="polite">
            <button className="jv-fold" onClick={() => fold('now')} aria-expanded={!folded.now}>
              <h2>Mission</h2>
              <span className="jv-sum"><span className={`jv-pulse ${busy ? 'jv-pulse-on' : ''}`} />{acting ? (pilot ? 'Pilot engaged' : 'Executing') : statusText}</span>
              <ChevronDown className="jv-chev" size={16} aria-hidden />
            </button>
            <div className="jv-body" inert={folded.now}>
              <div className="jv-mission-body">
                {awaiting && (
                  <div className="jv-ask" role="alert">
                    <TriangleAlert size={18} aria-hidden />
                    <div>
                      <b>Your call</b>
                      <p>{toolLabel(awaiting.tool)} is waiting for your go-ahead. {awaiting.args !== '{}' && <code>{briefArgs(awaiting.args)}</code>}</p>
                      <div className="jv-ask-btns">
                        <button type="button" className="jv-go-btn" onClick={() => void respond('yes')}>Yes, do it</button>
                        <button type="button" className="jv-no-btn" onClick={() => void respond('no')}>No</button>
                      </div>
                    </div>
                  </div>
                )}
                {mission ? (
                  <div className="jv-obj">
                    <div className="jv-obj-top">
                      <span className={`jv-tag jv-tag-${missionState}`}>{{ live: 'In progress', done: 'Done', stopped: 'Stopped' }[missionState]}</span>
                      <time className="jv-num">{clockTime(mission.at)}</time>
                    </div>
                    <p className="jv-obj-ask">{mission.ask}</p>
                    {mission.steps.length > 0 ? (
                      <ol className="jv-steps">
                        {mission.steps.map((st) => {
                          const shown = st.state === 'run' && missionState !== 'live' ? 'stop' : st.state;
                          return (
                            <li key={st.id} className={`jv-step jv-step-${shown}`}>
                              <span className="jv-step-icon" aria-hidden>
                                {shown === 'run' ? <CircleDashed size={14} /> : shown === 'done' ? <Check size={14} strokeWidth={2.5} /> : <X size={14} strokeWidth={2.5} />}
                              </span>
                              <span>{toolLabel(st.name)}</span>
                              <small>{{ run: 'running', done: 'done', fail: 'failed', stop: 'stopped' }[shown]}</small>
                            </li>
                          );
                        })}
                      </ol>
                    ) : (
                      <p className="jv-hint">{missionState === 'live' ? 'Working it out…' : 'Answered without using any tools.'}</p>
                    )}
                  </div>
                ) : (
                  <p className="jv-hint">No mission yet. Ask me to open an app, find something on the web, or check your PC.</p>
                )}
                {stats?.activity && <p className="jv-activity">{stats.activity}</p>}
              </div>
            </div>
          </aside>

          <aside className={`jv-panel jv-sys ${folded.sys ? 'jv-folded' : ''}`} aria-label="Brain">
            <button className="jv-fold" onClick={() => fold('sys')} aria-expanded={!folded.sys}>
              <h2>Brain</h2>
              {folded.sys && <span className="jv-sum">{stats?.model ? stats.model.split('/').pop() : '—'}</span>}
              <ChevronDown className="jv-chev" size={16} aria-hidden />
            </button>
            <div className="jv-body" inert={folded.sys}>
              <div>
              <dl>
                <dt>Model</dt>
                <dd
                  title={
                    stats?.model
                      ? `${stats.provider ? `${stats.provider} / ` : ''}${stats.model}${stats.race_mode ? ` (${stats.race_mode})` : ''}${stats.configured_count ? ` · ${stats.ready_count ?? 0}/${stats.configured_count} APIs ready` : ''}`
                      : undefined
                  }
                >
                  {stats?.model
                    ? `${stats.model.split('/').pop()}${stats.race_mode ? ` · ${stats.race_mode}` : ''}`
                    : settings.model !== 'edith-free'
                      ? 'Local only'
                      : stats?.configured_count === 0
                        ? 'No API keys yet'
                        : 'Auto · warming up'}
                </dd>
                <dt>Reply</dt>
                <dd className="jv-num">{!stats ? '—' : stats.reply_ms ? `${(stats.reply_ms / 1000).toFixed(1)} s to first word` : 'no reply yet'}</dd>
                <dt>Ears</dt>
                <dd>{settings.ears === 'browser' ? `Browser · ${settings.lang}` : 'Whisper · local'}</dd>
                <dt>Voice</dt>
                <dd>{settings.engine === 'edith' ? 'EDITH' : settings.engine === 'browser' ? pickBrowserVoice(settings.browserVoice)?.name.replace(/^Microsoft /, '') || 'Browser' : `Kokoro · ${settings.kokoroVoice}`}</dd>
                <dt>Focus</dt>
                <dd title={focusOn ? 'Commands go to this window until you open something else or say “I’m done with this tab”' : undefined}>{focusOn || 'none'}</dd>
                <dt>Uptime</dt>
                <dd className="jv-num">{stats ? uptime(stats.uptime_s) : '—'}</dd>
              </dl>
              {stats?.health && (
                <div className="jv-meters jv-health">
                  {stats.health.items.map((i) => (
                    <div key={i.name} title={i.detail}><Meter label={i.name} pct={i.score} value={`${i.score}%`} warn="low" /></div>
                  ))}
                </div>
              )}
              </div>
            </div>
          </aside>

          <aside className={`jv-panel jv-logfeed ${folded.feed ? 'jv-folded' : ''}`} aria-label="Log: what EDITH did">
            <button className="jv-fold" onClick={() => fold('feed')} aria-expanded={!folded.feed}>
              <h2>Log</h2>
              {folded.feed && <span className="jv-sum">{stats?.actions?.[0] ? toolLabel(stats.actions[0].tool) : 'nothing yet'}</span>}
              <ChevronDown className="jv-chev" size={16} aria-hidden />
            </button>
            <div className="jv-body" inert={folded.feed}>
              <div>
                {stats?.actions?.length ? (
                  <ol className="jv-feed">
                    {stats.actions.slice(0, 6).map((a) => (
                      <li key={a.ts}>
                        <b>{toolLabel(a.tool)}</b>
                        <time className="jv-num">{ago(a.ts)}</time>
                        <span title={a.result}>{/NOT done yet/i.test(a.result) ? 'Waiting for your go-ahead' : a.result.replace(/^UNTRUSTED DATA from ([^:]+):.*/s, 'Read $1')}</span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="jv-hint">Nothing yet. Every action she takes shows here.</p>
                )}
              </div>
            </div>
          </aside>
          {stats?.test && (stats.test.state === 'running' || Date.now() / 1000 - (stats.test.end ?? 0) < 3600) && (
            <aside className={`jv-panel jv-test ${folded.test ? 'jv-folded' : ''}`} aria-label="Self test">
              <button className="jv-fold" onClick={() => fold('test')} aria-expanded={!folded.test}>
                <h2>Self test</h2>
                <span className={`jv-sum jv-test-${stats.test.state}`}>
                  {stats.test.state === 'running' ? `${stats.test.done}${stats.test.total ? ` / ${stats.test.total}` : ''} · ${stats.test.section}` : `${stats.test.state} · ${stats.test.done} checks · ${Math.round(stats.test.took ?? 0)} s`}
                </span>
                <ChevronDown className="jv-chev" size={16} aria-hidden />
              </button>
              <div className="jv-body" inert={folded.test}>
              <div>
                <Meter
                  warn="none"
                  label={stats.test.state === 'running' ? `Running · ${stats.test.section}` : `Done · ${stats.test.state}`}
                  pct={stats.test.state === 'running' ? (stats.test.total ? (100 * stats.test.done) / stats.test.total : 50) : 100}
                  value={`${stats.test.done}${stats.test.total ? ` / ${stats.test.total}` : ''}`}
                />
                <ul className="jv-checks">
                  {(stats.test.checks ?? []).map((c, i) => (
                    <li key={i} className={c.ok ? 'ok' : 'bad'} title={`${c.section}: ${c.name}`}>
                      <span aria-label={c.ok ? 'passed' : 'failed'}>{c.ok ? <Check size={10} strokeWidth={3} aria-hidden /> : <X size={10} strokeWidth={3} aria-hidden />}</span>{c.name}
                    </li>
                  ))}
                </ul>
              </div>
              </div>
            </aside>
          )}

          {bounty.active && bounty.recent && (
            <aside className={`jv-panel jv-bounty ${folded.bounty ? 'jv-folded' : ''}`} aria-label="Bug bounty">
              <button className="jv-fold" onClick={() => fold('bounty')} aria-expanded={!folded.bounty}>
                <h2>Hunt · {bounty.active}</h2>
                {folded.bounty && <span className="jv-sum">{bounty.findings?.length ?? 0} findings</span>}
                <ChevronDown className="jv-chev" size={16} aria-hidden />
              </button>
              <div className="jv-body" inert={folded.bounty}>
              <div>
                <div className="jv-sev-row">
                  {(['critical', 'high', 'medium', 'low', 'info'] as const)
                    .filter((sv) => bounty.counts?.[sv])
                    .map((sv) => (
                      <span key={sv} className={`jv-sev jv-sev-${sv}`}>{bounty.counts![sv]} {sv}</span>
                    ))}
                  {!bounty.findings?.length && <span className="jv-hint">No findings yet</span>}
                </div>
                <ul className="jv-finds">
                  {(bounty.findings ?? []).slice(0, 8).map((f, i) => (
                    <li key={i} className="jv-find">
                      <span className={`jv-sev-dot jv-sev-${f.severity}`} aria-label={f.severity} />
                      <span className="jv-find-title">{f.title}</span>
                      <span className="jv-find-target">{f.target}</span>
                    </li>
                  ))}
                </ul>
              </div>
              </div>
            </aside>
          )}
        </section>
      </main>

      <nav className="jv-dock" aria-label="Controls">
        <button type="button" className={`jv-dock-btn ${listening ? 'jv-on' : ''}`} onClick={onCore} aria-label={listening ? 'Stop listening' : 'Start listening'}>
          <span className="jv-dock-ring" aria-hidden />
          {phase === 'speaking' || phase === 'thinking' ? <Square size={20} /> : listening ? <Mic size={22} /> : <MicOff size={22} />}
          <small>{listening ? 'Listening' : 'Mic'}</small>
        </button>
        <button type="button" className="jv-dock-btn" onClick={openActions} title="Everything EDITH did">
          <span className="jv-dock-ring" aria-hidden />
          <History size={22} aria-hidden />
          <small>Activity</small>
        </button>
        <button
          type="button"
          className={`jv-dock-btn jv-int ${busy ? 'jv-int-live' : ''}`}
          onClick={interruptTask}
          aria-label="Interrupt: stop talking and the current task"
          title="Tap to interrupt (Ctrl+Alt+I): EDITH stops talking and stops the task she is on, and keeps listening. Stop all stops everything."
        >
          <span className="jv-dock-ring" aria-hidden />
          <Hand size={22} aria-hidden />
          <small>Interrupt</small>
        </button>
        <button
          type="button"
          className={`jv-dock-btn jv-kill ${taskOn || pilot ? 'jv-kill-armed' : ''} ${killReady ? '' : 'jv-kill-stale'}`}
          onClick={killAll}
          aria-busy={killing}
          aria-label="Stop everything (kill switch)"
          title={
            killReady
              ? 'Kill switch: stop every task, Pilot and skill now (Ctrl+Alt+K). Esc twice does the same.'
              : 'EDITH’s server is running older code without the kill switch: run “Restart EDITH Clean”. Until then, Esc twice stops a task.'
          }
        >
          <span className="jv-dock-ring" aria-hidden />
          <OctagonX size={26} aria-hidden />
          <small>{killing ? 'Stopping…' : killReady ? 'Stop all' : 'Restart needed'}</small>
        </button>
        <button type="button" className="jv-dock-btn" onClick={() => setShowSettings(true)}>
          <span className="jv-dock-ring" aria-hidden />
          <Settings2 size={22} aria-hidden />
          <small>Settings</small>
        </button>
        <button type="button" className="jv-dock-btn" onClick={toggleStill} aria-label={still ? 'Play motion' : 'Pause motion'} title="Pause or play the moving rings">
          <span className="jv-dock-ring" aria-hidden />
          {still ? <Play size={22} aria-hidden /> : <Pause size={22} aria-hidden />}
          <small>{still ? 'Play motion' : 'Pause motion'}</small>
        </button>
      </nav>

      {actions && (
        <div className="jv-scrim" onClick={() => setActions(null)}>
          <aside className="jv-drawer jv-actions" role="dialog" aria-label="Activity log" onClick={(e) => e.stopPropagation()}>
            <div className="jv-drawer-head">
              <h2>Activity</h2>
              <button className="jv-icon" onClick={() => setActions(null)} aria-label="Close activity log">
                <X size={18} />
              </button>
            </div>
            <p className="jv-hint">Every tool EDITH used, newest first. Secrets and codes are hidden.</p>
            {actions.length === 0 && <p className="jv-hint">Nothing yet.</p>}
            <ol>
              {actions.map((a, i) => (
                <li key={i}>
                  <div>
                    <b>{a.tool}</b>
                    <time>
                      {new Date(a.ts * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} · {a.channel}
                    </time>
                  </div>
                  {a.args !== '{}' && <code>{a.args}</code>}
                  <span>{a.result}</span>
                </li>
              ))}
            </ol>
          </aside>
        </div>
      )}

      {tour !== null && <EdithTour key={tour} start={tour} onClose={closeTour} />}
      {support && tour === null && (
        <div className="jv-scrim jv-tour-scrim" onClick={closeSupport}>
          <section className="jv-panel jv-support" role="dialog" aria-label="Your month with EDITH" onClick={(e) => e.stopPropagation()}>
            <header className="jv-support-top">
              <button className="jv-icon" onClick={closeSupport} aria-label="Close" autoFocus>
                <X size={18} />
              </button>
            </header>
            {month.done > 0 && (
              <div className="jv-wrapped">
                <div>
                  <big>{month.done >= 500 ? '500+' : month.done}</big>
                  <small>things I did for you</small>
                </div>
                <div>
                  <big>{month.days}</big>
                  <small>{month.days === 1 ? 'day' : 'days'} we worked together</small>
                </div>
                <div>
                  <big>0</big>
                  <small>ads, trackers or paywalls</small>
                </div>
              </div>
            )}
            <h2 className="jv-punch">{month.done ? 'Glad to be of use.' : 'Free, private, no ads.'}</h2>
            <p className="jv-support-foot">
              Designed and built by {CREATOR}.{' '}
              <button className="jv-later" onClick={closeSupport}>
                Close
              </button>
            </p>
          </section>
        </div>
      )}
      {showSettings && (
        <div className="jv-scrim" onClick={() => setShowSettings(false)}>
          <aside className="jv-drawer" role="dialog" aria-label="EDITH settings" onClick={(e) => e.stopPropagation()}>
            <div className="jv-drawer-head">
              <h2>Settings</h2>
              <button className="jv-icon" onClick={() => setShowSettings(false)} aria-label="Close settings">
                <X size={18} />
              </button>
            </div>

            <fieldset>
              <legend>Theme</legend>
              <div className="jv-swatches">
                {(Object.keys(ACCENTS) as Accent[]).map((k) => (
                  <button
                    key={k}
                    className={settings.accent === k ? 'on' : ''}
                    style={{ '--sw': ACCENTS[k].c } as React.CSSProperties}
                    onClick={() => update({ accent: k })}
                    aria-label={ACCENTS[k].label}
                    aria-pressed={settings.accent === k}
                  />
                ))}
              </div>
            </fieldset>

            <label>
              Brain
              <select value={settings.model} onChange={(e) => update({ model: e.target.value as Settings['model'] })}>
                <option value="edith-free">Cloud first (fast, free, auto-switch)</option>
                <option value="qwen3.5:2b">Local only (private, slower)</option>
              </select>
            </label>

            {isSynced() && settings.model !== LOCAL_MODEL && brain && (
              <fieldset className="jv-brain-box">
                <legend>Cloud Models &amp; Free APIs ({brain.configured_count} ready)</legend>
                <label>
                  Routing mode
                  <select
                    value={brain.mode}
                    disabled={brainBusy}
                    onChange={async (e) => {
                      const mode = e.target.value as 'auto' | 'manual';
                      setBrainBusy(true);
                      setBrainMsg('');
                      const fallbackProv = brain.provider || brain.providers.find((p) => p.configured)?.id || 'gemini';
                      const fallbackMod = brain.providers.find((p) => p.id === fallbackProv)?.active_model || '';
                      const st = await setBrainConfig(
                        mode === 'auto'
                          ? { mode: 'auto' }
                          : { mode: 'manual', provider: fallbackProv, model: manualModel || fallbackMod },
                      );
                      if (st) {
                        setBrain(st);
                        setManualModel(st.model || fallbackMod);
                        setBrainMsg(mode === 'auto' ? 'Auto-switching by task & intensity across free APIs.' : `Pinned to ${fallbackProv}.`);
                      }
                      setBrainBusy(false);
                    }}
                  >
                    <option value="auto">Auto (by task &amp; intensity across free APIs)</option>
                    <option value="manual">Manual (pin provider &amp; model)</option>
                  </select>
                </label>

                {brain.mode === 'auto' && (
                  <label>
                    Connect strategy
                    <select
                      value={brain.race_mode || 'hedge'}
                      disabled={brainBusy}
                      onChange={async (e) => {
                        const race_mode = e.target.value as BrainRaceMode;
                        setBrainBusy(true);
                        setBrainMsg('');
                        const st = await setBrainConfig({ race_mode });
                        if (st) {
                          setBrain(st);
                          setBrainMsg(
                            race_mode === 'race'
                              ? `Racing top ${st.race_top_n ?? 3} free models simultaneously — first to connect wins.`
                              : race_mode === 'hedge'
                                ? `Hedging top ${st.race_top_n ?? 3} models (${st.race_stagger_ms ?? 200} ms stagger).`
                                : 'Sequential fallback in task priority order.',
                          );
                        }
                        setBrainBusy(false);
                      }}
                    >
                      <option value="hedge">Fast Hedge (best model first, race backup after {brain.race_stagger_ms ?? 200} ms)</option>
                      <option value="race">Instant Race (connect top {brain.race_top_n ?? 3} at once — fastest wins)</option>
                      <option value="sequential">Sequential (one by one, lowest quota use)</option>
                    </select>
                  </label>
                )}

                {brain.mode === 'manual' && (
                  <>
                    <label>
                      Provider
                      <select
                        value={brain.provider}
                        disabled={brainBusy}
                        onChange={async (e) => {
                          const prov = e.target.value;
                          const info = brain.providers.find((p) => p.id === prov);
                          const mod = info?.default_model || '';
                          setManualModel(mod);
                          setBrainBusy(true);
                          const st = await setBrainConfig({ mode: 'manual', provider: prov, model: mod });
                          if (st) setBrain(st);
                          setBrainBusy(false);
                        }}
                      >
                        {brain.providers
                          .filter((p) => p.configured)
                          .map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.label}{p.ms ? ` (${p.ms} ms)` : ''}{p.cooldown_s > 0 ? ` — cooldown ${p.cooldown_s}s` : ''}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label>
                      Model
                      <input
                        list="edith-model-choices"
                        value={manualModel}
                        onChange={(e) => setManualModel(e.target.value)}
                        onBlur={async () => {
                          if (!manualModel.trim() || !brain.provider) return;
                          const st = await setBrainConfig({ mode: 'manual', provider: brain.provider, model: manualModel.trim() });
                          if (st) setBrain(st);
                        }}
                        placeholder="model id"
                        spellCheck={false}
                      />
                      <datalist id="edith-model-choices">
                        {(brain.providers.find((p) => p.id === brain.provider)?.models ?? []).map((m) => (
                          <option key={m} value={m} />
                        ))}
                      </datalist>
                    </label>
                  </>
                )}

                <p className="jv-hint">
                  Active: <code>{brain.active.provider || '—'}</code> / <code>{brain.active.model || '—'}</code>
                  {brain.active.ms ? ` (${brain.active.ms} ms)` : ''}
                  {brain.active.task && brain.active.intensity
                    ? ` · ${brain.active.task} (${brain.active.intensity})`
                    : ''}
                  {brain.openrouter_free_only ? ' · OpenRouter: free only' : ''}
                  <br />
                  Voice: say <em>“switch to openrouter”</em>, <em>“use nvidia”</em>, <em>“use auto mode”</em>, or <em>“clear chat”</em>.
                </p>

                <div className="jv-row-btns">
                  <button
                    className="jv-reset"
                    disabled={brainBusy || brain.configured_count === 0}
                    onClick={async () => {
                      setBrainBusy(true);
                      setBrainMsg('Testing configured APIs...');
                      const st = await probeBrainProviders();
                      if (st) {
                        setBrain(st);
                        const okCount = (st.results ?? []).filter((r) => r.ok).length;
                        setBrainMsg(`${okCount}/${(st.results ?? []).length} APIs responded.`);
                      } else {
                        setBrainMsg('Probe failed.');
                      }
                      setBrainBusy(false);
                    }}
                  >
                    <RefreshCw size={14} aria-hidden /> Test all keys
                  </button>
                  <button className="jv-reset" onClick={() => setShowMap((v) => !v)}>
                    {showMap ? 'Hide task map' : 'Task model map'}
                  </button>
                  <button className="jv-reset" onClick={() => setShowKeys((v) => !v)}>
                    {showKeys ? 'Hide API keys' : 'Manage API keys'}
                  </button>
                </div>

                {brainMsg && <p className="jv-hint">{brainMsg}</p>}

                {showMap && brain.task_map && (
                  <div className="jv-task-map">
                    {brain.task_map.map((t) => (
                      <div key={t.id} className="jv-tmap-card">
                        <div className="jv-tmap-head">
                          <b>{t.label}</b>
                          <em>{t.trait}</em>
                        </div>
                        <small className="jv-tmap-goal">{t.goal}</small>
                        <div className="jv-tmap-tiers">
                          {(['low', 'medium', 'high'] as const).map((tier) => {
                            const info = t.tiers[tier];
                            return (
                              <div key={tier} className="jv-tmap-row">
                                <span className="jv-tmap-tier">{tier}</span>
                                <code title={info.note}>{info.best || 'No key ready'}</code>
                                <small>{info.ready_count} ready</small>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {showKeys && (
                  <div className="jv-keys-list">
                    {brain.providers.map((p) => (
                      <div key={p.id} className="jv-key-row">
                        <div className="jv-key-top">
                          <span>
                            <i className={`jv-kdot ${p.configured ? (p.cooldown_s > 0 || p.ok === false ? 'bad' : 'ok') : ''}`} />
                            <b>{p.label}</b> {p.free && <em>free</em>}
                            {p.ms > 0 && <small>{p.ms} ms</small>}
                          </span>
                          {p.signup && (
                            <a href={p.signup} target="_blank" rel="noreferrer">
                              Get key
                            </a>
                          )}
                        </div>
                        <div className="jv-key-in">
                          <input
                            type="password"
                            value={keyDrafts[p.id] ?? ''}
                            onChange={(e) => setKeyDrafts((d) => ({ ...d, [p.id]: e.target.value }))}
                            placeholder={p.configured ? `${p.key_name} saved (paste to replace)` : p.key_name}
                            autoComplete="off"
                            spellCheck={false}
                          />
                          <button
                            className="jv-mini-btn"
                            disabled={brainBusy || !(keyDrafts[p.id] ?? '').trim()}
                            onClick={async () => {
                              setBrainBusy(true);
                              const res = await saveBrainKey(p.id, (keyDrafts[p.id] ?? '').trim());
                              if (res.ok && res.status) {
                                setBrain(res.status);
                                setKeyDrafts((d) => ({ ...d, [p.id]: '' }));
                                setBrainMsg(`Saved ${p.label} key.`);
                              } else {
                                setBrainMsg(res.error || 'Could not save key.');
                              }
                              setBrainBusy(false);
                            }}
                          >
                            Save
                          </button>
                        </div>
                        {p.requires_env && !p.configured && (
                          <small className="jv-key-err">Also set <code>{p.requires_env}</code> in cloud-keys.env</small>
                        )}
                        {p.last_error && <small className="jv-key-err">{p.last_error}</small>}
                      </div>
                    ))}
                  </div>
                )}
              </fieldset>
            )}

            <label>
              Speech recognition
              <select value={settings.ears} onChange={(e) => update({ ears: e.target.value as Settings['ears'] })}>
                <option value="browser">Instant (browser, live captions; audio goes to Microsoft/Google)</option>
                <option value="whisper">Private (local Whisper, ~2–4 s slower)</option>
              </select>
            </label>

            <label>
              Language you speak
              <select value={settings.lang} onChange={(e) => update({ lang: e.target.value as Settings['lang'] })}>
                <option value="en-IN">English (India)</option>
                <option value="en-GB">English (UK)</option>
                <option value="en-US">English (US)</option>
                <option value="hi-IN">Hindi (EDITH replies in Hindi)</option>
              </select>
            </label>

            <label>
              Voice engine
              <select value={settings.engine} onChange={(e) => update({ engine: e.target.value as Settings['engine'] })}>
                <option value="edith">EDITH (deep, metallic)</option>
                <option value="browser">Instant (browser neural voices)</option>
                <option value="kokoro">Kokoro (local, ~3 s per sentence)</option>
              </select>
            </label>

            {settings.engine === 'browser' ? (
              <label>
                Voice
                <select value={settings.browserVoice} onChange={(e) => update({ browserVoice: e.target.value })}>
                  <option value="">Auto (best British voice)</option>
                  {voices
                    .filter((v) => /^en/i.test(v.lang))
                    .map((v) => (
                      <option key={v.name} value={v.name}>
                        {v.name.replace(/^Microsoft /, '')} · {v.lang}
                      </option>
                    ))}
                </select>
              </label>
            ) : (
              <label>
                Voice
                <select value={settings.kokoroVoice} onChange={(e) => update({ kokoroVoice: e.target.value })}>
                  {KOKORO_VOICES.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <label>
              Speaking speed <output>{settings.rate.toFixed(2)}×</output>
              <input type="range" min="0.7" max="1.5" step="0.05" value={settings.rate} onChange={(e) => update({ rate: Number(e.target.value) })} />
            </label>

            <label>
              Replies
              <select value={settings.replyStyle} onChange={(e) => update({ replyStyle: e.target.value as Settings['replyStyle'] })}>
                <option value="short">Short and snappy</option>
                <option value="detailed">Detailed</option>
              </select>
            </label>

            <label>
              EDITH calls you
              <input value={settings.callMe} onChange={(e) => update({ callMe: e.target.value })} placeholder="sir" />
            </label>

            <label>
              Created by (stays on this PC)
              <input value={settings.creator} onChange={(e) => update({ creator: e.target.value })} placeholder="Your name" />
            </label>

            <label>
              Longest pause before EDITH answers <output>{(settings.pauseMs / 1000).toFixed(1)} s</output>
              <input type="range" min="800" max="3000" step="100" value={settings.pauseMs} onChange={(e) => update({ pauseMs: Number(e.target.value) })} />
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={voiceInterrupt} onChange={(e) => saveLive({ voice_interrupt: e.target.checked })} />
              Interrupt by voice: talking over EDITH stops her. Off: only a tap does (Interrupt, the orb, Ctrl+Alt+I)
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={quickAck} onChange={(e) => saveLive({ quick_ack: e.target.checked })} />
              Say “One moment, sir” when an answer is slow to start (background voice)
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={listeningSounds} onChange={(e) => saveLive({ listening_sounds: e.target.checked })} />
              Soft “Mm-hm” when you pause mid-sentence (background voice; best with headphones)
            </label>

            <label>
              Stay awake after “Hey Edith” <output>{awakeMin} min</output>
              <input
                type="range"
                min="1"
                max="60"
                step="1"
                value={awakeMin}
                onChange={(e) => setAwakeMin(Number(e.target.value))}
                onPointerUp={(e) => saveLive({ awake_min: Number((e.target as HTMLInputElement).value) })}
                onKeyUp={(e) => saveLive({ awake_min: Number((e.target as HTMLInputElement).value) })}
              />
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={settings.captions} onChange={(e) => update({ captions: e.target.checked })} />
              Captions: your words and hers under the orb
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={settings.sounds} onChange={(e) => update({ sounds: e.target.checked })} />
              Interface sounds: listening, working, task done, waiting for your yes
            </label>

            {settings.sounds && (
              <label>
                Sound volume <output>{Math.round(settings.soundVolume * 100)}%</output>
                <input
                  type="range"
                  min="0.1"
                  max="1"
                  step="0.1"
                  value={settings.soundVolume}
                  onChange={(e) => update({ soundVolume: Number(e.target.value) })}
                  onPointerUp={() => cueRef.current('done')}
                  onKeyUp={() => cueRef.current('done')}
                />
              </label>
            )}

            <label>
              Mic sensitivity <output>{['Noisy room', 'Low', 'Normal', 'High', 'Quiet room'][settings.sensitivity - 1]}</output>
              <input type="range" min="1" max="5" step="1" value={settings.sensitivity} onChange={(e) => update({ sensitivity: Number(e.target.value) })} />
            </label>

            <p className="jv-hint">Voice commands start with “Edith” or “Hey Edith”. Anything else the mic hears is ignored; typing always works.</p>

            <fieldset>
              <legend>Your voice</legend>
              <button className="jv-reset" onClick={() => (setShowSettings(false), setTour(VOICE))}>
                Record my voice
              </button>
              <button
                className="jv-reset"
                onClick={() => {
                  // start fresh: delete the voiceprint, then record a new one
                  void fetch(hub() + '/v1/edith/voice', { method: 'DELETE', headers: authHeaders() })
                    .catch(() => undefined)
                    .then(() => (setShowSettings(false), setTour(VOICE)));
                }}
              >
                Reset my voice and start fresh
              </button>
            </fieldset>
            <fieldset>
              <legend>Owner lock</legend>
              <label className="jv-check">
                <input type="checkbox" checked={locked} onChange={(e) => toggleOwner(e.target.checked)} />
                Lock this EDITH to me
              </label>
              <p className="jv-hint">
                On, only this window can change or restart EDITH. A copied build has no key, so it
                can’t claim to be yours. Off, EDITH runs open for anyone.
              </p>
            </fieldset>
            <fieldset>
              <legend>Phone</legend>
              {onPhone() ? (
                <>
                  <label>
                    PC address (Tailscale)
                    <input value={phoneLink.address} onChange={(e) => setPhoneLink({ ...phoneLink, address: e.target.value })} placeholder="https://my-pc.tail1234.ts.net" />
                  </label>
                  <label>
                    Pairing key (from the PC)
                    <input type="password" value={phoneLink.key} onChange={(e) => setPhoneLink({ ...phoneLink, key: e.target.value })} />
                  </label>
                  <label>
                    Standalone: cloud API address
                    <input value={phoneLink.cloudBase} onChange={(e) => setPhoneLink({ ...phoneLink, cloudBase: e.target.value })} />
                  </label>
                  <label>
                    Standalone: cloud API key
                    <input type="password" value={phoneLink.cloudKey} onChange={(e) => setPhoneLink({ ...phoneLink, cloudKey: e.target.value })} />
                  </label>
                  <label>
                    Standalone: model
                    <input value={phoneLink.cloudModel} onChange={(e) => setPhoneLink({ ...phoneLink, cloudModel: e.target.value })} />
                  </label>
                  <button className="jv-reset" onClick={() => (saveLink(phoneLink), void relink())}>
                    Save and connect ({link === 'synced' ? 'linked' : 'not linked'})
                  </button>
                  <p className="jv-hint">Keys stay on this phone. The cloud key is used only when the PC is out of reach.</p>
                </>
              ) : (
                <>
                  <button
                    className="jv-reset"
                    onClick={() =>
                      void fetch('/v1/edith/phone', { method: 'POST', headers: authHeaders() })
                        .then((r) => r.json())
                        .then((d) => setPairing({ key: d.key, address: d.address }))
                    }
                  >
                    Pair my phone
                  </button>
                  {pairing && (
                    <p className="jv-hint jv-pair">
                      PC address: {pairing.address ?? 'install Tailscale, sign in, then press Pair again'}
                      <br />
                      Pairing key: <code>{pairing.key}</code>
                      <br />
                      Once, in a terminal on this PC: <code>tailscale serve --bg 8001</code>
                    </p>
                  )}
                  <button
                    className="jv-reset"
                    onClick={() => void fetch('/v1/edith/phone', { method: 'DELETE', headers: authHeaders() }).then(() => setPairing(null))}
                  >
                    Unpair all phones
                  </button>
                </>
              )}
            </fieldset>
            <fieldset>
              <legend>Supporter</legend>
              {supporter ? (
                <p className="jv-hint">
                  ♥ Thank you, {supporter.who}. New features reach you first
                  {supporter.exp < '2090' ? `, until ${supporter.exp}` : ''}.
                </p>
              ) : (
                <>
                  <label>
                    Supporter key
                    <input
                      value={supKey}
                      onChange={(e) => (setSupKey(e.target.value), setSupError(''))}
                      placeholder="PRO1...."
                      spellCheck={false}
                    />
                  </label>
                  <button className="jv-reset" disabled={!supKey.trim()} onClick={() => void addKey()}>
                    Add key
                  </button>
                  <p className="jv-hint">
                    {supError ||
                      'Supporters get new features about six weeks before everyone else. Everything else stays free.'}
                  </p>
                </>
              )}
            </fieldset>
            <button className="jv-reset" onClick={() => (void doClearChat(0), setShowSettings(false))}>
              Clear chat &amp; archive transcript
            </button>
            <button className="jv-reset" onClick={() => (setShowSettings(false), setTour(0))}>
              Replay the setup tour
            </button>
            <button className="jv-reset" onClick={() => update(DEFAULTS)}>
              Reset to defaults
            </button>
            <button className="jv-reset" onClick={() => (setShowSettings(false), setSupport(true))}>
              Your month with EDITH
            </button>
          </aside>
        </div>
      )}
    </div>
  );
}

/** A labelled glowing bar; `spark` draws a history line in it, `mini` is the folded chip. */
/** "45s", "12m 5s", "3h 20m" for the Uptime row. */
function uptime(s: number): string {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
}

const TOOL_LABELS: Record<string, string> = {
  desktop_click: 'Click', desktop_type: 'Type', desktop_keys: 'Press keys', desktop_elements: 'Read the window',
  desktop_point: 'Point', desktop_scroll: 'Scroll', web_search: 'Search the web', open_website: 'Open website',
  open_app: 'Open app', open_anything: 'Open', open_url: 'Open link', run_code: 'Run command', ui_look: 'Look at the window',
  ui_act: 'Act in the window', read_screen: 'Read the screen', power: 'Power', get_weather: 'Weather', self_dev: 'Self-dev',
  morning_brief: 'Morning brief', system_status: 'System check', remember: 'Remember', edith_upgrades: 'Upgrades',
  send_whatsapp: 'WhatsApp message', keys: 'Press keys', click: 'Click',
};
/** "desktop_click" -> "Click", "approved:power" -> "Approved · Power". */
function toolLabel(name: string): string {
  const approved = name.startsWith('approved:');
  const raw = approved ? name.slice(9) : name;
  const label = TOOL_LABELS[raw] ?? raw.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
  return approved ? `Approved · ${label}` : label;
}
/** The one or two values that say what a draft will do, e.g. "shutdown". */
function briefArgs(json: string): string {
  try {
    const o = JSON.parse(json) as Record<string, unknown>;
    return Object.values(o).filter((v) => typeof v === 'string' || typeof v === 'number').map(String).join(' · ').slice(0, 80);
  } catch {
    return json.slice(0, 80);
  }
}
function clockTime(ms: number): string {
  return new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** "12s ago", "4m ago" for the Mission log. */
function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
}

/** ["840", "KB/s"], ["2.4", "MB/s"] from kilobytes per second. */
function rate(kbs: number): [string, string] {
  return kbs >= 1024 ? [(kbs / 1024).toFixed(1), 'MB/s'] : [String(Math.round(kbs)), 'KB/s'];
}

/** A ring gauge on the native <progress> element (screen readers get the value). */
function Gauge({ label, pct, value, sub, detail, warn, size, quiet }: { label: string; pct: number; value: string; sub?: string; detail?: string; warn?: boolean; size?: 'xl'; quiet?: boolean }) {
  const p = Math.max(0, Math.min(100, pct));
  return (
    <div className={`jv-gauge ${size === 'xl' ? 'jv-gauge-xl' : ''} ${warn ? 'jv-hot' : ''}`}>
      <div className="jv-gauge-ring">
        <progress className="jv-ring" value={p} max={100} aria-label={label} aria-valuetext={quiet ? undefined : [value, sub, detail].filter(Boolean).join(', ')} aria-hidden={quiet || undefined} style={{ '--value': p } as React.CSSProperties} />
        <div className="jv-gauge-in" aria-hidden>
          <b className="jv-num">{value}</b>
          {sub && <small>{sub}</small>}
        </div>
      </div>
      {!quiet && <span className="jv-gauge-label">{label}</span>}
      {!quiet && detail && <span className="jv-gauge-detail jv-num">{detail}</span>}
    </div>
  );
}

function Meter({ label, pct, value, spark, mini, warn = 'high' }: { label: string; pct: number; value?: string; spark?: number[]; mini?: boolean; warn?: 'high' | 'low' | 'none' }) {
  const p = Math.max(0, Math.min(100, pct));
  // warn=high: a busy CPU is the worry; warn=low: a low health score is; none: progress
  const hot = (warn === 'high' && p > 85) || (warn === 'low' && p < 30) ? ' jv-hot' : '';
  const v = { '--v': `${p}%` } as React.CSSProperties;
  if (mini) return <span className={`jv-mini${hot}`} title={`${label} ${Math.round(p)}%`}><i>{label}</i><b style={v} /></span>;
  return (
    <div className={`jv-meter${hot}`}>
      <span>{label}</span><b>{value}</b>
      <div className="jv-track" style={v}>
        {spark && spark.length > 1 && (
          <svg viewBox="0 0 39 10" preserveAspectRatio="none" aria-hidden>
            <polyline points={spark.map((x, i) => `${i + 40 - spark.length},${10 - x / 10}`).join(' ')} />
          </svg>
        )}
      </div>
    </div>
  );
}

const CSS = `
/* ---- E.D.I.T.H's command centre. A black room lit by the ribbon orb: its blue (the accent)
   for everything live, amber where a task has her, cool white for reading.
   Barlow Condensed for labels, system UI for reading, JetBrains Mono for numbers. See DESIGN.md. ---- */
@font-face{font-family:"Barlow Condensed";src:url(/fonts/BarlowCondensed-500.woff2) format("woff2");font-weight:500;font-display:swap}
@font-face{font-family:"Barlow Condensed";src:url(/fonts/BarlowCondensed-600.woff2) format("woff2");font-weight:600;font-display:swap}
@font-face{font-family:"Barlow Condensed";src:url(/fonts/BarlowCondensed-700.woff2) format("woff2");font-weight:700;font-display:swap}
@font-face{font-family:"JetBrains Mono";src:url(/fonts/JetBrainsMono-400.woff2) format("woff2");font-weight:400;font-display:swap}
@font-face{font-family:"JetBrains Mono";src:url(/fonts/JetBrainsMono-500.woff2) format("woff2");font-weight:500;font-display:swap}
@property --value{syntax:"<number>";inherits:true;initial-value:0}
.jv{--bg:#020207;--ink:#e6e9ff;--muted:#9aa2cc;--amber:#ffc56b;--faint:color-mix(in srgb,var(--acc) 26%,transparent);--hair:color-mix(in srgb,var(--acc) 12%,transparent);
  --warn:#ffb020;--danger:#ff4d4d;--ok:#5ef2a6;--panel:color-mix(in srgb,#10132e 58%,transparent);--line:var(--faint);--text:var(--ink);
  --label:"Barlow Condensed","Bahnschrift","Segoe UI Variable","Segoe UI",sans-serif;
  --mono:"JetBrains Mono","Cascadia Mono",Consolas,ui-monospace,monospace;
  --ease:cubic-bezier(.16,1,.3,1);--glow:0 0 10px color-mix(in srgb,var(--acc) 45%,transparent);
  position:fixed;inset:0;display:grid;grid-template-rows:auto minmax(0,1fr) auto;overflow:hidden;color:var(--ink);
  background:radial-gradient(ellipse 46% 54% at 50% 40%,#070820 0%,#050616 42%,var(--bg) 78%);
  font:15px/1.5 "Segoe UI Variable Text","Segoe UI Variable","Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased;
  caret-color:var(--acc);scrollbar-color:var(--faint) transparent;accent-color:var(--acc)}
.jv *{box-sizing:border-box}
.jv ::selection{background:color-mix(in srgb,var(--acc) 40%,transparent);color:#fff}
.jv button:focus-visible,.jv input:focus-visible,.jv select:focus-visible,.jv a:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.jv-num,.jv time{font-family:var(--mono);font-variant-numeric:tabular-nums}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}

.jv-top,.jv-stage,.jv-dock{position:relative;z-index:1}

/* ---- boot ---- */
.jv-splash{position:fixed;inset:0;z-index:30;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;
  background:radial-gradient(ellipse at center,#0c0d34,var(--bg) 70%);pointer-events:none;animation:jv-splash 3s var(--ease) forwards}
.jv-boot{width:180px;height:180px;fill:none;stroke:var(--acc);stroke-width:1.5;filter:drop-shadow(var(--glow))}
.jv-boot-ring{stroke-width:3;stroke-dasharray:440;stroke-dashoffset:440;transform-origin:100px 100px;animation:jv-draw 1.1s var(--ease) .1s forwards}
.jv-boot-ring2{rotate:60deg;stroke:color-mix(in srgb,var(--acc) 40%,#fff);animation-delay:.3s}
.jv-boot-ring3{rotate:120deg;stroke-width:1.5;stroke:var(--amber);animation-delay:.5s}
.jv-splash .jv-brand{font-size:32px;opacity:0;animation:jv-in .5s var(--ease) 1.2s forwards}
.jv-splash .jv-sub{opacity:0;animation:jv-in .5s var(--ease) 1.5s forwards}
@media (prefers-reduced-motion:reduce){.jv-splash{display:none}}
@keyframes jv-draw{to{stroke-dashoffset:0}}
@keyframes jv-in{from{opacity:0;translate:0 6px}to{opacity:1;translate:0 0}}
@keyframes jv-splash{0%,80%{opacity:1}100%{opacity:0;visibility:hidden}}

/* ---- header: name, the day by the hour, the brain ---- */
.jv-top{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:28px;padding:16px 28px 10px}
.jv-brand{font:700 24px/1 var(--label);letter-spacing:.42em;color:var(--ink);margin-right:-.42em;text-shadow:var(--glow)}
.jv-sub{display:flex;align-items:center;gap:8px;margin-top:8px;font:500 12.5px/1 var(--label);letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.jv-link{width:6px;height:6px;border-radius:50%;background:var(--muted)}
.jv-link-pc,.jv-link-synced{background:var(--ok);box-shadow:0 0 6px var(--ok)}
.jv-sep{width:1px;height:10px;background:var(--faint)}
.jv-hours{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(24,1fr);gap:4px;max-width:760px;justify-self:center;width:100%}
.jv-hours li{padding:4px 0 6px;border-bottom:2px solid var(--hair);text-align:center;font:500 11px/1 var(--mono);color:color-mix(in srgb,var(--muted) 70%,transparent)}
.jv-hours .jv-hour-past{border-bottom-color:var(--faint);color:var(--muted)}
.jv-hours .jv-hour-now{border-bottom-color:var(--acc);color:var(--ink);text-shadow:var(--glow)}
.jv-brainchip{grid-column:3;display:flex;align-items:center;gap:10px;height:34px;padding:0 14px;border:1px solid var(--faint);background:var(--panel);font:600 13px/1 var(--label);letter-spacing:.1em;text-transform:uppercase;white-space:nowrap;max-width:300px;overflow:hidden}
.jv-brainchip span:last-of-type{overflow:hidden;text-overflow:ellipsis}
.jv-brainchip b{font:500 12px/1 var(--mono);color:var(--acc)}

/* ---- stage ---- */
.jv-stage{display:grid;grid-template-columns:minmax(260px,300px) minmax(0,1fr) minmax(300px,350px);gap:24px;padding:4px 28px 0;min-height:0}
.jv-col{display:flex;flex-direction:column;gap:14px;min-height:0}
.jv-col-l .jv-log{flex:0 1 auto;height:196px;min-height:110px;margin-top:auto}
.jv-col-l .jv-log.jv-tall{flex:1 1 auto;height:auto}
.jv-col-l .jv-log.jv-folded{height:auto;min-height:0}
.jv-col-r{overflow-y:auto;overscroll-behavior:contain;scrollbar-width:none}
.jv-col-r .jv-mission{flex:1 0 auto}
.jv-col-r>.jv-panel:not(.jv-mission){flex:none}

/* panels: a thin lit frame with two cut corners */
.jv-panel{position:relative;display:flex;flex-direction:column;min-height:0;padding:14px 16px;border:1px solid var(--faint);background:var(--panel);
  clip-path:polygon(0 0,calc(100% - 14px) 0,100% 14px,100% 100%,14px 100%,0 calc(100% - 14px));transition:border-color .3s,padding .3s var(--ease)}
.jv-panel::before{content:"";position:absolute;top:0;left:0;width:42px;height:2px;background:var(--acc);box-shadow:var(--glow)}
.jv-mission-live{border-color:color-mix(in srgb,var(--acc) 70%,transparent)}
.jv-panel h2,.jv-drawer h2{margin:0;font:600 14px/1 var(--label);letter-spacing:.26em;text-transform:uppercase;color:var(--ink)}
.jv-fold{display:flex;align-items:center;gap:12px;width:100%;min-height:26px;padding:0;border:0;background:none;color:var(--ink);cursor:pointer;font:inherit;text-align:left}
.jv-fold h2{flex:none}
.jv-chev{margin-left:auto;flex:none;color:var(--muted);transition:rotate .32s var(--ease);rotate:0deg}
.jv-fold:hover .jv-chev{color:var(--acc)}
.jv-folded .jv-chev{rotate:-90deg}
.jv-folded{padding:11px 16px}
.jv-sum{flex:1;min-width:0;display:flex;align-items:center;gap:8px;justify-content:flex-end;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted);font-size:12.5px}
.jv-body{display:grid;grid-template-rows:minmax(0,1fr);flex:1;min-height:0;opacity:1;margin-top:12px;transition:grid-template-rows .4s var(--ease),opacity .3s ease,margin-top .4s var(--ease)}
.jv-body>*{min-height:0;overflow:hidden}
.jv-body>.jv-log-body{overflow-y:auto}
.jv-folded .jv-body{grid-template-rows:minmax(0,0fr);opacity:0;margin-top:0}
.jv-hint{margin:0;color:var(--muted);font-size:13.5px;line-height:1.5}

/* ---- left column: clock and gauges ---- */
.jv-clockring{display:flex;align-items:center;gap:16px}
.jv-clock-text{display:flex;flex-direction:column;gap:4px;min-width:0}
.jv-clock-text b{white-space:nowrap;font:500 26px/1 var(--mono);color:var(--ink);text-shadow:var(--glow)}
.jv-clock-text span{font:600 13px/1.2 var(--label);letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.jv-gauges{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.jv-gauge{display:flex;flex-direction:column;align-items:center;gap:6px;min-width:0}
.jv-gauge-ring{position:relative;display:grid;place-items:center}
progress.jv-ring{--size:76px;--thick:6px;--fill:var(--acc);--track:var(--hair);appearance:none;-webkit-appearance:none;width:var(--size);height:var(--size);
  border-radius:50%;border:var(--thick) solid transparent;background:conic-gradient(var(--fill) calc(var(--value) * 1%),var(--track) 0) border-box;
  background-clip:border-area;transition:--value 0s;filter:drop-shadow(0 0 4px color-mix(in srgb,var(--acc) 40%,transparent))}
@media (prefers-reduced-motion:no-preference){progress.jv-ring{transition-duration:.6s}}
@supports not (background-clip:border-area){progress.jv-ring{border:0;mask-image:radial-gradient(closest-side,transparent calc(100% - var(--thick)),#000 calc(100% - var(--thick) + .5px))}}
progress.jv-ring::-webkit-progress-bar,progress.jv-ring::-webkit-progress-value{display:none;background:none}
progress.jv-ring::-moz-progress-bar{display:none;background:none}
@media (forced-colors:active){progress.jv-ring{forced-color-adjust:none;--fill:CanvasText;--track:Canvas}}
.jv-gauge-xl progress.jv-ring{--size:112px;--thick:4px}
.jv-gauge-ring::after{content:"";position:absolute;inset:-6px;border-radius:50%;border:1px dashed var(--faint);pointer-events:none}
.jv-gauge-in{position:absolute;display:flex;flex-direction:column;align-items:center;line-height:1}
.jv-gauge-in b{font:500 14px/1 var(--mono);color:var(--ink)}
.jv-gauge-xl .jv-gauge-in b{font:600 44px/1 var(--label);letter-spacing:.02em;text-shadow:var(--glow)}
.jv-gauge-in small{margin-top:3px;font:600 10px/1 var(--label);letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.jv-gauge-detail{margin-top:-3px;font-size:10.5px;color:var(--muted);white-space:nowrap}
.jv-gauge-label{max-width:100%;font:600 11.5px/1.2 var(--label);letter-spacing:.12em;text-transform:uppercase;color:var(--muted);text-align:center;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-hot progress.jv-ring{--fill:var(--warn)}
.jv-hot .jv-gauge-in b{color:var(--warn)}

/* Transcript: small by default, tall on request */
.jv-log-head{display:flex;align-items:center;gap:8px}
.jv-log-head .jv-fold{flex:1;min-width:0}
.jv-log-acts{display:flex;gap:6px;flex:none}
.jv-mini-btn{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 9px;border:1px solid var(--faint);background:transparent;color:var(--muted);
  font:600 11.5px/1 var(--label);letter-spacing:.14em;text-transform:uppercase;cursor:pointer;transition:color .16s,border-color .16s}
.jv-mini-btn:hover:not(:disabled){color:var(--ink);border-color:var(--acc)}
.jv-log-body{overflow-y:auto;display:flex;flex-direction:column;gap:7px;padding-right:6px;scrollbar-width:thin}
.jv-line{flex:none;margin:0;font-size:13px;line-height:1.45;color:var(--ink)}
@media (prefers-reduced-motion:no-preference){.jv-line{animation:jv-in .3s var(--ease)}}
.jv-line b{margin-right:8px;font:600 11.5px/1 var(--label);letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.jv-edith b{color:var(--acc)}
.jv-user{color:color-mix(in srgb,var(--ink) 80%,var(--muted))}
.jv-system{color:var(--muted)}
.jv-dots{color:var(--acc)}
@media (prefers-reduced-motion:no-preference){.jv-dots{animation:jv-blink 1s steps(2) infinite}}

/* ---- the orb ---- */
.jv-center{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;min-width:0;min-height:0}
.jv-reactor{--d:min(54vh,30vw,560px);position:relative;width:var(--d);aspect-ratio:1;flex:none;margin:0 auto}
.jv-core{position:absolute;inset:0;padding:0;border:0;border-radius:50%;background:none;cursor:pointer}
.jv-core:focus-visible{outline-offset:-14px}
.jv-canvas{position:absolute;inset:-9%;width:118%;height:118%}

/* arcs: diagnostics fanned left of the core, modes fanned right */
.jv-arc{list-style:none;margin:0;padding:0;position:absolute;inset:0;pointer-events:none}
.jv-arc li{position:absolute;top:calc(50% + sin(var(--a)) * var(--r));translate:0 -50%;pointer-events:auto}
.jv-arc-l li{--a:calc(-28deg + var(--i) * 14deg);--r:calc(var(--d) * .62);right:calc(50% + cos(var(--a)) * var(--r))}
.jv-arc-r li{--a:calc(-16deg + var(--i) * 16deg);--r:calc(var(--d) * .62);left:calc(50% + cos(var(--a)) * var(--r))}
.jv-diag{display:grid;grid-template-columns:44px 92px 82px;align-items:center;gap:8px;padding:5px 0}
.jv-diag span{font:600 12px/1 var(--label);letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.jv-diag i{position:relative;height:5px;background:var(--hair);overflow:hidden}
.jv-diag i::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);background:var(--acc);box-shadow:var(--glow);transition:width .8s var(--ease)}
.jv-diag b{font:500 12px/1 var(--mono);color:var(--ink);text-align:right;white-space:nowrap}
.jv-diag.jv-hot i::before{background:var(--warn)}
.jv-diag.jv-hot b{color:var(--warn)}
.jv-mode{display:flex;align-items:center;gap:10px;min-width:150px;height:38px;padding:0 14px;border:1px solid var(--faint);background:var(--panel);color:var(--ink);cursor:pointer;
  font:600 13.5px/1 var(--label);letter-spacing:.18em;text-transform:uppercase;transition:border-color .16s,background .16s,translate .2s var(--ease);translate:0 0}
.jv-mode small{margin-left:auto;font:500 11px/1 var(--mono);letter-spacing:0;text-transform:none;color:var(--muted)}
.jv-mode:hover:not(:disabled){border-color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,transparent);translate:4px 0}
.jv-mode.jv-on{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 18%,transparent);box-shadow:var(--glow)}
.jv-mode.jv-on small{color:var(--acc)}
.jv-mode:disabled{opacity:.4;cursor:default}
.jv-arc-l li,.jv-arc-r li{opacity:1}
@media (prefers-reduced-motion:no-preference){.jv-arc li{animation:jv-in .5s var(--ease) both;animation-delay:calc(2.4s + var(--i) * 80ms)}}

.jv-readout{display:flex;flex-direction:column;align-items:center;gap:8px;margin-top:20px;width:100%}
.jv-status{display:flex;align-items:center;gap:10px;font:600 16px/1 var(--label);letter-spacing:.36em;text-transform:uppercase;color:var(--ink);margin-right:-.36em;text-shadow:var(--glow)}
.jv-dot{width:7px;height:7px;background:var(--acc);rotate:45deg;box-shadow:var(--glow)}
.jv-idle:not(.jv-acting) .jv-dot{background:var(--muted);box-shadow:none}
@media (prefers-reduced-motion:no-preference){.jv-listening .jv-dot,.jv-speaking .jv-dot,.jv-thinking .jv-dot{animation:jv-blink 1.1s ease-in-out infinite}}
.jv-acting .jv-status{color:var(--amber)}
.jv-acting .jv-dot{background:var(--amber)}
.jv-target{font:500 12px/1 var(--mono);color:var(--muted);max-width:52ch;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* captions: your words, then the sentence she is saying */
.jv-cc{display:flex;flex-direction:column;align-items:center;gap:4px;width:min(660px,100%);text-align:center}
.jv-cc p{margin:0;max-width:100%;overflow:hidden;overflow-wrap:anywhere}
.jv-cc-you{min-height:21px;font-size:15px;line-height:21px;color:var(--muted);display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical}
.jv-cc-now{color:var(--ink)}
.jv-cc-edith{min-height:54px;max-height:81px;font-size:20px;line-height:27px;color:var(--ink);text-wrap:balance}
.jv-cc b{margin-right:10px;font:600 12.5px/1 var(--label);letter-spacing:.14em;text-transform:uppercase}
.jv-cc-you b{color:var(--muted)}
.jv-cc-edith b{color:var(--acc)}
@media (prefers-reduced-motion:no-preference){.jv-cc-edith span{animation:jv-fade .22s ease-out}}
.jv-learnbox{display:flex;flex-direction:column;align-items:center;gap:8px;max-width:640px}

/* Learn mode (same controls, holo skin) */
.jv-vis-pill{display:inline-flex;align-items:center;gap:8px;height:36px;padding:0 14px;border:1px solid var(--faint);background:var(--panel);color:var(--ink);
  font:600 13px/1 var(--label);letter-spacing:.18em;text-transform:uppercase;cursor:pointer;transition:background .16s,border-color .16s,color .16s}
.jv-vis-pill:hover:not(:disabled){border-color:var(--acc)}
.jv-vis-pill.jv-on{border-color:var(--acc);color:var(--acc);background:color-mix(in srgb,var(--acc) 12%,transparent)}
.jv-vis-pill:disabled{opacity:.4;cursor:default}
.jv-learn,.jv-learn-form{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px}
.jv-learn [role=status]{cursor:default}
.jv-learn-form label{font:600 13px/1 var(--label);letter-spacing:.2em;text-transform:uppercase;color:var(--ink)}
.jv-learn-form input{width:min(32ch,60vw);height:36px;padding:0 12px;border:1px solid var(--faint);background:var(--panel);color:var(--ink);font:inherit;font-size:14px}
.jv-learn-form input::placeholder{color:var(--muted)}
.jv-learn-form input:focus-visible{border-color:var(--acc);outline-offset:0}
.jv-learn-form .jv-learn-close{width:36px;height:36px}
.jv-learn-dot{width:7px;height:7px;background:var(--acc);rotate:45deg}
@media (prefers-reduced-motion:no-preference){.jv-learn-dot{animation:jv-blink 1.6s ease-in-out infinite}}
.jv-vis-pill.jv-learn-paused{border-color:var(--warn);color:var(--warn)}
.jv-learn-paused .jv-learn-dot{background:var(--warn);animation:none}
.jv-vis-pill.jv-learn-quiet{border-color:transparent;background:transparent;color:var(--muted)}
.jv-map{flex-direction:column;gap:10px;flex-basis:100%}
.jv-seg{display:inline-flex;border:1px solid var(--faint);overflow:hidden}
.jv-seg button{height:34px;border:0;background:transparent;color:var(--muted);padding:0 14px;cursor:pointer;font:600 12.5px/1 var(--label);letter-spacing:.18em;text-transform:uppercase}
.jv-seg button+button{border-left:1px solid var(--faint)}
.jv-seg button[aria-pressed=true]{background:color-mix(in srgb,var(--acc) 16%,transparent);color:var(--acc)}
.jv-map .jv-learn-form input{width:min(26ch,52vw)}
.jv-map-note{font-size:13.5px;line-height:1.45;color:var(--ink);max-width:46ch;text-align:center}
.jv-map-note b{color:var(--acc);font-weight:600}
.jv-map-hint{margin:0;min-height:1.3em;font-size:13px;color:var(--muted);text-align:center}
.jv-map-chips{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;justify-content:center;gap:6px;max-width:560px}
.jv-map-chips li{padding:5px 9px;border:1px solid var(--faint);font-size:12.5px;line-height:1;color:var(--ink)}
.jv-map-chips .jv-map-task{border-style:dashed;color:var(--muted)}

/* command line */
.jv-bar{display:flex;gap:10px;align-items:center;width:min(620px,100%);padding:6px 6px 6px 14px;border:1px solid var(--faint);background:var(--panel);
  clip-path:polygon(0 0,calc(100% - 12px) 0,100% 12px,100% 100%,12px 100%,0 calc(100% - 12px));transition:border-color .2s}
.jv-bar:focus-within{border-color:var(--acc)}
.jv-bar input{flex:1;min-width:0;height:40px;border:0;background:transparent;color:var(--ink);font:16px/1 inherit}
.jv-bar input::placeholder{color:var(--muted)}
.jv-bar input:focus-visible{outline:none}
.jv-kbd{flex:none;padding:3px 6px;border:1px solid var(--faint);font:11px/1 var(--mono);color:var(--muted)}
.jv-icon{display:grid;place-items:center;width:40px;height:40px;border:1px solid var(--faint);background:transparent;color:var(--ink);cursor:pointer;transition:background .16s,border-color .16s}
.jv-icon:hover:not(:disabled){border-color:var(--acc);background:color-mix(in srgb,var(--acc) 10%,transparent)}
.jv-icon:disabled{opacity:.35;cursor:default}
.jv-send:not(:disabled){color:var(--acc);border-color:var(--acc)}

/* ---- Mission ---- */
.jv-mission-body{display:flex;flex-direction:column;overflow-y:auto!important;scrollbar-width:thin;padding-right:4px}
.jv-pulse{flex:none;width:6px;height:6px;background:var(--muted);rotate:45deg}
.jv-pulse-on{background:var(--acc);box-shadow:var(--glow)}
@media (prefers-reduced-motion:no-preference){.jv-pulse-on{animation:jv-blink 1.1s ease-in-out infinite}}
.jv-mission .jv-sum{color:var(--ink)}
.jv-ask{display:grid;grid-template-columns:18px 1fr;gap:12px;margin-bottom:14px;padding:12px;border:1px solid var(--warn);background:color-mix(in srgb,var(--warn) 9%,transparent);color:var(--warn)}
.jv-ask b{display:block;font:700 14px/1.2 var(--label);letter-spacing:.2em;text-transform:uppercase}
.jv-ask p{margin:6px 0 12px;color:var(--ink);font-size:13.5px;line-height:1.45}
.jv-ask code{font:12px/1.4 var(--mono);color:var(--ink);overflow-wrap:anywhere}
.jv-ask-btns{display:flex;gap:8px}
.jv-go-btn,.jv-no-btn{height:34px;padding:0 14px;cursor:pointer;font:600 12.5px/1 var(--label);letter-spacing:.18em;text-transform:uppercase}
.jv-go-btn{border:1px solid var(--warn);background:var(--warn);color:#1a0f00}
.jv-go-btn:hover{background:color-mix(in srgb,var(--warn) 85%,#fff)}
.jv-no-btn{border:1px solid var(--faint);background:transparent;color:var(--ink)}
.jv-no-btn:hover{border-color:var(--acc)}
.jv-obj-top{display:flex;align-items:center;justify-content:space-between;gap:10px}
.jv-obj-top time{font-size:11.5px;color:var(--muted)}
.jv-tag{display:inline-flex;align-items:center;height:22px;padding:0 8px;border:1px solid currentColor;font:600 11.5px/1 var(--label);letter-spacing:.18em;text-transform:uppercase}
.jv-tag-live{color:var(--acc)}
.jv-tag-done{color:var(--ok)}
.jv-tag-stopped{color:var(--muted)}
.jv-obj-ask{margin:10px 0 10px;font-size:15.5px;line-height:1.4;font-weight:500;color:var(--ink);overflow-wrap:anywhere}
.jv-steps{list-style:none;margin:0;padding:0 0 0 2px;display:flex;flex-direction:column}
.jv-step{position:relative;display:grid;grid-template-columns:22px 1fr auto;align-items:center;gap:8px;padding:6px 0;font-size:13.5px}
@media (prefers-reduced-motion:no-preference){.jv-step{animation:jv-in .28s var(--ease)}}
.jv-step+.jv-step::before{content:"";position:absolute;left:8px;top:-6px;height:12px;width:1px;background:var(--faint)}
.jv-step-icon{display:grid;place-items:center;width:18px;height:18px;rotate:0deg}
.jv-step small{font:600 11px/1 var(--label);letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.jv-step-run .jv-step-icon,.jv-step-run small{color:var(--acc)}
@media (prefers-reduced-motion:no-preference){.jv-step-run .jv-step-icon{animation:jv-spin 1.4s linear infinite}}
.jv-step-done .jv-step-icon{color:var(--ok)}
.jv-step-fail .jv-step-icon,.jv-step-fail small{color:var(--danger)}
.jv-step-stop{color:var(--muted)}
.jv-activity{margin:12px 0 0;padding:10px 12px;border:1px solid var(--faint);font-size:13px;line-height:1.5;color:var(--ink)}

/* Brain and Log */
.jv-sys dl{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0;font-size:13px}
.jv-sys dt{font:600 11.5px/1.6 var(--label);letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.jv-sys dd{margin:0;text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-sys dd.jv-num{font-size:12px}
.jv-meters{display:grid;grid-template-columns:1fr 1fr;gap:10px 14px}
.jv-meter{display:grid;grid-template-columns:1fr auto;gap:6px 10px;align-items:baseline}
.jv-meter span{font:600 11.5px/1 var(--label);letter-spacing:.14em;text-transform:uppercase;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-meter b{font:500 12px/1 var(--mono);color:var(--ink)}
.jv-track{grid-column:1/-1;position:relative;height:3px;background:var(--hair);overflow:hidden}
.jv-track::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);background:var(--acc);transition:width .8s var(--ease)}
.jv-hot .jv-track::before{background:var(--warn)}
.jv-hot b{color:var(--warn)}
.jv-health{grid-template-columns:1fr;gap:7px;margin-top:12px;padding-top:10px;border-top:1px solid var(--hair)}
.jv-health .jv-meter{grid-template-columns:90px 1fr 40px;align-items:center;gap:10px}
.jv-health .jv-meter span{grid-column:1;grid-row:1;letter-spacing:.06em}
.jv-health .jv-meter b{grid-column:3;grid-row:1;text-align:right;font-size:11px}
.jv-health .jv-track{grid-column:2;grid-row:1}
.jv-feed{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.jv-feed li{display:grid;grid-template-columns:1fr auto;gap:2px 10px;padding:7px 0;border-bottom:1px solid var(--hair)}
.jv-feed li:last-child{border-bottom:0}
.jv-feed b{font:600 13.5px/1.3 var(--label);letter-spacing:.06em;color:var(--ink)}
.jv-feed time{font-size:11px;color:var(--muted)}
.jv-feed span{grid-column:1/-1;font-size:12.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* Self test and Hunt */
.jv-checks{list-style:none;margin:12px 0 0;padding:0;display:grid;grid-template-columns:1fr 1fr;gap:6px 10px;max-height:190px;overflow-y:auto;scrollbar-width:thin}
.jv-checks li{display:flex;gap:7px;align-items:center;min-width:0;font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.jv-checks li span{flex:none;width:14px;height:14px;display:grid;place-items:center;color:#02140b;background:var(--ok)}
.jv-checks li.bad{color:var(--ink)}
.jv-checks li.bad span{background:var(--danger);color:#fff}
.jv-test-passed{color:var(--ok)}
.jv-test-failed{color:var(--danger)}
.jv-mini{display:flex;flex-direction:column;gap:4px;width:40px}
.jv-mini i{font:600 10px/1 var(--label);font-style:normal;letter-spacing:.14em;color:var(--muted)}
.jv-mini b{position:relative;height:3px;background:var(--hair);overflow:hidden}
.jv-mini b::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);background:var(--acc)}
.jv-sev-row{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 10px}
.jv-sev{font:600 11px/1 var(--label);letter-spacing:.12em;text-transform:uppercase;padding:4px 7px;border:1px solid currentColor;white-space:nowrap}
.jv-finds{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px;max-height:200px;overflow-y:auto;scrollbar-width:thin}
.jv-find{display:grid;grid-template-columns:8px 1fr auto;align-items:center;gap:8px;font-size:12.5px}
.jv-find-title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-find-target{color:var(--muted);font:11px/1.4 var(--mono);max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-sev-dot{width:7px;height:7px;background:currentColor;rotate:45deg}
.jv-sev-critical{color:#ff3b3b}.jv-sev-high{color:#ff6b3d}.jv-sev-medium{color:#ffb13d}.jv-sev-low{color:#ffe14d}.jv-sev-info{color:#a9c8d8}

/* ---- the dock ---- */
.jv-dock{display:flex;justify-content:center;align-items:flex-end;gap:18px;padding:10px 28px 16px}
.jv-dock-btn{position:relative;display:flex;flex-direction:column;align-items:center;gap:6px;width:84px;padding:0;border:0;background:none;color:var(--ink);cursor:pointer}
.jv-dock-btn>svg{position:relative;margin-top:16px;transition:scale .2s var(--ease);scale:1}
.jv-dock-ring{position:absolute;top:0;left:50%;width:56px;height:56px;margin-left:-28px;border-radius:50%;
  border:2px solid var(--faint);background:radial-gradient(circle,color-mix(in srgb,var(--acc) 14%,transparent),transparent 70%);transition:border-color .2s,box-shadow .2s}
.jv-dock-ring::before{content:"";position:absolute;inset:-7px;border-radius:50%;border:2px dashed color-mix(in srgb,var(--acc) 40%,transparent);rotate:0deg}
.jv-dock-btn small{margin-top:22px;font:600 11.5px/1 var(--label);letter-spacing:.16em;text-transform:uppercase;color:var(--muted);white-space:nowrap}
.jv-dock-btn:hover .jv-dock-ring,.jv-dock-btn:focus-visible .jv-dock-ring{border-color:var(--acc);box-shadow:var(--glow)}
.jv-dock-btn:hover>svg{scale:1.1}
.jv-dock-btn:hover small{color:var(--ink)}
.jv-dock-btn:focus-visible{outline:none}
.jv-dock-btn:focus-visible .jv-dock-ring{outline:2px solid var(--acc);outline-offset:9px}
@media (prefers-reduced-motion:no-preference){.jv-dock-btn:hover .jv-dock-ring::before{animation:jv-spin 6s linear infinite}}
.jv-dock-btn.jv-on .jv-dock-ring{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 30%,transparent);box-shadow:var(--glow)}
.jv-dock-btn.jv-on small{color:var(--acc)}
.jv-dock-btn.jv-int-live .jv-dock-ring{border-color:var(--warn);box-shadow:0 0 10px color-mix(in srgb,var(--warn) 50%,transparent)}
.jv-dock-btn.jv-int-live,.jv-dock-btn.jv-int-live small{color:var(--warn)}
.jv-dock-btn.jv-kill{width:100px;color:var(--danger)}
.jv-dock-btn.jv-kill .jv-dock-ring{width:70px;height:70px;margin-left:-35px;top:-8px;border-color:color-mix(in srgb,var(--danger) 65%,transparent);background:radial-gradient(circle,color-mix(in srgb,var(--danger) 22%,transparent),transparent 70%)}
.jv-dock-btn.jv-kill .jv-dock-ring::before{border-color:color-mix(in srgb,var(--danger) 45%,transparent)}
.jv-dock-btn.jv-kill>svg{margin-top:14px}
.jv-dock-btn.jv-kill small{margin-top:24px;color:var(--danger);font-weight:700}
.jv-dock-btn.jv-kill:hover .jv-dock-ring{border-color:var(--danger);box-shadow:0 0 14px color-mix(in srgb,var(--danger) 60%,transparent)}
.jv-dock-btn.jv-kill:focus-visible .jv-dock-ring{outline-color:var(--danger)}
.jv-kill-armed .jv-dock-ring{background:color-mix(in srgb,var(--danger) 55%,transparent)!important;border-color:var(--danger)!important}
@media (prefers-reduced-motion:no-preference){.jv-kill-armed .jv-dock-ring{animation:jv-kill-pulse 1.6s ease-in-out infinite}}
.jv-kill-armed{color:#fff!important}
.jv-kill-stale small{color:var(--warn)!important}
.jv-kill[aria-busy=true]{cursor:progress;opacity:.85}
@keyframes jv-kill-pulse{50%{box-shadow:0 0 0 6px color-mix(in srgb,var(--danger) 24%,transparent)}}

/* the pause button stops every ambient loop; state changes still show */
.jv-still .jv-dock-ring::before,.jv-still .jv-pulse-on,.jv-still .jv-dot,.jv-still .jv-step-run .jv-step-icon{animation-play-state:paused!important}

/* ---- drawers, scrims, dialogs ---- */
.jv-scrim{position:fixed;inset:0;background:rgba(1,6,12,.66);display:flex;justify-content:flex-end;z-index:10}
@media (prefers-reduced-motion:no-preference){.jv-scrim{animation:jv-fade .2s ease-out}.jv-drawer{animation:jv-slide .28s var(--ease)}}
.jv-drawer{width:min(400px,100%);height:100%;overflow-y:auto;display:flex;flex-direction:column;gap:18px;padding:22px 24px;background:#090a1c;border-left:1px solid var(--faint);box-shadow:-24px 0 48px -12px rgba(0,0,0,.7)}
.jv-drawer-head{display:flex;justify-content:space-between;align-items:center;padding-bottom:14px;border-bottom:1px solid var(--hair)}
.jv-drawer h2{font-size:15px}
.jv-drawer label,.jv-drawer fieldset{display:flex;flex-direction:column;gap:8px;margin:0;padding:0;border:0;font-size:14px;color:var(--muted)}
.jv-drawer legend{margin-bottom:8px;font:600 12px/1 var(--label);letter-spacing:.22em;text-transform:uppercase;color:var(--ink)}
.jv-drawer output{float:right;color:var(--ink);font-family:var(--mono);font-size:12.5px}
.jv-drawer select,.jv-drawer label>input:not([type]){height:40px;padding:0 10px;border:1px solid var(--faint);background:#12142f;color:var(--ink);font-size:14.5px}
.jv-drawer select:hover,.jv-drawer label>input:not([type]):hover{border-color:var(--acc)}
.jv-drawer input[type=range]{height:26px}
.jv-check{flex-direction:row!important;align-items:center;gap:12px!important;min-height:40px;color:var(--ink)!important}
.jv-check input{width:18px;height:18px}
.jv-swatches{display:flex;gap:10px;flex-wrap:wrap}
.jv-swatches button{width:34px;height:34px;border-radius:50%;border:1px solid var(--faint);background:var(--sw);cursor:pointer;outline-offset:3px}
.jv-swatches button.on{box-shadow:0 0 0 2px var(--bg),0 0 0 3px var(--ink)}
.jv-reset{height:40px;border:1px solid var(--faint);background:transparent;color:var(--muted);cursor:pointer;font:inherit;font-size:13.5px;transition:color .16s,border-color .16s}
.jv-reset:hover{color:var(--ink);border-color:var(--acc)}
.jv-go{border-color:var(--acc)!important;color:var(--ink)!important;background:color-mix(in srgb,var(--acc) 16%,transparent)!important}
.jv-go:disabled{opacity:.4;cursor:default}
.jv-brain-box{gap:10px!important;padding:14px!important;border:1px solid var(--faint)!important}
.jv-brain-box legend{padding:0 4px}
.jv-row-btns{display:flex;flex-wrap:wrap;gap:8px}
.jv-row-btns .jv-reset{flex:1 1 110px;display:inline-flex;align-items:center;justify-content:center;gap:6px;height:36px;font-size:12.5px}
.jv-keys-list,.jv-task-map{display:flex;flex-direction:column;gap:8px;max-height:280px;overflow-y:auto;padding-right:4px;scrollbar-width:thin}
.jv-key-row,.jv-tmap-card{display:flex;flex-direction:column;gap:5px;padding:9px;border:1px solid var(--faint);font-size:12.5px}
.jv-key-top,.jv-tmap-head{display:flex;justify-content:space-between;align-items:center;gap:6px}
.jv-key-top span{display:flex;align-items:center;gap:6px}
.jv-key-top b,.jv-tmap-head b{color:var(--ink);font-weight:600}
.jv-key-top em,.jv-tmap-head em{font:600 10.5px/1 var(--label);font-style:normal;letter-spacing:.12em;padding:2px 5px;border:1px solid var(--acc);color:var(--acc);text-transform:uppercase;white-space:nowrap}
.jv-key-top small{color:var(--muted)}
.jv-key-top a{color:var(--acc);font-size:12px;text-decoration:none;text-underline-offset:3px}
.jv-key-top a:hover{text-decoration:underline}
.jv-kdot{width:6px;height:6px;background:var(--muted);rotate:45deg;display:inline-block}
.jv-kdot.ok{background:var(--ok)}
.jv-kdot.bad{background:var(--danger)}
.jv-key-in{display:flex;gap:6px}
.jv-key-in input{flex:1;min-width:0;height:32px;padding:0 8px;border:1px solid var(--faint);background:#12142f;color:var(--ink);font-size:12.5px}
.jv-key-err{color:#ff9a9a;font-size:12px;overflow-wrap:anywhere}
.jv-tmap-goal{color:var(--muted);font-size:11px}
.jv-tmap-tiers{display:flex;flex-direction:column;gap:3px;margin-top:2px}
.jv-tmap-row{display:grid;grid-template-columns:52px 1fr auto;align-items:center;gap:6px}
.jv-tmap-tier{color:var(--acc);font:600 10.5px/1 var(--label);letter-spacing:.12em;text-transform:uppercase}
.jv-tmap-row code{font:11px var(--mono);color:var(--ink);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-tmap-row small{color:var(--muted);font-size:11px;white-space:nowrap}
.jv-pair code{user-select:all;word-break:break-all;color:var(--acc);font-family:var(--mono)}
.jv-actions{width:min(540px,100%)}
.jv-actions ol{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.jv-actions li{display:flex;flex-direction:column;gap:4px;padding:12px 0;border-bottom:1px solid var(--hair);font-size:13px;line-height:1.45;color:var(--muted);overflow-wrap:anywhere}
.jv-actions li div{display:flex;justify-content:space-between;gap:8px}
.jv-actions b{font:600 14px/1.3 var(--label);letter-spacing:.06em;color:var(--ink)}
.jv-actions time{font-size:11.5px}
.jv-actions code{font:12px/1.45 var(--mono);color:var(--ink)}

/* the month dialog */
.jv-tour-scrim{justify-content:center;align-items:center;z-index:20;background:rgba(1,6,12,.74)}
.jv-support{width:min(760px,calc(100% - 32px));max-height:calc(100% - 32px);overflow-y:auto;gap:12px;padding:22px 26px;color:var(--ink);text-align:center;background:#090a1c}
.jv-support-top{display:flex;justify-content:flex-end}
.jv-support-foot{margin:4px 0 0;font-size:12.5px;color:var(--muted)}
.jv-support-foot a{color:var(--acc)}
.jv-later{background:none;border:none;color:var(--muted);text-decoration:underline;text-underline-offset:3px;cursor:pointer;font:inherit}
.jv-later:hover{color:var(--ink)}
.jv-wrapped{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.jv-wrapped div{padding:14px;border:1px solid var(--faint)}
@media (prefers-reduced-motion:no-preference){.jv-wrapped div{animation:jv-in .5s var(--ease) both}.jv-wrapped div:nth-child(2){animation-delay:.15s}.jv-wrapped div:nth-child(3){animation-delay:.3s}}
.jv-wrapped big{display:block;font:700 40px/1.05 var(--label);font-variant-numeric:tabular-nums;color:var(--acc);text-shadow:var(--glow)}
.jv-wrapped small{color:var(--muted);font-size:12.5px}
.jv-support .jv-punch{margin:8px 0 2px;font:700 26px/1.2 var(--label);letter-spacing:.06em;text-transform:uppercase;color:var(--ink)}
.jv-cuppa{display:inline-block;min-width:3.4em;color:var(--acc)}

/* the guided tour (EdithTour) */
.jv-tour{width:min(560px,calc(100% - 32px));max-height:calc(100% - 48px);overflow-y:auto;gap:12px;padding:24px 28px;font-size:15px;line-height:1.55;color:var(--ink);background:#090a1c}
.jv-tour h2{margin:0;font:700 18px/1.2 var(--label);letter-spacing:.2em;text-transform:uppercase;color:var(--ink)}
.jv-tour p,.jv-tour ul{margin:0;color:var(--muted)}
.jv-tour ul{padding-left:20px;display:flex;flex-direction:column;gap:6px}
.jv-tour b{color:var(--ink)}
.jv-tour kbd{padding:1px 6px;border:1px solid var(--faint);font:12px var(--mono)}
.jv-tour-dots{display:flex;gap:6px}
.jv-tour-dots span{width:22px;height:3px;background:var(--faint)}
.jv-tour-dots .done{background:color-mix(in srgb,var(--acc) 50%,transparent)}
.jv-tour-dots .on{background:var(--acc)}
.jv-tour-count{color:var(--muted);font:12px var(--mono)}
.jv-tour-foot{display:flex;gap:10px;margin-top:8px}
.jv-tour-foot span{flex:1}
.jv-tour .jv-reset{padding:0 18px}
.jv-skills{margin:0;display:flex;flex-direction:column;gap:8px}
.jv-skills div{display:grid;grid-template-columns:130px 1fr;gap:12px}
.jv-skills dt{color:var(--acc);font:600 13px/1.5 var(--label);letter-spacing:.12em;text-transform:uppercase}
.jv-skills dd{margin:0;color:var(--muted);font-size:14px;line-height:1.45}
.jv-skills small{display:block;color:var(--ink);font-size:13px}
.jv-voice{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.jv-voice li{display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--faint)}
.jv-voice li.next{border-color:color-mix(in srgb,var(--acc) 55%,transparent)}
.jv-voice li.rec{border-color:var(--acc)}
.jv-voice li.ok .jv-icon{color:var(--ok)}
.jv-voice-line{flex:1;min-width:0;color:var(--ink)}
.jv-voice-rec{width:100%;color:var(--acc)}
@media (prefers-reduced-motion:no-preference){.jv-voice-rec{animation:jv-blink 1s infinite}}
.jv-voice-actions{display:flex;gap:10px}
.jv-voice-status{min-height:1.5em;color:var(--ink)!important}

/* ---- vision mode ---- */
.jv-vision-full{background:transparent}
.jv-vision-full .jv-stage{pointer-events:none}
.jv-vision-full .jv-stage>*{pointer-events:auto}
.jv-vision-full .jv-reactor,.jv-vision-full .jv-col,.jv-vision-full .jv-cc,.jv-vision-full .jv-sub,.jv-vision-full .jv-hours{visibility:hidden}
.jv-vision-full .jv-center{justify-content:flex-end;padding-bottom:6px}
.jv-vision-full .jv-status{background:rgba(0,0,0,.6);padding:8px 14px}
.jv-vision-mini>:not(.jv-vis){display:none!important}
.jv-captions{position:fixed;left:50%;bottom:170px;translate:-50% 0;z-index:2;width:min(760px,86vw);display:flex;flex-direction:column;gap:6px;align-items:center;pointer-events:none;text-align:center}
.jv-cap{margin:0;padding:8px 14px;background:rgba(0,0,0,.66);color:#fff;font-size:17px;line-height:1.4;max-height:5.6em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical}
.jv-cap-user{font-size:14px;color:rgba(255,255,255,.78)}

@keyframes jv-spin{to{rotate:360deg}}
@keyframes jv-blink{50%{opacity:.35}}
@keyframes jv-fade{from{opacity:0}}
@keyframes jv-slide{from{translate:24px 0;opacity:0}}

/* ---- smaller screens ---- */
@media (max-width:1679px){
  .jv-stage{grid-template-columns:minmax(230px,250px) minmax(0,1fr) minmax(280px,300px);gap:18px;padding:4px 20px 0}
  .jv-reactor{--d:min(44vh,25vw,400px)}
  .jv-arc-l li,.jv-arc-r li{--r:calc(var(--d) * .57)}
  .jv-center:has(.jv-learn-form) .jv-reactor{--d:min(36vh,25vw,400px)}
  .jv-diag{grid-template-columns:38px 44px 66px;gap:8px;padding:4px 8px}
  .jv-mode{min-width:120px;padding:0 12px}
  .jv-gauges .jv-ring{--size:66px}
  .jv-clock-text b{font-size:21px}
  .jv-gauge-xl .jv-ring{--size:100px}
}
@media (max-width:1439px){.jv-hours{display:none}}
@media (max-width:1199px){
  .jv{overflow-y:auto;display:block}
  .jv-top{grid-template-columns:1fr auto}
  .jv-brainchip{grid-column:2}
  .jv-stage{display:flex;flex-direction:column;gap:14px;padding:4px 16px 0}
  .jv-center{order:1}
  .jv-col-r{order:2;overflow:visible}
  .jv-col-l{order:3}
  .jv-reactor{--d:min(64vw,44vh)}
  .jv-arc{position:static;display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:10px}
  .jv-arc li{position:static;translate:none}
  .jv-arc-l{display:none}
  .jv-reactor{margin-bottom:64px}
  .jv-arc-r{position:absolute;top:calc(100% + 14px);left:50%;translate:-50% 0;width:max-content;max-width:94vw;flex-wrap:nowrap;margin:0}
  .jv-mode{min-width:0}
  .jv-stage{padding-bottom:20px}
  .jv-col-l .jv-log{margin-top:0}
  .jv-col-l .jv-log.jv-tall{height:60vh}
  .jv-cc-edith{font-size:18px;line-height:25px}
  .jv-dock{position:sticky;bottom:0;background:linear-gradient(transparent,var(--bg) 30%);gap:6px;padding:14px 8px 10px;flex-wrap:wrap}
  .jv-dock-btn{width:70px}
  .jv-dock-btn.jv-kill{width:84px}
}
@media (max-width:560px){
  .jv-top{padding:14px 14px 8px;gap:10px}
  .jv-brand{font-size:19px;letter-spacing:.3em}
  .jv-sep{display:none}
  .jv-sub{flex-wrap:wrap;row-gap:5px}
  .jv-brainchip{display:none}
  .jv-kbd{display:none}
    .jv-mode{height:34px;padding:0 10px;gap:6px;font-size:12px;letter-spacing:.12em}
  .jv-mode small{display:none}
  .jv-dock{gap:0;padding:12px 4px 8px;flex-wrap:nowrap}
  .jv-dock-btn{width:58px}
  .jv-dock-btn .jv-dock-ring{width:44px;height:44px;margin-left:-22px}
  .jv-dock-btn>svg{margin-top:11px;width:20px;height:20px}
  .jv-dock-btn small{margin-top:16px;font-size:9.5px;letter-spacing:.06em}
  .jv-dock-btn.jv-kill{width:70px}
  .jv-dock-btn.jv-kill .jv-dock-ring{width:56px;height:56px;margin-left:-28px;top:-6px}
  .jv-dock-btn.jv-kill>svg{margin-top:9px}
  .jv-dock-btn.jv-kill small{margin-top:18px}
  .jv-wrapped{grid-template-columns:1fr}
}
`;
