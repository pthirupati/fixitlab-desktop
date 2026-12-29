"""The simulated language model: a few fixed rules, not a neural network.

One source for two places. The learner's program runs in the coding sandbox, which has no network, so `SOURCE` travels
into it and answers the program's HTTP calls there; the model server pod answers curl and the Lab Browser with the same
functions on this side. `SOURCE` is our own code: nothing of the learner's is ever executed here.
"""

SOURCE = r'''
import json as _json
import re as _re

MODEL_NOTE = "[simulated model: fixed rules, no neural network]"
_STOP = {"the", "a", "an", "is", "are", "of", "to", "in", "on", "for", "and", "or", "what", "how", "do", "does", "i", "my",
         "you", "we", "it", "can", "with", "be", "long", "much", "many", "when", "who", "where", "me", "our", "your"}
_MATH = _re.compile(r"\d+(?:\.\d+)?(?:\s*[-+*/]\s*\d+(?:\.\d+)?)+")


def _words(text):
    return {w for w in _re.findall(r"[a-z0-9]+", str(text).lower()) if w not in _STOP}


def _best_sentence(context, question):
    wanted = _words(question)
    best, score = "", 0
    for sentence in _re.split(r"(?<=[.!?])\s+|\n+", context):
        hits = len(wanted & _words(sentence))
        if hits > score:
            best, score = sentence.strip(), hits
    return best if score >= 2 or (score == 1 and len(wanted) <= 2) else ""


def _call(name, arguments):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": name, "arguments": _json.dumps(arguments)}}]}


def reply(messages, tools=None):
    """The assistant message for a chat request (OpenAI-style messages and tool definitions)."""
    messages = [m for m in messages if isinstance(m, dict)]
    last = messages[-1] if messages else {}
    if last.get("role") == "tool":
        return {"role": "assistant", "content": "The answer is: " + str(last.get("content"))}
    question = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
    names = []
    for tool in tools or []:
        fn = tool.get("function", tool) if isinstance(tool, dict) else {}
        if fn.get("name"):
            names.append(str(fn["name"]))
    math = _MATH.search(question)
    if math:
        for name in names:
            if "calc" in name.lower():
                return _call(name, {"expression": math.group(0)})
    for name in names:
        if not math and ("search" in name.lower() or "lookup" in name.lower()):
            return _call(name, {"query": question})
    context = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
    if "context:" in context.lower():
        context = context[context.lower().index("context:") + len("context:"):]
        found = _best_sentence(context, question)
        return {"role": "assistant", "content": found or "I do not know based on the provided context."}
    return {"role": "assistant",
            "content": "I have no tool result or context for that, so I cannot know the answer. " + MODEL_NOTE}


def completion(body, served=""):
    """(HTTP status, response object) for POST /v1/chat/completions on a server that serves the model `served`."""
    try:
        data = _json.loads(body or "{}")
        messages = data["messages"]
        assert isinstance(messages, list) and messages
    except Exception:
        return 400, {"error": {"message": "send a JSON body with a non-empty \"messages\" list"}}
    if served and data.get("model") not in (None, "", served):
        return 404, {"error": {"message": "The model `%s` does not exist. This server serves `%s`." % (data.get("model"), served)}}
    message = reply(messages, data.get("tools"))
    return 200, {"object": "chat.completion", "model": served or data.get("model", "sim-llm"), "note": MODEL_NOTE,
                 "choices": [{"index": 0, "message": message,
                              "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]}


EMBED_MODELS = {"embed-small": 384, "embed-large": 768}


def vector_search(points, query, limit=3):
    """Cosine similarity of TF-IDF vectors over the stored chunks: real ranking, standing in for an embedding model."""
    import math as _math
    docs = [_re.findall(r"[a-z0-9]+", str(p.get("text", "")).lower()) for p in points]
    counts = {}
    for doc in docs:
        for w in set(doc):
            counts[w] = counts.get(w, 0) + 1

    def vec(words):
        out = {}
        for w in words:
            if w not in _STOP:
                out[w] = out.get(w, 0) + _math.log((1 + len(docs)) / (1 + counts.get(w, 0))) + 1
        size = _math.sqrt(sum(v * v for v in out.values())) or 1.0
        return {w: v / size for w, v in out.items()}

    q = vec(_re.findall(r"[a-z0-9]+", str(query).lower()))
    scored = []
    for point, doc in zip(points, docs):
        score = sum(q.get(w, 0) * v for w, v in vec(doc).items())
        if score > 0:
            scored.append({"id": point.get("id"), "score": round(score, 4), "payload": {"text": point.get("text", ""), "source": point.get("source", "")}})
    scored.sort(key=lambda r: (-r["score"], str(r["id"])))
    return scored[:max(1, int(limit))]


def vector_api(collections, method, path, body):
    """(status, object) for the simulated vector database's HTTP API."""
    parts = [x for x in path.split("/") if x]
    if method == "GET" and parts == ["collections"]:
        return 200, {"collections": sorted(collections)}
    if len(parts) >= 2 and parts[0] == "collections":
        col = collections.get(parts[1])
        if col is None:
            return 404, {"error": "collection %s not found" % parts[1]}
        if method == "GET" and len(parts) == 2:
            return 200, {"name": parts[1], "points_count": len(col["points"]), "vector_size": col["dim"], "embed_model": col["embed_model"]}
        if method == "POST" and parts[2:] == ["search"]:
            try:
                data = _json.loads(body or "{}")
                query = data["query"]
            except Exception:
                return 400, {"error": "send JSON with \"query\", \"embed_model\" and optionally \"limit\""}
            dim = EMBED_MODELS.get(data.get("embed_model", ""))
            if dim != col["dim"]:
                return 400, {"error": "Vector dimension error: expected dim: %d, got %s" % (col["dim"], dim or "unknown embed_model")}
            return 200, {"result": vector_search(col["points"], query, data.get("limit", 3))}
    return 404, {"error": "no such route: " + path}
'''

_NS: dict = {}
exec(compile(SOURCE, "<simllm>", "exec"), _NS)
reply = _NS["reply"]
completion = _NS["completion"]
vector_search = _NS["vector_search"]
vector_api = _NS["vector_api"]
EMBED_MODELS = _NS["EMBED_MODELS"]
MODEL_NOTE = _NS["MODEL_NOTE"]
