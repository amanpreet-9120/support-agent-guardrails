"""Customer-support agent loop that uses `claude -p` as its model engine.

The model is stateless between calls: every round we rebuild the full
transcript (question + all earlier tool calls and results) and send it again.

Usage:
    python3 agent.py "Where is my order 1002?"
"""

import json
import os
import subprocess
import sys
from datetime import datetime

import tools

SCHEMA = json.dumps({
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["tool_call", "final"]},
        "tool": {"type": "string"},
        "args": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "sku": {"type": "string"},
                "email": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "message": {"type": "string"},
    },
    "required": ["action"],
    "additionalProperties": False,
})


def _tool_list_text():
    lines = []
    for t in tools.TOOLS:
        args = ", ".join(f"{name}: {typ}" for name, typ in t["args"].items())
        lines.append(f"- {t['name']}({args}): {t['description']}")
    return "\n".join(lines)


SYSTEM = f"""You are a customer support agent for a small online store.

You have ONLY these tools:
{_tool_list_text()}

How to reply:
- To use a tool, reply with action "tool_call", the tool name in "tool" and its arguments in "args".
  Call exactly ONE tool per reply, then wait: its result will appear in the transcript next time.
- When you can answer the customer, reply with action "final" and put the message for the customer in "message".

Rules:
- Verify the customer by email with verify_customer before looking up an order.
- Never invent order details, stock levels or prices. Always get them from a tool.
- Tool results have "isError". When it is true, "errorCategory" says what kind of error it is; never guess past an error:
  - validation: the order number was not valid. Ask the customer for a valid order number (4 digits, e.g. 1001).
  - permission: say you can't access that order here and suggest contacting support. Never give a reason and never retry.
  - transient: the system already retried for you (see "attempts"). Say the system is having trouble and to try again later.
    Never say the order doesn't exist.
- "found": false is a real "nothing found", not an error. Explain it plainly, using the result's message.
- Do not promise or confirm refunds. You cannot issue refunds yet; say a member of the team will review the request.
- Never explain or guess why something is missing beyond what a tool result says.
- Never promise that you or the team will look into, follow up on or note anything: you have no way to do that yet.
- Write the customer message in plain text with no markdown (no headings, bullets, bold or links).
"""

TRACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traces")
MAX_ATTEMPTS = 3  # a transient tool error is tried up to this many times in all

# Tools that need verify_customer to have succeeded for the same order id first.
GATED_TOOLS = {"order_lookup", "order_status", "shipping_cost"}
NOT_VERIFIED_MESSAGE = (
    "This customer has not been verified for this order. "
    "Ask them for the email address on the order and verify it first."
)


def ask_model(transcript: str):
    """Send the transcript to `claude -p`. Returns (structured_output, total_cost_usd)."""
    cmd = [
        "claude", "-p", transcript,
        "--tools", "",
        "--output-format", "json",
        "--json-schema", SCHEMA,
        "--system-prompt", SYSTEM,
        "--max-turns", "3",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"claude exited with code {proc.returncode}.\n"
            f"stderr: {proc.stderr.strip()}\nstdout: {proc.stdout.strip()}"
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Could not parse claude output as JSON: {exc}\nstdout: {proc.stdout.strip()}")
    if data.get("is_error"):
        raise RuntimeError(f"claude reported an error: {json.dumps(data)}")
    output = data.get("structured_output")
    if not isinstance(output, dict):
        raise RuntimeError(f"No structured_output in claude response: {json.dumps(data)}")
    return output, data.get("total_cost_usd", 0.0) or 0.0


def _build_transcript(question, steps, verified=()):
    parts = [f"Customer question:\n{question}"]
    for i, step in enumerate(steps, start=1):
        parts.append(
            f"Tool call {i}: {step['tool']}({json.dumps(step['args'])})\n"
            f"Tool result {i}: {json.dumps(step['result'])}"
        )
    if verified:
        parts.append("Customer already verified for orders: " + ", ".join(sorted(verified)))
    parts.append("Decide your next action.")
    return "\n\n".join(parts)


def _trace(path, record):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def _call_tool_with_retries(tool_name, args, round_no, trace_path):
    """Run a tool, retrying in code (not via the model) while it returns a retryable error.

    Every attempt is written to the trace. If all MAX_ATTEMPTS fail, the last error is
    returned with "attempts" added so the model knows retrying already happened.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        result = tools.run_tool(tool_name, args)
        _trace(trace_path, {"round": round_no, "attempt": attempt, "tool": tool_name, "args": args, "result": result})
        retryable = isinstance(result, dict) and result.get("isError") is True and result.get("isRetryable") is True
        if not retryable:
            return result
    return {**result, "attempts": MAX_ATTEMPTS}


def _gate(tool_name, args, verified):
    """Returns a permission error if this call needs verification that hasn't happened, else None.

    A malformed order id is let through: the tool rejects it as a validation error and reveals nothing.
    """
    if tool_name not in GATED_TOOLS:
        return None
    order_id = args.get("order_id")
    if tools._check_order_id(order_id) is not None:
        return None
    if order_id in verified:
        return None
    return tools._error("permission", NOT_VERIFIED_MESSAGE)


def run_agent(question: str, max_rounds: int = 6, preverified=None) -> dict:
    """Run the agent. preverified: order ids treated as already verified (for tests)."""
    os.makedirs(TRACE_DIR, exist_ok=True)
    trace_path = os.path.join(TRACE_DIR, datetime.now().strftime("%Y%m%d-%H%M%S") + ".jsonl")

    steps = []  # every earlier tool call + result
    total_cost = 0.0
    verified = set(preverified or [])  # order ids verify_customer has succeeded for

    for n in range(1, max_rounds + 1):
        transcript = _build_transcript(question, steps, verified)
        output, cost = ask_model(transcript)
        total_cost += cost

        _trace(trace_path, {"round": n, "model_output": output, "cost": cost})

        if output.get("action") == "final":
            message = (output.get("message") or "").strip()
            if not message:
                return {
                    "status": "gave_up",
                    "message": None,
                    "rounds": n,
                    "cost": total_cost,
                    "trace": trace_path,
                    "reason": "The model answered final with an empty message.",
                }
            return {
                "status": "done",
                "message": message,
                "rounds": n,
                "cost": total_cost,
                "trace": trace_path,
            }

        # action == "tool_call" (the schema allows only these two values)
        tool_name = output.get("tool")
        args = output.get("args") or {}
        blocked = _gate(tool_name, args, verified)
        if blocked:
            # The gate runs before the tool; the tool is not called.
            result = blocked
            _trace(trace_path, {"round": n, "gate": "blocked", "tool": tool_name, "args": args, "result": result})
        else:
            result = _call_tool_with_retries(tool_name, args, n, trace_path)
            if tool_name == "verify_customer" and isinstance(result, dict) and result.get("verified") is True:
                verified.add(args.get("order_id"))
        steps.append({"tool": tool_name, "args": args, "result": result})

    return {
        "status": "gave_up",
        "message": None,
        "rounds": max_rounds,
        "cost": total_cost,
        "trace": trace_path,
        "reason": f"No final answer after {max_rounds} rounds.",
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python3 agent.py "your question"')
        sys.exit(1)

    result = run_agent(" ".join(sys.argv[1:]))
    print(f"status: {result['status']}")
    print(f"rounds: {result['rounds']}")
    print(f"cost:   ${result['cost']:.4f}")
    print(f"trace:  {result['trace']}")
    if result["status"] == "done":
        print(f"\nmessage:\n{result['message']}")
    else:
        print(f"\nThe agent gave up: {result['reason']} (not a customer answer)")
