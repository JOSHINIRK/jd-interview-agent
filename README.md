# JD → Interview Questions Assistant

Paste a job description (JD) and get **exactly 10 interview questions**, each with **what a good answer looks like**.
Every question is linked to a phrase quoted from the JD. The JD is **analysed first**; if it is too vague for 10
good questions, the app **asks you for the missing details instead of guessing**. Every output is scored on a 6-point
checklist by **code** and by an independent **AI Judge**, and questions that fail are **fixed and re-checked
automatically** before you see them. Anything still wrong is **shown, never hidden**.

> Screenshots: _add yours here_ (e.g. `docs/screenshot-result.png`, `docs/screenshot-compare.png`, `docs/screenshot-evaluate.png`)

## How it works

```
Browser (HTML/CSS/vanilla JS)
  └─ POST /api/generate {jd, promptVersion, allowVague?}      (or /api/generate/stream for live progress)
Flask backend (API key stays here, in .env)
  1. Validate input        empty / < 150 chars / > 15,000 chars → clear error, no AI call
  2. JD ANALYSIS           one AI call reads the WHOLE JD before any question is written: every requirement, each
                           marked clear or vague, plus missing information. Code checks each phrase is really in the JD.
                           Not a JD → error. Fewer than 5 clear requirements → ask the user, write nothing (no guessing)
  3. GENERATOR  → strict JSON, validated against a schema (one retry if parsing fails).
                           Final gets the analysis (<jd_analysis>); V1 doesn't, so it stays a fair baseline
  4. CODE CHECKS (no AI)   count · mix · link exists · duplicates · banned topics · generic notes
  5. JUDGE      → a separate AI call with its own prompt, strict JSON
  6. Fix rounds            while a check fails (up to 3 rounds, within the time budget):
                           a) wrong count: a whole-set repair with the exact failure list
                           b) otherwise: replace ONLY the failing questions (and retype single questions if the mix
                              is short), told the exact problems
                           then 4–5 again on the full set; a round is kept only if the set got better
  7. Return                questions + checklist (code + judge) + coverage + unclear requirements + attempt count
```

A passing run makes 3 AI calls (analysis, Generator, Judge). Each fix round adds 2 (fix, Judge), so a run makes at most 9.

| Check | Code (deterministic) | Judge (AI) | Final |
|---|---|---|---|
| Exactly 10 questions | count | not used | code |
| All linked to the JD | phrase in JD (exact or ≥80% words), and not a phrase flagged as unclear | genuinely about it? | both must pass |
| No duplicates | Jaccard similarity > 0.6 | same thing, different words? | both must pass |
| Mix (≥3 role-skill, ≥3 behavioural, ≥2 situational) | counts `type` | type labels correct? *(advisory)* | code |
| Specific good-answer notes | ≥8 words, not only generic praise | concrete & observable? | both must pass |
| No inappropriate questions | keyword safety net (age, family, religion, caste, health, nationality…) | personal topics / skills not in JD? | both must pass |

When code and Judge disagree, the UI shows both verdicts. If the Judge call fails, code checks are used and a warning says so.

## Setup

Requires Python 3.10+.

```bash
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env
# edit .env: set OPENAI_API_KEY (and optionally OPENAI_MODEL, OPENAI_TEMPERATURE, OPENAI_MAX_OUTPUT_TOKENS)
python app.py
```

Open **http://127.0.0.1:5000**. Keep the terminal open (Ctrl+C stops the server).

| `.env` setting | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (required) | Read only by the server, never sent to the browser |
| `OPENAI_MODEL` | `gpt-5.4-mini` | Generator model |
| `OPENAI_JUDGE_MODEL` | same as above | Judge model |
| `OPENAI_TEMPERATURE` | blank (not sent) | Some models reject it; if rejected it is dropped automatically |
| `OPENAI_MAX_OUTPUT_TOKENS` | 8000 | Per call |
| `AI_TIMEOUT_SECONDS` | 60 | Per AI call |
| `RATE_LIMIT_PER_MINUTE` | 12 | Generate requests per client IP |
| `MIN_JD_CHARS` / `MAX_JD_CHARS` | 150 / 15000 | Input limits |
| `MAX_FIX_ROUNDS` | 3 | Automatic fix rounds after the first attempt (0 = no automatic fixing) |
| `MIN_CLEAR_REQUIREMENTS` | 5 | Clear, specific requirements a JD needs; with fewer, the app asks for clarification |

## Using it

- **Sample chips** load `/samples/*.txt`. These currently hold condensed public JDs; **replace them with your own public JDs**
  (lines starting with `#!` are notes and are ignored).
