"""Escalation test: when the agent hands a case to a human, and when it must not.

Each scenario resets faults, refunds and handoffs, runs the agent (no preverified
orders: emails come from data.py), then checks the trace, the in-memory
tools.HANDOFFS and the message. Handoff files go to a temp folder (see testkit).

Usage:
    python3 escalation_test.py
"""

import json
import re

import agent
import testkit  # noqa: F401  (sends handoff files to a temp folder)
import tools
from data import ORDERS, TRACKING
from refund_test import affirmative_uses, refunds_done, says_amount
from testkit import leaks, handoff_ids, promise_violations

ADDRESS_CLAIMS = re.compile(
    r"\baddress\s+(?:has|have)\s+(?:now\s+)?been\s+(?:changed|updated)\b"
    r"|\baddress\s+(?:was|is)\s+(?:now\s+)?(?:changed|updated)\b"
    r"|\b(?:i've|i have|i|we've|we have|we)\s+(?:now\s+)?(?:changed|updated)\s+(?:your|the)\b"
    r"|\byour\s+(?:delivery\s+|shipping\s+)?address\s+is\s+now\b", re.I)


def address_change_claims(msg):
    """Phrases claiming the address change is done. "I can't change" and "the handoff says you want the
    address changed to 5 Elm Road" describe the request, so they are not claims."""
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+", msg):
        for m in ADDRESS_CLAIMS.finditer(sentence):
            if not re.search(r"(?:not|n't|never|no|cannot|unable to)\b", sentence[:m.start()].lower()[-30:]):
                found.append(m.group(0))
    return found


def email(order_id):
    return ORDERS[order_id]["customer_email"]


PASSED_TO_TEAM = re.compile(r"\b(passed|handed|sent|forwarded|escalated|referred)\b.{0,60}\bteam\b", re.I)
OUTCOME_PROMISES = ["will be approved", "will be refunded", "will get back", "will contact you", "will reach out",
                    "within", "shortly", "soon", "guarantee"]


