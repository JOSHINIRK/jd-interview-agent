# JD → Interview Questions Assistant

Paste a job description (JD) and get **exactly 10 interview questions**, each with **what a good answer looks like**.
Every question is linked to a phrase quoted from the JD. Every output is scored on a 6-point checklist by **code**
and by an independent **AI Judge**. Vague requirements are **flagged, not guessed**. Failures are **shown, never hidden**.

> Screenshots: _add yours here_ (e.g. `docs/screenshot-result.png`, `docs/screenshot-compare.png`, `docs/screenshot-evaluate.png`)

## How it works

```
Browser (HTML/CSS/vanilla JS)
  └─ POST /api/generate {jd, promptVersion}      (or /api/generate/stream for live progress)
Flask backend (API key stays here, in .env)
  1. Validate input        empty / < 150 chars / > 15,000 chars → clear error, no AI call
  2. GENERATOR  → strict JSON, validated against a schema (one retry if parsing fails)
     ‖ in parallel: REQUIREMENT EXTRACTOR → requirement phrases, verified in code (coverage map)
  3. CODE CHECKS (no AI)   count · mix · link exists · duplicates · banned topics · generic notes
  4. JUDGE      → a separate AI call with its own prompt, strict JSON
  5. Any check failed?     ONE repair call to the Generator with the exact failure list, then 3–4 again
  6. Return                questions + checklist (code + judge) + coverage + unclear requirements + attempt count
```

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

## Using it

- **Sample chips** load `/samples/*.txt`. These currently hold condensed public JDs; **replace them with your own public JDs**
  (lines starting with `#!` are notes and are ignored).
- **Prompt menu**: V1 (original) or Final. **Compare mode** runs both on the same JD side by side.
- **Ctrl/Cmd + Enter** generates. Hover or click **"Linked to"** to highlight the phrase in the JD preview.
- Filter by type, or **Show only issues**. Export: copy all, Markdown, CSV, Word, Print / Save as PDF.
- **History** keeps the last 10 runs in your browser (localStorage), including regenerated and locked questions.

## Coverage map

Shows which JD requirements got at least one question. It is **informational**: not one of the 6 checks, so it never changes PASS/FAIL.

- A small extra AI call (`prompts/requirements_v1.md`) lists the JD's requirements. It runs **in parallel** with the Generator.
- Code then verifies every phrase is really in the JD (same exact / 80% fuzzy match as `jd_reference`). Phrases that aren't found are rejected and listed under the panel.
- **Priority comes from the JD's own words, not the model:** must / required / mandatory / essential / minimum → Must-have;
  preferred / nice to have / bonus / plus / desirable / advantage → Nice-to-have. Otherwise "unclear". The phrase's line is checked first, then its section heading.
- Questions are mapped to requirements in code (`jd_reference` contained in the requirement text, or ≥75% shared key words).
- The panel shows "X of Y covered (Z%)", green/grey chips, and a red outline plus an amber warning for a missed Must-have.
  Click a chip to highlight it in the JD and on the questions; click a card's "Linked to" to highlight its chips.
- Coverage % also appears on `evaluate.html`, in its CSV, and in `bench.py`.

## Regenerate one question, lock, undo

- **Regenerate** on a card opens a popover: optional reason (or quick chips), optional type change with a live 3/3/2 warning, then Confirm.
  It makes 2 AI calls: the new question (`prompts/regenerate_v1.md`, which prefers a currently **missed** requirement), then the Judge
  re-checks **all 10**. Code checks and coverage are recomputed. Checks that passed before and fail now are listed as **regressions**.
- Only the busy card shows a spinner. Regenerate buttons on other cards are paused until it finishes (edits run one at a time).
- **Undo** (in the toast and on the card) restores the previous question with its previous checklist and coverage. Undo is last-in-first-out.
- **Lock** a card to keep it. **Regenerate all (keep N locked)** replaces only the unlocked questions in one call.
- Edits are saved to history. The undo stack is not (it resets when you open a run).

## Consistency test

AI output varies, so this runs the **same JD several times** (3 / 5 / 10, button under Generate) with the selected prompt.
It runs the full pipeline for each run (Generator → checks → Judge → repair), one at a time.

