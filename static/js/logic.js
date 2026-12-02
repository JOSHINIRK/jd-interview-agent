// Pure logic with no DOM access, so it can be unit-tested with `node --test tests/js`.
// Used by app.js (regenerate / undo / lock) and consistency views.

export const TYPES = ["role_skill", "behavioural", "situational"];
export const MIX_MIN = { role_skill: 3, behavioural: 3, situational: 2 };

/** Mix counts if question `id` became `newType` ("keep" = unchanged). Mirrors checklist.mix_after_change. */
export function mixAfterChange(questions, id, newType, mixMin = MIX_MIN) {
  const mix = { role_skill: 0, behavioural: 0, situational: 0, unknown: 0 };
  for (const q of questions) {
    const t = q.id === id && newType && newType !== "keep" ? newType : q.type;
    mix[t in mix ? t : "unknown"] += 1;
  }
  const short = {};
  for (const [k, min] of Object.entries(mixMin)) if (mix[k] < min) short[k] = min - mix[k];
  return { ok: Object.keys(short).length === 0, mix, short };
}

// ---------- undo stack ----------
// Each edit pushes a snapshot of everything an edit can change. Undo pops the most recent edit only, so the
// restored question always comes back WITH the checklist/coverage that were computed for that exact set.

const SNAPSHOT_KEYS = ["questions", "checklist", "mix", "judge", "coverage", "requirements", "requirements_rejected", "warnings", "edits"];

export function snapshot(result) {
  const s = {};
  for (const k of SNAPSHOT_KEYS) if (k in result) s[k] = structuredClone(result[k]);
  return s;
}

export function createEditStack(limit = 20) {
  return { items: [], limit };
}

export function pushEdit(stack, result, targetIds) {
  stack.items.push({ snapshot: snapshot(result), targetIds: [...targetIds] });
  if (stack.items.length > stack.limit) stack.items.shift();
}

/** Undo is offered on a card only if that card was changed by the most recent edit. */
export function canUndo(stack, qid) {
  const top = stack.items[stack.items.length - 1];
  return !!top && top.targetIds.includes(qid);
}

/** Returns the result restored to before the last edit, or null if there is nothing to undo. */
export function undo(stack, result) {
  const top = stack.items.pop();
  if (!top) return null;
  return { ...result, ...structuredClone(top.snapshot) };
}

/** Merge a /api/regenerate-* response into the current result. Unchanged fields (JD, unclear list, attempts) stay. */
export function applyRegen(result, resp) {
  return {
    ...result,
    questions: resp.questions,
    checklist: resp.checklist,
    mix: resp.mix,
    judge: resp.judge,
    coverage: resp.coverage,
    requirements: resp.requirements,
    requirements_rejected: resp.requirements_rejected,
    warnings: resp.warnings,
    regressions: resp.regressions,
    edits: (result.edits || 0) + 1,
  };
}

export function lockedIds(questions) {
  return questions.filter((q) => q.locked).map((q) => q.id);
}

export function toggleLock(result, qid) {
  return { ...result, questions: result.questions.map((q) => (q.id === qid ? { ...q, locked: !q.locked } : q)) };
}

export function passedMap(checklist) {
  return Object.fromEntries((checklist?.checks || []).map((c) => [c.key, c.pass]));
}
