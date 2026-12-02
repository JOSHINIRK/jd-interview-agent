"""The pipeline: Generator -> deterministic checks -> Judge -> merge -> (one repair) -> result.

    Step 1  validate input                   (validate_jd)
    Step 2  GENERATOR call -> strict JSON     (prompts/generator_<v>.md)
    Step 3  deterministic checks in code      (checklist.code_checks)
    Step 4  JUDGE call -> strict JSON         (prompts/judge_v1.md), a separate AI call
    Step 5  if anything fails: ONE repair call to the Generator with the exact failure list, then steps 3-4 again
    Step 6  return questions + checklist + unclear requirements + attempt count

Failures are never hidden: if the repair still fails (or the repair call itself errors), the best available
result is returned with its failures marked.
"""
import json
import logging
import time

import config
from ai_client import AIClient, AIError
from checklist import code_checks, failure_report, merge, per_question_issues, unclear_in_jd
from schemas import NotAJobDescription, validate_generator, validate_judge

log = logging.getLogger("jdia.pipeline")


class InputError(Exception):
    """Bad user input. Message is safe to show; status is the HTTP status."""

    def __init__(self, message: str, code: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def validate_jd(jd, settings: config.Settings) -> str:
    jd = str(jd or "").strip()
    if not jd:
        raise InputError("Paste a job description first.", "EMPTY")
    if len(jd) < settings.min_jd_chars:
        raise InputError(f"That doesn't look like a job description: it's only {len(jd)} characters. "
                         f"Paste the full JD (at least {settings.min_jd_chars} characters).", "TOO_SHORT")
    if len(jd) > settings.max_jd_chars:
        raise InputError(f"That JD is {len(jd):,} characters; the limit is {settings.max_jd_chars:,}. "
                         "Remove boilerplate such as company history or benefits and try again.", "TOO_LONG")
    return jd


def wrap(tag: str, text: str) -> str:
    """Wrap untrusted text in a tag, neutralising any copy of that tag inside it so the data can't 'close' the block."""
    safe = str(text).replace(f"<{tag}>", f"[{tag}]").replace(f"</{tag}>", f"[/{tag}]")
    return f"<{tag}>\n{safe}\n</{tag}>"


def questions_json(kit: dict) -> str:
    """The questions as the Judge sees them. '</' is escaped so text inside can't close the <questions> tag."""
    slim = [{k: q.get(k) for k in ("id", "type", "question", "jd_reference", "skill_tested", "good_answer")}
            for q in kit.get("questions") or []]
    return json.dumps(slim, ensure_ascii=False, indent=1).replace("</", "<\\/")


class Pipeline:
    def __init__(self, settings: config.Settings | None = None, client=None):
        self.s = settings or config.load_settings()
        self.ai = AIClient(self.s, client)

    # ----- individual steps -----
    def generate(self, jd: str, version: str, repair_of: dict | None = None, failures: str = ""):
        system = config.generator_prompt(version)
        user = wrap("jd", jd)
        if repair_of is not None:
            system += "\n\n" + config.repair_prompt()
            user += "\n\n" + wrap("previous_output", json.dumps(
                {"role_title": repair_of.get("role_title"), "unclear_requirements": repair_of.get("unclear_requirements"),
                 "questions": json.loads(questions_json(repair_of))}, ensure_ascii=False))
            user += "\n\n" + wrap("failures", failures)
        return self.ai.json_call(system, user, validate_generator, label="Generator")

    def judge(self, jd: str, kit: dict):
        user = wrap("jd", jd) + "\n\n" + f"<questions>\n{questions_json(kit)}\n</questions>"
        return self.ai.json_call(config.judge_prompt(), user, validate_judge, model=self.s.judge_model, label="Judge")

    def evaluate(self, jd: str, kit: dict, emit, attempt: int) -> dict:
        """Steps 3 + 4 for one attempt. The Judge is allowed to fail: we fall back to code checks and say so."""
        emit("checks", "start", attempt)
        code = code_checks(kit, jd)
        emit("checks", "done", attempt)
        judge, judge_error, judge_retries = None, None, 0
        emit("judge", "start", attempt)
        try:
            judge, meta = self.judge(jd, kit)
            judge_retries = meta["parse_retries"]
        except AIError as e:
            judge_error = str(e)
            log.warning("Judge unavailable on attempt %d: %s", attempt, e)
        emit("judge", "done", attempt)
        checklist = merge(code, judge)
        return {"kit": kit, "code": code, "judge": judge, "judge_error": judge_error,
                "judge_parse_retries": judge_retries, "checklist": checklist}

    # ----- the whole flow -----
    def run(self, jd: str, version: str | None = None, auto_repair: bool = True, on_event=None) -> dict:
        version = version or config.default_version()
        if version not in config.selectable_versions():
            raise InputError(f"Unknown prompt version '{version}'. Use one of: {', '.join(config.selectable_versions())}.",
                             "BAD_VERSION")
        jd = validate_jd(jd, self.s)
        emit = (lambda step, state, attempt: on_event({"step": step, "state": state, "attempt": attempt})) if on_event \
            else (lambda *a: None)
        t0 = time.time()
        warnings = []

        # Step 2: generate (attempt 1)
        emit("read", "done", 1)
        emit("generate", "start", 1)
        try:
            kit, meta = self.generate(jd, version)
        except NotAJobDescription:
            raise InputError("This doesn't look like a job description, so no questions were written. "
                             "Paste a JD with a role, responsibilities and requirements.", "NOT_A_JD", 422)
        emit("generate", "done", 1)
        if meta["parse_retries"]:
            warnings.append("The Generator's first reply was not valid JSON; it was retried once.")

        first = self.evaluate(jd, kit, emit, 1)
        attempts = [first]
        final = first

        # Step 5: one repair attempt if anything failed
        # Budget: if attempt 1 already used most of the time a person will wait, show it rather than repairing.
        over_budget = time.time() - t0 > 2.5 * self.s.timeout_s
        if not first["checklist"]["pass"] and auto_repair and over_budget:
            warnings.append("Auto-repair was skipped because the first attempt was slow. Use Regenerate to try again.")
        if not first["checklist"]["pass"] and auto_repair and not over_budget:
            failures = failure_report(first["checklist"])
            emit("repair", "start", 2)
            try:
                kit2, meta2 = self.generate(jd, version, repair_of=kit, failures=failures)
                emit("repair", "done", 2)
                if meta2["parse_retries"]:
                    warnings.append("The repair reply was not valid JSON at first; it was retried once.")
                second = self.evaluate(jd, kit2, emit, 2)
                attempts.append(second)
                # Keep the better attempt. In testing, a repair sometimes scored LOWER than attempt 1; showing the
                # worse one would hide good work. Both scores stay visible in "history".
                if second["checklist"]["score"] >= first["checklist"]["score"]:
                    final = second
                else:
                    warnings.append(f"The repair scored lower ({second['checklist']['score']}/6) than attempt 1 "
                                    f"({first['checklist']['score']}/6), so attempt 1 is shown.")
            except NotAJobDescription:
                warnings.append("The repair call claimed this is not a job description; showing attempt 1 instead.")
                emit("repair", "done", 2)
            except AIError as e:
                warnings.append(f"The automatic repair failed ({e}). Showing attempt 1 with its failures.")
                emit("repair", "done", 2)
        if final["judge_error"]:
            warnings.append(f"The Judge could not run, so only code checks were applied. ({final['judge_error']})")

        emit("done", "done", len(attempts))
        fk = final["kit"]
        per_q = per_question_issues(fk["questions"], final["checklist"])
        questions = [{**q, "issues": per_q.get(q["id"], [])} for q in fk["questions"]]
        return {
            "promptVersion": version,
            "promptLabel": config.prompt_versions()[version]["label"],
            "model": self.s.model,
            "judgeModel": self.s.judge_model,
            "role_title": fk.get("role_title") or "",
            "questions": questions,
            "unclear_requirements": unclear_in_jd(fk, jd),
            "checklist": final["checklist"],
            "mix": final["code"]["mix"],
            "judge": {"available": final["judge"] is not None, "summary": (final["judge"] or {}).get("summary", ""),
                      "error": final["judge_error"]},
            "attempts": len(attempts),
            "repaired": final is not first,          # True only when the repaired attempt is the one shown
            "shownAttempt": attempts.index(final) + 1,
            "autoRepair": auto_repair,
            # Per-attempt scores, so V1 vs Final can be compared before AND after repair.
            "history": [{"attempt": i + 1, "pass": a["checklist"]["pass"], "score": a["checklist"]["score"],
                         "failed": [c["key"] for c in a["checklist"]["checks"] if not c["pass"]]}
                        for i, a in enumerate(attempts)],
            "warnings": warnings,
            "seconds": round(time.time() - t0, 1),
            "ts": int(time.time() * 1000),
        }
