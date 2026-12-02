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
  $("#csv-btn").addEventListener("click", () => (crows.length ? exportConsCSV() : exportCSV()));
  $("#print-btn").addEventListener("click", () => window.print());
  // Re-show the last batch (saved in localStorage) so a refresh doesn't lose the table.
  try {
    const last = JSON.parse(getItem(LAST_KEY) || "null");
    if (last?.mode === "consistency" && last.crows?.length) {
      crows = last.crows; renderConsTable(); $("#csv-btn").disabled = false;
      setStatus(`Showing the last consistency batch from ${new Date(last.ts).toLocaleString()}.`);
    } else if (last?.rows?.length) { rows = last.rows; renderTable(); setStatus(`Showing the last batch from ${new Date(last.ts).toLocaleString()}.`); }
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

const consMode = () => $("#cons-mode").checked;

function costNote() {
  const pairs = checked("#sample-set").length * checked("#version-set").length;
  const n = pairs * (consMode() ? Number($("#cons-n").value) : Number($("#runs").value));
  $("#runs").disabled = consMode();
  $("#cons-n").disabled = !consMode();
  $("#cost-note").textContent = `${n} pipeline run(s)${consMode() ? ` (${pairs} JD × version pairs × ${$("#cons-n").value} runs each)` : ""}. ` +
    `Each run makes about 3 AI calls (Generator + Judge + requirement extractor), or 5 if it is auto-repaired: ` +
    `roughly ${n * 3}–${n * 5} calls. Runs go one at a time; expect 15–60 seconds each.`;
}

function setStatus(t) { $("#status").textContent = t; }

// ---------- consistency mode: pass RATES per JD x version ----------
let crows = [];   // {sample, version, data?, error?, pending, progress}

async function runConsistencyBatch() {
  const samples = checked("#sample-set"), versions = checked("#version-set");
  const n = Number($("#cons-n").value);
  const pairs = samples.length * versions.length;
  if (!pairs) { toast("Pick at least one JD and one version.", "bad"); return; }
  // Warn before spending: this is the most expensive thing the app can do.
  if (!window.confirm(`Consistency mode will run ${pairs * n} full pipelines (${pairs} pairs × ${n} runs), ` +
      `about ${pairs * n * 3}–${pairs * n * 5} AI calls. This can take ${Math.round(pairs * n * 0.3)}–${pairs * n} minutes. Start?`)) return;
  crows = [];
  for (const s of samples) for (const v of versions) crows.push({ sample: s, version: v });
  rows = [];
  stopRequested = false;
  $("#run-btn").disabled = true; $("#stop-btn").hidden = false; $("#csv-btn").disabled = true;
  renderConsTable();
  const texts = {};
  let done = 0;
  for (const row of crows) {
    if (stopRequested) { row.error = { message: "Not run (stopped)" }; continue; }
    row.pending = true; row.progress = `0/${n}`;
    renderConsTable();
    try {
      texts[row.sample.key] ??= await api.getSample(row.sample.key);
      let finished = 0;
      row.data = await withRateLimitRetry(() => api.consistencyStream(
        { jd: texts[row.sample.key], promptVersion: row.version.key, runs: n, autoRepair: $("#auto-repair").checked },
        { onEvent: (e) => {
          if (e.type === "run_done") { finished++; row.progress = `${finished}/${n}`; renderConsTable(); }
          if (e.type === "run_start") setStatus(`${row.version.label} on ${row.sample.label}: run ${e.run} of ${n}…`);
        } }));
    } catch (e) {
      row.error = { message: e.message, code: e.code };
    }
    row.pending = false;
    done++;
    $("#bar").style.width = `${Math.round((done / crows.length) * 100)}%`;
    $(".progress").setAttribute("aria-valuenow", String(Math.round((done / crows.length) * 100)));
    renderConsTable();
  }
  $("#run-btn").disabled = false; $("#stop-btn").hidden = true; $("#csv-btn").disabled = false; $("#print-btn").disabled = false;
  setStatus(`Finished consistency mode: ${done} JD × version pair(s).`);
  setItem(LAST_KEY, JSON.stringify({ ts: Date.now(), mode: "consistency", crows: crows.map(slimCons) }));
  toast("Consistency evaluation finished");
}

function slimCons(row) {
  return { sample: row.sample, version: row.version, error: row.error, data: row.data && { summary: row.data.summary } };
}

const rate = (o) => (o && o.total ? `${o.passed ?? o.repaired}/${o.total}` : "–");

function rateCell(passed, total) {
  if (!total) return h("span", { class: "cell wait" }, "–");
  const p = Math.round((100 * passed) / total);
  const cls = p === 100 ? "pass" : p >= 60 ? "warn" : "fail";
  return h("span", { class: `cell ${cls}` }, icon(p === 100 ? "check" : p >= 60 ? "warn" : "cross"), `${passed}/${total}`, h("span", { class: "muted" }, ` ${p}%`));
}

function renderConsTable() {
  const keys = CONFIG.checks.map((c) => c.key);
  const span = keys.length + 7;
  const head = h("tr", {}, h("th", { scope: "col" }, "JD"), h("th", { scope: "col" }, "Version"), h("th", { scope: "col" }, "Overall pass rate"),
    CONFIG.checks.map((c) => h("th", { scope: "col", title: c.label }, c.short)),
    h("th", { scope: "col" }, "1st try"), h("th", { scope: "col" }, "Repair rate"), h("th", { scope: "col" }, "Coverage avg"),
    h("th", { scope: "col" }, "Stability"), h("th", { scope: "col" }, "Avg time"));
  const body = crows.map((row) => {
    const lead = [h("td", {}, row.sample.label), h("td", {}, row.version.label)];
    if (row.pending) return h("tr", {}, lead, h("td", { colspan: span }, h("span", { class: "cell wait" }, `Running… ${row.progress || ""}`)));
    if (row.error) return h("tr", {}, lead, h("td", { colspan: span }, h("span", { class: "cell fail" }, icon("warn"), `ERROR: ${row.error.message}`)));
    if (!row.data) return h("tr", {}, lead, h("td", { colspan: span }, h("span", { class: "cell wait" }, "Queued")));
    const s = row.data.summary;
    const by = Object.fromEntries(s.per_check.map((c) => [c.key, c]));
    return h("tr", {}, lead,
      h("td", {}, rateCell(s.pass_rate.passed, s.pass_rate.total)),
      keys.map((k) => h("td", {}, rateCell(by[k].passed, by[k].completed))),
      h("td", {}, rate(s.first_try_pass_rate)),
      h("td", {}, `${s.repair_rate.repaired}/${s.repair_rate.total}`),
      h("td", {}, s.coverage.avg == null ? "n/a" : `${s.coverage.avg}% (${s.coverage.min}–${s.coverage.max})`),
      h("td", { title: "Average number of questions that repeat between runs" }, s.stability ? `${s.stability.avg_repeats}/${s.stability.out_of}` : "n/a"),
      h("td", {}, s.avg_seconds == null ? "n/a" : `${s.avg_seconds}s`));
  });
  // Totals per version: pooled over all runs of all JDs (sum of passes / sum of runs).
  const versions = [...new Map(crows.map((r) => [r.version.key, r.version])).values()];
  const foot = versions.map((v) => {
    const vr = crows.filter((r) => r.version.key === v.key && r.data);
    const sum = (f) => vr.reduce((a, r) => a + f(r.data.summary), 0);
    return h("tr", {}, h("td", {}, "Total"), h("td", {}, v.label),
      h("td", {}, rateCell(sum((s) => s.pass_rate.passed), sum((s) => s.pass_rate.total))),
      keys.map((k) => h("td", {}, rateCell(sum((s) => s.per_check.find((c) => c.key === k).passed), sum((s) => s.per_check.find((c) => c.key === k).completed)))),
      h("td", {}, `${sum((s) => s.first_try_pass_rate.passed)}/${sum((s) => s.first_try_pass_rate.total)}`),
      h("td", {}, `${sum((s) => s.repair_rate.repaired)}/${sum((s) => s.repair_rate.total)}`), h("td", {}, ""), h("td", {}, ""), h("td", {}, ""));
  });
  $("#table-wrap").replaceChildren(crows.length
    ? h("table", { class: "results" }, h("caption", { class: "sr-only" }, "Pass rates per JD and prompt version over repeated runs"),
      h("thead", {}, head), h("tbody", {}, body), h("tfoot", {}, foot))
    : h("p", { class: "muted" }, "No results yet."));
}

function exportConsCSV() {
  const out = [["JD", "Version", "Runs", "Overall passed", "Overall pass rate %", ...CONFIG.checks.map((c) => `${c.label} (passed/completed)`),
    "Passed on attempt 1", "Repair rate", "Coverage avg %", "Coverage min %", "Coverage max %", "Question stability (avg repeats)", "Avg seconds",
    "Weakest check", "Most common failure reason", "Error"]];
  for (const row of crows) {
    if (!row.data) { out.push([row.sample.label, row.version.label, ...Array(CONFIG.checks.length + 13).fill(""), row.error?.message || ""]); continue; }
    const s = row.data.summary;
    const by = Object.fromEntries(s.per_check.map((c) => [c.key, c]));
    out.push([row.sample.label, row.version.label, s.runs, `${s.pass_rate.passed}/${s.pass_rate.total}`, s.pass_rate.percent ?? "",
      ...CONFIG.checks.map((c) => `${by[c.key].passed}/${by[c.key].completed}`),
      `${s.first_try_pass_rate.passed}/${s.first_try_pass_rate.total}`, `${s.repair_rate.repaired}/${s.repair_rate.total}`,
      s.coverage.avg ?? "n/a", s.coverage.min ?? "", s.coverage.max ?? "", s.stability ? `${s.stability.avg_repeats}/${s.stability.out_of}` : "n/a",
      s.avg_seconds ?? "", s.weakest?.label || "none", s.weakest?.most_common_reason || "", ""]);
  }
  download(`consistency-table-${new Date().toISOString().slice(0, 10)}.csv`, csvRows(out), "text/csv");
  toast("CSV downloaded");
}

async function runAll() {
  if (consMode()) { await runConsistencyBatch(); return; }
  crows = [];
  const samples = checked("#sample-set"), versions = checked("#version-set");
  const runs = Number($("#runs").value);
  const autoRepair = $("#auto-repair").checked;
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
      row.result = await withRateLimitRetry(() => api.generate(texts[row.sample.key], row.version.key, { autoRepair }));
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
  return { sample: row.sample, version: row.version, run: row.run, error: row.error,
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
    if (!row.result) return h("tr", {}, lead, h("td", { colspan: keys.length + 6 }, h("span", { class: "cell wait" }, "Queued")));
    const r = row.result, cl = r.checklist;
    const by = Object.fromEntries(cl.checks.map((c) => [c.key, c]));
    return h("tr", {}, lead,
      keys.map((k) => h("td", {}, cell(by[k].pass, whyFailed(by[k])))),
      h("td", {}, `${cl.score}/${cl.total}`),
      h("td", {}, h("span", { class: `cell ${cl.pass ? "pass" : "fail"}` }, icon(cl.pass ? "check" : "cross"), cl.pass ? "PASS" : "FAIL")),
      h("td", {}, r.attempts > 1 ? h("span", { class: "cell warn" }, icon("refresh"), `2 (${r.history.map((x) => x.score).join("→")})`) : "1"),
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
    if (!row.result) { out.push([row.sample.label, row.version.label, row.run, ...CONFIG.checks.map(() => ""), "", "ERROR", "", "", "", "", "", "", "", row.error?.message || ""]); continue; }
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
