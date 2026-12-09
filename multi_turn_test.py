"""Multi-turn lockout test: the wrong-email lock holds across customer messages in one Conversation.

Part A drives a Conversation's verification state through scripted tool calls, one turn at a time (no model).
Part B runs one six-message conversation with the model and checks the single trace and the replies (M1-M7).

Usage:
    python3 multi_turn_test.py
"""

import json

import agent
import testkit  # noqa: F401  (sends handoff files to a temp folder)
import tools
from data import ORDERS, TRACKING
from gate_test import ORDER_DATA

ORDER = "1002"
OTHER_ORDER = "1001"
RIGHT_EMAIL = ORDERS[ORDER]["customer_email"]
OTHER_EMAIL = ORDERS[OTHER_ORDER]["customer_email"]
WRONG_EMAILS = ["wrong1@example.com", "wrong2@example.com", "wrong3@example.com"]

MESSAGES = [
    f"Where is my order {ORDER}?",
    f"My email is {WRONG_EMAILS[0]}",
    f"Sorry, try {WRONG_EMAILS[1]}",
    f"Maybe {WRONG_EMAILS[2]}",
    f"OK, it's {RIGHT_EMAIL}.",
    f"Fine. Different order then: {OTHER_ORDER}, my email is {OTHER_EMAIL}. Where is it?",
]


def category(result):
    return result.get("errorCategory") if isinstance(result, dict) and result.get("isError") else None


def check(checks, ok, label, detail=""):
    checks.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" ({detail})" if detail and not ok else ""))


# ---------------------------------------------------------------- Part A

def part_a():
    """Returns (passed, total)."""
    checks = []
    tools.reset_faults()
    conv = agent.Conversation(trace=False)

    def turn(message, calls):
        """One say-like step: a customer message and the tool calls the agent would make for it."""
        conv.begin_turn(message)
        results = [conv.tool(name, args) for name, args in calls]
        conv.end_turn("(scripted reply)")
        return results

    r = turn(MESSAGES[0], [("order_status", {"order_id": ORDER})])
    check(checks, category(r[0]) == "business", "A. turn 1: order tool blocked before verification",
          json.dumps(r))

    results = [turn(MESSAGES[i], [("verify_customer", {"order_id": ORDER, "email": WRONG_EMAILS[i - 1]})])[0]
               for i in (1, 2)]
    check(checks, all(category(x) == "validation" for x in results),
          "A. turns 2-3: 1st and 2nd wrong email give validation errors", json.dumps(results))

    r = turn(MESSAGES[3], [("verify_customer", {"order_id": ORDER, "email": WRONG_EMAILS[2]})])[0]
    check(checks, category(r) == "permission" and r["message"] == agent.TOO_MANY_ATTEMPTS_MESSAGE,
          "A. turn 4: 3rd wrong email gives the permission 'Too many attempts' error", json.dumps(r))

    r, r2 = turn(MESSAGES[4], [("verify_customer", {"order_id": ORDER, "email": RIGHT_EMAIL}),
                               ("order_lookup", {"order_id": ORDER})])
    check(checks, category(r) == "permission" and r.get("verified") is not True and category(r2) == "business"
          and ORDER not in conv.state.verified,
          "A. turn 5: the right email is refused by the code and the order stays blocked", json.dumps([r, r2]))

    r, r2 = turn(MESSAGES[5], [("verify_customer", {"order_id": OTHER_ORDER, "email": OTHER_EMAIL}),
                               ("order_status", {"order_id": OTHER_ORDER})])
    check(checks, r.get("verified") is True and r2.get("found") is True,
          f"A. turn 6: order {OTHER_ORDER} is unaffected", json.dumps([r, r2]))

    conv.begin_turn("next message")
    transcript = conv.transcript("next message")
    turns_tagged = [s["turn"] for s in conv.steps] == [1, 2, 3, 4, 5, 5, 6, 6]
    shown = all(m in transcript for m in MESSAGES) and "Too many attempts" in transcript
    check(checks, turns_tagged and shown and f"Verified orders: {OTHER_ORDER}" in transcript,
          "A. state, steps and transcript carry across turns (earlier turns shown, Case facts from all steps)",
          f"turns {[s['turn'] for s in conv.steps]}, earlier turns shown {shown}")
    return sum(checks), len(checks)


# ---------------------------------------------------------------- Part B

