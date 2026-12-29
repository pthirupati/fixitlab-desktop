"""AI infrastructure labs, second set: every lab fails untouched and passes only after the real fix."""
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_ai_files as F
from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs_ai2 as ai2
from tests.k8s_lab_case import LOCMEM_CACHE, REG, LabChecks, ship

PREPARE, REGISTRY, VECTOR, AGENTS, GATEWAY, BENCH, DATA, TRACE, SECURE, COST, HELPDESK, SHOP = (
    "k8s-ai-model-prepare", "k8s-ai-model-registry", "k8s-ai-vector-db-rag", "k8s-ai-multi-agent", "k8s-ai-model-gateway",
    "k8s-ai-training-benchmark", "k8s-ai-dataset-storage", "k8s-ai-request-tracing", "k8s-ai-workload-security",
    "k8s-ai-gpu-cost", "k8s-ai-build-agent-from-scratch", "k8s-ai-build-networked-app")

_CURL = "kubectl exec deploy/toolbox -- curl -s "
_API = "http://model-registry:5000/api/models/support-assistant"

_PREPARE_JOB = ai2.job("prepare-model", "models.local/model-tools:1.0",
                       {"SOURCE": "hub://meta-sim/medium-llm-13b", "FORMAT": "safetensors", "QUANTIZATION": "fp16",
                        "OUTPUT": "/models/support-13b", "HUB_TOKEN": ai2.from_secret("hub-token", "token")},
                       claim="model-cache", mount="/models")

_VECTORDB = (ai2.deployment("vectordb", "models.local/vectordb:1.0", port=6333, claim="vectordb-data", mount="/data")
             + "---\n" + ai2.service("vectordb", 6333))

_GATEWAY_YAML = ai2.app("gateway", "gateway", {
    "ROUTES": '{"tiny-llm-1b": "http://llm-chat:8000", "code-llm-1b": "http://llm-code:8000"}',
    "GATEWAY_KEY": ai2.from_secret("gateway-key", "key")}).replace("gateway:v1", "gateway:v2")

_POLICY = ("apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata: {name: only-%s}\nspec:\n"
           "  podSelector: {matchLabels: {app: %s}}\n  policyTypes: [Ingress]\n  ingress:\n"
           "  - from:\n    - podSelector: {matchLabels: {app: %s}}\n")

_SECURE_LLM = (ai2.deployment("llm", "models.local/llm-server:1.0",
                              {"MODEL": "tiny-llm-1b", "HUB_TOKEN": ai2.from_secret("hub-token", "token")})
               + "---\n" + ai2.service("llm", 8000))

_STOREFRONT_YAML = (ai2.deployment("storefront", f"{REG}/storefront:v1", probe=True) + "---\n"
                    + ai2.service("storefront", 80, 8000, kind="LoadBalancer"))

FIX = {
    PREPARE: ["kubectl logs job/prepare-model", ("write", "models/prepare.yaml", _PREPARE_JOB),
              "kubectl delete job prepare-model", "kubectl apply -f models/prepare.yaml"],
    REGISTRY: [_CURL + _API,
               _CURL + f"-X POST {_API}/aliases -d '{{\"alias\": \"production\", \"version\": 2}}'",
               "kubectl rollout restart deployment/llm",
               _CURL + f"-X POST {_API}/versions/3/stage -d '{{\"stage\": \"Archived\"}}'"],
    VECTOR: ["kubectl logs deploy/handbook", ("write", "rag/k8s/vectordb.yaml", _VECTORDB),
             "kubectl apply -f rag/k8s/vectordb.yaml", "kubectl delete job indexer", "kubectl apply -f rag/k8s/indexer.yaml",
             "kubectl set env deployment/handbook EMBED_MODEL=embed-large", ("write", "rag/app.py", ai2._VDB_APP),
             *ship("handbook", "rag", "handbook")],
    AGENTS: ["kubectl logs deploy/orchestrator", "kubectl set env deployment/orchestrator BILLING_URL=http://billing-agent",
             ("write", "agents/orchestrator/app.py", ai2._ORCHESTRATOR),
             *ship("orchestrator", "agents/orchestrator", "orchestrator")],
    GATEWAY: ["kubectl logs deploy/gateway", ("write", "gateway/app.py", ai2._GATEWAY),
              f"docker build -t {REG}/gateway:v2 gateway && docker push {REG}/gateway:v2",
              ("write", "gateway/k8s/gateway.yaml", _GATEWAY_YAML), "kubectl apply -f gateway/k8s/gateway.yaml"],
    BENCH: [("write", "bench/bench-b8.yaml", ai2._bench_job("bench-b8", 8)),
            ("write", "bench/bench-b32.yaml", ai2._bench_job("bench-b32", 32, checkpointing=1)),
            "kubectl apply -f bench/bench-b4.yaml", "kubectl apply -f bench/bench-b8.yaml", "kubectl apply -f bench/bench-b32.yaml",
            "kubectl create configmap bench-results --from-literal=bench-b4=1800 --from-literal=bench-b8=2400 "
            "--from-literal=bench-b32=2400",
            "kubectl delete job finetune", ("write", "bench/finetune.yaml", ai2._bench_job("finetune", 8, 3)),
            "kubectl apply -f bench/finetune.yaml"],
    DATA: ["kubectl logs job/train", "kubectl delete job train", "kubectl delete job prepare-data", "kubectl delete pvc dataset",
           ("write", "training/claim.yaml", ai2.pvc("dataset", "100Gi", "nfs-rwx", "ReadWriteMany")),
           "kubectl apply -f training/claim.yaml", "kubectl apply -f training/data.yaml",
           ("write", "training/workers.txt", "DATA_LOADER_WORKERS 6\n")],
    TRACE: ["kubectl set env deployment/chat OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318",
            "kubectl set env deployment/retriever OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318 OTEL_SERVICE_NAME=retriever",
            ("write", "chat/app.py", ai2._CHAT), *ship("chat", "chat", "chat"),
            "kubectl set env deployment/llm MAX_BATCH_SIZE=1"],
    SECURE: ["kubectl create secret generic hub-token --from-literal=token=hf-rotated-1",
             ("write", "k8s/llm.yaml", _SECURE_LLM), "kubectl apply -f k8s/llm.yaml",
             ("write", "k8s/policy.yaml", _POLICY % ("assistant", "llm", "assistant")), "kubectl apply -f k8s/policy.yaml",
             "kubectl delete clusterrolebinding assistant-admin"],
    COST: ["kubectl scale deployment/notebook --replicas=0", "kubectl scale deployment/llm --replicas=1",
           "kubectl create quota gpu-cap --hard=requests.nvidia.com/gpu=12"],
    HELPDESK: [("write", "helpdesk/app.py", ai2._HELPDESK), ("write", "helpdesk/Dockerfile", F.PY_DOCKERFILE),
               f"docker build -t {REG}/helpdesk:v1 helpdesk && docker push {REG}/helpdesk:v1",
               ("write", "k8s/helpdesk.yaml", ai2.app("helpdesk", "helpdesk", {"ORDERS": ai2.from_config("orders", "ORDERS")})),
               "kubectl apply -f k8s/helpdesk.yaml"],
    SHOP: [("write", "storefront/app.py", ai2._STOREFRONT), ("write", "storefront/Dockerfile", F.PY_DOCKERFILE),
           f"docker build -t {REG}/storefront:v1 storefront && docker push {REG}/storefront:v1",
           ("write", "k8s/storefront.yaml", _STOREFRONT_YAML), "kubectl apply -f k8s/storefront.yaml",
           ("write", "k8s/policy.yaml", _POLICY % ("storefront", "inventory", "storefront")),
           "kubectl apply -f k8s/policy.yaml"],
}

