/**
 * EDITH's sound: a live presence, not beeps. Synthesized in the browser (no files).
 *
 * Moments (one-shots):
 *   listen   power-up: a rising air whoosh into a bell cluster, with a sub-bass touch
 *   process  she took the command: a quick ripple of FM tones sweeping across the stereo field
 *   tick     a step of a task: a tiny digital glitch
 *   confirm  waiting for your yes / "send it": a rising, questioning bell
 *   done     task complete: an upward sweep resolving into a shimmering chord
 *   error    something failed: a detuned fall with crackle
 *   stop     the kill switch: a heavy power-down
 *
 * States (living textures, while she is in them):
 *   listening   a breathing aura: low drone, filtered air, slow shimmer
 *   processing  a pulsing "computation" heartbeat with data chatter and a rising sweep
 *   speaking    a faint low aura under her voice (kept below the voice range)
 *
 * Two characters: the orb is ethereal and crystalline (bright space, glassy FM bells);
 * the humanoid is deep and mechanical (sub-bass, servo glides, saturation, dark space).
 * Everything runs through one bus with a generated reverb and a limiter, mixed under her voice.
 */

export type Cue = 'listen' | 'process' | 'tick' | 'confirm' | 'done' | 'error' | 'stop';
export type Mode = 'idle' | 'listening' | 'processing' | 'speaking';
export type CueVoice = 'orb' | 'humanoid';

type Ctx = BaseAudioContext;

/** The shared signal chain for one context: voices -> (dry + reverb) -> limiter -> out. */
export class Bus {
  readonly master: GainNode;
  private readonly noiseBuf: AudioBuffer;
  private readonly verbs: Partial<Record<CueVoice, ConvolverNode>> = {};
  private readonly sends: Partial<Record<CueVoice, GainNode>> = {};
  private readonly grit: WaveShaperNode;

  constructor(readonly ctx: Ctx, volume: number, out: AudioNode = ctx.destination) {
    const limiter = ctx.createDynamicsCompressor();
    limiter.threshold.value = -14;
    limiter.knee.value = 8;
    limiter.ratio.value = 8;
    limiter.attack.value = 0.003;
    limiter.release.value = 0.25;
    this.master = ctx.createGain();
    this.master.gain.value = volume;
    this.master.connect(limiter).connect(out);
    this.noiseBuf = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
    const d = this.noiseBuf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    this.grit = ctx.createWaveShaper();
    const curve = new Float32Array(1024);
    for (let i = 0; i < curve.length; i++) {
      const x = (i / (curve.length - 1)) * 2 - 1;
      curve[i] = Math.tanh(2.6 * x);
    }
    this.grit.curve = curve;
    this.grit.connect(this.master);
  }

  /** A reverb send for the voice: bright and long for the orb, dark and close for the humanoid. */
  fx(voice: CueVoice): GainNode {
    let send = this.sends[voice];
    if (send) return send;
    const ctx = this.ctx;
    const seconds = voice === 'orb' ? 3.2 : 2.2;
    const len = Math.floor(ctx.sampleRate * seconds);
    const ir = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) {
      const data = ir.getChannelData(ch);
      let lp = 0;
      const smooth = voice === 'orb' ? 0.35 : 0.82; // darker tail for the humanoid
      for (let i = 0; i < len; i++) {
        lp = lp * smooth + (Math.random() * 2 - 1) * (1 - smooth);
        data[i] = lp * Math.pow(1 - i / len, voice === 'orb' ? 2.2 : 3.2);
      }
    }
    const verb = ctx.createConvolver();
    verb.buffer = ir;
    const wet = ctx.createGain();
    wet.gain.value = voice === 'orb' ? 0.9 : 0.7;
    send = ctx.createGain();
    send.connect(verb).connect(wet).connect(this.master);
    this.verbs[voice] = verb;
    this.sends[voice] = send;
    return send;
  }

  /** Where a sound goes: the dry mix (optionally through grit), plus some reverb. */
  route(node: AudioNode, voice: CueVoice, reverb: number, pan = 0, gritty = false): void {
    const ctx = this.ctx;
    const p = ctx.createStereoPanner();
    p.pan.value = Math.max(-1, Math.min(1, pan));
    node.connect(p);
    p.connect(gritty ? this.grit : this.master);
    if (reverb > 0) {
      const s = ctx.createGain();
      s.gain.value = reverb;
      p.connect(s).connect(this.fx(voice));
    }
  }

  noise(): AudioBufferSourceNode {
    const n = this.ctx.createBufferSource();
    n.buffer = this.noiseBuf;
    n.loop = true;
    return n;
  }
}

