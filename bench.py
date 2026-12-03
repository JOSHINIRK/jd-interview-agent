"""Command-line results table: run prompt versions on every sample JD (the same thing evaluate.html does in the browser).

The model answers differently on every run, so --runs N gives a pass rate rather than a single PASS/FAIL.

Usage:  python bench.py                        (v1 and final, 1 run each)
        python bench.py final --runs 3         (only final, 3 runs each)
        python bench.py v1 final --sample vague
        python bench.py --no-repair            (score attempt 1 only: pure prompt quality)
        python bench.py --allow-vague          (write questions even for a JD the analysis finds too vague)

Writes to results/ (git-ignored):
  outputs/<version>_<sample>_run<k>.json  every raw result, failures included
  results.csv / results.md                one row per run with every check
  results.docx                            the same table as a Word document
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import config
from checklist import CHECKS
from interview_agent import InputError, Pipeline
from ai_client import AIError
from samples import load, manifest
from word_export import results_docx


def main(versions, runs=1, sample_ids=None, auto_repair=True, allow_vague=False):
    out_dir = Path("results")
    (out_dir / "outputs").mkdir(parents=True, exist_ok=True)
    samples = [m for m in manifest() if not sample_ids or m["id"] in sample_ids]
    pipe = Pipeline()
    labels = config.prompt_versions()
    rows = []
    for v in versions:
        for s in samples:
            for k in range(1, runs + 1):
                print(f"Running {labels[v]['label']} on {s['label']} (run {k}/{runs})...", flush=True)
                row = {"jd": s["label"], "version": labels[v]["label"], "run": k}
                try:
                    res = pipe.run(load(s["id"]), v, auto_repair=auto_repair, clarify=not allow_vague)
                    if res.get("needsClarification"):     # nothing was generated: the JD was too vague to guess from
                        raise InputError("NEEDS CLARIFICATION: " + res["clarification"]["reason"], "NEEDS_CLARIFICATION")
                    cl = res["checklist"]
                    cov = res.get("coverage") or {}
                    row.update(marks=[c["pass"] for c in cl["checks"]], passed=cl["pass"], score=cl["score"],
                               attempts=res["attempts"], first_pass=res["history"][0]["pass"], error=None,
                               coverage=cov.get("percent") if cov.get("available") else None)
                    (out_dir / "outputs" / f"{v}_{s['id']}_run{k}.json").write_text(
                        json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
                except (InputError, AIError) as e:   # keep going; errors are part of the results
                    row.update(marks=[False] * len(CHECKS), passed=False, score=0, attempts=0, first_pass=False, error=str(e),
                               coverage=None)
                row["pass"] = row["passed"]
                rows.append(row)
                print(f"   -> {'ERROR ' + row['error'] if row['error'] else ('PASS' if row['passed'] else 'FAIL')}"
                      f" score {row['score']}/{len(CHECKS)} attempts {row['attempts']}", flush=True)

    header = ["JD", "Version", "Run"] + [c["label"] for c in CHECKS] + ["Score", "Overall", "Attempts", "Passed on attempt 1", "Coverage %", "Error"]
    with open(out_dir / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r["jd"], r["version"], r["run"]] + ["PASS" if m else "FAIL" for m in r["marks"]]
                       + [f"{r['score']}/{len(CHECKS)}", "ERROR" if r["error"] else ("PASS" if r["passed"] else "FAIL"),
                          r["attempts"], "yes" if r["first_pass"] else "no",
                          "n/a" if r["coverage"] is None else r["coverage"], r["error"] or ""])
    md = ["| JD | Version | Run | " + " | ".join(c["short"] for c in CHECKS) + " | Score | Overall | Attempts |",
          "|---|---|---|" + "---|" * len(CHECKS) + "---|---|---|"]
    for r in rows:
        md.append(f"| {r['jd']} | {r['version']} | {r['run']} | " + " | ".join("PASS" if m else "FAIL" for m in r["marks"])
                  + f" | {r['score']}/{len(CHECKS)} | {'ERROR' if r['error'] else 'PASS' if r['passed'] else 'FAIL'} | {r['attempts']} |")
    (out_dir / "results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out_dir / "results.docx").write_bytes(results_docx(rows).getvalue())
    print("\n" + "\n".join(md))
    print(f"\nSaved to {out_dir.resolve()}")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Score prompt versions on the sample JDs.")
    ap.add_argument("versions", nargs="*", default=["v1", "final"])
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--sample", action="append", dest="samples", help="sample id from samples/manifest.json (repeatable)")
    ap.add_argument("--no-repair", action="store_true", help="disable the automatic repair attempt")
    ap.add_argument("--allow-vague", action="store_true", help="don't stop for clarification on a vague JD")
    a = ap.parse_args(argv)
    bad = [v for v in a.versions if v not in config.selectable_versions()]
    if bad:
        ap.error(f"Unknown version(s): {', '.join(bad)}. Use {', '.join(config.selectable_versions())}.")
    known = {m["id"] for m in manifest()}
    if a.samples and set(a.samples) - known:
        ap.error(f"Unknown sample(s). Use {', '.join(sorted(known))}.")
    if a.runs < 1:
        ap.error("--runs must be at least 1")
    return a


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parse_args()
    main(args.versions, args.runs, args.samples, not args.no_repair, args.allow_vague)
