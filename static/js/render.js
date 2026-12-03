// Rendering. SECURITY: AI output is NEVER inserted with innerHTML. Every string goes through textContent
// (via h() below) or an SVG attribute, so a question like "<img onerror=...>" is shown as plain text.

import { TYPE_LABEL } from "./export.js";
import { blocksApproval, hardIssues, isReady, readyQuestions } from "./logic.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const TYPES = ["role_skill", "behavioural", "situational"];

/** Safe element builder: h("div", {class: "x", onclick: fn}, "text", child). Strings become text nodes. */
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const ICON_PATHS = {
  check: "M5 12.5l4.5 4.5L19 7.5",
  cross: "M6 6l12 12M18 6L6 18",
  warn: "M12 3l10 18H2zM12 10v5M12 18h.01",
  info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 11v6M12 7h.01",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  chev: "M9 6l6 6-6 6",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  md: "M4 5h16v14H4zM7 15V9l2.5 3L12 9v6M16 9v6M14 13l2 2 2-2",
  csv: "M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6M8 13h8M8 17h8",
  word: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13l1.5 5L12 14l1.5 4L15 13",
  print: "M7 9V3h10v6M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2M7 14h10v7H7z",
  refresh: "M20 11a8 8 0 0 0-14.6-4.5L4 8M4 4v4h4M4 13a8 8 0 0 0 14.6 4.5L20 16M20 20v-4h-4",
  trash: "M4 7h16M10 11v6M14 11v6M5 7l1 13h12l1-13M9 7V4h6v3",
  open: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  close: "M6 6l12 12M18 6L6 18",
  pin: "M9 4h6l-1 6 4 4H6l4-4zM12 14v7",
  edit: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4",
  undo: "M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3",
};

export function icon(name, cls = "icon") {
  const s = document.createElementNS(SVG_NS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", cls);
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "2.2");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  const p = document.createElementNS(SVG_NS, "path");
  p.setAttribute("d", ICON_PATHS[name] || ICON_PATHS.info);
  s.append(p);
  return s;
}

/** Status is always icon + text, never colour alone. */
export function statusLabel(pass, { passText = "Pass", failText = "Fail" } = {}) {
  return [icon(pass ? "check" : "cross"), pass ? passText : failText];
}

// ---------- toasts ----------
/** action = {label, fn}: adds a button (e.g. "Undo") and keeps the toast up longer. */
export function toast(msg, kind = "", action = null) {
  const root = document.getElementById("toasts");
  if (!root) return;
  const t = h("div", { class: `toast ${kind}` }, icon(kind === "bad" ? "warn" : "check"), msg,
    action ? h("button", { class: "toast-action", type: "button", onclick: () => { t.remove(); action.fn(); } }, action.label) : null);
  root.append(t);
  setTimeout(() => t.remove(), action ? 8000 : 3200);
}

// ---------- empty / loading / error ----------
export function emptyState(hints) {
  return h("div", { class: "card empty" },
    h("div", { class: "big", "aria-hidden": "true" }, "🎯"),
    h("h2", {}, "Your interview kit will appear here"),
    h("p", { class: "muted" }, "Paste a job description above, or load a sample, then press Generate."),
    h("ul", {}, hints.map((x) => h("li", {}, x))));
}

const STEPS = [
  ["read", "Analysing JD"], ["generate", "Writing questions"], ["checks", "Running checks"],
  ["judge", "Judge reviewing"], ["coverage", "Mapping coverage"], ["done", "Done"],
];