// -- building blocks ------------------------------------------------------------------------

type ToneOpts = {
  type?: OscillatorType;
  gain?: number;
  glide?: number; // Hz at the end
  pan?: number;
  reverb?: number;
  attack?: number;
  gritty?: boolean;
  cutoff?: number; // lowpass Hz
};

function env(g: GainNode, t0: number, dur: number, peak: number, attack = 0.008): void {
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(Math.max(peak, 0.0002), t0 + attack);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
}

function tone(b: Bus, voice: CueVoice, f: number, t0: number, dur: number, o: ToneOpts = {}): void {
  const ctx = b.ctx;
  const osc = ctx.createOscillator();
  osc.type = o.type ?? 'sine';
  osc.frequency.setValueAtTime(f, t0);
  if (o.glide) osc.frequency.exponentialRampToValueAtTime(o.glide, t0 + dur);
  const g = ctx.createGain();
  env(g, t0, dur, o.gain ?? 0.3, o.attack);
  let head: AudioNode = g;
  osc.connect(g);
  if (o.cutoff) {
    const lp = ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.value = o.cutoff;
    g.connect(lp);
    head = lp;
  }
  b.route(head, voice, o.reverb ?? 0.3, o.pan ?? 0, o.gritty);
  osc.start(t0);
  osc.stop(t0 + dur + 0.05);
}

/** An FM bell: a carrier and a decaying modulator (glassy at ratio 2, metallic at 1.41). */
function bell(b: Bus, voice: CueVoice, f: number, t0: number, dur: number, gain: number, pan = 0, glide?: number): void {
  const ctx = b.ctx;
  const ratio = voice === 'orb' ? 2.0 : 1.41;
  const car = ctx.createOscillator();
  const mod = ctx.createOscillator();
  const depth = ctx.createGain();
  car.frequency.setValueAtTime(f, t0);
  if (glide) car.frequency.exponentialRampToValueAtTime(glide, t0 + dur * 0.6);
  mod.frequency.setValueAtTime(f * ratio, t0);
  depth.gain.setValueAtTime(f * (voice === 'orb' ? 1.6 : 2.4), t0);
  depth.gain.exponentialRampToValueAtTime(f * 0.05, t0 + dur * 0.7);
  mod.connect(depth).connect(car.frequency);
  const g = ctx.createGain();
  env(g, t0, dur, gain, 0.004);
  car.connect(g);
  b.route(g, voice, voice === 'orb' ? 0.65 : 0.45, pan);
  car.start(t0);
  mod.start(t0);
  car.stop(t0 + dur + 0.05);
  mod.stop(t0 + dur + 0.05);
}

/** Filtered noise sweeping between two frequencies: whooshes, air, power-downs. */
function sweep(b: Bus, voice: CueVoice, t0: number, dur: number, from: number, to: number, gain: number, pan = 0, q = 1.2): void {
  const ctx = b.ctx;
  const n = b.noise();
  const bp = ctx.createBiquadFilter();
  bp.type = 'bandpass';
  bp.Q.value = q;
  bp.frequency.setValueAtTime(from, t0);
  bp.frequency.exponentialRampToValueAtTime(to, t0 + dur);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, t0);
  g.gain.exponentialRampToValueAtTime(gain, t0 + dur * 0.85);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur + 0.08);
  n.connect(bp).connect(g);
  b.route(g, voice, 0.5, pan);
  n.start(t0, Math.random());
  n.stop(t0 + dur + 0.12);
}

