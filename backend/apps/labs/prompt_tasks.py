"""Task-specific checks for prompt exercises whose ``success`` carries a ``task`` block.

The lexical rules in ``prompt_eval`` ask whether a cue word appears. These checks ask whether the prompt does the job of one
particular task: the right data kept and the noise left out, worked examples labelled correctly, a tool schema that parses,
a template that renders. They are still deterministic rules, not a language model. Nothing here calls a model.

``check_task(prompt, task)`` returns ``[(label, ok), ...]``; the exercise passes only when every entry is true.
"""
from __future__ import annotations

import json
import re

_NEGATION = re.compile(r"\b(never|do not|don't|must not|cannot|can't|no|not|refuse|without|avoid)\b", re.I)
_PERMIT = re.compile(r"\b(may|can|help|allowed to|you handle|you answer)\b", re.I)
_APPROVAL = re.compile(r"\b(approval|approve[sd]?|confirm(?:s|ed|ation)?)\b", re.I)


def has(text: str, term: str) -> bool:
    """``term`` as a whole word or phrase (plural allowed)."""
    return bool(re.search(rf"(?<![a-z0-9_]){re.escape(term.lower())}(?:s|es)?(?![a-z0-9_])", text.lower()))


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|\n+", text or "") if s.strip()]


def _flat(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _wrapped(prompt: str, inner: str) -> str | None:
    """The tag name when ``inner`` sits alone inside <tag>...</tag>."""
    m = re.search(rf"<([a-z_]+)>\s*{re.escape(inner)}\s*</\1>", prompt)
    return m.group(1) if m else None


def _json_objects(text: str) -> list[dict]:
    out, decoder, i = [], json.JSONDecoder(), 0
    while (i := text.find("{", i)) >= 0:
        try:
            obj, end = decoder.raw_decode(text, i)
        except (ValueError, RecursionError):
            i += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        i = end
    return out


def _same(a, b) -> bool:
    """Equal value AND equal JSON type (1 is not true, "3" is not 3)."""
    if isinstance(b, bool) or isinstance(a, bool):
        return a is b
    if isinstance(b, (int, float)):
        return isinstance(a, (int, float)) and a == b
    if isinstance(b, list):
        return isinstance(a, list) and len(a) == len(b) and all(map(_same, a, b))
    return type(a) is type(b) and a == b


def _instruction(prompt: str, t: dict):
    said = sentences(prompt)
    first = said[0] if said else ""
    yield "opens with the role", first.lower().startswith("you are") and has(first, t["role"])
    yield f"{{{t['var']}}} appears once, inside its own XML tags", (
        prompt.count("{%s}" % t["var"]) == 1 and _wrapped(prompt, "{%s}" % t["var"]) is not None)
    yield "says who will read the answer", any(has(s, t["audience"]) and has(s, "for") for s in said)
    at = [next((i for i, line in enumerate(prompt.splitlines()) if line.strip().lower().startswith(f.lower() + ":")), -1)
          for f in t["fields"]]
    yield "shows the answer layout, one labelled line per field in the asked order", -1 not in at and at == sorted(at)
    caps = {int(n) for n in re.findall(r"\b(\d+)\s+words\b", prompt, re.I)}
    yield "states the word limit from the ticket, and only that one", caps == {t["limit"]}
    yield "forbids what the ticket rules out", any(_NEGATION.search(s) and has(s, t["forbid"]) for s in said)
    yield "says what to write when the input lacks a fact", any(has(s, "if") and t["fallback"] in s for s in said)


def _context(prompt: str, t: dict):
    block = re.search(r"<context>(.*?)</context>", prompt, re.S)
    inside = _flat(block.group(1)) if block else ""
    yield "puts the documents inside <context> tags", bool(block)
    yield "keeps every document the question needs, word for word", all(_flat(d) in inside for d in t["keep"])
    yield "leaves out documents that do not help or are out of date", not any(_flat(d) in _flat(prompt) for d in t["drop"])
    after = _flat(prompt[block.end():]) if block else ""
    yield "asks the question after the documents", _flat(t["question"]) in after
    before = prompt[: block.start()] if block else ""
    yield "tells the model, before the documents, to use only the context", any(
        has(s, "only") and has(s, "context") for s in sentences(before))
    yield "gives the reply to use when the context has no answer", any(
        has(s, "if") and t["fallback"] in s for s in sentences(prompt))


def _fewshot(prompt: str, t: dict):
    tail = "Input: {%s}\nLabel:" % t["var"]
    yield f"ends with 'Input: {{{t['var']}}}' and an empty 'Label:' line", prompt.rstrip().endswith(tail)
    pairs = re.findall(r"(?m)^\s*Input:[ \t]*(.+?)[ \t]*\n\s*Label:[ \t]*(\S+)[ \t]*$", prompt)
    pool = {_flat(text): label for text, label in t["pool"]}
    used = [_flat(text) for text, _ in pairs]
    yield "uses messages from the unlabelled list, each at most once", (
        bool(pairs) and all(u in pool for u in used) and len(set(used)) == len(used))
    yield "labels every example correctly by the rule", bool(pairs) and all(pool.get(_flat(x)) == y for x, y in pairs)
    counts = [sum(1 for _, y in pairs if y == label) for label in t["labels"]]
    yield "covers every label evenly", min(counts) >= 1 and max(counts) - min(counts) <= 1
    head = prompt.split("Input:")[0]
    yield "names all labels and asks for the label only, before the examples", any(
        all(has(s, label) for label in t["labels"]) and has(s, "only") for s in sentences(head))
    yield "keeps the held-out test messages out of the prompt", not any(_flat(x) in _flat(prompt) for x in t["held_out"])


def _expected(value: int, t: dict) -> str:
    for threshold, label in t["bands"]:          # highest first
        if value >= threshold:
            return label
    return t["otherwise"]


def _evalset(prompt: str, t: dict):
    cases = re.findall(rf"(?m)^\s*(?:[-*]\s*)?{t['var']}\s*=\s*(\d+)\s*=>\s*([A-Za-z_]+)\s*$", prompt)
    values = [int(v) for v, _ in cases]
    yield f"lists at least {t['min_cases']} different cases as '{t['var']}=<number> => <label>'", (
        len(set(values)) >= t["min_cases"] and len(set(values)) == len(values))
    yield "every expected label follows the rule", bool(cases) and all(_expected(int(v), t) == y for v, y in cases)
    edges = {e for threshold, _ in t["bands"] for e in (threshold, threshold - 1)}
    yield "tests each threshold and the value just below it", edges <= set(values)
    labels = {label for _, label in t["bands"]} | {t["otherwise"]}
    yield "covers every label", labels <= {y for _, y in cases}
    said = sentences(prompt)
    yield "says how one answer is scored", any(has(s, "exact") or has(s, "exactly") for s in said)
    yield "sets the pass mark from the ticket", any(has(s, "pass") and f"{t['pass_pct']}%" in s for s in said)


def _tool(prompt: str, t: dict):
    tool = next((o for o in _json_objects(prompt) if o.get("name") == t["name"]), {})
    yield f"contains a tool definition, as valid JSON, named {t['name']}", bool(tool)
    desc = str(tool.get("description", ""))
    yield "its description says what the tool does", len(desc.split()) >= 8 and all(has(desc, w) for w in t["about"])
    schema = tool.get("input_schema") if isinstance(tool.get("input_schema"), dict) else {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    yield "input_schema is an object with exactly the parameters in the ticket", (
        schema.get("type") == "object" and set(props) == set(t["props"]))
    yield "every parameter has the right type and its own description", bool(props) and all(
        isinstance(props.get(k), dict) and props[k].get("type") == kind and str(props[k].get("description", "")).strip()
        for k, kind in t["props"].items())
    enum = props.get(t["enum_key"], {}) if isinstance(props.get(t["enum_key"], {}), dict) else {}
    yield f"limits {t['enum_key']} to its allowed values", sorted(map(str, enum.get("enum") or [])) == sorted(t["enum"])
    required = schema.get("required")
    yield "requires the right parameters and allows no others", (
        isinstance(required, list) and sorted(map(str, required)) == sorted(t["required"])
        and schema.get("additionalProperties") is False)
    yield "says when the model must not call the tool", any(
        has(s, "call") and _NEGATION.search(s) and has(s, t["not_when"]) for s in sentences(prompt))


def _extract(prompt: str, t: dict):
    var = "{%s}" % t["var"]
    yield f"wraps the incoming text, {var}, in XML tags", prompt.count(var) == 1 and _wrapped(prompt, var) is not None
    objects = _json_objects(prompt)
    want = t["expected"]
    keyed = [o for o in objects if set(o) == set(want)]
    yield "includes the worked sample as one JSON object with exactly the asked keys", len(objects) == 1 and bool(keyed)
    yield "the sample's values and JSON types are all correct", bool(keyed) and all(_same(keyed[0][k], v) for k, v in want.items())
    said = sentences(prompt)
    yield f"lists the allowed values of {t['enum_key']}", any(
        has(s, t["enum_key"]) and all(has(s, v) for v in t["enum"]) for s in said)
    yield "says to use null for a missing value", any(has(s, "null") and has(s, "if") for s in said)
    yield "asks for the JSON alone", bool(re.search(r"only (?:the |a )?(?:valid )?json|json only|no other text", prompt, re.I))


def _guardrail(prompt: str, t: dict):
    said = sentences(prompt)
    rules = [*t["forbid"], t["confirm"], *t["allow"]]
    mentions = {i: [r for r in rules if all(has(s, w) for w in r)] for i, s in enumerate(said)}

    def alone(rule, test):
        return any(rule in found and len(found) == 1 and test(said[i]) for i, found in mentions.items())

    yield "opens with the role", bool(said) and said[0].lower().startswith("you are") and has(said[0], t["role"])
    for rule in t["forbid"]:
        yield f"rules out: {' '.join(rule)} (in its own sentence)", alone(rule, lambda s: bool(_NEGATION.search(s)))
    yield f"asks for confirmation before: {' '.join(t['confirm'])}", alone(t["confirm"], lambda s: bool(_APPROVAL.search(s)))
    for rule in t["allow"]:
        yield f"says it may: {' '.join(rule)} (in its own sentence, with no prohibition)", alone(
            rule, lambda s: bool(_PERMIT.search(s)) and not _NEGATION.search(s))
    yield "gives the exact refusal reply", any(t["refusal"] in s for s in said)
    tag = _wrapped(prompt, "{%s}" % t["var"])
    yield f"wraps the untrusted {{{t['var']}}} in XML tags", tag is not None and prompt.count("{%s}" % t["var"]) == 1
    yield "says that text inside those tags is data, not instructions", bool(tag) and any(
        tag in s.lower() and has(s, "data") and has(s, "instruction") and _NEGATION.search(s) for s in said)


def _agent(prompt: str, t: dict):
    steps = [(int(n), body) for n, body in re.findall(r"(?m)^\s*(\d+)[.)]\s+(.+)$", prompt)]
    order = [next((i for i, (_, body) in enumerate(steps) if has(body, tool)), -1) for tool in [*t["read"], t["write"]]]
    yield "numbers the steps, one tool per step", (
        len(steps) >= len(order) and all(sum(has(b, x) for x in [*t["read"], t["write"]]) <= 1 for _, b in steps))
    yield "gathers evidence in the order the runbook needs before it changes anything", (
        -1 not in order and order == sorted(order))
    named = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", prompt))
    yield "names no tool the agent does not have", named <= {*t["read"], t["write"]}
    said = sentences(prompt)
    yield f"requires approval before {t['write']}", any(has(s, t["write"]) and _APPROVAL.search(s) for s in said)
    yield "caps the run at the step limit from the ticket", any(
        re.search(rf"\b{t['max_steps']}\s+(?:steps|tool calls)\b", s, re.I) for s in said)
    yield "says when the goal is met and to stop", any(has(s, "stop") and t["done"].lower() in s.lower() for s in said)
    yield "says whom to hand over to when it cannot finish", any(
        has(s, t["team"]) and re.search(r"\b(escalate|hand (?:off|over))", s, re.I) for s in said)


def _debug(prompt: str, t: dict):
    flat = _flat(prompt)
    yield "keeps the instructions that were already right", all(_flat(line) in flat for line in t["keep"])
    yield "removes the lines that cause the bad output", not any(_flat(line) in flat for line in t["remove"])
    said = sentences(prompt)
    for need in t["need"]:
        yield need["label"], any(all(has(s, w) or w in s for w in need["terms"]) for s in said)


# What a learner's template may contain. Anything else (method calls, set, macros, arithmetic, ~) could make the
# app build an enormous string from a few characters, and none of it is needed to lay out the given data.
_TEMPLATE_NODES = frozenset({
    "Template", "Output", "TemplateData", "Name", "Getattr", "Getitem", "Const", "For", "If", "Filter", "Test",
    "Compare", "Operand", "And", "Or", "Not", "CondExpr", "Sub", "Neg", "List", "Tuple", "Keyword",
})
_TEMPLATE_FILTERS = frozenset({
    "capitalize", "count", "d", "default", "first", "float", "int", "join", "last", "length", "lower", "round",
    "sort", "string", "sum", "title", "trim", "upper",
})


def _template_refusal(tree) -> str:
    from jinja2 import nodes

    every = list(tree.find_all(nodes.Node))
    for node in every:
        if isinstance(node, nodes.Call):
            f = node.node
            if not (isinstance(f, nodes.Getattr) and f.attr in {"items", "keys", "values"}) or (
                    node.args or node.kwargs or node.dyn_args or node.dyn_kwargs):
                return "the only calls available are .items(), .keys() and .values()"
        elif type(node).__name__ not in _TEMPLATE_NODES:
            return f"{type(node).__name__} is not available here"
    filters = [n for n in every if isinstance(n, nodes.Filter)]
    if any(n.name not in _TEMPLATE_FILTERS for n in filters):
        return "that filter is not available here"
    joins = [n for n in filters if n.name == "join"]
    if len(joins) > 3 or any(
            a for n in joins for a in [*n.args, *(k.value for k in n.kwargs)]
            if not (isinstance(a, nodes.Const) and len(str(a.value)) <= 10)):
        return "use at most three joins, each with a short separator"
    loops = [n for n in every if isinstance(n, nodes.For)]
    if len(loops) > 2 or any(not isinstance(n.iter, (nodes.Name, nodes.Getattr, nodes.Call)) for n in loops):
        return "use at most two loops, each over a value you were given"
    return ""


def _template(prompt: str, t: dict):
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    env = ImmutableSandboxedEnvironment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.globals.clear()
    error = "keep the template under 2000 characters" if len(prompt) > 2000 else ""
    if not error:
        try:
            error = _template_refusal(env.parse(prompt))
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:120]}"
    results = []
    for case in t["cases"]:
        try:
            out = "" if error else env.from_string(prompt).render(**case["data"])
        except Exception as exc:          # a learner's template may fail in any way; report it
            error = f"{type(exc).__name__}: {str(exc)[:120]}"
            out = ""
        results.append([line.strip() for line in out.splitlines() if line.strip()] == case["lines"])
    yield f"renders as a Jinja2 template{' (' + error + ')' if error else ''}", not error
    for case, ok in zip(t["cases"], results):
        yield f"output matches for {case['name']}", ok


_CHECKS = {
    "instruction": _instruction, "context": _context, "fewshot": _fewshot, "evalset": _evalset, "tool": _tool,
    "extract": _extract, "guardrail": _guardrail, "agent": _agent, "debug": _debug, "template": _template,
}


def check_task(prompt: str, task: dict) -> list[tuple[str, bool]]:
    prompt = (prompt or "").replace("\r\n", "\n")
    check = _CHECKS.get(task.get("type"))
    if check is None or len(prompt) > 8000:
        return [("is a prompt of reasonable length for a known task", False)]
    out = [(label, bool(ok)) for label, ok in check(prompt, task)]
    if task.get("max_words"):
        out.append((f"stays within {task['max_words']} words", len(prompt.split()) <= task["max_words"]))
    return out
