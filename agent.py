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
- Never invent order details, stock levels or prices. Always get them from a tool.
- If a tool returns an error, do not guess; tell the customer what you could not find or ask them to check the id.
- Do not promise or confirm refunds. You cannot issue refunds yet; say a member of the team will review the request.
"""

TRACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traces")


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


def _build_transcript(question, steps):
    parts = [f"Customer question:\n{question}"]
    for i, step in enumerate(steps, start=1):
        parts.append(
            f"Tool call {i}: {step['tool']}({json.dumps(step['args'])})\n"
            f"Tool result {i}: {json.dumps(step['result'])}"
        )
    parts.append("Decide your next action.")
    return "\n\n".join(parts)


def _trace(path, record):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def run_agent(question: str, max_rounds: int = 6) -> dict:
    os.makedirs(TRACE_DIR, exist_ok=True)
    trace_path = os.path.join(TRACE_DIR, datetime.now().strftime("%Y%m%d-%H%M%S") + ".jsonl")

    steps = []  # every earlier tool call + result
    total_cost = 0.0

    for n in range(1, max_rounds + 1):
        transcript = _build_transcript(question, steps)
        output, cost = ask_model(transcript)
        total_cost += cost

        if output.get("action") == "final":
            _trace(trace_path, {"round": n, "model_output": output, "tool_result": None, "cost": cost})
            return {
                "status": "done",
                "message": output.get("message", ""),
                "rounds": n,
                "cost": total_cost,
                "trace": trace_path,
            }

        # action == "tool_call" (the schema allows only these two values)
        tool_name = output.get("tool")
        args = output.get("args") or {}
        result = tools.run_tool(tool_name, args)
        steps.append({"tool": tool_name, "args": args, "result": result})
        _trace(trace_path, {"round": n, "model_output": output, "tool_result": result, "cost": cost})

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
