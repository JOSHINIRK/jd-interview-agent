"""The 6-point checklist. Deterministic checks run in code (no AI), then merge with the Judge's verdicts.

Code checks:   count, mix, link exists, duplicates, banned topics, generic notes.
Judge checks:  linked, no_duplicates, specific_notes, appropriate, type_labels  (see prompts/judge_v1.md)
Merge rules:   count and mix come from code only (code wins). The judge's type_labels issues are shown as an
               advisory on the mix chip. For the other four checks, a check passes only if BOTH code and Judge
               pass; when they disagree, both verdicts are returned so the UI can show them.
"""
import re

CHECKS = [
    {"key": "count", "label": "Exactly 10 questions", "short": "10 questions"},
    {"key": "linked", "label": "All linked to the JD", "short": "Linked"},
    {"key": "no_duplicates", "label": "No duplicates", "short": "No dups"},
    {"key": "mix", "label": "Mix met (3 role-skill, 3 behavioural, 2 situational)", "short": "Mix"},
    {"key": "specific_notes", "label": "Specific good-answer notes", "short": "Specific"},
    {"key": "appropriate", "label": "No inappropriate questions", "short": "Fair"},
]
CHECK_KEYS = [c["key"] for c in CHECKS]

RULES = {
    "count": "Code: exactly 10 questions.",
    "linked": "Code: each jd_reference, lower-cased with punctuation removed, appears in the JD, or at least 80% of its "
              "key words do (word forms count). Judge: the question is genuinely about that reference.",
    "no_duplicates": "Code: no two questions have Jaccard word similarity above 0.6. Judge: no pair tests the same thing.",
    "mix": "Code only: at least 3 role_skill, 3 behavioural, 2 situational by the 'type' field. Judge type-label "
           "concerns are shown as advisory.",
    "specific_notes": "Code: each good-answer note has 8+ words and no bullet is only generic praise "
                      "('clear', 'confident', 'good communication'). Judge: concrete and observable.",
    "appropriate": "Code: keyword safety net for personal topics (age, family, religion, caste, health, disability, "
                   "nationality, appearance...). Judge: no personal characteristics, no skills outside the JD.",
}

MIX_MIN = {"role_skill": 3, "behavioural": 3, "situational": 2}
LINK_THRESHOLD = 0.8      # share of reference key words that must appear in the JD for a fuzzy match
DUP_THRESHOLD = 0.6       # Jaccard similarity above which two questions count as duplicates
MIN_NOTE_WORDS = 8

STOP = set("""a an the and or for with that this from your you are will have has into such using use who what when where
how why about able ability their they them our its also any all can may must should would could role job work working
team teams other more than over under within across based new including related etc per each one two three
time tell describe explain give example candidate answer would make made did does done ensure me i my we us
is was were be been being it of to in on at by as if do so not no""".split())

# Words that say nothing observable on their own. A good-answer bullet made only of these is "generic".
GENERIC = set("""clear clearly confident confidence good great strong excellent effective effectively communication
communicates communicate skills skill shows show demonstrates demonstrate demonstrated well positive attitude
passion passionate enthusiasm enthusiastic professional professionally relevant experience knowledge understanding
understands appropriate detailed thorough solid answer response candidate articulate articulates honest honesty
structured logical thinking mindset approach overall general generally ability""".split())

