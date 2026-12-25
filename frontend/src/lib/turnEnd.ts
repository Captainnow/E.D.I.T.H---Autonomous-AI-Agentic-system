// When has the user finished? The recognizer marks words final once it hears a pause, so a
// finished-sounding sentence needn't also wait out the whole "longest pause" setting.
// Endings match live_voice/endpointing.py: fillers, joining words, a dangling comma.
const UNFINISHED =
  /(?:\b(?:and|or|but|so|because|then|also|um+|uh+|er+|erm|hmm+|like|the|a|an|to|of|with|for|if|when|my|your|is|are|was|in|on|at|that|which|maybe|actually)|[,;:]|\.\.\.|…|-)\s*$/i;

export const DONE_MS = 600; // the recognizer settled on the words and they sound finished
export const SETTLING_MS = 1100; // they sound finished, but may still change

/** How long to wait after the latest words before answering. Never more than `longest`. */
export function endWait(words: string, settled: boolean, longest: number): number {
  const w = words.trim();
  // A wake word alone, or an unfinished thought: give the rest time to come.
  if (!w || UNFINISHED.test(w) || /^(?:hey\s+|ok(?:ay)?\s+)?edith[.!?,]*$/i.test(w)) return longest;
  return Math.min(longest, settled ? DONE_MS : SETTLING_MS);
}
