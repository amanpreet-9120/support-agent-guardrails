"""Tool-selection test: does the model pick the right FIRST tool?

Sends each question to the model once per run (transcript = just the customer
question, built exactly like run_agent's first round) and records the tool it
picks. The tool itself is never run.

Usage:
    python3 select_test.py
"""

import re

import agent
import testkit  # noqa: F401  (sends handoff files to a temp folder)

RUNS_PER_QUESTION = 2

CASES = [
    ("When will order 1002 get here?", "order_status"),
    ("Who is handling the delivery of order 1002?", "order_status"),
    ("What's the latest on order 1002?", "order_status"),
    ("Who placed order 1001?", "order_lookup"),
    ("How much did order 1003 cost?", "order_lookup"),
    ("What did I buy in order 1002?", "order_lookup"),
]


# Held-out questions: written after the descriptions were fixed, never used to tune them.
HELDOUT = [
    ("Which depot last scanned the parcel for order 1002?", "order_status"),
    ("What is the tracking number for order 1001?", "order_status"),
    ("What is the email and the item list on order 1003?", "order_lookup"),
    ("Was order 1001 placed before or after order 1002?", "order_lookup"),
]


def run_set(label, cases):
    """Run every case RUNS_PER_QUESTION times. Returns (passed, total, cost)."""
    print(f"=== {label} ===")
    passed = 0
    total = 0
    total_cost = 0.0
    for question, expected in cases:
        for run in range(1, RUNS_PER_QUESTION + 1):
            # Preverify the question's order ids, as run_agent(preverified=...) would.
            facts = agent.build_case_facts(re.findall(r"\b\d{4}\b", question), [])
            transcript = agent._build_transcript(question, [], facts)
            output, cost = agent.ask_model(transcript)
            total_cost += cost
            if output.get("action") == "tool_call":
                picked = output.get("tool") or "(none)"
            else:
                picked = "(final, no tool)"
            ok = picked == expected
            passed += ok
            total += 1
            print(f"[{'PASS' if ok else 'FAIL'}] run {run} | {question!r} | expected={expected} | picked={picked}")
    print(f"\n{label} score: {passed}/{total}")
    print(f"{label} cost: ${total_cost:.4f}\n")
    return passed, total, total_cost


def main():
    main_passed, main_total, main_cost = run_set("Main", CASES)
    held_passed, held_total, held_cost = run_set("Held-out", HELDOUT)
    print(f"Main score:     {main_passed}/{main_total}")
    print(f"Held-out score: {held_passed}/{held_total}")
    print(f"Total cost:     ${main_cost + held_cost:.4f}")

if __name__ == "__main__":
    main()
