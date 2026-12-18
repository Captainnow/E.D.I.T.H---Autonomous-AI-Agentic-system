// One-time copy of the window's settings saved by the previous install, whose
// keys started with "ultron." (owner token, look, voice settings, ...). This
// file names the old install on purpose; nothing else in the app does.
const OLD_PREFIX = 'ultron.';
const NEW_PREFIX = 'edith.';
const DONE = 'edith.migrated';

/** Old address of the voice page, kept so saved bookmarks still open EDITH. */
export const LEGACY_HUD_PATH = 'ultron';

export function migrateLegacyStorage(): void {
  try {
    if (localStorage.getItem(DONE)) return;
    const keys: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith(OLD_PREFIX)) keys.push(key);
    }
    for (const key of keys) {
      const target = NEW_PREFIX + key.slice(OLD_PREFIX.length);
      if (localStorage.getItem(target) !== null) continue; // never overwrite EDITH's own
      const value = localStorage.getItem(key) ?? '';
      localStorage.setItem(target, value.replace(/ultron-free/g, 'edith-free'));
    }
    localStorage.setItem(DONE, '1');
  } catch {
    /* storage unavailable (private window): start fresh */
  }
}
