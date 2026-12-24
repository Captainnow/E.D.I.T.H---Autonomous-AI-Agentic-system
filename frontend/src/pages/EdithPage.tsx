import { useCallback, useEffect, useRef, useState } from 'react';
import type React from 'react';
import { useNavigate } from 'react-router';
import { ChevronDown, Crosshair, Eye, GraduationCap, Hand, History, Mic, MicOff, OctagonX, RefreshCw, Send, Settings2, Square, Trash2, X } from 'lucide-react';
import { authHeaders, synthesizeSpeech, transcribeAudio } from '../lib/api';
import { checkLink, clearHistory, fetchHistory, hub, isSynced, listenOnce, loadLink, logTurn, onPhone, saveLink, speakNative, stopNative, type PhoneLink } from '../lib/phone';
import { fetchBrainStatus, probeBrainProviders, saveBrainKey, setBrainConfig, type BrainRaceMode, type BrainStatus } from '../lib/brain';
import { drawSphere, fire, makeMesh } from '../lib/neuralSphere';
import { isPastEcho, tooShortToJudge } from '../lib/echo';
import { monthStats } from '../lib/supportStats';
import { useSupporter } from '../lib/early';
import { checkKey, saveKey } from '../lib/license';
import { NeuralOrb } from '../lib/neuralOrb';
import { Earcons, cueForDesktop, modeForDesktop, type Cue, type Mode } from '../lib/earcons';
import { LensOrb, type LensPhase } from '../lib/lensOrb';
import { EdithTour, VOICE } from '../components/EdithTour';
import { IN_APP, VisionMode, visionFrame } from '../components/VisionMode';
import { OrbParams, demoFrame, resolveOrbState, splitStatusFrames, type Effort, type OrbEvent, type OrbState } from '../lib/orbStates';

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
  sounds: boolean; // interface cues: listening, working, task done, waiting for your yes
  soundVolume: number; // 0..1
};

const DEFAULTS: Settings = {
  accent: 'optic',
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
  sounds: true,
  soundVolume: 0.5,
};

