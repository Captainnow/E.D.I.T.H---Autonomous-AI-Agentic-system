import { describe, expect, it } from 'vitest';
import { captionShown, readMs } from './captions';

describe('captions', () => {
  const c = { text: 'Good evening, sir.', at: 1000 };
  it('stay for the whole turn', () => {
    expect(captionShown(c, 'thinking', 999999)).toBe(true);
    expect(captionShown(c, 'speaking', 999999)).toBe(true);
  });
  it('leave after a reading pause once the turn is over', () => {
    expect(captionShown(c, 'listening', 1000 + readMs(c.text) - 1)).toBe(true);
    expect(captionShown(c, 'idle', 1000 + readMs(c.text))).toBe(false);
  });
  it('show nothing without words', () => {
    expect(captionShown(null, 'speaking', 0)).toBe(false);
    expect(captionShown({ text: '', at: 0 }, 'speaking', 0)).toBe(false);
  });
  it('give a long sentence longer, up to 12 seconds', () => {
    expect(readMs('a'.repeat(60))).toBeGreaterThan(readMs('hi'));
    expect(readMs('a'.repeat(999))).toBe(12000);
  });
});
