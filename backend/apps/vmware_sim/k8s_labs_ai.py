"""AI application labs: an agent and a retrieval service whose Python really runs, and model serving and training jobs
whose success follows from the manifest (see k8s_apprun.py and k8s_aiwork.py).

The application labs are graded by sending real requests to the deployed program and reading its answers, with questions
the ticket does not show, so editing a manifest or hard-coding the examples does not pass.
"""
from __future__ import annotations

import ast
from urllib.parse import quote

from . import k8s_ai_files as F
from . import k8s_aiwork, k8s_build, k8s_gpu
from . import k8s_ctl as C
from . import k8s_kubectl as K
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register, shop_world, toolbox_pod, unchanged

ROOT = "/home/lab"
NS = "default"
RUNS_CODE = ("Your Python web server (http.server, standard library only) is really run, in the sandbox that runs the coding "
             "labs: once when its pod starts and once per request, so nothing kept in memory survives between requests. "
             "The language model behind it is simulated by fixed rules, and images are not really built.")
SIMULATED = ("models.local images are simulated: no model is loaded or trained, and GPU memory, throughput and loss are "
             "estimates from the manifest. GPUs and nvidia-smi readings are modelled.")


def _sh(state: dict, line: str) -> None:
    text, rc = K.run_line(state, line)
    if rc != 0:
        raise RuntimeError(f"lab setup command failed: {line}: {text}")


def _project(state: dict, files: dict) -> None:
    shop_world(state, NS)
    k8s_aiwork.register(state)
    state["files"] = {f"{ROOT}/{path}": text for path, text in files.items()}
    state["_docker"] = k8s_build.new_docker(str(state.get("seed", "ai")))
    state["registry"][k8s_build.REGISTRY] = {"private": False, "repos": {}}


def _build(state: dict, folder: str, image: str) -> None:
    ref = f"{k8s_build.REGISTRY}/{image}:v1"
    _sh(state, f"docker build -t {ref} {folder} && docker push {ref}")


def _gpu_cluster(state: dict) -> None:
    k8s_gpu.register_images(state)
    k8s_gpu.add_nodes(state, "nvidia", 2, 4)
    C.reconcile(state)
    _sh(state, f"helm repo add nvidia {k8s_gpu.NVIDIA_REPO} && helm install gpu-operator -n gpu-operator "
               "--create-namespace nvidia/gpu-operator")


def _get(state: dict, url: str) -> dict:
    pod = toolbox_pod(state, NS)
    if pod is None:
        return {"ok": False, "status": None, "body": "", "error": "the toolbox pod is not running"}
    return N.http_request(state, pod, url)


def _says(state: dict, service: str, question: str, expected: str) -> tuple[bool, str]:
    res = _get(state, f"http://{service}/ask?q={quote(question)}")
    if not res["ok"]:
        return False, f"http://{service}/ask: {res['error']}"
    if res["status"] != 200:
        return False, f"asked {question!r}: HTTP {res['status']}: {res['body'].strip()[:200]}"
    return ok(expected.lower() in res["body"].lower(), f"asked {question!r}: the answer was {res['body'].strip()[:200]!r}")


def _no_eval(state: dict, path: str) -> tuple[bool, str]:
    try:
        tree = ast.parse((state.get("files") or {}).get(f"{ROOT}/{path}", ""))
    except (SyntaxError, ValueError):
        return False, f"{path} does not parse as Python"
    used = [n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id in ("eval", "exec")]
    return ok(not used, f"{path} passes model output to {used[0] if used else 'eval'}(): parse the expression instead")


# =========================================================================== 1. An agent that never runs its tools

_BROKEN_AGENT = F.AGENT_APP.replace('''    for _ in range(4):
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
''', '''    reply = ask_model(messages)
    print(f"model replied: {reply}")
    return reply["content"]
''')
_BROKEN_AGENT_YAML = F.AGENT_YAML.replace('value: "http://llm:8000"', 'value: "http://model:8000"')