const LOCAL_MODEL = 'qwen3.5:2b';
const ONSET_MS = 120;
const MAX_UTTERANCE_MS = 20000;
const IDLE_RECORDER_RESET_MS = 12000;
const HISTORY_LIMIT = 12;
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
    if (saved.edith !== 3) Object.assign(saved, { edith: 3, engine: 'edith', accent: 'optic', orb: 'lens' });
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
      ? 'Reply in one to three short spoken sentences.'
      : 'Reply thoroughly but conversationally, in short spoken sentences.';
  const language =
    s.lang === 'hi-IN'
      ? 'Reply in simple spoken Hindi written in Devanagari script (keep English tech words in Latin letters).'
      : // Hindi in Latin letters ("haan sir") goes to the English voice and comes out mangled.
        'Reply in English. If the user speaks Hindi or Hinglish, reply in simple Hindi written in Devanagari script ' +
        '(keep English tech words in Latin letters). Never write Hindi words in Latin letters: the voice cannot say them.';
  return (
    'Your name is EDITH: a crisp, composed tactical AI partner in the spirit of EDITH and JARVIS, loyal to your creator. ' +
    'You are speaking out loud: keep replies to one or two short sentences unless asked for more. ' +
    'Never call yourself Nemotron, Qwen, Gemma or any model name, and never mention NVIDIA, Google or who trained you. ' +
    'If asked who you are or who made you, say exactly: I am EDITH, an Artificial Intelligence created by your creator. ' +
    // Without this it gave that line to every question about OmniRoute, models or speed.
    'Questions about your setup are not that question: say plainly that you run on free cloud models through OmniRoute, ' +
    'and if asked for something you have no tool for (like testing model speeds), say so in one sentence. ' +
    'Speech-to-text can mishear; if a request looks garbled, briefly ask the user to repeat it. ' +
    `${language} ${length} Never use markdown, lists, code blocks or emoji. ` +
    (s.callMe ? `Address the user as "${s.callMe}" occasionally. ` : '') +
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
async function edithSpeech(text: string, signal?: AbortSignal): Promise<Blob> {
  const r = await fetch(hub() + '/v1/edith/speak', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ text: text.slice(0, 1500) }),
    signal,
  });
  if (!r.ok) throw new Error(`voice ${r.status}`);
  return r.blob();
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
  const navigate = useNavigate();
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
  const sourceRef = useRef<AudioBufferSourceNode | null>(null);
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
  const saveLive = (patch: { voice_interrupt?: boolean; awake_min?: number }) => {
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
  const netErrRef = useRef(0); // consecutive "network" errors from the recognizer
  const bargeRef = useRef<() => void>(() => {}); // stop speaking + listen (set below)
  const [awakeUntil, setAwakeUntil] = useState(0);
  const [heardLive, setHeardLive] = useState('');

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
    const id = setInterval(() => {
      fetch(hub() + '/v1/edith/presence', { headers: authHeaders() })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          const next = String(d?.state ?? 'idle');
          const c = cueForDesktop(prev, next);
          if (c) cueRef.current(c);
          deskModeRef.current = modeForDesktop(next);
          prev = next;
        })
        .catch(() => {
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
      const to = ring.pos - ring.rate * (settingsRef.current.pauseMs / 1000 - 0.3);
      void isOwnerVoice(ring, from, to).then((ok) =>
        ok ? heardRef.current(said) : setLog((l) => [...l, { role: 'system', text: `Ignored “${said}” (not your voice).` }]),
      );
    };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onresult = (e: any) => {
      const ring = pcmRef.current;
      // results arrive ~1 s after you start talking: start the clip that much earlier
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
      timer = window.setTimeout(commit, settingsRef.current.pauseMs);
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
  const playKokoro = useCallback(async (blob: Blob, runId: number) => {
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
            else if (ev.type === 'error') orbBeat('errorAt');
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
          if (d?.look === 'humanoid' || d?.look === 'orb') setLookState(d.look);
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
    return () => clearInterval(id);
  }, [announce, say]);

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
        else {
          shutdown();
          navigate('/');
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [actions, navigate, onCore, showSettings, shutdown]);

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
    // The v3 neural orb needs WebGL2; without it (or if chosen in Settings) the classic web is drawn.
    const orb = settingsRef.current.orb === 'neural' ? NeuralOrb.create(canvas) : null;
    const lens = !orb && settingsRef.current.orb === 'lens' ? new LensOrb() : null;
    const g = orb ? null : canvas.getContext('2d');
    const buf = new Float32Array(1024);
    const mesh = orb || lens ? null : makeMesh();
    const orbParams = new OrbParams();
    const orbDemo = new URLSearchParams(window.location.search).has('orbdemo'); // tour of every state
    let orbState: OrbState = 'idle';
    let orbSince = 0;
    let lastT = 0;
    let lastPhase = '';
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
      const target = p === 'speaking' ? speakingLevel : p === 'listening' ? micLevel * 6 : 0;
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

      if (orb && !orb.contextLost && lookRef.current !== 'humanoid') {
        const o = orbRef.current;
        const tour = orbDemo ? demoFrame(t / 1000) : null;
        const state = tour?.state ?? resolveOrbState({ phase: p, effort: o.effort, tools: o.tools, wakeAt: o.wakeAt, doneAt: o.doneAt, errorAt: o.errorAt, now: t });
        if (state !== orbState) {
          orbState = state;
          orbSince = t;
        }
        const dt = lastT ? (t - lastT) / 1000 : 0;
        lastT = t;
        orb.render({
          t: t / 1000,
          dt,
          params: orbParams.step(state, dt),
          stateAge: (t - orbSince) / 1000,
          amp: tour ? tour.amp : p === 'speaking' ? lvl : 0,
          listen: tour ? tour.listen : p === 'listening' ? lvl : 0,
          sinceWake: tour ? tour.sinceWake : (t - o.wakeAt) / 1000,
          sinceDone: tour ? tour.sinceDone : (t - o.doneAt) / 1000,
          accent: ACCENTS[settingsRef.current.accent].c,
        });
        return;
      }
      if (lens && g) {
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        if (lookRef.current !== 'humanoid') lens.draw(g, size, t, p as LensPhase, lvl, ACCENTS[settingsRef.current.accent].c);
        return;
      }
      if (!g || !mesh) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, size, size);
      const c = size / 2;
      const col = ACCENTS[settingsRef.current.accent].c;

      // EDITH's mind: synapses fire on each change of state, with the voice, and nonstop while thinking
      if (p !== lastPhase) {
        fire(mesh, p === 'thinking' ? 14 : p === 'idle' ? 2 : 8, 6);
        lastPhase = p;
      }
      const rate = p === 'thinking' ? 0.45 : p === 'idle' ? 0.012 : 0.03 + lvl * 0.9;
      if (Math.random() < rate) fire(mesh, 1 + Math.floor(lvl * 3), 4);
      drawSphere(g, mesh, c, size * 0.26, t, lvl, col);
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
      orb?.dispose();
    };
  }, [finishUtterance, startRecorder, stopRecorder, settings.orb]);

  // ------------------------------------------------------------------- view
  const accent = ACCENTS[settings.accent].c;
  const listening = (!!streamRef.current || phoneEarsRef.current) && phase !== 'idle';
  const statusText = {
    idle: 'Standby',
    listening:
      now.getTime() < awakeUntil
        ? `Listening · ${Math.max(0, Math.ceil((awakeUntil - now.getTime()) / 1000))}s`
        : now.getTime() < convoUntil
          ? 'Awake · just talk'
          : 'Say “Hey Edith”',
    thinking: 'Processing',
    speaking: 'Speaking',
  }[phase];

  return (
    <div
      className={`jv jv-${phase} jv-look-${look} ${vision && visionFloat === 'none' ? 'jv-vision-full' : ''} ${vision && visionFloat === 'app' ? 'jv-vision-mini' : ''}`}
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
      {vision && visionFloat === 'none' && (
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
      {look === 'humanoid' && (
        <div className="jv-humanoid" aria-hidden>
          <iframe ref={humanoidRef} src={`${humanoidOrigin}/sentinel/index.html`} title="EDITH humanoid" tabIndex={-1}
            // its own opaque origin: code it loads from the CDN can never call EDITH's API
            sandbox="allow-scripts" />
        </div>
      )}
      <style>{CSS}</style>
      <div className="jv-grid" aria-hidden />
      {/* Credit on every launch and in every screen recording */}
      <div className="jv-splash" aria-hidden>
        <div className="jv-brand">E·D·I·T·H</div>
        <div className="jv-sub">Designed by {CREATOR}</div>
      </div>

      <header className="jv-top">
        <div>
          <div className="jv-brand">E·D·I·T·H</div>
          <div className="jv-sub">
            {link === 'pc' ? 'Neural interface · online' : link === 'synced' ? 'Phone · linked to PC' : 'Phone · standalone'}
          </div>
          <div className="jv-credit">Designed by {CREATOR}</div>
        </div>
        <div className="jv-top-right">
          <button
            type="button"
            className={`jv-int ${phase === 'thinking' || phase === 'speaking' || taskOn ? 'jv-int-live' : ''}`}
            onClick={interruptTask}
            aria-label="Interrupt: stop talking and the current task"
            title="Tap to interrupt (Ctrl+Alt+I): EDITH stops talking and stops the task she is on, and keeps listening. Stop all stops everything."
          >
            <Hand size={16} aria-hidden />
            <span>Interrupt</span>
          </button>
          <button
            type="button"
            className={`jv-kill ${taskOn || pilot ? 'jv-kill-armed' : ''} ${killReady ? '' : 'jv-kill-stale'}`}
            onClick={killAll}
            aria-busy={killing}
            aria-label="Stop everything (kill switch)"
            title={
              killReady
                ? 'Kill switch: stop every task, Pilot and skill now (Ctrl+Alt+K). Esc twice does the same.'
                : 'EDITH’s server is running older code without the kill switch: run “Restart EDITH Clean”. Until then, Esc twice stops a task.'
            }
          >
            <OctagonX size={16} aria-hidden />
            <span>{killing ? 'Stopping…' : killReady ? 'Stop all' : 'Restart needed'}</span>
          </button>
          <div className="jv-clock" aria-label="Current time">
            <span>{now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
            <small>{now.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })}</small>
          </div>
          <button
            className={`jv-icon jv-top-vision ${vision ? 'jv-icon-on' : ''}`}
            onClick={() => setVision((v) => !v)}
            aria-label={vision ? 'Exit vision mode' : 'Vision mode'}
            aria-pressed={vision}
            title="Vision mode: show EDITH anything through your webcam"
          >
            <Eye size={18} />
          </button>
          <button className="jv-icon" onClick={openActions} aria-label="Activity log" title="Everything EDITH did">
            <History size={18} />
          </button>
          <button className="jv-icon" onClick={() => setShowSettings(true)} aria-label="Settings">
            <Settings2 size={18} />
          </button>
          <button
            className="jv-icon"
            onClick={() => {
              shutdown();
              navigate('/');
            }}
            aria-label="Exit voice mode (Esc)"
          >
            <X size={18} />
          </button>
        </div>
      </header>

      <main className="jv-stage">
        <aside className={`jv-panel jv-log ${folded.log ? 'jv-folded' : ''}`} aria-label="Transcript">
          <div className="jv-log-head">
            <button className="jv-fold" onClick={() => fold('log')} aria-expanded={!folded.log}>
              <h2>Transcript</h2>
              {folded.log && <span className="jv-sum">{[...log].reverse().find((l) => l.role !== 'system' && l.text)?.text ?? 'No messages yet'}</span>}
              <ChevronDown className="jv-chev" size={16} aria-hidden />
            </button>
            {!folded.log && log.some((l) => l.role !== 'system') && (
              <div className="jv-log-acts">
                {log.filter((l) => l.role !== 'system').length > 12 && (
                  <button
                    className="jv-mini-btn"
                    title="Keep only the last 10 messages"
                    onClick={() => void doClearChat(10)}
                  >
                    Trim
                  </button>
                )}
                <button
                  className="jv-mini-btn"
                  title="Clear chat and archive transcript"
                  aria-label="Clear chat"
                  onClick={() => void doClearChat(0)}
                >
                  <Trash2 size={12} aria-hidden />
                  Clear
                </button>
              </div>
            )}
          </div>
          <div className="jv-body" inert={folded.log}>
          <div ref={logRef} className="jv-log-body" aria-live="polite">
            {!log.some((l) => l.role !== 'system') && <p className="jv-hint">Press Space or tap the core, then speak. You can also type below.</p>}
            {log.map((l, i) => (l.role !== 'system' || l.text.endsWith('(not your voice).') || l.text.startsWith('Cleared ') || l.text.startsWith('Chat cleared') || l.text.startsWith('Trimmed ')) && (
              <p key={i} className={`jv-line jv-${l.role}`}>
                <b>{l.role === 'user' ? 'You' : l.role === 'edith' ? 'EDITH' : 'System'}</b>
                {l.text || <span className="jv-dots" aria-label="thinking">···</span>}
              </p>
            ))}
          </div>
          </div>
        </aside>

        <div className="jv-core-wrap">
          <button className="jv-core" onClick={onCore} aria-label={phase === 'idle' ? 'Start listening' : phase === 'listening' ? 'Stop listening' : 'Interrupt'}>
            <svg viewBox="0 0 400 400" className="jv-rings" aria-hidden>
              <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="9" strokeDasharray="1.4 5.3" opacity=".55" /></g>
              <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="16" strokeDasharray="2.5 98" /></g>
              <g className="r2"><circle cx="200" cy="200" r="172" strokeWidth="2.5" strokeDasharray="290 70" /></g>
              <g className="r3"><circle cx="200" cy="200" r="156" strokeWidth="7" strokeDasharray="38 13" opacity=".3" /></g>
              <g className="r4"><circle cx="200" cy="200" r="140" strokeWidth="1.5" strokeDasharray="210 230" /></g>
              <g className="r5"><circle cx="200" cy="200" r="124" strokeWidth="3" strokeDasharray="60 120" opacity=".8" /></g>
              <circle cx="200" cy="200" r="112" strokeWidth="1" opacity=".5" />
              <g className="jv-spin"><circle cx="200" cy="200" r="132" strokeWidth="4" strokeDasharray="90 740" /></g>
            </svg>
            {/* remounted when the orb style changes: a canvas keeps its first context type */}
            <canvas key={settings.orb} ref={canvasRef} className="jv-canvas" />
          </button>
          <div className="jv-status" role="status">
            <span className="jv-dot" />
            {statusText}
          </div>
          <div className="jv-mode-pills">
            <button className={`jv-vis-pill ${vision ? 'jv-on' : ''}`} onClick={() => setVision((v) => !v)} aria-pressed={vision}>
              <Eye size={16} aria-hidden /> {vision ? 'Exit vision' : 'Vision mode'}
            </button>
            {!onPhone() && !learn.on && (
              <button
                className={`jv-vis-pill ${pilot ? 'jv-on' : ''}`}
                onClick={togglePilot}
                aria-pressed={!!pilot}
                title="Pilot mode: tell EDITH what to do and it drives your mouse and keyboard. Esc twice stops it."
              >
                <Crosshair size={16} aria-hidden /> {pilot ? `Pilot · ${pilot.slice(0, 28)}` : 'Pilot mode'}
              </button>
            )}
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
              ) : (
                <button
                  type="button"
                  className="jv-vis-pill"
                  onClick={() => setLearnAsk(true)}
                  title="Learning mode: teach EDITH an app's controls (search bar, play, next…) and the tasks built from them."
                >
                  <GraduationCap size={16} aria-hidden /> Learn mode
                </button>
              ))}
          </div>
          <p className="jv-live" aria-live="polite">{heardLive && `“${heardLive}”`}</p>
        </div>

        <div className="jv-right">
        <aside className={`jv-panel jv-sys ${folded.sys ? 'jv-folded' : ''}`} aria-label="System status">
          <button className="jv-fold" onClick={() => fold('sys')} aria-expanded={!folded.sys}>
            <h2>System</h2>
            {folded.sys && stats && (
              <span className="jv-sum jv-sum-meters">
                <Meter mini label="CPU" pct={stats.cpu} />
                <Meter mini label="RAM" pct={(100 * stats.ram_used) / stats.ram_total} />
                {stats.gpu && <Meter mini label="GPU" pct={stats.gpu.util} />}
              </span>
            )}
            <ChevronDown className="jv-chev" size={16} aria-hidden />
          </button>
          <div className="jv-body" inert={folded.sys}>
          <div>
          {stats && (
            <div className="jv-meters">
              <Meter label="CPU" pct={stats.cpu} value={`${Math.round(stats.cpu)}%`} spark={cpuHist} />
              <Meter label="RAM" pct={(100 * stats.ram_used) / stats.ram_total} value={`${stats.ram_used} / ${stats.ram_total} GB`} />
              {stats.gpu && <Meter label="GPU" pct={stats.gpu.util} value={`${Math.round(stats.gpu.util)}%`} />}
              {stats.gpu && <Meter label="VRAM" pct={(100 * stats.gpu.vram_used) / stats.gpu.vram_total} value={`${stats.gpu.vram_used} / ${stats.gpu.vram_total} GB`} />}
            </div>
          )}
          {stats?.health && (
            <div className="jv-health">
              <Ring pct={stats.health.score} label="health" />
              <div className="jv-meters">
                {stats.health.items.map((i) => (
                  <div key={i.name} title={i.detail}><Meter label={i.name} pct={i.score} value={`${i.score}%`} warn="low" /></div>
                ))}
              </div>
            </div>
          )}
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
                    : 'Auto · warming…'}
            </dd>
            {stats?.gpu && <><dt>Graphics</dt><dd>{stats.gpu.name}</dd></>}
            <dt>Speed</dt>
            <dd>{!stats ? 'connecting…' : stats.reply_ms ? `${(stats.reply_ms / 1000).toFixed(1)} s to first word` : 'no reply yet'}</dd>
            <dt>Ears</dt>
            <dd>{settings.ears === 'browser' ? `Browser · ${settings.lang}` : 'Whisper · local'}</dd>
            <dt>Voice</dt>
            <dd>{settings.engine === 'edith' ? 'EDITH' : settings.engine === 'browser' ? pickBrowserVoice(settings.browserVoice)?.name.replace(/^Microsoft /, '') || 'Browser' : `Kokoro · ${settings.kokoroVoice}`}</dd>
            <dt>Focus</dt>
            <dd title={focusOn ? 'Commands go to this window until you open something else or say “I’m done with this tab”' : undefined}>{focusOn || 'none'}</dd>
            <dt>Uptime</dt>
            <dd>{stats ? uptime(stats.uptime_s) : 'connecting…'}</dd>
          </dl>
          </div>
          </div>
        </aside>

        <aside className={`jv-panel jv-now ${folded.now ? 'jv-folded' : ''}`} aria-label="What EDITH is doing" aria-live="polite">
          <button className="jv-fold" onClick={() => fold('now')} aria-expanded={!folded.now}>
            <h2>Now</h2>
            <span className="jv-sum"><span className={`jv-pulse jv-pulse-${phase}`} />{statusText}</span>
            <ChevronDown className="jv-chev" size={16} aria-hidden />
          </button>
          <div className="jv-body" inert={folded.now}>
          <div>
            {stats?.activity && <p className="jv-activity">{stats.activity}</p>}
            <ol className="jv-feed">
              {(stats?.actions ?? []).map((a) => (
                <li key={a.ts}>
                  <b>{a.tool.replace(/_/g, ' ')}</b>
                  <time>{ago(a.ts)}</time>
                  <span title={a.result}>{a.result.replace(/^UNTRUSTED DATA from ([^:]+):.*/s, '$1')}</span>
                </li>
              ))}
              {!stats?.actions?.length && <li className="jv-hint">Nothing yet. Ask me to do something.</li>}
            </ol>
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
                    <span aria-label={c.ok ? 'passed' : 'failed'}>{c.ok ? '✓' : '✗'}</span>{c.name}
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
        </div>
      </main>

      <form className="jv-bar" onSubmit={sendTyped}>
        <button type="button" className={`jv-mic ${listening ? 'on' : ''}`} onClick={onCore} aria-label={listening ? 'Stop listening' : 'Start listening'}>
          {phase === 'speaking' || phase === 'thinking' ? <Square size={18} /> : listening ? <Mic size={20} /> : <MicOff size={20} />}
        </button>
        <label className="sr-only" htmlFor="jv-input">Message EDITH</label>
        <input id="jv-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Type a command…" autoComplete="off" />
        <button type="submit" className="jv-icon" aria-label="Send" disabled={!draft.trim()}>
          <Send size={18} />
        </button>
      </form>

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
              <small>{month.done ? 'EDITH // YOUR MONTH, WRAPPED' : 'EDITH // HELLO, HUMAN'}</small>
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
              Look
              <select value={look} onChange={(e) => setLook(e.target.value as Look)}>
                <option value="orb">Orb</option>
                <option value="humanoid">Humanoid (Sentinel hologram, full screen)</option>
              </select>
            </label>

            <label>
              Core
              <select value={settings.orb} onChange={(e) => update({ orb: e.target.value as Settings['orb'] })}>
                <option value="lens">Lens (optical reticle, reacts to every state)</option>
                <option value="neural">Neural orb (particle cloud in your theme colour)</option>
                <option value="classic">Classic web (lighter, no WebGL)</option>
              </select>
            </label>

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
              Pause before EDITH answers <output>{(settings.pauseMs / 1000).toFixed(1)} s</output>
              <input type="range" min="800" max="3000" step="100" value={settings.pauseMs} onChange={(e) => update({ pauseMs: Number(e.target.value) })} />
            </label>

            <label className="jv-check">
              <input type="checkbox" checked={voiceInterrupt} onChange={(e) => saveLive({ voice_interrupt: e.target.checked })} />
              Interrupt by voice: talking over EDITH stops her. Off: only a tap does (Interrupt, the orb, Ctrl+Alt+I)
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