/** Loading card with a step tracker driven by real server progress events. Returns {el, update(evt)}. */
export function loadingState(title) {
  const items = {};
  const list = h("ol", { class: "tracker" }, STEPS.map(([k, label]) => {
    items[k] = h("li", {}, h("span", { class: "bullet", "aria-hidden": "true" }), h("span", { class: "lbl" }, label));
    return items[k];
  }));
  const status = h("p", { class: "muted small" }, "Starting…");
  const el = h("div", { class: "card pad" },
    h("div", { class: "loading-head" }, h("h2", { class: "section-title" }, title), status),
    list,
    h("div", { class: "skeleton", "aria-hidden": "true" }, h("div", { class: "skel" }), h("div", { class: "skel" }), h("div", { class: "skel" })));

  function mark(key, state) {
    const li = items[key];
    if (!li) return;
    li.classList.remove("active", "done");
    li.classList.add(state === "start" ? "active" : "done");
    const b = li.querySelector(".bullet");
    b.replaceChildren(state === "start" ? "" : icon("check", "icon"));
  }
  function update(e) {
    if (e.step === "repair") {
      // A repair re-runs the checks and the Judge: show it as an extra step and reset those two.
      if (!items.repair) {
        items.repair = h("li", {}, h("span", { class: "bullet", "aria-hidden": "true" }), h("span", { class: "lbl" }, "Auto-fixing"));
        list.insertBefore(items.repair, items.done);
      }
      if (e.state === "start") ["checks", "judge"].forEach((k) => items[k].classList.remove("done", "active"));
    }
    mark(e.step, e.state);
    const label = (STEPS.find(([k]) => k === e.step) || [0, "Auto-fixing"])[1];
    status.textContent = e.step === "done" ? "Done" : `${label}${e.attempt > 1 ? ` (attempt ${e.attempt})` : ""}…`;
  }
  return { el, update };
}

export function errorCard(err, onRetry) {
  const hints = {
    TOO_SHORT: "Paste the whole JD, including the responsibilities and requirements sections.",
    TOO_LONG: "Remove company history, benefits and legal boilerplate. Keep role, duties and requirements.",
    NOT_A_JD: "The text needs a role, responsibilities and requirements.",
    RATE_LIMITED: "This protects the API key from overuse.",
    NETWORK: "Start the server with: python app.py",
    TIMEOUT: "The AI service was slow. A retry usually works.",
    NO_KEY: "Add OPENAI_API_KEY to the .env file, then restart the server.",
    AUTH: "Check OPENAI_API_KEY in .env, then restart the server.",
  };
  return h("div", { class: "card pad error-card", role: "alert" },
    h("h2", {}, icon("warn"), err.code === "NOT_A_JD" ? "That doesn't look like a job description" : "Something went wrong"),
    h("p", {}, err.message),
    hints[err.code] ? h("p", { class: "muted small" }, hints[err.code]) : null,
    onRetry && err.code !== "CANCELLED" ? h("div", {}, h("button", { class: "btn", type: "button", onclick: onRetry }, icon("refresh"), "Try again")) : null);
}

