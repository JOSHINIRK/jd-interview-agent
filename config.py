"""All runtime settings, read from environment variables (.env). Nothing model-related is hard-coded elsewhere."""
import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _int(name, default):
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _float_or_none(name):
    """Temperature is optional: some models (e.g. reasoning models) reject it, so blank means 'do not send it'."""
    raw = os.getenv(name, "").strip()
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


@dataclass(frozen=True)
class Settings:
    model: str
    judge_model: str
    temperature: float | None
    max_output_tokens: int
    timeout_s: int
    rate_limit_per_min: int
    min_jd_chars: int
    max_jd_chars: int
    port: int
    max_fix_rounds: int = 3            # automatic fix rounds after attempt 1 (each one is re-checked)
    min_clear_requirements: int = 5    # fewer clear requirements than this: ask for clarification, don't guess

    @property
    def key_set(self) -> bool:
        return bool(os.getenv("OPENAI_API_KEY", "").strip())


def load_settings() -> Settings:
    model = os.getenv("OPENAI_MODEL", "").strip() or "gpt-5.4-mini"
    return Settings(
        model=model,
        judge_model=os.getenv("OPENAI_JUDGE_MODEL", "").strip() or model,
        temperature=_float_or_none("OPENAI_TEMPERATURE"),
        max_output_tokens=_int("OPENAI_MAX_OUTPUT_TOKENS", 8000),
        timeout_s=_int("AI_TIMEOUT_SECONDS", 60),
        rate_limit_per_min=_int("RATE_LIMIT_PER_MINUTE", 12),
        min_jd_chars=_int("MIN_JD_CHARS", 150),
        max_jd_chars=_int("MAX_JD_CHARS", 15000),
        port=_int("PORT", 5000),
        max_fix_rounds=max(0, _int("MAX_FIX_ROUNDS", 3)),
        min_clear_requirements=max(1, _int("MIN_CLEAR_REQUIREMENTS", 5)),
    )


# ---------- Prompt files ----------
PROMPTS_DIR = ROOT / "prompts"


def _registry():
    return json.loads((PROMPTS_DIR / "versions.json").read_text(encoding="utf-8"))


def read_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8").strip()


def prompt_versions() -> dict:
    """{key: {"label", "file", "selectable", ...}} for every generator version."""
    return _registry()["generator"]


def selectable_versions() -> list[str]:
    return [k for k, v in prompt_versions().items() if v.get("selectable")]


def default_version() -> str:
    return _registry().get("default", "final")


def generator_prompt(version: str) -> str:
    """The system prompt for a generator version, read fresh from disk so edits apply without a restart."""
    reg = _registry()
    cfg = reg["generator"][version]
    text = read_prompt(cfg["file"])
    if cfg.get("append_contract"):
        text += "\n\n" + read_prompt(reg["contract"])
    return text


def uses_analysis(version: str) -> bool:
    """Versions whose prompt expects the <jd_analysis> block (V1 stays the plain original, as a fair baseline)."""
    return bool(prompt_versions().get(version, {}).get("analysis"))


def judge_prompt() -> str:
    return read_prompt(_registry()["judge"])


def repair_prompt() -> str:
    return read_prompt(_registry()["repair"])


def requirements_prompt() -> str:
    return read_prompt(_registry()["requirements"])


def regenerate_prompt() -> str:
    return read_prompt(_registry()["regenerate"])
