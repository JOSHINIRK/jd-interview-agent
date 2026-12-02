"""Consistency test: summary maths (pass rates, weakest check, repair rate, coverage, stability) and the route."""
import json

import pytest

import app as app_module
from conftest import FakeClient, load_fixture
from consistency import record_from_error, repeats_between, run_consistency, stability, summarise
from interview_agent import InputError, Pipeline

KEYS = ["count", "linked", "no_duplicates", "mix", "specific_notes", "appropriate"]


def rec(run, fails=(), repaired=False, coverage=50, seconds=10.0, questions=None, first=None, reason="too short"):
    checks = {k: k not in fails for k in KEYS}
    return {"run": run, "ok": True, "error": None, "pass": not fails, "score": 6 - len(fails), "total": 6,
            "checks": checks, "reasons": {k: reason for k in fails}, "attempts": 2 if repaired else 1,
            "repaired": repaired, "first_try_pass": (not fails and not repaired) if first is None else first,
            "coverage": coverage, "mix": {}, "seconds": seconds, "tokens": 1000, "questions": questions or []}


def test_pass_rates_and_weakest_check():
    records = [rec(1), rec(2, fails=["specific_notes"], reason="Generic"), rec(3, fails=["specific_notes", "linked"], reason="Generic"),
               rec(4, repaired=True), rec(5)]
    s = summarise(records)
    assert s["pass_rate"] == {"passed": 3, "total": 5, "percent": 60}
    by = {c["key"]: c for c in s["per_check"]}
    assert (by["specific_notes"]["passed"], by["specific_notes"]["completed"]) == (3, 5)
    assert by["linked"]["percent"] == 80 and by["count"]["percent"] == 100
    assert s["weakest"]["key"] == "specific_notes" and s["weakest"]["fails"] == 2
    assert s["weakest"]["most_common_reason"] == "Generic"
    assert s["repair_rate"] == {"repaired": 1, "total": 5, "percent": 20}
    assert s["first_try_pass_rate"]["passed"] == 2


def test_errors_count_as_not_passed_but_not_in_check_rates():
    s = summarise([rec(1), record_from_error(2, "timeout", 60)])
    assert s["pass_rate"] == {"passed": 1, "total": 2, "percent": 50}
    assert s["completed"] == 1 and s["errors"] == 1
    assert all(c["completed"] == 1 for c in s["per_check"])
    assert s["avg_seconds"] == 10.0                                  # the error's 60 s is not averaged in


def test_coverage_avg_min_max_skips_missing():
    s = summarise([rec(1, coverage=40), rec(2, coverage=80), rec(3, coverage=None)])
    assert s["coverage"] == {"avg": 60, "min": 40, "max": 80, "runs": 2}


def test_no_failures_means_no_weakest_check():
    assert summarise([rec(1), rec(2)])["weakest"] is None


def test_stability_counts_repeated_questions():
    a = ["How would you build a Power BI dashboard for weekly sales?", "Tell me about cleaning data in pandas.", "Unique question about SQL joins"]
    b = ["How would you build a Power BI dashboard for weekly sales?", "Tell me about cleaning data in pandas quickly.", "Totally different Excel topic"]
    assert repeats_between(a, b) == 2
    st = stability([a, b, []])                                      # empty set (errored run) ignored
    assert st["avg_repeats"] == 2.0 and len(st["pairs"]) == 1 and st["out_of"] == 3
    assert stability([a]) is None                                   # need at least 2 runs


def test_stability_averages_over_all_pairs():
    q = ["Same question about SQL window functions ranking customers"]
    other = ["Completely unrelated question about stakeholder meetings"]
    st = stability([q, q, other])                                   # pairs: (1,2)=1, (1,3)=0, (2,3)=0
    assert st["avg_repeats"] == round(1 / 3, 1)


# ---------- runner + route ----------
def test_runner_records_each_run(settings, jd, good_raw):
    judge = load_fixture("judge_pass.json")
    bad = load_fixture("bad_mix.json")
    client = FakeClient([good_raw, judge, bad, judge, good_raw, judge],
                        extract_reply=load_fixture("requirements_data_analyst.json"))
    events = []
    out = run_consistency(Pipeline(settings, client), jd, "final", 2, on_event=events.append)
    s = out["summary"]
    assert s["runs"] == 2 and s["pass_rate"]["passed"] == 2       # run 2 fails mix, repair fixes it
    assert s["repair_rate"]["repaired"] == 1 and s["stability"]["avg_repeats"] == 10.0
    assert s["coverage"]["avg"] == 60
    assert [e["type"] for e in events if e["type"] != "progress"] == ["run_start", "run_done", "run_start", "run_done"]


def test_runner_stops_on_input_error(settings, jd):
    client = FakeClient([load_fixture("not_a_jd.json")])
    with pytest.raises(InputError):
        run_consistency(Pipeline(settings, client), jd, "final", 3)


@pytest.fixture
def client(monkeypatch, settings, good_raw):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(app_module, "limiter", app_module.RateLimiter(100))
    judge = load_fixture("judge_pass.json")
    monkeypatch.setattr(app_module, "_pipeline", Pipeline(settings, FakeClient([good_raw, judge] * 3)))
    return app_module.app.test_client()


def test_route_streams_runs_and_summary(client, jd):
    r = client.post("/api/consistency", json={"jd": jd, "promptVersion": "final", "runs": 3})
    lines = [json.loads(x) for x in r.get_data(as_text=True).splitlines() if x.strip()]
    assert [l["record"]["run"] for l in lines if l["type"] == "run_done"] == [1, 2, 3]
    final = lines[-1]
    assert final["type"] == "summary" and final["summary"]["pass_rate"]["percent"] == 100


@pytest.mark.parametrize("runs", [1, 11, "x"])
def test_route_validates_runs(client, jd, runs):
    r = client.post("/api/consistency", json={"jd": jd, "runs": runs})
    assert r.status_code == 400 and r.get_json()["code"] == "BAD_RUNS"


def test_route_rate_limit_charges_per_run(client, jd, monkeypatch):
    # Cost is capped at the per-minute limit, so a long test can still run: it just uses the whole minute's budget.
    monkeypatch.setattr(app_module, "limiter", app_module.RateLimiter(4))
    first = client.post("/api/consistency", json={"jd": jd, "runs": 3})
    first.get_data()
    assert first.status_code == 200
    assert client.post("/api/consistency", json={"jd": jd, "runs": 2}).status_code == 429   # 3 + 2 > 4
    assert client.post("/api/generate", json={"jd": jd}).status_code != 429                 # 3 + 1 = 4: allowed
