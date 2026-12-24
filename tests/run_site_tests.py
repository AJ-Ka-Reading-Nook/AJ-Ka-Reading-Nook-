#!/usr/bin/env python3
"""Runs the website tests and writes COVERAGE-site.md (only the website criteria).
   python3 tests/run_site_tests.py            (from the repo folder)       --out FILE  saves the results as JSON
Exit code 0 = every test passed; skipped tests are listed and never counted as passed."""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from actags import run_modules  # noqa: E402
import ac_matrix  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(HERE / "site_results.json"))
args = ap.parse_args()
ok, rows = run_modules(["test_site", "test_lending", "test_lending_extra"], args.out, verbose=False, stream=sys.stderr)
ac_matrix.main(["--tests", str(HERE), "--results", args.out, "--areas", "website", "--out", str(HERE.parent / "COVERAGE-site.md")])
for r in rows:
    if r["outcome"] == "fail":
        print("FAILED:", r["test"], (r["message"].strip().splitlines() or [""])[-1])
    if r["outcome"] == "skip":
        print("SKIPPED (not counted as passed):", r["test"].split(".")[-1], "-", r["message"])
    if r["outcome"] == "xfail":
        print("KNOWN GAP (expected failure, not counted as passed):", r["test"].split(".")[-1])
print(f"{sum(r['outcome'] == 'pass' for r in rows)} passed, {sum(r['outcome'] == 'fail' for r in rows)} failed, {sum(r['outcome'] == 'skip' for r in rows)} skipped, {sum(r['outcome'] == 'xfail' for r in rows)} known gaps")
sys.exit(0 if ok else 1)
