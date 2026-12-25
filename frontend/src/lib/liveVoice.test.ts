import { describe, expect, it } from 'vitest';
import { LiveVoice, pcm } from './liveVoice';

function fakeAudio() {
  const t0 = Date.now();
  const starts: { at: number; dur: number }[] = [];
  let cut = 0;
  const ctx = {
    get currentTime() {
      return (Date.now() - t0) / 1000;
    },
    createGain: () => ({ connect: () => undefined, disconnect: () => (cut ||= Date.now()) }),
    createBuffer: (_c: number, n: number, rate: number) => ({ duration: n / rate, getChannelData: () => new Float32Array(n) }),
    createBufferSource: () => {
      const s = { buffer: null as unknown as { duration: number }, connect: () => undefined, start: (at: number) => starts.push({ at, dur: s.buffer.duration }) };
      return s;
    },
  } as unknown as AudioContext;
  return { ctx, starts, cutAt: () => cut };
}
const body = (n: number, gapMs: number) =>
  new ReadableStream<Uint8Array>({
    async start(c) {
      for (let i = 0; i < n; i++) {
        c.enqueue(new Uint8Array(4800)); // 0.1 s
        await new Promise((r) => setTimeout(r, gapMs));
      }
      c.close();
    },
  });

describe('live voice', () => {
  it('joins a sample split between two pieces', () => {
    const [a, odd] = pcm(new Uint8Array(0), new Uint8Array([0, 64, 0]));
    expect([...a]).toEqual([0.5]);
    expect([...pcm(odd, new Uint8Array([64]))[0]]).toEqual([0.5]);
  });

  it('starts before the end has arrived, with no gaps or overlaps', async () => {
    const { ctx, starts } = fakeAudio();
    await new LiveVoice(body(6, 30)).play(ctx, {} as AudioNode, () => true);
    expect(starts.length).toBe(6);
    expect(starts[0].at).toBeLessThan(0.12); // all of it takes 0.18 s to arrive
    for (let i = 1; i < 6; i++) expect(starts[i].at).toBeCloseTo(starts[i - 1].at + 0.1, 3);
  });

  it('goes silent at once when stopped', async () => {
    const { ctx, cutAt } = fakeAudio();
    const v = new LiveVoice(body(30, 1));
    const playing = v.play(ctx, {} as AudioNode, () => true);
    await new Promise((r) => setTimeout(r, 100));
    const t = Date.now();
    v.stop();
    await playing;
    expect(cutAt() - t).toBeLessThan(20);
  });
});
