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


class FakeClient:
    """Mimics client.responses.create. Replies are dicts (sent as JSON), strings (sent raw) or exceptions (raised)."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.replies:
            raise AssertionError("FakeClient ran out of replies")
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        text = r if isinstance(r, str) else json.dumps(r)
        return SimpleNamespace(output_text=text, status="completed", incomplete_details=None)