/** "12s ago", "4m ago" for the Now feed. */
function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
}

/** A circular score gauge, for the system check's overall health. */
function Ring({ pct, label }: { pct: number; label: string }) {
  const c = 2 * Math.PI * 34;
  return (
    <div className={`jv-ring${pct < 60 ? ' jv-hot' : ''}`} role="img" aria-label={`${Math.round(pct)}% ${label}`}>
      <svg viewBox="0 0 80 80" aria-hidden>
        <circle cx="40" cy="40" r="34" className="bg" />
        <circle cx="40" cy="40" r="34" className="fg" strokeDasharray={`${(c * pct) / 100} ${c}`} />
      </svg>
      <b>{Math.round(pct)}<small>%</small></b><span>{label}</span>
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
.jv{--bg:#070203;--panel:rgba(18,4,6,.42);--line:color-mix(in srgb,var(--acc) 28%,transparent);--text:#ffe8e4;--muted:#c49a95;
  position:fixed;inset:0;display:flex;flex-direction:column;overflow:hidden;color:var(--text);
  background:radial-gradient(ellipse at 50% 45%,color-mix(in srgb,var(--acc) 14%,#160405) 0%,var(--bg) 55%,#000 100%);
  font:15px/1.5 "Segoe UI Variable","Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
.jv *{box-sizing:border-box}
.jv-grid{position:absolute;inset:0;pointer-events:none;
  background-image:linear-gradient(color-mix(in srgb,var(--acc) 6%,transparent) 1px,transparent 1px),linear-gradient(90deg,color-mix(in srgb,var(--acc) 6%,transparent) 1px,transparent 1px);
  background-size:56px 56px;mask-image:radial-gradient(ellipse at center,#000 25%,transparent 75%)}
.jv-credit{display:block;margin-top:6px;font:11px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.08em;color:var(--muted);text-decoration:none;opacity:.8}
.jv-credit:hover{color:var(--acc);opacity:1}
.jv-support{width:min(860px,calc(100% - 32px));max-height:calc(100% - 32px);overflow-y:auto;gap:10px;padding:18px 24px;color:var(--text);text-align:center}
.jv-support-top{display:flex;justify-content:space-between;align-items:center;text-align:left}.jv-support-top small{letter-spacing:.18em;color:var(--acc);font:600 11px "Cascadia Mono",Consolas,monospace}


.jv-support h2{margin:4px 0 0;letter-spacing:.14em;text-transform:uppercase;color:var(--acc)}
.jv-support-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:6px}
.jv-support-cards article{display:flex;flex-direction:column;align-items:center;gap:6px;padding:14px;border:1px solid var(--line);border-radius:12px;background:var(--panel)}
.jv-support-cards small{align-self:flex-start;color:var(--acc);font:600 10px "Cascadia Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase}
.jv-support-cards h3{margin:0;font-size:15px}.jv-support-cards p{margin:0;font-size:12px;color:var(--muted)}
.jv-support-cards img{width:120px;height:120px;border-radius:6px}.jv-support-cards code{word-break:break-all;font-size:10px;opacity:.85}
.jv-support-foot{margin:4px 0 0;font-size:11px;color:var(--muted)}
.jv-wrapped{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.jv-wrapped div{border:1px solid var(--line);border-radius:12px;padding:12px;opacity:0;transform:translateY(12px);animation:jv-rise .6s forwards}
.jv-wrapped div:nth-child(2){animation-delay:.3s}.jv-wrapped div:nth-child(3){animation-delay:.6s}
.jv-wrapped big{display:block;font:800 32px/1.1 "Segoe UI",sans-serif;background:linear-gradient(90deg,var(--acc),color-mix(in srgb,var(--acc) 55%,#fff));-webkit-background-clip:text;background-clip:text;color:transparent}.jv-wrapped small{color:var(--muted);font-size:12px}
@keyframes jv-rise{to{opacity:1;transform:none}}
.jv-support .jv-punch{margin:6px 0 2px;font:600 19px/1.4 "Segoe UI",system-ui,sans-serif;letter-spacing:.01em;text-transform:none;color:var(--text)}
.jv-cuppa{display:inline-block;min-width:3.4em;color:color-mix(in srgb,var(--acc) 55%,#fff);animation:jv-rise .3s forwards;opacity:0;transform:translateY(6px)}
.jv-support-foot a{color:color-mix(in srgb,var(--acc) 55%,#fff)}.jv-later{background:none;border:none;color:var(--muted);text-decoration:underline dotted;cursor:pointer;font:inherit}
.jv-support-cards .jv-reset{height:auto;padding:8px 16px;white-space:nowrap;text-decoration:none;font-size:13px;margin-top:auto}
.jv-pair code{user-select:all;word-break:break-all;color:var(--acc)}
.jv-splash{position:fixed;inset:0;z-index:30;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;background:var(--bg);pointer-events:none;animation:jv-splash 2.6s ease forwards}
.jv-splash .jv-brand{font-size:34px}
.jv-splash .jv-url{text-transform:none;letter-spacing:.1em}
@keyframes jv-splash{0%,75%{opacity:1}100%{opacity:0;visibility:hidden}}
@media (prefers-reduced-motion:reduce){.jv-splash{display:none}}
.jv-top{position:relative;display:flex;justify-content:space-between;align-items:center;padding:18px 24px}
.jv-brand{font:600 20px/1 "Cascadia Mono",Consolas,ui-monospace,monospace;letter-spacing:.42em;color:var(--acc);text-shadow:0 0 14px color-mix(in srgb,var(--acc) 60%,transparent)}
.jv-sub{margin-top:6px;font:12px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.2em;text-transform:uppercase;color:var(--muted)}
.jv-top-right{display:flex;align-items:center;gap:10px}
.jv-clock{display:flex;flex-direction:column;align-items:flex-end;margin-right:8px;font-family:"Cascadia Mono",Consolas,monospace}
.jv-clock span{font-size:22px;letter-spacing:.06em}
.jv-clock small{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.15em}
.jv-icon{display:grid;place-items:center;width:44px;height:44px;border:1px solid var(--line);border-radius:10px;background:transparent;color:var(--text);cursor:pointer;transition:background .2s,border-color .2s}
.jv-icon:hover:not(:disabled){background:color-mix(in srgb,var(--acc) 14%,transparent);border-color:var(--acc)}
.jv-icon:disabled{opacity:.4;cursor:default}
.jv button:focus-visible,.jv input:focus-visible,.jv select:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.jv-stage{position:relative;flex:1;min-height:0;display:flex;align-items:center;justify-content:center;padding:0 24px}
.jv-panel{display:flex;flex-direction:column;min-height:0;padding:14px 16px;border:1px solid var(--line);border-radius:14px;background:linear-gradient(160deg,color-mix(in srgb,var(--acc) 7%,transparent),transparent 45%),var(--panel);backdrop-filter:blur(10px) saturate(1.2);box-shadow:0 10px 40px rgba(0,0,0,.45),inset 0 1px 0 color-mix(in srgb,var(--acc) 18%,transparent);position:relative;transition:padding .3s ease,box-shadow .3s ease}
.jv-panel::before,.jv-panel::after{content:"";position:absolute;width:14px;height:14px;border-color:var(--acc);border-style:solid}
.jv-panel::before{top:-1px;left:-1px;border-width:2px 0 0 2px;border-top-left-radius:14px}
.jv-panel::after{bottom:-1px;right:-1px;border-width:0 2px 2px 0;border-bottom-right-radius:14px}
.jv-panel h2{margin:0 0 12px;font:600 12px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.3em;text-transform:uppercase;color:var(--acc)}
.jv-log{position:absolute;top:8px;left:24px;width:min(340px,27vw);max-height:calc(100% - 16px)}
.jv-right{position:absolute;top:8px;right:24px;bottom:8px;width:min(320px,26vw);display:flex;flex-direction:column;gap:12px;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:none;padding-bottom:8px;mask-image:linear-gradient(#000 calc(100% - 24px),transparent)}
.jv-right>.jv-panel{flex:none}
.jv-log-head{display:flex;align-items:center;gap:8px}
.jv-log-head .jv-fold{flex:1;min-width:0}
.jv-log-acts{display:flex;gap:5px;flex:none}
.jv-mini-btn{display:inline-flex;align-items:center;gap:4px;padding:4px 8px;border:1px solid var(--line);border-radius:7px;background:transparent;color:var(--muted);font:600 10px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.08em;text-transform:uppercase;cursor:pointer}
.jv-mini-btn:hover:not(:disabled){color:var(--text);border-color:var(--acc)}
.jv-mini-btn:disabled{opacity:.4;cursor:default}
.jv-brain-box{gap:10px!important;padding:12px!important;border:1px solid var(--line)!important;border-radius:10px;background:rgba(255,255,255,.02)}
.jv-brain-box legend{padding:0 4px;font:600 11px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--acc)}
.jv-row-btns{display:flex;flex-wrap:wrap;gap:8px}
.jv-row-btns .jv-reset{flex:1 1 110px;display:inline-flex;align-items:center;justify-content:center;gap:6px;height:38px;font-size:12px}
.jv-keys-list{display:flex;flex-direction:column;gap:8px;max-height:280px;overflow-y:auto;padding-right:4px;scrollbar-width:thin}
.jv-key-row{display:flex;flex-direction:column;gap:5px;padding:8px;border:1px solid var(--line);border-radius:8px;font-size:12px}
.jv-key-top{display:flex;justify-content:space-between;align-items:center;gap:6px}
.jv-key-top span{display:flex;align-items:center;gap:6px}
.jv-key-top b{color:var(--text);font-weight:600}
.jv-key-top em{font-style:normal;font-size:10px;padding:1px 5px;border:1px solid var(--acc);border-radius:4px;color:var(--acc);text-transform:uppercase}
.jv-key-top small{color:var(--muted)}
.jv-key-top a{color:var(--acc);font-size:11px;text-decoration:none}
.jv-key-top a:hover{text-decoration:underline}
.jv-kdot{width:7px;height:7px;border-radius:50%;background:var(--muted);display:inline-block}
.jv-kdot.ok{background:#3dffa8;box-shadow:0 0 6px #3dffa8}
.jv-kdot.bad{background:#ff6b6b;box-shadow:0 0 6px #ff6b6b}
.jv-key-in{display:flex;gap:6px}
.jv-key-in input{flex:1;min-width:0;height:32px;padding:0 8px;border:1px solid var(--line);border-radius:6px;background:#0a1a22;color:var(--text);font-size:12px}
.jv-key-err{color:#ff8f8f;font-size:11px;overflow-wrap:anywhere}
.jv-task-map{display:flex;flex-direction:column;gap:8px;max-height:280px;overflow-y:auto;padding-right:4px;scrollbar-width:thin}
.jv-tmap-card{display:flex;flex-direction:column;gap:4px;padding:8px;border:1px solid var(--line);border-radius:8px;background:rgba(0,0,0,.18);font-size:11px}
.jv-tmap-head{display:flex;justify-content:space-between;align-items:center;gap:6px}
.jv-tmap-head b{color:var(--text);font-size:12px}
.jv-tmap-head em{font-style:normal;font-size:9px;padding:1px 5px;border:1px solid var(--acc);border-radius:4px;color:var(--acc);text-transform:uppercase;white-space:nowrap}
.jv-tmap-goal{color:var(--muted);font-size:10px}
.jv-tmap-tiers{display:flex;flex-direction:column;gap:3px;margin-top:2px}
.jv-tmap-row{display:grid;grid-template-columns:52px 1fr auto;align-items:center;gap:6px}
.jv-tmap-tier{color:var(--acc);font:600 9px/1 "Cascadia Mono",Consolas,monospace;text-transform:uppercase}
.jv-tmap-row code{font-size:10px;color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-tmap-row small{color:var(--muted);font-size:10px;white-space:nowrap}
.jv-log-body{overflow-y:auto;display:flex;flex-direction:column;gap:12px;padding-right:6px;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.jv-line{flex:none;margin:0;font-size:15px;line-height:1.55}
.jv-line b{display:block;font:600 11px/1.6 "Cascadia Mono",Consolas,monospace;letter-spacing:.2em;text-transform:uppercase;color:var(--muted)}
.jv-edith b{color:var(--acc)}
.jv-system{color:#ffb4a8;font-size:13px}
.jv-hint{margin:0;color:var(--muted);font-size:14px}
.jv-dots{animation:jv-blink 1s steps(2) infinite}
.jv-sys{flex:none}
.jv-sys dd{font-size:12px}
.jv-sys dl{display:grid;grid-template-columns:auto 1fr;gap:5px 12px;margin:12px 0 0;padding-top:10px;border-top:1px solid var(--line);font-size:13px}
.jv-sys dt{color:var(--muted);font:11px/1.7 "Cascadia Mono",Consolas,monospace;letter-spacing:.14em;text-transform:uppercase}
.jv-sys dd{margin:0;text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-sev-row{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 10px}
.jv-sev{font:600 10px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.08em;text-transform:uppercase;padding:4px 7px;border-radius:6px;border:1px solid currentColor;white-space:nowrap}
.jv-finds{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px;max-height:200px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.jv-find{flex:none;display:grid;grid-template-columns:10px 1fr auto;align-items:center;gap:8px;font-size:12px}
.jv-find-title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-find-target{color:var(--muted);font:11px/1.4 "Cascadia Mono",Consolas,monospace;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-sev-dot{width:9px;height:9px;border-radius:50%;background:currentColor;box-shadow:0 0 8px currentColor}
.jv-sev-critical{color:#ff3b3b}
.jv-sev-high{color:#ff6b3d}
.jv-sev-medium{color:#ffb13d}
.jv-sev-low{color:#ffe14d}
.jv-sev-info{color:#8fb9c9}
.jv-core-wrap{display:flex;flex-direction:column;align-items:center;gap:14px}
.jv-core{position:relative;width:min(56vh,46vw,520px);aspect-ratio:1;padding:0;border:0;border-radius:50%;background:none;cursor:pointer}
.jv-rings{position:absolute;inset:0;width:100%;height:100%;fill:none;stroke:var(--acc);overflow:visible;filter:drop-shadow(0 0 6px color-mix(in srgb,var(--acc) 55%,transparent))}
.jv-rings g{transform-origin:200px 200px;will-change:transform}
.jv-canvas{position:absolute;inset:0;width:100%;height:100%}
.jv-humanoid{position:absolute;inset:0;z-index:0;pointer-events:none}
.jv-mode-pills{display:flex;gap:10px;flex-wrap:wrap;justify-content:center}
.jv-vis-pill{display:inline-flex;align-items:center;gap:8px;padding:9px 18px;border-radius:999px;border:1px solid var(--acc);
  background:rgba(0,0,0,.45);color:#fff;font:600 13px/1 inherit;letter-spacing:.08em;text-transform:uppercase;cursor:pointer}
.jv-vis-pill:hover,.jv-vis-pill.jv-on{background:var(--acc);box-shadow:0 0 18px var(--acc)}
.jv-icon-on{color:#fff;background:var(--acc)}
.jv-vision-full{background:transparent}
.jv-vision-full .jv-grid,.jv-vision-full .jv-humanoid{display:none}
.jv-vision-full .jv-stage{pointer-events:none}
.jv-vision-full .jv-stage>*{pointer-events:auto}
.jv-vision-full .jv-core,.jv-vision-full .jv-panel,.jv-vision-full .jv-right,.jv-vision-full .jv-live,.jv-vision-full .jv-credit,.jv-vision-full .jv-sub{display:none}
.jv-vision-full .jv-core-wrap{align-self:end;margin-bottom:6px}
.jv-vision-full .jv-status{background:rgba(0,0,0,.55);padding:6px 12px;border-radius:999px}
.jv-vision-mini>:not(.jv-vis){display:none!important}
.jv-captions{position:fixed;left:50%;bottom:150px;transform:translateX(-50%);z-index:2;width:min(760px,86vw);
  display:flex;flex-direction:column;gap:6px;align-items:center;pointer-events:none;text-align:center}
.jv-cap{margin:0;padding:8px 14px;border-radius:12px;background:rgba(0,0,0,.62);color:#fff;font-size:17px;line-height:1.4;
  max-height:5.6em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical}
.jv-cap-user{font-size:14px;color:rgba(255,255,255,.75)}
.jv-humanoid iframe{width:100%;height:100%;border:0;display:block}
.jv-look-humanoid .jv-grid{display:none}
.jv-look-humanoid .jv-core{display:none}

.jv-look-humanoid .jv-core-wrap{align-self:end;margin-bottom:6px}

.jv-look-humanoid{background:#030102;--panel:rgba(10,2,3,.28)}
.jv-top,.jv-stage,.jv-bar{z-index:1}
.jv-fold{display:flex;align-items:center;gap:10px;width:100%;min-height:28px;padding:0;border:0;background:none;color:var(--acc);cursor:pointer;font:inherit;text-align:left}
.jv-fold h2{margin:0!important}
.jv-fold h2{flex:none}
.jv-chev{margin-left:auto;flex:none;color:var(--muted);transition:transform .35s cubic-bezier(.2,.8,.2,1)}
.jv-folded .jv-chev{transform:rotate(-90deg)}
.jv-fold:hover .jv-chev{color:var(--acc)}
.jv-sum{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted);font-size:12px;animation:jv-fade .35s ease}
.jv-sum-meters{display:flex;gap:10px;justify-content:flex-end}
.jv-body{display:grid;grid-template-rows:minmax(0,1fr);flex:1;min-height:0;opacity:1;margin-top:12px;transition:grid-template-rows .4s cubic-bezier(.2,.8,.2,1),opacity .3s ease,margin-top .4s ease}
.jv-body>*{min-height:0;overflow:hidden}
.jv-body>.jv-log-body{overflow-y:auto}
.jv-folded .jv-body{grid-template-rows:minmax(0,0fr);opacity:0;margin-top:0}
.jv-meters{display:grid;grid-template-columns:1fr 1fr;gap:10px 14px}
.jv-meter:has(svg){grid-column:1/-1}
.jv-meter{display:grid;grid-template-columns:1fr auto;gap:5px 10px;align-items:baseline}
.jv-meter span{font:11px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-meter b{font:600 12px/1 "Cascadia Mono",Consolas,monospace;color:var(--text);font-variant-numeric:tabular-nums}
.jv-track{grid-column:1/-1;position:relative;height:6px;border-radius:3px;background:color-mix(in srgb,var(--acc) 12%,transparent);overflow:hidden}
.jv-track::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);border-radius:3px;background:linear-gradient(90deg,color-mix(in srgb,var(--acc) 55%,transparent),var(--acc));box-shadow:0 0 10px var(--acc);transition:width .8s cubic-bezier(.2,.8,.2,1)}
.jv-meter:has(svg) .jv-track{height:22px;background:color-mix(in srgb,var(--acc) 8%,transparent)}
.jv-meter:has(svg) .jv-track::before{display:none}
.jv-track svg{position:absolute;inset:0;width:100%;height:100%;fill:none;stroke:var(--acc);stroke-width:1.2;vector-effect:non-scaling-stroke;filter:drop-shadow(0 0 3px var(--acc))}
.jv-hot b{color:#ffcf6b}
.jv-health{display:grid;grid-template-columns:64px 1fr;gap:12px;align-items:center;margin:14px 0 0;padding-top:12px;border-top:1px solid var(--line)}
.jv-health .jv-meters{grid-template-columns:1fr;gap:6px}
.jv-health .jv-meter{grid-template-columns:92px 1fr 36px;align-items:center;gap:8px}
.jv-health .jv-meter span{grid-column:1;grid-row:1;letter-spacing:.04em}
.jv-health .jv-meter b{grid-column:3;grid-row:1;text-align:right;font-size:11px}
.jv-health .jv-track{grid-column:2;grid-row:1;height:4px}

.jv-ring{position:relative;width:64px;aspect-ratio:1;display:grid;place-items:center;align-content:center}
.jv-ring svg{position:absolute;inset:0;transform:rotate(-90deg);fill:none;stroke-width:6}
.jv-ring .bg{stroke:color-mix(in srgb,var(--acc) 14%,transparent)}
.jv-ring .fg{stroke:var(--acc);stroke-linecap:round;filter:drop-shadow(0 0 5px var(--acc));transition:stroke-dasharray 1s cubic-bezier(.2,.8,.2,1)}
.jv-ring.jv-hot .fg{stroke:#ffb13d;filter:drop-shadow(0 0 5px #ffb13d)}
.jv-ring b{font:600 17px/1 "Cascadia Mono",Consolas,monospace;color:var(--text)}
.jv-ring small{font-size:11px;color:var(--muted)}
.jv-ring span{font:8px/1.6 "Cascadia Mono",Consolas,monospace;letter-spacing:.2em;text-transform:uppercase;color:var(--muted)}
.jv-checks{list-style:none;margin:12px 0 0;padding:0;display:grid;grid-template-columns:1fr 1fr;gap:5px 10px;max-height:190px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.jv-checks li{display:flex;gap:6px;align-items:center;min-width:0;font-size:11px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;animation:jv-fade .35s ease}
.jv-checks li span{flex:none;width:14px;height:14px;display:grid;place-items:center;border-radius:50%;font-size:9px;color:#06110a;background:#5fe08a;box-shadow:0 0 6px #5fe08a}
.jv-checks li.bad{color:var(--text)}
.jv-checks li.bad span{background:#ff3b3b;color:#fff;box-shadow:0 0 6px #ff3b3b}
.jv-test-passed{color:#5fe08a}
.jv-now .jv-sum{display:flex;align-items:center;gap:7px;color:var(--text)}
.jv-pulse{flex:none;width:7px;height:7px;border-radius:50%;background:var(--muted)}
.jv-pulse-listening,.jv-pulse-thinking,.jv-pulse-speaking{background:var(--acc);box-shadow:0 0 8px var(--acc);animation:jv-blink 1.1s ease-in-out infinite}
@keyframes jv-blink{50%{opacity:.35}}
.jv-activity{margin:0 0 10px;padding:8px 10px;border-left:2px solid var(--acc);background:color-mix(in srgb,var(--acc) 8%,transparent);font-size:12px;line-height:1.5}
.jv-feed{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px;max-height:200px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.jv-feed li{flex:none;display:grid;grid-template-columns:1fr auto;gap:2px 8px;padding-left:10px;border-left:1px solid var(--line);animation:jv-fade .35s ease}
.jv-feed li:first-child{border-left-color:var(--acc)}
.jv-feed b{font:600 11px/1.4 "Cascadia Mono",Consolas,monospace;letter-spacing:.08em;text-transform:uppercase;color:var(--acc)}
.jv-feed time{font:10px/1.4 "Cascadia Mono",Consolas,monospace;color:var(--muted)}
.jv-feed span{grid-column:1/-1;font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-test-failed{color:#ff6b6b}

.jv-hot .jv-track::before{background:linear-gradient(90deg,#ff9a3d,#ffcf6b);box-shadow:0 0 10px #ffb13d}
.jv-mini{display:flex;flex-direction:column;gap:3px;width:42px}
.jv-mini i{font:600 9px/1 "Cascadia Mono",Consolas,monospace;font-style:normal;letter-spacing:.12em;color:var(--muted)}
.jv-mini b{position:relative;height:4px;border-radius:2px;background:color-mix(in srgb,var(--acc) 14%,transparent);overflow:hidden}
.jv-mini b::before{content:"";position:absolute;inset:0 auto 0 0;width:var(--v);background:var(--acc);box-shadow:0 0 6px var(--acc);transition:width .8s ease}
.jv-hot.jv-mini b::before{background:#ffb13d}
@keyframes jv-fade{from{opacity:0;transform:translateY(-2px)}to{opacity:1;transform:none}}
.jv-folded{padding:10px 14px}
.jv-folded:hover{box-shadow:0 10px 40px rgba(0,0,0,.45),0 0 0 1px color-mix(in srgb,var(--acc) 40%,transparent)}
.r1{animation:jv-rot 120s linear infinite}
.r2{animation:jv-rot 40s linear infinite reverse}
.r3{animation:jv-rot 70s linear infinite}
.r4{animation:jv-rot 22s linear infinite reverse}
.r5{animation:jv-rot 30s linear infinite}
.jv-spin{opacity:0;transition:opacity .3s}
.jv-thinking .jv-spin{opacity:1;animation:jv-rot 1.1s linear infinite}
.jv-thinking .r2,.jv-thinking .r4{animation-duration:6s}
.jv-idle .jv-rings{opacity:.12}
.jv-rings{transition:opacity .4s;opacity:.22}
.jv-status{display:flex;align-items:center;gap:10px;font:600 13px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.35em;text-transform:uppercase;color:var(--acc)}
.jv-live{min-height:1.6em;max-width:min(560px,80vw);margin:0;text-align:center;font-size:17px;color:var(--text);opacity:.9}
.jv-dot{width:8px;height:8px;border-radius:50%;background:var(--acc);box-shadow:0 0 10px var(--acc)}
.jv-listening .jv-dot,.jv-speaking .jv-dot{animation:jv-blink 1.2s ease-in-out infinite}
.jv-bar{position:relative;display:flex;gap:10px;align-items:center;width:min(760px,calc(100% - 32px));margin:0 auto 22px;padding:8px;border:1px solid var(--line);border-radius:16px;background:var(--panel);backdrop-filter:blur(6px)}
.jv-bar input{flex:1;min-width:0;height:44px;padding:0 12px;border:0;background:transparent;color:var(--text);font:16px/1 inherit}
.jv-bar input::placeholder{color:var(--muted)}
.jv-bar input:focus-visible{outline:none}
.jv-bar:focus-within{border-color:var(--acc)}
.jv-mic{display:grid;place-items:center;width:48px;height:48px;border-radius:12px;border:1px solid var(--line);background:transparent;color:var(--muted);cursor:pointer;transition:all .2s}
.jv-mic.on{background:var(--acc);color:#001018;border-color:var(--acc);box-shadow:0 0 18px color-mix(in srgb,var(--acc) 60%,transparent)}
.jv-scrim{position:fixed;inset:0;background:rgba(0,0,0,.45);display:flex;justify-content:flex-end;z-index:10;animation:jv-fade .2s ease-out}
.jv-drawer{width:min(380px,100%);height:100%;overflow-y:auto;display:flex;flex-direction:column;gap:18px;padding:20px 22px;background:#061118;border-left:1px solid var(--line);animation:jv-slide .25s ease-out}
.jv-drawer-head{display:flex;justify-content:space-between;align-items:center}
.jv-actions{width:min(520px,100%)}
.jv-actions ol{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.jv-actions li{display:flex;flex-direction:column;gap:4px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;font-size:13px;line-height:1.45;color:var(--muted);overflow-wrap:anywhere}
.jv-actions li div{display:flex;justify-content:space-between;gap:8px}
.jv-actions b{color:var(--acc);font-weight:600}
.jv-actions time{font-size:12px}
.jv-actions code{font:12px/1.4 "Cascadia Mono",Consolas,monospace;color:var(--text,#cfe)}
.jv-drawer h2{margin:0;font:600 13px/1 "Cascadia Mono",Consolas,monospace;letter-spacing:.3em;text-transform:uppercase;color:var(--acc)}
.jv-drawer label,.jv-drawer fieldset{display:flex;flex-direction:column;gap:8px;margin:0;padding:0;border:0;font-size:14px;color:var(--muted)}
.jv-drawer legend{margin-bottom:8px}
.jv-drawer output{float:right;color:var(--text)}
.jv-drawer select,.jv-drawer label>input:not([type]){height:44px;padding:0 10px;border:1px solid var(--line);border-radius:10px;background:#0a1a22;color:var(--text);font-size:15px}
.jv-drawer input[type=range]{accent-color:var(--acc);height:28px}
.jv-check{flex-direction:row!important;align-items:center;gap:12px!important;min-height:44px;color:var(--text)!important}
.jv-check input{width:20px;height:20px;accent-color:var(--acc)}
.jv-swatches{display:flex;gap:12px}
.jv-swatches button{width:44px;height:44px;border-radius:50%;border:2px solid transparent;background:var(--sw);cursor:pointer;box-shadow:0 0 12px color-mix(in srgb,var(--sw) 50%,transparent)}
.jv-swatches button.on{border-color:#fff}
.jv-reset{height:44px;border:1px solid var(--line);border-radius:10px;background:transparent;color:var(--muted);cursor:pointer}
.jv-reset:hover{color:var(--text);border-color:var(--acc)}
.jv-tour-scrim{justify-content:center;align-items:center;z-index:20;background:rgba(0,0,0,.6)}
.jv-tour{width:min(560px,calc(100% - 32px));max-height:calc(100% - 48px);overflow-y:auto;gap:12px;padding:24px 28px;font-size:15px;line-height:1.55;color:var(--text)}
.jv-tour h2{margin:0;font:600 15px/1.2 "Cascadia Mono",Consolas,monospace;letter-spacing:.25em;text-transform:uppercase;color:var(--acc)}
.jv-tour p,.jv-tour ul{margin:0;color:var(--muted)}
.jv-tour ul{padding-left:20px;display:flex;flex-direction:column;gap:6px}
.jv-tour b{color:var(--text)}
.jv-tour kbd{padding:1px 6px;border:1px solid var(--line);border-radius:4px;font:12px "Cascadia Mono",Consolas,monospace}
.jv-tour-dots{display:flex;gap:6px}
.jv-tour-dots span{width:24px;height:4px;border-radius:2px;background:var(--line)}
.jv-tour-dots .done{background:color-mix(in srgb,var(--acc) 50%,transparent)}
.jv-tour-dots .on{background:var(--acc)}
.jv-tour-count{color:var(--muted);font-size:12px;letter-spacing:.08em}
.jv-tour-foot{display:flex;gap:10px;margin-top:8px}
.jv-tour-foot span{flex:1}
.jv-tour .jv-reset{padding:0 18px}
.jv-go{border-color:var(--acc)!important;color:var(--text)!important;background:color-mix(in srgb,var(--acc) 18%,transparent)!important}
.jv-go:disabled{opacity:.4;cursor:default}
.jv-skills{margin:0;display:flex;flex-direction:column;gap:8px}
.jv-skills div{display:grid;grid-template-columns:130px 1fr;gap:12px}
.jv-skills dt{color:var(--acc);font:600 12px/1.6 "Cascadia Mono",Consolas,monospace;letter-spacing:.06em;text-transform:uppercase}
.jv-skills dd{margin:0;color:var(--muted);font-size:14px;line-height:1.45}
.jv-skills small{display:block;color:var(--text);font-size:13px}
.jv-voice{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.jv-voice li{display:flex;flex-wrap:wrap;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--line);border-radius:10px}
.jv-voice li.next{border-color:color-mix(in srgb,var(--acc) 60%,transparent)}
.jv-voice li.rec{border-color:var(--acc);box-shadow:0 0 16px color-mix(in srgb,var(--acc) 35%,transparent)}
.jv-voice li.ok .jv-icon{color:#4ade80}
.jv-voice-line{flex:1;min-width:0;color:var(--text)}
.jv-voice-rec{width:100%;color:var(--acc);animation:jv-blink 1s infinite}
.jv-voice-actions{display:flex;gap:10px}
.jv-voice-status{min-height:1.5em;color:var(--text)!important}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
@keyframes jv-rot{to{transform:rotate(360deg)}}
@keyframes jv-blink{50%{opacity:.35}}
@keyframes jv-fade{from{opacity:0}}
@keyframes jv-slide{from{transform:translateX(30px);opacity:0}}
@media (max-width:1023px){
  .jv-stage{flex-direction:column;padding:0 16px;gap:8px}
  .jv-right{display:none}
  .jv-log{position:static;order:2;width:100%;max-height:28vh}
  .jv-core{width:min(70vw,46vh)}
  .jv-clock{display:none}
}
@media (prefers-reduced-motion:reduce){
  .jv-rings g,.jv-dots,.jv-dot{animation:none!important}
  .jv-scrim,.jv-drawer{animation:none}
}
/* ---- Optic White: EDITH's own world. Near-black blue glass, white hairline
   structure, cyan only for what is live. Labels in Chakra Petch; monospace only
   for numbers. These rules come last so they win over the base styles above. ---- */
@font-face{font-family:"Chakra Petch";src:url(/fonts/ChakraPetch-Medium.ttf) format("truetype");font-weight:500;font-display:swap}
@font-face{font-family:"Chakra Petch";src:url(/fonts/ChakraPetch-SemiBold.ttf) format("truetype");font-weight:600;font-display:swap}
.jv{--bg:#04070b;--ink:#eaf4ff;--panel:rgba(8,15,23,.66);--line:color-mix(in srgb,var(--ink) 14%,transparent);
  --text:#eef5ff;--muted:#93a8bd;--warn:#ffb547;--label:"Chakra Petch","Segoe UI Variable","Segoe UI",sans-serif;
  background:radial-gradient(ellipse 70% 62% at 50% 42%,#0c1b28 0%,var(--bg) 62%,#010204 100%);caret-color:var(--acc);
  scrollbar-color:var(--line) transparent}
.jv ::selection{background:color-mix(in srgb,var(--acc) 35%,transparent);color:#fff}
.jv-grid{background-image:linear-gradient(color-mix(in srgb,var(--ink) 4%,transparent) 1px,transparent 1px),linear-gradient(90deg,color-mix(in srgb,var(--ink) 4%,transparent) 1px,transparent 1px);background-size:64px 64px}
.jv-brand{font:600 21px/1 var(--label);letter-spacing:.56em;color:var(--ink);text-shadow:0 0 22px color-mix(in srgb,var(--acc) 30%,transparent)}
.jv-sub{font:500 11px/1 var(--label);letter-spacing:.26em;color:var(--muted)}
.jv-credit{font:500 11px/1 var(--label);letter-spacing:.16em;opacity:1}
.jv-clock span{font-variant-numeric:tabular-nums;color:var(--ink)}
.jv-clock small{font:500 11px/1 var(--label);letter-spacing:.22em}
.jv-icon,.jv-reset,.jv-mic{border-radius:4px}
.jv-icon:hover:not(:disabled){background:color-mix(in srgb,var(--ink) 8%,transparent);border-color:color-mix(in srgb,var(--ink) 45%,transparent)}
.jv-icon-on{color:#021018;background:var(--acc);border-color:var(--acc)}
.jv-panel{border-radius:3px;background:linear-gradient(180deg,color-mix(in srgb,var(--ink) 4%,transparent),transparent 40%),var(--panel);
  box-shadow:0 22px 50px -24px rgba(0,0,0,.85),inset 0 1px 0 color-mix(in srgb,var(--ink) 9%,transparent)}
.jv-panel::before,.jv-panel::after{width:10px;height:10px;border-color:var(--ink);opacity:.75}
.jv-panel::before{border-width:1.5px 0 0 1.5px;border-top-left-radius:0}
.jv-panel::after{border-width:0 1.5px 1.5px 0;border-bottom-right-radius:0}
.jv-panel h2,.jv-drawer h2,.jv-tour h2{font:600 11px/1 var(--label);letter-spacing:.28em;color:color-mix(in srgb,var(--ink) 86%,transparent)}
.jv-tour h2{font-size:14px}
.jv-fold{color:var(--ink)}
.jv-fold:hover .jv-chev{color:var(--ink)}
.jv-line b,.jv-sys dt,.jv-meter span,.jv-mini i,.jv-ring span,.jv-feed b,.jv-skills dt,.jv-sev{font-family:var(--label);font-weight:600}
.jv-line b{letter-spacing:.22em}
.jv-edith b{color:var(--acc)}
.jv-system{color:#ffd28a}
.jv-meter b,.jv-ring b,.jv-feed time,.jv-find-target{font-variant-numeric:tabular-nums}
.jv-feed b{color:var(--ink);letter-spacing:.14em}
.jv-feed li:first-child{border-left-color:var(--acc)}
.jv-activity{border:1px solid color-mix(in srgb,var(--acc) 30%,transparent);border-radius:3px;background:color-mix(in srgb,var(--acc) 7%,transparent)}
.jv-track,.jv-track::before,.jv-mini b,.jv-mini b::before{border-radius:1px}
.jv-track::before{background:var(--acc);box-shadow:none}
.jv-mini b::before{box-shadow:none}
.jv-hot .jv-track::before,.jv-hot.jv-mini b::before{background:var(--warn);box-shadow:none}
.jv-hot b{color:var(--warn)}
.jv-ring .fg{filter:none}
.jv-ring.jv-hot .fg{stroke:var(--warn);filter:none}
.jv-track svg{filter:none}
.jv-rings{stroke:var(--ink);filter:none;opacity:.16}
.jv-rings .r2,.jv-rings .r5,.jv-spin{stroke:var(--acc)}
.jv-idle .jv-rings{opacity:.08}
.jv-core{transition:opacity .6s cubic-bezier(.16,1,.3,1)}
.jv-status{font:600 12px/1 var(--label);letter-spacing:.42em;color:var(--ink)}
.jv-dot{background:var(--acc);box-shadow:0 0 8px color-mix(in srgb,var(--acc) 70%,transparent)}
.jv-idle .jv-dot{background:var(--muted);box-shadow:none}
.jv-vis-pill{border-radius:3px;border-color:color-mix(in srgb,var(--ink) 40%,transparent);background:rgba(4,8,12,.6);color:var(--ink);
  font:600 12px/1 var(--label);letter-spacing:.22em;padding:11px 18px;transition:background .2s,border-color .2s}
.jv-vis-pill:hover{background:color-mix(in srgb,var(--ink) 8%,transparent);border-color:color-mix(in srgb,var(--ink) 70%,transparent);box-shadow:none}
.jv-vis-pill.jv-on{background:color-mix(in srgb,var(--acc) 16%,transparent);border-color:var(--acc);box-shadow:none;color:#fff}
.jv-learn,.jv-learn-form{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px}
.jv-learn [role=status]{cursor:default}
.jv{--danger:#ff4d5e}
.jv-kill{display:inline-flex;align-items:center;gap:8px;height:44px;padding:0 16px;border-radius:3px;cursor:pointer;
  border:1px solid color-mix(in srgb,var(--danger) 55%,transparent);background:rgba(4,8,12,.6);color:var(--danger);
  font:600 12px/1 var(--label);letter-spacing:.22em;text-transform:uppercase;transition:background .2s,border-color .2s,color .2s}
.jv-kill:hover{background:color-mix(in srgb,var(--danger) 14%,transparent);border-color:var(--danger)}
.jv-kill:focus-visible{outline:2px solid var(--danger);outline-offset:2px}
.jv-kill-armed{background:var(--danger);border-color:var(--danger);color:#14040a;animation:jv-kill-pulse 1.8s ease-in-out infinite}
.jv-kill-armed:hover{background:color-mix(in srgb,var(--danger) 85%,#fff)}
@keyframes jv-kill-pulse{50%{box-shadow:0 0 0 5px color-mix(in srgb,var(--danger) 22%,transparent)}}
.jv-int{display:inline-flex;align-items:center;gap:8px;height:44px;padding:0 16px;border-radius:3px;cursor:pointer;
  border:1px solid color-mix(in srgb,var(--warn) 45%,transparent);background:rgba(4,8,12,.6);color:var(--ink);
  font:600 12px/1 var(--label);letter-spacing:.22em;text-transform:uppercase;transition:background .2s,border-color .2s,color .2s}
.jv-int:hover{background:color-mix(in srgb,var(--warn) 12%,transparent);border-color:var(--warn)}
.jv-int:focus-visible{outline:2px solid var(--warn);outline-offset:2px}
.jv-int-live{border-color:var(--warn);color:var(--warn);background:color-mix(in srgb,var(--warn) 10%,transparent)}
.jv-kill-stale{border-style:dashed;color:var(--warn);border-color:color-mix(in srgb,var(--warn) 60%,transparent)}
.jv-kill[aria-busy=true]{cursor:progress;opacity:.85}
@media (prefers-reduced-motion:reduce){.jv-kill-armed{animation:none}}
/* Phones: Stop all keeps its place; the top bar's Vision icon repeats the Vision pill. */
@media (max-width:560px){.jv-kill,.jv-int{padding:0 13px}.jv-kill span,.jv-int span{display:none}
  .jv-top{padding:14px 16px}.jv-top-right{gap:8px}.jv-top-vision{display:none}}
.jv-learn .jv-vis-pill:disabled{opacity:.45;cursor:default}
.jv-learn-form label{font:600 12px/1 var(--label);letter-spacing:.22em;text-transform:uppercase;color:var(--ink)}
.jv-learn-form input{width:min(34ch,60vw);padding:10px 12px;border:1px solid color-mix(in srgb,var(--ink) 40%,transparent);border-radius:3px;
  background:rgba(4,8,12,.6);color:#fff;font-family:inherit;font-size:14px;line-height:1.2}
.jv-learn-form input::placeholder{color:var(--muted)}
.jv-learn-form input:focus-visible{outline:2px solid var(--acc);outline-offset:2px;border-color:var(--acc)}
.jv-learn-form .jv-learn-close{width:38px;height:38px;border-radius:3px}
.jv-learn-dot{width:8px;height:8px;border-radius:50%;background:var(--acc);animation:jv-learn-pulse 1.6s ease-in-out infinite}
.jv-vis-pill.jv-learn-paused{border-color:var(--warn);background:color-mix(in srgb,var(--warn) 12%,transparent)}
.jv-learn-paused .jv-learn-dot{background:var(--warn);animation:none}
.jv-vis-pill.jv-learn-quiet{border-color:transparent;background:transparent;color:var(--muted)}
.jv-vis-pill.jv-learn-quiet:hover{color:var(--ink);border-color:color-mix(in srgb,var(--ink) 40%,transparent)}
@keyframes jv-learn-pulse{50%{opacity:.3}}
.jv-map{flex-direction:column;gap:10px;flex-basis:100%} /* its own row: the pills beside it keep their height */
.jv-seg{display:inline-flex;border:1px solid color-mix(in srgb,var(--ink) 40%,transparent);border-radius:3px;overflow:hidden;background:rgba(4,8,12,.6)}
.jv-seg button{border:0;background:transparent;color:var(--muted);padding:11px 14px;cursor:pointer;
  font:600 12px/1 var(--label);letter-spacing:.18em;text-transform:uppercase;transition:background .2s,color .2s}
.jv-seg button+button{border-left:1px solid color-mix(in srgb,var(--ink) 25%,transparent)}
.jv-seg button:hover{color:var(--ink)}
.jv-seg button[aria-pressed=true]{background:color-mix(in srgb,var(--acc) 18%,transparent);color:#fff}
.jv-seg button:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.jv-map .jv-learn-form input{width:min(26ch,52vw)}
.jv-map-note{font-size:13px;line-height:1.4;color:var(--ink);max-width:46ch;text-align:center}
.jv-map-note b{color:#fff;font-weight:600}
.jv-map-hint{margin:0;min-height:1.3em;font-size:13px;line-height:1.3;color:var(--muted);text-align:center}
.jv-map-chips{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;justify-content:center;gap:6px;max-width:560px}
.jv-map-chips li{padding:6px 10px;border:1px solid color-mix(in srgb,var(--acc) 45%,transparent);border-radius:3px;
  font-size:12px;line-height:1;color:var(--ink);background:color-mix(in srgb,var(--acc) 7%,transparent)}
.jv-map-chips .jv-map-task{border-style:dashed;color:var(--muted)}
@media (prefers-reduced-motion:reduce){.jv-learn-dot{animation:none}}
.jv-bar{border-radius:4px;background:var(--panel)}
.jv-mic.on{color:#021018;box-shadow:none}
.jv-drawer{background:#060c13}
.jv-drawer select,.jv-drawer label>input:not([type]){background:#0a141d;border-radius:3px}
.jv-swatches button{box-shadow:none;border-radius:50%}
.jv-swatches button.on{border-color:var(--ink)}
.jv-go{background:color-mix(in srgb,var(--acc) 14%,transparent)!important}
.jv-wrapped div{border-radius:3px}
.jv-wrapped big{background:none;-webkit-background-clip:border-box;background-clip:border-box;color:var(--ink);font-family:var(--label);font-variant-numeric:tabular-nums}
.jv-look-humanoid{background:#020407;--panel:rgba(6,12,18,.4)}
.jv-voice li,.jv-actions li{border-radius:3px}

`;
