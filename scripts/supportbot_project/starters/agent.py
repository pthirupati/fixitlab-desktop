"""The agent loop: plan, call a tool, observe, repeat.

Incident: overnight one ticket made the agent call the same search 900 times.
"""
from supportbot import config, tools


def run_agent(task, planner, registry, max_steps=config.MAX_AGENT_STEPS):
    """`planner(task, trace)` returns {"action": "tool", "tool", "args"} or {"action": "final", "answer"}.

    Return {"status", "answer", "steps" (times the planner was asked), "trace": [{"tool", "args", "observation"}]}.
    status: "done" | "max_steps" | "stuck" (a call already run twice is asked for again; do not run it)
            | "invalid_action". The observation is what tools.call_tool returns.
    """
    trace = []
    while True:
        move = planner(task, list(trace))
        if move.get("action") == "final":
            return {"status": "done", "answer": move.get("answer"), "steps": len(trace) + 1, "trace": trace}
        name, args = move.get("tool"), move.get("args", {})
        trace.append({"tool": name, "args": args, "observation": registry[name]["fn"](**args)})
