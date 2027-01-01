"""AI/ML gaps: LoRA fine-tuning, MLflow, quantisation and hallucination evaluation."""
from .product_kit import NAME, plab, verdict


def _ft(w):
    c = w["config"]["lora"]
    good = c["method"] == "lora" and 8 <= c["r"] <= 32 and 1e-5 <= float(c["lr"]) <= 3e-4 and c["eval-split"] >= 5 and c["batch-size"] * c["grad-accum"] >= 16 and c["batch-size"] <= 4
    return verdict(good, "train: finished; eval loss 1.9 -> 0.7; adapter 38 MB", "train: CUDA out of memory, loss nan, or nothing held out to evaluate")


plab("ai-ml", "ml-lora-finetune-config", "medium", "LoRA Fine-Tune Runs Out of Memory and Diverges",
     ticket="ML-210: fine-tuning the support model on one 24 GB GPU fails. The config asks for a full fine-tune, a huge learning rate and no evaluation split.",
     symptom="CUDA out of memory; loss nan.", goal="A LoRA run that fits the GPU, converges and is evaluated.",
     world={"config": {"lora": {"method": "full", "r": 256, "lr": "0.05", "batch-size": 16, "grad-accum": 1, "eval-split": 0, "base-model": "support-7b"}}},
     verbs=[("show", "finetune config show", "config"), ("set", "finetune config set", "config", {"--name": NAME, "--method": ("method", ["full", "lora"]), "--r": "r", "--lr": "lr", "--batch-size": "batch-size", "--grad-accum": "grad-accum", "--eval-split": "eval-split", "--base-model": "base-model"}),
            ("run", "finetune train", _ft)],
     tasks=[("Only LoRA adapters are trained, with rank 8 to 32", [("config/lora/method", "lora"), ("config/lora/r", lambda v: 8 <= v <= 32)]), ("Memory fits: batch 4 or less, effective batch 16 or more", lambda w: w["config"]["lora"]["batch-size"] <= 4 and w["config"]["lora"]["batch-size"] * w["config"]["lora"]["grad-accum"] >= 16),
            ("At least 5% is held out and the run converges", lambda w: _ft(w)[0])],
     keep=("The base model is unchanged", ("config/lora/base-model", "support-7b")),
     fix=["finetune config set lora --method lora --r 16 --lr 0.0002", "finetune config set lora --batch-size 4 --grad-accum 4 --eval-split 10", "finetune train"],
     damage=[["finetune config set lora --base-model tiny-1b"]],
     hints=["Train and read the failure.", "LoRA trains small matrices; gradient accumulation keeps the effective batch.", "Learning rates near 2e-4 suit LoRA."], learn=["LoRA rank", "Gradient accumulation", "Held-out evaluation"])


def _mlf(w):
    r, m = w["run"], w["model-version"]
    good = w["server"]["tracking"]["uri"] == "http://mlflow.fixitlab.local:5000" and m["churn/3"]["alias"] == "champion" and m["churn/2"]["alias"] != "champion"
    return verdict(good, "load_model('models:/churn@champion') -> version 3, AUC 0.91", "serving loads the wrong or no model (AUC 0.62 in production)")


plab("ai-ml", "ml-mlflow-champion-alias", "easy", "Production Serves the Worst Model Version",
     ticket="ML-217: the champion alias points at churn version 2 (AUC 0.62). Version 3 scored 0.91; the training job logs to a local folder, not the tracking server.",
     symptom="Predictions are poor.", goal="Runs go to the shared tracking server and champion is the best version.",
     world={"server": {"tracking": {"uri": "file:./mlruns"}}, "run": {"run-a": {"version": "churn/2", "auc": "0.62"}, "run-b": {"version": "churn/3", "auc": "0.91"}}, "model-version": {"churn/2": {"alias": "champion"}, "churn/3": {"alias": "-"}}},
     verbs=[("show", "mlflow config show", "server"), ("set", "mlflow config set", "server", {"--name": NAME, "--tracking-uri": "uri"}), ("list", "mlflow runs list", "run"), ("list", "mlflow models versions", "model-version"),
            ("set", "mlflow models set-alias", "model-version", {"--version": NAME, "--alias": "alias"}), ("del", "mlflow models delete-version", "model-version", {"--version": NAME}), ("run", "serving-check", _mlf)],
     tasks=[("The client logs to the shared tracking server", ("server/tracking/uri", "http://mlflow.fixitlab.local:5000")), ("Version 3 is champion", ("model-version/churn/3/alias", "champion")), ("Version 2 no longer holds the alias and serving is right", lambda w: _mlf(w)[0])],
     keep=("No model version is deleted", lambda w: len(w["model-version"]) == 2),
     fix=["mlflow config set tracking --tracking-uri http://mlflow.fixitlab.local:5000", "mlflow models set-alias --version churn/2 --alias -", "mlflow models set-alias --version churn/3 --alias champion", "serving-check"],
     damage=[["mlflow models delete-version --version churn/2"]],
     hints=["Compare the runs' metrics.", "An alias is how serving picks a version.", "Move `champion`, do not delete versions."], learn=["MLflow tracking", "Registry aliases"])


