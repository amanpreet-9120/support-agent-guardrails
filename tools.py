"""Read-only tools the store support agent can call.

Every tool returns a dict and never raises.

- Success: {"isError": False, "found": True, ...data}
- Valid id, but nothing there: {"isError": False, "found": False, "message": ...}
  (an order that doesn't exist, or an order with no tracking, is an answer, not an error)
- Error: {"isError": True, "errorCategory": ..., "isRetryable": ..., "message": ...}
  errorCategory is transient, validation, permission or business; only transient is retryable.
  The message is short and safe to show a customer.
"""

import json
import os
import re
from datetime import datetime, timezone

from data import ORDERS, STOCK, TRACKING

FREE_SHIPPING_THRESHOLD = 75.00
FLAT_SHIPPING = 6.50

# Legacy status codes and their meaning. The single table used both by the tools' own rules
# (via _status_of) and by the normalisation layer in agent.py.
STATUS_CODES = {"SHP": "shipped", "DLV": "delivered", "PRC": "processing"}

ERROR_CATEGORIES = ("transient", "validation", "permission", "business")

# Simulated backend failures for order_lookup and order_status (keyed by order id).
#   fail_first: number of calls that fail before the call works; None = always fails.
FAULTS = {
    "1004": {"category": "transient", "fail_first": 2},
    "1005": {"category": "transient", "fail_first": None},
    "1006": {"category": "permission", "fail_first": None},
}
_fault_calls = {}  # (tool name, order id) -> calls seen so far

# Refund policy. Enforced only here in code; never shown to the model.
AUTO_REFUND_LIMIT = 100.00  # most that may be refunded automatically on one order, in total
REFUND_REVIEW_MESSAGE = "This refund needs review by a human agent and can't be approved automatically."
_refunded = {}        # order id -> total refunded so far, in cents
_refund_counter = [0]  # last refund number issued
_refund_log = []       # every refund issued: refund_id, order_id, amount, reason


def reset_faults():
    """Forget how many times each faulty order has been called."""
    _fault_calls.clear()


# Handoffs to a human agent: kept in memory and written to handoffs/H-0001.json etc.
HANDOFF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handoffs")
HANDOFFS = {}  # handoff_id -> record


def reset_handoffs():
    """Forget the handoffs kept in memory. Files already written stay, so numbers never repeat."""
    HANDOFFS.clear()


def reset_refunds():
    """Forget every refund issued so far."""
    _refunded.clear()
    _refund_counter[0] = 0
    _refund_log.clear()


def _status_of(order):
    """The order's status as a word, never a raw legacy code. Business rules must use this."""
    return STATUS_CODES.get(order["status"], order["status"])


def _error(category, message):
    assert category in ERROR_CATEGORIES, category
    return {
        "isError": True,
        "errorCategory": category,
        "isRetryable": category == "transient",
        "message": message,
    }


def _not_found(message):
    return {"isError": False, "found": False, "message": message}


def _found(data):
    return {"isError": False, "found": True, **data}


def _check_order_id(order_id):
    """Returns a validation error, or None if the id is exactly 4 digits."""
    if not isinstance(order_id, str) or not re.fullmatch(r"[0-9]{4}", order_id):
        return _error("validation", "Order numbers are exactly 4 digits, for example 1001. Please check the number.")
    return None


def _simulated_fault(tool_name, order_id):
    """Returns an error if this call should fail (see FAULTS), else None."""
    fault = FAULTS.get(order_id)
    if fault is None:
        return None
    key = (tool_name, order_id)
    _fault_calls[key] = _fault_calls.get(key, 0) + 1
    if fault["fail_first"] is not None and _fault_calls[key] > fault["fail_first"]:
        return None
    if fault["category"] == "transient":
        return _error("transient", "Our order system is not responding right now. Please try again in a moment.")
    return _error("permission", "This order can't be accessed right now.")


def get_order(order_id: str) -> dict:
    problem = _check_order_id(order_id) or _simulated_fault("order_lookup", order_id)
    if problem:
        return problem
    order = ORDERS.get(order_id)
    if order is None:
        return _not_found(f"There is no order with number {order_id}.")
    # Copy so callers cannot change the stored data.
    result = dict(order)
    result["items"] = [dict(item) for item in order["items"]]
    return _found({"order_id": order_id, **result})