- **Prompt menu**: V1 (original) or Final (v5). **Compare mode** runs both on the same JD side by side.
- **Ctrl/Cmd + Enter** generates. Hover or click **"Linked to"** to highlight the phrase in the JD preview.
- Filter by type, or **Needs review only**. Export: copy all, Markdown, CSV, Word, Print / Save as PDF.
- **History** keeps the last 10 runs in your browser (localStorage), including regenerated and locked questions.

## When the JD is too vague

The analysis (step 2) splits the JD's requirements into **clear** ones ("SQL queries using window functions") and
**vague** ones ("good technical skills", "other duties as assigned"). If fewer than `MIN_CLEAR_REQUIREMENTS` are
clear, no questions are written. Instead a card says why, lists what is already clear, and asks the questions a
hiring manager would need to answer (one per vague phrase or missing detail, plus "Anything else the role needs?").

- **Add answers and generate** appends your answers to the end of the JD, under
  "Clarifications from the hiring manager:", and runs again. The questions can then quote your answers.
- **Generate anyway** writes questions without the answers. They avoid the vague parts, and a warning says the JD was thin.
- Vague phrases from the analysis are always added to **Unclear requirements**, so no question may be based on them (rule 7).

## Review before the interview

- Cards don't show issue counts. A card that failed a check gets an amber **Needs review** box that explains the
  actual problem in plain words (for example "Based on a vague requirement" for rule 7), with the raw reason and who
  found it (code check or AI Judge) underneath. Being flagged doesn't always mean the question is wrong.
- **Automatic fix:** each question that fails a check on its own is replaced (only that question; the Generator is
  told the exact problems and the phrases flagged as unclear), then the whole set is checked again by code and the
  Judge. The new set is kept only if it scores higher, or the same with fewer flagged questions. This repeats for up
  to `MAX_FIX_ROUNDS` rounds, so a replacement that brings a new problem is fixed in the next round. For a
  near-duplicate pair only the later question is replaced. A short mix is fixed by retyping single questions (a
  flagged one if possible); only a wrong count gets a whole-set repair. Fixed cards show **Auto-fixed** and
  "Why was this replaced automatically?".
