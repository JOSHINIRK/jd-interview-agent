"""The pipeline: analyse JD -> Generator -> deterministic checks -> Judge -> merge -> fix rounds -> result.

    Step 1  validate input                   (validate_jd)
    Step 2  ANALYSE the whole JD first        (prompts/requirements_v2.md): requirements, each clear or vague, checked
            against the JD in code. Too few clear requirements -> ask the user to clarify, write nothing (no guessing).
    Step 3  GENERATOR call -> strict JSON     (prompts/generator_<v>.md); Final also gets the analysis
    Step 4  deterministic checks in code      (checklist.code_checks)
    Step 5  JUDGE call -> strict JSON         (prompts/judge_v1.md), a separate AI call
    Step 6  while anything fails (up to MAX_FIX_ROUNDS rounds, within the time budget):
            - wrong count (or a failure naming no question): a whole-set repair with the exact failure list
            - otherwise: replace ONLY the failing questions (and retype single questions if the mix is short), told
              the exact problems; then steps 4-5 again on the full set (revalidation). Kept only if it is better.
    Step 7  return questions + checklist + coverage + unclear requirements + attempts

Failures are never hidden: if a question still fails after the last round (or a call errors), the best result is
returned with that question's problem explained, for the recruiter to review before the interview.
"""
import json
import logging
import time

import config
from ai_client import AIClient, AIError, add_tokens
from checklist import (MIX_MIN, code_checks, failure_report, fix_plan, flagged_count, merge, mix_after_change, normalise,
                       per_question_issues, regressions, set_level_failures, unclear_in_jd)
from coverage import assess_jd, compute_coverage, unavailable, validate_analysis, verify_requirements
from schemas import TYPES, NotAJobDescription, SchemaError, validate_generator, validate_judge, validate_replacements

log = logging.getLogger("jdia.pipeline")
NOT_A_JD_MESSAGE = ("This doesn't look like a job description, so no questions were written. "
                    "Paste a JD with a role, responsibilities and requirements.")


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


def quality(evaluated: dict) -> tuple[int, int]:
    """Higher is better: checklist score first, then fewer questions with a problem."""
    return evaluated["checklist"]["score"], -flagged_count(evaluated["kit"]["questions"], evaluated["checklist"])


def unclear_phrases(unclear) -> list[str]:
    return [str(u.get("phrase")).strip()[:200] for u in unclear or [] if isinstance(u, dict) and str(u.get("phrase") or "").strip()]


def analysis_text(reqs: dict) -> str:
    """The <jd_analysis> block for the Generator: checked requirements (must-haves first), then the vague phrases."""
    lines = ["CLEAR requirements (verified in the JD; base every question on one of these, must-haves first):"]
    for r in sorted(reqs.get("requirements") or [], key=lambda r: r["priority"] != "must_have"):
        lines.append(f"- {r['text']}" + (" (must-have)" if r["priority"] == "must_have" else "") + f" [{r['category']}]")
    if reqs.get("vague"):
        lines.append("VAGUE phrases (do NOT base a question on these; list each in unclear_requirements):")
        lines += [f"- \"{v['phrase']}\": {v['why_unclear']}" for v in reqs["vague"]]
    return "\n".join(lines)


def with_vague(kit: dict, vague) -> dict:
    """Add the analysis' vague phrases to the output's unclear list (shown to the user, and checked by rule 7)."""
    have = [normalise(u.get("phrase")) for u in kit.get("unclear_requirements") or []]
    extra = []
    for v in vague or []:
        p = normalise(v["phrase"])
        if p and not any(h and (f" {p} " in f" {h} " or f" {h} " in f" {p} ") for h in have):
            extra.append(dict(v))
            have.append(p)
    return {**kit, "unclear_requirements": list(kit.get("unclear_requirements") or []) + extra} if extra else kit


