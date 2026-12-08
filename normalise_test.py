"""Normalisation test.

Part A checks agent.normalise directly on sample values (no model).
Part B runs the agent on legacy order 1007 and shows the trace's raw and normalised results.

Usage:
    python3 normalise_test.py
"""

import json
import re

import agent
import testkit  # noqa: F401  (sends handoff files to a temp folder)
import tools
from data import ORDERS

SAMPLES = [
    ("04/12/2026 Depot, Leeds", "2026-12-04 Depot, Leeds"),  # DD/MM/YYYY inside text
    ("9 Dec 2026", "2026-12-09"),                            # short month name
    ("SHP", "shipped"),
    ("DLV", "delivered"),
    ("PRC", "processing"),
    ("NL-48213", "NL-48213"),                                # not a date or a code: left alone
]

LEGACY = re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b|\b\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{4}\b"
                    r"|\b(?:SHP|DLV|PRC)\b", re.I)


def part_a():
    passed = 0
    for value, expected in SAMPLES:
        got = agent.normalise(value)
        ok = got == expected
        passed += ok
        print(f"[{'PASS' if ok else 'FAIL'}] A. {value!r} -> {got!r} (expected {expected!r})")
    return passed, len(SAMPLES)


def part_b():
    question = f"Where is my order 1007? My email is {ORDERS['1007']['customer_email']}"
    print(f"question: {question}\n")
    tools.reset_faults()
    tools.reset_refunds()
    result = agent.run_agent(question)
    with open(result["trace"], encoding="utf-8") as f:
        trace = [json.loads(line) for line in f if line.strip()]

    for rec in trace:
        if "attempt" in rec:
            print(f"round {rec['round']} {rec['tool']}({json.dumps(rec['args'])})")
            print(f"    raw:        {json.dumps(rec['raw'])}")
            print(f"    normalised: {json.dumps(rec['result'])}")
    msg = result.get("message") or ""
    print(f"\nmessage: {msg or '(none: ' + result.get('reason', '') + ')'}\n")

    checks = []

    def add(ok, text):
        checks.append(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] B. {text}")

    attempts = [rec for rec in trace if "attempt" in rec]
    add(result["status"] == "done", f"status done (got {result['status']})")
    add(any(rec["tool"] == "order_status" and rec["result"].get("found") for rec in attempts),
        "order_status returned the tracking record")
    leaked = [m for rec in attempts for m in LEGACY.findall(json.dumps(rec["result"]))]
    add(not leaked, f"no legacy format in any model-facing result (found {leaked})")
    changed = any(rec["raw"] != rec["result"] for rec in attempts)
    add(changed, "trace keeps a raw result that differs from the normalised one")
    found = LEGACY.findall(msg)
    add(not found, f"no legacy format in the message (found {found})")
    add("2026-12-09" in msg or "9 December" in msg or "December 9" in msg, "message gives the estimated delivery")
    return sum(checks), len(checks), result["cost"]


def main():
    print("=== Part A: converter, no model ===")
    a_passed, a_total = part_a()
    print(f"\nPart A score: {a_passed}/{a_total}\n")
    print("=== Part B: model run on legacy order 1007 ===")
    b_passed, b_total, cost = part_b()
    print(f"\nPart B score: {b_passed}/{b_total}")
    print(f"Total: {a_passed + b_passed}/{a_total + b_total}")
    print(f"Total cost: ${cost:.4f}")


if __name__ == "__main__":
    main()
