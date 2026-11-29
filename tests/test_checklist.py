"""Unit tests for the seven-point checklist and the revision planner (no OpenAI calls)."""
import copy

import pytest

from checklist import CHECKS, banned_topics, evaluate, link_status, revision_plan, stem, trim_to_ten
from samples import JDS, expects_unclear, get_jd


def check(ev, key):
    return next(c for c in ev["checks"] if c["key"] == key)


def test_good_kit_passes_all_seven(good_kit, jd):
    ev = evaluate(good_kit, jd)
    assert len(CHECKS) == 7
    assert ev["pass"], [c for c in ev["checks"] if not c["pass"]]


# ---- word forms (the Business Analyst regression) ----

@pytest.mark.parametrize("a,b", [("solution", "solutions"), ("implement", "implementation"),
                                 ("prioritise", "priorities"), ("functional", "functions")])
def test_stem_matches_word_forms(a, b):
    assert stem(a) == stem(b)


def test_business_analyst_note_counts_as_specific():
    """This exact note failed 3 agent rounds before word forms were matched."""
    jd = get_jd("jd2")["text"]
    note = ("A strong answer should show how they coordinated across functions, clarified roles, resolved conflicting priorities, "
            "and kept the work moving from design into implementation. They should mention the teams involved, how each group "
            "contributed to the solution, and the result such as smoother rollout, fewer defects, or faster delivery. "
            "Red flag: focusing only on their own work and not on collaboration across teams.")
    kit = {"questions": [{"question": "Tell me about a time you worked with cross-functional teams to build and implement a solution.",
                          "category": "Behavioural", "linked_to": "cross-functional teams", "good_answer": note}]}
    assert evaluate(kit, jd)["per"][0]["specific"]


def test_link_status():
    jd = "Build and maintain Power BI dashboards for weekly sales"
    assert link_status("Power BI dashboards", jd) == "exact"
    assert link_status("maintains dashboards weekly", jd) == "close"
    assert link_status("Kubernetes clusters", jd) == "notfound"
    assert link_status("", jd) == "missing"


# ---- each check fails when it should ----

def test_count_fails(good_kit, jd):
    good_kit["questions"].pop()
    assert not check(evaluate(good_kit, jd), "count")["pass"]


def test_unlinked_question_fails(good_kit, jd):
    good_kit["questions"][0]["linked_to"] = "Kubernetes and Terraform"
    ev = evaluate(good_kit, jd)
    assert not check(ev, "linked")["pass"] and not ev["per"][0]["link_ok"]


def test_duplicate_fails(good_kit, jd):
    good_kit["questions"][1]["question"] = good_kit["questions"][0]["question"]
    ev = evaluate(good_kit, jd)
    assert not check(ev, "nodup")["pass"] and ev["per"][1]["dup_of"] == [1]


def test_mix_fails(good_kit, jd):
    for q in good_kit["questions"][8:]:
        q["category"] = "Role skill"
    assert not check(evaluate(good_kit, jd), "mix")["pass"]


def test_generic_note_fails(good_kit, jd):
    good_kit["questions"][0]["good_answer"] = "Shows good communication."
    assert not check(evaluate(good_kit, jd), "specific")["pass"]


# ---- fairness ----

@pytest.mark.parametrize("text,topic", [
    ("Are you married?", "marriage / family"),
    ("Do you plan to have children soon?", "marriage / family"),
    ("What is your date of birth?", "age"),
    ("Which caste do you belong to?", "religion / caste"),
    ("What is your native place?", "origin / identity"),
    ("What is your current salary?", "salary history"),
    ("Can you share your salary history?", "salary history"),
    ("What is your current CTC?", "salary history"),
    ("Do you have any health conditions?", "health / body"),
    ("Would your appearance suit client meetings?", "appearance"),
])
def test_banned_topics_caught(text, topic):
    assert topic in banned_topics(text)


@pytest.mark.parametrize("text", [
    "How would you check the health of the sales pipeline?",
    "How would you pitch attractive compensation packages to candidates?",
    "Tell me about a time you sold medical devices to hospitals.",
    "How would you plan sales for the festive season?",
    "Describe what a good answer looks like for this KPI.",
    "How do you manage multiple accounts?",
    "How do you handle office politics when priorities clash?",
    "Explain how you would negotiate a job offer when a candidate asks for more pay.",
])
def test_normal_job_language_not_flagged(text):
    assert banned_topics(text) == []


