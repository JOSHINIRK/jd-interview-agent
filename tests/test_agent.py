"""Tests for the agent loop with a fake OpenAI client."""
import copy

import pytest

from checklist import evaluate
from conftest import FakeClient
from interview_agent import AgentError, InterviewAgent


def agent_with(replies):
    client = FakeClient(replies)
    return InterviewAgent(client=client, model="fake-model"), client


def test_passing_draft_needs_one_call(good_kit, jd):
    agent, client = agent_with([good_kit])
    res = agent.run(jd, "v3")
    assert res["evaluation"]["pass"]
    assert len(client.calls) == 1 and len(res["steps"]) == 1
    assert res["ai_review"] is None


def test_revision_rewrites_only_failing_question(good_kit, jd):
    draft = copy.deepcopy(good_kit)
    draft["questions"][3]["good_answer"] = "Knows Excel well."
    fixed = good_kit["questions"][3]
    patch = {"replacements": [{"number": 4, **fixed},
                              {"number": 1, **fixed}],     # not asked for: must be ignored
             "unclear_requirements": [{"text": "ignored", "issue": "x", "ask": "y"}]}
    agent, client = agent_with([draft, patch])
    events = []
    res = agent.run(jd, "v3", on_event=events.append)

    assert res["evaluation"]["pass"]
    assert client.calls[1]["format"] == "Patch"
    assert "Rewrite ONLY these question numbers" in client.calls[1]["input"] and "Q4" in client.calls[1]["input"]
    # Every question except Q4 is exactly the draft's, and the unrequested Q1 replacement was ignored.
    for i, q in enumerate(res["kit"]["questions"]):
        assert q == (fixed if i == 3 else draft["questions"][i])
    assert res["kit"]["unclear_requirements"] == []   # list was fine, so the patch's list is ignored
    assert res["steps"][1]["rewrote"] == [4]
    assert [e["key"] for e in events if e["event"] == "done"] == ["draft", "rev1"]


def test_revision_fixes_unclear_list(good_kit, jd):
    draft = copy.deepcopy(good_kit)
    draft["unclear_requirements"] = [{"text": "not in the JD at all xyz", "issue": "a", "ask": "b"}]
    good_list = [{"text": "basic statistics", "issue": "Which methods?", "ask": "Ask which."}]
    agent, client = agent_with([draft, {"replacements": [], "unclear_requirements": good_list}])
    res = agent.run(jd, "v3")
    assert res["evaluation"]["pass"]
    assert res["kit"]["unclear_requirements"] == good_list
    assert "fix the unclear requirements list" in client.calls[1]["input"]


def test_stops_after_review_rounds(good_kit, jd):
    draft = copy.deepcopy(good_kit)
    draft["questions"][0]["linked_to"] = "Kubernetes"
    still_bad = {"replacements": [{"number": 1, **draft["questions"][0]}], "unclear_requirements": []}
    agent, client = agent_with([draft, still_bad, still_bad])
    res = agent.run(jd, "v3")
    assert not res["evaluation"]["pass"] and len(client.calls) == 3 and len(res["steps"]) == 3


def test_v1_has_no_revision(good_kit, jd):
    draft = copy.deepcopy(good_kit)
    draft["questions"].pop()
    agent, client = agent_with([draft])
    res = agent.run(jd, "v1")
    assert not res["evaluation"]["pass"] and len(client.calls) == 1


def test_extra_questions_trimmed_without_model_call(good_kit, jd):
    draft = copy.deepcopy(good_kit)
    draft["questions"].append({**draft["questions"][0], "question": "What is your date of birth?"})
    agent, client = agent_with([draft])
    res = agent.run(jd, "v3")
    assert res["evaluation"]["pass"] and len(res["kit"]["questions"]) == 10
    assert len(client.calls) == 1


def test_ai_review_is_advisory(good_kit, jd):
    review = {"questions": [{"number": 2, "tests_linked_requirement": False, "comment": "Too general."},
                            {"number": 99, "tests_linked_requirement": False, "comment": "out of range"}],
              "duplicates": [{"first": 3, "second": 4, "comment": "Same idea."}]}
    agent, client = agent_with([good_kit, review])
    res = agent.run(jd, "v3", ai_review=True)
    assert res["evaluation"]["pass"]                      # verdict unchanged
    assert [w["number"] for w in res["ai_review"]["weak"]] == [2]
    assert res["ai_review"]["duplicates"][0]["first"] == 3 and not res["ai_review"]["ok"]


def test_ai_review_failure_keeps_questions(good_kit, jd):
    agent, client = agent_with([good_kit, None])
    res = agent.run(jd, "v3", ai_review=True)
    assert res["evaluation"]["pass"] and "error" in res["ai_review"]


def test_refusal_raises_agent_error(jd):
    agent, _ = agent_with([None])
    with pytest.raises(AgentError):
        agent.run(jd, "v3")


def test_unknown_version(jd):
    agent, _ = agent_with([])
    with pytest.raises(AgentError):
        agent.run(jd, "v9")


def test_vague_sample_expects_flags(good_kit, jd):
    agent, client = agent_with([good_kit, {"replacements": [], "unclear_requirements": [
        {"text": "Power BI", "issue": "a", "ask": "b"}, {"text": "basic statistics", "issue": "a", "ask": "b"}]}])
    res = agent.run(jd, "v3", expect_unclear=True)
    assert res["evaluation"]["pass"] and len(client.calls) == 2
    assert evaluate(res["kit"], jd, True)["pass"]
