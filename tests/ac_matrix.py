#!/usr/bin/env python3
"""Builds COVERAGE.md: for every acceptance criterion AC-1..AC-56, how it is checked and what the last result was.

Status (how it is checked):
  Automated            a script checks the whole criterion
  Partially automated  a script checks part of it; the rest is by hand (see the last column)
  Manual               only a person can check it; there is no script
  Not covered          nothing checks it yet
Last result (what happened the last time):
  PASS / FAIL          every script for it passed / one failed
  SKIPPED              its script was skipped (for example Playwright is not installed)
  NOT RUN              its script has no result yet (for example it needs the Jetson)
  MANUAL REQUIRED      a manual check nobody has recorded yet
  "PASS (automated part only)" never means the whole criterion passed.
A manual check counts as PASS only when manual_results.json holds an entry for it with a name, a date and "pass".
"Checked with" lists what the PASSING tests really used: Synthetic data / fake AI, Real AI (Ollama), Real hardware (Jetson),
Real photographs, Real network, Human inspection. Nothing is listed for a test that did not run, was skipped or failed.

Usage:  python3 ac_matrix.py [--tests DIR ...] [--results FILE ...] [--list ac_list.json] [--manual manual_results.json]
                             [--areas scanner website] [--out COVERAGE.md]
"""
import argparse
import ast
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


USED_BY = {}          # test id -> what it really uses (from @used(...)); the default is synthetic data / fake AI


FILE_DEFAULT_USES = {"test_scanner": ["Synthetic data / fake AI"], "test_acceptance": ["Synthetic data / fake AI"],
                     "test_editor_ui": ["Synthetic data"], "test_site": ["Synthetic data"],
                     "jetson_checks": ["Real AI (Ollama)", "Real hardware (Jetson)"]}


def uses_in(directory):
    """{test id: [what it used]}: the file's usual, plus anything the test says with @uses(...)."""
    found = {}
    for file in sorted(Path(directory).glob("test_*.py")) + sorted(Path(directory).glob("jetson_*.py")):
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name.startswith("test"):
                        extra = []
                        for deco in item.decorator_list:
                            if isinstance(deco, ast.Call) and getattr(deco.func, "id", "") == "uses":
                                extra += [x.value for x in deco.args if isinstance(x, ast.Constant)]
                        found[f"{file.stem}.{node.name}.{item.name}"] = FILE_DEFAULT_USES.get(file.stem, []) + extra
    return found


def tags_in(directory):
    """{test id: [tags]} read straight from the source (@ac("AC-3") decorators), without running anything."""
    found = {}
    for file in sorted(Path(directory).glob("test_*.py")) + sorted(Path(directory).glob("jetson_*.py")):
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name.startswith("test"):
                        tags, real = [], []
                        for deco in item.decorator_list:
                            if isinstance(deco, ast.Call) and getattr(deco.func, "id", "") == "ac":
                                tags += [a.value for a in deco.args if isinstance(a, ast.Constant)]
                            if isinstance(deco, ast.Call) and getattr(deco.func, "id", "") == "used":
                                real += [a.value for a in deco.args if isinstance(a, ast.Constant)]
                        if tags:
                            found[f"{file.stem}.{node.name}.{item.name}"] = tags
                            USED_BY[f"{file.stem}.{node.name}.{item.name}"] = real or ["Synthetic data / fake AI"]
    return found


def parse_tag(tag):
    m = re.fullmatch(r"(AC-\d+)(~|#(\d+))?", tag)
    return (m.group(1), "partial" if m.group(2) == "~" else ("part" if m.group(3) else "full"), int(m.group(3) or 0)) if m else None


def short(test_id):
    parts = test_id.split(".")
    return ".".join(parts[-3:]) if len(parts) >= 3 else test_id


