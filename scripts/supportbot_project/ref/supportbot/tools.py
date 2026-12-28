"""Validated tool calls for the agent."""

_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}


def validate_args(schema, args):
    """A list of problems; empty means the arguments fit the schema."""
    if not isinstance(args, dict):
        return ["arguments must be an object"]
    properties = schema.get("properties", {})
    problems = [f"missing required argument {name}" for name in schema.get("required", []) if name not in args]
    for name, value in args.items():
        rule = properties.get(name)
        if rule is None:
            problems.append(f"unexpected argument {name}")
            continue
        kind = rule.get("type", "string")
        if not isinstance(value, _TYPES[kind]) or (kind != "boolean" and isinstance(value, bool)):
            problems.append(f"{name} must be a {kind}")
        elif "enum" in rule and value not in rule["enum"]:
            problems.append(f"{name} must be one of {rule['enum']}")
    return problems


def call_tool(registry, name, args):
    """{'ok': True, 'result': ...} or {'ok': False, 'error': ...}. Never raises; never runs an invalid call."""
    tool = registry.get(name)
    if tool is None:
        return {"ok": False, "error": f"unknown tool {name}"}
    problems = validate_args(tool["schema"], args)
    if problems:
        return {"ok": False, "error": "; ".join(problems)}
    try:
        return {"ok": True, "result": tool["fn"](**args)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
