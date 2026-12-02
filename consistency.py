"""Consistency test: run the SAME JD through the full pipeline several times and measure how reliable it is.

run_consistency() runs the pipeline N times, one at a time (to respect rate limits), and calls on_event as it goes.
summarise() is pure maths over the per-run records, so it is unit-tested without any AI calls.
"""
import threading
import time
from collections import Counter
from itertools import combinations

from ai_client import AIError
from checklist import CHECKS, jaccard

STABILITY_THRESHOLD = 0.6   # two questions "repeat" across runs if their Jaccard word similarity is above this
MIN_RUNS, MAX_RUNS, DEFAULT_RUNS = 2, 10, 5


def _first_reason(check: dict) -> str:
    for block in (check.get("code"), check.get("judge")):
        if block and not block.get("pass") and block.get("issues"):
            return block["issues"][0].get("reason", "")
    return (check.get("code") or {}).get("detail", "")


def record_from_result(run: int, res: dict) -> dict:
    """The per-run row: overall, each check, repair, coverage, mix, time, tokens, and question texts (for stability)."""
    cl = res["checklist"]
    cov = res.get("coverage") or {}
    return {
        "run": run, "ok": True, "error": None,
        "pass": cl["pass"], "score": cl["score"], "total": cl["total"],
        "checks": {c["key"]: c["pass"] for c in cl["checks"]},
        "reasons": {c["key"]: _first_reason(c) for c in cl["checks"] if not c["pass"]},
        "attempts": res["attempts"], "repaired": res["attempts"] > 1,
        "first_try_pass": res["history"][0]["pass"],
        "coverage": cov.get("percent") if cov.get("available") else None,
        "mix": res["mix"], "seconds": res["seconds"],
        "tokens": (res.get("tokens") or {}).get("total"),
        "questions": [q["question"] for q in res["questions"]],
    }


def record_from_error(run: int, message: str, seconds: float) -> dict:
    return {"run": run, "ok": False, "error": message, "pass": False, "score": 0, "total": len(CHECKS),
            "checks": {}, "reasons": {}, "attempts": 0, "repaired": False, "first_try_pass": False,
            "coverage": None, "mix": None, "seconds": round(seconds, 1), "tokens": None, "questions": []}


def repeats_between(a: list[str], b: list[str], threshold: float = STABILITY_THRESHOLD) -> int:
    """How many questions in run A have a near-identical question (Jaccard > threshold) in run B."""
    return sum(1 for qa in a if any(jaccard(qa, qb) > threshold for qb in b))


def stability(question_sets: list[list[str]]) -> dict | None:
    """Average number of questions that repeat between any two runs (both directions averaged)."""
    sets = [s for s in question_sets if s]
    if len(sets) < 2:
        return None
    pairs = []
    for (i, a), (j, b) in combinations(enumerate(sets), 2):
        pairs.append({"runs": [i + 1, j + 1], "repeats": (repeats_between(a, b) + repeats_between(b, a)) / 2})
    avg = sum(p["repeats"] for p in pairs) / len(pairs)
    return {"avg_repeats": round(avg, 1), "out_of": round(sum(len(s) for s in sets) / len(sets)), "pairs": pairs,
            "threshold": STABILITY_THRESHOLD}


def _pct(n: int, d: int) -> int | None:
    return round(100 * n / d) if d else None


def summarise(records: list[dict]) -> dict:
    """Summary over per-run records. Runs that errored count as NOT passed in the overall pass rate, and are left
    out of per-check rates, coverage, time and stability (they have no checklist)."""
    total = len(records)
    done = [r for r in records if r["ok"]]
    n = len(done)
    passed = sum(r["pass"] for r in done)

    per_check = []
    for c in CHECKS:
        ok = sum(1 for r in done if r["checks"].get(c["key"]))
        per_check.append({"key": c["key"], "label": c["label"], "short": c["short"], "passed": ok, "completed": n,
                          "percent": _pct(ok, n)})

    fail_counts = Counter(k for r in done for k, v in r["checks"].items() if not v)
    weakest = None
    if fail_counts:
        key, fails = sorted(fail_counts.items(), key=lambda kv: (-kv[1], [c["key"] for c in CHECKS].index(kv[0])))[0]
        reasons = Counter(r["reasons"].get(key, "") for r in done if not r["checks"].get(key, True))
        label = next(c["label"] for c in CHECKS if c["key"] == key)
        weakest = {"key": key, "label": label, "fails": fails, "completed": n,
                   "most_common_reason": reasons.most_common(1)[0][0] if reasons else "",
                   "examples": [r for r, _ in reasons.most_common(3)]}

    covs = [r["coverage"] for r in done if r["coverage"] is not None]
    secs = [r["seconds"] for r in done]
    toks = [r["tokens"] for r in done if r["tokens"]]
    repaired = sum(r["repaired"] for r in done)
    return {
        "runs": total, "completed": n, "errors": total - n,
        "pass_rate": {"passed": passed, "total": total, "percent": _pct(passed, total)},
        "first_try_pass_rate": {"passed": sum(r["first_try_pass"] for r in done), "total": n,
                                "percent": _pct(sum(r["first_try_pass"] for r in done), n)},
        "per_check": per_check,
        "weakest": weakest,
        "repair_rate": {"repaired": repaired, "total": n, "percent": _pct(repaired, n)},
        "coverage": {"avg": round(sum(covs) / len(covs)) if covs else None, "min": min(covs) if covs else None,
                     "max": max(covs) if covs else None, "runs": len(covs)},
        "stability": stability([r["questions"] for r in done]),
        "avg_seconds": round(sum(secs) / len(secs), 1) if secs else None,
        "tokens": {"total": sum(toks) if toks else None, "avg": round(sum(toks) / len(toks)) if toks else None},
    }


def run_consistency(pipeline, jd: str, version: str, runs: int, on_event=None, cancelled: threading.Event | None = None,
                    auto_repair: bool = True) -> dict:
    """Run the full pipeline `runs` times, one at a time. Input errors (e.g. not a JD) stop the test at once, because
    every run would fail the same way; AI errors are recorded for that run and the test continues."""
    from interview_agent import InputError   # local import: avoids a cycle at module load
    emit = on_event or (lambda e: None)
    records = []
    for i in range(1, runs + 1):
        if cancelled is not None and cancelled.is_set():
            break
        emit({"type": "run_start", "run": i, "total": runs})
        t0 = time.time()
        try:
            res = pipeline.run(jd, version, auto_repair,
                               on_event=lambda e, i=i: emit({"type": "progress", "run": i, **e}))
            rec = record_from_result(i, res)
        except InputError:
            raise
        except AIError as e:
            rec = record_from_error(i, str(e), time.time() - t0)
        records.append(rec)
        emit({"type": "run_done", "record": rec})
    return {"promptVersion": version, "requested": runs, "records": records, "summary": summarise(records),
            "cancelled": bool(cancelled is not None and cancelled.is_set() and len(records) < runs)}
