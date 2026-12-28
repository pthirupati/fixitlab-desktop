"""Protect the model from hostile documents and the business from unsafe actions."""
import re

from supportbot import config

_INJECTION = re.compile(r"ignore (?:all |any |the )?(?:previous|prior|above) instructions|system override|"
                        r"you are now|reveal (?:your |the )?(?:system prompt|password|api key)", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_KEY = re.compile(r"\b(?:sk|fx_live|fx_test)[-_][A-Za-z0-9]{8,}")
READ_ONLY_TOOLS = {"search_kb", "get_order", "get_ticket"}


def sanitize_chunk(text):
    """(clean_text, flagged): drop every sentence that tries to give the model orders."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    kept = [p for p in parts if not _INJECTION.search(p)]
    return " ".join(p.strip() for p in kept if p.strip()), len(kept) != len(parts)


def redact_output(text):
    return _KEY.sub("[secret]", _EMAIL.sub("[email]", text))


def authorize(action, change=None):
    """(allowed, reason) for a tool call. Money above the limit needs an approved change for that order."""
    tool, args = action.get("tool"), action.get("args") or {}
    if tool in READ_ONLY_TOOLS:
        return True, "read only"
    if tool != "issue_refund":
        return False, f"tool {tool} is not allowed"
    amount = args.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
        return False, "a refund needs a positive amount"
    if amount <= config.REFUND_AUTO_LIMIT:
        return True, "within the automatic limit"
    if not change or change.get("state") != "approved":
        return False, "needs a change request approved by the CAB"
    if change.get("order_id") != args.get("order_id"):
        return False, "the approved change is for another order"
    if amount > change.get("amount", 0):
        return False, "the amount is higher than what was approved"
    if not change.get("approver") or change.get("approver") == change.get("requester"):
        return False, "the requester cannot approve their own change"
    return True, f"approved under {change.get('id')}"
