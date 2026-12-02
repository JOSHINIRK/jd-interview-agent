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
from concurrent.futures import ThreadPoolExecutor

import config
from ai_client import AIClient, AIError, add_tokens
from checklist import (code_checks, failure_report, merge, mix_after_change, per_question_issues, regressions,
                       unclear_in_jd)
from coverage import compute_coverage, unavailable, validate_requirements, verify_requirements
from schemas import TYPES, NotAJobDescription, SchemaError, validate_generator, validate_judge, validate_replacements

log = logging.getLogger("jdia.pipeline")
# Requirement extraction runs alongside the Generator so the coverage map adds little waiting time.
_SIDE = ThreadPoolExecutor(max_workers=4, thread_name_prefix="side-call")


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

    def extract_requirements(self, jd: str) -> dict:
        """Coverage step: AI proposes requirement phrases, code verifies them. Never raises: failure -> unavailable."""
        try:
            raw, meta = self.ai.json_call(config.requirements_prompt(), wrap("jd", jd), validate_requirements,
                                          label="Requirement extractor")
        except AIError as e:
            log.warning("Requirement extraction failed: %s", e)
            return {"requirements": [], "rejected": [], "error": str(e), "tokens": {}}
        kept, rejected = verify_requirements(raw, jd)
        return {"requirements": kept, "rejected": rejected, "error": None, "tokens": meta["tokens"]}

    def finish(self, jd: str, kit: dict, evaluated: dict, reqs: dict) -> dict:
        """Questions (with issues + requirement ids), checklist, mix, judge and coverage for one final set of questions."""
        per_q = per_question_issues(kit["questions"], evaluated["checklist"])
        if reqs.get("error"):
            cov = unavailable(f"Coverage unavailable: {reqs['error']}")
        elif not reqs["requirements"]:
            cov = unavailable("No requirements could be verified in this JD.")
        else:
            cov = compute_coverage(kit["questions"], reqs["requirements"])
        qmap = cov.get("question_map", {})
        questions = [{**q, "issues": per_q.get(q["id"], []), "requirement_ids": qmap.get(q["id"], [])}
                     for q in kit["questions"]]
        requirements = [{**r, "covered_by": cov["covered_by"].get(r["id"], [])} for r in reqs["requirements"]]
        return {
            "questions": questions,
            "checklist": evaluated["checklist"],
            "mix": evaluated["code"]["mix"],
            "judge": {"available": evaluated["judge"] is not None,
                      "summary": (evaluated["judge"] or {}).get("summary", ""), "error": evaluated["judge_error"]},
            "requirements": requirements,
            "requirements_rejected": reqs.get("rejected", []),
            "coverage": {k: v for k, v in cov.items() if k != "question_map"},
        }

    def evaluate(self, jd: str, kit: dict, emit, attempt: int) -> dict:
        """Steps 3 + 4 for one attempt. The Judge is allowed to fail: we fall back to code checks and say so."""
        emit("checks", "start", attempt)
        code = code_checks(kit, jd)
        emit("checks", "done", attempt)
        judge, judge_error, judge_retries, tokens = None, None, 0, {}
        emit("judge", "start", attempt)
        try:
            judge, meta = self.judge(jd, kit)
            judge_retries, tokens = meta["parse_retries"], meta["tokens"]
        except AIError as e:
            judge_error = str(e)
            log.warning("Judge unavailable on attempt %d: %s", attempt, e)
        emit("judge", "done", attempt)
        checklist = merge(code, judge)
        return {"kit": kit, "code": code, "judge": judge, "judge_error": judge_error,
                "judge_parse_retries": judge_retries, "checklist": checklist, "tokens": tokens}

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

        # Step 2: generate (attempt 1), with requirement extraction for the coverage map running alongside
        emit("read", "done", 1)
        req_future = _SIDE.submit(self.extract_requirements, jd)
        emit("generate", "start", 1)
        try:
            kit, meta = self.generate(jd, version)
        except NotAJobDescription:
            req_future.cancel()
            raise InputError("This doesn't look like a job description, so no questions were written. "
                             "Paste a JD with a role, responsibilities and requirements.", "NOT_A_JD", 422)
        except AIError:
            req_future.cancel()
            raise
        emit("generate", "done", 1)
        tokens = add_tokens({}, meta["tokens"])
        if meta["parse_retries"]:
            warnings.append("The Generator's first reply was not valid JSON; it was retried once.")

        first = self.evaluate(jd, kit, emit, 1)
        tokens = add_tokens(tokens, first["tokens"])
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
                tokens = add_tokens(tokens, meta2["tokens"])
                emit("repair", "done", 2)
                if meta2["parse_retries"]:
                    warnings.append("The repair reply was not valid JSON at first; it was retried once.")
                second = self.evaluate(jd, kit2, emit, 2)
                tokens = add_tokens(tokens, second["tokens"])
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

        emit("coverage", "start", len(attempts))
        reqs = req_future.result()        # the extractor has its own hard deadline, so this can't hang
        tokens = add_tokens(tokens, reqs.get("tokens"))
        emit("coverage", "done", len(attempts))
        emit("done", "done", len(attempts))
        fk = final["kit"]
        done = self.finish(jd, fk, final, reqs)
        if done["coverage"].get("warning"):
            warnings.append(done["coverage"]["warning"] + " (coverage is informational and does not change the score)")
        return {
            "promptVersion": version,
            "promptLabel": config.prompt_versions()[version]["label"],
            "model": self.s.model,
            "judgeModel": self.s.judge_model,
            "role_title": fk.get("role_title") or "",
            **done,
            "unclear_requirements": unclear_in_jd(fk, jd),
            "attempts": len(attempts),
            "repaired": final is not first,          # True only when the repaired attempt is the one shown
            "shownAttempt": attempts.index(final) + 1,
            "autoRepair": auto_repair,
            # Per-attempt scores, so V1 vs Final can be compared before AND after repair.
            "history": [{"attempt": i + 1, "pass": a["checklist"]["pass"], "score": a["checklist"]["score"],
                         "failed": [c["key"] for c in a["checklist"]["checks"] if not c["pass"]]}
                        for i, a in enumerate(attempts)],
            "warnings": warnings,
            "tokens": {**tokens, "total": tokens.get("input", 0) + tokens.get("output", 0)},
            "seconds": round(time.time() - t0, 1),
            "ts": int(time.time() * 1000),
        }

    # ----- regenerate selected questions -----
    def regenerate(self, jd: str, version: str, questions: list, target_ids: list[int], *, types: dict | None = None,
                   reason: str = "", unclear: list | None = None, requirements: list | None = None,
                   previous_passed: dict | None = None) -> dict:
        """Replace ONLY `target_ids`, keep the rest, then re-run code checks + Judge on the full set and recompute
        coverage. types: {id: required type}; default keeps each question's type. Failures are returned, never
        hidden; `regressions` lists checks that passed before and fail now."""
        if version not in config.selectable_versions():
            raise InputError(f"Unknown prompt version '{version}'.", "BAD_VERSION")
        jd = validate_jd(jd, self.s)
        t0 = time.time()
        try:
            kit = validate_generator({"questions": questions, "unclear_requirements": unclear or []})
        except (SchemaError, NotAJobDescription):
            raise InputError("The current questions could not be read. Generate again, then retry.", "BAD_QUESTIONS")
        # Keep the UI flags (locked / regenerated) that schema validation drops. Ids are positions (1..n).
        flags = {i + 1: {k: q.get(k) for k in ("locked", "regenerated") if isinstance(q, dict) and q.get(k)}
                 for i, q in enumerate(questions)}
        ids = [q["id"] for q in kit["questions"]]
        bad = [t for t in target_ids if t not in ids]
        if not target_ids or bad:
            raise InputError(f"Question id(s) {bad or target_ids} not found in this set.", "BAD_TARGET")
        current = {q["id"]: q for q in kit["questions"]}
        types = types or {}
        wanted = {t: types[t] if types.get(t) in TYPES else current[t]["type"] for t in target_ids}
        warnings = []
        mix_check = mix_after_change(kit["questions"], wanted)
        if not mix_check["ok"]:
            warnings.append("The requested type change breaks the 3/3/2 mix: short of "
                            + ", ".join(f"{k.replace('_', '-')} by {v}" for k, v in mix_check["short"].items()) + ".")

        # Requirements: re-verify what the browser sent (never trust it), or extract again if there are none.
        if requirements:
            kept, rejected = verify_requirements(requirements, jd)
            reqs = {"requirements": kept, "rejected": rejected, "error": None, "tokens": {}}
        else:
            reqs = self.extract_requirements(jd)
        missed = []
        if reqs["requirements"]:
            others = [q for q in kit["questions"] if q["id"] not in target_ids]
            by_id = {r["id"]: r for r in reqs["requirements"]}
            missed = sorted((by_id[r] for r in compute_coverage(others, reqs["requirements"])["missed"]),
                            key=lambda r: r["priority"] != "must_have")     # must-haves first

        system = config.generator_prompt(version) + "\n\n" + config.regenerate_prompt()
        parts = [wrap("jd", jd), wrap("current_questions", questions_json(kit)),
                 wrap("replace", "\n".join(f"id {t}: type {wanted[t]}" for t in target_ids))]
        if missed:
            parts.append(wrap("missed_requirements", "\n".join(
                f"- {r['text']}" + (" (must-have)" if r["priority"] == "must_have" else "") for r in missed[:12])))
        if reason.strip():
            parts.append(wrap("user_feedback", reason.strip()[:300]))
        try:
            new, meta = self.ai.json_call(system, "\n\n".join(parts),
                                          lambda d: validate_replacements(d, target_ids), label="Generator")
        except NotAJobDescription:
            raise InputError("The model refused to write a replacement for this JD. Try again.", "REGEN_REFUSED", 422)
        for t in target_ids:
            if new[t]["type"] != wanted[t]:
                warnings.append(f"Q{t}: asked for {wanted[t].replace('_', '-')}, "
                                f"the model wrote {new[t]['type'].replace('_', '-')}.")

        new_kit = {**kit, "questions": [new.get(q["id"], q) for q in kit["questions"]]}
        evaluated = self.evaluate(jd, new_kit, lambda *a: None, 1)
        tokens = add_tokens(add_tokens(meta["tokens"], evaluated["tokens"]), reqs.get("tokens"))
        done = self.finish(jd, new_kit, evaluated, reqs)
        for q in done["questions"]:
            q.update(flags.get(q["id"], {}))
            if q["id"] in new:
                q["regenerated"] = True
        if evaluated["judge_error"]:
            warnings.append(f"The Judge could not run, so only code checks were applied. ({evaluated['judge_error']})")
        regress = regressions(previous_passed, done["checklist"])
        if regress:
            warnings.append("This change made a check fail that passed before: " + ", ".join(regress) + ".")
        if done["coverage"].get("warning"):
            warnings.append(done["coverage"]["warning"] + " (coverage is informational and does not change the score)")
        return {**done, "regenerated": target_ids, "regressions": regress, "warnings": warnings,
                "tokens": {**tokens, "total": tokens.get("input", 0) + tokens.get("output", 0)},
                "seconds": round(time.time() - t0, 1)}

