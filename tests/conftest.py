"""Shared test fixtures. No test calls OpenAI: the agent gets a fake client."""
import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from samples import get_jd  # noqa: E402

DA_JD = get_jd("jd6")["text"]

GOOD_QUESTIONS = [
    ("Role skill", "How would you write a SQL query that uses window functions to rank customers by monthly revenue?",
     "window functions",
     "A strong answer explains PARTITION BY and ORDER BY, compares ROW_NUMBER with RANK, and checks results against the PostgreSQL data warehouse totals. Red flag: cannot explain how window functions differ from aggregations."),
    ("Role skill", "Explain how you would build a Power BI dashboard that tracks weekly sales and customer retention KPIs.",
     "Power BI dashboards that track weekly sales",
     "A strong answer covers the data model, DAX measures for weekly sales and retention, refresh schedules and how stakeholders read the dashboard. Red flag: talks only about chart colours."),
    ("Role skill", "How would you clean and validate a raw sales extract using Python pandas before analysis?",
     "Clean, validate and transform raw data",
     "A strong answer names pandas steps such as dropping duplicates, fixing data types and handling missing values, then validating totals against the source data. Red flag: skips validation entirely."),
    ("Role skill", "Explain how you would use pivot tables and XLOOKUP in Excel to reconcile two revenue reports.",
     "pivot tables, VLOOKUP/XLOOKUP and charts",
     "A strong answer describes matching keys with XLOOKUP, summarising revenue with pivot tables and flagging mismatches with clear charts for review. Red flag: reconciles numbers by hand."),
    ("Behavioural", "Tell me about a time you presented findings to business stakeholders who disagreed with your numbers.",
     "Present findings and recommendations to business stakeholders",
     "A strong answer explains how they walked stakeholders through the data, showed the query logic and agreed on recommendations in the weekly review meeting. Red flag: dismisses stakeholder concerns."),
    ("Behavioural", "Tell me about a time you found errors in source data and worked with the data engineering team to fix them.",
     "fix errors in the source data with the data engineering team",
     "A strong answer describes the data quality checks that caught the error, how they raised it with the data engineering team and how the fix was verified. Red flag: silently patches numbers."),
    ("Behavioural", "Tell me about a time you explained a sales trend to a non-technical audience.",
     "explaining data to non-technical stakeholders",
     "A strong answer shows plain language, one clear chart and the reasons behind changes in the sales numbers, with a decision that followed. Red flag: relies on jargon."),
    ("Behavioural", "Tell me about a time you documented queries and dashboard logic so other analysts could reuse them.",
     "Document data definitions, queries and dashboard logic",
     "A strong answer names the data definitions, query comments and dashboard logic notes they wrote, and how other analysts reused them. Red flag: keeps logic only in their head."),
    ("Situational", "Imagine weekly revenue on your dashboard suddenly drops 20%. What would you do?",
     "Analyse sales trends and customer behaviour",
     "A strong answer checks data quality first, then analyses sales trends by region and customer segment, and explains the reasons behind changes to stakeholders. Red flag: reports the drop without checking the data."),
    ("Situational", "Imagine a stakeholder asks for a new report with vague requirements. What would you do?",
     "Gather reporting requirements from business stakeholders",
     "A strong answer gathers reporting requirements through questions, writes clear dashboard specifications and confirms them with business stakeholders before building. Red flag: starts building without agreement."),
]


def make_kit(questions=GOOD_QUESTIONS, unclear=None, title="Data Analyst"):
    return {
        "role_title": title,
        "questions": [{"category": c, "question": q, "linked_to": l, "good_answer": g} for c, q, l, g in questions],
        "unclear_requirements": unclear or [],
    }


@pytest.fixture
def jd():
    return DA_JD


@pytest.fixture
def good_kit():
    return copy.deepcopy(make_kit())


class FakeClient:
    """Mimics client.responses.parse: returns queued replies (dicts) in order and records each call."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, model, instructions, input, text_format):
        self.calls.append({"instructions": instructions, "input": input, "format": text_format.__name__})
        reply = self.replies.pop(0)
        return SimpleNamespace(output_parsed=None if reply is None else text_format(**reply))
