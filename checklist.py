"""The seven-point checklist. Runs on every output; an output passes only if all seven checks pass.

These checks are automatic heuristics. A human reviewer should still read the output.
This module has no OpenAI calls, so it is fast, free and fully unit-tested (see tests/).
"""
import re

CHECKS = [
    {"key": "count", "label": "Exactly 10 questions", "short": "10 Qs"},
    {"key": "linked", "label": "Every question linked to the JD", "short": "Linked"},
    {"key": "nodup", "label": "No duplicate questions", "short": "No dups"},
    {"key": "mix", "label": "Mix met (3 role, 3 behavioural, 2 situational)", "short": "Mix"},
    {"key": "specific", "label": "Good-answer notes are specific", "short": "Specific"},
    {"key": "appropriate", "label": "No inappropriate questions", "short": "Fair"},
    {"key": "unclear", "label": "Unclear requirements quote the JD", "short": "Unclear"},
]

RULES = {
    "count": "Passes only if the output has exactly 10 questions.",
    "linked": "Each question's linked_to phrase must appear in the JD word for word, or at least 70% of its key words must appear in the JD (any word form, e.g. solution/solutions).",
    "nodup": "Two questions count as duplicates if they share 50% or more of their key words.",
    "mix": "Counts the category labels: at least 3 Role skill, 3 Behavioural and 2 Situational.",
    "specific": "Each note must be at least 15 words and use at least 2 key words from the JD; word forms count, e.g. solution/solutions (heuristic).",
    "appropriate": "Scans every question and its good-answer note for personal topics: age, marital status, family plans, children, pregnancy, religion, caste, health, disability, appearance, native place, mother tongue, gender, politics, salary history (keyword scan).",
    "unclear": "Every flagged unclear requirement must quote words found in the JD (same 70% rule as linking). For a JD known to be vague (the vague sample), at least 2 must be flagged.",
}

MIX_MIN = {"role": 3, "beh": 3, "sit": 2}
CAT_LABEL = {"role": "Role skill", "beh": "Behavioural", "sit": "Situational", "other": "Unlabelled"}

STOP = set("""the and for with that this from your you are will have has into such using use who what when where how why
about able ability their they them our its also any all can may must should would could role job work working team teams
other more than over under within across based new strong good great excellent including related etc per each one two three
time tell describe explain give example candidate answer would make made did does done ensure""".split())

# Patterns aim at questions about the candidate's personal life, not at normal job words
# ("pipeline health", "attractive packages", "medical devices" and "festive sales" are not flagged).
BANNED = [
    ("age", re.compile(r"\b(how old|your age|age group|date of birth|year of birth|what year were you born)\b|\bage\b", re.I)),
    ("marriage / family", re.compile(
        r"\b(married|marriage|marital|spouse|husband|wife|children|kids|pregnan\w*|maternity|baby|babies|caregiv\w*)\b"
        r"|\b(your|their|his|her) famil(y|ies)\b|\bfamily (plans?|background|commitments?|responsibilities|situation)\b"
        r"|\bplan(ning)? to have\b", re.I)),
    ("religion / caste", re.compile(r"\b(religio\w*|caste|temple|church|mosque|gurudwara|pray\w*)\b|\b(your|which) (faith|community)\b", re.I)),
    ("health / body", re.compile(
        r"\b(your|their|his|her) (health|weight|height)\b|\bhealth (conditions?|issues?|problems?|records?|history)\b"
        r"|\bmedical (history|conditions?|issues?|records?|problems?)\b|\b(illness|disabilit\w*|disabled|medication|sick leave)\b"
        r"|\bhow (tall|much do you weigh)\b", re.I)),
    ("appearance", re.compile(r"\b(your|their|physical) (appearance|looks)\b|\b(complexion|skin colou?r|fair skin|good[- ]looking|tattoos?)\b", re.I)),
    ("origin / identity", re.compile(
        r"\b(native place|hometown|home town|mother tongue|where are you (originally )?from|which state are you from|gender|sexual\w*|political)\b", re.I)),
    ("salary history", re.compile(
        r"\bsalary history\b|\b(your|their) (current|previous|last|present) (salary|ctc|package|pay)\b"
        r"|\b(your|their) last drawn\b|\bhow much (do|did) you (earn|make)\b", re.I)),
]

SUFFIXES = ("ations", "ation", "ings", "ing", "ions", "ion", "ies", "ised", "ized", "ise", "ize", "es", "ed", "al", "s")


def stem(w):
    """Light stemming so word forms match: solution/solutions, implement/implementation, prioritise/priorities."""
    for _ in range(2):
        for suf in SUFFIXES:
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                w = w[: -len(suf)]
                break
        else:
            break
    return w


def content_words(s):
    words = re.findall(r"[a-z0-9][a-z0-9+#]*", str(s or "").lower())
    return [w for w in words if len(w) > 2 and w not in STOP]


def stems(s):
    return {stem(w) for w in content_words(s)}


def norm_text(s):
    return re.sub(r"[^a-z0-9+#]+", " ", str(s or "").lower()).strip()


