// EDITH's "lens": a thin optical reticle drawn on a 2D canvas (no WebGL needed).
// White hairlines are the instrument; cyan arcs are what is live right now.
// Idle/standby dims it, listening breathes with the mic, thinking spins the
// segment ring, speaking sends ripples out with the voice.

export type LensPhase = 'idle' | 'listening' | 'thinking' | 'speaking';

const SPEED: Record<LensPhase, number> = { idle: 0.12, listening: 0.35, thinking: 1.5, speaking: 0.55 };
const INK = '234,244,255';

function rgba(hex: string, a: number): string {
  const n = parseInt(hex.replace('#', ''), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

export class LensOrb {
  private spin = 0; // accumulated rotation, so speed changes never jump
  private lastT = 0;
  private speed = SPEED.idle;
  private dim = 0.45;
  private calm =
    typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0.15 : 1;

  draw(g: CanvasRenderingContext2D, size: number, tMs: number, phase: LensPhase, level: number, accent: string): void {
    const t = tMs / 1000;
    const dt = this.lastT ? Math.min(0.1, t - this.lastT) : 0;
    this.lastT = t;
    // ease toward the state's speed and brightness instead of switching hard
    this.speed += (SPEED[phase] - this.speed) * Math.min(1, dt * 3);
    this.dim += ((phase === 'idle' ? 0.45 : 1) - this.dim) * Math.min(1, dt * 2.5);
    this.spin += dt * this.speed * this.calm;

    const c = size / 2;
    const R = size * 0.34;
    const ink = (a: number) => `rgba(${INK},${a * this.dim})`;
    const acc = (a: number) => rgba(accent, a * this.dim);
    g.clearRect(0, 0, size, size);
    g.lineCap = 'round';

    // 1. graduated outer scale (120 ticks, every 10th long), drifting slowly
    g.lineWidth = 1;
    for (let i = 0; i < 120; i++) {
      const a = (i / 120) * Math.PI * 2 + this.spin * 0.08;
      const long = i % 10 === 0;
      const r1 = R * 1.2;
      const r2 = R * (long ? 1.13 : 1.165);
      g.strokeStyle = ink(long ? 0.55 : 0.18);
      g.beginPath();
      g.moveTo(c + Math.cos(a) * r1, c + Math.sin(a) * r1);
      g.lineTo(c + Math.cos(a) * r2, c + Math.sin(a) * r2);
      g.stroke();
    }

    // 2. the lens rim
    g.lineWidth = 1.25;
    g.strokeStyle = ink(0.82);
    g.beginPath();
    g.arc(c, c, R, 0, Math.PI * 2);
    g.stroke();

    // 3. dashed inner ring, counter-rotating
    g.save();
    g.setLineDash([2, 7]);
    g.lineDashOffset = -this.spin * 40;
    g.lineWidth = 1;
    g.strokeStyle = ink(0.35);
    g.beginPath();
    g.arc(c, c, R * 0.86, 0, Math.PI * 2);
    g.stroke();
    g.restore();

    // 4. cyan orbit arcs: what is live
    const arc = (r: number, start: number, len: number, w: number, a: number) => {
      g.lineWidth = w;
      g.strokeStyle = acc(a);
      g.beginPath();
      g.arc(c, c, r, start, start + len);
      g.stroke();
    };
    arc(R * 1.055, this.spin * 1.3, 0.95, 2, 0.95);
    arc(R * 1.055, this.spin * 1.3 + Math.PI, 0.35, 2, 0.6);
    arc(R * 0.93, -this.spin * 1.9, 0.55, 1.5, 0.8);

    // 5. crosshair ticks
    g.lineWidth = 1;
    g.strokeStyle = ink(0.5);
    for (let k = 0; k < 4; k++) {
      const a = (k * Math.PI) / 2;
      g.beginPath();
      g.moveTo(c + Math.cos(a) * R * 0.62, c + Math.sin(a) * R * 0.62);
      g.lineTo(c + Math.cos(a) * R * 0.72, c + Math.sin(a) * R * 0.72);
      g.stroke();
    }

    // 6. state layer
    if (phase === 'thinking') {
      // segmented ring with one bright segment running round
      const n = 12;
      const lead = Math.floor((this.spin * 6) % n);
      g.lineWidth = 3;
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2 - Math.PI / 2;
        const age = (lead - i + n) % n;
        g.strokeStyle = acc(age === 0 ? 1 : Math.max(0.08, 0.5 - age * 0.08));
        g.beginPath();
        g.arc(c, c, R * 0.76, a + 0.05, a + (Math.PI * 2) / n - 0.05);
        g.stroke();
      }
    } else if (phase === 'listening') {
      const r = R * 0.5 * (1 + Math.min(level, 1) * 0.4);
      g.lineWidth = 1.5;
      g.strokeStyle = acc(0.55 + Math.min(level, 1) * 0.45);
      g.beginPath();
      g.arc(c, c, r, 0, Math.PI * 2);
      g.stroke();
    } else if (phase === 'speaking') {
      for (let k = 0; k < 3; k++) {
        const p = (t * 0.7 + k / 3) % 1;
        g.lineWidth = 1.25;
        g.strokeStyle = acc((1 - p) * (0.25 + Math.min(level, 1) * 0.75));
        g.beginPath();
        g.arc(c, c, R * (0.3 + p * 0.62), 0, Math.PI * 2);
        g.stroke();
      }
    }

    // 7. the core: a point of light, brighter with the voice
    const core = R * (0.055 + (phase === 'speaking' ? Math.min(level, 1) * 0.03 : 0));
    const glow = g.createRadialGradient(c, c, 0, c, c, core * 5);
    glow.addColorStop(0, acc(0.45));
    glow.addColorStop(1, acc(0));
    g.fillStyle = glow;
    g.beginPath();
    g.arc(c, c, core * 5, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = `rgba(${INK},${0.95 * this.dim})`;
    g.beginPath();
    g.arc(c, c, core, 0, Math.PI * 2);
    g.fill();
  }
}
