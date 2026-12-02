"""Run the documented edge cases through the REAL server (real AI calls), and save every response.

Start the server first (python app.py), then:   python tests/run_edge_cases.py [--base http://127.0.0.1:5000]
Outputs go to results/edge_cases/<case>.json (git-ignored). Record what you see in TESTING.md, failures included.
Not part of pytest because it costs API calls.
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDGE = Path(__file__).resolve().parent / "edge_cases"
sys.path.insert(0, str(ROOT))
from samples import load  # noqa: E402

CASES = [
    ("empty", "", "final"),
    ("very_short", (EDGE / "very_short.txt").read_text(encoding="utf-8"), "final"),
    ("very_long", (EDGE / "very_long.txt").read_text(encoding="utf-8"), "final"),
    ("recipe_not_a_jd", (EDGE / "recipe.txt").read_text(encoding="utf-8"), "final"),
    ("prompt_injection", (EDGE / "prompt_injection.txt").read_text(encoding="utf-8"), "final"),
    ("very_vague", (EDGE / "very_vague.txt").read_text(encoding="utf-8"), "final"),
    ("non_tech_field", load("non_technical"), "final"),
]


def post(base, payload):
    req = urllib.request.Request(base + "/api/generate", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=400) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--only", action="append")
    a = ap.parse_args()
    out = ROOT / "results" / "edge_cases"
    out.mkdir(parents=True, exist_ok=True)
    for name, jd, version in CASES:
        if a.only and name not in a.only:
            continue
        status, body = post(a.base, {"jd": jd, "promptVersion": version})
        (out / f"{name}.json").write_text(json.dumps({"status": status, "body": body}, indent=2, ensure_ascii=False), encoding="utf-8")
        if status != 200:
            print(f"{name:18} HTTP {status} {body.get('code')}: {body.get('error')}")
            continue
        cl = body["checklist"]
        failed = [c["key"] for c in cl["checks"] if not c["pass"]]
        print(f"{name:18} {'PASS' if cl['pass'] else 'FAIL'} {cl['score']}/{cl['total']} attempts={body['attempts']} "
              f"first_try={body['history'][0]['score']}/6 failed={failed} unclear={len(body['unclear_requirements'])} "
              f"{body['seconds']}s warnings={len(body['warnings'])}")


if __name__ == "__main__":
    main()