// ---------- scorecard ----------
export function mixDonut(mix, mixMin) {
  const total = TYPES.reduce((s, k) => s + (mix[k] || 0), 0) + (mix.unknown || 0);
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Question mix: ${TYPES.map((k) => `${TYPE_LABEL[k]} ${mix[k] || 0}`).join(", ")}${mix.unknown ? `, Unlabelled ${mix.unknown}` : ""}`);
  const r = 38, c = 2 * Math.PI * r;
  const track = document.createElementNS(SVG_NS, "circle");
  Object.entries({ cx: 50, cy: 50, r, fill: "none", "stroke-width": 14, class: "donut-track" }).forEach(([k, v]) => track.setAttribute(k, v));
  svg.append(track);
  let offset = 0;
  for (const k of [...TYPES, "unknown"]) {
    const n = mix[k] || 0;
    if (!n || !total) continue;
    const len = (n / total) * c;
    const seg = document.createElementNS(SVG_NS, "circle");
    // Each segment is a dashed circle; a 1.5px gap separates segments. Rotated so it starts at 12 o'clock.
    Object.entries({ cx: 50, cy: 50, r, fill: "none", "stroke-width": 14, class: `seg-${k}`,
      "stroke-dasharray": `${Math.max(len - 1.5, 0.5)} ${c}`, "stroke-dashoffset": -offset, transform: "rotate(-90 50 50)" })
      .forEach(([a, v]) => seg.setAttribute(a, v));
    svg.append(seg);
    offset += len;
  }
  const num = document.createElementNS(SVG_NS, "text");
  Object.entries({ x: 50, y: 52, "text-anchor": "middle", class: "donut-num" }).forEach(([k, v]) => num.setAttribute(k, v));
  num.textContent = String(total);
  const lbl = document.createElementNS(SVG_NS, "text");
  Object.entries({ x: 50, y: 64, "text-anchor": "middle", class: "donut-lbl" }).forEach(([k, v]) => lbl.setAttribute(k, v));
  lbl.textContent = "QUESTIONS";
  svg.append(num, lbl);

  const legend = h("ul", { class: "legend" }, [...TYPES, ...(mix.unknown ? ["unknown"] : [])].map((k) => {
    const min = mixMin?.[k];
    const ok = min == null || (mix[k] || 0) >= min;
    return h("li", {}, h("span", { class: `swatch sw-${k}`, "aria-hidden": "true" }),
      `${TYPE_LABEL[k]}: ${mix[k] || 0}`, min != null ? h("span", { class: "muted" }, ` (min ${min})`) : null,
      min != null && !ok ? h("span", { class: "verdict fail" }, icon("cross"), "short") : null);
  }));
  return h("div", { class: "mix" }, svg, legend);
}

function issueText(i) {
  const who = i.id != null ? `Q${i.id}: ` : i.ids ? `Q${i.ids.join(" & Q")}: ` : "";
  return who + (i.reason || "");
}

function checkChip(c) {
  const judgeState = c.judge == null ? "na" : c.judge.pass ? "pass" : "fail";
  const codeIssues = c.code.pass ? [] : c.code.issues;
  const judgeIssues = c.judge && !c.judge.pass ? c.judge.issues : [];
  return h("details", { class: `check ${c.pass ? "pass" : "fail"}` },
    h("summary", {}, icon(c.pass ? "check" : "cross"), h("span", {}, c.label),
      h("span", { class: "sr-only" }, c.pass ? " passed" : " failed"),
      c.disagree ? h("span", { class: "disagree", title: "Code and Judge disagree" }, icon("warn")) : null,
      c.advisory?.length ? h("span", { class: "disagree", title: "Judge advisory" }, icon("info")) : null,
      icon("chev", "icon chev")),
    h("div", { class: "body" },
      h("div", { class: "verdicts" },
        h("span", { class: `verdict ${c.code.pass ? "pass" : "fail"}` }, icon(c.code.pass ? "check" : "cross"), `Code: ${c.code.pass ? "pass" : "fail"}`),
        h("span", { class: `verdict ${judgeState}` }, judgeState === "na" ? icon("info") : icon(judgeState === "pass" ? "check" : "cross"),
          judgeState === "na" ? (["count", "mix"].includes(c.key) ? "Judge: not used (code decides)" : "Judge: unavailable") : `Judge: ${judgeState}`)),
      c.disagree ? h("p", { class: "disagree" }, icon("warn"), "Code and Judge disagree. Both views are shown; the check fails if either fails.") : null,
      h("p", {}, c.code.detail),
      codeIssues.length ? h("div", {}, h("strong", {}, "Code found:"), h("ul", { class: "issues" }, codeIssues.map((i) => h("li", {}, issueText(i))))) : null,
      judgeIssues.length ? h("div", {}, h("strong", {}, "Judge found:"), h("ul", { class: "issues" }, judgeIssues.map((i) => h("li", {}, issueText(i))))) : null,
      c.advisory?.length ? h("div", {}, h("strong", { class: "disagree" }, icon("warn"), "Judge advisory (does not change the score):"),
        h("ul", { class: "issues" }, c.advisory.map((i) => h("li", {}, issueText(i))))) : null));
}

export function scorecard(result, mixMin) {
  const cl = result.checklist;
  return h("section", { class: "card pad scorecard", "aria-label": "Checklist scorecard" },
    h("div", { class: `overall ${cl.pass ? "pass" : "fail"}` },
      h("div", {}, h("div", { class: "word" }, icon(cl.pass ? "check" : "cross"), cl.pass ? "PASS" : "FAIL"),
        h("div", { class: "score" }, `${cl.score}/${cl.total} checks`))),
    h("div", { class: "check-chips" }, cl.checks.map(checkChip)),
    mixDonut(result.mix, mixMin));
}

export function metaPills(result) {
  return h("div", { class: "meta" },
    h("span", { class: "pill" }, result.promptLabel),
    h("span", { class: "pill" }, `Model: ${result.model}`),
    repairPill(result),
    result.history?.length > 1 ? h("span", { class: "pill" }, `Scores: ${result.history.map((x) => `${x.score}/6`).join(" → ")}`) : null,
    h("span", { class: "pill" }, `${result.seconds}s`),
    result.edits ? h("span", { class: "pill repair" }, icon("edit"), `Edited: ${result.edits} change${result.edits > 1 ? "s" : ""}`) : null,
    result.judge?.available ? null : h("span", { class: "pill repair" }, icon("warn"), "Judge unavailable"));
}

function repairPill(result) {
  const shown = result.history?.[(result.shownAttempt || 1) - 1];
  if (result.repaired && shown?.kind === "fix") {
    const fixed = (result.questions || []).filter((q) => q.auto_fix?.resolved).map((q) => q.id);   // fixes that worked
    return h("span", { class: "pill repair" }, icon("refresh"), fixed.length ? `Auto-fixed Q${fixed.join(", Q")}` : "Auto-fix tried");
  }
  if (result.repaired) return h("span", { class: "pill repair" }, icon("refresh"), `Auto-repaired (attempt ${result.shownAttempt || 2})`);
  if (result.attempts > 1) return h("span", { class: "pill repair" }, icon("refresh"), "Repair tried; attempt 1 kept");
  return h("span", { class: "pill" }, "Attempt 1");
}

export function warningsBlock(result) {
  if (!result.warnings?.length && !result.judge?.summary) return null;
  return h("div", { class: "card pad", style: null },
    result.judge?.summary ? h("p", { class: "small" }, h("strong", {}, "Judge summary: "), result.judge.summary) : null,
    (result.warnings || []).map((w) => h("div", { class: "notice warn", role: "note" }, icon("warn"), w)));
}

// ---------- unclear requirements ----------
export function unclearPanel(result) {
  const list = result.unclear_requirements || [];
  const body = !list.length
    ? h("div", { class: "notice ok" }, icon("check"), "JD is clear: no vague requirements were flagged.")
    : h("div", { class: "unclear-grid" }, list.map((u) => h("article", { class: "unclear" },
      h("div", { class: "phrase" }, icon("warn"), h("span", {}, `"${u.phrase}"`)),
      u.in_jd === false ? h("span", { class: "verdict warn" }, icon("warn"), "Phrase not found word-for-word in the JD") : null,
      h("p", {}, u.why_unclear),
      h("p", { class: "ask" }, h("b", {}, "Ask the hiring manager: "), u.question_to_hiring_manager))));
  return h("section", { class: "card pad", "aria-labelledby": "unclear-title" },
    h("h2", { class: "section-title", id: "unclear-title" }, icon("warn"), `Unclear requirements (${list.length})`), body);
}

// ---------- JD pane + highlighting ----------
function esc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

/** Where a JD phrase sits in the JD: exact (ignoring case, spacing and punctuation), else the best-matching line. */
export function findPhrase(jd, phrase) {
  const words = String(phrase || "").match(/[a-z0-9+#]+/gi);
  if (!words) return null;
  const re = new RegExp(words.map(esc).join("[^a-z0-9+#]+"), "i");
  const m = re.exec(jd);
  if (m) return { start: m.index, end: m.index + m[0].length, exact: true };
  // Fuzzy fallback: highlight the line sharing the most words with the phrase.
  const want = new Set(words.map((w) => w.toLowerCase()));
  let best = null, pos = 0;
  for (const line of jd.split("\n")) {
    const score = (line.toLowerCase().match(/[a-z0-9+#]+/g) || []).filter((w) => want.has(w)).length;
    if (score && (!best || score > best.score)) best = { start: pos, end: pos + line.length, score, exact: false };
    pos += line.length + 1;
  }
  return best;
}

export function jdPane(jd) {
  const text = h("div", { class: "jd-text", tabindex: "0", "aria-label": "Job description preview" }, jd);
  const note = h("p", { class: "muted small", "aria-live": "polite" }, "Hover or click a “Linked to” phrase to highlight it here.");
  const el = h("aside", { class: "card jd-pane", "aria-label": "Job description preview" },
    h("div", { class: "head" }, h("h3", { class: "section-title" }, "JD preview"), note), text);
  function highlight(phrase) {
    const hit = findPhrase(jd, phrase);
    if (!hit) {
      text.replaceChildren(jd);
      note.textContent = `“${phrase}” was not found in the JD.`;
      return;
    }
    const mark = h("mark", {}, jd.slice(hit.start, hit.end));
    text.replaceChildren(jd.slice(0, hit.start), mark, jd.slice(hit.end));
    note.textContent = hit.exact ? "Exact phrase highlighted." : "No exact match: closest line highlighted.";
    text.scrollTop = Math.max(0, mark.offsetTop - text.offsetTop - text.clientHeight / 3);  // scroll the pane, not the page
  }
  function clear() { text.replaceChildren(jd); }
  return { el, highlight, clear };
}

// ---------- question cards ----------
/** Plain-English meaning of one validation problem: [short title, explanation]. The raw reason is shown under it. */
export function explainIssue(i, q = {}) {
  const r = i.reason || "";
  const byJudge = String(i.source || "").startsWith("judge");
  switch (i.check) {
    case "linked":
      if (/flagged as an unclear requirement/i.test(r)) {
        return ["Based on a vague requirement", "It is linked to a JD phrase that this kit also lists under “Unclear requirements”. "
          + "Asking about it means guessing what the role needs. Check that phrase with the hiring manager first."];
      }
      if (/no jd_reference/i.test(r)) return ["Not linked to the JD", "The question doesn't say which JD requirement it tests."];
      if (/not found in the JD/i.test(r)) {
        return ["Linked phrase not found in the JD", "The JD phrase it quotes isn't in the job description, so it may test something the role doesn't ask for."];
      }
      return ["Weak link to the JD", byJudge ? "The AI Judge thinks the question isn't really about the JD phrase it is linked to."
        : "Its link to the JD could not be confirmed."];
    case "no_duplicates": {
      const other = (i.ids || []).filter((x) => x !== q.id);
      return ["Too similar to another question", `It tests much the same thing as ${other.length ? other.map((x) => `Q${x}`).join(", ") : "another question"}, `
        + "so one of them adds little to the interview."];
    }
    case "specific_notes":
      return ["Answer guide too vague", "The “good answer” notes are too short or too generic to score an answer against. They should name concrete things to listen for."];
    case "appropriate":
      return byJudge ? ["Possibly unfair or out of scope", "The AI Judge thinks it touches a personal topic, or a skill the JD doesn't ask for."]
        : ["Personal topic", "It mentions a personal topic (such as age, family, religion or health) that must not come up in an interview."];
    case "mix":
      return ["Question type unclear", "Its type isn't role-skill, behavioural or situational, so it can't count toward the 3/3/2 mix."];
    default:
      return ["Flagged by a check", "One of the automatic checks flagged this question."];
  }
}

const FOUND_BY = { code: "Code check", judge: "AI Judge" };

/** Review panel for a flagged question: what was found, in plain words, and (on the main page) Approve. */
function reviewBox(q, hard, onApprove) {
  const blocked = blocksApproval(q);
  const approved = !!q.approved && !blocked;
  const groups = new Map();      // the same problem found by code AND Judge is explained once
  for (const i of hard) {
    const [title, text] = explainIssue(i, q);
    if (!groups.has(title)) groups.set(title, { text, details: [] });
    groups.get(title).details.push(`${FOUND_BY[i.source] || i.source}: ${i.reason}`);
  }
  const judgeOnly = hard.every((i) => i.source === "judge");
  return h("div", { class: `qreview${approved ? " approved" : ""}`, role: "note" },
    h("div", { class: "qreview-head" }, icon(approved ? "check" : "warn"),
      approved ? "Approved by you for the interview" : blocked ? "Replace before the interview" : "Needs review before the interview"),
    approved ? null : h("p", { class: "small" }, blocked
      ? "This can't be approved. Use Regenerate to replace it."
      : "An automatic check flagged this question. That doesn't always mean it is wrong"
        + (onApprove ? ": read what was found, then approve it or regenerate it." : ". Here is what was found.")),
    judgeOnly && !approved ? h("p", { class: "small" }, "Only the AI Judge flagged it; the code checks passed. The Judge can be strict, so use your own judgement.") : null,
    q.auto_fix && !q.auto_fix.resolved ? h("p", { class: "small" }, "It was already replaced once automatically, but the new version was flagged too.") : null,
    h("ul", { class: "qreview-list" }, [...groups].map(([title, g]) => h("li", {},
      h("strong", {}, `${title}. `), g.text,
      g.details.map((d) => h("span", { class: "qreview-detail" }, d))))),
    onApprove && !blocked ? h("div", { class: "qreview-actions no-print" },
      h("button", { class: `btn small approve${approved ? " on" : ""}`, type: "button", "aria-pressed": String(approved),
        "aria-label": `${approved ? "Withdraw approval of" : "Approve"} question ${q.id}`, onclick: () => onApprove(q) },
        icon(approved ? "undo" : "check"), approved ? "Withdraw approval" : "Approve for interview"),
      h("span", { class: "muted small" }, approved ? "It is listed in the final interview questions." : "Approving adds it to the final interview questions.")) : null);
}

export function questionCard(q, { onLink, onCopy, onRegen, onLock, onUndo, onApprove, canUndo = false, regenDisabled = false, compact = false } = {}) {
  const issues = q.issues || [];
  const hard = hardIssues(q);
  const notes = issues.filter((i) => i.advisory);
  const linkOk = q.link_match && !["notfound", "missing"].includes(q.link_match);
  const linkBtn = h("button", { class: "link-btn", type: "button", "aria-label": `Highlight linked JD phrase: ${q.jd_reference || "none"}` },
    icon("link"), h("span", {}, "Linked to: "), h("q", {}, q.jd_reference || "none"),
    q.link_match ? h("span", { class: `match ${linkOk ? "" : "bad"}` }, linkOk ? q.link_match : "not in JD") : null);
  if (onLink) {
    linkBtn.addEventListener("mouseenter", () => onLink(q.jd_reference, linkBtn));
    linkBtn.addEventListener("focus", () => onLink(q.jd_reference, linkBtn));
    linkBtn.addEventListener("click", () => onLink(q.jd_reference, linkBtn));
  }
  const review = hard.length ? (isReady(q) ? " approved" : " needs-review") : "";
  return h("article", { class: `card qcard t-${q.type}${review}${q.locked ? " locked" : ""}`, "data-type": q.type, "data-qid": q.id, "aria-labelledby": `q-${q.id}-${compact ? "c" : "m"}` },
    h("div", { class: "qtop" },
      h("span", { class: "qnum" }, q.id),
      h("span", { class: `badge t-${q.type}` }, TYPE_LABEL[q.type] || "Unlabelled"),
      q.type === "unknown" && q.type_raw ? h("span", { class: "muted small" }, `(model said “${q.type_raw}”)`) : null,
      q.auto_fix?.resolved ? h("span", { class: "badge fixed", title: "Replaced automatically after it failed a check, then re-checked" }, icon("refresh"), "Auto-fixed") : null,
      q.regenerated ? h("span", { class: "badge regen" }, icon("refresh"), "Regenerated") : null,
      h("span", { class: "qactions no-print" },
        canUndo && onUndo ? h("button", { class: "btn small ghost", type: "button", "aria-label": `Undo regenerate of question ${q.id}`, onclick: () => onUndo(q) }, icon("undo"), "Undo") : null,
        onLock ? h("button", { class: `btn small ghost lock${q.locked ? " on" : ""}`, type: "button", "aria-pressed": String(!!q.locked),
          "aria-label": `${q.locked ? "Unlock" : "Lock"} question ${q.id}`, title: q.locked ? "Locked: kept by Regenerate all" : "Lock: keep this question when using Regenerate all",
          onclick: () => onLock(q) }, icon("pin"), q.locked ? "Locked" : "Lock") : null,
        onRegen ? h("button", { class: "btn small ghost regen-btn", type: "button", "aria-label": `Regenerate question ${q.id}`, "aria-haspopup": "dialog",
          disabled: regenDisabled || null, title: regenDisabled ? "Another question is being regenerated" : "Replace this question",
          onclick: (e) => onRegen(q, e.currentTarget.closest(".qcard")) }, icon("refresh"), "Regenerate") : null,
        onCopy ? h("button", { class: "btn small ghost copy", type: "button", "aria-label": `Copy question ${q.id}`, onclick: () => onCopy(q) }, icon("copy"), "Copy") : null)),
    h("p", { class: "qtext", id: `q-${q.id}-${compact ? "c" : "m"}` }, q.question),
    h("div", { class: "qlinks" }, linkBtn,
      (q.requirement_ids || []).map((rid) => h("span", { class: "req-tag", title: "JD requirement this question covers" }, `Covers ${rid}`))),
    q.skill_tested && !compact ? h("p", { class: "qskill" }, `Skill tested: ${q.skill_tested}`) : null,
    h("details", { class: "goodans", open: !compact },
      h("summary", {}, "What a good answer looks like"),
      h("ul", {}, (q.good_answer || []).map((g) => h("li", {}, g)))),
    hard.length ? reviewBox(q, hard, onApprove) : null,
    q.auto_fix ? h("details", { class: "autofix" },
      h("summary", {}, q.auto_fix.resolved ? "Why was this replaced automatically?" : "First automatic replacement"),
      h("p", { class: "small" }, "The first version failed a check, so it was replaced and the full set was checked again:"),
      h("ul", {}, (q.auto_fix.problems || []).map((p) => h("li", {}, p))),
      q.auto_fix.previous ? h("p", { class: "small muted" }, "First version: ", h("q", {}, q.auto_fix.previous)) : null) : null,
    notes.length ? h("div", { class: "qnotes" }, notes.map((i) =>
      h("p", {}, icon("info"), h("strong", {}, `Judge note (${i.label}, not scored): `), i.reason))) : null);
}

// ---------- final interview questions ----------
/** Only ready questions (passed every check, or approved), numbered 1..n, without review notes: the interviewer's copy. */
export function finalSection(result, { onCopy, onWord, onPrint } = {}) {
  const qs = readyQuestions(result.questions);
  return h("section", { class: "card pad final-qs", "aria-labelledby": "final-title" },
    h("div", { class: "final-head" },
      h("div", {},
        h("h2", { class: "section-title", id: "final-title" }, icon("check"), "Final interview questions"),
        h("p", { class: "muted small" }, "Only questions that passed every check, or that you approved, are listed here. This is the copy to give the interviewer.")),
      h("div", { class: "toolbar no-print" },
        onCopy ? h("button", { class: "btn small", type: "button", disabled: !qs.length || null, onclick: onCopy }, icon("copy"), "Copy") : null,
        onWord ? h("button", { class: "btn small", type: "button", disabled: !qs.length || null, onclick: onWord }, icon("word"), "Word") : null,
        onPrint ? h("button", { class: "btn small", type: "button", disabled: !qs.length || null, onclick: onPrint,
          title: "Prints only these questions" }, icon("print"), "Print") : null)),
    qs.length ? h("ol", { class: "final-list" }, qs.map((q, n) => h("li", {},
      h("div", { class: "fq-top" }, h("span", { class: "qnum" }, n + 1),
        h("span", { class: `badge t-${q.type}` }, TYPE_LABEL[q.type] || "Unlabelled")),
      h("p", { class: "fq-text" }, q.question),
      q.skill_tested ? h("p", { class: "qskill" }, `Skill tested: ${q.skill_tested}`) : null,
      h("div", { class: "fq-good" }, h("strong", {}, "What a good answer looks like"),
        h("ul", {}, (q.good_answer || []).map((g) => h("li", {}, g)))))))
      : h("p", { class: "muted" }, "No question is ready yet. Review the flagged questions above: approve or regenerate them."));
}

// ---------- clarification (JD too vague to write questions without guessing) ----------
/** c = result.clarification. onSubmit(answers [{topic, answer}], extraText); onAnyway() generates regardless. */
export function clarificationCard(c, { onSubmit, onAnyway } = {}) {
  const fields = (c.questions || []).map((q, i) => {
    const ta = h("textarea", { id: `clar-${i}`, rows: "2", maxlength: "500", placeholder: "Your answer" });
    return { q, ta, el: h("div", { class: "clar-q" },
      h("label", { for: `clar-${i}` }, h("strong", {}, q.topic), q.why ? h("span", { class: "muted" }, ` · ${q.why}`) : null),
      h("p", { class: "small" }, q.question), ta) };
  });
  const extra = h("textarea", { id: "clar-extra", rows: "3", maxlength: "1500",
    placeholder: "For example: main duties, tools and systems, must-have skills, years of experience" });
  return h("section", { class: "card pad clarify", "aria-labelledby": "clar-title" },
    h("h2", { class: "section-title", id: "clar-title" }, icon("info"), "A few details are needed before writing questions"),
    h("p", {}, c.reason, " Rather than guess, the assistant needs a little more information. Answer what you can, or ask the hiring manager."),
    c.found?.length ? h("p", { class: "small muted" }, h("strong", {}, "Already clear in the JD: "), c.found.join(" · ")) : null,
    h("div", { class: "clar-list" }, fields.map((f) => f.el),
      h("div", { class: "clar-q" }, h("label", { for: "clar-extra" }, h("strong", {}, "Anything else the role needs?")), extra)),
    h("p", { class: "muted small" }, "Your answers are added to the end of the JD, under “Clarifications from the hiring manager”, so the questions can quote them."),
    h("div", { class: "actions-row" },
      onSubmit ? h("button", { class: "btn primary", type: "button",
        onclick: () => onSubmit(fields.map((f) => ({ topic: f.q.topic, answer: f.ta.value })), extra.value) },
        icon("refresh"), "Add answers and generate") : null,
      onAnyway ? h("button", { class: "btn", type: "button", onclick: onAnyway,
        title: "Writes questions only from the clear parts of the JD" }, "Generate anyway") : null));
}

// ---------- history drawer ----------
export function historyDrawer(entries, { onOpen, onDelete, onClear, onClose }) {
  const close = () => { root.remove(); onClose?.(); };
  const list = entries.length ? entries.map((e) => {
    const res = Object.values(e.results);
    return h("div", { class: "hist" },
      h("div", { class: "row" }, h("span", { class: "title" }, e.title || "Untitled role"),
        h("span", { class: "muted small" }, new Date(e.ts).toLocaleString())),
      h("div", { class: "row" }, h("div", { class: "verdicts" }, res.map((r) =>
        h("span", { class: `verdict ${r.checklist.pass ? "pass" : "fail"}` }, icon(r.checklist.pass ? "check" : "cross"),
          `${r.promptLabel}: ${r.checklist.score}/${r.checklist.total}`))),
        h("div", { class: "toolbar" },
          h("button", { class: "btn small", type: "button", onclick: () => { close(); onOpen(e); } }, icon("open"), "Open"),
          h("button", { class: "btn small ghost", type: "button", "aria-label": `Delete run ${e.title}`, onclick: (ev) => { onDelete(e); ev.currentTarget.closest(".hist").remove(); } }, icon("trash"), "Delete"))));
  }) : [h("p", { class: "muted" }, "No saved runs yet. Each generation is saved here automatically (last 10).")];

  const panel = h("div", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-labelledby": "hist-title" },
    h("header", {}, h("h2", { class: "section-title", id: "hist-title" }, "History (last 10)"),
      h("div", { class: "toolbar" },
        entries.length ? h("button", { class: "btn small ghost", type: "button", onclick: () => { onClear(); close(); } }, "Clear all") : null,
        h("button", { class: "btn small", type: "button", "aria-label": "Close history", onclick: close }, icon("close")))),
    h("div", { class: "list" }, list));
  const root = h("div", {}, h("div", { class: "drawer-backdrop", onclick: close }), panel);
  root.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Tab") {  // keep focus inside the dialog
      const f = panel.querySelectorAll("button");
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  document.getElementById("drawer-root").replaceChildren(root);
  panel.querySelector("button")?.focus();
}
