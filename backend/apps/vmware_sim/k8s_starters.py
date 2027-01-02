"""Starter projects for the learner's own cluster. Paths are relative to /home/lab."""

from .k8s_ai_files import AGENT_PROJECT, RAG_PROJECT

_README = """# Your project folder (/home/lab)

The editor, the terminal, `docker build` and `kubectl apply` all read these files.
This is a modelled cluster: images are not really built. Static pages are served from your files, and a Python web
server (http.server, standard library only) is really run in a sandbox, one request at a time, and so is a Node.js
server that uses the http, url, querystring and fs modules (there is no npm registry).

Static website, start to finish (type these in the terminal):

    docker build -t registry.local:5000/web:v1 static-site
    docker push registry.local:5000/web:v1
    kubectl apply -f static-site/k8s/
    kubectl get pods,svc

Then open the Lab Browser and go to the EXTERNAL-IP of service web.
Change static-site/html/index.html, save, build and push as :v2, then
    kubectl set image deployment/web web=registry.local:5000/web:v2

AI agent (the language model is a rule-based stand-in; your Python is real):

    docker build -t registry.local:5000/agent:v1 ai-agent
    docker push registry.local:5000/agent:v1
    kubectl apply -f ai-agent/k8s/
    kubectl get pods,svc

Open service agent in the Lab Browser and ask a question, then read kubectl logs deploy/agent.
rag-app/ is built the same way (image handbook:v1).
"""

STARTERS = {
    "static-site": {
        "static-site/Dockerfile": "FROM nginx:1.27\nCOPY html/ /usr/share/nginx/html/\n",
        "static-site/html/index.html": """<!DOCTYPE html>
<html>
<head>
  <title>My first app</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <h1>Hello from my cluster</h1>
  <p>Edit this page, build a new image tag and roll it out.</p>
</body>
</html>
""",
        "static-site/html/style.css": "body { font-family: sans-serif; margin: 3rem; }\nh1 { color: #326ce5; }\n",
        "static-site/k8s/web.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  labels: {app: web}
spec:
  replicas: 2
  selector:
    matchLabels: {app: web}
  template:
    metadata:
      labels: {app: web}
    spec:
      containers:
      - name: web
        image: registry.local:5000/web:v1
        ports:
        - containerPort: 80
        readinessProbe:
          httpGet: {path: /, port: 80}
        resources:
          requests: {cpu: 100m, memory: 64Mi}
---
apiVersion: v1
kind: Service
metadata:
  name: web
spec:
  type: LoadBalancer
  selector: {app: web}
  ports:
  - port: 80
    targetPort: 80
""",
    },
    "python-api": {
        "python-api/Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\nCOPY app.py .\nEXPOSE 8000\nCMD [\"python\", \"app.py\"]\n",
        "python-api/app.py": """from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"hello from the API\\n")


HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
""",
        "python-api/k8s/api.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  labels: {app: api}
spec:
  replicas: 2
  selector:
    matchLabels: {app: api}
  template:
    metadata:
      labels: {app: api}
    spec:
      containers:
      - name: api
        image: registry.local:5000/api:v1
        ports:
        - containerPort: 8000
        resources:
          requests: {cpu: 100m, memory: 64Mi}
---
apiVersion: v1
kind: Service
metadata:
  name: api
spec:
  selector: {app: api}
  ports:
  - port: 80
    targetPort: 8000
""",
    },
    "ai-agent": AGENT_PROJECT,
    "rag-app": RAG_PROJECT,
}


def default_files() -> dict[str, str]:
    files = {"README.md": _README}
    for project in STARTERS.values():
        files.update(project)
    return files
