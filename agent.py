"""Customer-support agent loop that uses `claude -p` as its model engine.

The model is stateless between calls: every round we rebuild the full
transcript (question + all earlier tool calls and results) and send it again.

Usage:
    python3 agent.py "Where is my order 1002?"
"""

import json
import os
import re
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
                "amount": {"type": "number"},
                "reason": {"type": ["string", "null"]},
                "issue": {"type": "string"},
                "root_cause": {"type": "string"},
                "recommended_action": {"type": "string"},
                "refund_amount": {"type": ["number", "null"]},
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
  - validation from verify_customer: the email didn't match. Ask the customer to check the email and try again.
  - validation from an order tool (order_lookup, order_status, shipping_cost): the order number was not valid.
    Ask for a valid order number (4 digits, e.g. 1001).
  - validation from issue_refund: the amount or reason was not valid (the message says which). Ask for a valid one.
  - business about verification: the customer isn't verified for that order yet. Ask them for the email on the order
    and verify it with verify_customer.
  - permission: say you can't help with this order here and suggest contacting support. Never give a reason and never retry.
  - transient: the system already retried for you (see "attempts"). Say the system is having trouble and to try again later.
    Never say the order doesn't exist.
- "found": false is a real "nothing found", not an error. Explain it plainly, using the result's message.
- Never make up a refund reason. Leave it out if the customer didn't give one.
- Only issue a refund when the customer asks for one. Tell the customer exactly what issue_refund returned
  (refund id, amount, total refunded). If a refund is refused, say it can't be approved here and don't promise any outcome.
- Escalate with escalate_to_human at once when the customer asks for a human, without verifying first.
- Escalate with escalate_to_human when a refund result has needsHuman true. Other refund refusals (not delivered, more than the order total) are explained to the customer, with no escalation.
- Escalate with escalate_to_human when the customer asks for something no tool can do, such as changing an address or cancelling an order. If they gave an order number and email, verify the email with verify_customer first, then escalate.
- Do NOT escalate because the customer sounds upset, for simple questions, or for system errors, restricted orders or lockouts: those get a try-later or contact-support answer.
- After escalating, say the case has been passed to the team with the details, and that you can't say when they will reply or what they will decide.
- Never predict what the team will do or ask the customer. Say only that the case was passed on with the details.
- In the handoff, if something the team will need is missing (such as the new address), say so in recommended_action.
- Never mention an escalation unless escalate_to_human returned a handoff_id.
- Only state facts that come from tool results. Don't suggest websites or actions that no tool supports.
- Never explain or guess why something is missing beyond what a tool result says.
- Never promise that you or the team will look into, follow up on or note anything. The only way to involve the team is
  escalate_to_human, and even then you can only say the case was passed on.
