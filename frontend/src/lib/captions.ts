// Captions under the orb: your words and the sentence EDITH is saying.
import type { HudPhase } from './orbStates';

export type Caption = { text: string; at: number };

/** How long a caption stays once nobody is talking (longer lines take longer to read). */
export const readMs = (text: string) => Math.min(12000, 3500 + text.length * 55);

/** Shown for the whole turn, then long enough to finish reading. */
export function captionShown(c: Caption | null, phase: HudPhase, now: number): boolean {
  if (!c?.text) return false;
  return phase === 'thinking' || phase === 'speaking' || now - c.at < readMs(c.text);
}
