"""Prompt-engineering labs, part D: evaluation and output-handling code (LLM-as-judge, citations, tool-call parsing, schema retry, A/B testing)."""
from __future__ import annotations

LABS: dict[str, dict] = {}


def add(spec: dict) -> None:
    spec.setdefault("tech", "prompt-engineering")
    LABS[spec["slug"]] = spec


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 1. LLM-as-judge with position bias
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_JUDGE_WORLD = r'''
import re

FACTS = {
    "why is the sky blue": ["rayleigh", "scatter", "wavelength", "shorter"],
    "what does a vpn do": ["encrypt", "tunnel", "ip address", "server"],
    "how does caching help": ["repeat", "latency", "memory", "cost"],
}


def quality(question, answer):
    key = question.lower().strip(" ?")
    return sum(f in answer.lower() for f in FACTS[key])


class Judge:
    """STUB MODEL v1 (a position-biased LLM judge). Its prompt must contain two single-line answers: 'Answer A: ...' and
    'Answer B: ...' plus 'Question: ...'. quality = how many of the question's key facts an answer mentions. Like real judges it
    favours the FIRST answer: B wins only if it has at least TWO more key facts than A, otherwise A wins. It also words its
    verdict differently on each call: 'Verdict: X', '**X**', or 'I prefer answer X because it covers more.' `.calls` is the list of prompts."""

    FORMS = ["Verdict: %s", "**%s**", "I prefer answer %s because it covers more."]

    def __init__(self):
        self.calls = []

    def __call__(self, prompt):
        self.calls.append(prompt)
        q = re.search(r"^Question: (.+)$", prompt, re.M).group(1)
        a = re.search(r"^Answer A: (.*)$", prompt, re.M).group(1)
        b = re.search(r"^Answer B: (.*)$", prompt, re.M).group(1)
        winner = "B" if quality(q, b) - quality(q, a) >= 2 else "A"
        return self.FORMS[(len(self.calls) - 1) % 3] % winner


VERDICT_CASES = [
    ("A", "A"), ("  **B**  ", "B"), ("Verdict: B", "B"), ("The winner is A.", "A"),
    ("I prefer answer B because it covers more.", "B"), ("Both answers are fine.", None),
    ("I choose A. Answer B is longer.", "A"), ("", None),
]
'''

_JUDGE_HIDDEN = r'''
Q = "Why is the sky blue?"
CLEAR_X = "Rayleigh scattering sends shorter wavelength light in every direction."          # 3 facts
CLEAR_Y = "Because of the atmosphere."                                                      # 0 facts
CLOSE_X = "Air scatter light."                                                              # 1 fact
CLOSE_Y = "Rayleigh effect on shorter light."                                               # 2 facts
PAIRS = [(Q, CLEAR_X, CLEAR_Y, "x"), (Q, CLEAR_Y, CLEAR_X, "y"), (Q, CLOSE_X, CLOSE_Y, "tie"), (Q, CLOSE_Y, CLOSE_X, "tie")]
'''

