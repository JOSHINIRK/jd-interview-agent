"""Sample JDs live in /samples/*.txt (listed in samples/manifest.json) so you can paste real public JDs into them.

Lines starting with '#!' are notes for you and are stripped before the text is used.
"""
import json
import re

from config import ROOT

SAMPLES_DIR = ROOT / "samples"
NOTE_LINE = re.compile(r"^#!.*$\n?", re.M)


def manifest() -> list[dict]:
    return json.loads((SAMPLES_DIR / "manifest.json").read_text(encoding="utf-8"))


def clean(text: str) -> str:
    return NOTE_LINE.sub("", text).strip()


def load(sample_id: str) -> str | None:
    """The cleaned text of a sample, or None if the id is unknown (ids come from the manifest only, so no path tricks)."""
    entry = next((m for m in manifest() if m["id"] == sample_id), None)
    if not entry:
        return None
    return clean((SAMPLES_DIR / entry["file"]).read_text(encoding="utf-8"))
