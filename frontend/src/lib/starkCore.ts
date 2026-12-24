// EDITH's core in the Stark Lens world: a targeting reticle drawn on a 2D canvas.
// Lens-white hairlines are the instrument; the accent (Stark gold by default) is what is live.
//   standby   dim, nearly still
//   wake      the brackets snap in from wide
//   listening the outer scale lights up with your voice
//   thinking  the segment ring spins and a scan line sweeps (faster for harder questions)
//   acting    the brackets lock tight on the centre and the triangle fills: she is driving the PC
//   speaking  ripples leave the inner arcs with her voice
//   success   one bright ring expands outward
//   error     red, with a short jitter

import type { OrbState } from './orbStates';

const INK = '242,238,230';
const DANGER = '255,75,62';

const SPIN: Record<OrbState, number> = {
  idle: 0.05, wake: 0.4, listen: 0.16, easy: 0.7, normal: 1.1, hard: 1.7, tool: 0.9, speak: 0.3, success: 0.3, error: 0.2,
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
  /** a task or Pilot is running: lock on even between tool calls */
  acting: boolean;
  accent: string;
};

export class StarkCore {
  private lastT = 0;
  private spin = 0;
  private spinV = SPIN.idle;
  private dim = 0.4;
  private lock = 0; // 0 open … 1 locked (spring)
  private lockV = 0;
  private err = 0;
  private flash = 0; // success ring progress, 0 = none
  private ripples: number[] = []; // 0..1 progress of each ripple
  private rippleAt = 0;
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

    // Standby changes slowly: draw it at a third of the frame rate (the loop keeps running for voice detection).
    const quiet = s === 'idle' && !f.acting && this.flash === 0 && this.ripples.length === 0 && Math.abs(this.lock - (f.acting ? 1 : 0)) < 0.01;
    if (quiet && (this.skip = (this.skip + 1) % 3) !== 0) return;
    const step = quiet ? dt * 3 : dt;

    const k = (rate: number) => Math.min(1, step * rate);
    this.spinV += (SPIN[s] - this.spinV) * k(3);
    this.spin += step * this.spinV * this.calm;
    this.dim += ((s === 'idle' && !f.acting ? 0.42 : 1) - this.dim) * k(2.5);
    // the lock is a spring with a little overshoot: the one authored moment
    const lockTarget = s === 'tool' || f.acting ? 1 : s === 'wake' ? 0.55 : s === 'listen' ? 0.25 : 0;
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
    this.ripples = this.ripples.map((r) => r + step / 1.1).filter((r) => r < 1);

    const c = size / 2;
    const R = size * 0.34;
    const A = rgb(f.accent);
    const live = this.err > 0.05 ? DANGER : A;
    const ink = (a: number) => `rgba(${INK},${a * this.dim})`;
    const acc = (a: number) => `rgba(${live},${a * this.dim})`;
    const jitter = this.err > 0.05 ? (Math.random() - 0.5) * 3 * this.err : 0;

    g.clearRect(0, 0, size, size);
    g.save();
    g.translate(c + jitter, c);
    g.lineCap = 'butt';

    // 1. Outer scale: 120 ticks, every 10th long. Listening lights them in a travelling wave.
    const listenLit = s === 'listen' ? Math.min(1, f.level * 1.6) : 0;
    for (let i = 0; i < 120; i++) {
      const a = (i / 120) * Math.PI * 2 - Math.PI / 2;
      const long = i % 10 === 0;
      const r0 = R * 1.08;
      const r1 = r0 + (long ? 10 : 4) + listenLit * 10 * Math.max(0, Math.sin(i * 0.42 - t * 7));
      const lit = listenLit * (0.5 + 0.5 * Math.sin(i * 0.42 - t * 7));
      g.strokeStyle = lit > 0.2 ? acc(0.35 + lit * 0.6) : ink(long ? 0.4 : 0.18);
      g.lineWidth = long ? 1.4 : 1;
      g.beginPath();
      g.moveTo(Math.cos(a) * r0, Math.sin(a) * r0);
      g.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
      g.stroke();
    }

    // 2. Hairline circles
    g.lineWidth = 1;
    g.strokeStyle = ink(0.16);
    g.beginPath();
    g.arc(0, 0, R * 0.94, 0, Math.PI * 2);
    g.stroke();
    g.strokeStyle = ink(0.1);
    g.beginPath();
    g.arc(0, 0, R * 0.46, 0, Math.PI * 2);
    g.stroke();

