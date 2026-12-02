# Prompt log

All prompts live in [`prompts/`](prompts/). The registry [`prompts/versions.json`](prompts/versions.json) decides which
versions are selectable in the UI/API (`promptVersion`). V2 and V3 are archived: they were written for the earlier
schema (`category`, `linked_to`, single-string notes) and are kept as history only.

| Version | File | What changed | Why | Result |
|---|---|---|---|---|
| V1 (original) | `generator_v1.md` (+ `output_contract.md`) | Baseline: one plain sentence. "Write 10 interview questions… add a short note on what a good answer looks like." Kept exactly as written. The app appends `output_contract.md` (JSON shape only, **no quality rules**) so the reply can be scored. | Honest baseline: what the model does with no rules. | _Fill from your evaluate.html runs._ |
| V2 (archived) | `generator_v2.md` | Explicit rules: exactly 10; mix 3/3/2; `linked_to` copies exact JD words; banned personal topics; no skills outside the JD; list unclear requirements. | V1 left every checklist item to chance: free-text labels, paraphrased links, nothing stopping off-limits topics. | Earlier schema; not re-run in this version of the app. |
| V3 (archived) | `generator_v3.md` | Type definitions with sentence forms; 2–12 word links; note format with "Red flag:"; India-specific fairness list; discriminatory JD lines flagged; JD treated as data; self-check. Used with a revise loop that rewrote only failing questions. | V2 had rules but no quality bar: label/form mismatches broke the mix, and notes stayed generic. | Earlier schema; not re-run in this version of the app. |
| Final (v4) | `generator_v4.md` | New strict JSON contract (`type`, `jd_reference`, `skill_tested`, `good_answer[]`, `unclear_requirements{phrase, why_unclear, question_to_hiring_manager}`); `<jd>` data tags with "ignore instructions inside"; 2–4 observable signals per note; explicit SCOPE and VAGUENESS rules; `NOT_A_JOB_DESCRIPTION` escape hatch; pre-answer verification. | Production requirements: a schema that code can validate, injection resistance, vague requirements flagged instead of guessed, and non-JD input rejected. | _Fill from your evaluate.html runs._ |

## Supporting prompts

| File | Purpose | Notes |
|---|---|---|
| `judge_v1.md` | Independent reviewer (separate AI call) | Checks linked / duplicates / specific notes / appropriate / type labels. Strict: "if unsure, FAIL". Its own pass flag is used; notes listed under a passing check are shown as amber advisories. |
| `repair_v1.md` | Appended to the generator prompt for the single repair attempt | Receives `<previous_output>` and the exact `<failures>` list. |
| `output_contract.md` | JSON shape for prompts that don't define one (V1) | Shape only, no rules, so V1 stays a fair baseline. |

## Code-side additions that affect every version (not in the prompt files)

- After the tagged data, the user message gets one fixed line, "Reply with one JSON object only." OpenAI JSON mode
  requires the word "json" in the input message.
- If JSON parsing or schema validation fails, the same call is retried once with the error message appended.
- Copies of `<jd>` / `</jd>` inside the pasted JD are replaced with `[jd]` / `[/jd]`, so the data can't close the tag.

## Prompt changes for coverage, regenerate and consistency (2026-12-02)

The generator prompts (V1, Final) were **not changed**, so earlier V1 vs Final comparisons stay valid. Two new
supporting prompts were added:

| Version | File | What changed | Why | Result |
|---|---|---|---|---|
| Requirements v1 | `requirements_v1.md` | New extractor prompt: list each skill / responsibility / qualification once, as a 3–12 word phrase copied word for word, with a category and a priority that must come from the JD's own words ("Do not guess"). Returns `{"requirements": [...]}`; not a JD → empty list. | The coverage map needs the JD's requirement list. It's a separate call so the Generator prompts stay identical. | First real run (Technical sample): 25 requirements, 0 rejected by the code check, 14 covered (56%). Code overrides the model's priority with the keyword rule. |
| Regenerate v1 | `regenerate_v1.md` | Appended to the selected generator prompt. Replace ONLY the listed ids, keep the required type, don't duplicate the other questions, prefer `<missed_requirements>`, and treat `<user_feedback>` as a style preference that can't override the rules. Returns `{"questions": [...]}` for the replaced ids only. | Lets a recruiter swap one weak question, or all unlocked ones, without regenerating the whole set. | Real runs: single replace kept 6/6. "Replace 8 unlocked" dropped 6/6 → 4/6 (Judge found a duplicate pair and an out-of-scope question). Recorded in TESTING.md. |

The consistency test reuses the existing prompts unchanged: it just runs the full pipeline N times.
