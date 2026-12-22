"""Prompt-engineering labs, part C: the CODE around a prompt (parsing, voting, templating, pruning, batching, judging, citing).

The learner writes plain Python functions; the grader calls them with deterministic stub models and checks behaviour. Nothing here
grades wording: every test asserts on returned values, so keyword stuffing has nothing to hit.
"""
from __future__ import annotations

LABS: dict[str, dict] = {}


def add(spec: dict) -> None:
    spec.setdefault("tech", "prompt-engineering")
    LABS[spec["slug"]] = spec


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 1. self-consistency: extract, vote, aggregate
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_SC_WORLD = r'''
import re


class Sampler:
    """STUB MODEL v1 (a sampled chain-of-thought model). Each call returns the next canned completion, so a run is reproducible.
    Completions end in different answer formats on purpose: 'Answer: 1,250', 'The answer is $1250.', '... = 42', or a bare number."""

    def __init__(self, outputs):
        self.outputs, self.calls = list(outputs), []

    def __call__(self, question, index):
        self.calls.append((question, index))
        out = self.outputs[index % len(self.outputs)]
        if isinstance(out, Exception):
            raise out
        return out


EXTRACT_CASES = [
    ("Step 1: 12 x 100 = 1200. Step 2: add 50.\nAnswer: 1,250", "1250"),
    ("So the total is 1250 dollars. The answer is $1250.", "1250"),
    ("I think 7 and then 8... so 7 + 8 = 15", "15"),
    ("Let me think.\nANSWER: Paris", "paris"),
    ("The answer is 42.0", "42"),
    ("First 10, then 20, finally 30", "30"),
    ("ANSWER:   3.50  ", "3.5"),
    ("no idea, sorry", None),
]
'''

_SC_HIDDEN = r'''
CHAINS = [
    ["Compute 6*7. Answer: 42", "6 x 7 = 42", "The answer is 42.", "Hmm, 6+7=13. Answer: 13", "Answer: 42"],
    ["The answer is 17", "Answer: 18", "Answer: 17.", "I get 18", "answer: 17"],
]
TIE = ["Answer: b", "Answer: a", "Answer: a", "Answer: b"]
'''

