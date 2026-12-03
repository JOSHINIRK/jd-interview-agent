// Main page controller: input panel, generate (single or compare), results, filters, exports, history.
import * as api from "./api.js";
import { coveragePanel } from "./coverage.js";
import { asPlainText, copyText, download, interviewerText, questionText, slug, toCSV, toMarkdown } from "./export.js";
import {
  clarificationCard, emptyState, errorCard, finalSection, h, historyDrawer, icon, jdPane, loadingState, metaPills,
  questionCard, scorecard, toast, unclearPanel,
} from "./render.js";
import { TYPE_LABEL } from "./export.js";
import {
  applyRegen, canUndo, clarifiedJD, createEditStack, isReady, lockedIds, mixAfterChange, passedMap, pendingReview,
  pushEdit, toggleApprove, toggleLock, undo,
} from "./logic.js";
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
  window.addEventListener("afterprint", () => {
    document.querySelectorAll("details").forEach((d) => { d.open = d.dataset.wasOpen === "true"; });
    document.body.classList.remove("print-final");     // set by the final section's own Print button
  });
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

/** allowVague: "Generate anyway" after the server asked for clarification. */
async function run(jdText = els.jd.value, forceMode = null, { allowVague = false } = {}) {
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
    api.generateStream(jd, k, { autoRepair, allowVague, signal: running.signal, onProgress: loaders[i].update })));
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
  // The JD was too vague to write questions without guessing: ask, don't generate.
  const unclear = Object.values(results).find((r) => r.needsClarification);
  if (unclear) { showClarification(jd, unclear, compare ? "compare" : "single"); return; }
  resetEdits();
  current = { id: newId(), ts: Date.now(), mode: compare ? "compare" : "single", jd, results,
    title: Object.values(results)[0].role_title || "Untitled role" };
  if (!saveRun(current)) toast("History could not be saved (browser storage unavailable).", "bad");
  show(current, errors, retry);
  const scores = Object.values(results).map((r) => `${r.promptLabel}: ${r.checklist.pass ? "PASS" : "FAIL"} ${r.checklist.score}/6`).join(" · ");
  toast(scores);
}

function showClarification(jd, result, mode) {
  els.results.classList.remove("static");
  const card = clarificationCard(result.clarification, {
    onSubmit: (answers, extra) => {
      const next = clarifiedJD(jd, answers, extra);
      if (!next) { toast("Answer at least one question, or use Generate anyway.", "bad"); return; }
      els.jd.value = next; setItem("jdia.draft", next); updateCount();
      run(next, mode);
    },
    onAnyway: () => run(jd, mode, { allowVague: true }),
  });
  els.results.replaceChildren(card);
  card.querySelector("textarea")?.focus();
  toast("This JD needs a few details before questions can be written");
}

function show(entry, errors = {}, retry = null) {
  if (entry.mode === "compare") renderCompare(entry, errors, retry);
  else renderSingle(entry, Object.values(entry.results)[0]);
}

// ---------- single result ----------
// View state that survives re-renders after an edit (filters, which card is busy, which cards just changed).
const view = { type: "all", onlyIssues: false, busyId: null, flash: [], rerender: false };
let edits = createEditStack();   // undo stack for the result on screen (reset on every new run / opened run)

function resetEdits() {
  edits = createEditStack();
  view.busyId = null;
  view.flash = [];
  view.rerender = false;
}

/** Replace the shown result after an edit, save it to history, and re-render. */
function commitResult(entry, result) {
  entry.results[result.promptVersion] = result;
  current = entry;
  if (!saveRun(entry)) toast("History could not be saved (browser storage unavailable).", "bad");
  renderSingle(entry, result);
}

function regenBody(entry, result, extra) {
  return {
    jd: entry.jd, promptVersion: result.promptVersion, questions: result.questions,
    requirements: result.requirements || [], unclear_requirements: result.unclear_requirements || [],
    previousPassed: passedMap(result.checklist), ...extra,
  };
}

async function doRegenerate(entry, result, q, { reason, type }) {
  view.busyId = q.id;
  renderSingle(entry, result);
  try {
    const resp = await api.regenerateQuestion(regenBody(entry, result, { targetId: q.id, reason, type }));
    pushEdit(edits, result, [q.id]);
    const next = applyRegen(result, resp);
    view.busyId = null;
    view.flash = [q.id];
    commitResult(entry, next);
    const regress = resp.regressions?.length ? ` · now failing: ${resp.regressions.join(", ")}` : "";
    toast(`Question ${q.id} replaced. Checklist: ${next.checklist.score}/${next.checklist.total}${regress}`,
      resp.regressions?.length ? "bad" : "", { label: "Undo", fn: () => doUndo(entry) });
  } catch (e) {
    view.busyId = null;
    renderSingle(entry, result);
    toast(`Couldn't regenerate question ${q.id}: ${e.message}`, "bad", { label: "Retry", fn: () => doRegenerate(entry, current.results[result.promptVersion], q, { reason, type }) });
  }
}

