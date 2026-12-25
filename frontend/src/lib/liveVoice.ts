// EDITH's voice, played while it is still arriving: raw 16-bit mono PCM at 24 kHz from
// /v1/edith/speak/stream. Pieces are read at once and queued back to back on the audio clock.
const RATE = 24000;
const START_S = 0.15; // buffered before she starts, so a late piece doesn't make her stutter

/** Bytes to samples; a sample split across two pieces is carried over in `odd`. */
export function pcm(odd: Uint8Array, piece: Uint8Array): [Float32Array, Uint8Array] {
  const all = new Uint8Array(odd.length + piece.length);
  all.set(odd);
  all.set(piece, odd.length);
  const n = all.length >> 1;
  const view = new DataView(all.buffer);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = view.getInt16(i * 2, true) / 32768;
  return [out, all.slice(n * 2)];
}

export class LiveVoice {
  private pieces: Float32Array[] = [];
  private queued = 0; // samples waiting to be scheduled
  private done = false;
  private wake: () => void = () => undefined;
  private out: GainNode | null = null;
  private stopped = false;

  constructor(body: ReadableStream<Uint8Array>) {
    void this.pump(body);
  }

  private async pump(body: ReadableStream<Uint8Array>) {
    let odd: Uint8Array = new Uint8Array(0);
    const reader = body.getReader();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const [samples, rest] = pcm(odd, value);
        odd = rest;
        if (samples.length) {
          this.pieces.push(samples);
          this.queued += samples.length;
          this.wake();
        }
      }
    } catch {
      // interrupted, or the connection dropped: play what came
    }
    this.done = true;
    this.wake();
  }

  stop() {
    this.stopped = true;
    this.out?.disconnect(); // everything already scheduled goes silent at once
    this.wake();
  }

  /** Resolves when she has finished speaking this, or was stopped. */
  async play(ctx: AudioContext, dest: AudioNode, alive: () => boolean): Promise<void> {
    const out = (this.out = ctx.createGain());
    out.connect(dest);
    let at = 0;
    while (alive() && !this.stopped) {
      if (this.pieces.length && (at || this.done || this.queued >= START_S * RATE)) {
        const samples = this.pieces.shift()!;
        this.queued -= samples.length;
        const buf = ctx.createBuffer(1, samples.length, RATE);
        buf.getChannelData(0).set(samples);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(out);
        at = Math.max(at, ctx.currentTime + 0.01);
        src.start(at);
        at += buf.duration;
      } else if (this.done && !this.pieces.length) break;
      else await new Promise<void>((r) => (this.wake = r));
    }
    while (alive() && !this.stopped && ctx.currentTime < at) {
      await new Promise<void>((r) => {
        this.wake = r;
        setTimeout(r, Math.min(50, (at - ctx.currentTime) * 1000 + 5));
      });
    }
    out.disconnect();
  }
}
