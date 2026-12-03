// Exports: plain text (copy), Markdown, CSV and file download. Everything is built from the result the server
// returned; nothing is re-scored here.
import { blocksApproval, hardIssues, isReady, readyQuestions } from "./logic.js";

export const TYPE_LABEL = { role_skill: "Role-skill", behavioural: "Behavioural", situational: "Situational", unknown: "Unlabelled" };

export function questionText(q) {
  const lines = [`${q.id}. [${TYPE_LABEL[q.type] || "Unlabelled"}] ${q.question}`, `   Linked to: "${q.jd_reference || "none"}"`,
    "   What a good answer looks like:"];
  for (const g of q.good_answer || []) lines.push(`   - ${g}`);
  return lines.join("\n");
}

export function asPlainText(result) {
  const cl = result.checklist;
  const head = [`Interview questions: ${result.role_title || "Role"}`,
    `Checklist: ${cl.pass ? "PASS" : "FAIL"} (${cl.score}/${cl.total}) · prompt ${result.promptLabel} · attempts ${result.attempts}`, ""];
  return head.concat(result.questions.map(questionText)).join("\n\n");
}

/** The interviewer's copy: only ready questions (passed every check, or approved), numbered 1..n, no review notes. */
export function interviewerText(result) {
  const qs = readyQuestions(result.questions);
  const blocks = qs.map((q, n) => {
    const lines = [`${n + 1}. [${TYPE_LABEL[q.type] || "Unlabelled"}] ${q.question}`];
    if (q.skill_tested) lines.push(`   Skill tested: ${q.skill_tested}`);
    lines.push("   What a good answer looks like:");
    for (const g of q.good_answer || []) lines.push(`   - ${g}`);
    return lines.join("\n");
  });
  return [`Interview questions: ${result.role_title || "Role"}`].concat(blocks).join("\n\n");
}

/** Review status in words, for the Markdown and CSV exports (the recruiter's working copy). */
export function reviewStatus(q) {
  if (!hardIssues(q).length) return q.auto_fix ? "Ready (auto-fixed)" : "Ready";
  if (isReady(q)) return "Approved by you";
  return blocksApproval(q) ? "Needs replacing" : "Needs review";
}

/** Markdown special characters are escaped so AI text can't inject links/images into the exported file. */
function md(s) { return String(s ?? "").replace(/([\\`*_{}\[\]<>()#+!|])/g, "\\$1"); }

export function toMarkdown(result) {
  const cl = result.checklist;
  const out = [`# Interview questions: ${md(result.role_title || "Role")}`, "",
    `Prompt: ${md(result.promptLabel)} · Model: ${md(result.model)} · Attempts: ${result.attempts}${result.repaired ? " (auto-repaired)" : ""}`, "",
    `## Checklist: ${cl.pass ? "PASS" : "FAIL"} (${cl.score}/${cl.total})`, "", "| Check | Result | Code | Judge |", "|---|---|---|---|"];
  for (const c of cl.checks) {
    const j = c.judge == null ? "n/a" : c.judge.pass ? "pass" : "fail";
    out.push(`| ${md(c.label)} | ${c.pass ? "✅ PASS" : "❌ FAIL"} | ${md(c.code.detail)} | ${j} |`);
  }
  if (result.warnings?.length) out.push("", "**Warnings:**", ...result.warnings.map((w) => `- ${md(w)}`));
  out.push("", "## Unclear requirements");
  if (!result.unclear_requirements.length) out.push("", "None flagged: the JD looks clear.");
  for (const u of result.unclear_requirements) {
    out.push("", `- **"${md(u.phrase)}"**: ${md(u.why_unclear)}`, `  - Ask the hiring manager: ${md(u.question_to_hiring_manager)}`);
  }
  out.push("", "## Questions");
  for (const q of result.questions) {
    out.push("", `### ${q.id}. ${md(q.question)}`, "", `*${TYPE_LABEL[q.type] || "Unlabelled"}* · Linked to: "${md(q.jd_reference)}"`, "",
      "**What a good answer looks like:**", ...(q.good_answer || []).map((g) => `- ${md(g)}`));
    out.push("", `**Status:** ${reviewStatus(q)}`);
    if (q.auto_fix) out.push(`- Auto-fixed. The first version had this problem: ${md((q.auto_fix.problems || []).join("; "))}`);
    for (const i of q.issues || []) {
      out.push(i.advisory ? `- Judge note (not scored, ${md(i.label)}): ${md(i.reason)}`
        : `- ⚠️ Needs review (${md(i.source)}, ${md(i.label)}): ${md(i.reason)}`);
    }
  }
  return out.join("\n") + "\n";
}

/** CSV cell: quoted, and cells starting with = + - @ are prefixed so spreadsheets don't run them as formulas. */
export function csvCell(v) {
  let s = String(v ?? "");
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return `"${s.replace(/"/g, '""')}"`;
}

export function csvRows(rows) {
  return "﻿" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n";  // BOM so Excel reads UTF-8
}

export function toCSV(result) {
  const rows = [["#", "Type", "Question", "Linked JD phrase", "Skill tested", "What a good answer looks like", "Issues", "Status"]];
  for (const q of result.questions) {
    rows.push([q.id, TYPE_LABEL[q.type] || "Unlabelled", q.question, q.jd_reference, q.skill_tested,
      (q.good_answer || []).join(" | "), (q.issues || []).map((i) => `${i.label} (${i.source}): ${i.reason}`).join(" | "),
      reviewStatus(q)]);
  }
  return csvRows(rows);
}

export function download(filename, content, type) {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Fallback for browsers/contexts without the async clipboard API.
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.className = "sr-only";
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok;
  }
}

export function slug(s) {
  return String(s || "role").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "role";
}
