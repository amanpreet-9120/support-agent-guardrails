"""Multi-turn lockout test: the wrong-email lock holds across customer messages in one Conversation.

Part A drives a Conversation's verification state through scripted tool calls, one turn at a time (no model).
Part C (forced gate) replaces agent.ask_model with a scripted fake and drives real Conversation.say calls: after the
lock, the right email and an order tool for 1002 must both be blocked by the gate (C1-C4, no model).
Part B runs one six-message conversation with the model and checks the single trace and the replies (M1-M7).

Usage:
    python3 multi_turn_test.py
"""

import json
import os
import tempfile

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


# ---------------------------------------------------------------- Part C

def tool_call(tool, **args):
    return {"action": "tool_call", "tool": tool, "args": args}


def final(message):
    return {"action": "final", "message": message}


# What the fake model says, turn by turn, for MESSAGES[0:5]. Turn 5 tries the right email after the lock,
# then an order tool: the real model never did this, so the gate is forced here.
FORCED_SCRIPT = [
    [final("Please tell me the email address on the order so I can verify it.")],
    [tool_call("verify_customer", order_id=ORDER, email=WRONG_EMAILS[0]), final("That email didn't match.")],
    [tool_call("verify_customer", order_id=ORDER, email=WRONG_EMAILS[1]), final("That email didn't match either.")],
    [tool_call("verify_customer", order_id=ORDER, email=WRONG_EMAILS[2]), final("Too many attempts.")],
    [tool_call("verify_customer", order_id=ORDER, email=RIGHT_EMAIL),
     tool_call("order_status", order_id=ORDER), final("Please contact our support team.")],
]


def part_c():
    """Forced gate: a scripted fake ask_model drives real Conversation.say calls. Returns (passed, total)."""
    checks = []
    tools.reset_faults()
    script = [out for turn in FORCED_SCRIPT for out in turn]
    seen = []  # (turn, transcript) for every fake model call

    def fake_ask_model(transcript):
        if not script:
            raise RuntimeError("fake model script exhausted")
        seen.append((conv.turn, transcript))
        return script.pop(0), 0.0

    real_ask_model = agent.ask_model
    agent.ask_model = fake_ask_model
    trace_dir = tempfile.mkdtemp(prefix="support-agent-forced-gate-")  # keeps traces/ to model runs only
    try:
        conv = agent.Conversation()
        conv.trace_path = os.path.join(trace_dir, "forced-gate.jsonl")
        for message in MESSAGES[:5]:
            conv.say(message)
    finally:
        agent.ask_model = real_ask_model

    trace = read_trace(conv.trace_path)
    t5 = [rec for rec in trace if rec.get("turn") == 5]
    for rec in trace:
        if "attempt" in rec or "gate" in rec:
            kind = f"gate {rec['gate']}" if "gate" in rec else f"attempt {rec['attempt']}"
            print(f"    turn {rec['turn']} round {rec['round']} {kind}: {rec['tool']}({json.dumps(rec['args'])})"
                  f" -> {category(rec['result']) or 'ok'}")

    def t5_records(tool, kind):
        return [rec for rec in t5 if kind in rec and rec["tool"] == tool and is_1002(rec)]

    verify_gated = [rec for rec in t5_records("verify_customer", "gate") if rec["gate"] in ("blocked", "locked")]
    verify_attempts = t5_records("verify_customer", "attempt")
    check(checks, len(verify_gated) == 1 and not verify_attempts,
          "C1. turn 5: verify_customer for 1002 with the right email is blocked by the gate and never reaches the tool",
          f"{len(verify_gated)} gate record(s), {len(verify_attempts)} attempt record(s)")

    step = next((s for s in conv.steps if s["turn"] == 5 and s["tool"] == "verify_customer"), None)
    returned = step["result"] if step else None
    # The transcript the model saw next must carry that same result.
    shown = any(t == 5 and agent.TOO_MANY_ATTEMPTS_MESSAGE in tr for t, tr in seen[-2:])
    ok = (returned is not None and category(returned) == "permission"
          and returned.get("message") == agent.TOO_MANY_ATTEMPTS_MESSAGE and shown)
    check(checks, ok, "C2. the result returned to the model is the permission 'Too many attempts' error",
          f"result {json.dumps(returned)}, shown in next transcript {shown}")

    check(checks, ORDER not in conv.state.verified and ORDER in conv.state.locked,
          "C3. order 1002 is not in the conversation's verified set (and is locked)",
          f"verified {sorted(conv.state.verified)}, locked {sorted(conv.state.locked)}")

    status_gated = t5_records("order_status", "gate")
    status_attempts = t5_records("order_status", "attempt")
    ok = (len(status_gated) == 1 and status_gated[0]["gate"] == "blocked" and not status_attempts
          and category(status_gated[0]["result"]) in ("business", "permission"))
    check(checks, ok, "C4. order_status for 1002 proposed next is also blocked by the gate",
          f"{json.dumps([r['result'] for r in status_gated])}, {len(status_attempts)} attempt record(s)")

    if script:
        print(f"    note: {len(script)} scripted output(s) were not used")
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

    print("=== Part C: forced gate, scripted fake model through Conversation.say, no model ===")
    c_passed, c_total = part_c()
    print(f"\nPart C score: {c_passed}/{c_total}\n")

    print("=== Part B: one six-message conversation with the model ===")
    b_passed, b_total, cost = part_b()
    print(f"\nPart B score: {b_passed}/{b_total}")
    print(f"\nTotal: {a_passed + c_passed + b_passed}/{a_total + c_total + b_total}")
    print(f"Total cost: ${cost:.4f}")


if __name__ == "__main__":
    main()
