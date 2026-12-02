// Main page controller: input panel, generate (single or compare), results, filters, exports, history.
import * as api from "./api.js";
import { asPlainText, copyText, download, questionText, slug, toCSV, toMarkdown } from "./export.js";
import {
  emptyState, errorCard, h, historyDrawer, icon, jdPane, loadingState, metaPills, questionCard, scorecard,
  toast, unclearPanel, warningsBlock,
} from "./render.js";
import { clearHistory, deleteRun, getItem, loadHistory, newId, saveRun, setItem } from "./storage.js";

const $ = (s) => document.querySelector(s);
const els = {
  jd: $("#jd"), count: $("#jd-count"), valid: $("#jd-valid"), results: $("#results"), version: $("#version"),
  gen: $("#generate-btn"), genLabel: $("#generate-label"), cancel: $("#cancel-btn"), clear: $("#clear-btn"),
  compare: $("#compare-mode"), repair: $("#auto-repair"), chips: $("#sample-chips"), file: $("#file-input"),
  theme: $("#theme-btn"), themeLabel: $("#theme-label"), history: $("#history-btn"), serverNote: $("#server-note"),
};

let CONFIG = null;
let running = null;      // AbortController of the run in progress
let current = null;      // {id, mode, jd, results: {versionKey: result}} currently on screen

const EMPTY_HINTS = [
  "Use the sample chips to try a clear, vague, technical and non-technical JD.",
  "Switch the Prompt menu between V1 (original) and Final to see the difference, or tick Compare mode.",
  "Every result is scored on 6 checks by code and by an independent AI Judge. Failures are shown, never hidden.",
];

// ---------- startup ----------
async function init() {
  initTheme();
  els.results.replaceChildren(emptyState(EMPTY_HINTS));
  els.jd.value = getItem("jdia.draft", "");
  updateCount();
  bindEvents();
  try {
    CONFIG = await api.getConfig();
  } catch (e) {
    els.results.replaceChildren(errorCard(e, () => location.reload()));
    els.gen.disabled = true;
    return;
  }
  for (const v of CONFIG.versions) els.version.append(h("option", { value: v.key }, v.label));
  const saved = getItem("jdia.version");
  els.version.value = CONFIG.versions.some((v) => v.key === saved) ? saved : CONFIG.defaultVersion;
  els.serverNote.textContent = `Generator: ${CONFIG.model} · Judge: ${CONFIG.judgeModel}` + (CONFIG.keySet ? "" : " · ⚠ No API key on server");
  for (const s of CONFIG.samples) {
    els.chips.append(h("button", { class: "chip-btn", type: "button", onclick: () => loadSample(s) },
      h("span", { class: "dot", "aria-hidden": "true" }), s.label));
  }
  updateCount();
}

function bindEvents() {
  els.jd.addEventListener("input", () => { updateCount(); setItem("jdia.draft", els.jd.value); });
  els.gen.addEventListener("click", () => run());
  els.cancel.addEventListener("click", () => running?.abort());
  els.clear.addEventListener("click", () => {
    els.jd.value = ""; setItem("jdia.draft", ""); updateCount(); els.jd.focus();
  });
  els.version.addEventListener("change", () => setItem("jdia.version", els.version.value));
  els.compare.addEventListener("change", () => {
    els.version.disabled = els.compare.checked;
    els.genLabel.textContent = els.compare.checked ? "Compare V1 vs Final" : "Generate questions";
  });
  els.history.addEventListener("click", openHistory);
  els.file.addEventListener("change", onFile);
  $("#upload-btn").addEventListener("click", () => els.file.click());
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); run(); }
  });
  // Print / PDF: open every collapsible so notes and check details are included.
  window.addEventListener("beforeprint", () => document.querySelectorAll("details").forEach((d) => { d.dataset.wasOpen = d.open; d.open = true; }));
  window.addEventListener("afterprint", () => document.querySelectorAll("details").forEach((d) => { d.open = d.dataset.wasOpen === "true"; }));
}

// ---------- theme ----------
function initTheme() {
  const sync = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    els.theme.setAttribute("aria-pressed", String(dark));
    els.themeLabel.textContent = dark ? "Light mode" : "Dark mode";
  };
  els.theme.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    setItem("jdia.theme", next);
    sync();
  });
  sync();
}

// ---------- input ----------
function validation(text) {
  const n = text.trim().length;
  const lim = CONFIG?.limits || { minChars: 150, maxChars: 15000 };
  if (!n) return { ok: false, level: "", msg: "" };
  if (n < lim.minChars) return { ok: false, level: "bad", msg: `Too short to be a JD (${n}/${lim.minChars} characters minimum)` };
  if (n > lim.maxChars) return { ok: false, level: "bad", msg: `Too long: ${n.toLocaleString()} / ${lim.maxChars.toLocaleString()} characters` };
  if (n > lim.maxChars * 0.9) return { ok: true, level: "warn", msg: "Close to the length limit" };
  return { ok: true, level: "ok", msg: "Looks like a job description" };
}