add(dict(
    slug="pe-judge-position-bias", title="LLM-as-judge: parse verdicts and cancel position bias", category="Build",
    difficulty="hard", minutes=30, xp=200,
    summary="Build a pairwise judge that asks twice with the answers swapped, accepts a winner only when both orders agree, parses verdicts written in three different styles and reports a win rate with ties counted as half.",
    symptom="A/B comparisons of two prompt versions keep crowning whichever answer is printed first; the team's 'v2 wins 80%' report turned out to be position bias.",
    instructions=(
        "Implement in solution.py:\n"
        "  parse_verdict(text) -> 'A' | 'B' | None: strip markdown asterisks and spaces; a reply that is only A or B is that letter; otherwise the FIRST match of "
        "(verdict|winner|better|best|choose|chose|pick|prefer) followed by optional 'is' and optional 'answer' and then A or B; anything else is None.\n"
        "  build_judge_prompt(question, a, b) -> text with the lines 'Question: ...', 'Answer A: ...', 'Answer B: ...' and a final instruction.\n"
        "  judge_pair(judge, question, x, y) -> 'x' | 'y' | 'tie': ask once with x as A and once with x as B; a winner counts only when both runs name the same answer; "
        "disagreement or an unparsable verdict is a 'tie'.\n"
        "  win_rate(judge, cases) -> {'x': n, 'y': n, 'tie': n, 'score_x': (x + 0.5*tie)/len(cases)} for cases (question, x, y).\n"
        "Judge (below) is the biased stub. Run shows its raw bias; Check Solution needs consistent winners for clear gaps and ties for close ones."),
    learner_starter='''"""Pairwise LLM judge helpers. Judge (below the LAB WORLD marker) is the stub model."""
import re


def parse_verdict(text):
    return text.strip()[:1] or None


def build_judge_prompt(question, a, b):
    return "Question: %s\\nAnswer A: %s\\nAnswer B: %s\\nWhich is better?" % (question, a, b)


def judge_pair(judge, question, x, y):
    return "x" if parse_verdict(judge(build_judge_prompt(question, x, y))) == "A" else "y"


def win_rate(judge, cases):
    return {"x": 0, "y": 0, "tie": 0, "score_x": 0.0}
''',
    learner_ref='''"""Pairwise LLM judge helpers. Judge (below the LAB WORLD marker) is the stub model."""
import re

_VERDICT = re.compile(r"(?:verdict|winner|better|best|choose|chose|pick|prefer)\\W+(?:is\\W+)?(?:answer\\W+)?([AB])\\b", re.I)


def parse_verdict(text):
    plain = text.replace("*", "").strip()
    if plain in ("A", "B"):
        return plain
    m = _VERDICT.search(plain)
    return m.group(1).upper() if m else None


def build_judge_prompt(question, a, b):
    return ("You are grading two answers. Judge correctness and completeness, not length or order.\\n"
            "Question: %s\\nAnswer A: %s\\nAnswer B: %s\\nWhich answer is better? Reply with A or B." % (question, a, b))


def judge_pair(judge, question, x, y):
    first = parse_verdict(judge(build_judge_prompt(question, x, y)))
    second = parse_verdict(judge(build_judge_prompt(question, y, x)))
    if first == "A" and second == "B":
        return "x"
    if first == "B" and second == "A":
        return "y"
    return "tie"


def win_rate(judge, cases):
    out = {"x": 0, "y": 0, "tie": 0}
    for question, x, y in cases:
        out[judge_pair(judge, question, x, y)] += 1
    out["score_x"] = (out["x"] + 0.5 * out["tie"]) / len(cases) if cases else 0.0
    return out
''',
    world=_JUDGE_WORLD, hidden_world=_JUDGE_HIDDEN,
    demo='''
j = Judge()
q = "Why is the sky blue?"
good = "Rayleigh scattering sends shorter wavelength light everywhere."
poor = "Because of the atmosphere."
print("one ordering only:", parse_verdict(j(build_judge_prompt(q, good, poor))), "| swapped:", parse_verdict(j(build_judge_prompt(q, poor, good))))
print("judge_pair:", judge_pair(Judge(), q, good, poor))
''',
    visible=[
        ("parse_verdict reads a bare letter", '''
            assert parse_verdict("B") == "B" and parse_verdict("A") == "A"
        '''),
        ("build_judge_prompt has the three labelled lines", '''
            p = build_judge_prompt("Q?", "first", "second")
            lines = p.splitlines()
            assert "Question: Q?" in lines and "Answer A: first" in lines and "Answer B: second" in lines
        '''),
    ],
    hidden=[
        ("parse_verdict handles every verdict style", '''
            for text, want in W.VERDICT_CASES:
                assert parse_verdict(text) == want, (text, parse_verdict(text), want)
        '''),
        ("a clear winner wins in both positions", '''
            j = W.Judge()
            assert judge_pair(j, W.Q, W.CLEAR_X, W.CLEAR_Y) == "x"
            assert judge_pair(W.Judge(), W.Q, W.CLEAR_Y, W.CLEAR_X) == "y"
        '''),
        ("a close pair is a tie, never the answer printed first", '''
            assert judge_pair(W.Judge(), W.Q, W.CLOSE_X, W.CLOSE_Y) == "tie"
            assert judge_pair(W.Judge(), W.Q, W.CLOSE_Y, W.CLOSE_X) == "tie"
        '''),
        ("each pair is judged exactly twice, once per order", '''
            j = W.Judge()
            judge_pair(j, W.Q, W.CLEAR_X, W.CLEAR_Y)
            assert len(j.calls) == 2
            first, second = j.calls
            assert "Answer A: %s" % W.CLEAR_X in first.splitlines() and "Answer B: %s" % W.CLEAR_Y in first.splitlines()
            assert "Answer A: %s" % W.CLEAR_Y in second.splitlines() and "Answer B: %s" % W.CLEAR_X in second.splitlines()
        '''),
        ("a judge that cannot be parsed gives a tie, not a crash", '''
            assert judge_pair(lambda p: "I cannot decide.", W.Q, "a", "b") == "tie"
            assert judge_pair(lambda p: "", W.Q, "a", "b") == "tie"
        '''),
        ("win_rate counts wins, losses and ties and scores ties as half", '''
            cases = [(q, x, y) for q, x, y, _w in W.PAIRS]
            r = win_rate(W.Judge(), cases)
            assert (r["x"], r["y"], r["tie"]) == (1, 1, 2), r
            assert abs(r["score_x"] - 0.5) < 1e-9
            r = win_rate(W.Judge(), [(W.Q, W.CLEAR_X, W.CLEAR_Y)] * 3)
            assert r == {"x": 3, "y": 0, "tie": 0, "score_x": 1.0}, r
            assert win_rate(W.Judge(), [])["score_x"] == 0.0
        '''),
        ("the judge prompt does not leak which answer is 'mine'", '''
            p = build_judge_prompt("Q?", "first", "second").lower()
            assert "answer x" not in p and "mine" not in p
        '''),
    ],
    hints=[
        (0, "Run it: the same two answers get different winners depending on the order they are printed in. What does that say about trusting a single judging call?"),
        (10, "A judge's verdict is only evidence if it survives a swap. Ask twice with the answers in opposite positions and keep only agreements."),
        (25, "judge_pair must translate letters back to answers: first run x is A, second run x is B. 'x' wins only if the first verdict is A and the second is B."),
        (40, "parse_verdict: remove '*', accept a lone A/B, then use one regex with the verbs verdict|winner|better|best|choose|chose|pick|prefer and an optional 'is' and 'answer'; search takes the FIRST match."),
        (60, "Everything else is a tie: first == second (both A or both B) and None are all 'tie'. win_rate adds up the three outcomes and score_x = (x + 0.5*tie)/len(cases)."),
    ],
    explanation=("LLM judges favour position, length and style. The cheap, robust countermeasure is to judge every pair twice with the order "
                 "swapped and treat disagreement as a tie. Parsing must be tolerant of how verdicts are phrased, and a failed parse is "
                 "an abstention, never a silent default."),
    learn=["Position bias in LLM-as-judge setups", "Swapping order to cancel it", "Tolerant verdict parsing", "Scoring ties honestly"],
    limits=["The Judge is a rule-based stub whose bias is exaggerated and deterministic; real judges are noisy and biased in more ways (length, style, self-preference).",
            "Calibrate any judge against human labels before trusting its win rates."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 2. citation verifier
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_CITE_WORLD = r'''
import re

SOURCES = {
    "S1": "Refunds are issued to the original payment method within five business days of approval.",
    "S2": "Premium plans include priority support and a dedicated account manager.",
    "S3": "Accounts inactive for twelve months are archived and can be restored on request.",
}
'''

_CITE_HIDDEN = r'''
CASES = [
    ("Refunds go to the original payment method within five business days [S1].", True, [], [], []),
    ("Premium plans include a dedicated account manager [S2]. Refunds are approved within five business days [S1].", True, [], [], []),
    ("Premium customers get free hardware upgrades every year [S2].", False, [], [], ["Premium customers get free hardware upgrades every year [S2]."]),
    ("Archived accounts can be restored on request [S3]. Archived accounts are deleted after two years.", False,
     ["Archived accounts are deleted after two years."], [], []),
    ("Accounts inactive for twelve months are archived [S4].", False, [], ["S4"], []),
    ("Premium plans include priority support and account managers [S2, S1].", True, [], [], []),
    ("I do not know the answer from the sources.", True, [], [], []),
    ("Refunds are issued within five business days [S1]. Not enough information about shipping.", True, [], [], []),
]
'''

add(dict(
    slug="pe-citation-verifier", title="Hallucination guard: verify every sentence of an answer against its cited sources", category="Harden",
    difficulty="hard", minutes=30, xp=200,
    summary="Write verify_answer: split an answer into sentences, find [S1]-style citations, and report uncited claims, unknown source ids and cited sentences the source text does not support.",
    symptom="The RAG assistant cites sources but nobody checks them: an answer invented a 'free hardware upgrade' and attached [S2] to it, and a sentence with no citation at all went to a customer.",
    instructions=(
        "Implement verify_answer(answer, sources) -> dict in solution.py (sources = {'S1': text, ...}). Split the answer into sentences at . ! ? followed by whitespace. "
        "A citation is [S1] or [S1, S2] (ids of the form S plus digits). Per sentence:\n"
        "  * hedges ('I do not know...', 'Not enough information...', 'The sources do not...') are exempt;\n"
        "  * no citation -> goes to 'uncited' (the sentence text, stripped);\n"
        "  * a cited id that is not in sources -> goes to 'unknown_ids' (unique, in order of appearance); such a sentence is not checked further;\n"
        "  * known ids: SUPPORT means at least half of the sentence's content words (letters only, 4+ characters, citations removed, minus the STOP set) occur "
        "as words in the union of the cited sources; otherwise the sentence goes to 'unsupported'.\n"
        "Return {'ok': bool (nothing wrong), 'uncited': [...], 'unknown_ids': [...], 'unsupported': [...], 'cited_ids': sorted valid ids used}.\n"
        "Check Solution runs answers you have not seen."),
    learner_starter='''"""Citation verifier. SOURCES and STOP come from the lab world below."""
import re


def verify_answer(answer, sources):
    return {"ok": "[" in answer, "uncited": [], "unknown_ids": [], "unsupported": [], "cited_ids": []}
''',
    learner_ref='''"""Citation verifier. SOURCES and STOP come from the lab world below."""
import re

_CITE = re.compile(r"\\[(S\\d+(?:\\s*,\\s*S\\d+)*)\\]")
_HEDGE = re.compile(r"^(?:i (?:do not|don't) know|not enough information|the sources? (?:do|does) not)", re.I)


def _content_words(text):
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 4 and w not in STOP}


def verify_answer(answer, sources):
    uncited, unknown, unsupported, used = [], [], [], set()
    for sentence in re.split(r"(?<=[.!?])\\s+", answer.strip()):
        sentence = sentence.strip()
        if not sentence or _HEDGE.match(sentence):
            continue
        ids = [i.strip() for m in _CITE.finditer(sentence) for i in m.group(1).split(",")]
        if not ids:
            uncited.append(sentence)
            continue
        bad = [i for i in ids if i not in sources]
        for i in bad:
            if i not in unknown:
                unknown.append(i)
        if bad:
            continue
        used.update(ids)
        words = _content_words(_CITE.sub("", sentence))
        pool = set()
        for i in ids:
            pool |= set(re.findall(r"[a-z]+", sources[i].lower()))
        if words and len(words & pool) / len(words) < 0.5:
            unsupported.append(sentence)
    return {"ok": not (uncited or unknown or unsupported), "uncited": uncited, "unknown_ids": unknown,
            "unsupported": unsupported, "cited_ids": sorted(used)}
''',
    world=_CITE_WORLD + '\nSTOP = {"that", "this", "with", "from", "have", "been", "were", "will", "would", "about", "there", "their", "which", "also", "they", "when", "than", "your", "into"}\n',
    hidden_world=_CITE_HIDDEN,
    demo='''
print(verify_answer("Premium customers get free hardware upgrades every year [S2]. Refunds arrive in five business days.", SOURCES))
''',
    visible=[
        ("a supported, cited sentence passes", '''
            r = verify_answer("Refunds go to the original payment method [S1].", W.SOURCES)
            assert r["ok"] is True and r["cited_ids"] == ["S1"]
        '''),
        ("a sentence with no citation is reported", '''
            r = verify_answer("Refunds are fast.", W.SOURCES)
            assert r["uncited"] == ["Refunds are fast."] and r["ok"] is False
        '''),
    ],
    hidden=[
        ("every case: ok flag, uncited, unknown ids and unsupported sentences", '''
            for answer, ok, uncited, unknown, unsupported in W.CASES:
                r = verify_answer(answer, W.SOURCES)
                assert r["ok"] is ok, (answer, r)
                assert r["uncited"] == uncited, (answer, r)
                assert r["unknown_ids"] == unknown, (answer, r)
                assert r["unsupported"] == unsupported, (answer, r)
        '''),
        ("an invented fact with a real citation is caught as unsupported", '''
            r = verify_answer("Premium customers get free hardware upgrades every year [S2].", W.SOURCES)
            assert r["unsupported"] and r["ok"] is False
        '''),
        ("multi-citation sentences are supported by the union of their sources", '''
            r = verify_answer("Premium plans include priority support, and refunds arrive within five business days [S2, S1].", W.SOURCES)
            assert r["ok"] is True and r["cited_ids"] == ["S1", "S2"], r
        '''),
        ("cited_ids lists only valid ids that were used, sorted", '''
            r = verify_answer("Accounts are archived after twelve months [S3]. Refunds take five business days [S1]. Other facts [S9].", W.SOURCES)
            assert r["cited_ids"] == ["S1", "S3"] and r["unknown_ids"] == ["S9"], r
        '''),
        ("hedges are exempt and the empty answer is vacuously fine", '''
            assert verify_answer("The sources do not say.", W.SOURCES)["ok"] is True
            assert verify_answer("", W.SOURCES)["ok"] is True
        '''),
        ("unknown ids are unique and in order of appearance", '''
            r = verify_answer("One [S7]. Two [S8]. Three [S7, S8].", W.SOURCES)
            assert r["unknown_ids"] == ["S7", "S8"], r
        '''),
    ],
    hints=[
        (0, "Run it: the starter says ok as soon as the text contains a square bracket. Which of the three failures in the demo answer does it miss?"),
        (10, "A citation is a claim that a source supports the sentence. Verify claims one sentence at a time: is there a citation, does the source exist, does the source say it?"),
        (25, "Split on re.split(r'(?<=[.!?])\\\\s+', answer); find citations with r'\\\\[(S\\\\d+(?:\\\\s*,\\\\s*S\\\\d+)*)\\\\]'; build a word set from the cited source texts and compare with the sentence's content words (len >= 4, not in STOP)."),
        (40, "Remove citation tokens before extracting content words, otherwise 's1' pollutes the ratio; skip the support check for sentences with unknown ids and skip hedges that start with 'I do not know' or 'Not enough information'."),
        (60, "unsupported when len(words & pool) / len(words) < 0.5 and words is not empty; ok = not (uncited or unknown or unsupported); cited_ids is the sorted set of valid ids used."),
    ],
    explanation=("Citations are claims, so they need verification: every substantive sentence must cite, every cited id must exist, and the "
                 "cited text must actually support the sentence. A crude lexical overlap check catches invented facts cheaply; "
                 "stronger checks (an entailment model) are a drop-in replacement for the support test."),
    learn=["Treating citations as verifiable claims", "Three failure modes: uncited, unknown source, unsupported", "Overlap-based support checks and their limits",
           "Exempting honest abstentions"],
    limits=["Lexical overlap is a weak proxy for entailment: a sentence can reuse the source's words and still contradict it.",
            "The sentence splitter is naive (abbreviations, decimals); production code needs a real one."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 3. parse a messy tool call
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_TC_WORLD = r'''
import json, re

TOOLS = {
    "search": {"required": ["query"], "types": {"query": "string", "limit": "integer"}},
    "get_weather": {"required": ["city"], "types": {"city": "string", "celsius": "boolean"}},
    "add": {"required": ["a", "b"], "types": {"a": "number", "b": "number"}},
}
'''

_TC_HIDDEN = r'''
OK_CASES = [
    ('{"tool": "search", "args": {"query": "mcp servers"}}', "search", {"query": "mcp servers"}),
    ('Sure! I will search.\n```json\n{"tool": "search", "args": {"query": "rust", "limit": 5}}\n```\nDone.', "search", {"query": "rust", "limit": 5}),
    ('{"name": "get_weather", "arguments": "{\\"city\\": \\"Oslo\\", \\"celsius\\": \\"true\\"}"}', "get_weather", {"city": "Oslo", "celsius": True}),
    ('{"tool": "add", "args": {"a": "12.5", "b": 3,},}', "add", {"a": 12.5, "b": 3}),
    ('I would use {the search tool} like this: {"tool": "search", "args": {"query": "a {b} c"}} ok', "search", {"query": "a {b} c"}),
    ('{"tool": "add", "args": {"a": "7", "b": "8"}}', "add", {"a": 7, "b": 8}),
]
ERR_CASES = [
    ("I will just answer without a tool.", "no JSON object found"),
    ('{"tool": "search", "args": {"query": }', "invalid JSON"),
    ('{"args": {"query": "x"}}', "missing tool name"),
    ('{"tool": "delete_db", "args": {}}', "unknown tool 'delete_db'"),
    ('{"tool": "search", "args": {}}', "missing required argument 'query'"),
    ('{"tool": "search", "args": {"query": "x", "colour": "red"}}', "unknown argument 'colour'"),
    ('{"tool": "add", "args": {"a": "twelve", "b": 1}}', "argument 'a' must be a number"),
    ('{"tool": "search", "args": {"query": "x", "limit": 2.5}}', "argument 'limit' must be an integer"),
    ('{"tool": "get_weather", "args": {"city": "Oslo", "celsius": "maybe"}}', "argument 'celsius' must be a boolean"),
    ('{"tool": "add", "args": {"a": true, "b": 1}}', "argument 'a' must be a number"),
]
'''

add(dict(
    slug="pe-parse-tool-call", title="Parse a tool call out of a messy model reply and validate it", category="Fix",
    difficulty="hard", minutes=35, xp=200,
    summary="Models wrap JSON in prose and code fences, leave trailing commas, send arguments as a string and numbers as text; write parse_tool_call to extract, repair, validate and coerce, with exact error messages the agent can feed back.",
    symptom="The agent loop crashes with JSONDecodeError whenever the model says 'Sure!' before the JSON, and runs tools with arguments of the wrong type when it sends \"12\" instead of 12.",
    instructions=(
        "Implement parse_tool_call(reply, tools) in solution.py (tools is TOOLS in the world: required argument names and types). Return "
        "{'ok': True, 'name': ..., 'args': {...}} or {'ok': False, 'error': message}.\n"
        "Extraction: scan the reply for balanced {...} objects (respect quotes and escapes), try each from the left, remove trailing commas before } or ], and "
        "take the first that parses to a dict. Accept {'tool', 'args'} or {'name', 'arguments'}; 'arguments' may be a JSON string.\n"
        "Errors, checked in this order: 'no JSON object found' (no '{' at all), 'invalid JSON' (braces but nothing parses), 'missing tool name', "
        "\"unknown tool 'x'\", \"missing required argument 'y'\" (first missing, in the tool's order), \"unknown argument 'z'\", then types in argument order: "
        "\"argument 'p' must be a string / a number / an integer / a boolean\".\n"
        "Coercion: number/integer accept numeric strings ('12.5' -> 12.5, '7' -> 7); integer rejects 2.5; boolean accepts 'true'/'false'; bool is never a number. "
        "Check Solution runs replies you have not seen."),
    learner_starter='''"""Tool-call parser. TOOLS comes from the lab world below."""
import json
import re


def parse_tool_call(reply, tools):
    obj = json.loads(reply)
    return {"ok": True, "name": obj["tool"], "args": obj["args"]}
''',
    learner_ref='''"""Tool-call parser. TOOLS comes from the lab world below."""
import json
import re


def _objects(text):
    for start in (i for i, c in enumerate(text) if c == "{"):
        depth, in_str, esc = 0, False, False
        for j in range(start, len(text)):
            c = text[j]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    yield text[start:j + 1]
                    break


def _load(chunk):
    try:
        obj = json.loads(re.sub(r",\\s*([}\\]])", r"\\1", chunk))
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def _coerce(kind, value):
    if kind == "string":
        return value if isinstance(value, str) else None
    if kind in ("number", "integer"):
        if isinstance(value, bool):
            return None
        if isinstance(value, str):
            try:
                value = float(value) if "." in value or "e" in value.lower() else int(value)
            except ValueError:
                return None
        if kind == "integer":
            return value if isinstance(value, int) else None
        return value if isinstance(value, (int, float)) else None
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        return {"true": True, "false": False}.get(value) if isinstance(value, str) else None
    return value


def parse_tool_call(reply, tools):
    if "{" not in reply:
        return {"ok": False, "error": "no JSON object found"}
    obj = next((o for o in map(_load, _objects(reply)) if o is not None), None)
    if obj is None:
        return {"ok": False, "error": "invalid JSON"}
    name = obj.get("tool", obj.get("name"))
    args = obj.get("args", obj.get("arguments", {}))
    if isinstance(args, str):
        args = _load(args) if args.strip() else {}
        if args is None:
            return {"ok": False, "error": "invalid JSON"}
    if not isinstance(name, str) or not name:
        return {"ok": False, "error": "missing tool name"}
    if name not in tools:
        return {"ok": False, "error": "unknown tool %r" % name}
    spec = tools[name]
    for r in spec["required"]:
        if r not in args:
            return {"ok": False, "error": "missing required argument %r" % r}
    for k in args:
        if k not in spec["types"]:
            return {"ok": False, "error": "unknown argument %r" % k}
    clean = {}
    for k, v in args.items():
        c = _coerce(spec["types"][k], v)
        if c is None:
            kind = spec["types"][k]
            return {"ok": False, "error": "argument %r must be %s %s" % (k, "an" if kind == "integer" else "a", kind)}
        clean[k] = c
    return {"ok": True, "name": name, "args": clean}
''',
    world=_TC_WORLD, hidden_world=_TC_HIDDEN,
    demo='''
for reply in ['{"tool": "search", "args": {"query": "mcp"}}', 'Sure! Here you go:\\n```json\\n{"tool": "search", "args": {"query": "mcp"}}\\n```']:
    try:
        print(parse_tool_call(reply, TOOLS))
    except Exception as exc:
        print("crash:", type(exc).__name__, exc)
''',
    visible=[
        ("a clean call parses", '''
            r = parse_tool_call('{"tool": "search", "args": {"query": "x"}}', W.TOOLS)
            assert r == {"ok": True, "name": "search", "args": {"query": "x"}}, r
        '''),
        ("prose before the JSON is tolerated", '''
            r = parse_tool_call('Sure! {"tool": "search", "args": {"query": "x"}}', W.TOOLS)
            assert r["ok"] is True, r
        '''),
    ],
    hidden=[
        ("messy but valid replies are parsed and coerced", '''
            for reply, name, args in W.OK_CASES:
                r = parse_tool_call(reply, W.TOOLS)
                assert r == {"ok": True, "name": name, "args": args}, (reply, r)
        '''),
        ("every error has the exact message, in the documented order", '''
            for reply, msg in W.ERR_CASES:
                r = parse_tool_call(reply, W.TOOLS)
                assert r == {"ok": False, "error": msg}, (reply, r)
        '''),
        ("coercion keeps types honest: integers stay ints, numbers are never bools", '''
            r = parse_tool_call('{"tool": "add", "args": {"a": "3", "b": "4.0"}}', W.TOOLS)
            assert r["args"] == {"a": 3, "b": 4.0} and type(r["args"]["a"]) is int
            r = parse_tool_call('{"tool": "search", "args": {"query": "x", "limit": "10"}}', W.TOOLS)
            assert r["args"]["limit"] == 10 and type(r["args"]["limit"]) is int
        '''),
        ("braces inside strings and in earlier prose do not confuse extraction", '''
            r = parse_tool_call('Use {braces} first, then {"tool": "search", "args": {"query": "}{"}} thanks }', W.TOOLS)
            assert r == {"ok": True, "name": "search", "args": {"query": "}{"}}, r
        '''),
        ("the first valid object wins when there are several", '''
            reply = '{"tool": "search", "args": {"query": "first"}} then {"tool": "search", "args": {"query": "second"}}'
            assert parse_tool_call(reply, W.TOOLS)["args"] == {"query": "first"}
        '''),
        ("the parser never raises", '''
            for junk in ["", "{", "}{", "[1,2]", "null", '{"tool": 5}', '{"tool": "add", "arguments": "not json"}', "\\u0000{"]:
                r = parse_tool_call(junk, W.TOOLS)
                assert r["ok"] is False and isinstance(r["error"], str), (junk, r)
        '''),
    ],
    hints=[
        (0, "Run it: the first reply parses, the second crashes. What did the model add around the JSON?"),
        (10, "Do not trust the reply to be only JSON. Find the object yourself, repair the commonest damage, then validate against what the tool declares."),
        (25, "Walk the text with a depth counter that ignores braces inside strings (track in_str and a backslash escape); yield each balanced chunk and json.loads it after re.sub(r',\\\\s*([}\\\\]])', r'\\\\1', chunk)."),
        (40, "Validation order matters because the error text is fed back to the model: tool name, unknown tool, required, unknown arguments, then types in the order the arguments appear. 'arguments' may itself be a JSON string."),
        (60, "_coerce(kind, value): numeric strings via int()/float(), reject bool for number/integer, integer needs an int, boolean accepts 'true'/'false'. Return None on failure and turn that into \"argument 'p' must be a number\"."),
    ],
    explanation=("Tool calls from a model are untrusted text that merely looks like JSON. Extract defensively, repair only the failure "
                 "modes you have seen, validate against the declared schema, coerce only where it is safe, and return precise errors "
                 "so the model can correct itself on the next turn. The parser must never raise."),
    learn=["String-aware brace matching", "Repairing trailing commas and string-encoded arguments", "Validating against a declared tool schema",
           "Writing error messages a model can act on"],
    limits=["Real function-calling APIs return structured arguments and avoid most of this; the same validation still applies to what they return.",
            "Only a small repertoire of repairs is implemented; do not guess at unbounded malformed text."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 4. schema validation + repair loop
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_SCHEMA_WORLD = r'''
import json, re

SCHEMA = {
    "type": "object",
    "required": ["name", "age", "role"],
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string"},
        "age": {"type": "integer", "minimum": 0, "maximum": 120},
        "role": {"type": "string", "enum": ["admin", "member", "guest"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "active": {"type": "boolean"},
    },
}


class FlakyModel:
    """STUB MODEL v1 (an LLM that returns invalid JSON and fixes it only when told exactly what was wrong). Calls are counted in `.prompts`.
    Reply 1: a fenced block with age as a string. If the prompt shows the error line "$.age: expected integer, got string" it answers
    correctly next time; if it shows 'invalid JSON' it stops adding prose. `stubborn=True` never improves."""

    def __init__(self, stubborn=False, broken_first=False):
        self.prompts, self.stubborn, self.broken_first = [], stubborn, broken_first

    def __call__(self, prompt):
        self.prompts.append(prompt)
        n = len(self.prompts)
        if self.stubborn:
            return '```json\n{"name": "Dana", "age": "42", "role": "boss"}\n```'
        if n == 1 and self.broken_first:
            return 'Here you go: {"name": "Dana", "age": 42,'
        if "expected integer, got string" not in prompt and n == 1:
            return '```json\n{"name": "Dana", "age": "42", "role": "admin"}\n```'
        if "is not one of" not in prompt and "role" in prompt and "age" in prompt and n == 2 and not self.broken_first:
            return '{"name": "Dana", "age": 42, "role": "boss"}'
        return '{"name": "Dana", "age": 42, "role": "admin", "tags": ["x"]}'
'''

_SCHEMA_HIDDEN = r'''
VALID = {"name": "Dana", "age": 42, "role": "admin", "tags": ["a", "b"], "active": True}
CASES = [
    ({"name": "Dana", "age": 42, "role": "admin"}, []),
    ({"name": "Dana", "role": "admin"}, ["$: missing required property 'age'"]),
    ({"name": "Dana", "age": "42", "role": "admin"}, ["$.age: expected integer, got string"]),
    ({"name": "Dana", "age": 42.5, "role": "admin"}, ["$.age: expected integer, got number"]),
    ({"name": "Dana", "age": True, "role": "admin"}, ["$.age: expected integer, got boolean"]),
    ({"name": "Dana", "age": 130, "role": "admin"}, ["$.age: 130 is greater than maximum 120"]),
    ({"name": "Dana", "age": -1, "role": "admin"}, ["$.age: -1 is less than minimum 0"]),
    ({"name": "Dana", "age": 42, "role": "boss"}, ["$.role: 'boss' is not one of ['admin', 'member', 'guest']"]),
    ({"name": "Dana", "age": 42, "role": "admin", "tags": ["a", 3]}, ["$.tags[1]: expected string, got integer"]),
    ({"name": "Dana", "age": 42, "role": "admin", "extra": 1}, ["$.extra: additional property not allowed"]),
    ({"name": 7, "age": "x"}, ["$: missing required property 'role'", "$.name: expected string, got integer", "$.age: expected integer, got string"]),
    ([1], ["$: expected object, got array"]),
]
'''

add(dict(
    slug="pe-schema-validate-retry", title="Structured output: validate against a schema and repair with the error text", category="Build",
    difficulty="hard", minutes=35, xp=200,
    summary="Implement a small JSON-schema validator with exact error paths and a retry loop that feeds the validator's errors back to the model until the output is valid or the budget is spent.",
    symptom="Roughly 4% of the model's JSON replies fail downstream validation (age as a string, an unknown role, a stray key); each failure becomes a support ticket instead of a retry.",
    instructions=(
        "Implement in solution.py:\n"
        "  validate(obj, schema) -> list of error strings. Supported keywords: type (object, array, string, number, integer, boolean), required, properties, "
        "additionalProperties (false), enum, minimum, maximum, items. Paths: '$' root, '.key', '[i]'. Messages: \"$.age: expected integer, got string\" "
        "(type names of the VALUE are object, array, string, number, integer, boolean, null; bool is not a number; 42.0 counts as integer), "
        "\"$: missing required property 'age'\", \"$.role: 'boss' is not one of ['admin', 'member', 'guest']\", \"$.age: 130 is greater than maximum 120\", "
        "\"$.age: -1 is less than minimum 0\", \"$.extra: additional property not allowed\". Order: required (schema order), then each property in the SCHEMA's "
        "property order, then additional properties in the object's order.\n"
        "  call_with_retry(model, prompt, schema, max_retries=2) -> {'data': obj, 'attempts': n}: reply = model(prompt); strip ```json fences; json.loads; "
        "validate; if invalid, call again with the original prompt + '\\n\\nYour previous reply was rejected:\\n- ' + the errors joined by '\\n- ' (a JSON syntax problem "
        "is reported as 'invalid JSON: <message>'); at most 1 + max_retries calls, then raise ValueError('output still invalid after N attempts: ' + the last errors joined by '; ').\n"
        "Check Solution runs objects and a flaky stub model you have not seen."),
    learner_starter='''"""Schema validation and retry. SCHEMA and FlakyModel come from the lab world below."""
import json


def validate(obj, schema):
    return []


def call_with_retry(model, prompt, schema, max_retries=2):
    return {"data": json.loads(model(prompt)), "attempts": 1}
''',
    learner_ref='''"""Schema validation and retry. SCHEMA and FlakyModel come from the lab world below."""
import json
import re


def _type_of(v):
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    return {str: "string", list: "array", dict: "object", type(None): "null"}[type(v)]


def _is(kind, v):
    t = _type_of(v)
    if kind == "number":
        return t in ("integer", "number")
    if kind == "integer":
        return t == "integer" or (t == "number" and v.is_integer())
    return t == kind


def validate(obj, schema, path="$"):
    errors = []
    kind = schema.get("type")
    if kind and not _is(kind, obj):
        return ["%s: expected %s, got %s" % (path, kind, _type_of(obj))]
    if "enum" in schema and obj not in schema["enum"]:
        errors.append("%s: %r is not one of %r" % (path, obj, schema["enum"]))
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errors.append("%s: %r is less than minimum %r" % (path, obj, schema["minimum"]))
        if "maximum" in schema and obj > schema["maximum"]:
            errors.append("%s: %r is greater than maximum %r" % (path, obj, schema["maximum"]))
    if isinstance(obj, dict):
        for name in schema.get("required", []):
            if name not in obj:
                errors.append("%s: missing required property %r" % (path, name))
        props = schema.get("properties", {})
        for name, sub in props.items():
            if name in obj:
                errors += validate(obj[name], sub, "%s.%s" % (path, name))
        if schema.get("additionalProperties") is False:
            for name in obj:
                if name not in props:
                    errors.append("%s.%s: additional property not allowed" % (path, name))
    if isinstance(obj, list) and "items" in schema:
        for i, item in enumerate(obj):
            errors += validate(item, schema["items"], "%s[%d]" % (path, i))
    return errors


def _parse(reply):
    text = reply.strip()
    m = re.match(r"^```(?:json)?\\s*(.*?)\\s*```$", text, re.S)
    if m:
        text = m.group(1)
    try:
        return json.loads(text), []
    except ValueError as exc:
        return None, ["invalid JSON: %s" % exc]


def call_with_retry(model, prompt, schema, max_retries=2):
    current, errors = prompt, []
    for attempt in range(1, max_retries + 2):
        data, errors = _parse(model(current))
        if not errors:
            errors = validate(data, schema)
        if not errors:
            return {"data": data, "attempts": attempt}
        current = prompt + "\\n\\nYour previous reply was rejected:\\n- " + "\\n- ".join(errors)
    raise ValueError("output still invalid after %d attempts: %s" % (max_retries + 1, "; ".join(errors)))
''',
    world=_SCHEMA_WORLD, hidden_world=_SCHEMA_HIDDEN,
    demo='''
print(validate({"name": "Dana", "age": "42", "role": "boss"}, SCHEMA))
m = FlakyModel()
try:
    print(call_with_retry(m, "Return the user as JSON.", SCHEMA))
except Exception as exc:
    print("failed:", type(exc).__name__, exc)
''',
    visible=[
        ("a valid object has no errors", '''
            assert validate({"name": "Dana", "age": 42, "role": "admin"}, W.SCHEMA) == []
        '''),
        ("a wrong type is reported with its path", '''
            assert validate({"name": "Dana", "age": "42", "role": "admin"}, W.SCHEMA) == ["$.age: expected integer, got string"]
        '''),
    ],
    hidden=[
        ("validate reports exactly the documented errors for every case", '''
            for obj, want in W.CASES:
                assert validate(obj, W.SCHEMA) == want, (obj, validate(obj, W.SCHEMA), want)
        '''),
        ("a fully valid object with optional fields passes", '''
            assert validate(W.VALID, W.SCHEMA) == []
            assert validate({"name": "D", "age": 42.0, "role": "guest"}, W.SCHEMA) == []
        '''),
        ("retry feeds the exact validator errors back and then succeeds", '''
            m = W.FlakyModel()
            r = call_with_retry(m, "Return the user.", W.SCHEMA, max_retries=3)
            assert r["data"]["role"] == "admin" and r["attempts"] == len(m.prompts) and r["attempts"] >= 2, r
            assert m.prompts[0] == "Return the user."
            assert "Your previous reply was rejected:\\n- $.age: expected integer, got string" in m.prompts[1], m.prompts[1]
            assert m.prompts[1].startswith("Return the user.")
        '''),
        ("a JSON syntax error is reported as invalid JSON and retried", '''
            m = W.FlakyModel(broken_first=True)
            r = call_with_retry(m, "Return the user.", W.SCHEMA)
            assert r["attempts"] == 2, r
            assert "- invalid JSON:" in m.prompts[1], m.prompts[1]
        '''),
        ("the retry budget is respected and the final error says why", '''
            m = W.FlakyModel(stubborn=True)
            try:
                call_with_retry(m, "p", W.SCHEMA, max_retries=2)
            except ValueError as exc:
                assert len(m.prompts) == 3, len(m.prompts)
                assert str(exc).startswith("output still invalid after 3 attempts: "), str(exc)
                assert "$.age: expected integer, got string" in str(exc) and "$.role" in str(exc)
            else:
                raise AssertionError("no ValueError")
            m = W.FlakyModel(stubborn=True)
            try:
                call_with_retry(m, "p", W.SCHEMA, max_retries=0)
            except ValueError:
                assert len(m.prompts) == 1
        '''),
        ("a valid first reply costs exactly one call", '''
            m = lambda p: '{"name": "Dana", "age": 42, "role": "member"}'
            calls = []
            def counted(p):
                calls.append(p)
                return m(p)
            r = call_with_retry(counted, "p", W.SCHEMA)
            assert r == {"data": {"name": "Dana", "age": 42, "role": "member"}, "attempts": 1} and len(calls) == 1
        '''),
    ],
    hints=[
        (0, "Run it: validate() finds nothing, so a bad object goes straight downstream. What does a validator have to say, and where?"),
        (10, "Validation is a tree walk: every node checks its own type and keywords, then recurses into the children with an extended path. Errors are strings the model can read."),
        (25, "bool is a subclass of int in Python: check isinstance(v, bool) first for type names. Required comes first, then properties in SCHEMA order, then extra keys in the object's order."),
        (40, "In the retry loop build every new prompt from the ORIGINAL prompt plus the latest errors (not an ever-growing prompt) and include the exact error lines; the stub only improves when it sees the right text."),
        (60, "Strip an optional ```json fence with a regex, json.loads in try/except ValueError -> ['invalid JSON: %s' % exc], loop for attempt in range(1, max_retries + 2), raise ValueError with the last errors joined by '; '."),
    ],
    explanation=("Structured output is a contract you enforce in code: validate with a schema, return errors precise enough to act on, "
                 "and give the model another go with those errors. Bound the retries, keep the prompt from growing, and fail loudly "
                 "once the budget is spent."),
    learn=["Walking a schema with JSON paths", "Python's bool-is-int trap", "Error-feedback retries", "Bounded retries and loud failure"],
    limits=["Only a subset of JSON Schema is implemented; use a real validator library in production.",
            "Constrained decoding (structured outputs) prevents many of these errors at the source where the provider supports it."],
))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# 5. A/B testing prompt versions
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_AB_WORLD = r'''
import math

DEFAULT_ALPHA = 0.05   # the decision threshold the team agreed on
'''

_AB_HIDDEN = r'''
CASES = [
    # (results_a, results_b, critical, expected)
    ([1] * 10 + [0] * 10, [1] * 10 + [0] * 10, [], dict(a_wins=0, b_wins=0, p=1.0, decision="inconclusive")),
    ([1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1], [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], [], dict(a_wins=0, b_wins=10, p=2 * 1 / 1024, decision="ship_b")),
    ([0] * 9 + [1, 1], [1] * 9 + [0, 1], [], dict(a_wins=1, b_wins=9, p=2 * 11 / 1024, decision="ship_b")),
    ([1, 1, 1, 0, 0, 0, 0, 0], [1, 1, 1, 1, 1, 0, 0, 0], [], dict(a_wins=0, b_wins=2, p=0.5, decision="inconclusive")),
    ([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1], [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0], [10], dict(a_wins=1, b_wins=10, p=2 * 12 / 2048, decision="blocked")),
    ([1] * 12 + [0], [0] * 12 + [0], [], dict(a_wins=12, b_wins=0, p=2 / 4096, decision="keep_a")),
]
'''

add(dict(
    slug="pe-prompt-ab-test", title="Iterating on prompts: decide between two versions with a paired test", category="Build",
    difficulty="medium", minutes=25, xp=150,
    summary="Compare two prompt versions on the same test cases with an exact sign test, report regressions and refuse to ship a version that breaks a critical case, instead of eyeballing '9 vs 7'.",
    symptom="Prompt v2 'scored higher' (14 vs 12 passes) and shipped; the next morning a critical case that v1 handled was failing and nobody had looked at the individual cases.",
    instructions=(
        "Implement compare_prompts(results_a, results_b, critical=(), alpha=0.05) in solution.py. results_* are equal-length lists of 0/1 (or bool) per test case "
        "(same cases, same order). Return a dict:\n"
        "  n; a_wins (A passed, B failed); b_wins (B passed, A failed); ties (same outcome); rate_a; rate_b; delta (rate_b - rate_a);\n"
        "  p_value: exact two-sided sign test on the discordant cases m = a_wins + b_wins: min(1, 2 * P(X >= max(a_wins, b_wins))) with X ~ Binomial(m, 0.5); m = 0 -> 1.0;\n"
        "  regressions: indices where A passed and B failed;\n"
        "  decision: 'ship_b' if b_wins > a_wins and p_value < alpha; 'keep_a' if a_wins > b_wins and p_value < alpha; otherwise 'inconclusive'; "
        "a would-be 'ship_b' becomes 'blocked' if any regression index is in `critical`.\n"
        "Raise ValueError if the lists differ in length or are empty. Check Solution tests cases you have not seen (math.comb is available)."),
    learner_starter='''"""Prompt A/B comparison."""


def compare_prompts(results_a, results_b, critical=(), alpha=0.05):
    ra, rb = sum(results_a) / len(results_a), sum(results_b) / len(results_b)
    return {"n": len(results_a), "rate_a": ra, "rate_b": rb, "delta": rb - ra,
            "decision": "ship_b" if rb > ra else "keep_a"}
''',
    learner_ref='''"""Prompt A/B comparison."""
import math


def compare_prompts(results_a, results_b, critical=(), alpha=0.05):
    if len(results_a) != len(results_b) or not results_a:
        raise ValueError("need two non-empty lists of the same length")
    a = [bool(x) for x in results_a]
    b = [bool(x) for x in results_b]
    a_wins = sum(1 for x, y in zip(a, b) if x and not y)
    b_wins = sum(1 for x, y in zip(a, b) if y and not x)
    m = a_wins + b_wins
    if m == 0:
        p = 1.0
    else:
        top = max(a_wins, b_wins)
        p = min(1.0, 2 * sum(math.comb(m, k) for k in range(top, m + 1)) / 2 ** m)
    regressions = [i for i, (x, y) in enumerate(zip(a, b)) if x and not y]
    decision = "inconclusive"
    if p < alpha and b_wins > a_wins:
        decision = "blocked" if set(regressions) & set(critical) else "ship_b"
    elif p < alpha and a_wins > b_wins:
        decision = "keep_a"
    n = len(a)
    return {"n": n, "a_wins": a_wins, "b_wins": b_wins, "ties": n - m, "rate_a": sum(a) / n, "rate_b": sum(b) / n,
            "delta": sum(b) / n - sum(a) / n, "p_value": p, "regressions": regressions, "decision": decision}
''',
    world=_AB_WORLD, hidden_world=_AB_HIDDEN,
    demo='''
a = [1, 1, 1, 1, 0, 0, 1, 0, 1, 1, 0, 1, 1, 0]
b = [1, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0]
print(compare_prompts(a, b))
''',
    visible=[
        ("equal results are inconclusive", '''
            r = compare_prompts([1, 0, 1], [1, 0, 1])
            assert r["decision"] == "inconclusive"
        '''),
        ("rates and delta are reported", '''
            r = compare_prompts([1, 0, 0, 0], [1, 1, 0, 0])
            assert r["rate_a"] == 0.25 and r["rate_b"] == 0.5 and r["delta"] == 0.25
        '''),
    ],
    hidden=[
        ("wins, p-value and decision match the exact sign test on every case", '''
            for a, b, crit, want in W.CASES:
                r = compare_prompts(a, b, critical=crit)
                assert (r["a_wins"], r["b_wins"], r["decision"]) == (want["a_wins"], want["b_wins"], want["decision"]), (r, want)
                assert abs(r["p_value"] - want["p"]) < 1e-9, (r["p_value"], want["p"])
        '''),
        ("ties and regressions are reported", '''
            r = compare_prompts([1, 1, 0, 0, 1], [1, 0, 1, 0, 1])
            assert r["ties"] == 3 and r["regressions"] == [1] and r["a_wins"] == 1 and r["b_wins"] == 1, r
        '''),
        ("a higher score alone is not enough to ship", '''
            r = compare_prompts([1, 0, 1, 0, 0, 0], [1, 1, 1, 1, 0, 0])
            assert r["rate_b"] > r["rate_a"] and r["decision"] == "inconclusive", r
        '''),
        ("a significant win is blocked when a critical case regressed", '''
            a = [0] * 11 + [1]
            b = [1] * 11 + [0]
            assert compare_prompts(a, b)["decision"] == "ship_b"
            assert compare_prompts(a, b, critical=[11])["decision"] == "blocked"
            assert compare_prompts(a, b, critical=[3])["decision"] == "ship_b"
        '''),
        ("alpha is honoured", '''
            a, b = [0] * 8, [1] * 8
            assert compare_prompts(a, b, alpha=0.05)["decision"] == "ship_b"
            assert compare_prompts(a, b, alpha=0.001)["decision"] == "inconclusive"
        '''),
        ("bad input raises ValueError", '''
            for args in (([1, 0], [1]), ([], [])):
                try:
                    compare_prompts(*args)
                except ValueError:
                    pass
                else:
                    raise AssertionError(args)
        '''),
        ("booleans work like 0/1 and the inputs are not changed", '''
            a, b = [True, False, False, False, False, False, False, False], [True] * 8
            a0, b0 = list(a), list(b)
            r = compare_prompts(a, b)
            assert a == a0 and b == b0 and r["b_wins"] == 7 and r["decision"] == "ship_b", r
        '''),
    ],
    hints=[
        (0, "Run it: 'b has the higher rate, ship it'. How confident can you be from 14 cases, and which cases changed?"),
        (10, "Both prompts ran on the SAME cases, so only the cases where exactly one of them passed carry information. That is a paired comparison."),
        (25, "Count a_wins (A ok, B fail) and b_wins (B ok, A fail). Under 'no difference' each discordant case is a fair coin: a sign test, X ~ Binomial(m, 0.5), where m = a_wins + b_wins."),
        (40, "p = min(1, 2 * sum(math.comb(m, k) for k in range(max_wins, m + 1)) / 2**m). Decide only if p < alpha; otherwise the honest answer is 'inconclusive'."),
        (60, "Collect regressions = indices with A ok and B failing; if the decision would be ship_b and any of them is in critical, return 'blocked' instead."),
    ],
    explanation=("Eyeballing totals is how regressions ship. Compare prompt versions on the same cases, look only at the discordant ones, "
                 "use an exact test to decide whether the difference could be luck, and keep a list of cases whose regression blocks "
                 "release no matter what the average says."),
    learn=["Paired comparison of two prompt versions", "The exact sign test", "Why 'inconclusive' is a valid answer", "Release gates on critical cases"],
    limits=["Each case is scored pass/fail once; real evaluations also repeat runs because model outputs vary between calls.",
            "A sign test ignores effect size and assumes independent cases."],
))
