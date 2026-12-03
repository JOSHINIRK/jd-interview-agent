// Run: node --test tests/js/*.test.mjs
// Review and approval: which questions reach the interviewer's list.
import assert from "node:assert/strict";
import { test } from "node:test";
import { interviewerText, reviewStatus } from "../../static/js/export.js";
import {
  blocksApproval, CLARIFY_HEADING, clarifiedJD, isReady, pendingReview, readyQuestions, toggleApprove,
} from "../../static/js/logic.js";

const judgeFlag = { check: "linked", label: "Linked", source: "judge", advisory: false, reason: "weak link" };
const personal = { check: "appropriate", label: "Fair", source: "code", advisory: false, reason: "Personal topic (age)" };
const advisory = { check: "mix", label: "Mix", source: "judge (advisory)", advisory: true, reason: "type?" };
const q = (id, issues = [], extra = {}) => ({ id, type: "role_skill", question: `Question ${id}?`, skill_tested: "SQL",
  good_answer: [`signal ${id}`], issues, ...extra });

const result = {
  role_title: "Analyst",
  questions: [q(1), q(2, [judgeFlag]), q(3, [personal]), q(4, [advisory]), q(5, [judgeFlag], { approved: true })],
};

test("ready = passed every check, or approved; advisories never block", () => {
  assert.deepEqual(result.questions.map(isReady), [true, false, false, true, true]);
  assert.deepEqual(readyQuestions(result.questions).map((x) => x.id), [1, 4, 5]);
  assert.deepEqual(pendingReview(result.questions).map((x) => x.id), [2, 3]);
});

test("approve toggles on and off, and only for flagged questions", () => {
  const on = toggleApprove(result, 2);
  assert.equal(on.questions[1].approved, true);
  assert.equal(isReady(on.questions[1]), true);
  const off = toggleApprove(on, 2);
  assert.equal("approved" in off.questions[1], false);
  assert.equal(toggleApprove(result, 1).questions[0].approved, undefined);   // nothing to approve
  assert.equal(result.questions[1].approved, undefined);                     // the original is not mutated
});

test("a personal topic found by the code scan can't be approved", () => {
  assert.equal(blocksApproval(result.questions[2]), true);
  assert.equal(toggleApprove(result, 3).questions[2].approved, undefined);
  assert.equal(isReady({ ...result.questions[2], approved: true }), false);  // even if the flag is forced
});

test("interviewer copy: only ready questions, renumbered, no review notes", () => {
  const text = interviewerText(result);
  assert.match(text, /^Interview questions: Analyst\n\n1\. \[Role-skill\] Question 1\?/);
  assert.match(text, /2\. \[Role-skill\] Question 4\?/);
  assert.match(text, /3\. \[Role-skill\] Question 5\?/);
  for (const hidden of ["Question 2?", "Question 3?", "weak link", "Personal topic", "type?", "Checklist"]) {
    assert.equal(text.includes(hidden), false, hidden);
  }
});

test("clarification answers are added to the end of the JD", () => {
  const jd = "Associate\n- Good technical skills\n";
  const out = clarifiedJD(jd, [{ topic: "Good technical skills", answer: " Excel pivot tables\nand SQL " }, { topic: "Tools", answer: "" }],
    "Runs the weekly stock report");
  assert.equal(out, `Associate\n- Good technical skills\n\n${CLARIFY_HEADING}\n- Good technical skills: Excel pivot tables; and SQL\n- Other details: Runs the weekly stock report`);
  assert.equal(clarifiedJD(jd, [{ topic: "x", answer: "  " }], ""), null);                 // nothing answered
  const twice = clarifiedJD(out, [{ topic: "Tools", answer: "SAP" }]);
  assert.equal(twice.split(CLARIFY_HEADING).length, 2);                                   // one heading, answers appended
  assert.ok(twice.endsWith("- Other details: Runs the weekly stock report\n- Tools: SAP"));
});

test("review status words", () => {
  assert.deepEqual(result.questions.map(reviewStatus), ["Ready", "Needs review", "Needs replacing", "Ready", "Approved by you"]);
  assert.equal(reviewStatus(q(6, [], { auto_fix: { problems: ["x"], resolved: true } })), "Ready (auto-fixed)");
});