function updateCount() {
  const t = els.jd.value;
  const words = (t.trim().match(/\S+/g) || []).length;
  const max = CONFIG?.limits?.maxChars || 15000;
  els.count.textContent = `${t.trim().length.toLocaleString()} / ${max.toLocaleString()} characters · ${words.toLocaleString()} words`;
  const v = validation(t);
  els.valid.className = `validation ${v.level}`;
  els.valid.replaceChildren(...(v.msg ? [icon(v.level === "ok" ? "check" : v.level === "warn" ? "warn" : "cross"), v.msg] : []));
  els.jd.classList.toggle("invalid", v.level === "bad");
  els.jd.setAttribute("aria-invalid", String(v.level === "bad"));
}

async function loadSample(s) {
  try {
    const text = await api.getSample(s.id);
    if (!text) { toast(`${s.label} is an empty placeholder: paste a public JD into samples/${s.file}`, "bad"); return; }
    els.jd.value = text;
    setItem("jdia.draft", text);
    updateCount();
    toast(`Loaded ${s.label}`);
  } catch (e) { toast(e.message, "bad"); }
}

async function onFile() {
  const f = els.file.files[0];
  els.file.value = "";
  if (!f) return;
  try {
    const r = await api.extractFile(f);
    els.jd.value = r.text;
    setItem("jdia.draft", r.text);
    updateCount();
    toast(`Read ${r.filename}`);
  } catch (e) { toast(e.message, "bad"); }
}

// ---------- run ----------
function setBusy(b) {
  els.gen.disabled = b;
  els.cancel.hidden = !b;
  els.results.setAttribute("aria-busy", String(b));
}

async function run(jdText = els.jd.value, forceMode = null) {
  if (running) return;
  const jd = jdText.trim();
  const v = validation(jd);
  if (!v.ok) {
    toast(v.msg || "Paste a job description first.", "bad");
    els.jd.focus();
    return;
  }
  const compare = forceMode ? forceMode === "compare" : els.compare.checked;
  const versions = compare ? ["v1", "final"] : [els.version.value];
  const autoRepair = els.repair.checked;
  running = new AbortController();
  setBusy(true);

  const label = (k) => CONFIG.versions.find((x) => x.key === k)?.label || k;
  const loaders = versions.map((k) => loadingState(compare ? label(k) : "Generating your interview kit"));
  els.results.replaceChildren(compare ? h("div", { class: "compare-grid" }, loaders.map((l) => l.el)) : loaders[0].el);
  els.results.scrollIntoView({ behavior: "smooth", block: "start" });

  const settled = await Promise.allSettled(versions.map((k, i) =>
    api.generateStream(jd, k, { autoRepair, signal: running.signal, onProgress: loaders[i].update })));
  running = null;
  setBusy(false);

  const results = {};
  const errors = {};
  settled.forEach((s, i) => { if (s.status === "fulfilled") results[versions[i]] = s.value; else errors[versions[i]] = s.reason; });
  const retry = () => run(jd, compare ? "compare" : "single");

  if (!Object.keys(results).length) {
    const e = Object.values(errors)[0];
    els.results.replaceChildren(errorCard(e, retry));
    if (e.code !== "CANCELLED") toast(e.message, "bad");
    return;
  }
  current = { id: newId(), ts: Date.now(), mode: compare ? "compare" : "single", jd, results,
    title: Object.values(results)[0].role_title || "Untitled role" };
  if (!saveRun(current)) toast("History could not be saved (browser storage unavailable).", "bad");
  show(current, errors, retry);
  const scores = Object.values(results).map((r) => `${r.promptLabel}: ${r.checklist.pass ? "PASS" : "FAIL"} ${r.checklist.score}/6`).join(" · ");
  toast(scores);
}

function show(entry, errors = {}, retry = null) {
  if (entry.mode === "compare") renderCompare(entry, errors, retry);
  else renderSingle(entry, Object.values(entry.results)[0]);
}

// ---------- single result ----------
function actionsBar(result, jd) {
  const base = `interview-questions-${slug(result.role_title)}-${result.promptVersion}`;
  return h("div", { class: "toolbar no-print" },
    h("button", { class: "btn small", type: "button", onclick: async () => toast(await copyText(asPlainText(result)) ? "Copied all 10 questions" : "Copy failed", "") }, icon("copy"), "Copy all"),
    h("button", { class: "btn small", type: "button", onclick: () => { download(`${base}.md`, toMarkdown(result), "text/markdown"); toast("Markdown downloaded"); } }, icon("md"), "Markdown"),
    h("button", { class: "btn small", type: "button", onclick: () => { download(`${base}.csv`, toCSV(result), "text/csv"); toast("CSV downloaded"); } }, icon("csv"), "CSV"),
    h("button", { class: "btn small", type: "button", onclick: async () => {
      try { download(`${base}.docx`, await api.downloadWord(result)); toast("Word file downloaded"); } catch (e) { toast(e.message, "bad"); }
    } }, icon("word"), "Word"),
    h("button", { class: "btn small", type: "button", onclick: () => window.print() }, icon("print"), "Print / PDF"),
    jd ? h("button", { class: "btn small", type: "button", onclick: () => { els.jd.value = jd; updateCount(); els.version.value = result.promptVersion; els.compare.checked = false; els.compare.dispatchEvent(new Event("change")); run(jd, "single"); } }, icon("refresh"), "Regenerate") : null);
}