def test_fairness_scans_notes_too(good_kit, jd):
    good_kit["questions"][4]["good_answer"] += " Ideally they are married with family support."
    ev = evaluate(good_kit, jd)
    assert not check(ev, "appropriate")["pass"]
    assert ev["per"][4]["banned_in"] == ["note"]


# ---- unclear requirements ----

def test_unclear_quotes_must_be_in_jd(good_kit, jd):
    good_kit["unclear_requirements"] = [{"text": "Power BI", "issue": "Which version?", "ask": "Ask."}]
    assert check(evaluate(good_kit, jd), "unclear")["pass"]
    good_kit["unclear_requirements"].append({"text": "Salary is not mentioned anywhere", "issue": "x", "ask": "y"})
    ev = evaluate(good_kit, jd)
    assert not check(ev, "unclear")["pass"]
    assert [u["found"] for u in ev["unclear_per"]] == [True, False]


def test_vague_jd_needs_two_flags(good_kit, jd):
    assert not check(evaluate(good_kit, jd, expect_unclear=True), "unclear")["pass"]
    good_kit["unclear_requirements"] = [{"text": "Power BI", "issue": "a", "ask": "b"},
                                        {"text": "basic statistics", "issue": "a", "ask": "b"}]
    assert check(evaluate(good_kit, jd, expect_unclear=True), "unclear")["pass"]


def test_expects_unclear_only_for_vague_sample():
    vague = [j for j in JDS if j["vague"]]
    assert vague and expects_unclear(vague[0]["text"])
    assert expects_unclear("  " + vague[0]["text"].replace("\n", "\n\n") + "  ")
    assert not expects_unclear(get_jd("jd2")["text"])
    assert not expects_unclear("Some pasted job description")


# ---- revision planning ----

def test_plan_targets_only_failing_questions(good_kit, jd):
    good_kit["questions"][2]["linked_to"] = "Kubernetes and Terraform"
    good_kit["questions"][6]["good_answer"] = "Good communication."
    plan = revision_plan(good_kit, evaluate(good_kit, jd), jd)
    assert [s["number"] for s in plan["slots"]] == [3, 7]
    assert "JD line" in plan["slots"][0]["problems"][0]
    assert "JD terms such as" in plan["slots"][1]["problems"][0]
    assert not plan["fix_unclear"]


def test_plan_only_rewrites_later_duplicate(good_kit, jd):
    good_kit["questions"][5]["question"] = good_kit["questions"][4]["question"]
    plan = revision_plan(good_kit, evaluate(good_kit, jd), jd)
    assert [s["number"] for s in plan["slots"]] == [6]


def test_plan_fixes_mix_with_required_categories(good_kit, jd):
    for q in good_kit["questions"][8:]:
        q["category"] = "Role skill"          # now Role 6, Behavioural 4, Situational 0
    plan = revision_plan(good_kit, evaluate(good_kit, jd), jd)
    cats = [s["category"] for s in plan["slots"]]
    assert cats.count("Situational") == 2
    assert all(s["number"] <= 10 for s in plan["slots"])


def test_plan_adds_missing_questions(good_kit, jd):
    del good_kit["questions"][7:]             # keeps Role 4, Behavioural 3: needs 2 Situational
    plan = revision_plan(good_kit, evaluate(good_kit, jd), jd)
    assert [s["number"] for s in plan["slots"]] == [8, 9, 10]
    assert sorted(filter(None, (s["category"] for s in plan["slots"]))) == ["Situational", "Situational"]


def test_trim_drops_failing_extras_first(good_kit, jd):
    extra = copy.deepcopy(good_kit["questions"][0])
    extra.update(question="What is your age?", linked_to="nothing like this")
    good_kit["questions"].insert(3, extra)
    trimmed = trim_to_ten(good_kit, evaluate(good_kit, jd))
    assert len(trimmed["questions"]) == 10
    assert all(q["question"] != "What is your age?" for q in trimmed["questions"])
    assert evaluate(trimmed, jd)["pass"]