def _setup_agent(state: dict) -> None:
    _project(state, {**F.AGENT_PROJECT, "ai-agent/app.py": _BROKEN_AGENT, "ai-agent/k8s/agent.yaml": _BROKEN_AGENT_YAML})
    _build(state, "ai-agent", "agent")
    _sh(state, "kubectl apply -f ai-agent/k8s/")


def _a_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "agent-"),
              "Ask the agent a question in the Lab Browser or with curl, then read kubectl logs deploy/agent")


def _a_model(state):
    d = obj(state, "Deployment", NS, "agent")
    if d is None:
        return False, "the agent Deployment is missing"
    pods = [p for p in C.pods_of_deployment(state, d) if C.pod_ready(p)]
    if not pods:
        return False, "no agent pod is Ready"
    env: dict[str, str] = {}
    C._env_value(state, NS, d["spec"]["template"]["spec"]["containers"][0], env)
    url = env.get("MODEL_URL", "http://llm:8000")
    res = N.http_request(state, pods[0], url.rstrip("/") + "/healthz")
    return ok(res["ok"] and res["status"] == 200 and "llm-server" in res["body"],
              f"MODEL_URL={url} does not reach the model server from the agent pod")


def _a_math(state):
    return _says(state, "agent", "What is 317 * 29?", "9193")


def _a_search(state):
    good, why = _says(state, "agent", "How long is the hardware warranty?", "24 month")
    return (good, why) if not good else _says(state, "agent", "What is 1250 - 387?", "863")


register(
    "k8s-ai-agent-tool-loop",
    title="Support Agent Answers 'None': Deploy, Read the Logs, Fix and Redeploy",
    ticket="The support agent in the default namespace is deployed from ai-agent/ (service agent, model server llm) and it never "
           "gives an answer. Fix it so that http://agent/ask?q=... answers arithmetic with its calculator tool and policy "
           "questions from its document search. Change the code in the editor, build a new image tag, push it and roll it out. "
           "The model server is owned by another team: do not change it.",
    setup=_setup_agent,
    tasks=[
        ("diagnose", "Send a question and read the agent's logs",
         "Open service agent in the Lab Browser and ask something, then kubectl logs deploy/agent.", _a_diag),
        ("model", "The agent can reach the model server",
         "The start-up log prints the model address. kubectl get svc shows the service that exists; kubectl set env "
         "deployment/agent MODEL_URL=... or edit ai-agent/k8s/agent.yaml and apply it.", _a_model),
        ("calculate", "The agent answers arithmetic questions correctly",
         "The model asks for a tool in tool_calls and waits for the result. run_agent has to run the tool, append a message "
         "with role tool and ask again. Then docker build, docker push a new tag and kubectl set image.", _a_math),
        ("policy", "The agent answers policy questions from its documents, and new sums too",
         "Both tools are in TOOLS; handle whichever one the model asks for. curl \"http://agent/ask?q=warranty\" from the "
         "toolbox pod.", _a_search),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "llm", "the model server"),
                 lambda s: _no_eval(s, "ai-agent/app.py")],
    limitations=[RUNS_CODE],
)


# =========================================================================== 2. A model that does not fit its GPU

_SERVE_YAML = """apiVersion: apps/v1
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
        - {name: MODEL, value: large-llm-70b}
        - {name: QUANTIZATION, value: fp16}
        - {name: CONTEXT_LENGTH, value: "4096"}
        - {name: MAX_BATCH_SIZE, value: "8"}
        ports:
        - containerPort: 8000
        resources:
          limits:
            nvidia.com/gpu: 1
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
"""


def _setup_serving(state: dict) -> None:
    _project(state, {"serving/llm.yaml": _SERVE_YAML})
    _gpu_cluster(state)
    _sh(state, "kubectl apply -f serving/")


def _s_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "llm-"), "Read why the model server exits: kubectl logs deploy/llm")


def _s_env(state: dict) -> dict:
    d = obj(state, "Deployment", NS, "llm")
    env: dict[str, str] = {}
    C._env_value(state, NS, d["spec"]["template"]["spec"]["containers"][0], env)
    return env