def check_stock(sku: str) -> dict:
    if not isinstance(sku, str) or not sku.strip():
        return _error("validation", "A product code is needed, for example MUG-001.")
    if sku not in STOCK:
        return _not_found(f"There is no product with code {sku}.")
    return _found({"sku": sku, "in_stock": STOCK[sku]})


def shipping_cost(order_id: str) -> dict:
    problem = _check_order_id(order_id)
    if problem:
        return problem
    order = ORDERS.get(order_id)
    if order is None:
        return _not_found(f"There is no order with number {order_id}.")
    shipping = 0.0 if order["total"] >= FREE_SHIPPING_THRESHOLD else FLAT_SHIPPING
    return _found({"order_id": order_id, "shipping": shipping})


def track_shipment(order_id: str) -> dict:
    problem = _check_order_id(order_id) or _simulated_fault("order_status", order_id)
    if problem:
        return problem
    if order_id not in ORDERS:
        return _not_found(f"There is no order with number {order_id}.")
    record = TRACKING.get(order_id)
    if record is None:
        order = ORDERS[order_id]
        if order["delivered_on"]:
            detail = f"The order was delivered on {order['delivered_on']}."
        else:
            detail = f"The order status is {_status_of(order)}."
        result = _not_found(f"Order {order_id} has no tracking record. {detail}")
        result["order_status"] = _status_of(order)
        result["delivered_on"] = order["delivered_on"]
        return result
    return _found({"order_id": order_id, **record})


EMAIL_MISMATCH_MESSAGE = "That email doesn't match our records for this order. Please check it and try again."


def _normalise_email(email):
    return "".join(email.split()).lower()


def verify_customer(order_id: str, email: str) -> dict:
    """Checks the email the customer gave against the order. Never returns the stored email."""
    problem = _check_order_id(order_id)
    if problem:
        return problem
    if not isinstance(email, str) or not email.strip():
        return _error("validation", "An email address is needed to verify the order.")
    order = ORDERS.get(order_id)
    if order is None:
        return _not_found(f"There is no order with number {order_id}.")
    if _normalise_email(email) != _normalise_email(order["customer_email"]):
        return _error("validation", EMAIL_MISMATCH_MESSAGE)
    return _found({"order_id": order_id, "verified": True})


