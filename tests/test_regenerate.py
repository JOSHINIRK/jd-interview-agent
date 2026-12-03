"""Regenerate one / unlocked questions: replacement parsing, mix validation, re-checking, regressions, routes."""
import copy

import pytest

import app as app_module
from checklist import mix_after_change, regressions
from conftest import FakeClient, load_fixture
from interview_agent import InputError, Pipeline
from schemas import SchemaError, validate_generator, validate_replacements

JUDGE_OK = load_fixture("judge_pass.json")
NEW_Q4 = {"id": 4, "type": "role_skill",
          "question": "How would you run data quality checks on a new revenue extract before it reaches a dashboard?",
          "jd_reference": "Run data quality checks",
          "skill_tested": "data quality checks",
          "good_answer": ["Names concrete checks: row counts, null rates and totals reconciled to the source system",
                          "Explains how errors are raised and fixed with the data engineering team"]}


def current(good_raw):
    """The questions as the browser holds them (after a run): with UI flags."""
    qs = copy.deepcopy(good_raw["questions"])
    qs[0]["locked"] = True
    return qs


# ---------- pure helpers ----------
def test_mix_after_change_detects_a_broken_mix(good_raw):
    qs = validate_generator(good_raw)["questions"]                 # 4 role, 4 behavioural, 2 situational
    assert mix_after_change(qs, {5: "role_skill"})["ok"]            # behavioural 4 -> 3: still fine
    bad = mix_after_change(qs, {9: "role_skill"})                   # situational 2 -> 1
    assert not bad["ok"] and bad["short"] == {"situational": 1}
    assert mix_after_change(qs, {9: "situational"})["ok"]           # "keep same" never breaks it


def test_regressions_only_lists_checks_that_got_worse():
    cl = {"checks": [{"key": "count", "pass": True}, {"key": "appropriate", "pass": False}, {"key": "mix", "pass": False}]}
    assert regressions({"count": True, "appropriate": True, "mix": False}, cl) == ["appropriate"]
    assert regressions(None, cl) == []


@pytest.mark.parametrize("reply", [
    {"questions": [NEW_Q4]}, {"question": NEW_Q4}, NEW_Q4, {"questions": [{**NEW_Q4, "id": None}]},
])
def test_validate_replacements_accepts_shapes(reply):
    out = validate_replacements(reply, [4])
    assert out[4]["question"].startswith("How would you run data quality checks")


def test_validate_replacements_requires_every_target():
    with pytest.raises(SchemaError):
        validate_replacements({"questions": [NEW_Q4]}, [4, 7])
    with pytest.raises(SchemaError):
        validate_replacements({"nope": 1}, [4])


# ---------- pipeline ----------
def test_regenerate_replaces_only_the_target(settings, jd, good_raw):
    client = FakeClient([{"questions": [NEW_Q4]}, JUDGE_OK],
                        extract_reply=load_fixture("requirements_data_analyst.json"))
    qs = current(good_raw)
    res = Pipeline(settings, client).regenerate(jd, "final", qs, [4], reason="too generic",
                                                previous_passed={c: True for c in ("count", "linked", "no_duplicates", "mix", "specific_notes", "appropriate")})
    assert [q["question"] for q in res["questions"]][:3] == [q["question"] for q in good_raw["questions"][:3]]
    assert res["questions"][3]["question"] == NEW_Q4["question"] and res["questions"][3]["regenerated"]
    assert res["questions"][0]["locked"] is True                    # UI flag kept
    assert res["checklist"]["pass"] and res["regressions"] == []
    assert res["coverage"]["available"] and "R4" in res["coverage"]["covered"]   # now covers "Run data quality checks"
    sent = client.calls[0]["input"]
    assert "<replace>\nid 4: type role_skill" in sent and "<user_feedback>\ntoo generic" in sent
    assert "<missed_requirements>" in sent and "Run data quality checks" in sent
    assert "REPLACE MODE" in client.calls[0]["instructions"]
    assert len(client.calls) == 2                                   # generator + judge on the full set


