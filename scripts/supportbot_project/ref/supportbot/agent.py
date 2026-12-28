"""The agent loop: plan, call a tool, observe, repeat."""
from supportbot import config, tools


def run_agent(task, planner, registry, max_steps=config.MAX_AGENT_STEPS):
    """`planner(task, trace)` returns {'action': 'tool', 'tool', 'args'} or {'action': 'final', 'answer'}.

    status: done | max_steps | stuck (a call already made twice is asked for again) | invalid_action
    """
    trace = []
    for step in range(1, max_steps + 1):
        move = planner(task, list(trace))
        kind = move.get("action")
        if kind == "final":
            return {"status": "done", "answer": move.get("answer"), "steps": step, "trace": trace}
        if kind != "tool":
            return {"status": "invalid_action", "answer": None, "steps": step, "trace": trace}
        name, args = move.get("tool"), move.get("args", {})
        if sum(1 for t in trace if t["tool"] == name and t["args"] == args) >= 2:
            return {"status": "stuck", "answer": None, "steps": step, "trace": trace}
        trace.append({"tool": name, "args": args, "observation": tools.call_tool(registry, name, args)})
    return {"status": "max_steps", "answer": None, "steps": max_steps, "trace": trace}