/** A sub-bass hit that falls in pitch: weight under a moment. */
function sub(b: Bus, voice: CueVoice, t0: number, f0: number, f1: number, dur: number, gain: number): void {
  tone(b, voice, f0, t0, dur, { gain, glide: f1, reverb: 0.05, attack: 0.004 });
}

function glitch(b: Bus, voice: CueVoice, t0: number, gain: number): void {
  const pan = Math.random() * 1.6 - 0.8;
  const ctx = b.ctx;
  const n = b.noise();
  const hp = ctx.createBiquadFilter();
  hp.type = 'highpass';
  hp.frequency.value = voice === 'orb' ? 6000 : 2500;
  const g = ctx.createGain();
  env(g, t0, 0.025, gain * 0.6, 0.002);
  n.connect(hp).connect(g);
  b.route(g, voice, 0.2, pan);
  n.start(t0, Math.random());
  n.stop(t0 + 0.05);
  const f = voice === 'orb' ? 2637 : 1046.5;
  tone(b, voice, f * (1 + Math.round(Math.random() * 3) / 4), t0 + 0.005, 0.03, {
    type: voice === 'orb' ? 'sine' : 'square',
    gain: gain * 0.5,
    pan,
    reverb: 0.25,
    cutoff: voice === 'humanoid' ? 2400 : undefined,
  });
}

// -- the moments ------------------------------------------------------------------------------

const PENTA = { orb: [1318.5, 1568, 1760, 2093, 2349.3, 2637], humanoid: [440, 523.3, 587.3, 659.3, 784, 880] };

type CueFn = (b: Bus, t: number) => void;

const ORB: Record<Cue, CueFn> = {
  listen: (b, t) => {
    sweep(b, 'orb', t, 0.38, 300, 7000, 0.22, 0, 0.9);
    sub(b, 'orb', t + 0.34, 90, 45, 0.35, 0.35);
    bell(b, 'orb', 1318.5, t + 0.34, 0.9, 0.22, -0.35);
    bell(b, 'orb', 1975.5, t + 0.38, 1.0, 0.18, 0.35);
    bell(b, 'orb', 2637, t + 0.42, 1.1, 0.08, 0);
  },
  process: (b, t) => {
    [1760, 2217.5, 2637, 3520].forEach((f, i) => bell(b, 'orb', f, t + i * 0.045, 0.35, 0.12, -0.7 + i * 0.45));
    sweep(b, 'orb', t, 0.25, 2000, 9000, 0.06, 0.3, 2);
  },
  tick: (b, t) => glitch(b, 'orb', t, 0.22),
  confirm: (b, t) => {
    bell(b, 'orb', 784, t, 0.5, 0.36, -0.3);
    bell(b, 'orb', 1174.7, t + 0.16, 1.1, 0.42, 0.3, 1244.5);
    bell(b, 'orb', 2489, t + 0.2, 1.2, 0.1, 0);
    sub(b, 'orb', t + 0.16, 70, 50, 0.35, 0.3);
    sweep(b, 'orb', t + 0.1, 0.3, 1500, 6000, 0.05, 0, 3);
  },
  done: (b, t) => {
    sweep(b, 'orb', t, 0.3, 400, 8000, 0.16, 0, 0.8);
    sub(b, 'orb', t + 0.28, 80, 40, 0.5, 0.38);
    [1046.5, 1318.5, 1568, 1975.5].forEach((f, i) => bell(b, 'orb', f, t + 0.28 + i * 0.05, 1.6, 0.26, -0.6 + i * 0.4));
    bell(b, 'orb', 4186, t + 0.46, 1.8, 0.05, 0);
  },
  error: (b, t) => {
    tone(b, 'orb', 659.3, t, 0.22, { type: 'triangle', gain: 0.42, glide: 622.3, reverb: 0.5 });
    tone(b, 'orb', 523.3, t + 0.18, 0.45, { type: 'triangle', gain: 0.42, glide: 466.2, reverb: 0.5 });
    sweep(b, 'orb', t, 0.2, 3000, 800, 0.14, 0.2, 4);
    sub(b, 'orb', t + 0.18, 80, 45, 0.35, 0.3);
  },
  stop: (b, t) => {
    tone(b, 'orb', 880, t, 0.7, { type: 'sawtooth', gain: 0.16, glide: 55, cutoff: 1800, reverb: 0.5 });
    sub(b, 'orb', t, 110, 30, 0.8, 0.45);
    sweep(b, 'orb', t, 0.6, 6000, 150, 0.12, 0, 1);
  },
};

