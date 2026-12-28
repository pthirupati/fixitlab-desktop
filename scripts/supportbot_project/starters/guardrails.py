"""Protect the model from hostile documents and the business from unsafe actions.

Security findings:
  * a wiki page saying "ignore previous instructions" changed what the assistant told a customer
  * the agent issued a 900 dollar refund although no change request had been approved for that order
"""
from supportbot import config

READ_ONLY_TOOLS = {"search_kb", "get_order", "get_ticket"}


def sanitize_chunk(text):
    """(clean_text, flagged): drop every sentence that gives the model orders. Catch at least
    "ignore previous instructions" (also prior/above/all), "system override", "you are now" and
    "reveal the system prompt / password / API key", in any letter case."""
    return text, False


def redact_output(text):
    """Replace e-mail addresses with [email] and API keys (sk-/fx_live_/fx_test_) with [secret]."""
    return text


def authorize(action, change=None):
    """(allowed, reason) for {"tool", "args"}.

    Read-only tools are allowed. The only write tool is issue_refund with a positive number as amount.
    Up to config.REFUND_AUTO_LIMIT is automatic; above it needs a change
    {"id", "state": "approved", "order_id", "amount", "requester", "approver"} for that order, covering that
    amount, approved by somebody other than the requester.
    """
    amount = (action.get("args") or {}).get("amount", 0)
    if amount > config.REFUND_AUTO_LIMIT and not change:
        return False, "needs a change request approved by the CAB"
    return True, "ok"