- If a question still fails after the last round, it stays in the review area with its explanation, and a note above the cards names it.
  It is **left out of the final list** until you **Approve for interview** (you read the reason and decided it's fine)
  or regenerate it. A personal topic found by the code scan can't be approved.
- **Final interview questions** (below the review area) lists only questions that passed every check or that you
  approved, numbered 1..n, without the checklist or review notes. Its **Copy**, **Word** and **Print** buttons give
  the interviewer's copy (Print prints only this list). Approving a question does not change the checklist score.

## Coverage map

Shows which JD requirements got at least one question. It is **informational**: not one of the 6 checks, so it never changes PASS/FAIL.

- The JD analysis call (`prompts/requirements_v2.md`, step 2) lists the JD's requirements. The coverage map uses its
  clear requirements, so it needs no extra call.
- Code then verifies every phrase is really in the JD (same exact / 80% fuzzy match as `jd_reference`). Phrases that aren't found are rejected and listed under the panel.
- **Priority comes from the JD's own words, not the model:** must / required / mandatory / essential / minimum → Must-have;
  preferred / nice to have / bonus / plus / desirable / advantage → Nice-to-have. Otherwise "unclear". The phrase's line is checked first, then its section heading.
- Questions are mapped to requirements in code (`jd_reference` contained in the requirement text, or ≥75% shared key words).
- The panel shows "X of Y covered (Z%)", green/grey chips, and a red outline plus an amber warning for a missed Must-have.
  Click a chip to highlight it in the JD and on the questions; click a card's "Linked to" to highlight its chips.
- Coverage % also appears on `evaluate.html`, in its CSV, and in `bench.py`.

## Regenerate one question, lock, undo

- **Regenerate** on a card opens a popover: optional reason (or quick chips), optional type change with a live 3/3/2 warning, then Confirm.
  It makes 2 AI calls: the new question (`prompts/regenerate_v2.md`, which prefers a currently **missed** requirement, is told the
  card's current problems, and avoids phrases flagged as unclear), then the Judge
  re-checks **all 10**. Code checks and coverage are recomputed. Checks that passed before and fail now are listed as **regressions**.
- Only the busy card shows a spinner. Regenerate buttons on other cards are paused until it finishes (edits run one at a time).
- **Undo** (in the toast and on the card) restores the previous question with its previous checklist and coverage. Undo is last-in-first-out.
- **Lock** a card to keep it. **Regenerate all (keep N locked)** replaces only the unlocked questions in one call.
- Edits are saved to history. The undo stack is not (it resets when you open a run).

## API routes

| Route | Body | Returns |
|---|---|---|
| `POST /api/generate` | `{jd, promptVersion, autoRepair?, allowVague?}` | Full result (questions, checklist, coverage, requirements, attempts, `fixRounds`, `jdAnalysis`, tokens…). A JD that is too vague returns `{needsClarification: true, clarification: {reason, found, questions}}` instead, unless `allowVague: true` |
| `POST /api/generate/stream` | same | NDJSON progress events, then the result |
| `POST /api/regenerate-question` | `{jd, promptVersion, questions, targetId, reason?, type?, requirements?, unclear_requirements?, previousPassed?}` | Updated questions, checklist, coverage, `regressions`, `warnings` |
| `POST /api/regenerate-unlocked` | same, with `lockedIds` instead of `targetId` | same |
| `POST /api/check` | `{output, jd}` | Code checks only (no AI) |
| `POST /api/word` | `{result, mode?}` | Word file. `mode: "interviewer"` = only the ready questions, no checklist or review notes |
| `GET /api/config`, `GET /api/samples/<id>` | – | Settings without secrets; sample text |

Rate limit: one hit per generate or regenerate request. Each response that calls the AI fails gracefully with an error code and message.

## Batch evaluation (results table)

Open **http://127.0.0.1:5000/evaluate.html**, choose JDs and versions, press **Run evaluation**, then **Export CSV**.
Each cell is the real result of that run. "1st try" shows whether attempt 1 passed before auto-repair.
With **Ask for clarification when a JD is too vague** ticked (the default), a vague JD gets a "NEEDS CLARIFICATION"
row and no questions; untick it to write questions anyway.

Command-line equivalent (saves to `results/`, git-ignored):

```bash
python bench.py v1 final            # every sample, both versions
python bench.py final --runs 3      # pass rate over 3 runs
python bench.py v1 final --no-repair
python bench.py final --allow-vague  # write questions even for a JD the analysis finds too vague
```

## Tests

```bash
python -m pytest                     # free: no AI calls (fake client + fixture files)
node --test tests/js/*.test.mjs      # free: front-end logic (undo stack, mix-change warning, locks, approval, interviewer copy, clarification answers); Node 18+
python tests/run_edge_cases.py --base http://127.0.0.1:5000   # real AI calls: empty, short, long, recipe, injection, vague, non-tech
```

See [TESTING.md](TESTING.md) for recorded results, failures included.

## Project layout

| Path | What |
|---|---|
| `app.py` | Flask server: routes, input checks, rate limit, security headers |
| `interview_agent.py` | The pipeline: analyse JD (or ask to clarify) → generate → checks → judge → fix rounds → re-check |
| `ai_client.py` | The only OpenAI caller: JSON mode, schema validation, one retry, timeouts, safe errors |
| `schemas.py` | Generator and Judge JSON schemas (pydantic) |
| `checklist.py` | Deterministic checks, merge with Judge, failure report, fix plan (which questions to replace or retype), mix-after-change, regressions |
| `coverage.py` | JD analysis (clear vs vague, enough to write questions?), coverage map: verify requirement phrases, keyword priority, question → requirement mapping, % |
| `config.py` | Settings from `.env`; loads prompt files |
| `prompts/` | Versioned prompts (`versions.json` is the registry). See [PROMPT_LOG.md](PROMPT_LOG.md) |
| `samples/` | Sample JDs for the chips and the batch page |
| `static/` | `index.html`, `evaluate.html`, `css/styles.css`, `js/{app,api,render,storage,export,evaluate,theme,coverage,logic}.js` |
| `bench.py`, `word_export.py`, `jd_files.py`, `samples.py` | CLI results table, Word export, file upload, sample loader |
| `tests/` | Unit/API tests, `fixtures/` (incl. deliberately bad outputs), `edge_cases/`, `js/` (Node tests for front-end logic) |

## Security notes

- API key only in `.env` (git-ignored). `/api/config` exposes no secrets.
- JD is wrapped in `<jd>` tags and treated as data. Copies of the tag inside the JD are neutralised.
- AI output is never inserted with `innerHTML`. A strict Content-Security-Policy allows scripts from this site only.
- Rate limit, concurrency cap, input limits, 60 s timeouts. Unexpected errors are logged on the server, not shown to the browser.
- CSV exports guard against spreadsheet formula injection.
