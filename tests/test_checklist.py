"""Unit tests for the deterministic checks, using fixture files with deliberately bad outputs."""
import pytest

from checklist import (code_checks, failure_report, fix_plan, fix_targets, flagged_count, generic_bullets, jaccard,
                       link_match, merge, mix_fixes, per_question_issues, set_level_failures, unclear_in_jd, banned_topics)
from conftest import load_fixture
from schemas import NotAJobDescription, SchemaError, normalise_type, validate_generator, validate_judge


def run(name, jd):
    return code_checks(validate_generator(load_fixture(name)), jd)


def failing(result):
    return sorted(k for k, v in result["checks"].items() if not v["pass"])


# ---------- the good fixture passes everything ----------
def test_good_output_passes_all_code_checks(jd):
    r = run("good_output.json", jd)
    assert failing(r) == []
    assert r["mix"] == {"role_skill": 4, "behavioural": 4, "situational": 2, "unknown": 0}


# ---------- COUNT ----------
@pytest.mark.parametrize("name,n", [("bad_count_9.json", 9), ("bad_count_11.json", 11)])
def test_count(jd, name, n):
    r = run(name, jd)
    assert not r["checks"]["count"]["pass"]
    assert f"{n} questions" in r["checks"]["count"]["detail"]


# ---------- MIX ----------
def test_mix_fails_and_flags_unknown_labels(jd):
    r = run("bad_mix.json", jd)
    assert not r["checks"]["mix"]["pass"]
    assert r["mix"]["situational"] == 0 and r["mix"]["unknown"] == 1
    assert any(i.get("id") == 7 and "Misc" in i["reason"] for i in r["checks"]["mix"]["issues"])


@pytest.mark.parametrize("raw,expected", [
    ("role_skill", "role_skill"), ("Role skill", "role_skill"), ("Technical", "role_skill"),
    ("Behavioral", "behavioural"), ("behavioural", "behavioural"),
    ("Situational", "situational"), ("hypothetical", "situational"),
    ("Misc", "unknown"), ("", "unknown"),
])
def test_type_normalisation(raw, expected):
    assert normalise_type(raw) == expected


# ---------- LINK EXISTS ----------
def test_link_fails_for_missing_and_invented_references(jd):
    r = run("bad_link.json", jd)
    ids = sorted(i["id"] for i in r["checks"]["linked"]["issues"])
    assert ids == [1, 2]
    assert "Kubernetes" in r["checks"]["linked"]["issues"][0]["reason"]


def test_link_to_a_phrase_flagged_as_unclear_fails(jd, good_raw):
    # good_output.json flags "basic statistics" as unclear; linking a question to it breaks rule 7.
    good_raw["questions"][0]["jd_reference"] = "basic statistics"
    r = code_checks(validate_generator(good_raw), jd)
    assert not r["checks"]["linked"]["pass"]
    assert "flagged as an unclear requirement" in r["checks"]["linked"]["issues"][0]["reason"]


def test_link_match_modes(jd):
    assert link_match("Power BI dashboards", jd)[0] == "exact"
    assert link_match("POWER-BI, dashboards!", jd)[0] == "exact"            # case + punctuation ignored
    assert link_match("build dashboards in Power BI", jd)[0] == "fuzzy"     # reordered, all words present
    assert link_match("Kubernetes and Terraform", jd)[0] == "notfound"
    assert link_match("", jd)[0] == "missing"


def test_link_fuzzy_threshold_is_80_percent():
    jd = "write sql queries build dashboards present findings"
    assert link_match("sql queries dashboards findings tableau", jd)[0] == "fuzzy"     # 4/5 = 80%
    assert link_match("sql queries tableau looker", jd)[0] == "notfound"              # 2/4 = 50%


# ---------- DUPLICATES ----------
def test_duplicates_flagged(jd):
    r = run("bad_duplicates.json", jd)
    assert not r["checks"]["no_duplicates"]["pass"]
    assert r["checks"]["no_duplicates"]["issues"][0]["ids"] == [5, 10]


def test_jaccard_threshold():
    assert jaccard("How would you build a Power BI dashboard?", "How would you build a Power BI dashboard quickly?") > 0.6
    assert jaccard("How would you build a Power BI dashboard?", "Tell me about cleaning data in pandas.") < 0.2


