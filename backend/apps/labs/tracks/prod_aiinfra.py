"""AI infrastructure gaps: Kubeflow Pipelines, Ray, Lustre and Weka."""
from .product_kit import NAME, plab, verdict


def _kfp(w):
    r, s = w["recurring-run"]["nightly-train"], w["step"]["train"]
    good = r["enabled"] and r["pipeline-version"] == "v4" and s["gpu-limit"] == 1 and s["memory-gb"] >= 32 and s["cache"] is False
    return verdict(good, "run nightly-train-0412: Succeeded (preprocess, train, evaluate)", "run: train step OOMKilled/Pending, or stale cached output reused")


plab("ai-infra", "ai-kubeflow-pipeline-run", "medium", "Nightly Kubeflow Training Run Fails",
     ticket="ML-310: the nightly Kubeflow pipeline is disabled after failing: the train step has no GPU and too little memory, and it reuses cached output. Use pipeline version v4.",
     symptom="The train step is OOMKilled.", goal="The recurring run trains fresh data on one GPU and succeeds.",
     world={"recurring-run": {"nightly-train": {"enabled": False, "pipeline-version": "v3", "cron": "0 2 * * *"}}, "step": {"train": {"gpu-limit": 0, "memory-gb": 8, "cache": True}}},
     verbs=[("show", "kfp recurring-run get", "recurring-run"), ("set", "kfp recurring-run update", "recurring-run", {"--name": NAME, "--enabled": "enabled", "--version": ("pipeline-version", ["v3", "v4"]), "--cron": "cron"}),
            ("show", "kfp component show", "step"), ("set", "kfp component set-resources", "step", {"--name": NAME, "--gpu": "gpu-limit", "--memory-gb": "memory-gb", "--cache": "cache"}), ("run", "kfp run create", _kfp)],
     tasks=[("The train step requests one GPU and 32 GB or more", [("step/train/gpu-limit", 1), ("step/train/memory-gb", lambda v: v >= 32)]), ("Caching is off for training", ("step/train/cache", False)), ("Version v4 runs on schedule and succeeds", lambda w: _kfp(w)[0] and w["recurring-run"]["nightly-train"]["enabled"])],
     keep=("The schedule stays 02:00", ("recurring-run/nightly-train/cron", "0 2 * * *")),
     fix=["kfp component set-resources train --gpu 1 --memory-gb 32 --cache false", "kfp recurring-run update nightly-train --version v4 --enabled true", "kfp run create"],
     damage=[["kfp recurring-run update nightly-train --cron '* * * * *'"]],
     hints=["Create a run and read the failure.", "Resources and caching are set per component.", "Use v4 and enable the schedule."], learn=["Kubeflow Pipelines components", "Caching"])


def _ray(w):
    h, g, j = w["head"]["ray-head"], w["group"]["gpu-workers"], w["job"]["tune-llm"]
    good = h["status"] == "running" and g["replicas"] >= 2 and g["max-replicas"] >= 4 and j["num-gpus"] == 1
    return verdict(good, "ray status: 2 GPU workers; job tune-llm SUCCEEDED", "ray status: Demands {'GPU': 8.0}: 1+ pending tasks; no node type can satisfy")


plab("ai-infra", "ai-ray-cluster-pending", "medium", "Ray Job Waits Forever for GPUs",
     ticket="ML-318: the tuning job asks for 8 GPUs per worker task; the nodes have one GPU each and the worker group is scaled to zero.", symptom="Resources requested are infeasible.",
     goal="The job is sized to the cluster and workers are available.",
     world={"head": {"ray-head": {"status": "running"}}, "group": {"gpu-workers": {"replicas": 0, "max-replicas": 1, "gpus-per-node": 1}}, "job": {"tune-llm": {"num-gpus": 8, "entrypoint": "python tune.py"}}},
     verbs=[("show", "ray status", "head"), ("show", "ray group show", "group"), ("set", "ray group scale", "group", {"--name": NAME, "--replicas": "replicas", "--max-replicas": "max-replicas"}),
            ("show", "ray job info", "job"), ("set", "ray job update", "job", {"--name": NAME, "--num-gpus": "num-gpus"}), ("run", "ray job submit", _ray)],
     tasks=[("Each task asks for one GPU", ("job/tune-llm/num-gpus", 1)), ("At least two workers run and it can scale to four", [("group/gpu-workers/replicas", lambda v: v >= 2), ("group/gpu-workers/max-replicas", lambda v: v >= 4)]), ("The job succeeds", lambda w: _ray(w)[0])],
     keep=("The group stays bounded (8 nodes at most)", ("group/gpu-workers/max-replicas", lambda v: v <= 8)),
     fix=["ray job update tune-llm --num-gpus 1", "ray group scale gpu-workers --max-replicas 4 --replicas 2", "ray job submit"],
     damage=[["ray group scale gpu-workers --max-replicas 500"]],
     hints=["`ray status` and the job.", "A task cannot span nodes for its GPUs.", "Size per task, then scale the group."], learn=["Ray resources", "Autoscaling bounds"])


