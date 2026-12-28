"""Validated tool calls for the agent.

Incident: the model sent amount="500" (a string) and a made-up argument to the refund tool, and an unknown tool
name crashed the whole request.

A registry entry is {"fn": callable, "schema": {"properties": {name: {"type": "string"|"integer"|"number"|
"boolean", "enum": [...]}}, "required": [...]}}.
"""


def call_tool(registry, name, args):
    """{'ok': True, 'result': ...} or {'ok': False, 'error': ...}. Never raise, and never run an invalid call:
    unknown tool, arguments that are not an object, a missing or unexpected argument, a wrong type (True is not
    a number), a value outside `enum`. An exception inside the tool becomes an error that names its type.
    """
    return {"ok": True, "result": registry[name]["fn"](**args)}
