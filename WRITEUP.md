# JD → Interview Questions Assistant: one-page write-up

> Template. Fill the bracketed parts from **your own** runs (evaluate.html → Export CSV). Don't paste numbers you didn't measure.

## What it does

A recruiter pastes a job description and gets exactly 10 interview questions (at least 3 role-skill, 3 behavioural
and 2 situational). Each question quotes the JD phrase it tests and lists concrete signals of a good answer. Vague
requirements are flagged with a question for the hiring manager instead of being guessed; if the JD is too vague
for 10 good questions, the app asks the recruiter for the missing details before writing anything.
Personal-characteristic questions are blocked.

## How it checks itself

0. **JD analysis first:** one AI call lists the JD's requirements and marks each clear or vague; code verifies each
   phrase is in the JD. Fewer than 5 clear requirements → the recruiter is asked to clarify (or can choose to
   generate anyway). The Final prompt gets the analysis; V1 doesn't, so it stays a fair baseline.
1. **Code checks (deterministic):** count, mix, JD phrase really present (exact or ≥80% word overlap, and not a
   phrase the output itself flagged as unclear), near-duplicates (Jaccard > 0.6), banned-topic keywords, and generic or short notes.
2. **AI Judge (separate call, separate prompt):** is each question genuinely about its phrase, are any two the same
   in different words, are notes observable, is anything inappropriate, are type labels right.
3. **Merge:** code decides count and mix. For the other checks, both must pass. Disagreements are shown.
4. **Automatic fix rounds:** a question that fails a check is replaced on its own (the Generator is told the exact
   problem), then the whole set is re-checked; this repeats for up to 3 rounds, and a round is kept only if the set
   got better. A short mix is fixed by retyping single questions; a wrong count gets a whole-set repair. Anything
   still failing is explained in plain words in a review area and kept out of the interviewer's final list unless
   the recruiter approves it.

Results table (V1 vs Final on [N] public JDs, [runs] run(s) each):

| | V1 (original) | Final |
|---|---|---|
| Runs passing all 6 checks | [ ] / [ ] | [ ] / [ ] |
| Passed on attempt 1 (no repair) | [ ] / [ ] | [ ] / [ ] |
| Average score (out of 6) | [ ] | [ ] |
| Most common failed check | [ ] | [ ] |

## Where it fails

[Fill from your runs and TESTING.md. Known limitations to check for yourself:]
- Very vague JDs can't support 10 distinct questions without guessing, so the app asks for clarification. The
  threshold (5 clear requirements) is a starting value; it can stop a usable JD or let a thin one through.
- Each run now makes 3–9 AI calls (analysis, Generator, Judge, then 2 per fix round), so it is slower and costs more than one call.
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

> Fill from repeated runs: evaluate.html with **Runs per JD and version** set to 2 or 3 (Export CSV), or
> `python bench.py final --runs 3`. Count the rows per JD and version. State the number of runs.

| JD | Version | Runs | Pass rate | First-try pass rate | Runs repaired | Most common failing check |
|---|---|---|---|---|---|---|
| [ ] | [ ] | [ ] | [ ] | [ ] | [ ] | [ ] |

What this says about reliability: [ ]