def build(args):
    criteria = json.loads(Path(args.list).read_text(encoding="utf-8"))
    if args.areas:
        criteria = [c for c in criteria if c["area"] in args.areas]
    tagged, used_by = {}, {}
    for directory in args.tests:
        tagged.update(tags_in(directory))
        used_by.update(uses_in(directory))
    results, made = {}, []
    for file in args.results:
        try:
            data = json.loads(Path(file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        made.append(f"{Path(file).name}: {data.get('made', '?')}")
        for row in data.get("rows", []):
            results[row["test"]] = row["outcome"]
    try:
        manual = json.loads(Path(args.manual).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manual = {}

    def outcome_of(test_id):
        if test_id in results:
            return results[test_id]
        for key, value in results.items():                      # ids differ in their module prefix ("__main__." / "test_x.")
            if key.endswith("." + ".".join(test_id.split(".")[-2:])):
                return value
        return None

    rows, counts = [], {}
    for c in criteria:
        mine = {}
        for test_id, tags in tagged.items():
            for tag in tags:
                p = parse_tag(tag)
                if p and p[0] == c["id"]:
                    mine.setdefault(test_id, []).append(p)
        full = any(p[1] == "full" for ps in mine.values() for p in ps)
        parts_seen = {p[2] for ps in mine.values() for p in ps if p[1] == "part"}
        need_parts = c.get("parts", 1)
        complete = full or (need_parts > 1 and parts_seen >= set(range(1, need_parts + 1)))
        if complete:
            status = "Automated"
        elif mine:
            status = "Partially automated"
        elif c.get("manual"):
            status = "Manual"
        else:
            status = "Not covered"
        if status == "Automated":      # extra "~" checks (for example on the Jetson) only matter here if they FAIL
            counted = [t for t, ps in mine.items() if any(p[1] != "partial" for p in ps)]
            extra_fail = any(outcome_of(t) == "fail" for t in mine if t not in counted)
        else:
            counted, extra_fail = list(mine), False
        outcomes = [outcome_of(t) for t in counted] + (["fail"] if extra_fail else [])
        if not mine:
            last = "MANUAL REQUIRED"
        elif any(o == "fail" for o in outcomes):
            last = "FAIL"
        elif any(o is None for o in outcomes):
            last = "NOT RUN"
        elif any(o == "skip" for o in outcomes):
            last = "SKIPPED"
        else:
            last = "PASS" if status == "Automated" else "PASS (automated part only)"
        entry = manual.get(c["id"])
        done_by_hand = bool(entry and entry.get("result") == "pass" and entry.get("by") and entry.get("date"))
        if status == "Manual":
            last = "PASS (by hand: %s, %s)" % (entry["by"], entry["date"]) if done_by_hand else "MANUAL REQUIRED"
        elif status == "Partially automated" and done_by_hand and last == "PASS (automated part only)":
            last = "PASS (script + by hand: %s, %s)" % (entry["by"], entry["date"])
        elif status == "Not covered":
            last = "NOT COVERED"
        really = []                       # only what the tests that PASSED really used
        for t in sorted(mine):
            if outcome_of(t) == "pass":
                really += [u for u in USED_BY.get(t, []) if u not in really]
        if done_by_hand and "Human inspection" not in really:
            really.append("Human inspection")
        def layer(tests):
            outs = [outcome_of(t) for t in tests]
            if not tests:
                return None
            if "fail" in outs:
                return "FAIL"
            if any(o is None for o in outs):
                return "NOT RUN"
            if any(o == "skip" for o in outs):
                return "SKIPPED"
            return "Yes"
        labels = lambda t: list(USED_BY.get(t, [])) + list(used_by.get(t, []))
        real_tests = [t for t in mine if any(x.startswith("Real") for x in labels(t))]
        synth_tests = [t for t in mine if t not in real_tests]
        a_v, h_v = layer(synth_tests), layer(real_tests)
        if a_v is None:
            a_v = "not needed" if not mine else None
        if h_v is None:
            h_v = "NOT RUN" if c.get("needs") else "not needed"
        elif not c.get("needs") and h_v != "Yes":
            h_v = "not needed (optional check: %s)" % h_v
        if done_by_hand:
            hu_v = "Yes (%s, %s)" % (entry["by"], entry["date"])
        else:
            hu_v = "MANUAL REQUIRED" if c.get("human") else "not needed"
        layers = {"auto": a_v or "not needed", "hardware": h_v, "human": hu_v}
        needed = [v for v in layers.values() if not v.startswith("not needed")]
        fully = bool(needed) and all(v.startswith("Yes") for v in needed) and not any(v == "FAIL" for v in layers.values())
        if status == "Automated" and last == "NOT RUN":
            status = "Automated (not yet run)"      # a script exists, but nobody has executed it, so nothing is verified
        if fully and last.startswith("PASS (automated part only"):
            last = "PASS (every layer it needs)"
        if status == "Automated" and not fully and last == "PASS":
            last = "PASS (synthetic only)"            # synthetic tests passed; a real-hardware or human layer is still outstanding
        counts[status] = counts.get(status, 0) + 1
        rows.append({"c": c, "status": status, "last": last, "tests": sorted(mine), "by_hand_done": done_by_hand, "used": really, "layers": layers, "fully": fully})
    return rows, counts, made


def write(rows, counts, made, out):
    lines = ["# Coverage: which acceptance criteria are checked, and how", "",
             "Made by `ac_matrix.py` from the `@ac(...)` tags in the test files and the last test results. "
             "Nothing here is typed by hand, and a criterion is never shown as PASS unless something really checked it.", ""]
    lines.append("Results used: " + ("; ".join(made) if made else "none yet (run `python3 run_tests.py`)"))
    lines += ["", "| Status | Count |", "|---|---|"] + [f"| {k} | {counts.get(k, 0)} |" for k in ("Automated", "Automated (not yet run)", "Partially automated", "Manual", "Not covered")]
    fails = [r for r in rows if r["last"] == "FAIL"]
    nopass = [r for r in rows if not r["fully"]]
    def count(key):
        got = [r for r in rows if not r["layers"][key].startswith("not needed")]
        return len(got), sum(1 for r in got if r["layers"][key].startswith("Yes"))
    (an, ay), (hn, hy), (un, uy) = count("auto"), count("hardware"), count("human")
    fully = sum(1 for r in rows if r["fully"])
    lines += ["", "| Verification layer | Criteria that need it | Verified |", "|---|---|---|",
              f"| Automated verified (synthetic tests passed) | {an} | {ay} |",
              f"| Hardware / environment verified (real Jetson, Ollama, photographs or network passed) | {hn} | {hy} |",
              f"| Human verified (a person did it and it is recorded) | {un} | {uy} |",
              f"| **Fully verified (every layer it needs is verified)** | {len(rows)} | **{fully}** |"]
    lines += ["", f"**Failing: {len(fails)}. Not fully verified yet (a layer it needs is not run, is partial, or is waiting for a person): {len(nopass)} of {len(rows)}: {', '.join(r['c']['id'] for r in nopass)}.**", "",
              "| ID | Ref | What it says | Status | Last result | Automated | Hardware / environment | Human | Checked with | Tests | Still to do by hand or on the Jetson |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        c = r["c"]
        said = c["summary"].replace("|", "/")
        said = said if len(said) <= 110 else said[:107].rsplit(" ", 1)[0] + "…"
        todo = c.get("manual", "") if r["status"] != "Automated" or not r["by_hand_done"] else ""
        if r["status"] == "Automated":
            todo = ""
        needs = ("; needs: " + ", ".join(c["needs"])) if c.get("needs") else ""
        lines.append(f"| {c['id']} | {c['ref']} | {said} | {r['status']} | {r['last']} | {r['layers']['auto']} | {r['layers']['hardware']} | {r['layers']['human']} | {('; '.join(r['used']) + (' (real check not run)' if r['last'] == 'NOT RUN' else '')) if r['used'] else '-'} | "
                     f"{'<br>'.join(short(t) for t in r['tests']) or '-'} | {(todo + needs).replace('|', '/') or '-'} |")
    Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", nargs="*", default=[str(HERE)])
    ap.add_argument("--results", nargs="*", default=[str(HERE / "results" / "scanner_results.json"), str(HERE / "results" / "jetson_results.json"),
                                                       str(HERE / "results" / "site_results.json")])
    ap.add_argument("--list", default=str(HERE / "ac_list.json"))
    ap.add_argument("--manual", default=str(HERE / "manual_results.json"))
    ap.add_argument("--areas", nargs="*")
    ap.add_argument("--out", default=str(HERE / "COVERAGE.md"))
    args = ap.parse_args(argv)
    rows, counts, made = build(args)
    write(rows, counts, made, args.out)
    return rows, counts


if __name__ == "__main__":
    rows, counts = main()
    print("Coverage:", ", ".join(f"{k}: {v}" for k, v in counts.items()))
    sys.exit(0)