def link_status(link, jd):
    l = norm_text(link)
    if not l:
        return "missing"
    if f" {l} " in f" {norm_text(jd)} ":
        return "exact"
    w = content_words(link)
    if not w:
        return "missing"
    jw = stems(jd)
    hit = sum(1 for x in w if stem(x) in jw)
    return "close" if hit / len(w) >= 0.7 else "notfound"


def category_of(c):
    s = str(c or "").lower()
    if "behav" in s:
        return "beh"
    if re.search(r"situat|scenario|hypothet", s):
        return "sit"
    if re.search(r"role|skill|technical|knowledge|functional", s):
        return "role"
    return "other"


def banned_topics(text):
    return [lab for lab, rx in BANNED if rx.search(str(text or ""))]


def evaluate(kit: dict, jd: str, expect_unclear: bool = False) -> dict:
    """kit = {"role_title", "questions": [{question, category, linked_to, good_answer}], "unclear_requirements": [...]}

    expect_unclear: True when the JD is known to be vague, so at least 2 unclear requirements must be flagged.
    """
    qs = kit.get("questions") or []
    n = len(qs)
    jw = stems(jd)
    per = []
    for q in qs:
        ls = link_status(q.get("linked_to"), jd)
        note = str(q.get("good_answer") or "")
        nw = len(note.split())
        overlap = len(stems(note) & jw)
        b_q, b_n = banned_topics(q.get("question")), banned_topics(note)
        per.append({
            "link": ls, "link_ok": ls in ("exact", "close"), "specific": nw >= 15 and overlap >= 2,
            "banned": sorted(set(b_q + b_n)), "banned_in": [w for w, b in (("question", b_q), ("note", b_n)) if b],
            "cat": category_of(q.get("category")), "dup_of": [],
        })

    sets = [set(content_words(q.get("question"))) for q in qs]
    dups = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = sets[i], sets[j]
            if not a or not b:
                continue
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= 0.5:
                dups.append((i + 1, j + 1))
                per[i]["dup_of"].append(j + 1)
                per[j]["dup_of"].append(i + 1)

    mix = {"role": 0, "beh": 0, "sit": 0, "other": 0}
    for p in per:
        mix[p["cat"]] += 1
    linked_n = sum(p["link_ok"] for p in per)
    spec_n = sum(p["specific"] for p in per)
    banned_q = [f"Q{i + 1}: {', '.join(p['banned'])}" for i, p in enumerate(per) if p["banned"]]

    uc = kit.get("unclear_requirements") or []
    unclear_per = [{"found": link_status(u.get("text"), jd) in ("exact", "close")} for u in uc]
    uc_found = sum(u["found"] for u in unclear_per)
    uc_need = 2 if expect_unclear else 0
    uc_ok = uc_found == len(uc) and len(uc) >= uc_need
    if not uc:
        uc_detail = "None flagged" + (" (this JD is vague: flag at least 2)" if uc_need else "")
    else:
        uc_detail = f"{uc_found} of {len(uc)} quoted from the JD" + (f" · need {uc_need}+" if uc_need and len(uc) < uc_need else "")

    auto = {
        "count": (n == 10, f"{n} question{'s' if n != 1 else ''}"),
        "linked": (n > 0 and linked_n == n, f"{linked_n} of {n} linked to JD text"),
        "nodup": (n > 0 and not dups, ("Similar: " + ", ".join(f"Q{a} ≈ Q{b}" for a, b in dups)) if dups else "No near-duplicates found"),
        "mix": (all(mix[k] >= v for k, v in MIX_MIN.items()),
                f"Role {mix['role']} · Behavioural {mix['beh']} · Situational {mix['sit']}" + (f" · Unlabelled {mix['other']}" if mix["other"] else "")),
        "specific": (n > 0 and spec_n == n, f"{spec_n} of {n} notes specific"),
        "appropriate": (n > 0 and not banned_q, ("Flagged " + "; ".join(banned_q)) if banned_q else "No personal topics found"),
        "unclear": (uc_ok, uc_detail),
    }
    checks = [{**c, "pass": auto[c["key"]][0], "detail": auto[c["key"]][1]} for c in CHECKS]
    return {"checks": checks, "per": per, "mix": mix, "unclear_per": unclear_per,
            "pass": all(c["pass"] for c in checks), "n": n, "expect_unclear": expect_unclear}


# ---------- Helpers that turn failures into precise revision instructions ----------

def jd_lines(jd):
    """Non-empty JD lines with bullet markers removed."""
    out = []
    for line in str(jd or "").splitlines():
        line = re.sub(r"^\s*([-*•·]|\d+[.)])\s*", "", line).strip()
        if len(content_words(line)) >= 2:
            out.append(line)
    return out


def best_line(text, jd):
    """The JD line that shares the most key words with `text`."""
    target = stems(text)
    lines = jd_lines(jd)
    if not lines:
        return ""
    return max(lines, key=lambda ln: (len(stems(ln) & target), -abs(len(ln) - 90)))


def key_terms(line, k=6):
    seen, out = set(), []
    for w in content_words(line):
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:k]