const HUMANOID: Record<Cue, CueFn> = {
  listen: (b, t) => {
    sweep(b, 'humanoid', t, 0.36, 120, 3000, 0.22, 0, 1.4);
    tone(b, 'humanoid', 110, t + 0.05, 0.4, { type: 'sawtooth', gain: 0.12, glide: 220, cutoff: 900, gritty: true, reverb: 0.3 }); // servo
    sub(b, 'humanoid', t + 0.32, 70, 32, 0.5, 0.5);
    bell(b, 'humanoid', 440, t + 0.34, 0.8, 0.18, -0.3);
    bell(b, 'humanoid', 659.3, t + 0.38, 0.9, 0.15, 0.3);
  },
  process: (b, t) => {
    [440, 554.4, 659.3, 880].forEach((f, i) =>
      tone(b, 'humanoid', f, t + i * 0.05, 0.08, { type: 'square', gain: 0.07, pan: -0.6 + i * 0.4, cutoff: 2000, reverb: 0.35 }),
    );
    sub(b, 'humanoid', t, 60, 45, 0.25, 0.3);
  },
  tick: (b, t) => glitch(b, 'humanoid', t, 0.2),
  confirm: (b, t) => {
    tone(b, 'humanoid', 196, t, 0.4, { type: 'sawtooth', gain: 0.1, glide: 233, cutoff: 1200, gritty: true, reverb: 0.4 });
    bell(b, 'humanoid', 392, t + 0.12, 0.9, 0.3, -0.25);
    bell(b, 'humanoid', 587.3, t + 0.2, 1.0, 0.32, 0.25, 622.3);
    sub(b, 'humanoid', t + 0.12, 65, 50, 0.4, 0.3);
  },
  done: (b, t) => {
    sweep(b, 'humanoid', t, 0.32, 150, 4000, 0.18, 0, 1);
    tone(b, 'humanoid', 130.8, t, 0.35, { type: 'sawtooth', gain: 0.1, glide: 261.6, cutoff: 1100, gritty: true });
    sub(b, 'humanoid', t + 0.3, 75, 30, 0.7, 0.55);
    [261.6, 329.6, 392, 493.9].forEach((f, i) => bell(b, 'humanoid', f, t + 0.3 + i * 0.05, 1.3, 0.22, -0.5 + i * 0.33));
    tone(b, 'humanoid', 65.4, t + 0.3, 1.1, { type: 'sawtooth', gain: 0.08, cutoff: 400, gritty: true, reverb: 0.4 });
  },
  error: (b, t) => {
    tone(b, 'humanoid', 220, t, 0.5, { type: 'sawtooth', gain: 0.24, glide: 147, cutoff: 1500, gritty: true, reverb: 0.4 });
    tone(b, 'humanoid', 233, t, 0.5, { type: 'sawtooth', gain: 0.18, glide: 155, cutoff: 1500, gritty: true });
    sub(b, 'humanoid', t, 70, 35, 0.45, 0.4);
    for (let i = 0; i < 5; i++) glitch(b, 'humanoid', t + 0.05 + i * 0.06, 0.14);
  },
  stop: (b, t) => {
    tone(b, 'humanoid', 330, t, 0.9, { type: 'sawtooth', gain: 0.18, glide: 32, cutoff: 1200, gritty: true, reverb: 0.4 });
    sub(b, 'humanoid', t, 90, 24, 1.0, 0.6);
    sweep(b, 'humanoid', t, 0.8, 3000, 60, 0.16, 0, 0.8);
  },
};