add(dict(
    slug="pe-self-consistency", title="Self-consistency: sample five reasoning chains and vote", category="Build",
    difficulty="medium", minutes=25, xp=150,
    summary="Implement extract_answer (normalise messy final answers), vote (majority, ties to the earliest, nothing counted for failures) and self_consistency so five noisy samples beat one.",
    symptom="The maths helper returns whatever the single sampled chain says, so one flaky chain ('Answer: 13') ruins an otherwise stable result and the answers come back as '1,250' or '$1250.' depending on the day.",
    instructions=(
        "Implement three functions in solution.py:\n"
        "  extract_answer(text) -> normalised answer string or None: take the LAST 'answer is' / 'answer:' (case-insensitive) value, else the last "
        "number in the text. Normalise: strip spaces, '$' and a trailing '.', drop thousands commas, lowercase, and print whole floats without '.0' "
        "(42.0 -> '42', 3.50 -> '3.5').\n"
        "  vote(answers) -> (winner, share): ignore None, most common wins, a tie goes to the answer that appeared FIRST, share = winner count / valid count; "
        "no valid answers -> (None, 0.0).\n"
        "  self_consistency(sample, question, n=5) -> {'answer', 'confidence', 'votes'}: call sample(question, i) for i in range(n); a sample that raises counts as None.\n"
        "Run shows the current behaviour on the stub Sampler. Check Solution runs extraction, voting and the whole loop on cases you have not seen."),
    learner_starter='''"""Self-consistency helpers. Sampler (below the LAB WORLD marker) is the stub model."""
import re


def extract_answer(text):
    return text.strip()


def vote(answers):
    return (answers[0], 1.0) if answers else (None, 0.0)


def self_consistency(sample, question, n=5):
    text = sample(question, 0)
    return {"answer": extract_answer(text), "confidence": 1.0, "votes": {}}
''',
    learner_ref='''"""Self-consistency helpers. Sampler (below the LAB WORLD marker) is the stub model."""
import re
from collections import Counter


def _norm(value):
    value = value.strip().lstrip("$").rstrip(".").strip().replace(",", "").lower()
    if re.fullmatch(r"-?\\d+\\.\\d+", value):
        value = value.rstrip("0").rstrip(".")
    return value


def extract_answer(text):
    found = re.findall(r"answer\\s*(?:is|:)\\s*([^\\n]+)", text, re.I)
    if found:
        value = _norm(found[-1])
        return value if value else None
    numbers = re.findall(r"-?\\d[\\d,]*(?:\\.\\d+)?", text)
    return _norm(numbers[-1]) if numbers else None


def vote(answers):
    valid = [a for a in answers if a is not None]
    if not valid:
        return None, 0.0
    counts = Counter(valid)
    top = max(counts.values())
    winner = next(a for a in valid if counts[a] == top)
    return winner, top / len(valid)


def self_consistency(sample, question, n=5):
    answers = []
    for i in range(n):
        try:
            answers.append(extract_answer(sample(question, i)))
        except Exception:
            answers.append(None)
    winner, share = vote(answers)
    return {"answer": winner, "confidence": share, "votes": dict(Counter(a for a in answers if a is not None))}
''',
    world=_SC_WORLD, hidden_world=_SC_HIDDEN,
    demo='''
s = Sampler(["Answer: 42", "6 x 7 = 42", "Answer: 13", "The answer is 42.", "Answer: 42"])
print(self_consistency(s, "What is 6 x 7?"))
print(extract_answer("The answer is $1,250."))
''',
    visible=[
        ("extract_answer reads the last 'Answer:' value", '''
            assert extract_answer("Step 1: 2+2. Answer: 4") == "4"
        '''),
        ("vote returns the most common answer", '''
            assert vote(["a", "b", "a"])[0] == "a"
        '''),
    ],
    hidden=[
        ("extract_answer handles every format and normalises", '''
            for text, want in W.EXTRACT_CASES:
                assert extract_answer(text) == want, (text, extract_answer(text), want)
        '''),
        ("vote: ties go to the earliest, None is ignored, share is over valid answers", '''
            assert vote(["b", "a", "a", "b"]) == ("b", 0.5)
            assert vote([None, "x", None, "y", "y"]) == ("y", 2 / 3)
            assert vote([None, None]) == (None, 0.0)
            assert vote([]) == (None, 0.0)
        '''),
        ("self_consistency calls the sampler n times with indices 0..n-1", '''
            s = W.Sampler(W.CHAINS[0])
            r = self_consistency(s, "Q?", n=5)
            assert [c[1] for c in s.calls] == [0, 1, 2, 3, 4] and all(c[0] == "Q?" for c in s.calls)
            s = W.Sampler(W.CHAINS[0])
            self_consistency(s, "Q?", n=3)
            assert len(s.calls) == 3
        '''),
        ("a minority of bad chains is outvoted", '''
            r = self_consistency(W.Sampler(W.CHAINS[0]), "Q?", n=5)
            assert r["answer"] == "42" and abs(r["confidence"] - 0.8) < 1e-9, r
            r = self_consistency(W.Sampler(W.CHAINS[1]), "Q?", n=5)
            assert r["answer"] == "17" and abs(r["confidence"] - 0.6) < 1e-9, r
            assert r["votes"] == {"17": 3, "18": 2}, r["votes"]
        '''),
        ("a sampler that raises counts as no answer, it does not crash the loop", '''
            s = W.Sampler(["Answer: 5", RuntimeError("rate limited"), "Answer: 5", ValueError("bad"), "Answer: 6"])
            r = self_consistency(s, "Q?", n=5)
            assert r["answer"] == "5" and abs(r["confidence"] - 2 / 3) < 1e-9, r
            r = self_consistency(W.Sampler([RuntimeError("down")]), "Q?", n=3)
            assert r["answer"] is None and r["confidence"] == 0.0
        '''),
        ("a tie between chains goes to the one seen first", '''
            r = self_consistency(W.Sampler(W.TIE), "Q?", n=4)
            assert r["answer"] == "b", r
        '''),
    ],
    hints=[
        (0, "Run it: the starter extract_answer returns the whole text, vote() returns the first element and self_consistency() samples once. Which of the three is the weakest link?"),
        (10, "One sampled chain is noisy; the idea is to sample several, pull the FINAL answer out of each, normalise so '1,250' and '$1250.' agree, and take the most common."),
        (25, "Use re.findall for 'answer\\\\s*(?:is|:)' and take the last match; fall back to the last number. collections.Counter counts votes, but its most_common order for ties is not the order you need."),
        (40, "For ties pick the first answer in the list whose count equals max(counts.values()); wrap sample(question, i) in try/except Exception and append None on failure."),
        (60, "winner = next(a for a in valid if counts[a] == top) gives 'earliest wins'; confidence = top / len(valid), where valid excludes None."),
    ],
    explanation=("Self-consistency replaces one greedy answer with a vote over several sampled reasoning paths. The work is in the "
                 "plumbing: extract a normalised final answer from free text, aggregate with a deterministic tie-break, treat failed "
                 "samples as abstentions, and report the share of agreement as a confidence signal."),
    learn=["Extracting and normalising final answers from free text", "Majority voting with a deterministic tie-break", "Treating failures as abstentions",
           "Using agreement share as a confidence signal"],
    limits=["The Sampler returns canned completions; real sampling needs temperature > 0 and costs n times as much.",
            "Voting helps for questions with one checkable answer (numbers, labels) and not for open-ended text."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 2. prompt template engine
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_TPL_WORLD = r'''
import re

CASES = [
    ("Hello {name}!", {"name": "Dana"}, "Hello Dana!"),
    ("{greeting|Hi} {name}", {"name": "Ravi"}, "Hi Ravi"),
    ("{greeting|Hi} {name}", {"name": "Ravi", "greeting": "Hey"}, "Hey Ravi"),
    ('Reply as JSON: {{"user": "{name}"}}', {"name": "Mei"}, 'Reply as JSON: {"user": "Mei"}'),
    ('Schema: {"type": "object"} for {topic}', {"topic": "billing"}, 'Schema: {"type": "object"} for billing'),
    ("{a}{b}{a}", {"a": 1, "b": None}, "1None1"),
    ("{x}", {"x": "{y}", "y": "SECRET"}, "{y}"),
    ("No placeholders at all.", {"unused": "x"}, "No placeholders at all."),
    ("Total: {n} items{unit|}", {"n": 3}, "Total: 3 items"),
]
'''

_TPL_HIDDEN = r'''
PROMPT_TEMPLATE = (
    "You are {role|an assistant} for {company}.\n"
    "Customer: {customer}\n"
    'Return JSON like {{"intent": "..."}} only.'
)
'''

add(dict(
    slug="pe-prompt-template-engine", title="Prompt templates: safe variables, defaults, escaped braces, no re-injection", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Replace a str.format() prompt builder that crashes on JSON braces, ignores missing variables and is open to double substitution with a single-pass renderer: defaults, {{ escapes, a MissingVariable error that lists every gap.",
    symptom="Production prompts crash with KeyError when the template contains a JSON example, and a customer who types '{company}' into the chat sees internal values substituted into their own message.",
    instructions=(
        "Implement in solution.py:\n"
        "  class MissingVariable(KeyError) with a .names attribute (sorted list of ALL missing variable names)\n"
        "  list_variables(template) -> unique variable names in order of first appearance\n"
        "  render_template(template, variables, defaults=None) -> str\n"
        "Syntax: {name} is a variable, {name|fallback text} gives it an inline default (the fallback may be empty), '{{' and '}}' are literal braces. "
        "Anything else with a brace, such as a JSON example {\"type\": \"object\"}, stays as written. Substitution is SINGLE PASS: a value that itself "
        "looks like {other} must come out unchanged. Values are converted with str(); None becomes 'None'. Extra variables are ignored. "
        "A variable that is neither supplied, nor has an inline default, nor is in `defaults` raises MissingVariable listing all of them at once.\n"
        "Run shows the starter crash; Check Solution tests cases you have not seen."),
    learner_starter='''"""Prompt template helpers."""


class MissingVariable(KeyError):
    pass


def list_variables(template):
    return []


def render_template(template, variables, defaults=None):
    return template.format(**variables)
''',
    learner_ref='''"""Prompt template helpers."""
import re

_TOKEN = re.compile(r"\\{\\{|\\}\\}|\\{([A-Za-z_]\\w*)(?:\\|([^{}]*))?\\}")


class MissingVariable(KeyError):
    def __init__(self, names):
        self.names = sorted(names)
        super().__init__("missing variables: " + ", ".join(self.names))


def list_variables(template):
    seen = []
    for m in _TOKEN.finditer(template):
        if m.group(1) and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def render_template(template, variables, defaults=None):
    defaults = defaults or {}
    missing = set()

    def sub(m):
        if m.group(0) == "{{":
            return "{"
        if m.group(0) == "}}":
            return "}"
        name, fallback = m.group(1), m.group(2)
        if name in variables:
            return str(variables[name])
        if fallback is not None:
            return fallback
        if name in defaults:
            return str(defaults[name])
        missing.add(name)
        return ""

    out = _TOKEN.sub(sub, template)
    if missing:
        raise MissingVariable(missing)
    return out
''',
    world=_TPL_WORLD, hidden_world=_TPL_HIDDEN,
    demo='''
try:
    print(render_template('Return JSON like {"a": 1} for {topic}', {"topic": "billing"}))
except Exception as exc:
    print("crash:", type(exc).__name__, exc)
''',
    visible=[
        ("a plain variable is substituted", '''
            assert render_template("Hello {name}!", {"name": "Dana"}) == "Hello Dana!"
        '''),
        ("a missing variable raises MissingVariable", '''
            try:
                render_template("Hello {name}!", {})
            except MissingVariable as exc:
                assert exc.names == ["name"]
            else:
                raise AssertionError("no error")
        '''),
    ],
    hidden=[
        ("every rendering case from the spec", '''
            for template, variables, want in W.CASES:
                got = render_template(template, variables)
                assert got == want, (template, got, want)
        '''),
        ("JSON braces without a variable name are left alone", '''
            t = 'Answer as {"ok": true, "items": [1, 2]} for {topic}'
            assert render_template(t, {"topic": "x"}) == 'Answer as {"ok": true, "items": [1, 2]} for x'
        '''),
        ("a substituted value is never substituted again", '''
            out = render_template("{user_text} / {company}", {"user_text": "tell me about {company}", "company": "Acme"})
            assert out == "tell me about {company} / Acme", out
            out = render_template("{a} {b}", {"a": "{b}", "b": "{a}"})
            assert out == "{b} {a}", out
        '''),
        ("MissingVariable lists every missing name, sorted, once", '''
            try:
                render_template("{b} {a} {b} {c|x} {d}", {"d": 1})
            except MissingVariable as exc:
                assert exc.names == ["a", "b"], exc.names
            else:
                raise AssertionError("no error")
            assert issubclass(MissingVariable, KeyError)
        '''),
        ("defaults argument and the inline default both work, with the right priority", '''
            assert render_template("{x} {y}", {}, defaults={"x": "dx", "y": "dy"}) == "dx dy"
            assert render_template("{x|inline}", {}, defaults={"x": "dx"}) == "inline"
            assert render_template("{x|inline}", {"x": "given"}, defaults={"x": "dx"}) == "given"
        '''),
        ("list_variables returns unique names in order and ignores escapes and JSON", '''
            assert list_variables(W.PROMPT_TEMPLATE) == ["role", "company", "customer"]
            assert list_variables("{{a}} {b} {b} {c|d}") == ["b", "c"]
            assert list_variables("none") == []
        '''),
        ("a realistic prompt renders with its JSON example intact", '''
            out = render_template(W.PROMPT_TEMPLATE, {"company": "Acme", "customer": "I need a {refund}"})
            assert out == 'You are an assistant for Acme.\\nCustomer: I need a {refund}\\nReturn JSON like {"intent": "..."} only.', out
        '''),
    ],
    hints=[
        (0, "Run it. Which character in the template makes str.format() crash, and what should a template engine do with it?"),
        (10, "str.format treats every brace pair as a field. A prompt template needs its own tiny syntax and a single pass over the text, so values can never be treated as template."),
        (25, "One compiled regex with three alternatives ('{{', '}}' and a {name} or {name|fallback} token) passed to re.sub with a function does the whole job in one pass."),
        (40, "Collect unresolved names in a set inside the substitution function and raise MissingVariable(sorted(names)) after the sub, so every gap is reported at once; give MissingVariable a .names attribute."),
        (60, "Order of lookup: variables, then the inline fallback (even if empty), then the defaults dict, else missing. Name pattern [A-Za-z_]\\\\w* keeps {\"type\": ...} from matching."),
    ],
    explanation=("Prompt builders sit on the trust boundary: user text lands inside your template. Use a single-pass renderer so a value "
                 "can never be reinterpreted as a placeholder, escape literal braces, report all missing variables together, and keep "
                 "the template syntax small enough that JSON examples in prompts are safe."),
    learn=["Why str.format and f-strings are wrong for prompt templates", "Single-pass substitution and why it blocks re-injection",
           "Escaping and default values", "Failing loudly with a complete error message"],
    limits=["The template language is deliberately tiny; real libraries add filters, loops and partials.",
            "Substitution safety does not make the model ignore injected instructions; see pe-delimiter-injection."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 3. context pruning
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_PRUNE_WORLD = r'''
NOTE_TEMPLATE = "[%d earlier messages omitted]"


def message_tokens(message):
    """4 tokens of overhead per message plus one per whitespace-separated word."""
    return 4 + len(message["content"].split())


def total_tokens(messages):
    return sum(message_tokens(m) for m in messages)


def msg(role, n_words, tag=""):
    content = " ".join(["w%s%d" % (tag, i) for i in range(n_words)])
    return {"role": role, "content": content}


def conversation():
    m = [msg("system", 10, "s")]
    for i in range(6):
        m.append(msg("user", 8, "u%d_" % i))
        m.append(msg("assistant", 12, "a%d_" % i))
    return m
'''

_PRUNE_HIDDEN = r'''
def with_tools():
    m = [msg("system", 6, "s"), msg("user", 5, "q0_")]
    call = {"role": "assistant", "content": "calling search", "tool_calls": [{"id": "t1"}]}
    result = {"role": "tool", "content": " ".join(["r%d" % i for i in range(10)]), "tool_call_id": "t1"}
    m += [call, result, msg("assistant", 5, "a1_"), msg("user", 5, "q1_")]
    return m, call, result
'''

add(dict(
    slug="pe-context-pruning", title="Context pruning: fit a conversation into a token budget without breaking it", category="Build",
    difficulty="medium", minutes=30, xp=200,
    summary="Write prune_messages: keep the system prompt, keep the most recent messages that fit, never split a tool call from its result, leave an '[N earlier messages omitted]' note, and fail loudly when even the last turn cannot fit.",
    symptom="Long chats blow the context window and the naive trimmer (messages[-4:]) drops the system prompt, cuts a tool result away from its tool call and silently forgets that anything was removed.",
    instructions=(
        "Implement prune_messages(messages, budget) in solution.py. A message is {'role', 'content'} (an assistant message that calls a tool has 'tool_calls', "
        "its result is a following role 'tool' message). Token cost = message_tokens(m) (see the world below).\n"
        "Rules: (1) leading system messages are always kept; (2) keep the longest contiguous SUFFIX of the remaining conversation that fits, newest "
        "messages first; (3) a 'tool' message and the assistant message before it are one unit: keep both or drop both; (4) if anything was dropped, insert ONE "
        "system message with content NOTE_TEMPLATE %% n (n = number of dropped messages) right after the system messages, and the note counts toward the budget; "
        "(5) the result never exceeds the budget; if the system messages plus the newest unit cannot fit, raise ValueError; (6) nothing dropped -> return the list unchanged, no note.\n"
        "Run prints what the naive trimmer does; Check Solution tests budgets and shapes you have not seen."),
    learner_starter='''"""Conversation pruning. message_tokens, NOTE_TEMPLATE and conversation() come from the lab world below."""


def prune_messages(messages, budget):
    return messages[-4:]
''',
    learner_ref='''"""Conversation pruning. message_tokens, NOTE_TEMPLATE and conversation() come from the lab world below."""


def prune_messages(messages, budget):
    n_sys = 0
    while n_sys < len(messages) and messages[n_sys]["role"] == "system":
        n_sys += 1
    system, rest = list(messages[:n_sys]), list(messages[n_sys:])
    if not rest:
        return list(messages)
    units = []
    for m in rest:
        if m["role"] == "tool" and units:
            units[-1].append(m)
        else:
            units.append([m])
    cost = lambda ms: sum(message_tokens(m) for m in ms)
    used = cost(system)
    kept = []
    for unit in reversed(units):
        if used + cost(unit) > budget:
            break
        kept.insert(0, unit)
        used += cost(unit)
    dropped = sum(len(u) for u in units) - sum(len(u) for u in kept)
    if dropped == 0:
        return list(messages)
    note_cost = message_tokens({"content": NOTE_TEMPLATE % dropped})
    while kept and used + note_cost > budget:
        gone = kept.pop(0)
        used -= cost(gone)
        dropped += len(gone)
    if not kept:
        raise ValueError("budget too small for the system prompt and the latest message")
    note = {"role": "system", "content": NOTE_TEMPLATE % dropped}
    return system + [note] + [m for unit in kept for m in unit]
''',
    world=_PRUNE_WORLD, hidden_world=_PRUNE_HIDDEN,
    demo='''
chat = conversation()
print("full conversation:", total_tokens(chat), "tokens,", len(chat), "messages")
out = prune_messages(chat, 60)
print("pruned:", total_tokens(out), "tokens,", len(out), "messages; first roles:", [m["role"] for m in out][:4])
''',
    visible=[
        ("the pruned conversation fits the budget", '''
            out = prune_messages(W.conversation(), 80)
            assert W.total_tokens(out) <= 80
        '''),
        ("the system prompt survives", '''
            out = prune_messages(W.conversation(), 80)
            assert out[0]["role"] == "system" and out[0]["content"].startswith("ws0")
        '''),
    ],
    hidden=[
        ("a conversation that already fits is returned unchanged, with no note", '''
            chat = W.conversation()
            assert prune_messages(chat, 10_000) == chat
        '''),
        ("the newest messages are kept as an unbroken suffix, in order", '''
            chat = W.conversation()
            out = prune_messages(chat, 100)
            body = [m for m in out if not m["content"].startswith("[")][1:]
            assert body == chat[len(chat) - len(body):], "not a contiguous suffix"
            assert body[-1] == chat[-1]
        '''),
        ("a note says how many messages were dropped and sits after the system prompt", '''
            chat = W.conversation()
            out = prune_messages(chat, 100)
            kept = len(out) - 2
            dropped = len(chat) - 1 - kept
            assert out[1] == {"role": "system", "content": W.NOTE_TEMPLATE % dropped}, out[1]
            assert W.total_tokens(out) <= 100
        '''),
        ("the most that fits is kept: one more message would exceed the budget", '''
            chat = W.conversation()
            for budget in (70, 100, 130):
                out = prune_messages(chat, budget)
                k = len(out) - 2
                dropped = len(chat) - 1 - k
                nxt = chat[len(chat) - 1 - k - 1]
                gain = W.message_tokens(nxt) - (W.message_tokens({"content": W.NOTE_TEMPLATE % 1}) if dropped == 1 else 0)
                assert W.total_tokens(out) <= budget
                assert W.total_tokens(out) + gain > budget, "room left for one more message at budget %d" % budget
        '''),
        ("a tool call and its result are kept or dropped together", '''
            chat, call, result = W.with_tools()
            full = W.total_tokens(chat)
            for budget in range(40, full):
                try:
                    out = prune_messages(chat, budget)
                except ValueError:
                    continue
                assert W.total_tokens(out) <= budget, budget
                roles = [m["role"] for m in out]
                if result in out:
                    assert call in out and out.index(call) + 1 == out.index(result), budget
                if call in out:
                    assert result in out, budget
        '''),
        ("a budget too small for the system prompt plus the newest message raises ValueError", '''
            chat = W.conversation()
            try:
                prune_messages(chat, 20)
            except ValueError:
                pass
            else:
                raise AssertionError("no ValueError")
        '''),
        ("the input list is not mutated", '''
            chat = W.conversation()
            copy = [dict(m) for m in chat]
            prune_messages(chat, 80)
            assert chat == copy
        '''),
    ],
    hints=[
        (0, "Run it and read the roles of the first messages: which one disappeared that must never be dropped?"),
        (10, "Treat the conversation as: system messages (fixed), then units of conversation you drop from the OLD end. A tool result is part of the unit that contains its call."),
        (25, "Group the non-system messages into units (a 'tool' message joins the previous unit), walk the units from the newest to the oldest while used + cost(unit) <= budget, and stop at the first that does not fit."),
        (40, "The note costs tokens too: compute message_tokens({'content': NOTE_TEMPLATE % dropped}); while used + note_cost > budget pop the oldest kept unit and add its messages to the dropped count; raise ValueError when no unit remains."),
        (60, "Return system + [note] + flattened kept units; when dropped == 0 return list(messages) unchanged. Never mutate the input list."),
    ],
    explanation=("Pruning is a policy: what is sacred (system prompt, the latest turn), what is atomic (a tool call and its result), what "
                 "is disposable (the oldest turns), and how the model is told that something is missing. Respect the budget exactly, "
                 "fail loudly when the sacred part cannot fit, and never mutate the caller's list."),
    learn=["Token budgets for chat history", "Keeping a contiguous recent suffix", "Treating tool calls and results as atomic units",
           "Leaving an omission note for the model"],
    limits=["Token counts are word counts plus a fixed overhead; use the provider's tokenizer in production.",
            "Dropping old turns is the simplest strategy; summarising them (a second model call) is usually better and is not modelled here."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 4. batching requests
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_BATCH_WORLD = r'''
import re

LABEL_WORDS = {"billing": {"charged", "invoice", "refund", "payment"}, "bug": {"crash", "error", "broken", "freeze"},
               "other": set()}


def tokens(text):
    return len(text.split())


class StubModel:
    """STUB MODEL v1 (batch classifier). The prompt must hold item lines 'ID: text'. For each item it answers 'ID: label'
    (billing / bug / other) one per line. Real models degrade on long batches, so this one DROPS the last item whenever the prompt
    contains more than 5 items, adds a chatty first line, and answers in reverse order for batches of 3 to 5 items.
    `.requests` counts calls."""

    def __init__(self):
        self.requests = 0
        self.prompts = []

    def __call__(self, prompt):
        self.requests += 1
        self.prompts.append(prompt)
        items = re.findall(r"^(\w+): (.+)$", prompt, re.M)
        lines = []
        for item_id, text in items:
            ws = set(re.findall(r"[a-z]+", text.lower()))
            label = next((l for l, v in LABEL_WORDS.items() if ws & v), "other")
            lines.append("%s: %s" % (item_id, label))
        if len(lines) > 5:
            lines = lines[:-1]
        elif len(lines) >= 3:
            lines = lines[::-1]
        return "Sure, here are the labels:\n" + "\n".join(lines)


def make_items(n):
    texts = ["I was charged twice", "the app shows an error", "what are your hours", "refund my payment", "it will freeze on login",
             "please send an invoice", "hello there", "the page is broken"]
    return [{"id": "t%02d" % i, "text": texts[i % len(texts)]} for i in range(n)]


def expected(items):
    out = {}
    for it in items:
        ws = set(re.findall(r"[a-z]+", it["text"].lower()))
        out[it["id"]] = next((l for l, v in LABEL_WORDS.items() if ws & v), "other")
    return out
'''

_BATCH_HIDDEN = r'''
BIG = {"id": "huge", "text": " ".join(["word"] * 500)}
'''

add(dict(
    slug="pe-batch-pack-parse", title="Batching requests: pack, prompt, parse and retry what the model dropped", category="Build",
    difficulty="medium", minutes=30, xp=200,
    summary="Cut 40 single-ticket calls to a handful: pack items under a token budget, build a numbered prompt, parse replies in any order with chatter and missing lines, and re-ask only for the items that came back empty.",
    symptom="A nightly job sends one API call per ticket and pays the 200-token instruction preamble 10,000 times; the first batching attempt lost tickets because the model skips the last item of long batches.",
    instructions=(
        "Implement in solution.py:\n"
        "  pack_batches(items, max_tokens, overhead) -> (batches, oversize): keep order, start a new batch when adding the next item would push "
        "overhead + sum(tokens(text) + 2) over max_tokens; an item that cannot fit even alone goes to `oversize` (a list of items) instead.\n"
        "  build_prompt(batch) -> text with one 'ID: text' line per item after an instruction line.\n"
        "  parse_reply(reply, batch) -> {id: label or None}: lines 'ID: label' (also 'ID - label', 'ID) label'), any order, ignore chatter and unknown ids, "
        "first answer wins, lowercase the label, ids the model skipped map to None.\n"
        "  classify_all(items, model, max_tokens=60, overhead=12) -> {id: label}: batch, call the model, and re-ask ONCE for the ids still None by "
        "calling the model again with only those items (one batch per call, packed the same way). Oversize items are classified on their own, one call each.\n"
        "The stub model (below) drops the last item of batches over 5, answers in reverse order for 3 to 5 items and chats. Check Solution needs every label right and fewer calls than items."),
    learner_starter='''"""Batching helpers. tokens() and StubModel come from the lab world below."""
import re


def pack_batches(items, max_tokens, overhead):
    return [[it] for it in items], []


def build_prompt(batch):
    return batch[0]["text"]


def parse_reply(reply, batch):
    return {it["id"]: reply.strip() for it in batch}


def classify_all(items, model, max_tokens=60, overhead=12):
    out = {}
    for it in items:
        out.update(parse_reply(model(build_prompt([it])), [it]))
    return out
''',
    learner_ref='''"""Batching helpers. tokens() and StubModel come from the lab world below."""
import re


def _cost(item):
    return tokens(item["text"]) + 2


def pack_batches(items, max_tokens, overhead):
    batches, oversize, current, used = [], [], [], overhead
    for it in items:
        if overhead + _cost(it) > max_tokens:
            oversize.append(it)
            continue
        if used + _cost(it) > max_tokens:
            batches.append(current)
            current, used = [], overhead
        current.append(it)
        used += _cost(it)
    if current:
        batches.append(current)
    return batches, oversize


def build_prompt(batch):
    return "Label each line as billing, bug or other. Reply with one 'ID: label' per line.\\n" + "\\n".join("%s: %s" % (it["id"], it["text"]) for it in batch)


def parse_reply(reply, batch):
    ids = {it["id"] for it in batch}
    out = {it["id"]: None for it in batch}
    for line in reply.splitlines():
        m = re.match(r"\\s*(\\w+)\\s*(?::|-|\\))\\s*([A-Za-z_]+)\\s*$", line)
        if m and m.group(1) in ids and out[m.group(1)] is None:
            out[m.group(1)] = m.group(2).lower()
    return out


def classify_all(items, model, max_tokens=60, overhead=12):
    result = {}
    batches, oversize = pack_batches(items, max_tokens, overhead)
    by_id = {it["id"]: it for it in items}
    for batch in batches:
        result.update(parse_reply(model(build_prompt(batch)), batch))
    for it in oversize:
        result.update(parse_reply(model(build_prompt([it])), [it]))
    missing = [by_id[i] for i, v in result.items() if v is None]
    if missing:
        retry, _ = pack_batches(missing, max_tokens, overhead)
        for batch in retry:
            result.update({k: v for k, v in parse_reply(model(build_prompt(batch)), batch).items() if v is not None})
    return result
''',
    world=_BATCH_WORLD, hidden_world=_BATCH_HIDDEN,
    demo='''
model = StubModel()
items = make_items(12)
got = classify_all(items, model)
print("correct:", sum(got.get(k) == v for k, v in expected(items).items()), "of", len(items), "| model calls:", model.requests)
''',
    visible=[
        ("pack_batches keeps every item once, in order", '''
            items = W.make_items(10)
            batches, oversize = pack_batches(items, 60, 12)
            assert [it["id"] for b in batches for it in b] == [it["id"] for it in items] and not oversize
        '''),
        ("parse_reply reads 'ID: label' lines", '''
            b = W.make_items(2)
            assert parse_reply("t00: bug\\nt01: other", b) == {"t00": "bug", "t01": "other"}
        '''),
    ],
    hidden=[
        ("batches respect the token budget and the order of the items", '''
            items = W.make_items(25)
            for mt in (40, 60, 100):
                batches, oversize = pack_batches(items, mt, 12)
                assert not oversize
                for b in batches:
                    assert 12 + sum(W.tokens(i["text"]) + 2 for i in b) <= mt, (mt, b)
                assert [i["id"] for b in batches for i in b] == [i["id"] for i in items]
        '''),
        ("an item that cannot fit alone is returned as oversize, not packed", '''
            items = W.make_items(3) + [W.BIG] + W.make_items(2)
            batches, oversize = pack_batches(items, 60, 12)
            assert oversize == [W.BIG]
            assert all(W.BIG not in b for b in batches)
        '''),
        ("batches are as large as the budget allows (no needless extra calls)", '''
            items = W.make_items(20)
            batches, _ = pack_batches(items, 100, 12)
            assert len(batches) <= 4, len(batches)
        '''),
        ("parse_reply copes with order, chatter, other separators, unknown ids and duplicates", '''
            b = W.make_items(4)
            reply = "Sure! Here you go:\\nt03: Other\\nt02 - BUG\\nt01) billing\\nzz99: bug\\nt01: other\\nthat is all"
            assert parse_reply(reply, b) == {"t00": None, "t01": "billing", "t02": "bug", "t03": "other"}
        '''),
        ("build_prompt puts every item on its own 'ID: text' line", '''
            b = W.make_items(3)
            p = build_prompt(b)
            for it in b:
                assert "%s: %s" % (it["id"], it["text"]) in p.splitlines()
        '''),
        ("classify_all labels every item correctly even though the model drops the last item of long batches", '''
            items = W.make_items(30)
            m = W.StubModel()
            got = classify_all(items, m)
            assert got == W.expected(items), [k for k in W.expected(items) if got.get(k) != W.expected(items)[k]]
        '''),
        ("classify_all makes far fewer calls than items, and retries only what was missing", '''
            items = W.make_items(40)
            m = W.StubModel()
            classify_all(items, m)
            assert m.requests < 14, m.requests
            retries = [p for p in m.prompts[-2:]]
            assert all(p.count("\\n") <= 12 for p in retries)
        '''),
        ("an oversize item is classified alone", '''
            items = W.make_items(3) + [W.BIG]
            m = W.StubModel()
            got = classify_all(items, m)
            assert set(got) == {i["id"] for i in items} and all(v is not None for v in got.values())
        '''),
    ],
    hints=[
        (0, "Run it: one call per item. How many instruction tokens did that cost? And what would a bigger batch risk?"),
        (10, "Batching has four parts: packing (budget), prompting (a parseable format), parsing (the reply is never as tidy as you asked) and recovery (the model silently skips items)."),
        (25, "pack_batches adds items while overhead + sum(tokens + 2) <= max_tokens; parse_reply matches r'(\\\\w+)\\\\s*(?::|-|\\\\))\\\\s*(\\\\w+)' per line and starts from {id: None}; classify_all re-asks for the ids that are still None."),
        (40, "Reject unknown ids and later duplicates in parse_reply, otherwise a chatty reply overwrites a good label. Route oversize items to their own one-item calls."),
        (60, "Retry only the missing items, packed again with pack_batches, and merge only non-None labels so a retry cannot erase an earlier answer."),
    ],
    explanation=("Batching amortises the instruction overhead but moves risk into parsing and completeness. Pack under an explicit token "
                 "budget, give every item an id, parse leniently and strictly at once (any order, ignore chatter, first answer wins), "
                 "and always reconcile: any id without an answer is re-asked, alone or in a small batch."),
    learn=["Token-budget packing", "Id-keyed prompts and replies", "Lenient parsing of model replies", "Reconciling missing items with a targeted retry"],
    limits=["The stub's habits (drop the last item, reverse order, chat) are exaggerated versions of real failure modes.",
            "Hosted batch APIs (asynchronous, discounted) are a different mechanism with the same packing and reconciliation needs."],
))
