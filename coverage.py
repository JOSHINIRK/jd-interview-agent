"""JD analysis + coverage map. Coverage (which JD requirements got a question) is INFORMATIONAL: never changes PASS/FAIL.

The analysis runs BEFORE the questions are written. The AI proposes requirement phrases and says which are clear
enough to ask about; code decides whether the JD is clear enough for 10 questions (assess_jd), else the user is asked.
The AI only proposes requirement phrases. Code decides everything else:
  - each phrase must really be in the JD (same exact/fuzzy match as jd_reference), else it is rejected and shown;
  - priority comes from the JD's own words (the phrase's line, then its section heading), not from the model;
  - questions are mapped to requirements by matching jd_reference to requirement text.
"""
import re

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from checklist import content_words, link_match, normalise, stem
from schemas import SchemaError

MUST = re.compile(r"\b(must|required|mandatory|essential|minimum)\b", re.I)
NICE = re.compile(r"\b(preferred|nice to have|good to have|bonus|desirable|advantage|optional|plus)\b", re.I)
BULLET = re.compile(r"^\s*([-*•·]|\d+[.)])\s+")
CATEGORIES = ("skill", "responsibility", "qualification")
MAP_OVERLAP = 0.75   # share of the shorter phrase's key words that must match for a fuzzy question->requirement link


# ---------- schema for the extractor reply ----------
def _flag(v, default=True) -> bool:
    """Lenient boolean: models sometimes answer "false" or "no" as strings."""
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "no", "0", "vague", "unclear", "")
    return bool(v)