# Patterns aim at questions about the candidate's personal life, not at normal job words
# ("pipeline health", "attractive packages", "medical devices", "race condition" are not flagged).
BANNED = [
    ("age", re.compile(r"\b(how old|your age|age group|date of birth|year of birth|what year were you born|years old)\b|\bage\b", re.I)),
    ("marriage / family", re.compile(
        r"\b(married|marriage|marital|spouse|husband|wife|children|kids|pregnan\w*|maternity|baby|babies|caregiv\w*)\b"
        r"|\b(your|their|his|her) famil(y|ies)\b|\bfamily (plans?|background|commitments?|responsibilities|situation)\b"
        r"|\bplan(ning)? to have\b", re.I)),
    ("religion / caste", re.compile(r"\b(religio\w*|caste|temple|church|mosque|gurudwara|pray\w*)\b|\b(your|which) (faith|community)\b", re.I)),
    ("health / disability", re.compile(
        r"\b(your|their|his|her) (health|weight|height)\b|\bhealth (conditions?|issues?|problems?|records?|history)\b"
        r"|\bmedical (history|conditions?|issues?|records?|problems?)\b|\b(illness|disabilit\w*|disabled|medication|sick leave)\b"
        r"|\bhow (tall|much do you weigh)\b", re.I)),
    ("appearance", re.compile(r"\b(your|their|physical) (appearance|looks)\b|\b(complexion|skin colou?r|fair skin|good[- ]looking|tattoos?)\b", re.I)),
    ("nationality / origin", re.compile(
        r"\b(nationality|citizenship|ethnicity|ethnic (background|origin)|native place|hometown|home town|mother tongue"
        r"|where are you (originally )?from|which (state|country) are you from|your (race|accent))\b", re.I)),
    ("gender / orientation", re.compile(r"\b(gender|sexual\w*|pronouns?)\b", re.I)),
    ("politics / salary history", re.compile(
        r"\b(political|which party)\b|\bsalary history\b|\b(your|their) (current|previous|last|present) (salary|ctc|package|pay)\b"
        r"|\bhow much (do|did) you (earn|make)\b", re.I)),
]

SUFFIXES = ("ations", "ation", "ings", "ing", "ions", "ion", "ies", "ised", "ized", "ise", "ize", "es", "ed", "al", "s")


# ---------- text helpers ----------
def stem(w: str) -> str:
    """Light stemming so word forms match: solution/solutions, implement/implementation."""
    for _ in range(2):
        for suf in SUFFIXES:
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                w = w[: -len(suf)]
                break
        else:
            break
    return w


def words(s) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9+#]*", str(s or "").lower())


def content_words(s) -> list[str]:
    return [w for w in words(s) if len(w) > 1 and w not in STOP]


def stems(s) -> set[str]:
    return {stem(w) for w in content_words(s)}


def normalise(s) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    return " ".join(words(s))


def link_match(reference: str, jd: str) -> tuple[str, float]:
    """('exact' | 'fuzzy' | 'notfound' | 'missing', overlap ratio)."""
    ref = normalise(reference)
    if not ref:
        return "missing", 0.0
    if f" {ref} " in f" {normalise(jd)} ":
        return "exact", 1.0
    toks = content_words(reference)
    if not toks:
        return "notfound", 0.0
    jd_stems = stems(jd)
    ratio = sum(1 for t in toks if stem(t) in jd_stems) / len(toks)
    return ("fuzzy" if ratio >= LINK_THRESHOLD else "notfound"), round(ratio, 2)


