"""Run the model test files several times and report per-scenario pass rate, rounds, time and cost.

The test files are run unchanged as subprocesses. Pass/fail comes from their "[PASS]"/"[FAIL]" lines;
rounds, seconds and cost come from the trace files each run adds to traces/, matched to scenarios in order.

Usage:
    python3 repeat_runs.py                                  # all model test files, 3 passes, new mode
    python3 repeat_runs.py --files gate_test -n 1
    python3 repeat_runs.py --mode both --warmup 1 -n 5      # old and new mode, 1 uncounted warm-up pass each
    python3 repeat_runs.py --dry-run runs/results-X.json    # re-parse saved logs and traces, no model calls

Writes runs/results-<timestamp>.json, runs/results-<timestamp>.md and runs/results-<timestamp>-logs/.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from statistics import mean

HERE = os.path.dirname(os.path.abspath(__file__))
TRACE_DIR = os.path.join(HERE, "traces")
RUNS_DIR = os.path.join(HERE, "runs")

DEFAULT_FILES = ["gate_test", "refund_test", "errors_test", "escalation_test", "trim_test", "multi_turn_test"]

# Per file: which result lines belong to model scenarios, and how many agent runs (traces) a scenario has
# when it isn't 1. Labels are read from the output in order. Lines for no-model parts (A., D.) don't match.
SPECS = {
    "gate_test": {"pattern": r"B[a-z]", "traces": {}},
    "refund_test": {"pattern": r"\d+", "traces": {}},
    "errors_test": {"pattern": r"\d+", "traces": {}},
    "escalation_test": {"pattern": r"\d+", "traces": {"6": 2}},
    # trim_test prints one "[PASS] B." line per check; the scenario passes only if all of them do.
    "trim_test": {"pattern": r"B", "traces": {}},
    # multi_turn_test is one conversation (one trace) with seven checks: M1 gets the trace, M2-M7 none.
    "multi_turn_test": {"pattern": r"M\d", "traces": {f"M{i}": 0 for i in range(2, 8)}},
}
MODES = {"new": {}, "old": {"AGENT_LOAD_CLAUDE_MD": "1"}}


# ---------------------------------------------------------------- parsing

def parse_results(file, output):
    """Ordered {label: passed} for the file's model scenarios. Repeated labels are ANDed."""
    line_re = re.compile(rf"^\[(PASS|FAIL)\] ({SPECS[file]['pattern']})\.(\s|$)")
    results = {}
    for line in output.splitlines():
        m = line_re.match(line)
        if m:
            results[m[2]] = results.get(m[2], True) and m[1] == "PASS"
    return results


def trace_start(path):
    stem = os.path.basename(path)[:-len(".jsonl")]
    for fmt in ("%Y%m%d-%H%M%S-%f", "%Y%m%d-%H%M%S"):
        try:
            return datetime.strptime(stem, fmt).timestamp()
        except ValueError:
            pass
    return None


def trace_stats(path):
    with open(path, encoding="utf-8") as f:
        recs = [json.loads(line) for line in f if line.strip()]
    start = trace_start(path)
    return {
        "trace": os.path.relpath(path, HERE),
        "rounds": sum(1 for r in recs if "model_output" in r),
        "cost": sum(r.get("cost", 0) or 0 for r in recs if "model_output" in r),
        "seconds": round(os.path.getmtime(path) - start, 2) if start is not None else None,
    }


def analyse(file, output, trace_paths):
    """Per-scenario records for one run of one file. If the traces don't line up with the
    scenarios, pass/fail is kept but rounds/seconds/cost are left out (mapped: false)."""
    results = parse_results(file, output)
    wanted = [SPECS[file]["traces"].get(label, 1) for label in results]
    mapped = sum(wanted) == len(trace_paths)
    scenarios, i = [], 0
    for (label, passed), k in zip(results.items(), wanted):
        rec = {"label": label, "passed": passed, "mapped": mapped}
        if mapped:
            stats = [trace_stats(p) for p in trace_paths[i:i + k]]
            i += k
            secs = [s["seconds"] for s in stats]
            rec.update({
                "rounds": sum(s["rounds"] for s in stats),
                "seconds": round(sum(secs), 2) if None not in secs else None,
                "cost": round(sum(s["cost"] for s in stats), 6),
                "traces": [s["trace"] for s in stats],
            })
        scenarios.append(rec)
    return scenarios, mapped


# ---------------------------------------------------------------- running

def list_traces():
    if not os.path.isdir(TRACE_DIR):
        return set()
    return {os.path.join(TRACE_DIR, f) for f in os.listdir(TRACE_DIR) if f.endswith(".jsonl")}


def run_file(file, mode, log_path):
    before = list_traces()
    env = {**os.environ, **MODES[mode]}
    if mode == "new":
        env.pop("AGENT_LOAD_CLAUDE_MD", None)
    t0 = time.time()
    proc = subprocess.run([sys.executable, f"{file}.py"], cwd=HERE, env=env, capture_output=True, text=True)
    wall = round(time.time() - t0, 2)
    output = proc.stdout + proc.stderr
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(output)
    new_traces = sorted(list_traces() - before)
    scenarios, mapped = analyse(file, output, new_traces)
    return {
        "file": file, "mode": mode, "exit_code": proc.returncode, "wall_seconds": wall, "mapped": mapped,
        "trace_count": len(new_traces), "traces": [os.path.relpath(p, HERE) for p in new_traces],
        "log": os.path.relpath(log_path, HERE), "scenarios": scenarios,
    }


