"""Word (.docx) exports: the questions document and the results table."""
import io
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from checklist import CHECKS, RULES, evaluate
from interview_agent import PROMPTS
from samples import expects_unclear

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


def questions_docx(result: dict, jd: str) -> io.BytesIO:
    kit = result["kit"]
    ev = evaluate(kit, jd, expects_unclear(jd))
    cfg = PROMPTS.get(result.get("version", "v3"), PROMPTS["v3"])
    doc = _new_doc()
    _heading(doc, f"Interview questions: {kit.get('role_title') or 'Role'}", 20, INK)
    meta = doc.add_paragraph()
    r = meta.add_run(f"Generated {datetime.now():%d %b %Y, %H:%M} · prompt {cfg['short']} · model {result.get('model', '')} · JD Interview Agent")
    r.font.size = Pt(9)
    r.font.color.rgb = GREY

    _heading(doc, f"Checklist: {'PASS' if ev['pass'] else 'FAIL'}", 14, GREEN if ev["pass"] else RED)
    _table(doc, [["Check", "Result", "Detail"]] + [[c["label"], ("Pass" if c["pass"] else "Fail", GREEN if c["pass"] else RED), c["detail"]] for c in ev["checks"]])

    if kit.get("unclear_requirements"):
        _heading(doc, "Unclear requirements to check with the hiring manager", 14)
        for u in kit["unclear_requirements"]:
            txt = f"\"{u.get('text', '')}\""
            if u.get("issue"):
                txt += f" — {u['issue']}"
            if u.get("ask"):
                txt += f" Ask: {u['ask']}"
            doc.add_paragraph(txt, style="List Bullet")

    review = result.get("ai_review") or {}
    if review.get("weak") or review.get("duplicates"):
        _heading(doc, "AI review notes (advisory)", 14)
        for w in review.get("weak", []):
            doc.add_paragraph(f"Q{w['number']}: may not really test its linked requirement. {w.get('comment', '')}", style="List Bullet")
        for d in review.get("duplicates", []):
            doc.add_paragraph(f"Q{d['first']} and Q{d['second']} may get the same answer. {d.get('comment', '')}", style="List Bullet")

    _heading(doc, "Questions", 14)
    for i, q in enumerate(kit.get("questions", []), 1):
        p = doc.add_paragraph()
        rr = p.add_run(f"{i}. {q.get('question', '')}")
        rr.bold = True
        rr.font.size = Pt(12)
        m = doc.add_paragraph()
        mr = m.add_run(f"Type: {q.get('category') or 'Unlabelled'}   |   Linked to JD: \"{q.get('linked_to') or 'none'}\"")
        mr.font.size = Pt(9.5)
        mr.font.color.rgb = GREY
        n = doc.add_paragraph()
        n.add_run("What a good answer looks like: ").bold = True
        n.add_run(q.get("good_answer", ""))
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