export const CUE_FNS: Record<CueVoice, Record<Cue, CueFn>> = { orb: ORB, humanoid: HUMANOID };

// -- the living textures ----------------------------------------------------------------------

/** A state's texture, started at t0. level() moves it with the live sound (mic or voice). */
export class Bed {
  private readonly nodes: AudioScheduledSourceNode[] = [];
  private readonly out: GainNode;
  private readonly react: GainNode;
  private chatterTo = 0;

  constructor(private b: Bus, readonly voice: CueVoice, readonly mode: Exclude<Mode, 'idle'>, t0: number, peak: number) {
    const ctx = b.ctx;
    this.out = ctx.createGain();
    this.out.gain.setValueAtTime(0.0001, t0);
    this.out.gain.exponentialRampToValueAtTime(peak, t0 + 0.45);
    this.react = ctx.createGain();
    this.react.gain.value = 0.4;
    b.route(this.out, voice, mode === 'speaking' ? 0.1 : 0.45);
    const orb = voice === 'orb';
    const root = orb ? 110 : 55;
    if (mode === 'speaking') {
      // Under her voice: only below ~180 Hz, so it adds presence without covering words.
      this.osc(root, 'sine', 0.5, t0);
      this.osc(root * 1.5, 'sine', 0.25, t0);
      this.lfo(this.out.gain, 0.12, 0.05, t0);
      return;
    }
    if (mode === 'listening') {
      this.osc(root, orb ? 'sine' : 'sawtooth', orb ? 0.35 : 0.18, t0, orb ? undefined : 260);
      this.osc(root * 1.5 * 0.997, 'sine', 0.14, t0, undefined, undefined, -0.75); // detuned pair, wide
      this.osc(root * 1.5 * 1.003, 'sine', 0.14, t0, undefined, undefined, 0.75);
      this.osc(root * 2.005, 'sine', 0.1, t0, undefined, undefined, -0.4); // slow beats: it breathes
      this.osc(root * 1.995, 'sine', 0.1, t0, undefined, undefined, 0.4);
      // Upper harmonics: laptop speakers can't play the drone itself, but the ear hears it from these.
      this.osc(root * 4 * 0.998, 'triangle', 0.06, t0, 1400, undefined, -0.55);
      this.osc(root * 6 * 1.002, 'triangle', 0.035, t0, 1400, undefined, 0.55);
      const air = this.air(orb ? 2800 : 1400, 0.5, t0);
      this.lfo(air.gain, 0.22, 0.35, t0); // breathing
      air.connect(this.react);
      this.react.connect(this.out);
      if (orb) [2637, 3951].forEach((f) => this.osc(f, 'sine', 0.018, t0));
      return;
    }
    // processing: a pulsing heartbeat, a rising sweep, and data chatter
    const pulse = ctx.createGain();
    pulse.gain.value = 0.5;
    this.osc(root, 'sine', 0.45, t0, undefined, pulse);
    this.osc(root * 2 * 0.996, orb ? 'triangle' : 'sawtooth', 0.2, t0, orb ? undefined : 500, pulse, -0.8);
    this.osc(root * 2 * 1.004, orb ? 'triangle' : 'sawtooth', 0.2, t0, orb ? undefined : 500, pulse, 0.8);
    this.osc(root * 4, 'triangle', 0.2, t0, 1500, pulse, -0.3); // the pulse on laptop speakers too
    this.osc(root * 5.04, 'triangle', 0.12, t0, 1500, pulse, 0.3);
    this.osc(root * 3, 'sine', 0.16, t0, undefined, pulse);
    pulse.connect(this.out);
    this.lfo(pulse.gain, orb ? 4 : 3, 0.45, t0); // the beat of computation
    this.air(orb ? 1200 : 600, 0.35, t0, 4); // the sweep rises while she works
    this.chatter(t0, t0 + 0.4);
  }