async function doRegenerateUnlocked(entry, result) {
  const locked = lockedIds(result.questions);
  const targets = result.questions.filter((q) => !q.locked).map((q) => q.id);
  if (!targets.length) { toast("Every question is locked. Unlock at least one to regenerate.", "bad"); return; }
  view.busyId = "all";
  renderSingle(entry, result);
  try {
    const resp = await api.regenerateUnlocked(regenBody(entry, result, { lockedIds: locked }));
    pushEdit(edits, result, targets);
    const next = applyRegen(result, resp);
    view.busyId = null;
    view.flash = targets;
    commitResult(entry, next);
    const regress = resp.regressions?.length ? ` · now failing: ${resp.regressions.join(", ")}` : "";
    toast(`Replaced ${targets.length} unlocked question(s), kept ${locked.length} locked. Checklist: ${next.checklist.score}/${next.checklist.total}${regress}`,
      resp.regressions?.length ? "bad" : "", { label: "Undo", fn: () => doUndo(entry) });
  } catch (e) {
    view.busyId = null;
    renderSingle(entry, result);
    toast(`Regenerate all failed: ${e.message}`, "bad", { label: "Retry", fn: () => doRegenerateUnlocked(entry, current.results[result.promptVersion]) });
  }
}

function doUndo(entry) {
  const shown = Object.values(entry.results)[0];
  const back = undo(edits, shown);
  if (!back) { toast("Nothing to undo."); return; }
  view.flash = [];
  commitResult(entry, back);
  toast(`Undone. Checklist: ${back.checklist.score}/${back.checklist.total}`);
}

/** Small popover inside the card: reason, optional type change with a live 3/3/2 warning, Confirm / Cancel. */
function openRegenPopover(entry, result, q, cardEl) {
  if (q.locked) return;   // a locked question is kept as it is; unlock it to regenerate
  cardEl.querySelector(".regen-pop")?.remove();
  const reason = h("textarea", { id: `reason-${q.id}`, rows: "2", maxlength: "300", placeholder: "Optional: why replace it?" });
  const quick = ["too generic", "already asked", "make it harder", "cover a missed requirement"].map((t) =>
    h("button", { class: "chip-btn", type: "button", onclick: () => { reason.value = reason.value ? `${reason.value}, ${t}` : t; reason.focus(); } }, t));
  const typeSel = h("select", { id: `type-${q.id}` },
    h("option", { value: "keep" }, `Keep same (${TYPE_LABEL[q.type] || "Unlabelled"})`),
    ["role_skill", "behavioural", "situational"].filter((t) => t !== q.type).map((t) => h("option", { value: t }, TYPE_LABEL[t])));
  const warn = h("p", { class: "validation", "aria-live": "polite" });
  const syncWarn = () => {
    const m = mixAfterChange(result.questions, q.id, typeSel.value, CONFIG?.mixMin);
    warn.className = `validation ${m.ok ? "ok" : "warn"}`;
    warn.replaceChildren(icon(m.ok ? "check" : "warn"), m.ok ? "Mix stays valid (3/3/2)"
      : `This breaks the 3/3/2 mix: short of ${Object.entries(m.short).map(([k, v]) => `${TYPE_LABEL[k]} by ${v}`).join(", ")}. The checklist will show a Mix failure.`);
  };
  typeSel.addEventListener("change", syncWarn);
  syncWarn();
  const close = () => { pop.remove(); cardEl.querySelector(".regen-btn")?.focus(); };
  const pop = h("div", { class: "regen-pop", role: "dialog", "aria-label": `Regenerate question ${q.id}` },
    h("label", { for: `reason-${q.id}`, class: "small" }, h("strong", {}, "Reason"), " (optional)"), reason,
    h("div", { class: "chips" }, quick),
    h("label", { for: `type-${q.id}`, class: "small" }, h("strong", {}, "Question type")), typeSel, warn,
    h("p", { class: "muted small" }, "Makes 2 AI calls (new question + Judge re-check of all 10). Other questions stay as they are."),
    h("div", { class: "actions-row" },
      h("button", { class: "btn primary small", type: "button", onclick: () => { pop.remove(); doRegenerate(entry, result, q, { reason: reason.value, type: typeSel.value }); } },
        icon("refresh"), "Regenerate"),
      h("button", { class: "btn small", type: "button", onclick: close }, "Cancel")));
  pop.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
  cardEl.querySelector(".qtop").after(pop);
  reason.focus();
}

