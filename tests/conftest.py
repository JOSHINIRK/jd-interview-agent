"""Shared test fixtures. No test calls OpenAI: the pipeline gets a fake client that replays canned replies."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))

import config  # noqa: E402


def load_fixture(name: str):
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return json.loads(text) if name.endswith(".json") else text


@pytest.fixture
def jd():
    return load_fixture("jd_data_analyst.txt")


@pytest.fixture
def good_raw():
    return copy.deepcopy(load_fixture("good_output.json"))


@pytest.fixture
def settings():
    return config.Settings(model="fake-model", judge_model="fake-judge", temperature=None, max_output_tokens=1000,
                           timeout_s=5, rate_limit_per_min=100, min_jd_chars=150, max_jd_chars=15000, port=0)


EXTRACTOR_MARK = "You extract the requirements"


class FakeClient:
    """Mimics client.responses.create. Replies are dicts (sent as JSON), strings (sent raw) or exceptions (raised).

    The JD analysis (requirement extractor) calls are answered from `extract_reply` and recorded in `extract_calls`,
    keeping the main reply queue (Generator, Judge, fixes) deterministic.
    """

    def __init__(self, replies, extract_reply=None):
        self.replies = list(replies)
        self.calls = []
        self.extract_calls = []
        # Default JD analysis: the data-analyst requirements (5 clear ones verify in jd_data_analyst.txt: enough to
        # write questions). Pass extract_reply to test a vague JD, a non-JD or a failing analysis.
        self.extract_reply = load_fixture("requirements_data_analyst.json") if extract_reply is None else extract_reply
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        if kwargs.get("instructions", "").startswith(EXTRACTOR_MARK):
            self.extract_calls.append(kwargs)
            r = self.extract_reply
            if isinstance(r, Exception):
                raise r
            return SimpleNamespace(output_text=r if isinstance(r, str) else json.dumps(r), status="completed",
                                   incomplete_details=None, usage=SimpleNamespace(input_tokens=10, output_tokens=5))
        self.calls.append(kwargs)
        if not self.replies:
            raise AssertionError("FakeClient ran out of replies")
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        text = r if isinstance(r, str) else json.dumps(r)
        return SimpleNamespace(output_text=text, status="completed", incomplete_details=None,
                               usage=SimpleNamespace(input_tokens=100, output_tokens=50))