class Pipeline:
    def __init__(self, settings: config.Settings | None = None, client=None):
        self.s = settings or config.load_settings()
        self.ai = AIClient(self.s, client)

    # ----- individual steps -----
    def generate(self, jd: str, version: str, repair_of: dict | None = None, failures: str = "", analysis: dict | None = None):
        system = config.generator_prompt(version)
        user = wrap("jd", jd)
        if analysis and analysis.get("requirements") and config.uses_analysis(version):
            user += "\n\n" + wrap("jd_analysis", analysis_text(analysis))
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

    def extract_requirements(self, jd: str, raise_outage: bool = False) -> dict:
        """JD analysis: the AI proposes requirement phrases and says which are clear; code verifies every phrase is in
        the JD. Clear ones feed the coverage map and the Generator; vague ones become unclear requirements.
        An unusable reply -> {"error": ...} and the run continues without the analysis. With raise_outage, a timeout,
        key or network error is raised instead: the Generator would only fail the same way after another wait."""
        try:
            raw, meta = self.ai.json_call(config.requirements_prompt(), wrap("jd", jd), validate_analysis,
                                          label="JD analysis")
        except AIError as e:
            if raise_outage and e.code != "BAD_AI_JSON":
                raise
            log.warning("JD analysis failed: %s", e)
            return {"requirements": [], "vague": [], "missing": [], "is_jd": True, "rejected": [], "error": str(e),
                    "tokens": {}}
        kept, rejected = verify_requirements([r for r in raw["requirements"] if r["clear"]], jd)
        vague_kept, vague_rejected = verify_requirements([r for r in raw["requirements"] if not r["clear"]], jd)
        vague = [{"phrase": r["text"],
                  "why_unclear": r.get("why_unclear") or "The JD doesn't say what this means in practice.",
                  "question_to_hiring_manager": r.get("question_to_hiring_manager")
                  or f"What exactly does \"{r['text']}\" involve in this role?"} for r in vague_kept]
        return {"requirements": kept, "vague": vague, "missing": raw["missing"], "is_jd": raw["is_job_description"],
                "rejected": rejected + vague_rejected, "error": None, "tokens": meta["tokens"]}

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

    # ----- replace selected questions (used by the automatic fix and by Regenerate) -----
    @staticmethod
    def missed_requirements(kit: dict, target_ids, reqs: dict) -> list[dict]:
        """Requirements no kept question covers, must-haves first: good topics for the replacement questions."""
        if not reqs or not reqs.get("requirements"):
            return []
        others = [q for q in kit["questions"] if q["id"] not in target_ids]
        by_id = {r["id"]: r for r in reqs["requirements"]}
        return sorted((by_id[r] for r in compute_coverage(others, reqs["requirements"])["missed"]),
                      key=lambda r: r["priority"] != "must_have")

    def replace_questions(self, jd: str, version: str, kit: dict, wanted: dict, *, missed=(), reason: str = "",
                          problems: dict | None = None, unclear: list | None = None):
        """ONE Generator call in REPLACE MODE: new questions for the ids in `wanted` ({id: required type}).
        `problems` ({id: [reason]}) says exactly why each one failed, so the new version doesn't repeat it."""
        target_ids = list(wanted)
        system = config.generator_prompt(version) + "\n\n" + config.regenerate_prompt()
        parts = [wrap("jd", jd), wrap("current_questions", questions_json(kit)),
                 wrap("replace", "\n".join(f"id {t}: type {wanted[t]}" for t in target_ids))]
        if problems and any(problems.get(t) for t in target_ids):
            parts.append(wrap("problems_to_fix", "\n".join(
                f"id {t}:\n" + "\n".join(f"- {p}" for p in problems[t]) for t in target_ids if problems.get(t))))
        vague = unclear_phrases(unclear)
        if vague:
            parts.append(wrap("unclear_requirements", "\n".join(f"- {p}" for p in vague)))
        if missed:
            parts.append(wrap("missed_requirements", "\n".join(
                f"- {r['text']}" + (" (must-have)" if r["priority"] == "must_have" else "") for r in list(missed)[:12])))
        if reason.strip():
            parts.append(wrap("user_feedback", reason.strip()[:300]))
        return self.ai.json_call(system, "\n\n".join(parts), lambda d: validate_replacements(d, target_ids),
                                 label="Generator")

    def auto_fix(self, jd: str, version: str, base: dict, emit, attempt: int, reqs: dict, warnings: list,
                 plan: dict | None = None):
        """One fix round: replace ONLY the questions in the plan (failed a check on their own, or retyped to complete
        a short mix), telling the Generator the exact problems, then re-check the whole set (code + Judge).
        Returns the new evaluation, or None if the call failed."""
        kit = base["kit"]
        plan = plan if plan is not None else fix_plan(kit["questions"], base["checklist"])
        if not plan:
            return None
        problems = {t: p["problems"] for t, p in plan.items()}
        targets = sorted(plan)
        current = {q["id"]: q for q in kit["questions"]}
        wanted = {t: plan[t]["type"] or current[t]["type"] for t in targets if plan[t]["type"] or current[t]["type"] in TYPES}
        counts = {k: sum(1 for q in kit["questions"] if q["id"] not in plan and q["type"] == k) + list(wanted.values()).count(k)
                  for k in MIX_MIN}
        for t in targets:          # an unlabelled question nobody retyped gets the type the mix needs most
            if t not in wanted:
                wanted[t] = max(MIX_MIN, key=lambda k: MIX_MIN[k] - counts[k])
                counts[wanted[t]] += 1
        wanted = {t: wanted[t] for t in targets}
        emit("repair", "start", attempt)
        try:
            new, meta = self.replace_questions(jd, version, kit, wanted, problems=problems,
                                               unclear=kit.get("unclear_requirements"),
                                               missed=self.missed_requirements(kit, targets, reqs))
        except NotAJobDescription:
            warnings.append("The automatic fix was refused by the model, so the flagged questions are shown for review.")
            emit("repair", "done", attempt)
            return None
        except AIError as e:
            warnings.append(f"The automatic fix failed ({e}), so the flagged questions are shown for review.")
            emit("repair", "done", attempt)
            return None
        emit("repair", "done", attempt)
        fixed_kit = {**kit, "questions": [new.get(q["id"], q) for q in kit["questions"]]}
        evaluated = self.evaluate(jd, fixed_kit, emit, attempt)
        evaluated["tokens"] = add_tokens(meta["tokens"], evaluated["tokens"])
        evaluated["kind"] = "fix"
        evaluated["fixed"] = {t: {"problems": problems[t], "previous": current[t]["question"]} for t in targets}
        return evaluated

    def repair_set(self, jd: str, version: str, base: dict, emit, attempt: int, reqs: dict, warnings: list):
        """Whole-set repair (wrong count, or a failure that names no question): the Generator rewrites the set with
        the exact failure list, then it is re-checked. Returns the new evaluation, or None if the call failed."""
        emit("repair", "start", attempt)
        try:
            kit2, meta = self.generate(jd, version, repair_of=base["kit"], failures=failure_report(base["checklist"]),
                                       analysis=reqs)
        except NotAJobDescription:
            warnings.append("The repair call claimed this is not a job description; showing the earlier attempt instead.")
            emit("repair", "done", attempt)
            return None
        except AIError as e:
            warnings.append(f"The automatic repair failed ({e}). Showing the earlier attempt with its failures.")
            emit("repair", "done", attempt)
            return None
        emit("repair", "done", attempt)
        if meta["parse_retries"]:
            warnings.append("The repair reply was not valid JSON at first; it was retried once.")
        evaluated = self.evaluate(jd, with_vague(kit2, reqs.get("vague")), emit, attempt)
        evaluated["tokens"] = add_tokens(meta["tokens"], evaluated["tokens"])
        evaluated["kind"] = "repair"
        return evaluated

    # ----- the whole flow -----
    def run(self, jd: str, version: str | None = None, auto_repair: bool = True, on_event=None,
            clarify: bool = True) -> dict:
        """clarify=True: if the JD is too vague for 10 questions, return {"needsClarification": True, ...} with the
        questions to ask, instead of guessing. clarify=False ("Generate anyway") writes questions regardless."""
        version = version or config.default_version()
        if version not in config.selectable_versions():
            raise InputError(f"Unknown prompt version '{version}'. Use one of: {', '.join(config.selectable_versions())}.",
                             "BAD_VERSION")
        jd = validate_jd(jd, self.s)
        emit = (lambda step, state, attempt: on_event({"step": step, "state": state, "attempt": attempt})) if on_event \
            else (lambda *a: None)
        t0 = time.time()
        warnings = []

        # Step 2: analyse the whole JD before writing anything
        emit("read", "start", 1)
        reqs = self.extract_requirements(jd, raise_outage=True)
        emit("read", "done", 1)
        tokens = add_tokens({}, reqs.get("tokens"))
        if reqs["error"]:
            warnings.append("The JD analysis step failed, so the questions were written without it "
                            f"(coverage unavailable). ({reqs['error']})")
        elif not reqs["is_jd"] and not reqs["requirements"] and not reqs["vague"]:
            raise InputError(NOT_A_JD_MESSAGE, "NOT_A_JD", 422)
        assessment = assess_jd(reqs["requirements"], reqs["vague"], reqs["missing"], self.s.min_clear_requirements)
        if clarify and not reqs["error"] and not assessment["sufficient"]:
            emit("done", "done", 1)
            return {
                "needsClarification": True, "clarification": assessment,
                "promptVersion": version, "promptLabel": config.prompt_versions()[version]["label"],
                "model": self.s.model, "judgeModel": self.s.judge_model,
                "tokens": {**tokens, "total": tokens.get("input", 0) + tokens.get("output", 0)},
                "seconds": round(time.time() - t0, 1), "ts": int(time.time() * 1000),
            }
        if not assessment["sufficient"] and not reqs["error"]:
            warnings.append(assessment["reason"] + " Questions were written anyway, as you asked; they avoid the vague parts.")

        # Step 3: generate (attempt 1)
        emit("generate", "start", 1)
        try:
            kit, meta = self.generate(jd, version, analysis=reqs)
        except NotAJobDescription:
            raise InputError(NOT_A_JD_MESSAGE, "NOT_A_JD", 422)
        emit("generate", "done", 1)
        tokens = add_tokens(tokens, meta["tokens"])
        if meta["parse_retries"]:
            warnings.append("The Generator's first reply was not valid JSON; it was retried once.")
        kit = with_vague(kit, reqs["vague"])

        first = self.evaluate(jd, kit, emit, 1)
        first["kind"] = "generate"
        tokens = add_tokens(tokens, first["tokens"])
        attempts = [first]
        final = first

        # Step 6: fix rounds until every check passes. Each round is re-checked in full and kept only if it is better.
        # Budget: if the run already used most of the time a person will wait, stop and show the best result so far.
        def over_budget():
            return time.time() - t0 > 2.5 * self.s.timeout_s

        rounds, not_better = 0, 0
        fixed_info = {}             # question id -> why it was replaced, and its first version (accepted rounds only)
        while auto_repair and not final["checklist"]["pass"] and rounds < self.s.max_fix_rounds:
            if over_budget():
                warnings.append("Auto-repair was skipped because the first attempt was slow. Use Regenerate to try again."
                                if rounds == 0 else
                                f"Automatic fixing stopped after {rounds} round(s) because the run was slow.")
                break
            rounds += 1
            n = len(attempts) + 1
            plan = fix_plan(final["kit"]["questions"], final["checklist"])
            if set_level_failures(final["checklist"]) or not plan:
                candidate = self.repair_set(jd, version, final, emit, n, reqs, warnings)
            else:
                candidate = self.auto_fix(jd, version, final, emit, n, reqs, warnings, plan)
            if candidate is None:          # the call failed; its warning is already added
                break
            tokens = add_tokens(tokens, candidate["tokens"])
            attempts.append(candidate)
            if candidate["kind"] == "repair":
                # Keep the better attempt. In testing, a repair sometimes scored LOWER than attempt 1; showing the
                # worse one would hide good work. All scores stay visible in "history".
                if candidate["checklist"]["score"] >= final["checklist"]["score"]:
                    final, fixed_info = candidate, {}
                else:
                    warnings.append(f"The repair scored lower ({candidate['checklist']['score']}/6) than the attempt "
                                    f"before it ({final['checklist']['score']}/6), so that attempt is kept.")
            elif quality(candidate) > quality(final):
                for qid, info in candidate["fixed"].items():
                    prev = fixed_info.get(qid)
                    fixed_info[qid] = {"problems": list(dict.fromkeys((prev["problems"] if prev else []) + info["problems"])),
                                       "previous": prev["previous"] if prev else info["previous"]}
                final = candidate
            else:
                not_better += 1
        if not_better:
            warnings.append(f"The automatic fix did not make the set better in {not_better} of {rounds} round(s); "
                            "those versions were not used.")
        if final["judge_error"]:
            warnings.append(f"The Judge could not run, so only code checks were applied. ({final['judge_error']})")

        emit("coverage", "start", len(attempts))
        emit("coverage", "done", len(attempts))
        emit("done", "done", len(attempts))
        fk = final["kit"]
        done = self.finish(jd, fk, final, reqs)
        for q in done["questions"]:            # say which questions were replaced automatically, and why
            if q["id"] in fixed_info:
                q["auto_fix"] = {**fixed_info[q["id"]], "resolved": not any(not i["advisory"] for i in q["issues"])}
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
            "repaired": final is not first,          # True only when a repaired / fixed attempt is the one shown
            "shownAttempt": attempts.index(final) + 1,
            "autoRepair": auto_repair,
            "fixRounds": rounds,
            "jdAnalysis": {"available": not reqs["error"], "clear": assessment["clear_count"], "vague": len(reqs["vague"]),
                           "minClear": assessment["min_clear"], "sufficient": assessment["sufficient"],
                           "usedByGenerator": bool(reqs["requirements"]) and config.uses_analysis(version)},
            # Per-attempt scores, so V1 vs Final can be compared before AND after repair.
            # kind: generate | repair (whole set) | fix (only the listed questions, in "fixed").
            "history": [{"attempt": i + 1, "kind": a["kind"], "pass": a["checklist"]["pass"], "score": a["checklist"]["score"],
                         "failed": [c["key"] for c in a["checklist"]["checks"] if not c["pass"]],
                         **({"fixed": sorted(a["fixed"])} if a.get("fixed") else {})}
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
        # Keep the UI flags that schema validation drops (locked, regenerated, approved by the recruiter, replaced
        # automatically). Ids are positions (1..n).
        flags = {i + 1: {k: q.get(k) for k in ("locked", "regenerated", "approved", "auto_fix") if isinstance(q, dict) and q.get(k)}
                 for i, q in enumerate(questions)}
        # The problems the browser was showing for each target, so the replacement doesn't repeat them.
        problems = {}
        for i, q in enumerate(questions):
            if i + 1 in target_ids and isinstance(q, dict) and isinstance(q.get("issues"), list):
                problems[i + 1] = [f"{str(x.get('label', ''))[:40]} ({str(x.get('source', ''))[:20]}): {str(x.get('reason', ''))[:300]}"
                                   for x in q["issues"][:6] if isinstance(x, dict) and not x.get("advisory")]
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
        missed = self.missed_requirements(kit, target_ids, reqs)
        try:
            new, meta = self.replace_questions(jd, version, kit, wanted, missed=missed, reason=reason,
                                               problems=problems, unclear=kit.get("unclear_requirements"))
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
                q.pop("approved", None)          # a new question needs its own review
                q.pop("auto_fix", None)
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

