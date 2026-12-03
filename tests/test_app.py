"""Tests for the Flask API (the pipeline uses a fake client, so no OpenAI calls)."""
import io
import json

import pytest

import app as app_module
from conftest import FakeClient, load_fixture
from interview_agent import Pipeline


@pytest.fixture
def client(monkeypatch, settings, good_raw):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    judge = load_fixture("judge_pass.json")
    fake = Pipeline(settings, FakeClient([good_raw, judge] * 5))
    monkeypatch.setattr(app_module, "_pipeline", fake)
    monkeypatch.setattr(app_module, "limiter", app_module.RateLimiter(100))
    return app_module.app.test_client()


def test_pages_and_assets(client):
    for path in ("/", "/evaluate.html", "/css/styles.css", "/js/app.js", "/js/api.js", "/js/render.js",
                 "/js/storage.js", "/js/export.js", "/js/evaluate.js"):
        assert client.get(path).status_code == 200, path


def test_security_headers(client):
    r = client.get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_config_has_no_secrets(client):
    r = client.get("/api/config")
    d = r.get_json()
    assert [v["key"] for v in d["versions"]] == ["v1", "final"]
    assert len(d["checks"]) == 6 and len(d["samples"]) == 4
    assert "sk-test" not in r.get_data(as_text=True)


def test_samples(client):
    t = client.get("/api/samples/vague").get_json()["text"]
    assert t and "#!" not in t
    assert client.get("/api/samples/../app").status_code == 404
    assert client.get("/samples/clear.txt").status_code == 200
    assert client.get("/samples/../.env").status_code == 404


def test_generate(client, jd):
    r = client.post("/api/generate", json={"jd": jd, "promptVersion": "final"})
    body = r.get_json()
    assert r.status_code == 200 and body["checklist"]["pass"] and body["attempts"] == 1
    assert len(body["questions"]) == 10 and body["promptVersion"] == "final"


@pytest.mark.parametrize("payload,code", [
    ({"jd": ""}, "EMPTY"), ({"jd": "Too short"}, "TOO_SHORT"), ({"jd": "x" * 15001}, "TOO_LONG"),
    ({"jd": "x" * 300, "promptVersion": "v9"}, "BAD_VERSION"),
])
def test_generate_validation(client, payload, code):
    r = client.post("/api/generate", json=payload)
    assert r.status_code == 400 and r.get_json()["code"] == code


def test_generate_without_key(client, jd, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    r = client.post("/api/generate", json={"jd": jd})
    assert r.status_code == 500 and r.get_json()["code"] == "NO_KEY"


def test_rate_limit(client, jd, monkeypatch):
    monkeypatch.setattr(app_module, "limiter", app_module.RateLimiter(1))
    assert client.post("/api/generate", json={"jd": "x"}).status_code == 400
    r = client.post("/api/generate", json={"jd": "x"})
    assert r.status_code == 429 and r.headers["Retry-After"]


def test_stream(client, jd):
    r = client.post("/api/generate/stream", json={"jd": jd, "promptVersion": "final"})
    lines = [json.loads(x) for x in r.get_data(as_text=True).splitlines() if x.strip()]
    steps = [l["step"] for l in lines if l["type"] == "progress"]
    assert steps[:3] == ["read", "read", "generate"] and "judge" in steps       # analysis (start, done) comes first
    assert lines[-1]["type"] == "result" and lines[-1]["result"]["checklist"]["pass"]


def test_vague_jd_returns_clarification_and_allow_vague_skips_it(client, jd, monkeypatch, settings, good_raw):
    few = {"requirements": [{"text": "window functions"}, {"text": "Run data quality checks"}]}
    fake = FakeClient([good_raw, load_fixture("judge_pass.json")], extract_reply=few)
    monkeypatch.setattr(app_module, "_pipeline", Pipeline(settings, fake))
    body = client.post("/api/generate", json={"jd": jd}).get_json()
    assert body["needsClarification"] and body["clarification"]["clear_count"] == 2 and fake.calls == []
    body = client.post("/api/generate", json={"jd": jd, "allowVague": True}).get_json()
    assert body["checklist"]["pass"] and "needsClarification" not in body


def test_stream_error_is_clean(client, jd, monkeypatch, settings):
    monkeypatch.setattr(app_module, "_pipeline", Pipeline(settings, FakeClient([load_fixture("not_a_jd.json")])))
    lines = [json.loads(x) for x in client.post("/api/generate/stream", json={"jd": jd}).get_data(as_text=True).splitlines()]
    assert lines[-1]["type"] == "error" and lines[-1]["code"] == "NOT_A_JD" and lines[-1]["status"] == 422


def test_unexpected_error_not_leaked(client, jd, monkeypatch):
    class Boom:
        def run(self, *a, **k):
            raise RuntimeError("secret internal detail")
    monkeypatch.setattr(app_module, "_pipeline", Boom())
    r = client.post("/api/generate", json={"jd": jd})
    assert r.status_code == 500 and "secret" not in r.get_data(as_text=True)


def test_check_endpoint(client, jd):
    r = client.post("/api/check", json={"output": load_fixture("bad_banned.json"), "jd": jd})
    assert r.status_code == 200 and not r.get_json()["checks"]["appropriate"]["pass"]


def test_extract_txt(client):
    r = client.post("/api/extract", data={"file": (io.BytesIO(b"Data Analyst\n\n\nSQL"), "jd.txt")},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["text"] == "Data Analyst\n\nSQL"


def test_word_export(client, jd):
    body = client.post("/api/generate", json={"jd": jd}).get_json()
    r = client.post("/api/word", json={"result": body})
    assert r.status_code == 200 and r.data[:2] == b"PK"
    assert client.post("/api/word", json={}).status_code == 400


def test_word_interviewer_copy_has_only_ready_questions(client):
    from docx import Document
    flag = {"check": "linked", "source": "judge", "label": "Linked", "reason": "weak link", "advisory": False}
    qs = [{"id": 1, "type": "role_skill", "question": "Ready question?", "good_answer": ["g"], "issues": []},
          {"id": 2, "type": "behavioural", "question": "Flagged question?", "good_answer": ["g"], "issues": [flag]},
          {"id": 3, "type": "situational", "question": "Approved question?", "good_answer": ["g"], "issues": [flag], "approved": True},
          {"id": 4, "type": "role_skill", "question": "Are you married?", "good_answer": ["g"], "approved": True,
           "issues": [{"check": "appropriate", "source": "code", "label": "Fair", "reason": "Personal topic", "advisory": False}]},
          {"id": 5, "type": "role_skill", "question": "Noted question?", "good_answer": ["g"],
           "issues": [{"check": "mix", "source": "judge (advisory)", "label": "Mix", "reason": "type?", "advisory": True}]}]
    r = client.post("/api/word", json={"result": {"role_title": "Analyst", "questions": qs}, "mode": "interviewer"})
    assert r.status_code == 200 and "interviewer" in r.headers["Content-Disposition"]
    text = "\n".join(p.text for p in Document(io.BytesIO(r.data)).paragraphs)
    assert "1. Ready question?" in text and "2. Approved question?" in text and "3. Noted question?" in text
    for hidden in ("Flagged question", "married", "weak link", "type?", "Checklist"):
        assert hidden not in text                                   # no flagged questions, no review notes
