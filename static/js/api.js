// Talks to the Flask backend. The browser never sees the OpenAI key: it only calls our own /api routes.

export class ApiError extends Error {
  constructor(message, { status = 0, code = "ERROR", retryAfter = 0 } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

// One run can take Generator + Judge + Repair + Judge, each with its own 60 s server timeout.
const CLIENT_TIMEOUT_MS = 5 * 60 * 1000;

async function readError(r) {
  const data = await r.json().catch(() => ({}));
  return new ApiError(data.error || `Request failed (${r.status}).`,
    { status: r.status, code: data.code, retryAfter: data.retryAfter || Number(r.headers.get("Retry-After")) || 0 });
}

function withTimeout(signal) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(new DOMException("timeout", "TimeoutError")), CLIENT_TIMEOUT_MS);
  if (signal) signal.addEventListener("abort", () => ctl.abort(signal.reason), { once: true });
  return { signal: ctl.signal, done: () => clearTimeout(timer) };
}

function networkError(e) {
  if (e instanceof ApiError) return e;
  if (e && e.name === "AbortError") return new ApiError("Cancelled.", { code: "CANCELLED" });
  if (e && (e.name === "TimeoutError" || String(e.message).includes("timeout")))
    return new ApiError("The request took too long. Please try again.", { code: "CLIENT_TIMEOUT" });
  return new ApiError("Couldn't reach the server. Is `python app.py` still running?", { code: "NETWORK" });
}

export async function getConfig() {
  try {
    const r = await fetch("/api/config");
    if (!r.ok) throw await readError(r);
    return await r.json();
  } catch (e) { throw networkError(e); }
}

export async function getSample(id) {
  try {
    const r = await fetch(`/api/samples/${encodeURIComponent(id)}`);
    if (!r.ok) throw await readError(r);
    return (await r.json()).text;
  } catch (e) { throw networkError(e); }
}

/** Plain JSON call: POST /api/generate. Used by the batch evaluation page. */
export async function generate(jd, promptVersion, { autoRepair = true, signal } = {}) {
  const t = withTimeout(signal);
  try {
    const r = await fetch("/api/generate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jd, promptVersion, autoRepair }), signal: t.signal,
    });
    if (!r.ok) throw await readError(r);
    return await r.json();
  } catch (e) { throw networkError(e); } finally { t.done(); }
}

/**
 * Streaming call: POST /api/generate/stream. The server sends one JSON object per line:
 *   {"type":"progress","step":"generate","state":"start","attempt":1}  ...  then {"type":"result"} or {"type":"error"}.
 * onProgress gets each progress event, so the step tracker shows REAL pipeline steps, not a timed animation.
 */
export async function generateStream(jd, promptVersion, { autoRepair = true, signal, onProgress } = {}) {
  const t = withTimeout(signal);
  try {
    const r = await fetch("/api/generate/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jd, promptVersion, autoRepair }), signal: t.signal,
    });
    if (!r.ok) throw await readError(r);
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line) continue;
        const msg = JSON.parse(line);
        if (msg.type === "progress") onProgress?.(msg);
        else if (msg.type === "result") return msg.result;
        else if (msg.type === "error") throw new ApiError(msg.error, { status: msg.status, code: msg.code });
      }
    }
    throw new ApiError("The server closed the connection before finishing. Please try again.", { code: "STREAM_CLOSED" });
  } catch (e) { throw networkError(e); } finally { t.done(); }
}

export async function extractFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  try {
    const r = await fetch("/api/extract", { method: "POST", body: fd });
    if (!r.ok) throw await readError(r);
    return await r.json();
  } catch (e) { throw networkError(e); }
}

export async function downloadWord(result) {
  try {
    const r = await fetch("/api/word", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ result }),
    });
    if (!r.ok) throw await readError(r);
    return await r.blob();
  } catch (e) { throw networkError(e); }
}

async function postJSON(path, body, signal) {
  const t = withTimeout(signal);
  try {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: t.signal,
    });
    if (!r.ok) throw await readError(r);
    return await r.json();
  } catch (e) { throw networkError(e); } finally { t.done(); }
}

/** Replace ONE question. body: {jd, promptVersion, questions, targetId, reason, type, requirements, unclear_requirements, previousPassed} */
export function regenerateQuestion(body, signal) {
  return postJSON("/api/regenerate-question", body, signal);
}

/** "Regenerate all" that keeps locked questions. body: {..., lockedIds} */
export function regenerateUnlocked(body, signal) {
  return postJSON("/api/regenerate-unlocked", body, signal);
}

/**
 * Consistency test: POST /api/consistency streams run_start / progress / run_done events, then a summary.
 * onEvent gets every event. Resolves with {records, summary, ...}. Aborting stops the server after the current run.
 */
export async function consistencyStream(body, { signal, onEvent } = {}) {
  const ctl = new AbortController();
  // Generous client timeout: each run can take several AI calls.
  const timer = setTimeout(() => ctl.abort(new DOMException("timeout", "TimeoutError")), (body.runs || 5) * 4 * 60 * 1000);
  if (signal) signal.addEventListener("abort", () => ctl.abort(signal.reason), { once: true });
  try {
    const r = await fetch("/api/consistency", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctl.signal,
    });
    if (!r.ok) throw await readError(r);
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line) continue;
        const msg = JSON.parse(line);
        if (msg.type === "summary") return msg;
        if (msg.type === "error") throw new ApiError(msg.error, { status: msg.status, code: msg.code });
        onEvent?.(msg);
      }
    }
    throw new ApiError("The server closed the connection before finishing. Please try again.", { code: "STREAM_CLOSED" });
  } catch (e) { throw networkError(e); } finally { clearTimeout(timer); }
}
