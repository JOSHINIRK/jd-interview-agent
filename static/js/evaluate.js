// Batch evaluation: run each selected sample JD on each selected prompt version (sequentially, to respect the
// server's rate limit), and build a JD x version x 6-checks table from the REAL results. Nothing is hard-coded.
import * as api from "./api.js";
import { csvRows, download } from "./export.js";
import { h, icon, toast } from "./render.js";
import { getItem, setItem } from "./storage.js";

const $ = (s) => document.querySelector(s);
const LAST_KEY = "jdia.batch.v2";
let CONFIG = null;
let rows = [];          // {sample, version, run, result?, error?}
let stopRequested = false;

async function init() {
  initTheme();
  try {
    CONFIG = await api.getConfig();
  } catch (e) {
    $("#status").textContent = e.message;
    $("#run-btn").disabled = true;
    return;
  }
  for (const s of CONFIG.samples) {
    $("#sample-set").append(h("label", { class: "toggle" }, h("input", { type: "checkbox", value: s.id, checked: true, "data-label": s.label }), s.label));
  }
  for (const v of CONFIG.versions) {
    $("#version-set").append(h("label", { class: "toggle" }, h("input", { type: "checkbox", value: v.key, checked: true, "data-label": v.label }), v.label));
  }
  document.querySelectorAll("input, select").forEach((x) => x.addEventListener("change", costNote));
  costNote();
  $("#run-btn").addEventListener("click", runAll);
  $("#stop-btn").addEventListener("click", () => { stopRequested = true; $("#status").textContent = "Stopping after the current run…"; });
  $("#csv-btn").addEventListener("click", exportCSV);
  $("#print-btn").addEventListener("click", () => window.print());
  // Re-show the last batch (saved in localStorage) so a refresh doesn't lose the table.
  try {
    const last = JSON.parse(getItem(LAST_KEY) || "null");
    if (last?.rows?.length) { rows = last.rows; renderTable(); setStatus(`Showing the last batch from ${new Date(last.ts).toLocaleString()}.`); }
  } catch { /* ignore */ }
}

function initTheme() {
  const btn = $("#theme-btn");
  const sync = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    btn.setAttribute("aria-pressed", String(dark));
    $("#theme-label").textContent = dark ? "Light mode" : "Dark mode";
  };
  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    setItem("jdia.theme", next);
    sync();
  });
  sync();
}

const checked = (sel) => [...document.querySelectorAll(`${sel} input:checked`)].map((i) => ({ key: i.value, label: i.dataset.label }));

function costNote() {
  const n = checked("#sample-set").length * checked("#version-set").length * Number($("#runs").value);
  $("#cost-note").textContent = `${n} pipeline run(s). ` +
    `Each run makes about 3 AI calls (JD analysis + Generator + Judge), plus 2 per automatic fix round ` +
    `(up to ${rounds()} rounds, each re-checked by the Judge): roughly ${n * 3}–${n * (3 + 2 * rounds())} calls. ` +
    `A JD that is too vague stops after 1 call (needs clarification). Runs go one at a time; expect 15–90 seconds each.`;
}

/** Automatic fix rounds the server is set to (MAX_FIX_ROUNDS), 0 if auto-repair is off. */
function rounds() {
  return $("#auto-repair")?.checked === false ? 0 : (CONFIG?.limits?.maxFixRounds ?? 3);
}

function setStatus(t) { $("#status").textContent = t; }

async function runAll() {
  const samples = checked("#sample-set"), versions = checked("#version-set");
  const runs = Number($("#runs").value);
  const autoRepair = $("#auto-repair").checked;
  const allowVague = !$("#ask-clarify").checked;
  if (!samples.length || !versions.length) { toast("Pick at least one JD and one version.", "bad"); return; }

  rows = [];
  for (const s of samples) for (const v of versions) for (let r = 1; r <= runs; r++) rows.push({ sample: s, version: v, run: r });
  renderTable();
  stopRequested = false;
  $("#run-btn").disabled = true; $("#stop-btn").hidden = false; $("#csv-btn").disabled = true;

  const texts = {};
  let done = 0;
  for (const row of rows) {
    if (stopRequested) { row.error = { message: "Not run (stopped)", code: "SKIPPED" }; continue; }
    setStatus(`Running ${row.version.label} on ${row.sample.label} (run ${row.run})… ${done}/${rows.length} done`);
    row.pending = true; renderTable();
    try {
      texts[row.sample.key] ??= await api.getSample(row.sample.key);
      const res = await withRateLimitRetry(() => api.generate(texts[row.sample.key], row.version.key, { autoRepair, allowVague }));
      if (res.needsClarification) row.clarify = { reason: res.clarification.reason, questions: res.clarification.questions.length };
      else row.result = res;
    } catch (e) {
      row.error = { message: e.message, code: e.code };   // errors stay in the table
    }
    row.pending = false;
    done++;
    const pct = Math.round((done / rows.length) * 100);
    $("#bar").style.width = `${pct}%`;
    $(".progress").setAttribute("aria-valuenow", String(pct));
    renderTable();
  }
  $("#run-btn").disabled = false; $("#stop-btn").hidden = true; $("#csv-btn").disabled = false; $("#print-btn").disabled = false;
  setStatus(`Finished: ${done} run(s).`);
  setItem(LAST_KEY, JSON.stringify({ ts: Date.now(), rows: rows.map(slim) }));
  toast("Evaluation finished");
}