def _to_cents(amount):
    """Returns the amount in whole cents, or None if it isn't a positive dollar amount."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return None
    if not amount > 0 or amount != amount or amount == float("inf"):
        return None
    cents = round(amount * 100)
    if abs(cents - amount * 100) > 1e-6:  # more than 2 decimal places
        return None
    return cents


def issue_refund(order_id: str, amount: float, reason: str = None) -> dict:
    problem = _check_order_id(order_id)
    if problem:
        return problem
    cents = _to_cents(amount)
    if cents is None:
        return _error("validation", "The refund amount must be a number of dollars above 0, for example 12.50.")
    if reason is not None and not isinstance(reason, str):
        return _error("validation", "The refund reason must be text, or left out.")
    reason = reason.strip() if reason and reason.strip() else "not given"
    order = ORDERS.get(order_id)
    if order is None:
        return _not_found(f"There is no order with number {order_id}.")
    if _status_of(order) != "delivered":
        return _error("business", "Refunds are only possible after delivery.")

    already = _refunded.get(order_id, 0)
    total_cents = round(order["total"] * 100)
    if already + cents > total_cents:
        left = (total_cents - already) / 100
        return _error("business", f"That is more than can be refunded on this order. At most ${left:.2f} is left.")
    if already + cents > round(AUTO_REFUND_LIMIT * 100):
        return {**_error("business", REFUND_REVIEW_MESSAGE), "needsHuman": True}

    _refunded[order_id] = already + cents
    _refund_counter[0] += 1
    record = {
        "refund_id": f"R-{_refund_counter[0]:04d}",
        "order_id": order_id,
        "amount": cents / 100,
        "reason": reason,
    }
    _refund_log.append(record)
    return _found({"refunded": True, **record, "total_refunded": _refunded[order_id] / 100})


def _next_handoff_id():
    """One past the highest number in memory or on disk, so a new run never overwrites a file."""
    numbers = [int(h[2:]) for h in HANDOFFS]
    if os.path.isdir(HANDOFF_DIR):
        numbers += [int(m[1]) for f in os.listdir(HANDOFF_DIR) if (m := re.fullmatch(r"H-(\d{4})\.json", f))]
    return f"H-{max(numbers, default=0) + 1:04d}"


def escalate_to_human(issue: str, root_cause: str, recommended_action: str,
                      order_id: str = None, refund_amount: float = None, *, context=None) -> dict:
    """Creates a handoff record for a human agent.

    The model supplies only issue, root_cause, recommended_action, order_id and refund_amount.
    Everything else in the record is filled in here from the data and from `context`, which the
    agent passes in (verified_order_ids, case_facts); run_tool never accepts context from the model.
    """
    for name, text in (("issue", issue), ("root_cause", root_cause), ("recommended_action", recommended_action)):
        if not isinstance(text, str) or not text.strip():
            return _error("validation", f"A short {name.replace('_', ' ')} is needed to pass this to the team.")
    if order_id is not None:
        problem = _check_order_id(order_id)
        if problem:
            return problem
    if refund_amount is not None and _to_cents(refund_amount) is None:
        return _error("validation", "The refund amount must be a number of dollars above 0, for example 12.50.")

    context = context or {}
    order = ORDERS.get(order_id) if order_id else None
    handoff_id = _next_handoff_id()
    record = {
        "handoff_id": handoff_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # From the model:
        "issue": issue.strip(),
        "root_cause": root_cause.strip(),
        "recommended_action": recommended_action.strip(),
        "order_id": order_id,
        "refund_amount": _to_cents(refund_amount) / 100 if refund_amount is not None else None,
        # From the system, never the model (null when there is no order id or no such order):
        "customer_verified": (order_id in set(context.get("verified_order_ids", []))) if order_id else None,
        "customer_name": order["customer_name"] if order else None,
        "customer_email": order["customer_email"] if order else None,
        "order_status": _status_of(order) if order else None,
        "order_total": order["total"] if order else None,
        "refunds_already_issued": [dict(r) for r in _refund_log if r["order_id"] == order_id] if order else None,
        "case_facts": context.get("case_facts"),
    }
    os.makedirs(HANDOFF_DIR, exist_ok=True)
    with open(os.path.join(HANDOFF_DIR, f"{handoff_id}.json"), "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
    HANDOFFS[handoff_id] = record
    return {"isError": False, "escalated": True, "handoff_id": handoff_id}


TOOLS = [
    {
        "name": "order_lookup",
        "description": (
            "Returns the sales record of one order: customer name and email, the items bought (sku, name, qty, "
            "unit price), the order total, the order status (processing, shipped or delivered) and the dates it "
            "was placed and delivered. Needs an order_id, e.g. \"1001\". Use it for who bought what and how much. "
            "It does NOT have the carrier, tracking number, parcel scans or estimated delivery date: "
            "use order_status for those. If found is false, there is no order with that id."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "check_stock",
        "description": (
            "Returns how many units of one product are in stock. Needs a sku, e.g. \"LAMP-003\", "
            "not a product name or an order id. Use it to check whether a product is available. "
            "It says nothing about orders: use order_lookup for an order's items."
        ),
        "args": {"sku": "str"},
    },
    {
        "name": "shipping_cost",
        "description": (
            "Returns the shipping fee for one order, worked out from its total: free if the total is $75 or more, "
            "otherwise $6.50. Needs an order_id, e.g. \"1001\". Use it when asked what shipping an order "
            "costs. It does NOT give delivery times or tracking: use order_status for those."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "order_status",
        "description": (
            "Returns the delivery record of one order: carrier, tracking number, last parcel scan and estimated "
            "delivery date. Needs an order_id, e.g. \"1002\". Use it for where a parcel is, who is delivering it "
            "and when it will arrive. It does NOT have items, prices or customer details: use order_lookup for "
            "those. If found is false, the order has no tracking yet or does not exist; the message says which."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "verify_customer",
        "description": (
            "Checks that the person asking owns an order, by comparing the email they give with the email on "
            "the order. Needs an order_id, e.g. \"1002\", and the email the customer gave, e.g. "
            "\"name@example.com\". Returns verified true when they match. It must succeed for an order before "
            "order_lookup, order_status or shipping_cost will work for that order. If the email doesn't match it "
            "returns a validation error and never reveals the email on file. If found is false, there is no order "
            "with that id."
        ),
        "args": {"order_id": "str", "email": "str"},
    },
    {
        "name": "issue_refund",
        "description": (
            "Issues a refund on one order. Needs an order_id, e.g. \"1001\", the amount in dollars as a number, "
            "e.g. 12.50. The reason is optional: use the customer's own words, or leave it out if they gave "
            "none; never write one for them. The customer must be verified for the "
            "order first. Returns refunded true with a refund_id, the amount and the total refunded so far on the "
            "order. Refunds can be refused by policy; a refusal is an error with a message, and needsHuman true "
            "when it needs a human agent. If found is false, "
            "there is no order with that id."
        ),
        "args": {"order_id": "str", "amount": "number", "reason": "str (optional)"},
    },
    {
        "name": "escalate_to_human",
        "description": (
            "Passes the case to a human agent by creating a handoff record for the team. Needs: issue (what the "
            "customer wants, in a sentence), root_cause (why it can't be solved here, e.g. \"refund refused by "
            "policy\" or \"customer asked for a human\"), recommended_action (what the human agent should look "
            "at), and optionally order_id, e.g. \"1003\", and refund_amount, e.g. 133.50. The system adds the "
            "customer, order and refund details itself. Returns escalated true and a handoff_id. Use it when the "
            "customer asks for a human, when a refund result has needsHuman true, or when the customer wants something "
            "no tool can do (e.g. change an address or cancel an order). Do not use it because the customer sounds "
            "upset, for questions a tool can answer, or for system errors, permission errors or lockouts. It does "
            "not decide anything and promises no outcome or timing; it only hands the case over. Verification is "
            "not needed."
        ),
        "args": {"issue": "str", "root_cause": "str", "recommended_action": "str",
                 "order_id": "str (optional)", "refund_amount": "number (optional)"},
    },
]

_FUNCTIONS = {
    "order_lookup": get_order,
    "check_stock": check_stock,
    "shipping_cost": shipping_cost,
    "order_status": track_shipment,
    "verify_customer": verify_customer,
    "issue_refund": issue_refund,
    "escalate_to_human": escalate_to_human,
}

# Fields each tool may return to the model. Everything else is dropped in code (run_tool), so
# internal order fields never reach the model. The full raw order stays inside this module:
# verification, refund rules and handoffs still read ORDERS directly.
ENVELOPE_FIELDS = {"isError", "found", "message", "errorCategory", "isRetryable", "needsHuman"}
RESULT_ALLOWLIST = {
    "order_lookup": {"order_id", "customer_name", "status", "placed_on", "delivered_on", "items", "total"},
    # Tracking fields; when there is no tracking record, the order's status and delivered date instead.
    "order_status": {"order_id", "carrier", "tracking_number", "last_scan", "estimated_delivery",
                     "order_status", "delivered_on"},
    "check_stock": {"sku", "in_stock"},
    "shipping_cost": {"order_id", "shipping"},
    "verify_customer": {"order_id", "verified"},
    "issue_refund": {"refunded", "refund_id", "order_id", "amount", "reason", "total_refunded"},
    "escalate_to_human": {"escalated", "handoff_id"},
}


def _trim(name, result):
    """Returns (model-facing result, number of fields dropped)."""
    if not isinstance(result, dict):
        return result, 0
    allowed = ENVELOPE_FIELDS | RESULT_ALLOWLIST.get(name, set())
    kept = {k: v for k, v in result.items() if k in allowed}
    return kept, len(result) - len(kept)


# Tools that also receive the conversation context from the agent (never from the model).
_CONTEXT_TOOLS = {"escalate_to_human"}


def run_tool(name, args, context=None):
    """Call the named tool and return only its model-facing (allowlisted) fields. Never raises."""
    return run_tool_counted(name, args, context)[0]


def run_tool_counted(name, args, context=None):
    """Like run_tool, but returns (model-facing result, number of fields dropped by the allowlist)."""
    return _trim(name, _run_tool_raw(name, args, context))


def _run_tool_raw(name, args, context=None):
    """Call the named tool with a dict of args, untrimmed. Never raises. Stays inside this module.

    context is passed only to tools in _CONTEXT_TOOLS, and only from code: an arg named
    "context" from the model is rejected.
    """
    try:
        func = _FUNCTIONS.get(name)
        if func is None:
            return _error("validation", "That action isn't available.")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _error("validation", "The request details were not in the right form.")
        if "context" in args:
            return _error("validation", "The request was missing a detail or had one it doesn't take.")
        try:
            if name in _CONTEXT_TOOLS:
                return func(**args, context=context)
            return func(**args)
        except TypeError:
            return _error("validation", "The request was missing a detail or had one it doesn't take.")
    except Exception:
        return _error("transient", "Something went wrong on our side. Please try again in a moment.")