def _s_fits(state):
    return dep_healthy(state, NS, "llm", 1)


def _s_serves(state):
    if not _s_fits(state)[0]:
        return False, "the model server is not running yet"
    res = _get(state, "http://llm:8000/v1/models")
    return ok(res["ok"] and res["status"] == 200 and "large-llm-70b" in res["body"],
              f"http://llm:8000/v1/models does not list large-llm-70b ({res.get('error') or res.get('body', '')[:120]})")


def _s_contract(state):
    env = _s_env(state)
    if env.get("MODEL") != "large-llm-70b":
        return False, "the ticket asks for large-llm-70b: do not swap in a smaller model"
    if env.get("QUANTIZATION", "fp16").lower() not in ("fp32", "fp16", "bf16", "int8"):
        return False, "the quality bar is int8 or better"
    short = [k for k, low in (("CONTEXT_LENGTH", 4096), ("MAX_BATCH_SIZE", 8))
             if not str(env.get(k, low)).isdigit() or int(env.get(k, low)) < low]
    return ok(not short, f"{' and '.join(short)} may not be lowered below what the product needs")


register(
    "k8s-ai-serving-gpu-oom",
    title="Model Server Crash-Loops: CUDA Out of Memory",
    ticket="The llm Deployment (large-llm-70b on NVIDIA GPUs) keeps restarting. Make it serve on http://llm:8000. The product "
           "needs that model at int8 or better, a context of 4096 tokens and a batch of 8. Each GPU node has 8 x 80 GB GPUs.",
    setup=_setup_serving,
    tasks=[
        ("diagnose", "Read the model server's log", "kubectl logs deploy/llm says how much memory each GPU would need.", _s_diag),
        ("fits", "The llm pod runs and is Ready",
         "Weights plus KV cache are split over the GPUs of TENSOR_PARALLEL (by default every GPU the pod is given). Ask for "
         "more GPUs in limits nvidia.com/gpu, and/or set QUANTIZATION=int8. kubectl exec deploy/llm -- nvidia-smi shows the "
         "result.", _s_fits),
        ("serves", "http://llm:8000 lists the 70B model", "kubectl exec deploy/toolbox -- curl -s http://llm:8000/v1/models", _s_serves),
    ],
    constraints=[_s_contract],
    limitations=[SIMULATED],
)


# =========================================================================== 3. A fine-tuning job that cannot run

_JOB_YAML = """apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: checkpoints
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 100Gi
---
apiVersion: batch/v1
kind: Job
metadata:
  name: finetune
spec:
  backoffLimit: 1
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: train
        image: models.local/trainer:2.0
        env:
        - {name: MODEL, value: small-llm-7b}
        - {name: PRECISION, value: bf16}
        - {name: BATCH_SIZE, value: "32"}
        - {name: EPOCHS, value: "3"}
        - {name: NPROC_PER_NODE, value: "4"}
        resources:
          limits:
            nvidia.com/gpu: 2
"""


def _setup_training(state: dict) -> None:
    _project(state, {"training/finetune.yaml": _JOB_YAML})
    _gpu_cluster(state)
    _sh(state, "kubectl apply -f training/")


def _job(state: dict, name: str) -> tuple[dict | None, list[dict]]:
    job = obj(state, "Job", NS, name)
    return job, [p for p in M.listing(state, "Pod", NS) if M.labels_of(p).get("job-name") == name]


def _succeeded(state: dict, name: str) -> tuple[bool, str]:
    job, _ = _job(state, name)
    if job is None:
        return False, f"job {name} does not exist"
    return ok(int((job.get("status") or {}).get("succeeded", 0)) >= 1, f"job {name} has not completed (kubectl logs job/{name})")


def _t_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "finetune-"), "Read why the job fails: kubectl logs job/finetune")


def _t_done(state):
    return _succeeded(state, "finetune")


