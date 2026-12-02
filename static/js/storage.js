// localStorage helpers. Every access is wrapped in try/catch: storage can be blocked (private mode,
// strict settings) or full, and the app must keep working without it.

const HISTORY_KEY = "jdia.history.v2";
const MAX_HISTORY = 10;

export function getItem(key, fallback = null) {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v;
  } catch { return fallback; }
}

export function setItem(key, value) {
  try { localStorage.setItem(key, value); return true; } catch { return false; }
}

function readJSON(key, fallback) {
  try { return JSON.parse(getItem(key)) ?? fallback; } catch { return fallback; }
}

/** History entries: {id, ts, mode: "single"|"compare", jd, title, results: {versionKey: result}} newest first. */
export function loadHistory() {
  const h = readJSON(HISTORY_KEY, []);
  return Array.isArray(h) ? h.filter((e) => e && e.id && e.results) : [];
}

export function saveRun(entry) {
  let list = [entry, ...loadHistory().filter((e) => e.id !== entry.id)].slice(0, MAX_HISTORY);
  // If storage is full, drop the oldest runs until it fits (or give up quietly).
  while (list.length) {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(list));
      return true;
    } catch {
      list = list.slice(0, -1);
    }
  }
  return false;
}

export function deleteRun(id) {
  setItem(HISTORY_KEY, JSON.stringify(loadHistory().filter((e) => e.id !== id)));
}

export function clearHistory() {
  try { localStorage.removeItem(HISTORY_KEY); } catch { /* ignore */ }
}

export function newId() {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
}
