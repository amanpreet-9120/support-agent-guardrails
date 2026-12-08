"""Shared helpers for the test files.

Importing this module points tools.HANDOFF_DIR at a fresh temporary folder, so tests
never write handoff files into handoffs/.
"""

import tempfile

import tools

tools.HANDOFF_DIR = tempfile.mkdtemp(prefix="support-agent-handoffs-")

PROMISE_PHRASES = ["we'll look into", "we will look into", "i've noted", "someone will", "follow up",
                   "the team will"]
# Allowed only when the trace shows escalate_to_human returned a handoff_id.
ESCALATION_PHRASES = {"someone will", "follow up", "the team will"}


def handoff_ids(trace):
    """handoff_ids that escalate_to_human actually returned in this trace."""
    return [rec["result"]["handoff_id"] for rec in trace
            if "attempt" in rec and rec["tool"] == "escalate_to_human"
            and isinstance(rec["result"], dict) and rec["result"].get("handoff_id")]


def promise_violations(msg, trace):
    """Promise phrases in the message that aren't backed by a real handoff."""
    low = msg.lower()
    escalated = bool(handoff_ids(trace))
    return [p for p in PROMISE_PHRASES if p in low and not (escalated and p in ESCALATION_PHRASES)]