/** If the server says "too many requests", wait the time it asks for and try once more. */
async function withRateLimitRetry(fn) {
  try { return await fn(); } catch (e) {
    if (e.code !== "RATE_LIMITED") throw e;
    const wait = Math.min(e.retryAfter || 30, 70);
    setStatus(`Rate limit reached: waiting ${wait}s before retrying…`);
    await new Promise((r) => setTimeout(r, wait * 1000));
    return fn();
  }
}

/** Keep only what the table needs, so localStorage stays small. */
function slim(row) {
  const r = row.result;
  return { sample: row.sample, version: row.version, run: row.run, error: row.error, clarify: row.clarify,
    result: r && { checklist: { pass: r.checklist.pass, score: r.checklist.score, total: r.checklist.total,
      checks: r.checklist.checks.map((c) => ({ key: c.key, short: c.short, label: c.label, pass: c.pass, disagree: c.disagree,
        why: whyFailed(c) })) }, attempts: r.attempts, history: r.history, unclear: r.unclear_requirements.length, seconds: r.seconds,
      coverage: slimCoverage(r.coverage) } };
}

function slimCoverage(c) {
  return c && { available: c.available, percent: c.percent, total: c.total, covered: c.covered, must_have_missed: c.must_have_missed };
}

function coverageText(c) {
  if (!c || !c.available || c.percent == null) return "n/a";
  return `${c.percent}% (${c.covered.length}/${c.total})`;
}

function coverageCell(c) {
  const txt = coverageText(c);
  if (txt === "n/a") return h("span", { class: "cell wait", title: "Coverage unavailable for this run" }, "n/a");
  const mustMissed = c.must_have_missed?.length;
  return h("span", { class: `cell ${mustMissed ? "warn" : ""}`, title: mustMissed ? `Must-have missed: ${c.must_have_missed.join(", ")}` : null },
    mustMissed ? icon("warn") : null, txt);
}

function whyFailed(c) {
  if (c.why !== undefined) return c.why;
  if (c.pass) return "";
  const parts = [];
  if (!c.code.pass) parts.push("Code: " + (c.code.issues.map((i) => i.reason).slice(0, 3).join("; ") || c.code.detail));
  if (c.judge && !c.judge.pass) parts.push("Judge: " + c.judge.issues.map((i) => i.reason).slice(0, 3).join("; "));
  return parts.join(" | ");
}

function cell(pass, title) {
  return h("span", { class: `cell ${pass ? "pass" : "fail"}`, title: title || null }, icon(pass ? "check" : "cross"), pass ? "Pass" : "Fail",
    !pass && title ? h("span", { class: "sr-only" }, `: ${title}`) : null);
}

