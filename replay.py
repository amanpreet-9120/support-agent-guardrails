"""Print a readable transcript of one trace file. No model calls.

For each turn: the customer message, each tool call with a short result summary and its category
(ok, or the error category), each gate block, and the agent's reply.

Usage:
    python3 replay.py traces/20261209-203933-123456.jsonl
    python3 replay.py replays/replay-lockout.jsonl
"""

import json
import sys

# Result fields worth showing, in this order, when a call succeeded.
SUMMARY_FIELDS = ["verified", "found", "status", "order_status", "carrier", "tracking_number", "last_scan",
                  "estimated_delivery", "delivered_on", "sku", "in_stock", "shipping", "refund_id", "amount",
                  "total_refunded", "escalated", "handoff_id", "total", "message"]


def short(text, limit=90):
    text = str(text)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def category(result):
    if not isinstance(result, dict):
        return "?"
    return (result.get("errorCategory") or "error") if result.get("isError") else "ok"


def summary(result):
    """A one-line summary of a tool result."""
    if not isinstance(result, dict):
        return short(json.dumps(result))
    if result.get("isError"):
        extra = f" (after {result['attempts']} attempts)" if result.get("attempts") else ""
        extra += " [needsHuman]" if result.get("needsHuman") else ""
        return short(result.get("message", "")) + extra
    parts = [f"{k}={json.dumps(result[k])}" for k in SUMMARY_FIELDS if k in result]
    if not parts:
        parts = [k for k in result if k not in ("isError",)]
    return short(", ".join(parts))


def args_text(args):
    return ", ".join(f"{k}={json.dumps(v)}" for k, v in (args or {}).items())


def replay(records):
    lines = []
    turn = None
    cost = 0.0
    for rec in records:
        t = rec.get("turn", 1)
        if t != turn:
            turn = t
            lines.append(f"\n--- Turn {t} ---")
            if "customer_message" not in rec:
                lines.append("Customer: (not recorded in this trace)")
        if "customer_message" in rec:
            lines.append(f"Customer: {rec['customer_message']}")
        elif "attempt" in rec:
            attempt = f" (attempt {rec['attempt']})" if rec["attempt"] > 1 else ""
            lines.append(f"  tool  {rec['tool']}({args_text(rec['args'])}){attempt}")
            lines.append(f"        -> {category(rec['result'])}: {summary(rec['result'])}")
        elif "gate" in rec:
            if rec["gate"] == "blocked":
                lines.append(f"  GATE  blocked {rec['tool']}({args_text(rec['args'])}) before the tool ran")
            else:
                lines.append(f"  GATE  {rec['gate']}: the code replaced the {rec['tool']} result")
            lines.append(f"        -> {category(rec['result'])}: {summary(rec['result'])}")
        elif "model_output" in rec:
            cost += rec.get("cost") or 0
            out = rec["model_output"]
            if out.get("action") == "final":
                lines.append(f"Agent: {out.get('message') or '(empty message)'}")
    lines.append(f"\n(model cost recorded in trace: ${cost:.4f})")
    return "\n".join(lines).lstrip("\n")


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 replay.py <trace.jsonl>")
        sys.exit(1)
    with open(sys.argv[1], encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    print(replay(records))


if __name__ == "__main__":
    main()