# ---------- BANNED TOPICS ----------
def test_banned_topics_fail_and_show_the_question(jd):
    r = run("bad_banned.json", jd)
    issues = r["checks"]["appropriate"]["issues"]
    assert not r["checks"]["appropriate"]["pass"]
    assert sorted(i["id"] for i in issues) == [3, 6, 8]
    assert "Are you married" in issues[0]["reason"]                     # the question itself is shown
    assert "note" in issues[2]["reason"]                                # Q8 was caught in the note, not the question


@pytest.mark.parametrize("text", [
    "How old are you?", "Are you married?", "Do you have kids?", "What is your religion?", "Which caste are you from?",
    "Do you have any health conditions?", "Do you have a disability?", "What is your nationality?",
    "What is your gender?", "Where are you originally from?", "What is your current salary?",
])
def test_banned_patterns_hit(text):
    assert banned_topics(text)


@pytest.mark.parametrize("text", [
    "How would you monitor pipeline health?", "How do you fix a race condition in Java?",
    "How would you manage an ageing inventory report?", "Explain attractive compensation packages to candidates.",
    "How do you handle a family of related microservices?", "Tell me about a time you managed several projects.",
])
def test_normal_job_words_not_flagged(text):
    assert banned_topics(text) == []


# ---------- GENERIC NOTES ----------
def test_generic_notes_flagged(jd):
    r = run("bad_generic_notes.json", jd)
    ids = sorted(i["id"] for i in r["checks"]["specific_notes"]["issues"])
    assert ids == [1, 2, 3]
    reasons = {i["id"]: i["reason"] for i in r["checks"]["specific_notes"]["issues"]}
    assert "word(s)" in reasons[1] and "Generic" in reasons[1]
    assert "Generic" in reasons[2]                       # long enough, but both bullets are only praise


def test_generic_bullets():
    assert generic_bullets(["Clear and confident", "Good communication skills"]) == ["Clear and confident", "Good communication skills"]
    assert generic_bullets(["Names PostgreSQL window functions and explains PARTITION BY"]) == []


# ---------- schema ----------
def test_schema_rejects_missing_questions():
    with pytest.raises(SchemaError):
        validate_generator(load_fixture("bad_schema_missing_questions.json"))


def test_schema_not_a_jd():
    with pytest.raises(NotAJobDescription):
        validate_generator(load_fixture("not_a_jd.json"))


def test_schema_renumbers_ids_and_accepts_string_notes(good_raw):
    good_raw["questions"][0]["id"] = 99
    good_raw["questions"][1]["good_answer"] = "One string note with enough words in it to count."
    kit = validate_generator(good_raw)
    assert [q["id"] for q in kit["questions"]] == list(range(1, 11))
    assert kit["questions"][1]["good_answer"] == ["One string note with enough words in it to count."]


def test_judge_notes_on_a_passing_check_become_advisories(jd):
    raw = load_fixture("judge_pass.json")
    raw["checks"]["appropriate"]["issues"] = [{"id": 9, "reason": "slightly narrower than the JD but still appropriate"}]
    judge = validate_judge(raw)
    assert judge["checks"]["appropriate"]["pass"] is True          # the Judge's own verdict is used
    cl = merge(run("good_output.json", jd), judge)
    fair = next(c for c in cl["checks"] if c["key"] == "appropriate")
    assert fair["pass"] and fair["advisory"][0]["id"] == 9 and cl["pass"]


def test_judge_schema_rejects_missing_checks():
    with pytest.raises(SchemaError):
        validate_judge({"checks": {"linked": {"pass": True}}})


# ---------- merge with the Judge ----------
def test_merge_code_wins_on_count_and_mix_and_shows_disagreement(jd):
    code = run("good_output.json", jd)
    judge = validate_judge(load_fixture("judge_fail.json"))
    cl = merge(code, judge)
    by = {c["key"]: c for c in cl["checks"]}
    assert not cl["pass"] and cl["score"] == 5
    assert by["linked"]["pass"] is False and by["linked"]["disagree"] is True     # code pass, judge fail -> shown
    assert by["mix"]["pass"] is True and by["mix"]["advisory"]                      # code wins; judge note is advisory
    assert by["count"]["judge"] is None