class _Req(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str | int | None = None
    text: str
    category: str = ""
    priority: str = ""
    clear: bool = True                      # False = too vague to ask about without guessing
    why_unclear: str = ""
    question_to_hiring_manager: str = ""

    @field_validator("text", "category", "priority", "why_unclear", "question_to_hiring_manager", mode="before")
    @classmethod
    def _s(cls, v):
        return "" if v is None else str(v).strip()

    @field_validator("clear", mode="before")
    @classmethod
    def _b(cls, v):
        return _flag(v)


class _Missing(BaseModel):
    model_config = ConfigDict(extra="ignore")
    topic: str = ""
    question: str = ""

    @field_validator("topic", "question", mode="before")
    @classmethod
    def _s(cls, v):
        return "" if v is None else str(v).strip()


class _Reqs(BaseModel):
    model_config = ConfigDict(extra="ignore")
    requirements: list[_Req]
    is_job_description: bool = True
    missing_information: list[_Missing] = []

    @field_validator("is_job_description", mode="before")
    @classmethod
    def _b(cls, v):
        return _flag(v)

    @field_validator("missing_information", mode="before")
    @classmethod
    def _list(cls, v):
        return v if isinstance(v, list) else []


def validate_analysis(data) -> dict:
    """The analysis reply: {"requirements": [...], "is_job_description": bool, "missing": [{topic, question}]}."""
    if isinstance(data, dict) and "requirements" not in data and _flag(data.get("is_job_description"), True) is False:
        data = {**data, "requirements": []}
    try:
        out = _Reqs.model_validate(data)
    except ValidationError as e:
        raise SchemaError("requirements: " + "; ".join(str(x.get("msg")) for x in e.errors()[:3])) from e
    return {"requirements": [r.model_dump() for r in out.requirements], "is_job_description": out.is_job_description,
            "missing": [m.model_dump() for m in out.missing_information if m.question][:5]}


def validate_requirements(data) -> list[dict]:
    return validate_analysis(data)["requirements"]


# ---------- priority from the JD's own words ----------
def _scope_priority(text: str) -> str | None:
    m, n = bool(MUST.search(text)), bool(NICE.search(text))
    if m and n:
        return "unclear"          # both kinds of word in the same place: don't pick one
    return "must_have" if m else "nice_to_have" if n else None


def _line_and_heading(phrase: str, jd: str) -> tuple[str, str]:
    """The JD line containing the phrase (best word overlap if not exact) and the nearest heading above it."""
    lines = jd.splitlines()
    target = f" {normalise(phrase)} "
    idx = next((i for i, ln in enumerate(lines) if target in f" {normalise(ln)} "), None)
    if idx is None:
        want = {stem(w) for w in content_words(phrase)}
        scored = [(len(want & {stem(w) for w in content_words(ln)}), i) for i, ln in enumerate(lines)]
        best = max(scored, default=(0, None))
        idx = best[1] if best[0] else None
    if idx is None:
        return "", ""
    heading = ""
    for j in range(idx - 1, -1, -1):
        ln = lines[j].strip()
        # A heading: not a bullet, short (<= 6 words). Blank lines are skipped.
        if ln and not BULLET.match(ln) and len(ln.split()) <= 6:
            heading = ln
            break
    return lines[idx], heading


def priority_for(phrase: str, jd: str) -> str:
    """must_have / nice_to_have / unclear from keywords on the phrase's line, else its section heading."""
    line, heading = _line_and_heading(phrase, jd)
    for scope in (line or phrase, heading):
        p = _scope_priority(scope) if scope else None
        if p:
            return p
    return "unclear"


# ---------- verify, map, measure ----------
def verify_requirements(raw: list[dict], jd: str) -> tuple[list[dict], list[dict]]:
    """Keep requirements whose text is in the JD; return (kept, rejected). Ids are re-assigned R1..Rn in order."""
    kept, rejected, seen = [], [], set()
    for r in raw:
        text = r.get("text", "")
        status, ratio = link_match(text, jd)
        key = normalise(text)
        if status not in ("exact", "fuzzy"):
            rejected.append({"text": text, "reason": f"not found in the JD ({int(ratio * 100)}% of words match)"})
            continue
        if key in seen:
            continue
        seen.add(key)
        cat = r.get("category", "").lower()
        kept.append({
            "id": f"R{len(kept) + 1}", "text": text, "match": status,
            "category": cat if cat in CATEGORIES else "skill",
            "priority": priority_for(text, jd),          # code decides (keyword rule), not the model
            "priority_model": r.get("priority", ""),
            **{k: r[k] for k in ("why_unclear", "question_to_hiring_manager") if r.get(k)},
        })
    return kept, rejected


def assess_jd(clear: list[dict], vague: list[dict], missing: list[dict], min_clear: int) -> dict:
    """Is the JD clear enough to write 10 distinct questions without guessing? Code decides, from the verified
    requirements: at least `min_clear` clear ones. If not, the questions to ask the hiring manager."""
    n = len(clear)
    questions = [{"topic": v["phrase"], "why": v.get("why_unclear", ""), "question": v["question_to_hiring_manager"]}
                 for v in vague]
    questions += [{"topic": m["topic"] or "Missing information", "why": "", "question": m["question"]} for m in missing]
    if n < min_clear and not questions:
        questions = [{"topic": "Main duties and skills", "why": "The JD names very few specific requirements.",
                      "question": "What are the main day-to-day duties, and which specific skills, tools or "
                                  "qualifications does this role need?"}]
    return {
        "sufficient": n >= min_clear, "clear_count": n, "min_clear": min_clear,
        "found": [r["text"] for r in clear], "questions": questions[:8],
        "reason": "" if n >= min_clear else (
            f"This JD names {n} specific requirement{'' if n == 1 else 's'} that can be asked about without guessing. "
            f"At least {min_clear} are needed to write 10 distinct, relevant questions."),
    }


def _matches(ref: str, req: str) -> bool:
    a, b = normalise(ref), normalise(req)
    if not a or not b:
        return False
    if f" {a} " in f" {b} " or f" {b} " in f" {a} ":
        return True
    sa = {stem(w) for w in content_words(ref)}
    sb = {stem(w) for w in content_words(req)}
    if not sa or not sb:
        return False
    return len(sa & sb) / min(len(sa), len(sb)) >= MAP_OVERLAP


def map_questions(questions: list[dict], requirements: list[dict]) -> dict[int, list[str]]:
    """{question id: [requirement ids]} by matching each jd_reference to requirement text."""
    return {q["id"]: [r["id"] for r in requirements if _matches(q.get("jd_reference", ""), r["text"])] for q in questions}


def compute_coverage(questions: list[dict], requirements: list[dict]) -> dict:
    qmap = map_questions(questions, requirements)
    covered_by = {r["id"]: [] for r in requirements}
    for qid, rids in qmap.items():
        for rid in rids:
            covered_by[rid].append(qid)
    covered = [rid for rid, qs in covered_by.items() if qs]
    missed = [rid for rid, qs in covered_by.items() if not qs]
    must_missed = [r["id"] for r in requirements if r["priority"] == "must_have" and r["id"] in missed]
    total = len(requirements)
    return {
        "available": True, "total": total, "covered": covered, "missed": missed,
        "percent": round(100 * len(covered) / total) if total else None,
        "must_have_missed": must_missed,
        "covered_by": covered_by, "question_map": qmap,
        "warning": (f"{len(must_missed)} must-have requirement(s) have no question: "
                    + ", ".join(must_missed)) if must_missed else None,
    }


def unavailable(error: str) -> dict:
    return {"available": False, "error": error, "total": 0, "covered": [], "missed": [], "percent": None,
            "must_have_missed": [], "covered_by": {}, "question_map": {}, "warning": None}