    // 3. Segment ring: 24 segments; thinking lights a sweeping run of them
    const thinking = s === 'easy' || s === 'normal' || s === 'hard' || s === 'tool';
    const seg = (Math.PI * 2) / 24;
    const head = (((this.spin * 1.6) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    for (let i = 0; i < 24; i++) {
      const a0 = i * seg + this.spin * 0.35;
      let hot = 0;
      if (thinking) {
        const d = (((head - i * seg) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
        hot = Math.max(0, 1 - d / (seg * 5));
      }
      g.strokeStyle = hot > 0 ? acc(0.25 + hot * 0.75) : ink(0.2);
      g.lineWidth = hot > 0.6 ? 4 : 3;
      g.beginPath();
      g.arc(0, 0, R * 0.8, a0, a0 + seg * 0.7);
      g.stroke();
    }

    // 4. Scan line while thinking (a short fading trail)
    if (thinking) {
      for (let j = 0; j < 7; j++) {
        const a = this.spin * 1.6 - j * 0.045 - Math.PI / 2;
        g.strokeStyle = acc(0.5 * (1 - j / 7));
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(Math.cos(a) * R * 0.48, Math.sin(a) * R * 0.48);
        g.lineTo(Math.cos(a) * R * 0.92, Math.sin(a) * R * 0.92);
        g.stroke();
      }
    }

    // 5. Inner arcs: two counter-rotating arcs that swell with her voice
    const voice = s === 'speak' ? f.level : 0;
    const ri = R * (0.62 + voice * 0.06);
    g.lineWidth = 2;
    for (const [dir, off] of [[1, 0], [-1, Math.PI]] as const) {
      const a0 = dir * this.spin * 0.9 + off;
      g.strokeStyle = acc(s === 'idle' && !f.acting ? 0.45 : 0.9);
      g.beginPath();
      g.arc(0, 0, ri, a0, a0 + Math.PI * 0.55);
      g.stroke();
    }

    // 6. Voice ripples
    for (const r of this.ripples) {
      g.strokeStyle = acc(0.55 * (1 - r));
      g.lineWidth = 1.2;
      g.beginPath();
      g.arc(0, 0, R * (0.66 + r * 0.42), 0, Math.PI * 2);
      g.stroke();
    }

    // 7. Crosshair: four hairlines with an open centre that closes as she locks on
    const gap = R * (0.24 - this.lock * 0.1);
    g.strokeStyle = this.lock > 0.6 ? acc(0.75) : ink(0.32);
    g.lineWidth = 1;
    for (let q = 0; q < 4; q++) {
      const a = (q * Math.PI) / 2;
      g.beginPath();
      g.moveTo(Math.cos(a) * gap, Math.sin(a) * gap);
      g.lineTo(Math.cos(a) * R * 0.44, Math.sin(a) * R * 0.44);
      g.stroke();
    }

    // 8. Centre triangle: outlined in standby, filled when she acts
    const tri = R * 0.085 * (1 + voice * 0.25);
    g.beginPath();
    for (let v = 0; v < 3; v++) {
      const a = -Math.PI / 2 + (v * Math.PI * 2) / 3;
      const x = Math.cos(a) * tri;
      const y = Math.sin(a) * tri;
      if (v === 0) g.moveTo(x, y);
      else g.lineTo(x, y);
    }
    g.closePath();
    g.lineWidth = 1.5;
    g.strokeStyle = acc(0.95);
    g.stroke();
    if (this.lock > 0.5) {
      g.fillStyle = acc(Math.min(0.9, (this.lock - 0.5) * 1.8));
      g.fill();
    }

    // 9. Corner brackets: wide when open, tight on the target when locked
    const open = R * (1.36 + this.wakeKick * 0.3);
    const shut = R * 0.98;
    const d = open + (shut - open) * Math.max(-0.15, Math.min(1.15, this.lock));
    const arm = R * 0.17;
    g.lineWidth = this.lock > 0.6 ? 2 : 1.4;
    g.strokeStyle = this.lock > 0.6 ? acc(0.95) : ink(0.55);
    for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]] as const) {
      const x = sx * d * 0.78;
      const y = sy * d * 0.78;
      g.beginPath();
      g.moveTo(x, y - sy * arm);
      g.lineTo(x, y);
      g.lineTo(x - sx * arm, y);
      g.stroke();
    }

    // 10. Success: one ring outward
    if (this.flash > 0) {
      const p = this.flash;
      g.strokeStyle = `rgba(${INK},${0.8 * (1 - p)})`;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(0, 0, R * (0.8 + p * 0.55), 0, Math.PI * 2);
      g.stroke();
    }
    g.restore();
  }
}