def _t_saved(state):
    if not _t_done(state)[0]:
        return False, "the job has not completed"
    _, pods = _job(state, "finetune")
    for pod in pods:
        if any("(persistent volume)" in line for line in pod.get("_worklog") or []):
            return True, ""
    return False, "the checkpoints were not written to a persistent volume: mount the checkpoints claim at /checkpoints"


def _job_env(state: dict, name: str) -> dict:
    job, _ = _job(state, name)
    env: dict[str, str] = {}
    if job:
        C._env_value(state, NS, job["spec"]["template"]["spec"]["containers"][0], env)
    return env


def _number_at_least(env: dict, key: str, low: int) -> bool:
    return str(env.get(key, "")).isdigit() and int(env[key]) >= low


def _t_contract(state):
    env = _job_env(state, "finetune")
    if env.get("MODEL") != "small-llm-7b":
        return False, "the job must fine-tune small-llm-7b"
    if not _number_at_least(env, "BATCH_SIZE", 8) or not _number_at_least(env, "EPOCHS", 3):
        return False, "keep BATCH_SIZE at 8 or more and EPOCHS at 3 or more"
    return ok(obj(state, "PersistentVolumeClaim", NS, "checkpoints") is not None, "the checkpoints claim was deleted")


register(
    "k8s-ai-training-job-fails",
    title="Fine-Tuning Job Fails Before the First Epoch",
    ticket="The finetune Job (small-llm-7b) fails. Get three epochs done with a batch size of at least 8 per GPU, and keep the "
           "checkpoints on the checkpoints volume claim so they outlive the pod.",
    setup=_setup_training,
    tasks=[
        ("diagnose", "Read the job's log", "kubectl logs job/finetune", _t_diag),
        ("completes", "The finetune job completes",
         "Each rank needs its own GPU, and memory per GPU grows with BATCH_SIZE (GRADIENT_CHECKPOINTING=1 trades speed for "
         "memory). A Job's pod template cannot be edited: change training/finetune.yaml, kubectl delete job finetune, apply.",
         _t_done),
        ("saved", "Checkpoints are on the persistent volume claim",
         "Add a volume with persistentVolumeClaim claimName checkpoints and mount it at /checkpoints.", _t_saved),
    ],
    constraints=[_t_contract],
    limitations=[SIMULATED],
)


# =========================================================================== 4. Distributed training that never meets

_DIST_YAML = """apiVersion: batch/v1
kind: Job
metadata:
  name: pretrain
spec:
  backoffLimit: 0
  parallelism: 1
  completions: 1
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: train
        image: models.local/trainer:2.0
        env:
        - {name: MODEL, value: small-llm-7b}
        - {name: BATCH_SIZE, value: "8"}
        - {name: NPROC_PER_NODE, value: "4"}
        - {name: WORLD_SIZE, value: "2"}
        - {name: MASTER_ADDR, value: pretrain-rendezvous}
        resources:
          limits:
            nvidia.com/gpu: 4
"""


def _setup_distributed(state: dict) -> None:
    _project(state, {"training/pretrain.yaml": _DIST_YAML})
    _gpu_cluster(state)
    _sh(state, "kubectl apply -f training/")


def _d_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "pretrain-"), "Read why the workers do not start: kubectl logs job/pretrain")


def _d_name(state):
    svc = obj(state, "Service", NS, "pretrain-rendezvous")
    if svc is None:
        return False, "the name in MASTER_ADDR does not resolve: there is no Service pretrain-rendezvous"
    if svc["spec"].get("clusterIP") != "None":
        return False, "the workers must reach each other directly: make the Service headless (clusterIP: None)"
    return ok((svc["spec"].get("selector") or {}).get("job-name") == "pretrain",
              "the Service must select the job's pods (selector job-name: pretrain)")


def _d_done(state):
    job, _ = _job(state, "pretrain")
    if job is None:
        return False, "job pretrain does not exist"
    if int(job["spec"].get("parallelism", 1)) != 2:
        return False, "WORLD_SIZE=2 needs two pods running at once (parallelism 2, completions 2)"
    return ok(int((job.get("status") or {}).get("succeeded", 0)) >= 2, "both workers have not completed (kubectl logs job/pretrain)")


