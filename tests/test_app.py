"""Tests for the Flask API (the agent is replaced with a fake, so no OpenAI calls)."""
import io
import json

import pytest
from docx import Document

import app as app_module
from conftest import FakeClient
from interview_agent import InterviewAgent


@pytest.fixture
def client(monkeypatch, good_kit):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    fake = InterviewAgent(client=FakeClient([good_kit] * 5), model="fake-model")
    monkeypatch.setattr(app_module, "_agent", fake)
    return app_module.app.test_client()


def test_index_and_static(client):
    assert client.get("/").status_code == 200
    for f in ("app.js", "style.css"):
        assert client.get(f"/static/{f}").status_code == 200


def test_config(client):
    d = client.get("/api/config").get_json()
    assert len(d["checks"]) == 7 and len(d["samples"]) == 6
    assert set(d["rules"]) == {c["key"] for c in d["checks"]}
    assert ".pdf" in d["upload"]["types"] and d["key_set"]


def test_generate_json(client, jd):
    r = client.post("/api/generate", json={"jd": jd, "version": "v3"})
    assert r.status_code == 200 and r.get_json()["evaluation"]["pass"]


def test_generate_validation(client):
    assert client.post("/api/generate", json={"jd": "too short"}).status_code == 400
    assert client.post("/api/generate", json={"jd": "word " * 40, "version": "v9"}).status_code == 400


def test_generate_without_key(client, jd, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    r = client.post("/api/generate", json={"jd": jd})
    assert r.status_code == 500 and "API key" in r.get_json()["error"]


def test_generate_stream(client, jd):
    r = client.post("/api/generate/stream", json={"jd": jd, "version": "v3"})
    assert r.status_code == 200
    lines = [json.loads(x) for x in r.get_data(as_text=True).splitlines() if x.strip()]
    assert lines[0]["type"] == "progress" and lines[0]["key"] == "draft"
    assert lines[-1]["type"] == "result" and lines[-1]["result"]["evaluation"]["pass"]


def test_generate_stream_error(client, jd, monkeypatch):
    monkeypatch.setattr(app_module, "_agent", InterviewAgent(client=FakeClient([None]), model="m"))
    lines = [json.loads(x) for x in client.post("/api/generate/stream", json={"jd": jd}).get_data(as_text=True).splitlines()]
    assert lines[-1]["type"] == "error" and lines[-1]["status"] == 422


def test_evaluate_edited_kit(client, jd, good_kit):
    assert client.post("/api/evaluate", json={"kit": good_kit, "jd": jd}).get_json()["pass"]
    good_kit["questions"][0]["question"] = "Are you married?"
    assert not client.post("/api/evaluate", json={"kit": good_kit, "jd": jd}).get_json()["pass"]


def test_review_endpoint(client, jd, good_kit, monkeypatch):
    review = {"questions": [], "duplicates": []}
    monkeypatch.setattr(app_module, "_agent", InterviewAgent(client=FakeClient([review]), model="m"))
    assert client.post("/api/review", json={"kit": good_kit, "jd": jd}).get_json()["ok"]
    assert client.post("/api/review", json={"kit": {}, "jd": jd}).status_code == 400


def _upload(client, name, data):
    return client.post("/api/extract", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def test_extract_txt(client):
    r = _upload(client, "jd.txt", "Data Analyst\n\n\n\nWrite SQL queries".encode())
    assert r.status_code == 200 and r.get_json()["text"] == "Data Analyst\n\nWrite SQL queries"


def test_extract_docx(client):
    doc = Document()
    doc.add_paragraph("Data Analyst")
    doc.add_paragraph("Build Power BI dashboards")
    buf = io.BytesIO()
    doc.save(buf)
    r = _upload(client, "jd.docx", buf.getvalue())
    assert r.status_code == 200 and "Power BI" in r.get_json()["text"]


def test_extract_pdf(client):
    r = _upload(client, "jd.pdf", _tiny_pdf("Data Analyst SQL"))
    assert r.status_code == 200 and "Data Analyst SQL" in r.get_json()["text"]


def test_extract_rejects_bad_files(client):
    assert _upload(client, "jd.exe", b"x").status_code == 400
    assert _upload(client, "jd.pdf", b"not a pdf").status_code == 400
    assert _upload(client, "empty.txt", b"   ").status_code == 400


def test_word_export(client, jd, good_kit):
    result = {"kit": good_kit, "version": "v3", "model": "m",
              "ai_review": {"weak": [{"number": 2, "comment": "x"}], "duplicates": []}}
    r = client.post("/api/word", json={"result": result, "jd": jd})
    assert r.status_code == 200 and r.data[:2] == b"PK"
    assert client.post("/api/word", json={}).status_code == 400


def _tiny_pdf(text):
    """A minimal one-page PDF with one line of text (built by hand, so no extra dependency)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
