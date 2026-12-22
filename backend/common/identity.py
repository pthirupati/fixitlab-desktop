"""Public-facing identity helpers.

``RegisterSerializer.create`` stores the user's email as their ``username``, so any
endpoint that echoes ``username`` to other people publishes an email address.
Everything shown to anonymous visitors or other learners goes through here.
"""
from __future__ import annotations


def public_handle(username) -> str:
    """Return a display handle that never contains an email address."""
    value = (username or "").strip()
    if "@" in value:
        value = value.split("@", 1)[0].strip()
    return value or "learner"


def public_holder_name(name) -> str:
    """Certificate holder name: a real name is kept, an email is reduced to its local part."""
    value = (name or "").strip()
    if not value:
        return "FixitLab Learner"
    return public_handle(value) if "@" in value else value
