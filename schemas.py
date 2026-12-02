"""JSON schemas for the Generator and the Judge, validated in code with pydantic.

Validation is strict about STRUCTURE (the keys we need exist and have the right types) but lenient about
CONTENT (e.g. 9 questions, or a "Behavioral" label). Content problems are not schema errors: they are
exactly what the checklist must catch and SHOW, so we keep them instead of rejecting the output.
"""
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

TYPES = ("role_skill", "behavioural", "situational")
TYPE_LABELS = {"role_skill": "Role-skill", "behavioural": "Behavioural", "situational": "Situational", "unknown": "Unlabelled"}


class SchemaError(ValueError):
    """The model's reply was not valid JSON in the expected shape."""


def _str(v: Any) -> str:
    return "" if v is None else str(v).strip()


# ---------- Generator ----------
class GenQuestion(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Any = None
    type: str = ""
    question: str = Field(min_length=1)
    jd_reference: str = ""
    skill_tested: str = ""
    good_answer: list[str] = []

    @field_validator("type", "jd_reference", "skill_tested", mode="before")
    @classmethod
    def _to_str(cls, v):
        return _str(v)

    @field_validator("good_answer", mode="before")
    @classmethod
    def _to_list(cls, v):
        # Accept a single string (common with simple prompts) as a one-item list.
        if v is None:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        if isinstance(v, list):
            return [_str(x) for x in v if _str(x)]
        raise ValueError("good_answer must be a list of strings")


class GenUnclear(BaseModel):
    model_config = ConfigDict(extra="ignore")
    phrase: str = Field(min_length=1)
    why_unclear: str = ""
    question_to_hiring_manager: str = ""

    @field_validator("why_unclear", "question_to_hiring_manager", mode="before")
    @classmethod
    def _to_str(cls, v):
        return _str(v)


class GenOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role_title: str = ""
    unclear_requirements: list[GenUnclear] = []
    questions: list[GenQuestion] = Field(min_length=1)

    @field_validator("role_title", mode="before")
    @classmethod
    def _to_str(cls, v):
        return _str(v)

    @field_validator("unclear_requirements", mode="before")
    @classmethod
    def _none_to_list(cls, v):
        return v or []


def normalise_type(raw: str) -> str:
    """Map free-text labels to the three canonical types; anything else becomes 'unknown' (and fails the mix)."""
    s = (raw or "").lower()
    if "behav" in s:
        return "behavioural"
    if re.search(r"situat|hypothet|scenario", s):
        return "situational"
    if re.search(r"role|skill|technical|knowledge|functional", s):
        return "role_skill"
    return "unknown"


def validate_generator(data: Any) -> dict:
    """Return a normalised dict, or raise NotAJobDescription / SchemaError."""
    if isinstance(data, dict) and data.get("error"):
        if "NOT_A_JOB_DESCRIPTION" in str(data["error"]).upper():
            raise NotAJobDescription()
        raise SchemaError(f"model returned an error object: {str(data['error'])[:120]}")
    if not isinstance(data, dict):
        raise SchemaError("top level must be a JSON object")
    try:
        out = GenOutput.model_validate(data)
    except ValidationError as e:
        raise SchemaError(_short(e)) from e
    questions = []
    # Ids are re-assigned by position so the UI, the checks and the Judge all refer to the same numbers.
    for i, q in enumerate(out.questions, 1):
        questions.append({
            "id": i, "type": normalise_type(q.type), "type_raw": q.type, "question": q.question.strip(),
            "jd_reference": q.jd_reference, "skill_tested": q.skill_tested, "good_answer": q.good_answer,
        })
    return {
        "role_title": out.role_title,
        "unclear_requirements": [u.model_dump() for u in out.unclear_requirements],
        "questions": questions,
    }


class NotAJobDescription(Exception):
    pass


# ---------- Judge ----------
class JudgeIssue(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int | None = None
    ids: list[int] | None = None
    reason: str = ""

    @field_validator("reason", mode="before")
    @classmethod
    def _to_str(cls, v):
        return _str(v)


class JudgeCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")
    # 'pass' is a Python keyword, so the field is aliased.
    passed: bool = Field(alias="pass")
    issues: list[JudgeIssue] = []

    @field_validator("issues", mode="before")
    @classmethod
    def _none_to_list(cls, v):
        return v or []


JUDGE_KEYS = ("linked", "no_duplicates", "specific_notes", "appropriate", "type_labels")


class JudgeChecks(BaseModel):
    model_config = ConfigDict(extra="ignore")
    linked: JudgeCheck
    no_duplicates: JudgeCheck
    specific_notes: JudgeCheck
    appropriate: JudgeCheck
    type_labels: JudgeCheck


class JudgeOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    checks: JudgeChecks
    summary: str = ""

    @field_validator("summary", mode="before")
    @classmethod
    def _to_str(cls, v):
        return _str(v)


def validate_judge(data: Any) -> dict:
    try:
        out = JudgeOutput.model_validate(data)
    except ValidationError as e:
        raise SchemaError(_short(e)) from e
    checks = {}
    for k in JUDGE_KEYS:
        c = getattr(out.checks, k)
        issues = [i.model_dump(exclude_none=True) for i in c.issues if i.reason]
        # The Judge's own pass flag is used. Notes listed under a PASSING check are kept and shown as advisories
        # (in testing, the Judge passed a check and noted the question was "still appropriate").
        checks[k] = {"pass": bool(c.passed), "issues": issues}
    return {"checks": checks, "summary": out.summary}


def _short(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:4]:
        loc = ".".join(str(x) for x in err.get("loc", ()))
        parts.append(f"{loc or 'root'}: {err.get('msg')}")
    return "; ".join(parts)