def _lustre(w):
    o, f, d = w["ost"], w["filesystem"]["scratch"], w["layout"]["/scratch/train"]
    good = all(x["state"] == "active" for x in o.values()) and d["stripe-count"] >= 4 and d["stripe-size-mb"] >= 4 and f["mounted"]
    return verdict(good, "IOR read 18 GB/s across 4 OSTs", "IOR read 1.1 GB/s (one OST), or I/O error on an inactive OST")


plab("ai-infra", "ai-lustre-stripe-ost", "hard", "Training Data Reads at One Server's Speed",
     ticket="INC-9705: data loading from Lustre /scratch is slow and some files give I/O errors: one OST is inactive and the dataset directory is not striped.", symptom="1 GB/s and EIO.",
     goal="All OSTs serve and new files in the dataset directory are striped across four of them.",
     world={"ost": {"scratch-OST0000": {"state": "active", "used-pct": 61}, "scratch-OST0001": {"state": "inactive", "used-pct": 58}, "scratch-OST0002": {"state": "active", "used-pct": 55}, "scratch-OST0003": {"state": "active", "used-pct": 57}},
            "filesystem": {"scratch": {"mounted": True}}, "layout": {"/scratch/train": {"stripe-count": 1, "stripe-size-mb": 1}}},
     verbs=[("list", "lfs df", "ost"), ("set", "lctl set_param osc.active", "ost", {"--ost": NAME, "--state": ("state", ["active", "inactive"])}), ("show", "lfs getstripe", "layout"),
            ("set", "lfs setstripe", "layout", {"--dir": NAME, "-c": "stripe-count", "-S": "stripe-size-mb"}), ("set", "lustre_rmmod", "filesystem", {"--fs": NAME, "--mounted": "mounted"}), ("run", "ior-read", _lustre)],
     tasks=[("Every OST is active", lambda w: all(x["state"] == "active" for x in w["ost"].values())), ("The dataset directory stripes 4 ways at 4 MB or more", [("layout//scratch/train/stripe-count", lambda v: v >= 4), ("layout//scratch/train/stripe-size-mb", lambda v: v >= 4)]), ("The read test reaches full speed", lambda w: _lustre(w)[0])],
     keep=("The file system stays mounted", ("filesystem/scratch/mounted", True)),
     fix=["lctl set_param osc.active --ost scratch-OST0001 --state active", "lfs setstripe --dir /scratch/train -c 4 -S 4", "ior-read"],
     damage=[["lustre_rmmod --fs scratch --mounted false"]],
     hints=["`lfs df` and `lfs getstripe`.", "A stripe count of 1 uses a single OST.", "Reactivate the OST, then set the layout."], learn=["OSTs", "Lustre striping"])


def _weka(w):
    d, c, f = w["drive"], w["client"]["gpu-node-01"], w["filesystem"]["datasets"]
    good = all(x["status"] == "ACTIVE" for x in d.values()) and c["mode"] == "DPDK" and c["cores"] >= 2 and f["total-gb"] >= 50000
    return verdict(good, "fio: 41 GB/s, 90us latency; datasets 60% used", "fio: 3 GB/s via UDP mode, or no space / drive not active")


plab("ai-infra", "ai-weka-client-and-drive", "medium", "Weka Client Is Slow and the File System Is Full",
     ticket="INC-9712: gpu-node-01 mounts Weka in UDP mode, one drive is deactivated and the datasets file system is full at 40 TB.", symptom="Low throughput and ENOSPC.",
     goal="All drives serve, the client uses DPDK and the file system has room.",
     world={"drive": {"disk-0": {"status": "ACTIVE"}, "disk-1": {"status": "INACTIVE"}, "disk-2": {"status": "ACTIVE"}}, "client": {"gpu-node-01": {"mode": "UDP", "cores": 0}}, "filesystem": {"datasets": {"total-gb": 40000, "used-gb": 40000}}},
     verbs=[("list", "weka cluster drive", "drive"), ("set", "weka cluster drive activate", "drive", {"--id": NAME, "--status": ("status", ["ACTIVE"])}), ("show", "weka local ps", "client"),
            ("set", "weka mount-options", "client", {"--host": NAME, "--net": ("mode", ["UDP", "DPDK"]), "--num-cores": "cores"}), ("list", "weka fs", "filesystem"), ("set", "weka fs update", "filesystem", {"--name": NAME, "--total-capacity-gb": "total-gb"}),
            ("del", "weka fs delete", "filesystem", {"--name": NAME}), ("run", "fio-weka", _weka)],
     tasks=[("Every drive is ACTIVE", lambda w: all(x["status"] == "ACTIVE" for x in w["drive"].values())), ("The client mounts with DPDK on two or more cores", [("client/gpu-node-01/mode", "DPDK"), ("client/gpu-node-01/cores", lambda v: v >= 2)]), ("The file system is at least 50 TB and the test passes", lambda w: _weka(w)[0])],
     keep=("The datasets file system is kept", lambda w: "datasets" in w["filesystem"]),
     fix=["weka cluster drive activate --id disk-1 --status ACTIVE", "weka mount-options --host gpu-node-01 --net DPDK --num-cores 4", "weka fs update --name datasets --total-capacity-gb 60000", "fio-weka"],
     damage=[["weka fs delete --name datasets"]],
     hints=["Drives, client, file system.", "UDP mode is a fallback; DPDK needs dedicated cores.", "Grow the file system."], learn=["Weka client modes", "Capacity management"])
