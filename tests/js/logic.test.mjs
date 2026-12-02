// Run: node --test tests/js
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  applyRegen, canUndo, createEditStack, lockedIds, mixAfterChange, passedMap, pushEdit, toggleLock, undo,
} from "../../static/js/logic.js";

const types = ["role_skill", "role_skill", "role_skill", "role_skill", "behavioural", "behavioural", "behavioural",
  "behavioural", "situational", "situational"];
const questions = types.map((type, i) => ({ id: i + 1, type, question: `Q${i + 1}` }));
const result = {
  questions, mix: { role_skill: 4, behavioural: 4, situational: 2 }, edits: 0,
  checklist: { pass: true, score: 6, checks: [{ key: "mix", pass: true }, { key: "count", pass: true }] },
  coverage: { percent: 50 }, unclear_requirements: ["kept"],
};

test("mix: keep same never breaks", () => {
  assert.equal(mixAfterChange(questions, 9, "keep").ok, true);
});

test("mix: situational 2 -> 1 breaks the 3/3/2 rule", () => {
  const r = mixAfterChange(questions, 9, "role_skill");
  assert.equal(r.ok, false);
  assert.deepEqual(r.short, { situational: 1 });
});

test("mix: behavioural 4 -> 3 is still fine", () => {
  assert.equal(mixAfterChange(questions, 5, "situational").ok, true);
});

test("undo restores the old question AND its old checklist", () => {
  const stack = createEditStack();
  pushEdit(stack, result, [4]);
  const edited = applyRegen(result, {
    questions: questions.map((q) => (q.id === 4 ? { ...q, question: "NEW", regenerated: true } : q)),
    checklist: { pass: false, score: 5, checks: [{ key: "mix", pass: true }, { key: "count", pass: false }] },
    mix: result.mix, coverage: { percent: 70 }, warnings: ["w"], regressions: ["count"],
  });
  assert.equal(edited.questions[3].question, "NEW");
  assert.equal(edited.edits, 1);
  assert.deepEqual(edited.unclear_requirements, ["kept"]);          // untouched fields survive
  assert.equal(canUndo(stack, 4), true);
  assert.equal(canUndo(stack, 5), false);
  const back = undo(stack, edited);
  assert.equal(back.questions[3].question, "Q4");
  assert.equal(back.checklist.score, 6);
  assert.equal(back.coverage.percent, 50);
  assert.equal(back.edits, 0);
  assert.equal(undo(stack, back), null);                             // nothing left
});

test("undo is last-in-first-out across two edits", () => {
  const stack = createEditStack();
  pushEdit(stack, result, [4]);
  const e1 = applyRegen(result, { questions: questions.map((q) => (q.id === 4 ? { ...q, question: "A" } : q)), checklist: result.checklist });
  pushEdit(stack, e1, [7]);
  const e2 = applyRegen(e1, { questions: e1.questions.map((q) => (q.id === 7 ? { ...q, question: "B" } : q)), checklist: result.checklist });
  assert.equal(canUndo(stack, 4), false);                            // only the most recent edit can be undone
  const u1 = undo(stack, e2);
  assert.equal(u1.questions[6].question, "Q7");
  assert.equal(u1.questions[3].question, "A");
  assert.equal(canUndo(stack, 4), true);
});

test("snapshot is a deep copy (later edits can't change it)", () => {
  const stack = createEditStack();
  const r = structuredClone(result);
  pushEdit(stack, r, [1]);
  r.questions[0].question = "mutated";
  assert.equal(undo(stack, r).questions[0].question, "Q1");
});

test("locks", () => {
  const r = toggleLock(toggleLock(result, 2), 5);
  assert.deepEqual(lockedIds(r.questions), [2, 5]);
  assert.deepEqual(lockedIds(toggleLock(r, 2).questions), [5]);
});

test("passedMap", () => {
  assert.deepEqual(passedMap(result.checklist), { mix: true, count: true });
});