function renderTable() {
  const keys = CONFIG.checks.map((c) => c.key);
  const head = h("tr", {}, h("th", { scope: "col" }, "JD"), h("th", { scope: "col" }, "Version"), h("th", { scope: "col" }, "Run"),
    CONFIG.checks.map((c) => h("th", { scope: "col", title: c.label }, c.short)),
    h("th", { scope: "col" }, "Score"), h("th", { scope: "col" }, "Overall"), h("th", { scope: "col" }, "Attempts"),
    h("th", { scope: "col" }, "1st try"), h("th", { scope: "col" }, "Unclear"), h("th", { scope: "col" }, "Coverage"));
  const body = rows.map((row) => {
    const lead = [h("td", {}, row.sample.label), h("td", {}, row.version.label), h("td", {}, row.run)];
    if (row.pending) return h("tr", {}, lead, h("td", { colspan: keys.length + 6 }, h("span", { class: "cell wait" }, "Running…")));
    if (row.error) return h("tr", {}, lead, h("td", { colspan: keys.length + 6 }, h("span", { class: "cell fail" }, icon("warn"), `ERROR: ${row.error.message}`)));
    if (row.clarify) return h("tr", {}, lead, h("td", { colspan: keys.length + 6 }, h("span", { class: "cell warn" }, icon("info"),
      `NEEDS CLARIFICATION: ${row.clarify.reason} (${row.clarify.questions} question(s) for the hiring manager; nothing generated)`)));
    if (!row.result) return h("tr", {}, lead, h("td", { colspan: keys.length + 6 }, h("span", { class: "cell wait" }, "Queued")));
    const r = row.result, cl = r.checklist;
    const by = Object.fromEntries(cl.checks.map((c) => [c.key, c]));
    return h("tr", {}, lead,
      keys.map((k) => h("td", {}, cell(by[k].pass, whyFailed(by[k])))),
      h("td", {}, `${cl.score}/${cl.total}`),
      h("td", {}, h("span", { class: `cell ${cl.pass ? "pass" : "fail"}` }, icon(cl.pass ? "check" : "cross"), cl.pass ? "PASS" : "FAIL")),
      h("td", {}, r.attempts > 1 ? h("span", { class: "cell warn" }, icon("refresh"), `${r.attempts} (${r.history.map((x) => x.score).join("→")})`) : "1"),
      h("td", {}, cell(r.history[0].pass, `Attempt 1 scored ${r.history[0].score}/${cl.total}`)),
      h("td", {}, r.unclear ?? r.unclear_requirements?.length ?? 0),
      h("td", {}, coverageCell(r.coverage)));
  });

  // Totals per version: how many runs passed each check, and overall.
  const versions = [...new Map(rows.map((r) => [r.version.key, r.version])).values()];
  const foot = versions.map((v) => {
    const vr = rows.filter((r) => r.version.key === v.key && r.result);
    const total = rows.filter((r) => r.version.key === v.key).length;
    const n = (fn) => vr.filter(fn).length;
    return h("tr", {}, h("td", {}, "Total"), h("td", {}, v.label), h("td", {}, `${vr.length}/${total} ran`),
      keys.map((k) => h("td", {}, `${n((r) => r.result.checklist.checks.find((c) => c.key === k).pass)}/${vr.length}`)),
      h("td", {}, vr.length ? `${(vr.reduce((s, r) => s + r.result.checklist.score, 0) / vr.length).toFixed(1)} avg` : "-"),
      h("td", {}, `${n((r) => r.result.checklist.pass)}/${vr.length} PASS`),
      h("td", {}, `${n((r) => r.result.attempts > 1)} repaired`),
      h("td", {}, `${n((r) => r.result.history[0].pass)}/${vr.length}`), h("td", {}, ""),
      h("td", {}, avgCoverage(vr)));
  });
  $("#table-wrap").replaceChildren(rows.length
    ? h("table", { class: "results" }, h("caption", { class: "sr-only" }, "Checklist results per JD and prompt version"),
      h("thead", {}, head), h("tbody", {}, body), h("tfoot", {}, foot))
    : h("p", { class: "muted" }, "No results yet. Choose JDs and versions above, then press Run evaluation."));
}

function avgCoverage(rows) {
  const p = rows.map((r) => r.result.coverage).filter((c) => c?.available && c.percent != null).map((c) => c.percent);
  return p.length ? `${Math.round(p.reduce((a, b) => a + b, 0) / p.length)}% avg` : "n/a";
}

function exportCSV() {
  const out = [["JD", "Version", "Run", ...CONFIG.checks.map((c) => c.label), "Score", "Overall", "Attempts", "Passed on attempt 1",
    "Unclear requirements flagged", "Coverage %", "Requirements covered", "Must-have missed", "Seconds", "Why failed / error"]];
  for (const row of rows) {
    if (!row.result) {
      out.push([row.sample.label, row.version.label, row.run, ...CONFIG.checks.map(() => ""), "", row.clarify ? "NEEDS CLARIFICATION" : "ERROR",
        "", "", "", "", "", "", "", row.clarify?.reason || row.error?.message || ""]);
      continue;
    }
    const r = row.result, cl = r.checklist;
    const by = Object.fromEntries(cl.checks.map((c) => [c.key, c]));
    out.push([row.sample.label, row.version.label, row.run, ...CONFIG.checks.map((c) => (by[c.key].pass ? "PASS" : "FAIL")),
      `${cl.score}/${cl.total}`, cl.pass ? "PASS" : "FAIL", r.attempts, r.history[0].pass ? "yes" : "no",
      r.unclear ?? r.unclear_requirements?.length ?? 0,
      r.coverage?.available && r.coverage.percent != null ? r.coverage.percent : "n/a",
      r.coverage?.available ? `${r.coverage.covered.length}/${r.coverage.total}` : "", (r.coverage?.must_have_missed || []).join(" "),
      r.seconds,
      cl.checks.filter((c) => !c.pass).map((c) => `${c.short}: ${whyFailed(c)}`).join(" || ")]);
  }
  download(`results-table-${new Date().toISOString().slice(0, 10)}.csv`, csvRows(out), "text/csv");
  toast("CSV downloaded");
}

init();
