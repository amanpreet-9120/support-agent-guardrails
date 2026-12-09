"""Run every test file and print one summary table.

Usage:
    python3 run_all.py                 # summary only
    python3 run_all.py escalation_test # also print that file's full output
"""

import re
import subprocess
import sys

TEST_FILES = ["refund_test", "errors_test", "gate_test", "select_test", "normalise_test", "escalation_test",
              "trim_test", "multi_turn_test", "checks_selftest"]


def run(name):
    proc = subprocess.run([sys.executable, f"{name}.py"], capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    scores = []
    for line in out.splitlines():
        m = re.match(r"\s*(.*?)\s*[Ss]core:\s*(\d+/\d+)", line)
        if m:
            label = m[1] or "Score"
            if (label, m[2]) not in scores:
                scores.append((label, m[2]))
    cost = re.findall(r"Total cost:\s*\$([\d.]+)", out)
    failures = [line.strip() for line in out.splitlines() if line.startswith("[FAIL]")]
    if proc.returncode != 0:
        failures.append(f"exit code {proc.returncode}: " + (out.strip().splitlines() or ["(no output)"])[-1])
    return out, scores, (float(cost[-1]) if cost else 0.0), failures


def main():
    full = set(sys.argv[1:])
    rows = []
    for name in TEST_FILES:
        out, scores, cost, failures = run(name)
        if name in full:
            print(f"===== {name}.py (full output)\n{out}")
        rows.append((name, scores, cost, failures))

    print("===== Summary")
    print(f"{'File':<17} {'Score':<34} {'Cost':>8}  Failures")
    for name, scores, cost, failures in rows:
        score = ", ".join(s if label == "Score" else f"{label} {s}" for label, s in scores) or "?"
        print(f"{name + '.py':<17} {score:<34} ${cost:>7.4f}  {len(failures) or 'none'}")
        for f in failures:
            print(f"    {f[:200]}")
    print(f"{'Total cost':<52} ${sum(r[2] for r in rows):>7.4f}")


if __name__ == "__main__":
    main()
