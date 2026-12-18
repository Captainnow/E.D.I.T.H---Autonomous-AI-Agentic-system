import { afterEach, describe, expect, it, vi } from 'vitest';
import { Bus, CUE_FNS, Earcons, cueForDesktop, modeForDesktop, type Cue } from './earcons';

/**
 * A stand-in AudioContext. Every node takes any setting and any AudioParam call, and
 * the log counts what was built, started and stopped, plus every frequency scheduled.
 */
function fakeContext() {
  const log = { oscillators: 0, started: 0, stopped: 0, freqs: [] as number[] };
  const param = (name: string): unknown => {
    const p: Record<string, unknown> = {};
    const record = (v: unknown) => {
      if (name === 'frequency' && typeof v === 'number') log.freqs.push(Math.round(v));
    };
    return new Proxy(p, {
      get(t, k) {
        if (k === 'value') return t.value ?? 0;
        return (v: unknown) => {
          record(v);
          return t;
        };
      },
      set(t, k, v) {
        if (k === 'value') record(v);
        t[k as string] = v;
        return true;
      },
    });
  };
  const node = (kind: string): unknown => {
    if (kind === 'osc') log.oscillators++;
    const store: Record<string, unknown> = {};
    return new Proxy(store, {
      get(t, k) {
        if (k in t) return t[k as string];
        if (k === 'connect') return (n: unknown) => n;
        if (k === 'disconnect') return () => undefined;
        if (k === 'start') return () => void log.started++;
        if (k === 'stop') return () => void log.stopped++;
        if (k === 'then') return undefined; // not a promise
        const p = param(k as string); // gain, frequency, pan, Q, threshold ...
        t[k as string] = p;
        return p;
      },
      set(t, k, v) {
        t[k as string] = v;
        return true;
      },
    });
  };
  const base: Record<string, unknown> = {
    state: 'running',
    get currentTime() {
      return Date.now() / 1000; // the audio clock runs with the (fake) timers
    },
    sampleRate: 8000,
    destination: {},
    resume: () => Promise.resolve(),
    createBuffer: (ch: number, len: number, sr: number) => ({
      numberOfChannels: ch,
      length: len,
      sampleRate: sr,
      getChannelData: () => new Float32Array(len),
    }),
    createOscillator: () => node('osc'),
  };
  const ctx = new Proxy(base, {
    get(t, k) {
      if (k in t) return t[k as string];
      if (typeof k === 'string' && k.startsWith('create')) return () => node(k);
      return undefined;
    },
  });
  return { ctx: ctx as unknown as AudioContext, log };
}

const ALL: Cue[] = ['listen', 'process', 'tick', 'confirm', 'done', 'error', 'stop'];

afterEach(() => vi.useRealTimers());

describe('earcons: the moments', () => {
  it('every cue sounds in both looks', () => {
    for (const voice of ['orb', 'humanoid'] as const)
      for (const cue of ALL) {
        const { ctx, log } = fakeContext();
        CUE_FNS[voice][cue](new Bus(ctx, 0.5), 0);
        expect(log.started, `${voice} ${cue}`).toBeGreaterThan(0);
        expect(log.stopped, `${voice} ${cue} ends`).toBeGreaterThanOrEqual(log.started);
      }
  });

  it('orb and humanoid are two different characters', () => {
    for (const cue of ['listen', 'confirm', 'done', 'error', 'stop'] as const) {
      const a = fakeContext();
      const b = fakeContext();
      CUE_FNS.orb[cue](new Bus(a.ctx, 0.5), 0);
      CUE_FNS.humanoid[cue](new Bus(b.ctx, 0.5), 0);
      expect(a.log.freqs, cue).not.toEqual(b.log.freqs);
    }
  });

  it('plays a cue, and one event reported twice plays once', () => {
    let t = 0;
    const { ctx } = fakeContext();
    const e = new Earcons(() => t, () => ctx);
    expect(e.play('done', 'orb')).toBe(true);
    t = 1000;
    expect(e.play('done', 'orb')).toBe(false); // the same task, from the server feed
    t = 9000;
    expect(e.play('done', 'humanoid')).toBe(true);
  });

  it('is silent when switched off or at zero volume', () => {
    const { ctx, log } = fakeContext();
    const e = new Earcons(() => 0, () => ctx);
    e.enabled = false;
    expect(e.play('listen')).toBe(false);
    e.enabled = true;
    e.volume = 0;
    expect(e.play('listen')).toBe(false);
    expect(log.started).toBe(0);
  });

  it('never throws without audio', () => {
    const e = new Earcons(() => 0, () => {
      throw new Error('no AudioContext');
    });
    expect(e.play('stop')).toBe(false);
    expect(() => e.setMode('processing')).not.toThrow();
    expect(() => e.level(0.5)).not.toThrow();
    expect(() => e.unlock()).not.toThrow();
  });
});

describe('earcons: the living aura', () => {
  it('starts a texture once, crossfades, and goes quiet on idle', () => {
    const { ctx, log } = fakeContext();
    const e = new Earcons(() => 0, () => ctx);
    e.setMode('listening', 'orb');
    expect(e.mode).toBe('listening');
    const built = log.started;
    expect(built).toBeGreaterThan(0);
    e.setMode('listening', 'orb'); // the poll repeats it: no new sound
    expect(log.started).toBe(built);
    e.setMode('listening', 'humanoid'); // the look changed: her own texture
    expect(log.started).toBeGreaterThan(built);
    e.setMode('idle');
    expect(e.mode).toBe('idle');
    expect(log.stopped).toBeGreaterThanOrEqual(log.started);
  });

  it('processing chatters while it lasts, and stops with it', () => {
    vi.useFakeTimers();
    const { ctx, log } = fakeContext();
    const e = new Earcons(() => 0, () => ctx);
    e.setMode('processing', 'humanoid');
    const before = log.started;
    vi.advanceTimersByTime(600);
    expect(log.started).toBeGreaterThan(before);
    e.setMode('idle');
    const after = log.started;
    vi.advanceTimersByTime(1000);
    expect(log.started).toBe(after);
  });

  it('the kill switch cue silences the texture', () => {
    const { ctx } = fakeContext();
    const e = new Earcons(() => 0, () => ctx);
    e.setMode('processing');
    e.play('stop');
    expect(e.mode).toBe('idle');
  });

  it('turning sounds off ends a texture already playing', () => {
    const { ctx, log } = fakeContext();
    const e = new Earcons(() => 0, () => ctx);
    e.setMode('speaking');
    e.enabled = false;
    e.setMode('speaking');
    expect(e.mode).toBe('idle');
    const n = log.started;
    e.setMode('listening');
    expect(log.started).toBe(n);
  });
});

describe('earcons: the desktop app', () => {
  it('maps its voice states to cues', () => {
    expect(cueForDesktop('idle', 'hearing')).toBe('listen');
    expect(cueForDesktop('standby', 'follow')).toBe('listen');
    expect(cueForDesktop('hearing', 'follow')).toBeNull(); // still listening
    expect(cueForDesktop('hearing', 'thinking')).toBe('process');
    expect(cueForDesktop('thinking', 'error')).toBe('error');
    expect(cueForDesktop('thinking', 'speaking')).toBeNull(); // her voice says enough
    expect(cueForDesktop('idle', 'idle')).toBeNull();
  });

  it('gives it the working aura only, never under its open mic', () => {
    expect(modeForDesktop('thinking')).toBe('processing');
    for (const s of ['idle', 'hearing', 'follow', 'speaking', 'error']) expect(modeForDesktop(s)).toBe('idle');
  });
});
