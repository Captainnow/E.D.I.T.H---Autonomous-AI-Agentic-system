// EDITH's core: a ring of interlaced light ribbons around a dark centre, on a 2D canvas (no WebGL).
// Each ribbon is a sheet of thin lines between two bent loops, so it folds and brightens where the
// loops cross. The bloom is the same picture drawn small and scaled back up, which costs almost nothing.
//   standby   dim, slow drift
//   wake      the ribbons flare open once
//   listening the ribbons and the tick scale move with your voice
//   thinking  the ribbons turn (faster for harder questions) and the glints light up
//   acting    the ribbons pull tight and four marks lock on: she's driving the PC
//   speaking  the ribbons swell and rings ripple out with her voice
//   success   one bright ring expands outward
//   error     red, with a short jitter

import type { OrbState } from './orbStates';

/** The default theme colour; it keeps the full blue, violet and amber palette. */
export const ORB_BLUE = '#8ea2ff';

const TAU = Math.PI * 2;
const SEG = 64;
/** The ribbons are drawn at most this many pixels wide, then enlarged: they are soft anyway. */
const ART = 480;
const COS = Array.from({ length: SEG + 1 }, (_, i) => Math.cos((i / SEG) * TAU));
const SIN = Array.from({ length: SEG + 1 }, (_, i) => Math.sin((i / SEG) * TAU));

const SPIN: Record<OrbState, number> = {
  idle: 0.09, wake: 0.6, listen: 0.2, easy: 0.7, normal: 1.1, hard: 1.8, tool: 0.9, speak: 0.35, success: 0.35, error: 0.15,
};

type RGB = readonly [number, number, number];
type Palette = { deep: RGB; mid: RGB; light: RGB; thread: RGB; glint: RGB };

const REFERENCE: Palette = { deep: [38, 44, 255], mid: [112, 84, 255], light: [196, 178, 255], thread: [214, 138, 70], glint: [255, 206, 104] };
const FAULT: Palette = { deep: [190, 10, 24], mid: [255, 60, 60], light: [255, 200, 190], thread: [255, 110, 70], glint: [255, 160, 120] };