function renderSingle(entry, result) {
  const pane = jdPane(entry.jd);
  let activeLink = null;
  const onLink = (phrase, btn) => {
    activeLink?.classList.remove("active");
    activeLink = btn; btn.classList.add("active");
    pane.highlight(phrase);
  };
  const onCopy = async (q) => toast(await copyText(questionText(q)) ? `Copied question ${q.id}` : "Copy failed");
  const cards = result.questions.map((q) => questionCard(q, { onLink, onCopy }));
  const list = h("div", { class: "qlist" }, cards);
  const emptyFilter = h("div", { class: "card pad empty", hidden: true }, h("p", {}, "No questions match this filter."),
    h("p", { class: "muted small" }, "Try “All”, or switch off “Show only issues”."));

  // Filters: by type, plus "only issues". Applied by hiding cards (no re-render, so open/closed notes are kept).
  let type = "all";
  const onlyIssues = h("input", { type: "checkbox", id: "only-issues" });
  const counts = result.mix;
  const filterBtns = [["all", `All (${result.questions.length})`], ["role_skill", `Role-skill (${counts.role_skill})`],
    ["behavioural", `Behavioural (${counts.behavioural})`], ["situational", `Situational (${counts.situational})`]]
    .map(([k, lbl]) => h("button", { class: `filter t-${k}`, type: "button", "aria-pressed": String(k === "all"),
      onclick: (e) => { type = k; filterBtns.forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); apply(); } },
      k !== "all" ? h("span", { class: `swatch sw-${k}`, "aria-hidden": "true" }) : null, lbl));
  function apply() {
    let shown = 0;
    result.questions.forEach((q, i) => {
      const hasIssue = (q.issues || []).some((x) => !x.advisory);
      const vis = (type === "all" || q.type === type) && (!onlyIssues.checked || hasIssue);
      cards[i].hidden = !vis;
      shown += vis;
    });
    emptyFilter.hidden = shown > 0;
  }
  onlyIssues.addEventListener("change", apply);
  const nIssues = result.questions.filter((q) => (q.issues || []).some((x) => !x.advisory)).length;

  els.results.replaceChildren(
    h("section", { class: "card pad result-head" },
      h("div", {}, h("h2", {}, `Interview kit: ${result.role_title || "Role"}`), metaPills(result)),
      actionsBar(result, entry.jd)),
    scorecard(result, CONFIG?.mixMin),
    warningsBlock(result),
    unclearPanel(result),
    h("section", { class: "qa-layout", "aria-label": "Questions" },
      h("div", {},
        h("div", { class: "filters no-print", role: "group", "aria-label": "Filter questions" }, filterBtns,
          h("span", { class: "spacer" }),
          h("label", { class: "toggle", for: "only-issues" }, onlyIssues, `Show only issues (${nIssues})`)),
        list, emptyFilter),
      pane.el));
}

// ---------- compare ----------
function renderCompare(entry, errors, retry) {
  const order = ["v1", "final"];
  const cols = order.map((k) => {
    const r = entry.results[k];
    if (!r) return h("div", { class: "compare-col" }, errors[k] ? errorCard(errors[k], retry) : null);
    return h("div", { class: "compare-col" },
      h("div", { class: "card pad" }, h("div", { class: "col-title" }, h("span", {}, r.promptLabel)), metaPills(r),
        h("div", { style: null }, actionsBar(r, null))),
      scorecard(r, CONFIG?.mixMin),
      warningsBlock(r),
      unclearPanel(r),
      h("div", { class: "qlist" }, r.questions.map((q) => questionCard(q, { compact: true }))));
  });
  const [a, b] = order.map((k) => entry.results[k]);
  const delta = a && b ? h("section", { class: "card pad result-head" },
    h("div", {}, h("h2", {}, `Compare: ${b.role_title || a.role_title || "Role"}`),
      h("p", { class: "muted" }, `Same JD, two prompt versions. V1 ${a.checklist.score}/6 (attempt 1: ${a.history[0].score}/6) vs Final ${b.checklist.score}/6 (attempt 1: ${b.history[0].score}/6).`)),
    h("div", { class: "verdicts" }, [a, b].map((r) => h("span", { class: `verdict ${r.checklist.pass ? "pass" : "fail"}` },
      icon(r.checklist.pass ? "check" : "cross"), `${r.promptLabel}: ${r.checklist.pass ? "PASS" : "FAIL"} ${r.checklist.score}/6`)))) : null;
  els.results.replaceChildren(...[delta, h("div", { class: "compare-grid" }, cols)].filter(Boolean));
}

// ---------- history ----------
function openHistory() {
  historyDrawer(loadHistory(), {
    onOpen: (e) => {
      current = e;
      els.jd.value = e.jd; updateCount();
      show(e);
      toast("Opened saved run");
    },
    onDelete: (e) => { deleteRun(e.id); toast("Run deleted"); },
    onClear: () => { clearHistory(); toast("History cleared"); },
    onClose: () => els.history.focus(),
  });
}

init();