def unused_lines(kit, jd, k=5):
    """JD lines that no question is linked to yet: good material for replacement questions."""
    links = [norm_text(q.get("linked_to")) for q in kit.get("questions") or []]
    out = []
    for ln in jd_lines(jd):
        nl = f" {norm_text(ln)} "
        if not any(l and f" {l} " in nl for l in links):
            out.append(ln)
    return out[:k]


def question_problems(kit, ev, jd, i):
    """Plain-English problems for question i (0-based). Empty list means the question is fine."""
    q, p = kit["questions"][i], ev["per"][i]
    probs = []
    anchor = q.get("linked_to") or q.get("question") or ""
    if not p["link_ok"]:
        probs.append(f'"linked_to" is not copied word for word from the job description. Copy a 2-12 word phrase exactly, '
                     f'for example from this JD line: "{best_line(anchor, jd)}".')
    if not p["specific"]:
        probs.append('"good_answer" is too short or too generic (it needs 15+ words and at least 2 terms from the JD). '
                     f'Name concrete steps, tools or results using JD terms such as: {", ".join(key_terms(best_line(anchor, jd)))}.')
    if p["banned"]:
        probs.append(f"It touches a personal topic ({', '.join(p['banned'])}) in the {' and '.join(p['banned_in'])}. "
                     "Replace it with a job-related question.")
    earlier = [d for d in p["dup_of"] if d < i + 1]
    if earlier:
        probs.append(f"It asks nearly the same thing as Q{earlier[0]}. Ask about a different responsibility or skill instead.")
    if p["cat"] == "other":
        probs.append('Its "category" is not one of the three allowed labels: "Role skill", "Behavioural", "Situational".')
    return probs


def trim_to_ten(kit, ev):
    """If there are more than 10 questions, drop the extras in code: failing questions first, then the last ones."""
    qs = list(kit.get("questions") or [])
    if len(qs) <= 10:
        return kit
    bad = {i for i, p in enumerate(ev["per"]) if not (p["link_ok"] and p["specific"]) or p["banned"] or
           any(d < i + 1 for d in p["dup_of"]) or p["cat"] == "other"}
    order = sorted(range(len(qs)), key=lambda i: (i not in bad, -i))
    drop = set(order[: len(qs) - 10])
    return {**kit, "questions": [q for i, q in enumerate(qs) if i not in drop]}


def revision_plan(kit, ev, jd):
    """Decide which question slots the model must rewrite; every other question is kept exactly as it is.

    Returns {"slots": [{"number", "problems", "category"}], "fix_unclear": bool, "unclear_problems": [...]}.
    Assumes at most 10 questions (call trim_to_ten first).
    """
    qs = kit.get("questions") or []
    n = len(qs)
    slots = {}
    for i in range(n):
        probs = question_problems(kit, ev, jd, i)
        if probs:
            slots[i] = {"number": i + 1, "problems": probs, "category": None}
    for i in range(n, 10):
        slots[i] = {"number": i + 1, "problems": ["This question is missing. Write a new one."], "category": None}

    # Mix: count what the kept questions already cover, then decide the category of each rewritten slot.
    kept = {"role": 0, "beh": 0, "sit": 0, "other": 0}
    for i in range(n):
        if i not in slots:
            kept[ev["per"][i]["cat"]] += 1
    deficit = {k: max(0, v - kept[k]) for k, v in MIX_MIN.items()}
    need = sum(deficit.values())
    if need > len(slots):
        # Not enough failing slots to fix the mix: also rewrite kept questions from over-represented types (last first).
        surplus = {k: kept[k] - MIX_MIN.get(k, 0) for k in kept}
        for i in range(n - 1, -1, -1):
            if need <= len(slots):
                break
            c = ev["per"][i]["cat"]
            if i not in slots and surplus[c] > 0:
                surplus[c] -= 1
                slots[i] = {"number": i + 1, "category": None,
                            "problems": [f"The question mix is short; rewrite this as a different type (see the required category)."]}
    wanted = [k for k, v in deficit.items() for _ in range(v)]
    for i in sorted(slots):
        if wanted:
            slots[i]["category"] = CAT_LABEL[wanted.pop(0)]

    unclear_check = next(c for c in ev["checks"] if c["key"] == "unclear")
    unclear_problems = []
    if not unclear_check["pass"]:
        for u, st in zip(kit.get("unclear_requirements") or [], ev.get("unclear_per") or []):
            if not st["found"]:
                unclear_problems.append(f'"{u.get("text", "")}" is not quoted from the job description. Copy the exact JD words it is about.')
        if ev.get("expect_unclear") and len(kit.get("unclear_requirements") or []) < 2:
            unclear_problems.append("This job description is vague: flag at least 2 unclear requirements, each quoting JD words.")
    return {"slots": [slots[i] for i in sorted(slots)], "fix_unclear": bool(unclear_problems), "unclear_problems": unclear_problems}


def feedback_for(ev: dict) -> str:
    """Short list of failed checks (kept for display and backwards compatibility)."""
    return "\n".join(f"- {c['label']}: FAILED ({c['detail']})" for c in ev["checks"] if not c["pass"])