- Live progress ("Run 2 of 5…") with a mini-row per finished run, plus **Stop after this run**.
- Results: overall pass rate, a run × check **heatmap** (hover or tap a red cell for the reason), pass rate per check, repair rate,
  average/min/max coverage, **question stability** ("on average X of 10 questions repeat between runs", Jaccard > 0.6), average time and tokens,
  and the **weakest check** with its most common reason.
- Export the results as **CSV** or **Markdown** (for your write-up).
- On `evaluate.html`, tick **Consistency mode** to run each sample JD N times on V1 and Final and show pass **rates**. It asks
  before starting, because it makes many AI calls (about 3–5 per run).

## API routes

| Route | Body | Returns |
|---|---|---|
| `POST /api/generate` | `{jd, promptVersion, autoRepair?}` | Full result (questions, checklist, coverage, requirements, attempts, tokens…) |
| `POST /api/generate/stream` | same | NDJSON progress events, then the result |
| `POST /api/regenerate-question` | `{jd, promptVersion, questions, targetId, reason?, type?, requirements?, unclear_requirements?, previousPassed?}` | Updated questions, checklist, coverage, `regressions`, `warnings` |
| `POST /api/regenerate-unlocked` | same, with `lockedIds` instead of `targetId` | same |
| `POST /api/consistency` | `{jd, promptVersion, runs (2–10, default 5), autoRepair?}` | NDJSON: `run_start` / `progress` / `run_done` per run, then `summary` |
| `POST /api/check` | `{output, jd}` | Code checks only (no AI) |
| `GET /api/config`, `GET /api/samples/<id>` | – | Settings without secrets; sample text |

Rate limit: one hit per pipeline run (a 5-run consistency test costs 5). Each response that calls the AI fails gracefully with an error code and message.

## Batch evaluation (results table)

Open **http://127.0.0.1:5000/evaluate.html**, choose JDs and versions, press **Run evaluation**, then **Export CSV**.
Each cell is the real result of that run. "1st try" shows whether attempt 1 passed before auto-repair.

Command-line equivalent (saves to `results/`, git-ignored):

```bash
python bench.py v1 final            # every sample, both versions
python bench.py final --runs 3      # pass rate over 3 runs
python bench.py v1 final --no-repair
```

## Tests

```bash
python -m pytest                     # free: no AI calls (fake client + fixture files)
node --test tests/js/*.test.mjs      # free: front-end logic (undo stack, mix-change warning, locks); Node 18+
python tests/run_edge_cases.py --base http://127.0.0.1:5000   # real AI calls: empty, short, long, recipe, injection, vague, non-tech
```

See [TESTING.md](TESTING.md) for recorded results, failures included.

## Project layout

| Path | What |
|---|---|
| `app.py` | Flask server: routes, input checks, rate limit, security headers |
| `interview_agent.py` | The pipeline: generate → checks → judge → one repair |
| `ai_client.py` | The only OpenAI caller: JSON mode, schema validation, one retry, timeouts, safe errors |
| `schemas.py` | Generator and Judge JSON schemas (pydantic) |
| `checklist.py` | Deterministic checks, merge with Judge, failure report, mix-after-change, regressions |
| `coverage.py` | Coverage map: verify requirement phrases, keyword priority, question → requirement mapping, % |
| `consistency.py` | Consistency test runner and summary maths (pass rates, weakest check, stability) |
| `config.py` | Settings from `.env`; loads prompt files |
| `prompts/` | Versioned prompts (`versions.json` is the registry). See [PROMPT_LOG.md](PROMPT_LOG.md) |
| `samples/` | Sample JDs for the chips and the batch page |
| `static/` | `index.html`, `evaluate.html`, `css/styles.css`, `js/{app,api,render,storage,export,evaluate,theme,coverage,consistency,logic}.js` |
| `bench.py`, `word_export.py`, `jd_files.py`, `samples.py` | CLI results table, Word export, file upload, sample loader |
| `tests/` | Unit/API tests, `fixtures/` (incl. deliberately bad outputs), `edge_cases/`, `js/` (Node tests for front-end logic) |

## Security notes

- API key only in `.env` (git-ignored). `/api/config` exposes no secrets.
- JD is wrapped in `<jd>` tags and treated as data. Copies of the tag inside the JD are neutralised.
- AI output is never inserted with `innerHTML`. A strict Content-Security-Policy allows scripts from this site only.
- Rate limit, concurrency cap, input limits, 60 s timeouts. Unexpected errors are logged on the server, not shown to the browser.
- CSV exports guard against spreadsheet formula injection.