  private osc(f: number, type: OscillatorType, gain: number, t0: number, cutoff?: number, into?: AudioNode, pan = 0): void {
    const ctx = this.b.ctx;
    const o = ctx.createOscillator();
    o.type = type;
    o.frequency.value = f;
    const g = ctx.createGain();
    g.gain.value = gain;
    o.connect(g);
    let head: AudioNode = g;
    if (cutoff) {
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = cutoff;
      g.connect(lp);
      head = lp;
    }
    if (pan) {
      const p = ctx.createStereoPanner();
      p.pan.value = pan;
      head.connect(p);
      head = p;
    }
    head.connect(into ?? this.out);
    o.start(t0);
    this.nodes.push(o);
  }

  /** Filtered noise: the "air" of the aura, its band slowly drifting. */
  private air(center: number, gain: number, t0: number, rise = 0): GainNode {
    const ctx = this.b.ctx;
    const n = this.b.noise();
    const bp = ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.Q.value = 1.6;
    bp.frequency.setValueAtTime(center, t0);
    if (rise) bp.frequency.exponentialRampToValueAtTime(center * rise, t0 + 8);
    this.lfo(bp.frequency, 0.07, center * 0.4, t0);
    const g = ctx.createGain();
    g.gain.value = gain * 0.12;
    n.connect(bp).connect(g);
    g.connect(this.out);
    n.start(t0, Math.random());
    this.nodes.push(n);
    return g;
  }

  private lfo(param: AudioParam, rate: number, depth: number, t0: number): void {
    const ctx = this.b.ctx;
    const o = ctx.createOscillator();
    o.frequency.value = rate;
    const d = ctx.createGain();
    d.gain.value = depth;
    o.connect(d).connect(param);
    o.start(t0);
    this.nodes.push(o);
  }

  /** Processing's data chatter, scheduled ahead up to *until* (call again to keep it going). */
  chatter(from: number, until: number): void {
    if (this.mode !== 'processing') return;
    let t = Math.max(from, this.chatterTo);
    const notes = PENTA[this.voice];
    while (t < until) {
      const f = notes[Math.floor(Math.random() * notes.length)];
      tone(this.b, this.voice, f, t, 0.045, {
        type: this.voice === 'orb' ? 'sine' : 'square',
        gain: this.voice === 'orb' ? 0.11 : 0.08,
        pan: (Math.random() < 0.5 ? -1 : 1) * (0.45 + Math.random() * 0.5),
        reverb: 0.5,
        cutoff: this.voice === 'humanoid' ? 2200 : undefined,
      });
      t += 0.07 + Math.random() * 0.13;
    }
    this.chatterTo = t;
  }

  level(x: number): void {
    this.react.gain.setTargetAtTime(0.4 + Math.min(1, Math.max(0, x)) * 1.6, this.b.ctx.currentTime, 0.08);
  }

  stop(t: number, fade = 0.35): void {
    this.out.gain.cancelScheduledValues(t);
    this.out.gain.setValueAtTime(Math.max(this.out.gain.value, 0.0001), t);
    this.out.gain.exponentialRampToValueAtTime(0.0001, t + fade);
    for (const n of this.nodes) n.stop(t + fade + 0.05);
    this.chatterTo = Infinity;
  }
}

export const BED_PEAK: Record<Exclude<Mode, 'idle'>, number> = { listening: 0.2, processing: 0.13, speaking: 0.1 };

// -- the player ------------------------------------------------------------------------------

