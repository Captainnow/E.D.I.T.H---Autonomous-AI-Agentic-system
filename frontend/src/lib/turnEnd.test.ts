import { describe, expect, it } from 'vitest';
import { DONE_MS, SETTLING_MS, endWait } from './turnEnd';

describe('end of your turn', () => {
  it('answers soon after a finished sentence', () => {
    expect(endWait('open Chrome', true, 1600)).toBe(DONE_MS);
    expect(endWait('open Chrome', false, 1600)).toBe(SETTLING_MS);
  });
  it('waits when you are mid-thought or only said her name', () => {
    for (const w of ['open Chrome and', 'remind me to', 'um', 'first,', 'Hey Edith', '']) expect(endWait(w, true, 1600)).toBe(1600);
  });
  it('never waits longer than your setting', () => {
    expect(endWait('open Chrome', false, 800)).toBe(800);
  });
});
