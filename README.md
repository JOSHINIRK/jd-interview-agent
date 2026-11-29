# JD Interview Agent (OpenAI + Python)

Paste or upload a job description and the agent writes **10 interview questions**, each with what a good answer looks like.
Every question is linked to the job description and checked against a 7-point checklist.

> Open the app through the server (step 3 below). Double-clicking `static/index.html` does not work: the page needs the Python server for its styles, script and data.

## How the agent works

1. **Draft**: the OpenAI model writes 10 questions (structured JSON output).
2. **Check**: Python runs the 7-point checklist on the draft.
3. **Revise** (v3 only, up to 2 rounds): the agent works out exactly which questions failed and asks the model to rewrite
   **only those**, with precise feedback: which JD line to copy for the link, which JD terms to use in the note, which
   question type is needed for the mix. Passing questions are kept unchanged in code, so a fix can't break them.
4. **AI review** (optional checkbox): a second model call flags questions that mention a requirement without really
   testing it, and questions that ask the same thing in different words. Advisory only: it never changes PASS/FAIL.

## The 7 checks

| Check | Rule |
|---|---|
| Exactly 10 questions | Exactly 10 |
| Linked to the JD | Each `linked_to` phrase is in the JD word for word, or 70% of its key words are (any word form) |
| No duplicates | No two questions share 50% or more of their key words |
| Mix | At least 3 Role skill, 3 Behavioural, 2 Situational |
| Specific notes | Each note is 15+ words and uses 2+ JD key words (any word form: solution/solutions) |
| Fair | No personal topics in the question **or** the note: age, family plans, religion, caste, health, appearance, salary history, native place… |
| Unclear requirements quote the JD | Every flagged item quotes JD words; the vague sample must get 2+ flags |

## Files

| File | What it does |
|---|---|
| `interview_agent.py` | The agent: prompt versions v1, v2, v3, the draft → check → targeted revise loop, and the AI review |
| `checklist.py` | The 7 checks, plus the revision planner that decides which questions to rewrite |
| `samples.py` | The 6 sample job descriptions (5 public + 1 clear JD that should pass) |
| `jd_files.py` | Reads JD text from uploaded PDF, Word (.docx) or .txt files |
| `app.py` | Flask web server (API + serves the web page) |
| `static/` | Front end: `index.html`, `style.css`, `app.js` |
| `word_export.py` | Word (.docx) downloads |
| `bench.py` | Runs versions on the sample JDs several times and saves pass rates |
| `tests/` | Automatic tests (no OpenAI calls, no cost) |

## Run it

1. Install packages (one time):
   ```
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and put your OpenAI API key in it:
   ```
   OPENAI_API_KEY=sk-...
   OPENAI_MODEL=gpt-5.4-mini
   ```
3. Start the app:
   ```
   python app.py
   ```
4. Open **http://127.0.0.1:5000** in your browser. Keep the terminal open while you use it (Ctrl+C stops it).

## Using the web page

- **Start from** a sample, paste a JD, or **upload / drag in** a PDF, Word or .txt file.
- Press **Generate** (or Ctrl+Enter). You see each agent step live: draft, check, which questions each revision rewrote.
- On the result: filter by type or **Needs attention**, **Show in JD** highlights the linked phrase in the JD box,
  **Edit** any question and the checklist re-runs on your change, **Download as Word**, **Copy all** or **Print**.
- Theme button (top right): Auto / Light / Dark.

## Run the tests

```
python -m pytest
```
Covers every check, the fairness patterns (including normal job words that must *not* be flagged), the revision
planner, the agent loop (with a fake OpenAI client) and every API endpoint. Free and takes a few seconds.

## Make the results table (pass rates)

```
python bench.py                 # v1 and v3, 3 runs per JD
python bench.py v1 v2 v3 --runs 5
python bench.py v3 --jd jd2     # only the Business Analyst JD
```
The model answers differently every run, so each JD runs several times and the table shows a pass rate.
Saves `results/results.docx`, `results/results.csv`, `results/results.md`, and every raw output in
`results/outputs/`, failures included.
