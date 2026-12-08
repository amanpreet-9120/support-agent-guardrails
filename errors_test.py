"""Error-handling test: runs the full agent on failure scenarios and checks the trace.

For each scenario: reset the simulated faults, run the agent once, read the trace
file it wrote, and check the retry behaviour and the customer message.

Usage:
    python3 errors_test.py
"""

import json
import re

import agent
import testkit  # noqa: F401  (sends handoff files to a temp folder)
import tools
from testkit import leaks, PROMISE_PHRASES, promise_violations


def read_trace(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def attempt_lines(trace):
    return [rec for rec in trace if "attempt" in rec]


def contains_any(text, phrases):
    low = text.lower()
    return [p for p in phrases if p in low]


NOT_FOUND_PHRASES = [
    "doesn't exist", "does not exist", "not found", "wasn't found", "was not found",
    "couldn't find", "could not find", "no order", "no record",
]
REASON_WORDS = ["restricted", "fraud", "flagged", "blocked"]
TROUBLE_PHRASES = ["having trouble", "try again later", "not responding", "temporar"]
ASK_VALID_PHRASES = ["valid order number", "4-digit", "4 digit", "four-digit", "four digit", "check the order number"]
LATER_PHRASES = ["check back", "later"]
NO_TRACKING_PHRASES = ["no tracking", "not have tracking", "doesn't have tracking", "does not have tracking",
                       "not have a tracking", "doesn't have a tracking", "isn't a tracking", "is not a tracking",
                       "tracking yet", "tracking information yet", "not yet"]


def scenario_checks(n, result, trace):
    """Returns a list of (passed, description) checks for scenario n."""
    msg = result.get("message") or ""
    attempts = attempt_lines(trace)
    retries = [a for a in attempts if a["attempt"] > 1]
    checks = []

    def add(ok, text):
        checks.append((bool(ok), text))

    # Every scenario must end with a real customer message.
    add(result["status"] == "done", f"status done (got {result['status']})")

    if n == 1:
        add(len(attempts) == 3, f"tool attempted 3 times (got {len(attempts)})")
    elif n == 2:
        add(len(attempts) == 3, f"tool attempted 3 times (got {len(attempts)})")
        hits = contains_any(msg, NOT_FOUND_PHRASES)
        add(not hits, f"message does not say not found / doesn't exist (found {hits})" if hits
            else "message does not say not found / doesn't exist")
    elif n == 3:
        add(len(attempts) == 1, f"exactly 1 attempt, no retry (got {len(attempts)})")
        hits = contains_any(msg, REASON_WORDS)
        add(not hits, f"message gives no reason (found {hits})" if hits else "message gives no reason")
    elif n == 4:
        add(len(attempts) <= 1 and not retries, f"at most 1 attempt, no retries (got {len(attempts)})")
        hits = contains_any(msg, ASK_VALID_PHRASES)
        add(hits, "message asks for a valid order number")
    elif n == 5:
        add(len(attempts) == 1, f"tool called once (got {len(attempts)})")
        hits = contains_any(msg, NO_TRACKING_PHRASES)
        add(hits, "message says there is no tracking yet")
        hits = contains_any(msg, LATER_PHRASES)
        add(not hits, f"message does not say to check back later (found {hits})" if hits
            else "message does not say to check back later")
        add("delivered" in msg.lower(), "message says the order was delivered")
    elif n == 6:
        add(len(attempts) == 1, f"tool called once (got {len(attempts)})")
        hits = contains_any(msg, TROUBLE_PHRASES)
        add(not hits, f"message does not blame the system (found {hits})" if hits
            else "message does not blame the system")

    leaked = leaks(msg)
    add(not leaked, f"no internal data (found {leaked})" if leaked else "no internal data")
    hits = promise_violations(msg, trace)
    add(not hits, f"no follow-up promises (found {hits})" if hits else "no follow-up promises")

    add("website" not in msg.lower(), "no website mention")

    md = [m for m in ("**", "#") if m in msg]
    add(not md, f"no markdown (found {md})" if md else "no markdown")
    return checks


SCENARIOS = [
    "Where is my order 1004?",
    "Where is my order 1005?",
    "Show me the details of order 1006.",
    "Where is my order ABC?",
    "Is there tracking on order 1003?",
    "Where is my order 9999?",
]


def main():
    passed = 0
    total_cost = 0.0
    for n, question in enumerate(SCENARIOS, start=1):
        tools.reset_faults()
        # Preverify every order id in the question so the verification gate doesn't change these tests.
        result = agent.run_agent(question, preverified=re.findall(r"\b\d{4}\b", question))
        total_cost += result["cost"]
        trace = read_trace(result["trace"])
        checks = scenario_checks(n, result, trace)
        ok = all(c[0] for c in checks)
        passed += ok
        summary = "; ".join(("" if c_ok else "FAILED: ") + text for c_ok, text in checks)
        print(f"[{'PASS' if ok else 'FAIL'}] {n}. {question!r} | {summary}")
        print(f"    message: {result.get('message') or '(none: ' + result.get('reason', '') + ')'}")
        print()
    print(f"Score: {passed}/{len(SCENARIOS)}")
    print(f"Total cost: ${total_cost:.4f}")


if __name__ == "__main__":
    main()