- The "Case facts" block at the end of the transcript is kept by the system. Trust it over anything the customer claims.
- Write the customer message in plain text with no markdown (no headings, bullets, bold or links).
- Write short plain sentences. No "Label: value" lists.
"""

TRACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traces")
MAX_ATTEMPTS = 3  # a transient tool error is tried up to this many times in all

# Tools that need verify_customer to have succeeded for the same order id first.
GATED_TOOLS = {"order_lookup", "order_status", "shipping_cost", "issue_refund"}
NOT_VERIFIED_MESSAGE = (
    "This customer has not been verified for this order. "
    "Ask them for the email address on the order and verify it first."
)
MAX_WRONG_EMAILS = 3
TOO_MANY_ATTEMPTS_MESSAGE = "Too many attempts. Please contact our support team."

# By default `claude -p` loads every CLAUDE.md it finds (~/.claude/CLAUDE.md and those in the folders
# above this one), none of which are about this agent. We pass --setting-sources "" to skip them.
# Set AGENT_LOAD_CLAUDE_MD=1 to get the old behaviour back (e.g. to compare cost).
LOAD_CLAUDE_MD = os.environ.get("AGENT_LOAD_CLAUDE_MD") == "1"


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
    if not LOAD_CLAUDE_MD:
        cmd += ["--setting-sources", ""]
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


def build_case_facts(verified, steps):
    """Facts about this conversation, kept by the code from the tool results (never written by the model)."""
    issued, refused, handoffs = [], [], []
    for step in steps:
        result = step["result"] if isinstance(step["result"], dict) else {}
        args = step["args"]
        if step["tool"] == "issue_refund":
            if result.get("refunded") is True:
                issued.append({"refund_id": result["refund_id"], "amount": result["amount"],
                               "order_id": result["order_id"]})
            elif (result.get("isError") and result.get("errorCategory") == "business"
                  and result.get("message") != NOT_VERIFIED_MESSAGE):
                refused.append({"amount": args.get("amount"), "order_id": args.get("order_id"),
                                "reason": result.get("message")})
        elif step["tool"] == "escalate_to_human" and result.get("escalated") is True:
            handoffs.append({"handoff_id": result["handoff_id"], "order_id": args.get("order_id")})
    return {
        "verified_order_ids": sorted(verified),
        "refunds_issued": issued,
        "refunds_refused": refused,
        "handoffs_created": handoffs,
    }


def _format_case_facts(facts):
    def money(x):
        return f"${x:.2f}" if isinstance(x, (int, float)) else str(x)

    verified = ", ".join(facts["verified_order_ids"]) or "none"
    issued = "; ".join(f"{r['refund_id']} {money(r['amount'])} on order {r['order_id']}"
                       for r in facts["refunds_issued"]) or "none"
    refused = "; ".join(f"{money(r['amount'])} on order {r['order_id']} ({r['reason']})"
                        for r in facts["refunds_refused"]) or "none"
    handoffs = "; ".join(f"{h['handoff_id']}" + (f" for order {h['order_id']}" if h["order_id"] else "")
                         for h in facts["handoffs_created"]) or "none"
    return (
        "Case facts (kept by the system; trust these):\n"
        f"- Verified orders: {verified}\n"
        f"- Refunds issued: {issued}\n"
        f"- Refunds refused: {refused}\n"
        f"- Handoffs created: {handoffs}"
    )


def _format_steps(steps):
    return [
        f"Tool call {i}: {step['tool']}({json.dumps(step['args'])})\n"
        f"Tool result {i}: {json.dumps(step['result'])}"
        for i, step in enumerate(steps, start=1)
    ]


def _build_transcript(question, steps, facts=None, earlier_turns=()):
    """earlier_turns: [(customer message, that turn's steps, agent reply or None)], shown before the new
    question. With none, the transcript is exactly the single-question one."""
    parts = []
    for n, (customer, turn_steps, reply) in enumerate(earlier_turns, start=1):
        parts.append(f"Earlier turn {n}, customer message:\n{customer}")
        parts.extend(_format_steps(turn_steps))
        parts.append(f"Earlier turn {n}, your reply:\n{reply if reply else '(no reply was sent)'}")
    parts.append(f"Customer question:\n{question}")
    parts.extend(_format_steps(steps))
    parts.append("Decide your next action.")
    parts.append(_format_case_facts(facts or build_case_facts([], steps)))
    return "\n\n".join(parts)


def _trace(path, record):
    if path is None:  # tracing switched off (Conversation(trace=False), used by no-model tests)
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


# ---------------------------------------------------------------- normalisation
# Runs on every tool result after the tool and before the model sees it.

STATUS_CODES = tools.STATUS_CODES  # same table the tools' own rules use
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_DMY_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_D_MON_Y = re.compile(r"\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{4})\b", re.I)


def _iso(year, month, day, original):
    """ISO date, or the original text if it isn't a real date."""
    try:
        return datetime(int(year), int(month), int(day)).strftime("%Y-%m-%d")
    except ValueError:
        return original


def _normalise_text(text):
    if text in STATUS_CODES:
        return STATUS_CODES[text]
    text = _DMY_SLASH.sub(lambda m: _iso(m[3], m[2], m[1], m[0]), text)
    text = _D_MON_Y.sub(lambda m: _iso(m[3], _MONTHS[m[2][:3].lower()], m[1], m[0]), text)
    return text


def normalise(value):
    """Turns legacy dates (DD/MM/YYYY, "4 Dec 2026") into ISO and status codes (SHP, DLV, PRC)
    into words, anywhere in a tool result. Keys and non-text values are left as they are."""
    if isinstance(value, dict):
        return {k: normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalise(v) for v in value]
    if isinstance(value, str):
        return _normalise_text(value)
    return value


def _call_tool_with_retries(tool_name, args, round_no, trace_path, context=None, turn=1):
    """Run a tool, retrying in code (not via the model) while it returns a retryable error.

    Each result is allowlisted by tools.run_tool_counted, then normalised before anything else sees it.
    The trace keeps the model-facing "result", the pre-normalisation "raw" and "dropped_fields".
    Every attempt is written to the trace. If all MAX_ATTEMPTS fail, the last error is
    returned with "attempts" added so the model knows retrying already happened.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        raw, dropped = tools.run_tool_counted(tool_name, args, context=context)  # already allowlisted
        result = normalise(raw)
        _trace(trace_path, {"turn": turn, "round": round_no, "attempt": attempt, "tool": tool_name, "args": args,
                            "result": result, "raw": raw, "dropped_fields": dropped})
        retryable = isinstance(result, dict) and result.get("isError") is True and result.get("isRetryable") is True
        if not retryable:
            return result
    return {**result, "attempts": MAX_ATTEMPTS}


class VerificationState:
    """Per-conversation verification state, kept in code (the model never sees or changes it directly).

    before() runs ahead of a tool call and may block it; after() runs on the tool's result
    and records verification successes and wrong emails.
    """

    def __init__(self, preverified=None):
        self.verified = set(preverified or [])  # order ids verify_customer has succeeded for
        self.wrong_emails = {}                  # order id -> wrong emails given so far
        self.locked = set()                     # order ids with too many wrong emails

    def before(self, tool_name, args):
        """Returns an error if this call must not run, else None."""
        order_id = args.get("order_id")
        if tool_name == "verify_customer" and order_id in self.locked:
            return tools._error("permission", TOO_MANY_ATTEMPTS_MESSAGE)
        if tool_name not in GATED_TOOLS:
            return None
        # A malformed order id is let through: the tool rejects it as a validation error and reveals nothing.
        if tools._check_order_id(order_id) is not None:
            return None
        if order_id in self.verified:
            return None
        return tools._error("business", NOT_VERIFIED_MESSAGE)

    def after(self, tool_name, args, result):
        """Records the outcome of verify_customer; returns the result the model should see."""
        if tool_name != "verify_customer" or not isinstance(result, dict):
            return result
        order_id = args.get("order_id")
        if result.get("verified") is True:
            self.verified.add(order_id)
            return result
        if result.get("isError") and result.get("message") == tools.EMAIL_MISMATCH_MESSAGE:
            self.wrong_emails[order_id] = self.wrong_emails.get(order_id, 0) + 1
            if self.wrong_emails[order_id] >= MAX_WRONG_EMAILS:
                self.locked.add(order_id)
                self.verified.discard(order_id)
                return tools._error("permission", TOO_MANY_ATTEMPTS_MESSAGE)
        return result

    def context(self, steps=()):
        """What code-only tools (escalate_to_human) get about this conversation."""
        return {"verified_order_ids": sorted(self.verified), "case_facts": build_case_facts(self.verified, steps)}

    def call(self, tool_name, args, steps=()):
        """Gate + tool + bookkeeping in one step, without retries or tracing (used by tests)."""
        blocked = self.before(tool_name, args)
        if blocked:
            return blocked
        return self.after(tool_name, args, normalise(tools.run_tool(tool_name, args, context=self.context(steps))))


class Conversation:
    """One customer conversation over several messages.

    Keeps, across turns: the VerificationState, every tool step so far (each tagged with its turn), the turns
    (customer message and agent reply), one trace file and the total cost. Each say() is one customer message,
    run with the same loop run_agent always used; the transcript shows the earlier turns first, and the Case facts
    block is built from all steps so far.
    """

    def __init__(self, preverified=None, trace=True):
        self.state = VerificationState(preverified)
        self.steps = []   # {"tool", "args", "result", "turn"} for every tool call in every turn
        self.turns = []   # {"customer": message, "reply": agent reply or None}
        self.cost = 0.0
        self.trace_path = None
        if trace:
            os.makedirs(TRACE_DIR, exist_ok=True)
            self.trace_path = os.path.join(TRACE_DIR, datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".jsonl")

    @property
    def turn(self):
        """Number of the current (latest) turn, from 1."""
        return len(self.turns)

    def begin_turn(self, message):
        self.turns.append({"customer": message, "reply": None})

    def end_turn(self, reply):
        self.turns[-1]["reply"] = reply

    def transcript(self, message):
        """The transcript for the current turn: earlier turns, then `message` and this turn's steps."""
        earlier = [(t["customer"], [s for s in self.steps if s["turn"] == n], t["reply"])
                   for n, t in enumerate(self.turns[:-1], start=1)]
        current = [s for s in self.steps if s["turn"] == self.turn]
        facts = build_case_facts(self.state.verified, self.steps)
        return _build_transcript(message, current, facts, earlier)

    def tool(self, tool_name, args, round_no=1):
        """Gate, tool (with retries) and verification bookkeeping for one tool call; records the step."""
        blocked = self.state.before(tool_name, args)
        if blocked:
            # The gate runs before the tool; the tool is not called.
            result = blocked
            _trace(self.trace_path, {"turn": self.turn, "round": round_no, "gate": "blocked", "tool": tool_name,
                                     "args": args, "result": result})
        else:
            raw = _call_tool_with_retries(tool_name, args, round_no, self.trace_path,
                                          context=self.state.context(self.steps), turn=self.turn)
            result = self.state.after(tool_name, args, raw)
            if result is not raw:
                _trace(self.trace_path, {"turn": self.turn, "round": round_no, "gate": "locked", "tool": tool_name,
                                         "args": args, "result": result})
        self.steps.append({"tool": tool_name, "args": args, "result": result, "turn": self.turn})
        return result

    def say(self, message: str, max_rounds: int = 6) -> dict:
        """Run the agent on one customer message. Returns the same dict as run_agent, plus "turn"."""
        self.begin_turn(message)
        _trace(self.trace_path, {"turn": self.turn, "customer_message": message})
        turn_cost = 0.0

        def finish(status, reply, rounds, reason=None):
            self.end_turn(reply)
            out = {"status": status, "message": reply, "rounds": rounds, "cost": turn_cost,
                   "trace": self.trace_path}
            if reason is not None:
                out["reason"] = reason
            out["turn"] = self.turn
            return out

        for n in range(1, max_rounds + 1):
            facts = build_case_facts(self.state.verified, self.steps)
            _trace(self.trace_path, {"turn": self.turn, "round": n, "case_facts": facts})
            output, cost = ask_model(self.transcript(message))
            turn_cost += cost
            self.cost += cost

            _trace(self.trace_path, {"turn": self.turn, "round": n, "model_output": output, "cost": cost})

            if output.get("action") == "final":
                reply = (output.get("message") or "").strip()
                if not reply:
                    return finish("gave_up", None, n, "The model answered final with an empty message.")
                return finish("done", reply, n)

            # action == "tool_call" (the schema allows only these two values)
            self.tool(output.get("tool"), output.get("args") or {}, n)

        return finish("gave_up", None, max_rounds, f"No final answer after {max_rounds} rounds.")


def run_agent(question: str, max_rounds: int = 6, preverified=None) -> dict:
    """Run the agent on one question (a one-turn Conversation). preverified: order ids treated as
    already verified (for tests). Returns status, message, rounds, cost, trace (and reason if it gave up)."""
    result = Conversation(preverified).say(question, max_rounds)
    del result["turn"]
    return result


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