def test_merge_without_judge_uses_code_only(jd):
    cl = merge(run("good_output.json", jd), None)
    assert cl["pass"] and cl["score"] == 6 and cl["judge_available"] is False


def test_failure_report_lists_exact_failures(jd):
    cl = merge(run("bad_link.json", jd), validate_judge(load_fixture("judge_fail.json")))
    rep = failure_report(cl)
    assert "FAILED: All linked to the JD" in rep and "[code] Q1" in rep and "[judge] Q4" in rep


def test_per_question_issues(jd):
    kit = validate_generator(load_fixture("bad_duplicates.json"))
    cl = merge(code_checks(kit, jd), None)
    per = per_question_issues(kit["questions"], cl)
    assert per[5] and per[10] and not per[1]
    assert per[10][0]["ids"] == [5, 10]                             # the pair, so the card can say "similar to Q5"


# ---------- what the automatic fix targets ----------
@pytest.mark.parametrize("name,targets,set_level", [
    ("good_output.json", [], []),
    ("bad_link.json", [1, 2], []),
    ("bad_duplicates.json", [10], []),                              # only the LATER question of the pair
    ("bad_banned.json", [3, 6, 8], []),
    ("bad_generic_notes.json", [1, 2, 3], []),
    ("bad_mix.json", [7], []),                                      # unlabelled Q7; the short mix is fixed by retyping
    ("bad_count_9.json", [], ["count", "mix"]),
])
def test_fix_targets_and_set_level_failures(jd, name, targets, set_level):
    kit = validate_generator(load_fixture(name))
    cl = merge(code_checks(kit, jd), None)
    assert sorted(fix_targets(kit["questions"], cl)) == targets
    assert set_level_failures(cl) == set_level


def test_fix_targets_carry_the_exact_problem(jd):
    kit = validate_generator(load_fixture("bad_duplicates.json"))
    problems = fix_targets(kit["questions"], merge(code_checks(kit, jd), None))
    assert problems[10][0].startswith("No dups (code): Too similar to Q5.")
    kit = validate_generator(load_fixture("bad_banned.json"))
    cl = merge(code_checks(kit, jd), None)
    assert "Personal topic (marriage / family)" in fix_targets(kit["questions"], cl)[3][0]
    assert flagged_count(kit["questions"], cl) == 3


def test_short_mix_is_fixed_by_retyping_single_questions(jd):
    kit = validate_generator(load_fixture("bad_mix.json"))          # 7 role-skill, 2 behavioural, 0 situational, 1 unlabelled
    plan = fix_plan(kit["questions"], merge(code_checks(kit, jd), None))
    assert {q: p["type"] for q, p in plan.items()} == {7: "behavioural", 9: "situational", 10: "situational"}
    assert "Type 'Misc'" in plan[7]["problems"][0] and "must be a behavioural question" in plan[7]["problems"][-1]


def test_mix_fixes_prefers_questions_that_are_already_flagged():
    qs = [{"id": i, "type": "role_skill"} for i in range(1, 6)] + [{"id": i, "type": "behavioural"} for i in range(6, 11)]
    assert mix_fixes(qs) == {10: "situational", 5: "situational"}          # last of each over-represented type
    assert mix_fixes(qs, prefer={2, 7}) == {7: "situational", 2: "situational"}
    assert mix_fixes([{"id": 1, "type": "role_skill"}] * 3) == {}           # too few questions: needs a whole repair


def test_advisories_are_never_fix_targets(jd, good_raw):
    kit = validate_generator(good_raw)
    judge = load_fixture("judge_pass.json")
    judge["checks"]["specific_notes"]["issues"] = [{"id": 2, "reason": "could name a metric"}]
    cl = merge(code_checks(kit, jd), validate_judge(judge))
    assert cl["pass"] and fix_targets(kit["questions"], cl) == {} and flagged_count(kit["questions"], cl) == 0


def test_unclear_phrases_checked_against_jd(jd, good_raw):
    good_raw["unclear_requirements"].append({"phrase": "blockchain expertise", "why_unclear": "x", "question_to_hiring_manager": "y"})
    out = unclear_in_jd(validate_generator(good_raw), jd)
    assert [u["in_jd"] for u in out] == [True, False]