const mix = (a: RGB, b: RGB, k: number): RGB => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
const css = (c: RGB, a: number) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${Math.max(0, a).toFixed(3)})`;

export function paletteFor(accent: string): Palette {
  if (accent.toLowerCase() === ORB_BLUE) return REFERENCE;
  const n = parseInt(accent.replace('#', ''), 16);
  const c: RGB = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return { deep: mix(c, [0, 0, 0], 0.35), mid: c, light: mix(c, [255, 255, 255], 0.72), thread: REFERENCE.thread, glint: REFERENCE.glint };
}

/** One edge of a ribbon: an ellipse, turned and pushed off centre. */
type Loop = { e: number; turn: number; r: number; dx: number; dy: number };
type Ribbon = { a: Loop; b: Loop; lines: number; speed: number; tone: 'deep' | 'mid' | 'thread'; alpha: number; lit: number };

const RIBBONS: readonly Ribbon[] = [
  { a: { e: 0.06, turn: 0.3, r: 1.02, dx: 0, dy: 0.03 }, b: { e: 0.1, turn: 0.95, r: 1.2, dx: 0.02, dy: 0.07 }, lines: 11, speed: 0.55, tone: 'deep', alpha: 0.38, lit: 1.7 },
  { a: { e: 0.1, turn: 1.25, r: 0.98, dx: -0.03, dy: 0 }, b: { e: 0.05, turn: 1.7, r: 1.1, dx: 0.02, dy: 0.02 }, lines: 10, speed: -0.42, tone: 'mid', alpha: 0.4, lit: 3.4 },
  { a: { e: 0.13, turn: 2.3, r: 1.0, dx: 0.03, dy: -0.01 }, b: { e: 0.09, turn: 2.62, r: 1.08, dx: 0, dy: 0.03 }, lines: 8, speed: 0.36, tone: 'mid', alpha: 0.44, lit: 0.4 },
  { a: { e: 0.19, turn: 0.75, r: 0.97, dx: 0, dy: 0.01 }, b: { e: 0.17, turn: 0.86, r: 1.0, dx: 0.01, dy: 0.02 }, lines: 4, speed: -0.3, tone: 'thread', alpha: 0.42, lit: 5.2 },
];

// Glints: small amber lights along the lower inside of the ring.
const GLINTS = Array.from({ length: 26 }, (_, i) => {
  const side = i % 2 ? 1 : -1;
  const n = (k: number) => ((Math.sin(i * 91.7 + k * 37.3) * 43758.5) % 1 + 1) % 1;
  const a = Math.PI / 2 - side * (0.62 + n(1) * 0.95);
  return { a, r: 0.6 + n(2) * 0.27, s: 0.6 + n(3) * 1.1, p: n(4) * TAU };
});

export type CoreFrame = {
  /** performance.now() in ms */
  t: number;
  state: OrbState;
  /** voice level 0..1 (yours while listening, hers while speaking) */
  level: number;
  /** a task or Pilot is running: stay locked on between tool calls */
  acting: boolean;
  accent: string;
  /** ambient motion paused by the user (the dock's pause button) */
  still?: boolean;
};

export class HoloCore {
  private lastT = -1;
  private spin = 0;
  private spinV = SPIN.idle;
  private dim = 0.6;
  private lock = 0;
  private lockV = 0;
  private err = 0;
  private flash = 0;
  private open = 0;
  private busy = 0;
  private ripples: number[] = [];
  private rippleAt = 0;
  private lvl = 0;
  private prev: OrbState = 'idle';
  private art: CanvasRenderingContext2D | null = null;
  private small: CanvasRenderingContext2D | null = null;
  private readonly calm =
    typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0.2 : 1;

  draw(g: CanvasRenderingContext2D, size: number, f: CoreFrame): void {
    const t = f.t / 1000;
    const s = f.state;
    // The page's loop runs at the screen's rate for voice detection; the drawing needs 30 frames
    // a second at most, and standby 15.
    const since = this.lastT < 0 ? 1 : t - this.lastT;
    const quiet = s === 'idle' && !f.acting && this.flash === 0 && this.ripples.length === 0;
    if (since < (quiet ? 0.064 : 0.03) && s === this.prev) return;
    this.lastT = t;
    const step = Math.min(0.1, since);

    if (s !== this.prev) {
      if (s === 'success') this.flash = 0.001;
      if (s === 'wake') this.open = 1;
      if (s === 'error') this.err = 1;
      this.prev = s;
    }
    const k = (rate: number) => Math.min(1, step * rate);
    const thinking = s === 'easy' || s === 'normal' || s === 'hard' || s === 'tool';
    this.spinV += (SPIN[s] - this.spinV) * k(3);
    this.spin += step * this.spinV * this.calm * (f.still ? 0 : 1);
    this.dim += ((s === 'idle' && !f.acting ? 0.72 : 1) - this.dim) * k(2.5);
    this.lvl += ((s === 'listen' || s === 'speak' ? Math.min(1, f.level * 1.4) : 0) - this.lvl) * k(12);
    this.busy += ((thinking || f.acting ? 1 : 0) - this.busy) * k(4);
    const lockTarget = s === 'tool' || f.acting ? 1 : 0;
    this.lockV += ((lockTarget - this.lock) * 70 - this.lockV * 13) * step;
    this.lock = Math.max(-0.2, Math.min(1.2, this.lock + this.lockV * step));
    this.err = Math.max(0, this.err - step * 0.45);
    this.open = Math.max(0, this.open - step * 1.6);
    if (this.flash > 0) {
      this.flash += step / 0.8;
      if (this.flash >= 1) this.flash = 0;
    }
    if (s === 'speak' && this.calm === 1 && f.level > 0.18 && t - this.rippleAt > 0.34 / Math.max(0.5, f.level * 2)) {
      this.rippleAt = t;
      this.ripples.push(0);
    }
    this.ripples = this.ripples.map((r) => r + step / 1.2).filter((r) => r < 1);

    const pal = this.err > 0.05 ? FAULT : paletteFor(f.accent);
    const R = size * 0.315;
    const dim = this.dim;
    const jitter = this.err > 0.6 ? (Math.random() - 0.5) * 6 * (this.err - 0.6) * this.calm : 0;

    // Pool, ribbons and glints go on their own small canvas; that and its bloom are laid on the page's.
    const px = Math.min(ART, Math.round(size * g.getTransform().a));
    this.art ??= document.createElement('canvas').getContext('2d');
    this.small ??= document.createElement('canvas').getContext('2d');
    if (!this.art || !this.small) return;
    const h = this.art;
    if (h.canvas.width !== px) h.canvas.width = h.canvas.height = px;
    const fit = px / size;
    h.setTransform(fit, 0, 0, fit, 0, 0);
    h.globalCompositeOperation = 'source-over';
    h.clearRect(0, 0, size, size);
    h.translate(size / 2, size / 2);
    h.globalCompositeOperation = 'lighter';
    h.lineJoin = 'round';

    // The light pooled in the lower inside of the ring
    const pool = h.createRadialGradient(0, -R * 0.42, R * 0.86, 0, -R * 0.3, R * 1.42);
    pool.addColorStop(0, css(pal.deep, 0));
    pool.addColorStop(0.45, css(pal.deep, 0.5 * dim));
    pool.addColorStop(0.85, css(mix(pal.deep, pal.light, 0.25), 0.66 * dim));
    pool.addColorStop(1, css(pal.deep, 0.1 * dim));
    h.fillStyle = pool;
    h.beginPath();
    h.arc(0, R * 0.03, R * 1.03, 0, TAU);
    h.fill();

    for (const rb of RIBBONS) this.ribbon(h, R, rb, pal, dim, t);

    // Glints: brighter while she works
    for (const q of GLINTS) {
      const tw = 0.55 + 0.45 * Math.sin(q.p + this.spin * 9);
      const a = q.a + Math.sin(this.spin * 0.8 + q.p) * 0.05;
      h.fillStyle = css(pal.glint, (0.3 + 0.6 * this.busy + 0.3 * this.lvl) * tw + 0.12);
      h.beginPath();
      h.arc(Math.cos(a) * R * q.r, Math.sin(a) * R * q.r, q.s * (size / 420), 0, TAU);
      h.fill();
    }

    g.clearRect(0, 0, size, size);
    g.save();
    g.translate(size / 2 + jitter, size / 2);
    g.globalCompositeOperation = 'lighter';
    g.imageSmoothingQuality = 'medium';
    g.drawImage(h.canvas, -size / 2, -size / 2, size, size);
    this.bloom(g, h.canvas, this.small, size);
    this.scale(g, R, pal, dim, t, s === 'listen' ? this.lvl : 0);

    for (const r of this.ripples) {
      g.strokeStyle = css(pal.mid, 0.55 * (1 - r));
      g.lineWidth = 1.5;
      g.beginPath();
      g.arc(0, 0, R * (1.2 + r * 0.42), 0, TAU);
      g.stroke();
    }
    if (this.flash > 0) {
      g.strokeStyle = css(pal.light, 0.9 * (1 - this.flash));
      g.lineWidth = 2;
      g.beginPath();
      g.arc(0, 0, R * (1.1 + this.flash * 0.5), 0, TAU);
      g.stroke();
    }
    g.restore();
  }

  private ribbon(g: CanvasRenderingContext2D, R: number, rb: Ribbon, pal: Palette, dim: number, t: number): void {
    const tight = Math.max(0, this.lock);
    const turn = this.spin * rb.speed;
    const swell = 1 + this.lvl * 0.05 + this.open * 0.09 - tight * 0.02;
    const wave = this.lvl * 0.055 * this.calm;
    const ax: number[] = [], ay: number[] = [], bx: number[] = [], by: number[] = [];
    const edge = (l: Loop, off: number, xs: number[], ys: number[]) => {
      const e = l.e * (1 - tight * 0.55) + this.open * 0.06;
      const rot = l.turn + turn + off;
      const c = Math.cos(rot);
      const n = Math.sin(rot);
      const r = R * l.r * swell;
      for (let i = 0; i <= SEG; i++) {
        const th = (i / SEG) * TAU;
        const bump = 1 + wave * Math.sin(th * 5 + t * 6 + off * 9) + 0.012 * Math.sin(th * 3 + turn * 2);
        const x = COS[i] * r * (1 + e) * bump;
        const y = SIN[i] * r * (1 - e) * bump;
        xs.push(x * c - y * n + l.dx * R);
        ys.push(x * n + y * c + l.dy * R);
      }
    };
    edge(rb.a, 0, ax, ay);
    edge(rb.b, Math.sin(this.spin * 0.6 + rb.lit) * 0.16, bx, by);

    // The light travels round the ribbon: bright on one side, nearly out on the other
    const main = rb.tone === 'thread' ? pal.thread : rb.tone === 'deep' ? pal.deep : pal.mid;
    const lights = (hot: RGB, a: number) => {
      const c = g.createConicGradient(rb.lit + turn * 1.4, 0, 0);
      c.addColorStop(0, css(hot, a));
      c.addColorStop(0.2, css(main, a * 0.75));
      c.addColorStop(0.42, css(main, a * 0.3));
      c.addColorStop(0.62, css(hot, a * 0.8));
      c.addColorStop(0.82, css(main, a * 0.42));
      c.addColorStop(1, css(hot, a));
      return c;
    };
    const boost = dim * (1 + this.lvl * 0.25 + this.open * 0.5);
    const body = lights(rb.tone === 'thread' ? pal.glint : mix(main, pal.light, 0.12), rb.alpha * boost);
    const rim = lights(rb.tone === 'thread' ? pal.glint : pal.light, (rb.tone === 'thread' ? 0.4 : 0.6) * boost);
    for (let j = 0; j < rb.lines; j++) {
      const u = j / (rb.lines - 1);
      const last = j === 0 || j === rb.lines - 1;
      g.strokeStyle = last ? rim : body;
      g.lineWidth = last ? R * 0.012 : R * 0.021;
      g.beginPath();
      for (let i = 0; i <= SEG; i++) {
        const x = ax[i] + (bx[i] - ax[i]) * u;
        const y = ay[i] + (by[i] - ay[i]) * u;
        if (i === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();
    }
  }

  /** The same picture on a tiny canvas, laid back enlarged: a soft glow. */
  private bloom(g: CanvasRenderingContext2D, art: HTMLCanvasElement, q: CanvasRenderingContext2D, size: number): void {
    const w = 56;
    if (q.canvas.width !== w) q.canvas.width = q.canvas.height = w;
    q.filter = 'blur(1.6px)'; // on 56 px this is nearly free, and hides the enlarged pixels
    q.clearRect(0, 0, w, w);
    q.drawImage(art, 0, 0, w, w);
    const big = size * 1.06;
    g.globalAlpha = 0.95;
    g.drawImage(q.canvas, -big / 2, -big / 2, big, big);
    g.globalAlpha = 1;
  }

  /** The fine scale around the ring: your voice lights it, a running task puts four marks on it. */
  private scale(g: CanvasRenderingContext2D, R: number, pal: Palette, dim: number, t: number, hear: number): void {
    const r0 = R * 1.44;
    g.lineWidth = 1;
    for (let i = 0; i < 120; i++) {
      const a = (i / 120) * TAU - Math.PI / 2;
      const long = i % 10 === 0;
      const w = hear * Math.max(0, Math.sin(i * 0.42 - t * 7));
      g.strokeStyle = css(w > 0.12 ? pal.light : pal.mid, (long ? 0.55 : 0.26) * dim + w);
      const r1 = r0 + R * (long ? 0.045 : 0.02) + w * R * 0.09;
      g.beginPath();
      g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0);
      g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
      g.stroke();
    }
    const lock = Math.min(1, Math.max(0, this.lock));
    if (lock > 0.02) {
      g.strokeStyle = css(pal.glint, lock);
      g.lineWidth = 2.5;
      for (let q = 0; q < 4; q++) {
        const mid = (q * Math.PI) / 2 + (1 - lock) * 0.9;
        g.beginPath();
        g.arc(0, 0, R * 1.38, mid - 0.2, mid + 0.2);
        g.stroke();
      }
    }
  }
}