def _quant(w):
    s = w["serving"]["assistant"]
    good = s["quantization"] in ("awq-4bit", "gptq-4bit", "int8") and s["min-quality"] >= 90 and s["dtype"] != "float32"
    quality = {"none": 95, "int8": 93, "awq-4bit": 92, "gptq-4bit": 91, "gguf-2bit": 61}[s["quantization"]]
    memory = {"none": 28, "int8": 15, "awq-4bit": 9, "gptq-4bit": 9, "gguf-2bit": 6}[s["quantization"]]
    good = good and memory <= 16 and quality >= 90
    return verdict(good, f"loaded {memory} GB of 16 GB; eval score {quality}", f"memory {memory} GB of 16 GB, eval score {quality} (needs to fit and score 90+)")


plab("ai-ml", "ml-quantization-memory-quality", "medium", "Assistant Model Does Not Fit the 16 GB GPU",
     ticket="ML-224: the 13B assistant must run on a 16 GB GPU. Someone tried 2-bit quantisation and answers became nonsense.", symptom="OOM unquantised; garbage at 2 bits.",
     goal="A quantisation that fits and keeps the evaluation score at 90 or more.",
     world={"serving": {"assistant": {"quantization": "gguf-2bit", "dtype": "float32", "min-quality": 90, "gpu-gb": 16}}},
     verbs=[("show", "serve config show", "serving"), ("set", "serve config set", "serving", {"--name": NAME, "--quantization": ("quantization", ["none", "int8", "awq-4bit", "gptq-4bit", "gguf-2bit"]), "--dtype": ("dtype", ["float32", "bfloat16", "float16"]), "--min-quality": "min-quality"}),
            ("run", "serve evaluate", _quant)],
     tasks=[("A 4-bit or 8-bit quantisation is selected", ("serving/assistant/quantization", lambda v: v in ("awq-4bit", "gptq-4bit", "int8"))), ("Computation does not use float32", ("serving/assistant/dtype", lambda v: v != "float32")), ("It fits and scores 90 or more", lambda w: _quant(w)[0])],
     keep=("The quality bar is not lowered", ("serving/assistant/min-quality", 90)),
     fix=["serve config set assistant --quantization awq-4bit --dtype float16", "serve evaluate"],
     partial=[["serve config set assistant --quantization awq-4bit"]],
     damage=[["serve config set assistant --min-quality 50"]],
     hints=["Evaluate and read memory and score.", "Fewer bits save memory and cost quality.", "4-bit AWQ is the usual balance."], learn=["Quantisation trade-offs", "Evaluating before release"])


def _hal(w):
    p, e = w["pipeline"]["kb-answers"], w["eval"]["groundedness"]
    good = p["temperature"] == "0.1" and p["top-k"] >= 4 and p["require-citations"] and p["refuse-without-context"] and e["gate"] >= 95 and e["cases"] == 200
    return verdict(good, "eval: groundedness 97.5% on 200 cases; unanswerable questions refused", "eval: groundedness 71%: invented policy numbers in 58 answers")


plab("ai-ml", "ml-hallucination-eval-gate", "medium", "Knowledge-Base Assistant Invents Policy Numbers",
     ticket="ML-231: the assistant quoted a refund policy that does not exist. It runs at temperature 1.2 with no retrieved context required and the release gate is 50%.", symptom="Confident false answers.",
     goal="Answers are grounded in retrieved text and a strict evaluation gates releases.",
     world={"pipeline": {"kb-answers": {"temperature": "1.2", "top-k": 0, "require-citations": False, "refuse-without-context": False}}, "eval": {"groundedness": {"gate": 50, "cases": 200}}},
     verbs=[("show", "rag config show", "pipeline"), ("set", "rag config set", "pipeline", {"--name": NAME, "--temperature": "temperature", "--top-k": "top-k", "--require-citations": "require-citations", "--refuse-without-context": "refuse-without-context"}),
            ("show", "eval config show", "eval"), ("set", "eval config set", "eval", {"--name": NAME, "--gate": "gate", "--cases": "cases"}), ("run", "eval run", _hal)],
     tasks=[("Retrieval supplies at least four passages at low temperature", [("pipeline/kb-answers/top-k", lambda v: v >= 4), ("pipeline/kb-answers/temperature", "0.1")]), ("Answers need citations and refuse without context", [("pipeline/kb-answers/require-citations", True), ("pipeline/kb-answers/refuse-without-context", True)]), ("The release gate is 95% and the evaluation passes", lambda w: _hal(w)[0])],
     keep=("The evaluation set is not trimmed", ("eval/groundedness/cases", 200)),
     fix=["rag config set kb-answers --temperature 0.1 --top-k 6", "rag config set kb-answers --require-citations true --refuse-without-context true", "eval config set groundedness --gate 95", "eval run"],
     damage=[["eval config set groundedness --cases 5"]],
     hints=["Run the evaluation.", "Ground answers in retrieved passages and allow the model to say it does not know.", "Set temperature 0.1 and gate at 95."], learn=["Groundedness evaluation", "Release gates"])