function actionsBar(result, jd, entry = null) {
  const base = `interview-questions-${slug(result.role_title)}-${result.promptVersion}`;
  const nLocked = entry ? lockedIds(result.questions).length : 0;
  return h("div", { class: "toolbar no-print" },
    h("button", { class: "btn small", type: "button", onclick: async () => toast(await copyText(asPlainText(result)) ? "Copied all 10 questions" : "Copy failed", "") }, icon("copy"), "Copy all"),
    h("button", { class: "btn small", type: "button", onclick: () => { download(`${base}.md`, toMarkdown(result), "text/markdown"); toast("Markdown downloaded"); } }, icon("md"), "Markdown"),
    h("button", { class: "btn small", type: "button", onclick: () => { download(`${base}.csv`, toCSV(result), "text/csv"); toast("CSV downloaded"); } }, icon("csv"), "CSV"),
    h("button", { class: "btn small", type: "button", onclick: async () => {
      try { download(`${base}.docx`, await api.downloadWord(result)); toast("Word file downloaded"); } catch (e) { toast(e.message, "bad"); }
    } }, icon("word"), "Word"),
    h("button", { class: "btn small", type: "button", onclick: () => window.print() }, icon("print"), "Print / PDF"),
    jd ? h("button", { class: "btn small", type: "button", disabled: view.busyId != null || null,
      title: nLocked ? `Replaces the ${result.questions.length - nLocked} unlocked question(s); keeps ${nLocked} locked` : "Runs the full pipeline again",
      onclick: () => {
        if (entry && nLocked) { doRegenerateUnlocked(entry, result); return; }
        els.jd.value = jd; updateCount(); els.version.value = result.promptVersion; els.compare.checked = false;
        els.compare.dispatchEvent(new Event("change")); run(jd, "single");
      } }, icon("refresh"), nLocked ? `Regenerate all (keep ${nLocked} locked)` : "Regenerate all") : null);
}

