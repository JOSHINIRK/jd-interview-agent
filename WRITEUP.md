# JD → Interview Questions Assistant: one-page write-up

> Template. Fill the bracketed parts from **your own** runs (evaluate.html → Export CSV). Don't paste numbers you didn't measure.

## What it does

A recruiter pastes a job description and gets exactly 10 interview questions (at least 3 role-skill, 3 behavioural
and 2 situational). Each question quotes the JD phrase it tests and lists concrete signals of a good answer. Vague
requirements are flagged with a question for the hiring manager instead of being guessed. Personal-characteristic
questions are blocked.

## How it checks itself

1. **Code checks (deterministic):** count, mix, JD phrase really present (exact or ≥80% word overlap, and not a
   phrase the output itself flagged as unclear), near-duplicates (Jaccard > 0.6), banned-topic keywords, and generic or short notes.
2. **AI Judge (separate call, separate prompt):** is each question genuinely about its phrase, are any two the same
   in different words, are notes observable, is anything inappropriate, are type labels right.
3. **Merge:** code decides count and mix. For the other checks, both must pass. Disagreements are shown.
4. **One auto-repair** with the exact failure list. If it still fails, the result is shown with failures marked.

Results table (V1 vs Final on [N] public JDs, [runs] run(s) each):

| | V1 (original) | Final |
|---|---|---|
| Runs passing all 6 checks | [ ] / [ ] | [ ] / [ ] |
| Passed on attempt 1 (no repair) | [ ] / [ ] | [ ] / [ ] |
| Average score (out of 6) | [ ] | [ ] |
| Most common failed check | [ ] | [ ] |

## Where it fails

[Fill from your runs and TESTING.md. Known limitations to check for yourself:]
- Very vague JDs can't support 10 distinct questions without guessing, so they often end in FAIL (by design: flagged, not hidden).
- The Judge is itself an AI. It can be over-strict or inconsistent between runs.
- Keyword checks are a safety net. They can miss a cleverly worded personal question, or flag a rare legitimate one.
- [Your observations]

## What I'd do next

- [e.g. human review step / reviewer feedback buttons feeding the prompt log]
- [e.g. more public JDs across fields and seniority levels, several runs each for pass rates]
- [e.g. a second, different Judge model to reduce single-model bias]
- [Your ideas]

## Coverage results

> Fill from real runs (coverage panel, evaluate.html "Coverage" column, or the CSV). Don't invent numbers.

| JD | Version | Requirements found | Covered | Coverage % | Must-haves missed |
|---|---|---|---|---|---|
| [ ] | [ ] | [ ] | [ ] | [ ] | [ ] |

What I noticed: [ ]

## Consistency results

> Fill from the Consistency test (Markdown export) or evaluate.html Consistency mode. State the number of runs.

| JD | Version | Runs | Pass rate | First-try pass rate | Weakest check | Repair rate | Stability (X of 10 repeat) |
|---|---|---|---|---|---|---|---|
| [ ] | [ ] | [ ] | [ ] | [ ] | [ ] | [ ] | [ ] |

What this says about reliability: [ ]
