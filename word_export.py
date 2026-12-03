"""Word (.docx) exports: the questions document and the results table."""
import io
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from checklist import CHECKS, RULES
from schemas import TYPE_LABELS

AMBER = RGBColor(0x92, 0x40, 0x0E)
INK = RGBColor(0x1A, 0x1D, 0x3A)
TEAL = RGBColor(0x0A, 0x84, 0x76)
GREEN = RGBColor(0x1B, 0x80, 0x49)
RED = RGBColor(0xBF, 0x2D, 0x38)
GREY = RGBColor(0x57, 0x5D, 0x80)


def _shade(cell, hex_fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _new_doc():
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    return doc


def _heading(doc, text, size=16, color=TEAL):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.bold = True
    r.font.size = Pt(size)
    r.font.color.rgb = color
    return p


def _table(doc, rows, header_fill="1A1D3A", font_size=9):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = t.cell(i, j)
            color = None
            if isinstance(val, tuple):
                val, color = val
            cell.text = ""
            run = cell.paragraphs[0].add_run(str(val))
            run.font.size = Pt(font_size)
            if i == 0:
                run.bold = True
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                _shade(cell, header_fill)
            elif color is not None:
                run.bold = True
                run.font.color.rgb = color
    doc.add_paragraph()
    return t


def _to_bytes(doc) -> io.BytesIO:
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _hard_issues(q: dict) -> list[dict]:
    return [i for i in q.get("issues") or [] if isinstance(i, dict) and not i.get("advisory")]


def is_ready(q: dict) -> bool:
    """Same rule as static/js/logic.js isReady: passed every check, or approved by the recruiter. A personal topic
    found by the code scan can never be approved into the interviewer's copy."""
    hard = _hard_issues(q)
    blocked = any(i.get("check") == "appropriate" and i.get("source") == "code" for i in hard)
    return not hard or (bool(q.get("approved")) and not blocked)


def interviewer_docx(result: dict) -> io.BytesIO:
    """The interviewer's copy: only ready questions, numbered 1..n, with no checklist or review notes."""
    doc = _new_doc()
    _heading(doc, f"Interview questions: {result.get('role_title') or 'Role'}", 20, INK)
    meta = doc.add_paragraph().add_run(f"Prepared {datetime.now():%d %b %Y}")
    meta.font.size = Pt(9)
    meta.font.color.rgb = GREY
    qs = [q for q in result.get("questions") or [] if isinstance(q, dict) and is_ready(q)]
    if not qs:
        doc.add_paragraph("No question is ready yet.")
    for n, q in enumerate(qs, 1):
        p = doc.add_paragraph()
        rr = p.add_run(f"{n}. {q.get('question', '')}")
        rr.bold = True
        rr.font.size = Pt(12)
        m = doc.add_paragraph()
        mr = m.add_run(f"Type: {TYPE_LABELS.get(q.get('type'), 'Unlabelled')}"
                       + (f"   |   Skill tested: {q.get('skill_tested')}" if q.get("skill_tested") else ""))
        mr.font.size = Pt(9.5)
        mr.font.color.rgb = GREY
        doc.add_paragraph().add_run("What a good answer looks like:").bold = True
        for g in q.get("good_answer") or []:
            doc.add_paragraph(str(g), style="List Bullet")
    return _to_bytes(doc)


def questions_docx(result: dict) -> io.BytesIO:
    """A Word copy of one result. Scores are taken from the result's own checklist (computed on the server)."""
    cl = result.get("checklist") or {}
    doc = _new_doc()
    _heading(doc, f"Interview questions: {result.get('role_title') or 'Role'}", 20, INK)
    meta = doc.add_paragraph()
    r = meta.add_run(f"Generated {datetime.now():%d %b %Y, %H:%M} · prompt {result.get('promptLabel', '')} · "
                     f"model {result.get('model', '')} · attempts {result.get('attempts', 1)}")
    r.font.size = Pt(9)
    r.font.color.rgb = GREY

    ok = bool(cl.get("pass"))
    _heading(doc, f"Checklist: {'PASS' if ok else 'FAIL'} ({cl.get('score', 0)}/{cl.get('total', 6)})", 14, GREEN if ok else RED)
    rows = [["Check", "Result", "Code", "Judge"]]
    for c in cl.get("checks") or []:
        j = c.get("judge")
        rows.append([c.get("label", ""), ("Pass" if c.get("pass") else "Fail", GREEN if c.get("pass") else RED),
                     (c.get("code") or {}).get("detail", ""), "n/a" if j is None else ("pass" if j.get("pass") else "fail")])
    _table(doc, rows)

    if result.get("unclear_requirements"):
        _heading(doc, "Unclear requirements to check with the hiring manager", 14)
        for u in result["unclear_requirements"]:
            doc.add_paragraph(f"\"{u.get('phrase', '')}\" - {u.get('why_unclear', '')} Ask: {u.get('question_to_hiring_manager', '')}",
                              style="List Bullet")

    _heading(doc, "Questions", 14)
    for q in result.get("questions") or []:
        p = doc.add_paragraph()
        rr = p.add_run(f"{q.get('id')}. {q.get('question', '')}")
        rr.bold = True
        rr.font.size = Pt(12)
        m = doc.add_paragraph()
        mr = m.add_run(f"Type: {TYPE_LABELS.get(q.get('type'), 'Unlabelled')}   |   Linked to: \"{q.get('jd_reference') or 'none'}\"")
        mr.font.size = Pt(9.5)
        mr.font.color.rgb = GREY
        doc.add_paragraph().add_run("What a good answer looks like:").bold = True
        for g in q.get("good_answer") or []:
            doc.add_paragraph(g, style="List Bullet")
        if _hard_issues(q):
            sr = doc.add_paragraph().add_run("Approved by the recruiter after review" if is_ready(q)
                                             else "Needs review: not in the interviewer's copy")
            sr.bold = True
            sr.font.size = Pt(9.5)
            sr.font.color.rgb = GREEN if is_ready(q) else AMBER
        for i in q.get("issues") or []:
            if not isinstance(i, dict):
                continue
            kind = "Judge note, not scored" if i.get("advisory") else f"Flagged by {i.get('source')}"
            ir = doc.add_paragraph().add_run(f"{kind} ({i.get('label')}): {i.get('reason')}")
            ir.font.color.rgb = GREY if i.get("advisory") else AMBER
            ir.font.size = Pt(9.5)
    return _to_bytes(doc)


def results_docx(rows: list[dict], title: str | None = None, summary: list[dict] | None = None) -> io.BytesIO:
    """rows = [{"jd": title, "version": "v1", "run": 1, "marks": [bool]*7, "pass": bool, "error": str|None}]
    summary = [{"jd", "version", "passed", "runs"}] pass rates over repeated runs (optional)."""
    doc = _new_doc()
    n_jds = len({r["jd"] for r in rows})
    _heading(doc, title or f"Results table: {n_jds} JDs against the checklist", 18, INK)
    if summary:
        _heading(doc, "Pass rate over repeated runs", 13)
        _table(doc, [["Job description", "Version", "Passed", "Pass rate"]] + [
            [s["jd"], s["version"], f"{s['passed']} of {s['runs']}",
             (f"{round(100 * s['passed'] / s['runs'])}%", GREEN if s["passed"] == s["runs"] else RED)] for s in summary])
        _heading(doc, "Every run", 13)
    table = [["Job description", "Version", "Run"] + [c["short"] for c in CHECKS] + ["Overall"]]
    for r in rows:
        if r.get("error"):
            table.append([r["jd"], r["version"], r.get("run", 1)] + ["–"] * len(CHECKS) + [("ERROR", RED)])
            continue
        table.append([r["jd"], r["version"], r.get("run", 1)]
                     + [("✓", GREEN) if m else ("✗", RED) for m in r["marks"]]
                     + [("PASS", GREEN) if r["pass"] else ("FAIL", RED)])
    _table(doc, table)
    _heading(doc, "How each check is scored", 13)
    for c in CHECKS:
        doc.add_paragraph(f"{c['label']}: {RULES[c['key']]}", style="List Bullet")
    doc.add_paragraph(f"An output passes only when all {len(CHECKS)} checks pass.")
    return _to_bytes(doc)
