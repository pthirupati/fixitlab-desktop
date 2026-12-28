"""The AI agent and RAG applications learners build, deploy and repair. Paths are relative to /home/lab.

They use only the standard library, so the files work as they are with `python3` on a real machine against any
OpenAI-compatible server.
"""

AGENT_APP = '''"""A small tool-using agent served over HTTP. Standard library only."""
import ast
import json
import operator
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

MODEL_URL = os.environ.get("MODEL_URL", "http://llm:8000")

DOCS = {
    "refunds": "Refunds are paid within 14 days of a returned item reaching the warehouse.",
    "shipping": "Standard shipping takes 5 working days. Express shipping takes 2 working days.",
    "warranty": "Hardware carries a 24 month warranty from the delivery date.",
}

OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calculator(expression):
    """Arithmetic only: the expression is parsed, never passed to eval()."""
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.left), value(node.right))
        raise ValueError("only numbers and + - * / are allowed")

    return value(ast.parse(expression, mode="eval").body)


def search_docs(query):
    words = set(query.lower().split())
    name, text = max(DOCS.items(), key=lambda item: len(words & set((item[0] + " " + item[1]).lower().split())))
    return text


TOOLS = {"calculator": calculator, "search_docs": search_docs}
TOOL_SPECS = [
    {"type": "function", "function": {"name": "calculator", "description": "Do arithmetic",
                                      "parameters": {"type": "object", "properties": {"expression": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "search_docs", "description": "Look up company policy",
                                      "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}},
]


def ask_model(messages):
    body = json.dumps({"messages": messages, "tools": TOOL_SPECS}).encode()
    request = Request(MODEL_URL + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)["choices"][0]["message"]


def run_agent(question):
    messages = [{"role": "system", "content": "Use the tools to answer."}, {"role": "user", "content": question}]
    for _ in range(4):
        reply = ask_model(messages)
        if not reply.get("tool_calls"):
            return reply["content"]
        messages.append(reply)
        for call in reply["tool_calls"]:
            name = call["function"]["name"]
            arguments = json.loads(call["function"]["arguments"])
            result = TOOLS[name](**arguments)
            print(f"tool {name} {arguments} -> {result}")
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(result)})
    return "stopped: too many steps"


PAGE = """<!DOCTYPE html>
<html><head><title>Support agent</title></head><body>
<h1>Support agent</h1>
<form action="/ask" method="get"><input name="q" placeholder="What is 12 * 9?"> <button>Ask</button></form>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content_type, text):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            self.reply(200, "text/plain", "ok\\n")
        elif url.path == "/":
            self.reply(200, "text/html", PAGE)
        elif url.path == "/ask":
            question = parse_qs(url.query).get("q", [""])[0]
            try:
                self.reply(200, "text/plain", f"{run_agent(question)}\\n")
            except Exception as exc:
                print(f"error: {exc!r}")
                self.reply(502, "text/plain", f"the agent failed: {exc}\\n")
        else:
            self.reply(404, "text/plain", "not found\\n")


if __name__ == "__main__":
    print(f"agent listening on :8000, model at {MODEL_URL}")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

PY_DOCKERFILE = '''FROM python:3.12-slim
WORKDIR /app
COPY app.py .
EXPOSE 8000
CMD ["python", "app.py"]
'''

LLM_YAML = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: llm
  labels: {app: llm}
spec:
  replicas: 1
  selector:
    matchLabels: {app: llm}
  template:
    metadata:
      labels: {app: llm}
    spec:
      containers:
      - name: llm
        image: models.local/llm-server:1.0
        env:
        - {name: MODEL, value: tiny-llm-1b}
        ports:
        - containerPort: 8000
        resources:
          requests: {cpu: 500m, memory: 2Gi}
          limits: {memory: 4Gi}
---
apiVersion: v1
kind: Service
metadata:
  name: llm
spec:
  selector: {app: llm}
  ports:
  - port: 8000
    targetPort: 8000
'''

AGENT_YAML = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: agent
  labels: {app: agent}
