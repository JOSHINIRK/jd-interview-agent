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
  3. CODE CHECKS (no AI)   count · mix · link exists · duplicates · banned topics · generic notes
  4. JUDGE      → a separate AI call with its own prompt, strict JSON
  5. Any check failed?     ONE repair call to the Generator with the exact failure list, then 3–4 again
  6. Return                questions + checklist (code + judge) + unclear requirements + attempt count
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
- **History** keeps the last 10 runs in your browser (localStorage).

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
| `checklist.py` | Deterministic checks, merge with Judge, failure report |
| `config.py` | Settings from `.env`; loads prompt files |
| `prompts/` | Versioned prompts (`versions.json` is the registry). See [PROMPT_LOG.md](PROMPT_LOG.md) |
| `samples/` | Sample JDs for the chips and the batch page |
| `static/` | `index.html`, `evaluate.html`, `css/styles.css`, `js/{app,api,render,storage,export,evaluate,theme}.js` |
| `bench.py`, `word_export.py`, `jd_files.py`, `samples.py` | CLI results table, Word export, file upload, sample loader |
| `tests/` | Unit/API tests, `fixtures/` (incl. deliberately bad outputs), `edge_cases/` |

## Security notes

- API key only in `.env` (git-ignored). `/api/config` exposes no secrets.
- JD is wrapped in `<jd>` tags and treated as data. Copies of the tag inside the JD are neutralised.
- AI output is never inserted with `innerHTML`. A strict Content-Security-Policy allows scripts from this site only.
- Rate limit, concurrency cap, input limits, 60 s timeouts. Unexpected errors are logged on the server, not shown to the browser.
- CSV exports guard against spreadsheet formula injection.