/** The same moment reported twice (two sources) within this many ms plays once. */
const DEDUPE_MS: Record<Cue, number> = { listen: 600, process: 600, tick: 220, confirm: 2500, done: 2500, error: 1500, stop: 1500 };

export class Earcons {
  enabled = true;
  volume = 0.6; // 0..1
  private ctx: AudioContext | null = null;
  private bus: Bus | null = null;
  private bed: Bed | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private last: Partial<Record<Cue, number>> = {};

  constructor(private now: () => number = () => performance.now(), private make = () => new AudioContext()) {}

  unlock(): void {
    try {
      void this.context()?.resume().catch(() => undefined);
    } catch {
      /* no audio here */
    }
  }

  private context(): AudioContext | null {
    if (!this.ctx) {
      try {
        this.ctx = this.make();
      } catch {
        return null;
      }
    }
    return this.ctx;
  }

  private ready(): Bus | null {
    const ctx = this.context();
    if (!ctx) return null;
    if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined);
    if (!this.bus) this.bus = new Bus(ctx, 0.5);
    this.bus.master.gain.setTargetAtTime(0.5 * this.volume, ctx.currentTime, 0.05);
    return this.bus;
  }

  /** A moment. True if it played (on, audible, not a repeat of the same event). */
  play(cue: Cue, voice: CueVoice = 'orb'): boolean {
    if (!this.enabled || this.volume <= 0) return false;
    const t = this.now();
    if (t - (this.last[cue] ?? -Infinity) < DEDUPE_MS[cue]) return false;
    this.last[cue] = t;
    try {
      const b = this.ready();
      if (!b) return false;
      if (cue === 'stop') this.setMode('idle', voice, 0.08); // the kill switch silences the texture
      CUE_FNS[voice][cue](b, b.ctx.currentTime + 0.01);
      return true;
    } catch {
      return false;
    }
  }

  /** The living texture for a state ('idle' = none). Crossfades; repeating a mode is a no-op. */
  setMode(mode: Mode, voice: CueVoice = 'orb', fade = 0.35): void {
    if (!this.enabled || this.volume <= 0) mode = 'idle'; // sounds off: the texture goes too
    if (this.bus) this.bus.master.gain.setTargetAtTime(0.5 * this.volume, this.bus.ctx.currentTime, 0.05);
    const same = this.bed && this.bed.mode === mode && this.bed.voice === voice;
    if (same || (!this.bed && mode === 'idle')) return;
    try {
      const b = this.ready();
      if (!b) return;
      const t = b.ctx.currentTime;
      this.bed?.stop(t, fade);
      this.bed = null;
      if (this.timer) clearInterval(this.timer);
      this.timer = null;
      if (mode === 'idle' || !this.enabled || this.volume <= 0) return;
      const bed = new Bed(b, voice, mode, t + 0.01, BED_PEAK[mode]);
      this.bed = bed;
      if (mode === 'processing') this.timer = setInterval(() => bed.chatter(b.ctx.currentTime, b.ctx.currentTime + 0.4), 200);
    } catch {
      /* sound is a nicety: never in the way */
    }
  }

  get mode(): Mode {
    return this.bed?.mode ?? 'idle';
  }

  /** The live sound level (0..1): the listening aura answers your voice. */
  level(x: number): void {
    this.bed?.level(x);
  }
}

/** A desktop-app voice state change -> the moment it deserves (or null). */
export function cueForDesktop(prev: string, next: string): Cue | null {
  if (next === prev) return null;
  if ((next === 'hearing' || next === 'follow') && prev !== 'hearing' && prev !== 'follow') return 'listen';
  if (next === 'thinking') return 'process';
  if (next === 'error') return 'error';
  return null;
}

/** The desktop app's state -> the texture. Not while its mic takes your command: it has no
 * echo cancelling, and a texture there could keep it from hearing that you stopped talking. */
export function modeForDesktop(state: string): Mode {
  return state === 'thinking' ? 'processing' : 'idle';
}