spec:
  replicas: 1
  selector:
    matchLabels: {app: agent}
  template:
    metadata:
      labels: {app: agent}
    spec:
      containers:
      - name: agent
        image: registry.local:5000/agent:v1
        env:
        - {name: MODEL_URL, value: "http://llm:8000"}
        ports:
        - containerPort: 8000
        readinessProbe:
          httpGet: {path: /healthz, port: 8000}
        resources:
          requests: {cpu: 100m, memory: 64Mi}
---
apiVersion: v1
kind: Service
metadata:
  name: agent
spec:
  type: LoadBalancer
  selector: {app: agent}
  ports:
  - port: 80
    targetPort: 8000
'''

AGENT_PROJECT = {
    "ai-agent/Dockerfile": PY_DOCKERFILE,
    "ai-agent/app.py": AGENT_APP,
    "ai-agent/k8s/llm.yaml": LLM_YAML,
    "ai-agent/k8s/agent.yaml": AGENT_YAML,
}

RAG_APP = '''"""Retrieval augmented answering over a small handbook: chunk, rank with TF-IDF, answer from the best chunks."""
import json
import math
import os
import re
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

MODEL_URL = os.environ.get("MODEL_URL", "http://llm:8000")
TOP_K = 2

HANDBOOK = """Holidays. Employees receive 27 days of paid holiday each year.

Expenses. Claims must be filed within 30 days with a receipt.

Remote work. Staff may work from another country for up to 6 weeks a year.

Security. Lost laptops must be reported to the security desk within 1 hour.

Training. The yearly training budget is 1500 euros per person."""


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def chunk(text):
    return [part.strip() for part in text.split("\\n\\n") if part.strip()]


class VectorStore:
    """One TF-IDF vector per chunk, compared by cosine similarity."""

    def __init__(self, chunks):
        self.chunks = chunks
        counts = Counter(word for c in chunks for word in set(words(c)))
        self.idf = {word: math.log((1 + len(chunks)) / (1 + n)) + 1 for word, n in counts.items()}
        self.vectors = [self.embed(c) for c in chunks]

    def embed(self, text):
        vector = {w: n * self.idf.get(w, 1.0) for w, n in Counter(words(text)).items()}
        length = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {w: v / length for w, v in vector.items()}

    def search(self, question, k):
        query = self.embed(question)
        scored = [(sum(query.get(w, 0) * v for w, v in vector.items()), c) for vector, c in zip(self.vectors, self.chunks)]
        return [c for score, c in sorted(scored, reverse=True)[:k] if score > 0]


STORE = VectorStore(chunk(HANDBOOK))


def answer(question):
    found = STORE.search(question, TOP_K)
    print(f"retrieved {len(found)} chunk(s) for {question!r}: {[c.split('.')[0] for c in found]}")
    messages = [{"role": "system", "content": "Answer from the context only.\\nContext:\\n" + "\\n".join(found)},
                {"role": "user", "content": question}]
    request = Request(MODEL_URL + "/v1/chat/completions", data=json.dumps({"messages": messages}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return json.load(response)["choices"][0]["message"]["content"]


PAGE = """<!DOCTYPE html>
<html><head><title>Handbook</title></head><body>
<h1>Ask the handbook</h1>
<form action="/ask" method="get"><input name="q" placeholder="How many days of holiday?"> <button>Ask</button></form>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content_type, text):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            self.reply(200, "text/plain", "ok\\n")
        elif url.path == "/":
            self.reply(200, "text/html", PAGE)
        elif url.path == "/ask":
            question = parse_qs(url.query).get("q", [""])[0]
            try:
                self.reply(200, "text/plain", f"{answer(question)}\\n")
            except Exception as exc:
                print(f"error: {exc!r}")
                self.reply(502, "text/plain", f"the request failed: {exc}\\n")
        else:
            self.reply(404, "text/plain", "not found\\n")


if __name__ == "__main__":
    print(f"handbook service listening on :8000, {len(STORE.chunks)} chunks indexed")
    HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''

RAG_PROJECT = {
    "rag-app/Dockerfile": PY_DOCKERFILE,
    "rag-app/app.py": RAG_APP,
    "rag-app/k8s/llm.yaml": LLM_YAML,
    "rag-app/k8s/rag.yaml": AGENT_YAML.replace("name: agent", "name: handbook").replace("app: agent", "app: handbook")
    .replace("registry.local:5000/agent:v1", "registry.local:5000/handbook:v1"),
}