def git_commit():
    def git(*args):
        return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True).stdout.strip()
    return {"commit": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain"))}


# ---------------------------------------------------------------- report

def fmt(x, spec):
    return "–" if x is None else format(x, spec)


def markdown(results):
    runs = [r for r in results["runs"] if not r["warmup"]]
    lines = [
        f"# Repeat runs {results['timestamp']}",
        "",
        f"Commit {results['git']['commit']}{' (dirty)' if results['git']['dirty'] else ''} · "
        f"N = {results['n']} · warm-up passes per mode = {results['warmup']} (not counted)",
        "",
        "| Mode | File | Scenario | Passes | Mean rounds | Mean seconds | Mean cost |",
        "|---|---|---|---|---|---|---|",
    ]
    groups = {}
    for run in runs:
        for s in run["scenarios"]:
            groups.setdefault((run["mode"], run["file"], s["label"]), []).append(s)
    for (mode, file, label), recs in groups.items():
        mapped = [s for s in recs if s["mapped"]]
        secs = [s["seconds"] for s in mapped if s["seconds"] is not None]
        passes = sum(s["passed"] for s in recs)
        flag = "" if passes in (0, len(recs)) else " ⚠"
        lines.append(
            f"| {mode} | {file} | {label} | {passes}/{len(recs)}{flag} | "
            f"{fmt(mean(s['rounds'] for s in mapped) if mapped else None, '.1f')} | "
            f"{fmt(mean(secs) if secs else None, '.1f')} | "
            f"{'$' + fmt(mean(s['cost'] for s in mapped), '.4f') if mapped else '–'} |")
    lines += ["", "| Mode | File | Runs | Mean wall seconds | Mean cost per run | Unmapped runs | Non-zero exits |",
              "|---|---|---|---|---|---|---|"]
    by_file = {}
    for run in runs:
        by_file.setdefault((run["mode"], run["file"]), []).append(run)
    for (mode, file), rs in by_file.items():
        costs = [sum(s["cost"] for s in r["scenarios"]) for r in rs if r["mapped"]]
        lines.append(f"| {mode} | {file} | {len(rs)} | {mean(r['wall_seconds'] for r in rs):.1f} | "
                     f"{'$' + format(mean(costs), '.4f') if costs else '–'} | "
                     f"{sum(not r['mapped'] for r in rs)} | {sum(r['exit_code'] != 0 for r in rs)} |")
    total = sum(s.get("cost", 0) for r in results["runs"] for s in r["scenarios"])
    lines += ["", f"Total cost of this invocation (warm-up included, mapped runs only): ${total:.4f}"]
    return "\n".join(lines) + "\n"


def dry_run(path):
    """Re-parse a saved results file's logs and traces, and print the table. No model calls."""
    with open(path, encoding="utf-8") as f:
        results = json.load(f)
    for run in results["runs"]:
        with open(os.path.join(HERE, run["log"]), encoding="utf-8") as f:
            output = f.read()
        run["scenarios"], run["mapped"] = analyse(run["file"], output, [os.path.join(HERE, t) for t in run["traces"]])
    print(markdown(results))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--files", nargs="+", default=DEFAULT_FILES, choices=list(SPECS))
    ap.add_argument("-n", type=int, default=3, help="counted passes per mode (default 3)")
    ap.add_argument("--warmup", type=int, default=0, help="uncounted passes per mode, run first (default 0)")
    ap.add_argument("--mode", choices=["new", "old", "both"], default="new",
                    help="new: skip CLAUDE.md files; old: AGENT_LOAD_CLAUDE_MD=1; both: old then new")
    ap.add_argument("--dry-run", metavar="RESULTS_JSON", help="re-parse a saved run instead of running")
    args = ap.parse_args()
    if args.dry_run:
        dry_run(args.dry_run)
        return

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_dir = os.path.join(RUNS_DIR, f"results-{stamp}-logs")
    os.makedirs(log_dir, exist_ok=True)
    modes = ["old", "new"] if args.mode == "both" else [args.mode]
    results = {"timestamp": stamp, "git": git_commit(), "files": args.files, "modes": modes,
               "n": args.n, "warmup": args.warmup, "runs": []}
    json_path = os.path.join(RUNS_DIR, f"results-{stamp}.json")
    md_path = os.path.join(RUNS_DIR, f"results-{stamp}.md")

    for mode in modes:
        for p in range(1, args.warmup + args.n + 1):
            warmup = p <= args.warmup
            tag = f"warm-up {p}/{args.warmup}" if warmup else f"pass {p - args.warmup}/{args.n}"
            for file in args.files:
                print(f"[{mode}] {tag}: {file} ...", end=" ", flush=True)
                run = run_file(file, mode, os.path.join(log_dir, f"{mode}-{p:02d}-{file}.txt"))
                run.update({"pass": p, "warmup": warmup})
                results["runs"].append(run)
                ok = sum(s["passed"] for s in run["scenarios"])
                cost = sum(s.get("cost", 0) for s in run["scenarios"])
                print(f"{ok}/{len(run['scenarios'])} passed, {run['wall_seconds']:.0f}s, ${cost:.4f}"
                      + ("" if run["mapped"] else f" (UNMAPPED: {run['trace_count']} traces)")
                      + ("" if run["exit_code"] == 0 else f" (exit {run['exit_code']})"))
                with open(json_path, "w", encoding="utf-8") as f:  # saved after every run
                    json.dump(results, f, indent=2)

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(markdown(results))
    print(f"\n{markdown(results)}\nWrote {os.path.relpath(json_path, HERE)} and {os.path.relpath(md_path, HERE)}")


if __name__ == "__main__":
    main()
