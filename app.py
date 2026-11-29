"""Flask web app: serves the HTML/CSS front end and the agent API.

Run:  python app.py   then open http://127.0.0.1:5000

API
  GET  /api/config            samples, checks, prompt versions, model
  POST /api/generate          run the agent, JSON reply when finished
  POST /api/generate/stream   run the agent, streams progress events (NDJSON), last line is the result
  POST /api/evaluate          re-run the checklist on edited questions
  POST /api/review            run the optional AI review on a set of questions
  POST /api/extract           read JD text from an uploaded PDF / Word / text file
  POST /api/word              download the questions as a Word file
"""
import json
import os
import queue
import threading

import openai
from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_file, send_from_directory, stream_with_context

load_dotenv()

from checklist import CHECKS, MIX_MIN, RULES, evaluate  # noqa: E402
from interview_agent import PROMPTS, AgentError, InterviewAgent  # noqa: E402
from jd_files import ALLOWED, FileError, extract_text  # noqa: E402
from samples import JDS, expects_unclear  # noqa: E402
from word_export import questions_docx  # noqa: E402

MAX_UPLOAD_MB = 5

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
_agent = None


def get_agent():
    global _agent
    if _agent is None:
        _agent = InterviewAgent()
    return _agent


def describe_error(e: Exception):
    """Turn an exception into (plain-English message, HTTP status)."""
    if isinstance(e, AgentError):
        return str(e), 422
    if isinstance(e, openai.AuthenticationError):
        return "OpenAI rejected the API key. Check OPENAI_API_KEY in the .env file.", 401
    if isinstance(e, openai.RateLimitError):
        return "OpenAI rate limit or quota reached. Wait a minute or check your OpenAI billing.", 429
    if isinstance(e, openai.NotFoundError):
        model = _agent.model if _agent else os.getenv("OPENAI_MODEL", "")
        return f"Model '{model}' was not found for your account. Set OPENAI_MODEL in .env to a model you can use.", 400
    if isinstance(e, openai.APIConnectionError):
        return "Couldn't reach OpenAI. Check your internet connection or proxy.", 502
    if isinstance(e, openai.APIError):
        return f"OpenAI error: {getattr(e, 'message', str(e))}", 502
    return f"Unexpected error: {e}", 500


def read_generate_request():
    """Validate a generate request. Returns (args, None) or (None, error response)."""
    data = request.get_json(silent=True) or {}
    jd = str(data.get("jd") or "").strip()
    version = data.get("version") or "v3"
    if version not in PROMPTS:
        return None, (jsonify(error=f"Unknown prompt version '{version}'."), 400)
    if len(jd.split()) < 25:
        return None, (jsonify(error="Paste a fuller job description: at least the role, duties and requirements."), 400)
    if not os.getenv("OPENAI_API_KEY"):
        return None, (jsonify(error="No OpenAI API key found. Add OPENAI_API_KEY to the .env file and restart the app."), 500)
    return {"jd": jd, "version": version, "expect_unclear": expects_unclear(jd), "ai_review": bool(data.get("ai_review"))}, None


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/config")
def config():
    return jsonify({
        "samples": JDS,
        "checks": CHECKS,
        "rules": RULES,
        "mix_min": MIX_MIN,
        "prompts": {k: dict(v) for k, v in PROMPTS.items()},
        "model": os.getenv("OPENAI_MODEL", "gpt-5.4-mini"),
        "key_set": bool(os.getenv("OPENAI_API_KEY")),
        "upload": {"types": list(ALLOWED), "max_mb": MAX_UPLOAD_MB},
    })


@app.post("/api/generate")
def generate():
    args, err = read_generate_request()
    if err:
        return err
    try:
        return jsonify(get_agent().run(**args))
    except Exception as e:
        msg, status = describe_error(e)
        return jsonify(error=msg), status


@app.post("/api/generate/stream")
def generate_stream():
    args, err = read_generate_request()
    if err:
        return err
    events = queue.Queue()

    def worker():
        try:
            res = get_agent().run(**args, on_event=lambda e: events.put({"type": "progress", **e}))
            events.put({"type": "result", "result": res})
        except Exception as e:
            msg, status = describe_error(e)
            events.put({"type": "error", "error": msg, "status": status})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while (item := events.get()) is not None:
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return Response(stream_with_context(stream()), mimetype="application/x-ndjson",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/evaluate")
def re_evaluate():
    data = request.get_json(silent=True) or {}
    jd = str(data.get("jd") or "")
    return jsonify(evaluate(data.get("kit") or {}, jd, expects_unclear(jd)))


@app.post("/api/review")
def review():
    data = request.get_json(silent=True) or {}
    jd, kit = str(data.get("jd") or ""), data.get("kit") or {}
    if not kit.get("questions"):
        return jsonify(error="No questions to review."), 400
    if not os.getenv("OPENAI_API_KEY"):
        return jsonify(error="No OpenAI API key found. Add OPENAI_API_KEY to the .env file and restart the app."), 500
    try:
        return jsonify(get_agent().review(jd, kit))
    except Exception as e:
        msg, status = describe_error(e)
        return jsonify(error=msg), status


@app.post("/api/extract")
def extract():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="No file received."), 400
    try:
        text = extract_text(f.filename, f.read())
    except FileError as e:
        return jsonify(error=str(e)), 400
    return jsonify(text=text, words=len(text.split()), filename=f.filename)


@app.errorhandler(413)
def too_large(_e):
    return jsonify(error=f"That file is too large. The limit is {MAX_UPLOAD_MB} MB."), 413


@app.post("/api/word")
def word():
    data = request.get_json(silent=True) or {}
    result, jd = data.get("result"), str(data.get("jd") or "")
    if not result or "kit" not in result:
        return jsonify(error="Nothing to export yet."), 400
    title = (result["kit"].get("role_title") or "role").lower()
    slug = "".join(ch if ch.isalnum() else "-" for ch in title).strip("-")[:40] or "role"
    return send_file(questions_docx(result, jd), as_attachment=True,
                     download_name=f"interview-questions-{slug}.docx",
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False, threaded=True)