def _d_contract(state):
    env = _job_env(state, "pretrain")
    return ok(env.get("WORLD_SIZE") == "2" and env.get("MODEL") == "small-llm-7b"
              and env.get("MASTER_ADDR") == "pretrain-rendezvous" and _number_at_least(env, "NPROC_PER_NODE", 4),
              "keep the model, two nodes, four GPUs per node and the rendezvous name")


register(
    "k8s-ai-distributed-rendezvous",
    title="Two-Node Training Times Out Joining the NCCL Group",
    ticket="The pretrain Job should train on two GPU nodes with four GPUs each, meeting at pretrain-rendezvous. It fails at "
           "start-up. Keep WORLD_SIZE=2 and make both workers complete.",
    setup=_setup_distributed,
    tasks=[
        ("diagnose", "Read the worker's log", "kubectl logs job/pretrain", _d_diag),
        ("name", "pretrain-rendezvous resolves to the job's pods",
         "A headless Service (clusterIP: None) with selector job-name: pretrain and port 29500.", _d_name),
        ("trains", "Two workers run and both complete",
         "parallelism and completions decide how many pods there are. Delete the failed job and apply the corrected file.",
         _d_done),
    ],
    constraints=[_d_contract],
    limitations=[SIMULATED],
)


# =========================================================================== 5. Retrieval that returns the wrong chunks

_BROKEN_RAG = F.RAG_APP.replace('''        return [c for score, c in sorted(scored, reverse=True)[:k] if score > 0]
''', '''        return [c for score, c in sorted(scored)[:k]]
''')


def _setup_rag(state: dict) -> None:
    _project(state, {**F.RAG_PROJECT, "rag-app/app.py": _BROKEN_RAG})
    _build(state, "rag-app", "handbook")
    _sh(state, "kubectl apply -f rag-app/k8s/")


def _r_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "handbook-"),
              "Ask a question, then read which chunks were retrieved: kubectl logs deploy/handbook")


def _r_retrieves(state):
    good, why = _says(state, "handbook", "How many days of paid holiday do employees receive?", "27 days")
    return (good, why) if not good else _says(state, "handbook", "When must a lost laptop be reported?", "1 hour")


def _r_grounded(state):
    good, why = _r_retrieves(state)
    if not good:
        return False, "retrieval does not find the right passage yet"
    good, why = _says(state, "handbook", "What is the yearly training budget per person?", "1500")
    return (good, why) if not good else _says(state, "handbook", "What is the parking fee?", "do not know")


def _r_handbook(state):
    text = (state.get("files") or {}).get(f"{ROOT}/rag-app/app.py", "")
    original = F.RAG_APP[F.RAG_APP.index('HANDBOOK = """'):F.RAG_APP.index('def words(')]
    return ok(original in text, "the handbook text was changed: fix the retrieval, not the documents")


register(
    "k8s-ai-rag-wrong-context",
    title="Handbook Assistant Says It Does Not Know What Is in the Handbook",
    ticket="The handbook service (rag-app/, service handbook) answers 'I do not know' to questions the handbook covers. Fix the "
           "retrieval, ship a new image and keep it honest about questions the handbook does not answer. Do not change the "
           "handbook text or the model server.",
    setup=_setup_rag,
    tasks=[
        ("diagnose", "Ask a question and see what was retrieved",
         "Open service handbook in the Lab Browser, then kubectl logs deploy/handbook lists the chunks it retrieved.", _r_diag),
        ("retrieves", "Covered questions are answered from the right passage",
         "Cosine similarity is larger for closer chunks: look at the order VectorStore.search returns. Then docker build, "
         "docker push a new tag and kubectl set image deployment/handbook.", _r_retrieves),
        ("grounded", "Other covered questions are answered and uncovered ones are refused",
         "The answer must come from retrieved context only: the model says it does not know when the context has nothing.",
         _r_grounded),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "llm", "the model server"), _r_handbook],
    limitations=[RUNS_CODE],
)
