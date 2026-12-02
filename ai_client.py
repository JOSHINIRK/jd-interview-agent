"""The only place that talks to OpenAI (the project's existing, approved provider).

json_call() asks for strict JSON, parses it, validates it against a schema in code, and retries ONCE if
parsing or validation fails. Model, temperature, max tokens and timeout all come from config.Settings.
"""
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

import openai

from config import Settings
from schemas import NotAJobDescription, SchemaError

log = logging.getLogger("jdia.ai")

# SDK timeouts reset on every received byte, so a stalled connection can exceed them (seen in testing: one call
# took 1,331 s with a 60 s timeout). Calls therefore run in a worker thread with a hard wall-clock deadline.
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="ai-call")


class AIError(Exception):
    """A clean, user-facing error. `status` is the HTTP status the API should return."""

    def __init__(self, message: str, status: int = 502, code: str = "AI_ERROR"):
        super().__init__(message)
        self.status = status
        self.code = code


def parse_json(text: str):
    """Parse a model reply as JSON. Tolerates a ```json fence, which some models add despite instructions."""
    t = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S | re.I)
    if fence:
        t = fence.group(1)
    if not t:
        raise SchemaError("empty reply")
    try:
        return json.loads(t)
    except json.JSONDecodeError as e:
        raise SchemaError(f"not valid JSON ({e.msg} at line {e.lineno})") from e


def add_tokens(a: dict, b: dict | None) -> dict:
    b = b or {}
    return {"input": a.get("input", 0) + b.get("input", 0), "output": a.get("output", 0) + b.get("output", 0)}


class AIClient:
    def __init__(self, settings: Settings, client=None):
        self.s = settings
        # max_retries=1: the SDK retries once on connection errors / 429 / 5xx; the timeout bounds each attempt.
        self.client = client or openai.OpenAI(timeout=settings.timeout_s, max_retries=1)
        self._send_temperature = settings.temperature is not None
        self._lock = threading.Lock()

    def _create(self, model: str, system: str, user: str) -> str:
        kwargs = dict(model=model, instructions=system, input=user,
                      text={"format": {"type": "json_object"}},   # JSON mode: the reply must be a JSON object
                      max_output_tokens=self.s.max_output_tokens, timeout=self.s.timeout_s)
        if self._send_temperature:
            kwargs["temperature"] = self.s.temperature
        try:
            resp = self._bounded(kwargs)
        except openai.BadRequestError as e:
            # Some models (reasoning models) reject 'temperature'. Drop it once and remember, rather than failing a demo.
            if self._send_temperature and "temperature" in str(e).lower():
                log.warning("Model %s rejected temperature; retrying without it.", model)
                with self._lock:
                    self._send_temperature = False
                kwargs.pop("temperature", None)
                resp = self._bounded(kwargs)
            else:
                raise
        if getattr(resp, "status", None) == "incomplete":
            reason = getattr(getattr(resp, "incomplete_details", None), "reason", "") or "unknown"
            raise SchemaError(f"reply was cut off ({reason}); raise OPENAI_MAX_OUTPUT_TOKENS if this repeats")
        usage = getattr(resp, "usage", None)
        tokens = {"input": int(getattr(usage, "input_tokens", 0) or 0), "output": int(getattr(usage, "output_tokens", 0) or 0)}
        return getattr(resp, "output_text", "") or "", tokens

    def _bounded(self, kwargs):
        """Run one SDK call with a hard deadline. A call that overruns is abandoned (its thread finishes on its own)."""
        fut = _EXECUTOR.submit(self.client.responses.create, **kwargs)
        try:
            return fut.result(timeout=self.s.timeout_s + 2)
        except FuturesTimeout:
            fut.cancel()
            raise AIError(f"The AI service took longer than {self.s.timeout_s} seconds. Try again in a moment.",
                          504, "TIMEOUT") from None

    def json_call(self, system: str, user: str, validate, *, model: str | None = None, label: str = "AI"):
        """Call the model and return validate(parsed_json). One retry on bad JSON/schema, then a clean AIError.

        NotAJobDescription is passed straight through (it is a valid answer, not a format failure).
        Returns (result, meta) where meta = {"parse_retries": 0|1, "tokens": {"input": n, "output": n}}.
        """
        model = model or self.s.model
        # JSON mode requires the word "json" in the INPUT message (not only the instructions), so a fixed
        # reply-format line is appended after the tagged data. It sits outside <jd>, so it is ours, not the user's.
        user = user + "\n\nReply with one JSON object only."
        last_err = None
        tokens = {"input": 0, "output": 0}
        for attempt in (1, 2):
            prompt = user if attempt == 1 else (
                user + "\n\nYour previous reply could not be used: " + str(last_err)
                + ". Reply again with ONLY one valid JSON object in the required shape. No markdown.")
            text, used = self._call_with_errors(model, system, prompt, label)
            tokens = add_tokens(tokens, used)
            try:
                return validate(parse_json(text)), {"parse_retries": attempt - 1, "tokens": tokens}
            except NotAJobDescription:
                raise
            except SchemaError as e:
                last_err = e
                log.warning("%s reply failed validation (attempt %d): %s", label, attempt, e)
        raise AIError(f"The {label} did not return valid JSON after a retry ({last_err}). Please try again.",
                      502, "BAD_AI_JSON")

    def _call_with_errors(self, model, system, user, label):
        """Translate SDK exceptions into short, safe messages (never echo secrets or stack traces)."""
        try:
            return self._create(model, system, user)
        except (SchemaError, AIError):
            raise
        except openai.APITimeoutError as e:
            raise AIError(f"The {label} took longer than {self.s.timeout_s} seconds. Try again, or shorten the JD.",
                          504, "TIMEOUT") from e
        except openai.AuthenticationError as e:
            raise AIError("The OpenAI API key was rejected. Check OPENAI_API_KEY in .env and restart the server.",
                          502, "AUTH") from e
        except openai.RateLimitError as e:
            raise AIError("OpenAI rate limit or quota reached. Wait a minute, or check your OpenAI billing.",
                          429, "PROVIDER_RATE_LIMIT") from e
        except openai.NotFoundError as e:
            raise AIError(f"Model '{model}' is not available to this API key. Set OPENAI_MODEL in .env.",
                          502, "MODEL_NOT_FOUND") from e
        except openai.APIConnectionError as e:
            raise AIError("Couldn't reach OpenAI. Check the internet connection or proxy.", 502, "CONNECTION") from e
        except openai.BadRequestError as e:
            log.error("OpenAI bad request: %s", e)
            raise AIError("OpenAI rejected the request (see the server log for details). Check the model settings in .env.",
                          502, "BAD_REQUEST") from e
        except openai.APIError as e:
            log.error("OpenAI API error: %s", e)
            raise AIError("OpenAI returned an error. Please try again in a moment.", 502, "PROVIDER_ERROR") from e