def test_regenerate_sends_the_problems_and_resets_approval(settings, jd, good_raw):
    qs = current(good_raw)
    qs[3]["issues"] = [{"check": "linked", "label": "Linked", "source": "code", "advisory": False,
                        "reason": "Linked to \"basic statistics\", which this output itself flagged as unclear"},
                       {"check": "mix", "label": "Mix", "source": "judge (advisory)", "advisory": True, "reason": "type?"}]
    qs[3]["approved"] = True
    qs[4]["approved"] = True
    unclear = [{"phrase": "basic statistics", "why_unclear": "Which methods?", "question_to_hiring_manager": "Which?"}]
    client = FakeClient([{"questions": [NEW_Q4]}, JUDGE_OK])
    res = Pipeline(settings, client).regenerate(jd, "final", qs, [4], unclear=unclear)
    sent = client.calls[0]["input"]
    assert "<problems_to_fix>\nid 4:\n- Linked (code): Linked to \"basic statistics\"" in sent
    assert "type?" not in sent                                      # advisories are not problems
    assert "<unclear_requirements>\n- basic statistics" in sent
    assert "approved" not in res["questions"][3]                    # a new question needs its own review
    assert res["questions"][4]["approved"] is True                  # other approvals are kept


def test_regenerate_regression_is_marked_not_hidden(settings, jd, good_raw):
    bad = {**NEW_Q4, "question": "Are you married, and how would you run data quality checks?"}
    client = FakeClient([{"questions": [bad]}, JUDGE_OK])
    res = Pipeline(settings, client).regenerate(jd, "final", current(good_raw), [4],
                                                previous_passed={"appropriate": True, "count": True})
    assert not res["checklist"]["pass"] and res["regressions"] == ["appropriate"]
    assert any("passed before" in w for w in res["warnings"])
    assert any(i["check"] == "appropriate" for i in res["questions"][3]["issues"])


def test_regenerate_type_change_warns_when_mix_breaks(settings, jd, good_raw):
    sit_to_role = {**NEW_Q4, "id": 9}
    client = FakeClient([{"questions": [sit_to_role]}, JUDGE_OK])
    res = Pipeline(settings, client).regenerate(jd, "final", current(good_raw), [9], types={9: "role_skill"})
    assert any("breaks the 3/3/2 mix" in w for w in res["warnings"])
    assert not res["checklist"]["pass"]                             # mix really fails, and it is shown


def test_regenerate_bad_target(settings, jd, good_raw):
    with pytest.raises(InputError):
        Pipeline(settings, FakeClient([])).regenerate(jd, "final", current(good_raw), [42])


def test_regenerate_unlocked_targets_only_unlocked(settings, jd, good_raw):
    qs = current(good_raw)
    replies = {"questions": [{**good_raw["questions"][i - 1], "id": i, "question": f"New question {i} about SQL window functions and dashboards?"}
                             for i in range(2, 11)]}
    client = FakeClient([replies, JUDGE_OK])
    res = Pipeline(settings, client).regenerate(jd, "final", qs, list(range(2, 11)))
    assert res["questions"][0]["question"] == qs[0]["question"] and "regenerated" not in res["questions"][0]
    assert all(q.get("regenerated") for q in res["questions"][1:])


# ---------- routes ----------
@pytest.fixture
def client(monkeypatch, settings):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(app_module, "limiter", app_module.RateLimiter(100))
    return app_module.app.test_client()


def test_route_regenerate_question(client, monkeypatch, settings, jd, good_raw):
    monkeypatch.setattr(app_module, "_pipeline", Pipeline(settings, FakeClient([{"questions": [NEW_Q4]}, JUDGE_OK])))
    r = client.post("/api/regenerate-question", json={"jd": jd, "promptVersion": "final", "questions": current(good_raw),
                                                       "targetId": 4, "type": "keep"})
    assert r.status_code == 200 and r.get_json()["regenerated"] == [4]


def test_route_errors_are_clean(client, jd, good_raw):
    assert client.post("/api/regenerate-question", json={"jd": jd, "questions": current(good_raw), "targetId": "x"}).status_code == 400
    assert client.post("/api/regenerate-question", json={"jd": "short", "questions": current(good_raw), "targetId": 1}).get_json()["code"] == "TOO_SHORT"
    r = client.post("/api/regenerate-unlocked", json={"jd": jd, "questions": current(good_raw), "lockedIds": list(range(1, 11))})
    assert r.status_code == 400 and r.get_json()["code"] == "ALL_LOCKED"
