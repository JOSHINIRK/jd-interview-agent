"""Test bench: run prompt versions on all sample JDs, several times each, and score them against the checklist.

The model gives a different answer on every run, so one PASS or FAIL per JD says little.
Running each JD several times gives a pass rate, which is a fairer way to compare versions.

Usage:  python bench.py                       (v1 and v3, 3 runs each)
        python bench.py v1 v2 v3              (the versions you name)
        python bench.py v3 --runs 5           (5 runs each)
        python bench.py v3 --jd jd2 --jd jd6  (only some JDs)

Writes to results/:
  outputs/<version>_<jd>_run<k>.json   every raw output, failures included
  results.csv / results.md             pass rates plus every run
  results.docx                         the same tables as a Word document
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from checklist import CHECKS  # noqa: E402
from interview_agent import PROMPTS, InterviewAgent  # noqa: E402
from samples import JDS  # noqa: E402
from word_export import results_docx  # noqa: E402


def version_label(v):
    return v + (" (final)" if PROMPTS[v].get("final") else " (first)" if v == "v1" else "")


def summarise(rows):
    out = {}
    for r in rows:
        s = out.setdefault((r["jd"], r["version"]), {"jd": r["jd"], "version": r["version"], "passed": 0, "runs": 0})
        s["runs"] += 1
        s["passed"] += bool(r["passed"])
    return list(out.values())


def main(versions, runs=3, jd_ids=None):
    out_dir = Path("results")
    (out_dir / "outputs").mkdir(parents=True, exist_ok=True)
    jds = [j for j in JDS if not jd_ids or j["id"] in jd_ids]
    agent = InterviewAgent()
    rows = []
    for v in versions:
        for jd in jds:
            for k in range(1, runs + 1):
                print(f"Running {v} on {jd['title']} (run {k} of {runs})...", flush=True)
                row = {"jd": jd["title"], "version": version_label(v), "run": k}
                try:
                    res = agent.run(jd["text"], v, expect_unclear=jd["vague"])
                    ev = res["evaluation"]
                    row.update(marks=[c["pass"] for c in ev["checks"]], passed=ev["pass"], error=None,
                               steps=" -> ".join(f"{s['step']}:{'pass' if s['pass'] else 'fail ' + ','.join(s['failed'])}" for s in res["steps"]))
                    (out_dir / "outputs" / f"{v}_{jd['id']}_run{k}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
                except Exception as e:  # keep going; failures are part of the results
                    row.update(marks=[False] * len(CHECKS), passed=False, error=str(e), steps="")
                row["pass"] = row["passed"]
                rows.append(row)
                print(f"   -> {'PASS' if row['passed'] else 'FAIL'} {row.get('error') or row['steps']}", flush=True)

    summary = summarise(rows)
    header = ["Job description", "Version", "Run"] + [c["label"] for c in CHECKS] + ["Overall", "Agent steps / error"]
    with open(out_dir / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([r["jd"], r["version"], r["run"]] + ["Pass" if m else "Fail" for m in r["marks"]]
                       + ["ERROR" if r["error"] else "PASS" if r["passed"] else "FAIL", r["error"] or r["steps"]])

    md = ["## Pass rate", "", "| Job description | Version | Passed | Pass rate |", "|---|---|---|---|"]
    md += [f"| {s['jd']} | {s['version']} | {s['passed']} of {s['runs']} | {round(100 * s['passed'] / s['runs'])}% |" for s in summary]
    md += ["", "## Every run", "", "| Job description | Version | Run | " + " | ".join(c["short"] for c in CHECKS) + " | Overall |",
           "|---|---|---|" + "---|" * len(CHECKS) + "---|"]
    for r in rows:
        md.append(f"| {r['jd']} | {r['version']} | {r['run']} | " + " | ".join("✓" if m else "✗" for m in r["marks"])
                  + f" | {'ERROR' if r['error'] else 'PASS' if r['passed'] else 'FAIL'} |")
    (out_dir / "results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out_dir / "results.docx").write_bytes(results_docx(rows, summary=summary).getvalue())

    print("\n" + "\n".join(md))
    for v in versions:
        vr = [r for r in rows if r["version"] == version_label(v)]
        print(f"{v}: {sum(r['passed'] for r in vr)} of {len(vr)} runs passed")
    print(f"\nSaved to {out_dir.resolve()}")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Score prompt versions on the sample JDs.")
    ap.add_argument("versions", nargs="*", default=["v1", "v3"], help="prompt versions to run (default: v1 v3)")
    ap.add_argument("--runs", type=int, default=3, help="runs per JD and version (default: 3)")
    ap.add_argument("--jd", action="append", dest="jds", help="only run this JD id (repeatable), e.g. --jd jd2")
    a = ap.parse_args(argv)
    bad = [v for v in a.versions if v not in PROMPTS]
    if bad:
        ap.error(f"Unknown version(s): {', '.join(bad)}. Use v1, v2 or v3.")
    known = {j["id"] for j in JDS}
    if a.jds and set(a.jds) - known:
        ap.error(f"Unknown JD id(s): {', '.join(sorted(set(a.jds) - known))}. Use {', '.join(sorted(known))}.")
    if a.runs < 1:
        ap.error("--runs must be at least 1")
    return a


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # Windows consoles/redirects may not handle ✓ and ✗
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parse_args()
    main(args.versions, args.runs, args.jds)
