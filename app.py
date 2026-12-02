"""Flask server: serves the front end and the API. The OpenAI key stays here (read from .env) and never reaches the browser.

Run:  python app.py   then open http://127.0.0.1:5000

API
  GET  /api/config            prompt versions, checks, limits, samples (no secrets)
  GET  /api/samples/<id>      cleaned text of a sample JD from /samples
  POST /api/generate          {jd, promptVersion, autoRepair?} -> full result JSON
  POST /api/generate/stream   same input; streams progress events (NDJSON), last line is the result or error
  POST /api/check             re-run only the deterministic code checks on a set of questions (no AI, free)
  POST /api/extract           read JD text from an uploaded PDF / Word / text file
  POST /api/word              download a result as a Word file
"""
import json
import logging
import queue
import threading
import time
from collections import defaultdict, deque

from flask import Flask, Response, jsonify, request, send_file, send_from_directory, stream_with_context

import config
from ai_client import AIError
from checklist import CHECKS, MIX_MIN, RULES, code_checks
from consistency import DEFAULT_RUNS, MAX_RUNS, MIN_RUNS, run_consistency
from interview_agent import InputError, Pipeline, validate_jd
from jd_files import ALLOWED, FileError, extract_text
from samples import SAMPLES_DIR, load as load_sample, manifest
from schemas import SchemaError, validate_generator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("jdia.app")

MAX_UPLOAD_MB = 5
MAX_CONCURRENT_RUNS = 4

app = Flask(__name__, static_folder="static", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
settings = config.load_settings()
_pipeline = None
_run_slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


def get_pipeline() -> Pipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = Pipeline(settings)
    return _pipeline


# ---------- simple in-memory rate limiter (per client IP, sliding 60 s window) ----------
class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str, cost: int = 1) -> int:
        """Returns 0 if allowed, otherwise the seconds to wait. `cost` = pipeline runs this request will make."""
        cost = max(1, min(cost, self.per_minute))
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) + cost > self.per_minute:
                return int(60 - (now - q[0])) + 1 if q else 1
            q.extend([now] * cost)
            return 0


limiter = RateLimiter(settings.rate_limit_per_min)


def err(message: str, status: int, code: str, **extra):
    return jsonify(error=message, code=code, **extra), status


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    # No inline scripts anywhere in the front end, so script-src can be 'self' only.
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
    return resp


# ---------- pages and config ----------
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/samples/<path:name>")
def sample_file(name):
    # Only files listed in the manifest are served (no directory listing, no path traversal).
    files = {m["file"] for m in manifest()}
    if name not in files:
        return err("Unknown sample.", 404, "NOT_FOUND")
    return send_from_directory(SAMPLES_DIR, name, mimetype="text/plain")


@app.get("/api/samples/<sample_id>")
def sample_text(sample_id):
    text = load_sample(sample_id)
    if text is None:
        return err("Unknown sample.", 404, "NOT_FOUND")
    return jsonify(id=sample_id, text=text)


@app.get("/api/config")
def api_config():
    versions = config.prompt_versions()
    return jsonify({
        "versions": [{"key": k, "label": versions[k]["label"], "file": versions[k]["file"]} for k in config.selectable_versions()],
        "defaultVersion": config.default_version(),
        "checks": CHECKS, "rules": RULES, "mixMin": MIX_MIN,
        "model": settings.model, "judgeModel": settings.judge_model,
        "keySet": settings.key_set,
        "limits": {"minChars": settings.min_jd_chars, "maxChars": settings.max_jd_chars,
                   "timeoutS": settings.timeout_s, "perMinute": settings.rate_limit_per_min,
                   "consistencyRuns": {"min": MIN_RUNS, "max": MAX_RUNS, "default": DEFAULT_RUNS}},
        "samples": manifest(),
        "upload": {"types": list(ALLOWED), "maxMb": MAX_UPLOAD_MB},
    })