# The training manifest is the setup's, with more loader workers.
_TRAIN_FIXED = ("apiVersion: v1\nkind: Service\nmetadata:\n  name: train-rendezvous\nspec:\n  clusterIP: None\n"
                "  selector: {job-name: train}\n  ports:\n  - port: 29500\n---\n"
                + ai2.job("train", "models.local/trainer:2.0",
                          {"MODEL": "small-llm-7b", "BATCH_SIZE": 8, "NPROC_PER_NODE": 4, "WORLD_SIZE": 2,
                           "MASTER_ADDR": "train-rendezvous", "DATASET": "/data/support-chats", "DATA_LOADER_WORKERS": 6},
                          claim="dataset", mount="/data", gpus=4, pods=2))
FIX[DATA][-1:] = [("write", "training/train.yaml", _TRAIN_FIXED), "kubectl apply -f training/train.yaml"]


@override_settings(CACHES=LOCMEM_CACHE)
class K8sAiInfraLabTests(LabChecks, SimpleTestCase):
    SLUGS = list(FIX)
    FIX = FIX

    def test_answers_written_into_the_program_do_not_pass(self):
        sid = self.start(HELPDESK)
        cheat = ai2._HELPDESK.replace('os.environ.get("ORDERS", "")', '"B205=delivered;A100=shipped"')
        self.assertNotEqual(cheat, ai2._HELPDESK)
        steps = list(FIX[HELPDESK])
        steps[0] = ("write", "helpdesk/app.py", cheat)
        self.run_cmds(sid, steps)
        self.assert_fails(sid, HELPDESK)

    def test_a_server_cannot_load_a_model_that_was_not_converted(self):
        sid = self.start(PREPARE)
        wrong = FIX[PREPARE][1][2].replace('"safetensors"', '"gguf"')
        self.run_cmds(sid, ["kubectl delete job prepare-model", ("write", "models/prepare.yaml", wrong),
                            "kubectl apply -f models/prepare.yaml"])
        self.assertIn("loads safetensors", self.output(sid, "kubectl logs deploy/llm"))
        self.assert_fails(sid, PREPARE)

    def test_a_gateway_without_a_key_does_not_pass(self):
        sid = self.start(GATEWAY)
        self.run_cmds(sid, FIX[GATEWAY])
        self.run_cmds(sid, ["kubectl set env deployment/gateway GATEWAY_KEY-"])
        self.assert_fails(sid, GATEWAY)

    def test_traces_are_recorded_for_the_learner_to_read(self):
        sid = self.start(TRACE)
        self.run_cmds(sid, FIX[TRACE])
        self.run_cmds(sid, ["kubectl exec deploy/toolbox -- curl -s http://chat/ask?q=passwords"])
        out = self.output(sid, "kubectl exec deploy/toolbox -- curl -s http://collector:4318/api/traces")
        for service in ('"chat"', '"retriever"', '"llm"'):
            self.assertIn(service, out)

    def test_the_vector_database_answers_curl(self):
        sid = self.start(VECTOR)
        self.assertIn("handbook", self.output(sid, _CURL + "http://vectordb:6333/collections"))
        self.assertIn("dimension", self.output(
            sid, _CURL + "-X POST http://vectordb:6333/collections/handbook/search -d "
                         "'{\"query\": \"holiday\", \"embed_model\": \"embed-small\"}'"))