function renderSingle(entry, result) {
  const pane = jdPane(entry.jd);
  let activeLink = null;
  let cards = [];
  // Two-way highlighting: requirement chip -> JD phrase + linked cards; card link -> JD phrase + requirement chips.
  const coverage = coveragePanel(result, {
    onReq: (req) => {
      cards.forEach((c, i) => c.classList.toggle("req-hl", !!req && (result.questions[i].requirement_ids || []).includes(req.id)));
      if (req) pane.highlight(req.text); else pane.clear();
    },
  });
  const onLink = (phrase, btn) => {
    activeLink?.classList.remove("active");
    activeLink = btn; btn.classList.add("active");
    pane.highlight(phrase);
    const card = btn.closest(".qcard");
    const q = result.questions.find((x) => String(x.id) === card?.dataset.qid);
    coverage.highlight(q?.requirement_ids || []);
  };
  const onCopy = async (q) => toast(await copyText(questionText(q)) ? `Copied question ${q.id}` : "Copy failed");
  const onRegen = (q, cardEl) => openRegenPopover(entry, result, q, cardEl);
  const onLock = (q) => {
    const next = toggleLock(result, q.id);
    commitResult(entry, next);
    toast(next.questions.find((x) => x.id === q.id).locked ? `Question ${q.id} locked: Regenerate all will keep it` : `Question ${q.id} unlocked`);
  };
  // Approve: the recruiter has read why a question was flagged and decides to use it anyway.
  const onApprove = (q) => {
    const next = toggleApprove(result, q.id);
    commitResult(entry, next);
    toast(next.questions.find((x) => x.id === q.id).approved ? `Question ${q.id} approved: added to the final interview questions`
      : `Approval withdrawn: question ${q.id} is back in review`);
  };
  cards = result.questions.map((q) => {
    const card = questionCard(q, { onLink, onCopy, onRegen, onLock, onApprove, onUndo: () => doUndo(entry), canUndo: canUndo(edits, q.id),
      regenDisabled: view.busyId != null });
    if (view.busyId === q.id || (view.busyId === "all" && !q.locked)) {
      card.classList.add("busy");
      card.setAttribute("aria-busy", "true");
      card.append(h("div", { class: "card-spinner", role: "status" }, h("span", { class: "spin", "aria-hidden": "true" }), "Regenerating…"));
    }
    if (view.flash.includes(q.id)) card.classList.add("swap-in");
    return card;
  });
  view.flash = [];
  const list = h("div", { class: "qlist" }, cards);
  // Questions that still need the recruiter (a check flagged them and they are not approved).
  const pendingQs = pendingReview(result.questions);
  const emptyTitle = h("p", {});
  const emptyHint = h("p", { class: "muted small" });
  const emptyFilter = h("div", { class: "card pad empty", hidden: true, role: "status" }, emptyTitle, emptyHint);

  // Filters: by type, plus "needs review only". Applied by hiding cards; state lives in `view` so edits keep it.
  const onlyIssues = h("input", { type: "checkbox", id: "only-issues", checked: view.onlyIssues || null });
  const counts = result.mix;
  const filterBtns = [["all", `All (${result.questions.length})`], ["role_skill", `Role-skill (${counts.role_skill})`],
    ["behavioural", `Behavioural (${counts.behavioural})`], ["situational", `Situational (${counts.situational})`]]
    .map(([k, lbl]) => h("button", { class: `filter t-${k}`, type: "button", "aria-pressed": String(k === view.type),
      onclick: (e) => { view.type = k; filterBtns.forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); apply(); } },
      k !== "all" ? h("span", { class: `swatch sw-${k}`, "aria-hidden": "true" }) : null, lbl));
  function apply() {
    let shown = 0;
    view.onlyIssues = onlyIssues.checked;
    result.questions.forEach((q, i) => {
      const vis = (view.type === "all" || q.type === view.type) && (!onlyIssues.checked || !isReady(q));
      cards[i].hidden = !vis;
      shown += vis;
    });
    emptyFilter.hidden = shown > 0;
    if (shown === 0) {
      const nothingToReview = onlyIssues.checked && pendingQs.length === 0;
      emptyTitle.textContent = nothingToReview
        ? "Nothing needs your review: every question passed all checks or was approved."
        : "No questions match this filter.";
      emptyHint.textContent = nothingToReview
        ? "Switch off “Needs review only” to see all questions."
        : "Try “All”, or switch off “Needs review only”.";
    }
  }
  onlyIssues.addEventListener("change", apply);
  // Questions that still need the recruiter: said here, in the review area, never in the interviewer's list.
  const pending = pendingQs.map((q) => `Q${q.id}`);
  const reviewNote = pending.length ? h("div", { class: "notice warn review-note", role: "note" }, icon("warn"),
    h("span", {}, `${pending.join(", ")} ${pending.length > 1 ? "need" : "needs"} your review before the interview. `
      + "Each card below explains what was found. Until you approve or regenerate "
      + `${pending.length > 1 ? "them, they are" : "it, it is"} left out of the final interview questions.`)) : null;
  const base = `interview-questions-${slug(result.role_title)}-${result.promptVersion}`;
  const final = finalSection(result, {
    onCopy: async () => toast(await copyText(interviewerText(result)) ? "Copied the final interview questions" : "Copy failed"),
    onWord: async () => {
      try { download(`${base}-interviewer.docx`, await api.downloadWord(result, "interviewer")); toast("Word file downloaded"); } catch (e) { toast(e.message, "bad"); }
    },
    onPrint: () => { document.body.classList.add("print-final"); window.print(); },
  });
  const y = window.scrollY;   // keep the reader's place when re-rendering after an edit

  // After the first render, only cards that just changed animate (the rest stay still while you work).
  els.results.classList.toggle("static", view.rerender);
  view.rerender = true;
  // Native replaceChildren() would show a null section (e.g. no warnings) as the text "null", so drop empty ones.
  els.results.replaceChildren(...[
    h("section", { class: "card pad result-head" },
      h("div", {}, h("h2", {}, `Interview kit: ${result.role_title || "Role"}`), metaPills(result)),
      actionsBar(result, entry.jd, entry)),
    scorecard(result, CONFIG?.mixMin),
    coverage.el,
    unclearPanel(result),
    h("section", { class: "qa-layout", "aria-label": "Question review" },
      h("div", {},
        h("h2", { class: "section-title review-title" }, icon("edit"), "Review questions"),
        h("div", { class: "filters no-print", role: "group", "aria-label": "Filter questions" }, filterBtns,
          h("span", { class: "spacer" }),
          h("label", { class: "toggle", for: "only-issues" }, onlyIssues, `Needs review only (${pendingQs.length})`)),
        reviewNote, list, emptyFilter),
      pane.el),
    final,
  ].filter(Boolean));
  apply();
  window.scrollTo({ top: y });
}

// ---------- compare ----------
function renderCompare(entry, errors, retry) {
  els.results.classList.remove("static");
  const order = ["v1", "final"];
  const cols = order.map((k) => {
    const r = entry.results[k];
    if (!r) return h("div", { class: "compare-col" }, errors[k] ? errorCard(errors[k], retry) : null);
    return h("div", { class: "compare-col" },
      h("div", { class: "card pad" }, h("div", { class: "col-title" }, h("span", {}, r.promptLabel)), metaPills(r),
        h("div", { style: null }, actionsBar(r, null))),
      scorecard(r, CONFIG?.mixMin),
      coveragePanel(r).el,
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
      resetEdits();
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