# ---------- generate ----------
def read_generate_request():
    """Validate everything that can be validated before spending money on an AI call."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise InputError("Send JSON: {\"jd\": \"...\", \"promptVersion\": \"final\"}.", "BAD_JSON")
    version = str(data.get("promptVersion") or data.get("version") or config.default_version())
    if version not in config.selectable_versions():
        raise InputError(f"Unknown prompt version '{version}'.", "BAD_VERSION")
    jd = validate_jd(data.get("jd"), settings)
    if not settings.key_set:
        raise InputError("No OpenAI API key on the server. Add OPENAI_API_KEY to .env and restart.", "NO_KEY", 500)
    return {"jd": jd, "version": version, "auto_repair": data.get("autoRepair", True) is not False}


def rate_limited(cost: int = 1):
    """None if allowed, else a 429 response."""
    wait = limiter.check(request.remote_addr or "local", cost)
    if not wait:
        return None
    r = err(f"Too many requests. Please wait {wait} seconds and try again.", 429, "RATE_LIMITED", retryAfter=wait)
    r[0].headers["Retry-After"] = str(wait)
    return r


def precheck():
    """Rate limit + input validation. Returns (args, None) or (None, error response)."""
    limited = rate_limited()
    if limited:
        return None, limited
    try:
        return read_generate_request(), None
    except InputError as e:
        return None, err(str(e), e.status, e.code)


def run_safely(args, on_event=None, fn=None):
    """Run the pipeline (or `fn`); returns (body, status). Unexpected errors are logged, never echoed to the browser."""
    if not _run_slots.acquire(blocking=False):
        return {"error": "The server is busy with other requests. Try again in a few seconds.", "code": "BUSY"}, 503
    try:
        if fn is not None:
            return fn(), 200
        return get_pipeline().run(args["jd"], args["version"], args["auto_repair"], on_event=on_event), 200
    except InputError as e:
        return {"error": str(e), "code": e.code}, e.status
    except AIError as e:
        return {"error": str(e), "code": e.code}, e.status
    except Exception:
        log.exception("Unexpected error in pipeline")
        return {"error": "Something went wrong on the server. Check the server log and try again.", "code": "SERVER_ERROR"}, 500
    finally:
        _run_slots.release()


@app.post("/api/generate")
def generate():
    args, error = precheck()
    if error:
        return error
    body, status = run_safely(args)
    return jsonify(body), status


@app.post("/api/generate/stream")
def generate_stream():
    args, error = precheck()
    if error:
        return error
    events = queue.Queue()

    def worker():
        body, status = run_safely(args, on_event=lambda e: events.put({"type": "progress", **e}))
        events.put({"type": "result", "result": body} if status == 200 else {"type": "error", "status": status, **body})
        events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while (item := events.get()) is not None:
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return Response(stream_with_context(stream()), mimetype="application/x-ndjson",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- regenerate ----------
def read_regen_request(data: dict) -> dict:
    if not isinstance(data, dict):
        raise InputError("Send JSON.", "BAD_JSON")
    version = str(data.get("promptVersion") or config.default_version())
    if version not in config.selectable_versions():
        raise InputError(f"Unknown prompt version '{version}'.", "BAD_VERSION")
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions or len(questions) > 20:
        raise InputError("Send the current questions (a list).", "BAD_QUESTIONS")
    if not settings.key_set:
        raise InputError("No OpenAI API key on the server. Add OPENAI_API_KEY to .env and restart.", "NO_KEY", 500)
    reqs = data.get("requirements")
    prev = data.get("previousPassed")
    return {"jd": validate_jd(data.get("jd"), settings), "version": version, "questions": questions,
            "unclear": data.get("unclear_requirements") if isinstance(data.get("unclear_requirements"), list) else [],
            "requirements": reqs if isinstance(reqs, list) else None,
            "previous_passed": prev if isinstance(prev, dict) else None,
            "reason": str(data.get("reason") or "")[:300]}


@app.post("/api/regenerate-question")
def regenerate_question():
    """Replace ONE question: {jd, promptVersion, questions, targetId, reason?, type?, requirements?, previousPassed?}."""
    limited = rate_limited()
    if limited:
        return limited
    data = request.get_json(silent=True)
    try:
        a = read_regen_request(data)
        target = int(data.get("targetId"))
    except InputError as e:
        return err(str(e), e.status, e.code)
    except (TypeError, ValueError):
        return err("targetId must be a question number.", 400, "BAD_TARGET")
    new_type = data.get("type")
    types = {target: new_type} if new_type and new_type != "keep" else None
    body, status = run_safely(None, fn=lambda: get_pipeline().regenerate(
        a["jd"], a["version"], a["questions"], [target], types=types, reason=a["reason"], unclear=a["unclear"],
        requirements=a["requirements"], previous_passed=a["previous_passed"]))
    return jsonify(body), status


@app.post("/api/regenerate-unlocked")
def regenerate_unlocked():
    """'Regenerate all' that keeps locked questions: {jd, promptVersion, questions, lockedIds, ...}."""
    limited = rate_limited()
    if limited:
        return limited
    data = request.get_json(silent=True)
    try:
        a = read_regen_request(data)
    except InputError as e:
        return err(str(e), e.status, e.code)
    locked = {int(x) for x in (data.get("lockedIds") or []) if str(x).isdigit()}
    targets = [i for i in range(1, len(a["questions"]) + 1) if i not in locked]
    if not targets:
        return err("Every question is locked. Unlock at least one to regenerate.", 400, "ALL_LOCKED")
    body, status = run_safely(None, fn=lambda: get_pipeline().regenerate(
        a["jd"], a["version"], a["questions"], targets, reason=a["reason"], unclear=a["unclear"],
        requirements=a["requirements"], previous_passed=a["previous_passed"]))
    return jsonify(body), status


# ---------- consistency test ----------
@app.post("/api/consistency")
def consistency():
    """Run the SAME JD N times: {jd, promptVersion, runs (2-10, default 5), autoRepair?}. Streams NDJSON:
    run_start / progress / run_done events, then {"type": "summary", ...} or {"type": "error", ...}."""
    data = request.get_json(silent=True)
    try:
        args = read_generate_request()
        runs = int((data or {}).get("runs") or DEFAULT_RUNS)
    except InputError as e:
        return err(str(e), e.status, e.code)
    except (TypeError, ValueError):
        return err("runs must be a number.", 400, "BAD_RUNS")
    if not MIN_RUNS <= runs <= MAX_RUNS:
        return err(f"runs must be between {MIN_RUNS} and {MAX_RUNS}.", 400, "BAD_RUNS")
    limited = rate_limited(cost=runs)      # each run is a full pipeline, so it costs `runs` requests
    if limited:
        return limited
    events = queue.Queue()
    cancelled = threading.Event()

    def worker():
        body, status = run_safely(None, fn=lambda: run_consistency(
            get_pipeline(), args["jd"], args["version"], runs, on_event=events.put, cancelled=cancelled,
            auto_repair=args["auto_repair"]))
        events.put({"type": "summary", **body} if status == 200 else {"type": "error", "status": status, **body})
        events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        try:
            while (item := events.get()) is not None:
                yield json.dumps(item, ensure_ascii=False) + "\n"
        finally:
            cancelled.set()     # browser closed or pressed Stop: finish the current run, then stop (no wasted calls)

    return Response(stream_with_context(stream()), mimetype="application/x-ndjson",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/check")
def check_only():
    data = request.get_json(silent=True) or {}
    try:
        kit = validate_generator(data.get("output") or {})
    except SchemaError as e:
        return err(f"Not a valid generator output: {e}", 400, "BAD_SCHEMA")
    except Exception:
        return err("Not a valid generator output.", 400, "BAD_SCHEMA")
    return jsonify(code_checks(kit, str(data.get("jd") or "")))


# ---------- files ----------
@app.post("/api/extract")
def extract():
    f = request.files.get("file")
    if not f or not f.filename:
        return err("No file received.", 400, "NO_FILE")
    try:
        text = extract_text(f.filename, f.read())
    except FileError as e:
        return err(str(e), 400, "BAD_FILE")
    return jsonify(text=text[: settings.max_jd_chars + 1000], chars=len(text), filename=f.filename)


@app.errorhandler(413)
def too_large(_e):
    return err(f"That file is too large. The limit is {MAX_UPLOAD_MB} MB.", 413, "TOO_LARGE")


@app.post("/api/word")
def word():
    from word_export import questions_docx
    data = request.get_json(silent=True) or {}
    result = data.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("questions"), list):
        return err("Nothing to export yet.", 400, "NOTHING")
    slug = "".join(ch if ch.isalnum() else "-" for ch in str(result.get("role_title") or "role").lower()).strip("-")[:40] or "role"
    try:
        buf = questions_docx(result)
    except Exception:
        log.exception("Word export failed")
        return err("Couldn't build the Word file.", 500, "EXPORT_FAILED")
    return send_file(buf, as_attachment=True, download_name=f"interview-questions-{slug}.docx",
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


if __name__ == "__main__":
    if not settings.key_set:
        log.warning("OPENAI_API_KEY is not set: the page will load but generating will fail. See .env.example.")
    log.info("Model=%s Judge=%s Timeout=%ss RateLimit=%s/min", settings.model, settings.judge_model,
             settings.timeout_s, settings.rate_limit_per_min)
    app.run(host="127.0.0.1", port=settings.port, debug=False, threaded=True)
