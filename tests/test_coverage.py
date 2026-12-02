"""Coverage map: verification against the JD, keyword priority, question->requirement mapping and % maths."""
import pytest

from conftest import FakeClient, load_fixture
from coverage import compute_coverage, map_questions, priority_for, verify_requirements
from interview_agent import Pipeline
from schemas import validate_generator

PRIORITY_JD = """Backend Engineer

Requirements
- Must have 3+ years of Python experience
- Experience with REST APIs is required
- Strong SQL skills

Preferred qualifications
- Experience with Kubernetes
- AWS certification is a plus

Responsibilities
- Build and maintain services
- Mentor junior engineers; Go knowledge required, Rust preferred
"""


@pytest.mark.parametrize("phrase,expected", [
    ("3+ years of Python experience", "must_have"),          # "Must" on the line
    ("Experience with REST APIs", "must_have"),              # "required" on the line
    ("Strong SQL skills", "unclear"),                        # heading "Requirements" is not a must-word: don't guess
    ("Experience with Kubernetes", "nice_to_have"),          # inherits heading "Preferred qualifications"
    ("AWS certification", "nice_to_have"),                   # "a plus"
    ("Build and maintain services", "unclear"),              # no priority words anywhere
    ("Mentor junior engineers", "unclear"),                  # line has BOTH required and preferred
])
def test_priority_from_jd_words(phrase, expected):
    assert priority_for(phrase, PRIORITY_JD) == expected


def test_verify_drops_invented_and_duplicate_requirements(jd):
    raw = load_fixture("requirements_data_analyst.json")["requirements"]
    kept, rejected = verify_requirements(raw, jd)
    assert [r["text"] for r in kept][:2] == ["window functions", "Power BI dashboards that track weekly sales"]
    assert len(kept) == 5                                    # R6 invented (rejected), R7 duplicate of R1 (dropped)
    assert [r["id"] for r in kept] == ["R1", "R2", "R3", "R4", "R5"]
    assert rejected[0]["text"] == "Kubernetes cluster administration"
    assert all(r["priority"] == "unclear" for r in kept)    # model said must_have for R6, but code decides


def test_mapping_and_coverage_maths(jd):
    kit = validate_generator(load_fixture("good_output.json"))
    kept, _ = verify_requirements(load_fixture("requirements_data_analyst.json")["requirements"], jd)
    qmap = map_questions(kit["questions"], kept)
    assert qmap[1] == ["R1"]                                 # "window functions" exact
    assert qmap[2] == ["R2"]
    assert qmap[3] == ["R3"]
    cov = compute_coverage(kit["questions"], kept)
    assert cov["covered"] == ["R1", "R2", "R3"] and cov["missed"] == ["R4", "R5"]
    assert cov["percent"] == 60 and cov["total"] == 5
    assert cov["covered_by"]["R1"] == [1]


def test_fuzzy_mapping_reordered_words():
    reqs = [{"id": "R1", "text": "Build and maintain Power BI dashboards", "priority": "unclear"}]
    qs = [{"id": 1, "jd_reference": "maintain dashboards in Power BI"}, {"id": 2, "jd_reference": "Excel pivot tables"}]
    assert map_questions(qs, reqs) == {1: ["R1"], 2: []}


def test_must_have_missed_warning():
    reqs = [{"id": "R1", "text": "Python", "priority": "must_have"}, {"id": "R2", "text": "SQL", "priority": "nice_to_have"}]
    cov = compute_coverage([{"id": 1, "jd_reference": "SQL"}], reqs)
    assert cov["must_have_missed"] == ["R1"] and "R1" in cov["warning"] and cov["percent"] == 50


def test_zero_requirements_gives_no_percent():
    assert compute_coverage([{"id": 1, "jd_reference": "x"}], [])["percent"] is None


def test_pipeline_returns_coverage_without_changing_score(settings, jd, good_raw):
    judge = load_fixture("judge_pass.json")
    client = FakeClient([good_raw, judge], extract_reply=load_fixture("requirements_data_analyst.json"))
    res = Pipeline(settings, client).run(jd, "final")
    assert res["checklist"]["pass"] and res["checklist"]["total"] == 6      # still 6 checks, coverage not scored
    assert res["coverage"]["percent"] == 60 and res["coverage"]["available"]
    assert res["questions"][0]["requirement_ids"] == ["R1"]
    assert res["requirements_rejected"][0]["text"] == "Kubernetes cluster administration"
    assert len(client.extract_calls) == 1
    assert res["tokens"]["total"] > 0


def test_extractor_failure_is_graceful(settings, jd, good_raw):
    client = FakeClient([good_raw, load_fixture("judge_pass.json")], extract_reply="not json at all")
    res = Pipeline(settings, client).run(jd, "final")
    assert res["checklist"]["pass"]                                         # questions still delivered
    assert res["coverage"]["available"] is False and "unavailable" in res["coverage"]["error"].lower()