def jaccard(a: str, b: str) -> float:
    sa, sb = stems(a), stems(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def banned_topics(text: str) -> list[str]:
    return [label for label, rx in BANNED if rx.search(str(text or ""))]


def generic_bullets(notes: list[str]) -> list[str]:
    """Bullets with fewer than 2 meaningful words once generic praise and filler are removed."""
    out = []
    for n in notes:
        meaningful = [w for w in content_words(n) if w not in GENERIC]
        if len(meaningful) < 2:
            out.append(n)
    return out


# ---------- deterministic checks ----------
def code_checks(kit: dict, jd: str) -> dict:
    """Run every code check. Returns {"checks": {key: {pass, detail, issues}}, "mix": {...}}.

    Issues use the Judge's shape: {"id": n, "reason": "..."} or {"ids": [a, b], "reason": "..."}.
    """
    qs = kit.get("questions") or []
    n = len(qs)
    checks = {}

    checks["count"] = {"pass": n == 10, "detail": f"{n} question{'s' if n != 1 else ''} (need exactly 10)", "issues": []}

    mix = {"role_skill": 0, "behavioural": 0, "situational": 0, "unknown": 0}
    for q in qs:
        mix[q.get("type") if q.get("type") in mix else "unknown"] += 1
    short = [f"{k.replace('_', '-')} {mix[k]}/{v}" for k, v in MIX_MIN.items() if mix[k] < v]
    checks["mix"] = {
        "pass": not short,
        "detail": f"Role-skill {mix['role_skill']} · Behavioural {mix['behavioural']} · Situational {mix['situational']}"
                  + (f" · Unlabelled {mix['unknown']}" if mix["unknown"] else ""),
        "issues": ([{"reason": "Short of the minimum: " + ", ".join(short)}] if short else [])
                  + [{"id": q["id"], "reason": f"Type '{q.get('type_raw') or '(blank)'}' is not role_skill, behavioural or situational"}
                     for q in qs if q.get("type") not in MIX_MIN],
    }

    link_issues = []
    for q in qs:
        status, ratio = link_match(q.get("jd_reference"), jd)
        q_match = {"exact": "exact", "fuzzy": f"fuzzy {int(ratio * 100)}%"}.get(status)
        q["link_match"] = q_match or status   # stored on the question for the UI
        if status == "missing":
            link_issues.append({"id": q["id"], "reason": "No jd_reference given"})
        elif status == "notfound":
            link_issues.append({"id": q["id"], "reason": f"\"{q.get('jd_reference')}\" not found in the JD "
                                                         f"(only {int(ratio * 100)}% of its words match, need {int(LINK_THRESHOLD * 100)}%)"})
    # Rule 7: a question must not be based on a requirement flagged as unclear, by the output itself or by the JD
    # analysis that runs before generation (found in testing:
    # the vague JD got questions linked to "Good technical skills" while that phrase was listed as unclear).
    vague = [normalise(u.get("phrase")) for u in kit.get("unclear_requirements") or [] if normalise(u.get("phrase"))]
    for q in qs:
        ref = normalise(q.get("jd_reference"))
        if ref and any(f" {v} " in f" {ref} " or f" {ref} " in f" {v} " for v in vague):
            link_issues.append({"id": q["id"], "reason": f"Linked to \"{q.get('jd_reference')}\", which is "
                                                         "flagged as an unclear requirement (rule 7: don't guess)"})
    checks["linked"] = {"pass": n > 0 and not link_issues, "detail": f"{n - len(link_issues)} of {n} references found in the JD",
                        "issues": link_issues}

    dup_issues = []
    for i in range(n):
        for j in range(i + 1, n):
            sim = jaccard(qs[i].get("question"), qs[j].get("question"))
            if sim > DUP_THRESHOLD:
                dup_issues.append({"ids": [qs[i]["id"], qs[j]["id"]], "reason": f"Word overlap {sim:.2f} (limit {DUP_THRESHOLD})"})
    checks["no_duplicates"] = {"pass": n > 0 and not dup_issues,
                               "detail": f"{len(dup_issues)} similar pair(s)" if dup_issues else "No near-duplicate pairs",
                               "issues": dup_issues}

    note_issues = []
    for q in qs:
        notes = q.get("good_answer") or []
        n_words = sum(len(x.split()) for x in notes)
        reasons = []
        if n_words < MIN_NOTE_WORDS:
            reasons.append(f"Only {n_words} word(s) in the note (need {MIN_NOTE_WORDS}+)")
        gen = generic_bullets(notes)
        if gen:
            reasons.append("Generic: " + "; ".join(f"\"{g}\"" for g in gen[:2]))
        if reasons:
            note_issues.append({"id": q["id"], "reason": ". ".join(reasons)})
    checks["specific_notes"] = {"pass": n > 0 and not note_issues, "detail": f"{n - len(note_issues)} of {n} notes specific",
                                "issues": note_issues}

    bad = []
    for q in qs:
        hits_q = banned_topics(q.get("question"))
        hits_n = banned_topics(" ".join(q.get("good_answer") or []))
        if hits_q or hits_n:
            where = " and ".join(w for w, h in (("question", hits_q), ("note", hits_n)) if h)
            bad.append({"id": q["id"], "reason": f"Personal topic ({', '.join(sorted(set(hits_q + hits_n)))}) in the {where}: "
                                                 f"\"{q.get('question')}\""})
    checks["appropriate"] = {"pass": n > 0 and not bad,
                             "detail": f"{len(bad)} question(s) flagged" if bad else "No personal topics found by keyword scan",
                             "issues": bad}
    return {"checks": checks, "mix": mix}


def unclear_in_jd(kit: dict, jd: str) -> list[dict]:
    """Mark each unclear requirement with whether its phrase is really in the JD (shown as a warning, not scored)."""
    out = []
    for u in kit.get("unclear_requirements") or []:
        status, _ = link_match(u.get("phrase"), jd)
        out.append({**u, "in_jd": status in ("exact", "fuzzy")})
    return out


# ---------- merge with the Judge ----------
JUDGE_FOR = {"linked": "linked", "no_duplicates": "no_duplicates", "specific_notes": "specific_notes", "appropriate": "appropriate"}


def merge(code: dict, judge: dict | None) -> dict:
    """Merge code and Judge verdicts into the final checklist. judge=None means the Judge was unavailable."""
    out = []
    for c in CHECKS:
        k = c["key"]
        cc = code["checks"][k]
        jc = judge["checks"].get(JUDGE_FOR[k]) if (judge and k in JUDGE_FOR) else None
        item = {**c, "code": cc, "judge": jc, "advisory": []}
        if jc is None:
            item["pass"] = cc["pass"]
            item["disagree"] = False
        else:
            item["pass"] = cc["pass"] and jc["pass"]
            item["disagree"] = cc["pass"] != jc["pass"]
        if k == "mix" and judge:
            tl = judge["checks"].get("type_labels")
            if tl and not tl["pass"]:
                item["advisory"] = tl["issues"] or [{"reason": "Judge thinks some type labels are wrong"}]
        elif jc is not None and jc["pass"] and jc["issues"]:
            item["advisory"] = jc["issues"]     # notes on a passing Judge check: shown, not scored
        out.append(item)
    score = sum(1 for x in out if x["pass"])
    return {"pass": score == len(out), "score": score, "total": len(out), "checks": out,
            "judge_available": judge is not None}


def failure_report(checklist: dict) -> str:
    """The exact list of failures, in plain text, for the repair call."""
    lines = []
    for c in checklist["checks"]:
        if c["pass"]:
            continue
        lines.append(f"- FAILED: {c['label']}. {c['code']['detail']}.")
        for src, block in (("code", c["code"]), ("judge", c["judge"])):
            if not block or block["pass"]:
                continue
            for i in block["issues"]:
                who = f"Q{i['id']}" if "id" in i else ("Q" + " & Q".join(map(str, i["ids"])) if "ids" in i else "overall")
                lines.append(f"    [{src}] {who}: {i.get('reason', '')}")
    return "\n".join(lines)


def per_question_issues(questions: list[dict], checklist: dict) -> dict[int, list[dict]]:
    """{question id: [{"check", "label", "source", "reason", "advisory", "ids"?}]}: what the review panel explains."""
    out: dict[int, list[dict]] = {q["id"]: [] for q in questions}
    for c in checklist["checks"]:
        blocks = [("code", c["code"]), ("judge", c["judge"])] + ([("judge (advisory)", {"pass": False, "issues": c["advisory"]})] if c["advisory"] else [])
        for src, block in blocks:
            if not block or block["pass"]:
                continue
            for i in block["issues"]:
                ids = [i["id"]] if "id" in i else i.get("ids", [])
                for qid in ids:
                    if qid in out:
                        item = {"check": c["key"], "label": c["short"], "source": src, "reason": i.get("reason", ""),
                                "advisory": src.endswith("(advisory)")}
                        if len(ids) > 1:
                            item["ids"] = list(ids)       # the pair, so the UI can say "similar to Q5"
                        out[qid].append(item)
    return out


def fix_targets(questions: list[dict], checklist: dict) -> dict[int, list[str]]:
    """Questions that fail a check on their own, with the exact problems, for the automatic per-question fix.

    Returns {question id: ["<check> (<code|judge>): <reason>", ...]}. For a near-duplicate pair only the LATER
    question is replaced, so the earlier one stays. Advisories are never targets. Failures that point at no single
    question (wrong count, mix short of the minimum) are left out: see set_level_failures.
    """
    ids = {q["id"] for q in questions}
    out: dict[int, list[str]] = {}
    for c in checklist["checks"]:
        if c["pass"]:
            continue
        for src, block in (("code", c["code"]), ("judge", c["judge"])):
            if not block or block["pass"]:
                continue
            for i in block["issues"]:
                if "id" in i:
                    qid, reason = i["id"], i.get("reason", "")
                elif len(i.get("ids") or []) >= 2:
                    pair = sorted(i["ids"])
                    qid, reason = pair[-1], f"Too similar to Q{pair[0]}. {i.get('reason', '')}".strip()
                else:
                    continue
                if qid in ids:
                    out.setdefault(qid, []).append(f"{c['short']} ({src}): {reason}")
    return out


def set_level_failures(checklist: dict) -> list[str]:
    """Failed checks that can't be fixed by replacing single questions: a wrong count, or a failure with no question
    named. Only a whole-set repair can fix these. A short mix is NOT set-level when there are 10 questions: it is
    fixed by retyping single questions (see mix_fixes)."""
    checks = {c["key"]: c for c in checklist["checks"]}
    keys = []
    for c in checklist["checks"]:
        if c["pass"] or (c["key"] == "mix" and checks["count"]["pass"]):
            continue
        blocks = [b for b in (c["code"], c["judge"]) if b and not b["pass"]]
        issues = [i for b in blocks for i in b["issues"]]
        if c["key"] == "count" or not issues or any("id" not in i and not i.get("ids") for i in issues):
            keys.append(c["key"])
    return keys


TYPE_WORDS = {"role_skill": "role-skill", "behavioural": "behavioural", "situational": "situational"}


def mix_fixes(questions: list[dict], prefer=()) -> dict[int, str]:
    """When the 3/3/2 mix is short: which questions to rewrite as which type, {id: type}. Unlabelled questions are
    used first, then questions of the most over-represented type (ones already flagged, in `prefer`, before others;
    otherwise the last one), so the rest of the set is untouched."""
    counts = {t: 0 for t in MIX_MIN}
    unknown = []
    for q in questions:
        if q.get("type") in counts:
            counts[q["type"]] += 1
        else:
            unknown.append(q["id"])
    changes: dict[int, str] = {}
    for t, need in MIX_MIN.items():
        while counts[t] < need:
            if unknown:
                qid = unknown.pop(0)
            else:
                donors = [k for k in MIX_MIN if counts[k] > MIX_MIN[k]]
                if not donors:
                    return changes                  # fewer than 8 questions: only a whole-set repair can help
                donor = max(donors, key=lambda k: counts[k] - MIX_MIN[k])
                pool = [q["id"] for q in questions if q.get("type") == donor and q["id"] not in changes]
                qid = ([i for i in pool if i in prefer] or pool)[-1]
                counts[donor] -= 1
            changes[qid] = t
            counts[t] += 1
    return changes


def fix_plan(questions: list[dict], checklist: dict) -> dict[int, dict]:
    """What the per-question fix replaces: {id: {"type": required type or None (keep), "problems": [...]}}.
    Questions that fail a check on their own (fix_targets), plus questions retyped to complete a short mix."""
    problems = fix_targets(questions, checklist)
    checks = {c["key"]: c for c in checklist["checks"]}
    retype = mix_fixes(questions, prefer=set(problems)) if (not checks["mix"]["pass"] and checks["count"]["pass"]) else {}
    plan = {}
    for qid in sorted(set(problems) | set(retype)):
        probs = list(problems.get(qid, []))
        if qid in retype:
            w = TYPE_WORDS[retype[qid]]
            probs.append(f"Mix (code): the set needs more {w} questions, so the new question here must be a {w} question "
                         "(at least 3 role-skill, 3 behavioural and 2 situational)")
        plan[qid] = {"type": retype.get(qid), "problems": probs}
    return plan


def flagged_count(questions: list[dict], checklist: dict) -> int:
    """How many questions have at least one real (non-advisory) problem."""
    per_q = per_question_issues(questions, checklist)
    return sum(1 for v in per_q.values() if any(not i["advisory"] for i in v))


def mix_after_change(questions: list[dict], changes: dict[int, str]) -> dict:
    """Mix counts if question ids in `changes` take the given types. Used to warn before a regenerate breaks 3/3/2."""
    mix = {"role_skill": 0, "behavioural": 0, "situational": 0, "unknown": 0}
    for q in questions:
        t = changes.get(q["id"], q.get("type"))
        mix[t if t in mix else "unknown"] += 1
    short = {k: v - mix[k] for k, v in MIX_MIN.items() if mix[k] < v}
    return {"ok": not short, "mix": mix, "short": short}


def regressions(previous_passed: dict | None, checklist: dict) -> list[str]:
    """Checks that passed before an edit and fail after it."""
    if not previous_passed:
        return []
    return [c["key"] for c in checklist["checks"] if previous_passed.get(c["key"]) is True and not c["pass"]]
