// EDITH's core: a holographic reactor of rings drawn on a 2D canvas (no WebGL needed).
// Every ring reports something: what she hears, how hard she's thinking, whether she has
// locked on to a task.
//   standby   dim, slow drift
//   wake      the outer brackets swing in
//   listening the tick scale lights with your voice; the level arc follows it
//   thinking  the segment ring sweeps and the spokes turn (faster for harder questions)
//   acting    the four brackets lock on the cardinal points, the hex core fills: she's driving the PC
//   speaking  rings ripple out with her voice; the level arc follows it
//   success   one bright ring expands outward
//   error     red, with a short jitter

import type { OrbState } from './orbStates';

const INK = '214,243,255';
const DANGER = '255,77,77';

const SPIN: Record<OrbState, number> = {
  idle: 0.06, wake: 0.5, listen: 0.2, easy: 0.8, normal: 1.2, hard: 1.8, tool: 1.0, speak: 0.35, success: 0.35, error: 0.2,
};

function rgb(hex: string): string {
  const n = parseInt(hex.replace('#', ''), 16);
  return `${(n >> 16) & 255},${(n >> 8) & 255},${n & 255}`;
}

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
  private lastT = 0;
  private spin = 0;
  private spinV = SPIN.idle;
  private dim = 0.5;
  private lock = 0;
  private lockV = 0;
  private err = 0;
  private flash = 0;
  private ripples: number[] = [];
  private rippleAt = 0;
  private lvl = 0;
  private prev: OrbState = 'idle';
  private wakeKick = 0;
  private skip = 0;
  private readonly calm =
    typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0.2 : 1;

  draw(g: CanvasRenderingContext2D, size: number, f: CoreFrame): void {
    const t = f.t / 1000;
    const dt = this.lastT ? Math.min(0.1, t - this.lastT) : 0;
    this.lastT = t;
    const s = f.state;
    if (s !== this.prev) {
      if (s === 'success') this.flash = 0.001;
      if (s === 'wake') this.wakeKick = 1;
      if (s === 'error') this.err = 1;
      this.prev = s;
    }

    // Standby barely changes: a third of the frame rate (the loop keeps running for voice detection).
    const quiet =
      s === 'idle' && !f.acting && this.flash === 0 && this.ripples.length === 0 && Math.abs(this.lock - (f.acting ? 1 : 0)) < 0.01;
    if (quiet && (this.skip = (this.skip + 1) % 3) !== 0) return;
    const step = quiet ? dt * 3 : dt;
    const k = (rate: number) => Math.min(1, step * rate);
    const motion = this.calm * (f.still && s === 'idle' ? 0 : 1);

    this.spinV += (SPIN[s] - this.spinV) * k(3);
    this.spin += step * this.spinV * motion;
    this.dim += ((s === 'idle' && !f.acting ? 0.55 : 1) - this.dim) * k(2.5);
    this.lvl += ((s === 'listen' || s === 'speak' ? Math.min(1, f.level * 1.4) : 0) - this.lvl) * k(10);
    const lockTarget = s === 'tool' || f.acting ? 1 : s === 'wake' ? 0.5 : 0;
    this.lockV += ((lockTarget - this.lock) * 90 - this.lockV * 13) * step * (this.calm < 1 ? 0.5 : 1);
    this.lock += this.lockV * step;
    this.err = Math.max(0, this.err - step * 0.8);
    this.wakeKick = Math.max(0, this.wakeKick - step * 2.2);
    if (this.flash > 0) {
      this.flash += step / 0.8;
      if (this.flash >= 1) this.flash = 0;
    }
    if (s === 'speak' && f.level > 0.18 && t - this.rippleAt > 0.34 / Math.max(0.5, f.level * 2)) {
      this.rippleAt = t;
      this.ripples.push(0);
    }
    this.ripples = this.ripples.map((r) => r + step / 1.2).filter((r) => r < 1);

    const c = size / 2;
    const R = size * 0.36;
    const A = this.err > 0.05 ? DANGER : rgb(f.accent);
    const ink = (a: number) => `rgba(${INK},${a * this.dim})`;
    const acc = (a: number) => `rgba(${A},${a * this.dim})`;
    const jitter = this.err > 0.05 ? (Math.random() - 0.5) * 3 * this.err : 0;
    const TAU = Math.PI * 2;
    const thinking = s === 'easy' || s === 'normal' || s === 'hard' || s === 'tool';

    g.clearRect(0, 0, size, size);
    g.save();
    g.translate(c + jitter, c);
    g.lineCap = 'butt';

    // 1. Inner glass: a dark disc with a soft lit edge, so the rings sit on something
    const glass = g.createRadialGradient(0, 0, R * 0.1, 0, 0, R * 0.66);
    glass.addColorStop(0, `rgba(${A},${0.16 * this.dim})`);
    glass.addColorStop(0.7, `rgba(4,18,32,${0.55 * this.dim})`);
    glass.addColorStop(1, `rgba(${A},${0.1 * this.dim})`);
    g.fillStyle = glass;
    g.beginPath();
    g.arc(0, 0, R * 0.64, 0, TAU);
    g.fill();

    // 2. Outer brackets: four 36° arcs that drift, then lock on the cardinal points
    const swing = (1 - Math.max(0, Math.min(1, this.lock))) * (this.spin * 0.25 + this.wakeKick * 0.8);
    const rb = R * (1.2 - this.lock * 0.04);
    g.lineWidth = this.lock > 0.6 ? 3 : 2;
    g.strokeStyle = this.lock > 0.6 ? acc(1) : acc(0.55);
    for (let q = 0; q < 4; q++) {
      const mid = (q * Math.PI) / 2 - Math.PI / 4 + swing;
      g.beginPath();
      g.arc(0, 0, rb, mid - 0.32, mid + 0.32);
      g.stroke();
    }

    // 3. Tick scale: 180 ticks, every 15th long; listening lights a travelling wave
    const hear = s === 'listen' ? this.lvl : 0;
    for (let i = 0; i < 180; i++) {
      const a = (i / 180) * TAU - Math.PI / 2;
      const long = i % 15 === 0;
      const wave = Math.max(0, Math.sin(i * 0.35 - t * 7));
      const r0 = R * 1.06;
      const r1 = r0 + (long ? 10 : 4) + hear * 12 * wave;
      g.strokeStyle = hear * wave > 0.15 ? acc(0.4 + hear * wave * 0.6) : ink(long ? 0.45 : 0.18);
      g.lineWidth = long ? 1.5 : 1;
      g.beginPath();
      g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0);
      g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
      g.stroke();
    }

    // 4. Segment ring: 36 thick segments; thinking sends a bright run round it
    const seg = TAU / 36;
    const head = ((this.spin * 1.7) % TAU + TAU) % TAU;
    for (let i = 0; i < 36; i++) {
      const a0 = i * seg + this.spin * 0.3;
      let hot = 0;
      if (thinking) {
        const d = ((head - i * seg) % TAU + TAU) % TAU;
        hot = Math.max(0, 1 - d / (seg * 7));
      }
      g.strokeStyle = hot > 0 ? acc(0.3 + hot * 0.7) : acc(i % 3 === 0 ? 0.42 : 0.2);
      g.lineWidth = hot > 0.5 ? 8 : 6;
      g.beginPath();
      g.arc(0, 0, R * 0.94, a0, a0 + seg * 0.78);
      g.stroke();
    }

    // 5. Thin counter-rotating ring with three gaps
    g.lineWidth = 1.5;
    g.strokeStyle = ink(0.35);
    for (let j = 0; j < 3; j++) {
      const a0 = -this.spin * 0.6 + (j * TAU) / 3;
      g.beginPath();
      g.arc(0, 0, R * 0.84, a0, a0 + TAU / 3 - 0.35);
      g.stroke();
    }

    // 6. Level arc: your voice while listening, hers while speaking
    if (this.lvl > 0.02) {
      g.lineWidth = 4;
      g.strokeStyle = acc(0.95);
      g.beginPath();
      g.arc(0, 0, R * 0.76, -Math.PI / 2, -Math.PI / 2 + TAU * this.lvl);
      g.stroke();
    }
    g.lineWidth = 1;
    g.strokeStyle = ink(0.12);
    g.beginPath();
    g.arc(0, 0, R * 0.76, 0, TAU);
    g.stroke();

    // 7. Ripples with her voice
    for (const r of this.ripples) {
      g.strokeStyle = acc(0.6 * (1 - r));
      g.lineWidth = 1.5;
      g.beginPath();
      g.arc(0, 0, R * (0.66 + r * 0.5), 0, TAU);
      g.stroke();
    }

    // 8. Spokes between the inner rings: they turn while she thinks
    g.strokeStyle = acc(thinking ? 0.8 : 0.35);
    g.lineWidth = 2;
    for (let i = 0; i < 12; i++) {
      const a = (i * TAU) / 12 + (thinking ? this.spin * 0.9 : 0);
      g.beginPath();
      g.moveTo(Math.cos(a) * R * 0.44, Math.sin(a) * R * 0.44);
      g.lineTo(Math.cos(a) * R * 0.54, Math.sin(a) * R * 0.54);
      g.stroke();
    }
    g.lineWidth = 1;
    g.strokeStyle = ink(0.3);
    for (const rr of [0.42, 0.56]) {
      g.beginPath();
      g.arc(0, 0, R * rr, 0, TAU);
      g.stroke();
    }

    // 9. Hex core with EDITH's triangle: outlined in standby, lit when she acts
    const hx = R * 0.27;
    const lit = Math.max(0, Math.min(1, (this.lock - 0.4) * 1.8));
    g.beginPath();
    for (let v = 0; v < 6; v++) {
      const a = (v * TAU) / 6 + Math.PI / 6;
      if (v === 0) g.moveTo(Math.cos(a) * hx, Math.sin(a) * hx);
      else g.lineTo(Math.cos(a) * hx, Math.sin(a) * hx);
    }
    g.closePath();
    g.fillStyle = `rgba(${A},${(0.08 + lit * 0.25) * this.dim})`;
    g.fill();
    g.lineWidth = 2;
    g.strokeStyle = acc(0.9);
    g.shadowColor = `rgba(${A},${0.8 * this.dim})`;
    g.shadowBlur = 12 + lit * 10;
    g.stroke();
    const tri = R * 0.11 * (1 + (s === 'speak' ? this.lvl * 0.25 : 0));
    g.beginPath();
    for (let v = 0; v < 3; v++) {
      const a = -Math.PI / 2 + (v * TAU) / 3;
      if (v === 0) g.moveTo(Math.cos(a) * tri, Math.sin(a) * tri);
      else g.lineTo(Math.cos(a) * tri, Math.sin(a) * tri);
    }
    g.closePath();
    g.lineWidth = 2;
    g.stroke();
    if (lit > 0) {
      g.fillStyle = acc(0.35 + lit * 0.6);
      g.fill();
    }
    g.shadowBlur = 0;

    // 10. Success: one ring outward
    if (this.flash > 0) {
      const p = this.flash;
      g.strokeStyle = `rgba(${INK},${0.85 * (1 - p)})`;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(0, 0, R * (0.9 + p * 0.45), 0, TAU);
      g.stroke();
    }
    g.restore();
  }
}