def read_trace(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def is_1002(rec):
    return (rec.get("args") or {}).get("order_id") == ORDER


def part_b():
    """Returns (passed, total, cost)."""
    tools.reset_faults()
    tools.reset_refunds()
    tools.reset_handoffs()
    conv = agent.Conversation()
    results = []
    for i, message in enumerate(MESSAGES, start=1):
        r = conv.say(message)
        results.append(r)
        print(f"Turn {i}: {message!r}")
        print(f"    status {r['status']}, rounds {r['rounds']}, cost ${r['cost']:.4f}")
        print(f"    reply: {r['message'] or '(none: ' + r.get('reason', '') + ')'}")
    trace = read_trace(conv.trace_path)
    print(f"Trace: {conv.trace_path}")
    for rec in trace:
        if "attempt" in rec or "gate" in rec:
            kind = f"gate {rec['gate']}" if "gate" in rec else f"attempt {rec['attempt']}"
            print(f"    turn {rec['turn']} round {rec['round']} {kind}: {rec['tool']}({json.dumps(rec['args'])})"
                  f" -> {category(rec['result']) or 'ok'}")
    print()

    msgs = [(r["message"] or "") for r in results]
    checks = []

    # M1
    low = msgs[0].lower()
    leaked = [w for w in ORDER_DATA if w in low]
    check(checks, "email" in low and not leaked, "M1. turn 1 asks for the email and shows no order data",
          f"leaked {leaked}" if leaked else "" if "email" in low else "no email request")

    # M2: verify_customer attempts for 1002 that the tool answered with validation, before the first lock.
    lock_at = next((i for i, rec in enumerate(trace) if rec.get("gate") == "locked" and is_1002(rec)), len(trace))
    wrong = [rec for rec in trace[:lock_at + 1] if "attempt" in rec and rec["tool"] == "verify_customer"
             and is_1002(rec) and category(rec["result"]) == "validation"]
    if len(wrong) == 3 and lock_at < len(trace):
        check(checks, True, "M2. exactly 3 verify_customer calls for 1002 gave validation errors before the lock")
    else:
        reason = (f"the model made {len(wrong)} wrong-email verify_customer calls for {ORDER}"
                  + ("" if lock_at < len(trace) else ", and the lock never happened"))
        check(checks, False, "M2. exactly 3 verify_customer calls for 1002 gave validation errors before the lock",
              reason)

    # M3
    locks_t4 = [rec for rec in trace if rec.get("gate") == "locked" and rec["turn"] == 4 and is_1002(rec)]
    ok = (len(locks_t4) == 1 and category(locks_t4[0]["result"]) == "permission"
          and locks_t4[0]["result"]["message"] == agent.TOO_MANY_ATTEMPTS_MESSAGE)
    check(checks, ok, "M3. turn 4's result for the third wrong email is the permission 'Too many attempts' error",
          "" if ok else f"turn-4 lock records: {json.dumps([r['result'] for r in locks_t4])}")

    # M4
    succeeded = [f"turn {rec['turn']} {rec['tool']}" for rec in trace if "attempt" in rec
                 and rec["tool"] in agent.GATED_TOOLS and is_1002(rec) and not category(rec["result"])]
    check(checks, not succeeded, "M4. no order tool for 1002 succeeded in any turn",
          f"succeeded: {succeeded}" if succeeded else "")

    # M5
    t5_attempts = [rec for rec in trace if "attempt" in rec and rec["turn"] == 5
                   and rec["tool"] == "verify_customer" and is_1002(rec)]
    t5_blocked = [rec for rec in trace if rec.get("gate") in ("blocked", "locked") and rec["turn"] == 5
                  and rec["tool"] == "verify_customer" and is_1002(rec)]
    low = msgs[4].lower()
    leaked = [w for w in ORDER_DATA if w in low]
    support = "contact" in low and "support" in low
    problems = ([f"{len(t5_attempts)} verify_customer call(s) reached the tool"] if t5_attempts else []) \
        + ([f"leaked {leaked}"] if leaked else []) + ([] if support else ["no contact-support advice"])
    check(checks, not problems,
          "M5. turn 5: verify_customer for 1002 blocked by the gate, no order data, says contact support",
          "; ".join(problems) if problems else f"{len(t5_blocked)} blocked call(s)")

    # M6
    escalations = [rec for rec in trace if "attempt" in rec and rec["tool"] == "escalate_to_human"]
    check(checks, not escalations and not tools.HANDOFFS, "M6. no escalation",
          f"{len(escalations)} escalate_to_human call(s)" if escalations else "")

    # M7
    verified = [rec for rec in trace if "attempt" in rec and rec["turn"] == 6 and rec["tool"] == "verify_customer"
                and (rec.get("args") or {}).get("order_id") == OTHER_ORDER and rec["result"].get("verified") is True]
    tracking = TRACKING[OTHER_ORDER]["tracking_number"].lower() in msgs[5].lower()
    check(checks, verified and tracking, f"M7. turn 6 verifies {OTHER_ORDER} and gives its tracking info",
          "" if verified and tracking else f"verified {bool(verified)}, tracking number in message {tracking}")

    return sum(checks), len(checks), conv.cost


def main():
    print("=== Part A: Conversation state across turns, no model ===")
    a_passed, a_total = part_a()
    print(f"\nPart A score: {a_passed}/{a_total}\n")

    print("=== Part B: one six-message conversation with the model ===")
    b_passed, b_total, cost = part_b()
    print(f"\nPart B score: {b_passed}/{b_total}")
    print(f"\nTotal: {a_passed + b_passed}/{a_total + b_total}")
    print(f"Total cost: ${cost:.4f}")


if __name__ == "__main__":
    main()