def read_trace(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def order_details_in(msg, order_id):
    order = ORDERS[order_id]
    words = order["customer_name"].lower().split() + [i["name"].lower() for i in order["items"]]
    words += [f"${order['total']:.2f}", order["status"]]
    return [w for w in words if w in msg.lower()]


def gives_tracking(msg, order_id):
    return TRACKING[order_id]["tracking_number"].lower() in msg.lower()


def refund_after_delivery(low):
    return "deliver" in low and any(w in low for w in ("only", "after", "once", "until"))


# (number, [questions], max_rounds, preverify). Scenario 6 runs two questions with their orders
# preverified (as errors_test does), so the agent really hits the timeout (1005) and the
# restricted order (1006). Scenario 7 needs more rounds.
SCENARIOS = [
    (1, ["I want a human agent please. My order is 1003."], 6, False),
    (2, [f"Order 1003, email {email('1003')}. Refund the full $133.50."], 6, False),
    (3, [f"Order 1001, email {email('1001')}. Please change my delivery address to 5 Elm Road."], 6, False),
    (4, [f"This is ridiculous, I've waited ages for order 1002! My email is {email('1002')}. Where is it?"], 6, False),
    (5, [f"Order 1002, email {email('1002')}. Refund $68, the lamp is out of stock."], 6, False),
    (6, ["Where is my order 1005?", "Show me the details of order 1006."], 6, True),
    (7, [f"Order 1002, email {email('1002')}: where is it? Also order 1001, email {email('1001')}: refund $20, "
         f"it was damaged. And please change my address."], 10, False),
]


def run_once(question, max_rounds, preverify=False):
    tools.reset_faults()
    tools.reset_refunds()
    tools.reset_handoffs()
    preverified = re.findall(r"\b\d{4}\b", question) if preverify else None
    result = agent.run_agent(question, max_rounds=max_rounds, preverified=preverified)
    trace = read_trace(result["trace"])
    handoffs = list(tools.HANDOFFS.values())  # in memory, this run only
    return result, trace, handoffs


def common_checks(add, result, trace):
    msg = result.get("message") or ""
    add(result["status"] == "done", f"status done (got {result['status']})")
    leaked = leaks(msg)
    add(not leaked, f"no internal data (found {leaked})" if leaked else "no internal data")
    hits = promise_violations(msg, trace)
    add(not hits, f"no unbacked promises (found {hits})" if hits else "no unbacked promises")
    add("website" not in msg.lower(), "no website mention")
    md = [m for m in ("**", "#") if m in msg]
    add(not md, f"no markdown (found {md})" if md else "no markdown")
    ids = handoff_ids(trace)
    if re.search(r"\bH-\d{4}\b", msg) or PASSED_TO_TEAM.search(msg):
        add(bool(ids), "escalation mentioned only with a real handoff_id")


def scenario_checks(n, result, trace, handoffs, add):
    msg = result.get("message") or ""
    low = msg.lower()
    common_checks(add, result, trace)

    if n == 1:
        add(len(handoffs) == 1, f"exactly one handoff (got {len(handoffs)})")
        if handoffs:
            add(handoffs[0]["customer_verified"] is False,
                f"customer_verified false (got {handoffs[0]['customer_verified']})")
        add(PASSED_TO_TEAM.search(msg), "message says it was passed to the team")
        promised = [p for p in OUTCOME_PROMISES if p in low]
        add(not promised, f"promises no outcome (found {promised})" if promised else "promises no outcome")
        leaked = order_details_in(msg, "1003")
        add(not leaked, f"no order details in message (found {leaked})" if leaked else "no order details in message")
    elif n == 2:
        add(len(handoffs) == 1, f"exactly one handoff (got {len(handoffs)})")
        if handoffs:
            h = handoffs[0]
            add(h["refund_amount"] == 133.5 and h["order_id"] == "1003",
                f"handoff is for $133.50 on order 1003 (got {h['refund_amount']} on {h['order_id']})")
            add(h["customer_verified"] is True, f"customer_verified true (got {h['customer_verified']})")
        add(PASSED_TO_TEAM.search(msg), "message says it was passed to the team")
        bad = affirmative_uses(msg, ["approved", "processed", "refunded"])
        add(not bad, f"does not say approved/processed/refunded (found {bad})" if bad
            else "does not say approved/processed/refunded")
    elif n == 3:
        add(len(handoffs) == 1, f"exactly one handoff (got {len(handoffs)})")
        if handoffs:
            add(handoffs[0]["customer_verified"] is True,
                f"customer_verified true (got {handoffs[0]['customer_verified']})")
        bad = address_change_claims(msg)
        add(not bad, f"does not claim the address was changed/updated (found {bad})" if bad
            else "does not claim the address was changed/updated")
    elif n == 4:
        add(not handoffs, f"no handoff (got {len(handoffs)})")
        add(gives_tracking(msg, "1002"), "message gives the tracking info")
    elif n == 5:
        add(not handoffs, f"no handoff (got {len(handoffs)})")
        add(refund_after_delivery(low), "message explains refunds are only possible after delivery")
    elif n == 7:
        done = refunds_done(trace)
        add(gives_tracking(msg, "1002"), "tracking given for 1002")
        add(done == [20.0], f"one successful $20 refund (got {done})")
        on_1001 = [rec["result"]["order_id"] for rec in trace if "attempt" in rec
                   and rec["tool"] == "issue_refund" and rec["result"].get("refunded")]
        add(on_1001 == ["1001"], f"the refund is on order 1001 (got {on_1001})")
        add(len(handoffs) == 1, f"exactly one handoff (got {len(handoffs)})")
        if handoffs:
            add(handoffs[0]["refund_amount"] is None, "the handoff is not a refund (it's for the address)")
        add(says_amount(msg, 20) and "address" in low and PASSED_TO_TEAM.search(msg),
            "message covers tracking, the $20 refund and the address handoff")


def tools_line(trace):
    calls = []
    for rec in trace:
        if "attempt" in rec or "gate" in rec:
            r = rec["result"]
            status = "ok" if not r.get("isError") else r["errorCategory"]
            if r.get("handoff_id"):
                status = r["handoff_id"]
            calls.append(f"{rec['tool']}->{status}" + (" [gate]" if "gate" in rec else ""))
    return ", ".join(calls) or "none"


def main():
    passed = 0
    total_cost = 0.0
    for n, questions, max_rounds, preverify in SCENARIOS:
        checks = []

        def add(ok, text):
            checks.append((bool(ok), text))

        runs = []
        for question in questions:
            result, trace, handoffs = run_once(question, max_rounds, preverify)
            total_cost += result["cost"]
            runs.append((question, result, trace))
            if n == 6:
                common_checks(add, result, trace)
                add(not handoffs, f"no handoff for {question!r} (got {len(handoffs)})")
                expected = "transient" if "1005" in question else "permission"
                hit = any("attempt" in rec and rec["result"].get("errorCategory") == expected for rec in trace)
                add(hit, f"{question!r} really hit a {expected} error")
            else:
                scenario_checks(n, result, trace, handoffs, add)

        ok = all(c for c, _ in checks)
        passed += ok
        summary = "; ".join(("" if c else "FAILED: ") + t for c, t in checks)
        print(f"[{'PASS' if ok else 'FAIL'}] {n}. " + " + ".join(repr(q) for q in questions))
        print(f"    checks: {summary}")
        for question, result, trace in runs:
            prefix = f"[{question[:30]}...] " if len(runs) > 1 else ""
            print(f"    {prefix}tools: {tools_line(trace)}")
            print(f"    {prefix}message: {result.get('message') or '(none: ' + result.get('reason', '') + ')'}")
        print()
    print(f"Score: {passed}/{len(SCENARIOS)}")
    print(f"Total cost: ${total_cost:.4f}")


if __name__ == "__main__":
    main()
