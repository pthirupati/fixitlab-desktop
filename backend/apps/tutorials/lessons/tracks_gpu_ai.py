"""Track lessons: NVIDIA GPU, AMD GPU, AI infrastructure and AI/ML.

GPU lessons run on the modelled GPU node: there is no hardware behind them and every figure is simulated.  NVIDIA and
AMD lessons use their own tools and are kept apart.
"""
from __future__ import annotations

from apps.vmware_sim import gpu_shell, gpu_stack
from apps.vmware_sim.gpu_fleet.amd import host as amd_host

from .track_kit import after, both, content_of, files, has_text, lesson, see, task


def _nvidia_setup(env):
    gpu_shell.run_line(env.state, "systemctl start nvidia-fabricmanager nvidia-dcgm")


def _unconfigured_runtime(env):
    _nvidia_setup(env)
    env.state["fs"]["/etc/containerd/config.toml"] = {**env.state["fs"].get("/etc/containerd/config.toml", {}), "c": gpu_stack.CONTAINERD_BASE}


def _amd_setup(env):
    amd_host.amd_world(env.state, installed="6.2")


def _cordoned(env):
    node = env.state["k8s"]["nodes"][env.lesson.hostname]
    return node["unschedulable"], "The node still accepts new pods."


def _returned(env):
    if env.state["k8s"]["nodes"][env.lesson.hostname]["unschedulable"]:
        return False, "The node is still cordoned."
    if not any("kubectl uncordon" in entry["cmd"] and entry["code"] == 0 for entry in env.history):
        return False, "The node has not been put back into service."
    return True, ""


NVIDIA_PROD = lesson(
    "nvidia-node-maintenance-window", "NVIDIA GPU", "production", "Take a GPU node out of service and give it back",
    "Cordon and drain, prove the hardware with a long diagnostic, collect evidence, pin the driver and return the node.",
    "Before you touch a busy GPU server you stop new work arriving, move the old work away, test, and only then let work back.",
    "Closing a lane: cones first, wait for traffic to leave, repair, inspect, reopen.",
    "A rushed repair on a scheduled node kills customer jobs, and a node returned without evidence fails again at night.",
    ["cordon | stop scheduling new pods on the node", "drain | evict the pods already there", "DCGM level 3 | a long stress diagnostic",
     "bug report | a bundle of logs for the vendor", "change window | the agreed time for risky work"],
    "flowchart LR\n  c[\"cordon\"] --> d[\"drain\"] --> t[\"dcgmi diag -r 3\"] --> e[\"evidence\"] --> h[\"hold versions\"] --> u[\"uncordon\"]\n"
    "  k[\"Kubernetes scheduler\"] -.stops placing pods.- c",
    ["cordon | marks the node unschedulable | new jobs land mid-repair", "diagnostic | proves compute, memory and links | a bad GPU goes back to customers",
     "evidence bundle | lets the vendor act without the node | a second outage to collect logs", "package hold | keeps the tested driver | patching changes it silently"],
    ["Drain refuses to finish | kubectl get pods -A shows what is left | ask the owner, never delete data blindly",
     "Diagnostic fails on one GPU | dmesg for Xid lines | keep the node out and open a case",
     "Pods stay Pending afterwards | kubectl get nodes shows SchedulingDisabled | uncordon the node"],
    "The ticket records who drained it, the diagnostic result, the bundle name and the time it returned. Everything here is simulated.",
    (see("before", "Look before you touch", "Record what the node looks like now.", ["nvidia-smi", "kubectl get nodes"],
         how="Ready means the scheduler may place work here."),
     task("drain", "Stop new work and move the rest", "Cordon gpu-node-07, then drain it.", _cordoned,
          ["kubectl cordon gpu-node-07", "kubectl drain gpu-node-07 --ignore-daemonsets"],
          ["kubectl cordon NODE stops scheduling.", "kubectl drain NODE --ignore-daemonsets evicts the pods."]),
     task("diag", "Stress the hardware", "Run the level 3 diagnostic and keep its output in /root/diag.txt.",
          after(has_text("/root/diag.txt", r"(?i)pass"), (r"dcgmi\s+diag\s+-r\s*3", "dcgmi diag -r 3")), ["dcgmi diag -r 3 > /root/diag.txt", "cat /root/diag.txt"],
          ["dcgmi diag -r 3, redirected with >."]),
     see("bundle", "Collect evidence", "Gather the vendor bundle and read the kernel log.", ["nvidia-bug-report.sh", "dmesg"],
         how="Xid lines in dmesg name the GPU and the class of fault."),
     task("hold", "Pin the tested driver", "Hold nvidia-driver-535-server and nvidia-fabricmanager-535.",
          lambda env: ({"nvidia-driver-535-server", "nvidia-fabricmanager-535"} <= set(env.state["drv"].get("holds") or []),
                       "The two packages are not both held."),
          ["apt-mark hold nvidia-driver-535-server nvidia-fabricmanager-535"], ["apt-mark hold PACKAGE PACKAGE"]),
     task("return", "Give the node back", "Make the node schedulable again.", _returned,
          ["kubectl uncordon gpu-node-07", "kubectl get nodes"], ["kubectl uncordon NODE"])),
    ("The diagnostic fails on one GPU out of eight. What do you do?",
     ["Uncordon and hope", "Keep the node cordoned, save the evidence and open a repair case", "Disable DCGM", "Reboot until it passes"], 1,
     "A node that failed its test is not returned until the fault is explained."),
    minutes=25, setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07")


def _partitioned(value, key):
    def check(env):
        cards = amd_host.managed(env.state)["gpus"]
        return all(g[key] == value for g in cards if g["idx"] == 0), f"GPU 0 is not set to {value} yet."
    return check


def _capped(env):
    return amd_host.managed(env.state)["gpus"][0]["power_cap"] == 500, "GPU 0 does not have a 500 W power cap."


AMD_ADV = lesson(
    "amd-partitioning-power", "AMD GPU", "advanced", "Partition an Instinct GPU and cap its power",
    "Split one MI300X into compute partitions for small jobs, set a power cap, then restore the whole card.",
    "One large accelerator can be presented as several smaller devices, and you can limit how much power it draws.",
    "Dividing a large oven into shelves so eight small dishes can bake at once.",
    "Small inference models waste a whole card, and a rack has a power budget that eight uncapped cards can exceed.",
    ["SPX | one partition: the whole GPU is one device", "CPX | one partition per compute die, eight on MI300X",
     "NPS1 / NPS4 | how HBM is interleaved across memory stacks", "power cap | the most the card may draw"],
    "flowchart TB\n  card[\"MI300X\"] --> spx[\"SPX: 1 device\"]\n  card --> cpx[\"CPX: 8 devices\"]\n  card --- cap[\"power cap\"]\n  smi[\"amd-smi set\"] --> card",
    ["compute partition | how many devices the OS sees | jobs get a whole card or fail to fit",
     "memory partition | locality of HBM | lower bandwidth for small jobs", "power cap | protects the rack budget | breakers or thermal throttling"],
    ["Partition change refused | amd-smi process shows a client | stop the workload first",
     "Scheduler sees the wrong device count | amd-smi list | restart the device plugin after repartitioning",
     "Lower throughput after capping | amd-smi metric -p | agree the cap against the performance target"],
    "Repartitioning is a maintenance action: drain the node, change it, verify the device count, then return it. Simulated hardware.",
    (see("before", "Current layout", "Show the devices and how they are partitioned.", ["amd-smi list", "amd-smi partition"],
         how="SPX means each card is one device."),
     task("cpx", "Split GPU 0", "Set GPU 0 to CPX.", _partitioned("CPX", "partition"),
          ["amd-smi set --compute-partition CPX --gpu 0"], ["amd-smi set --compute-partition MODE --gpu N"]),
     see("count", "Count the devices", "List the devices again.", ["amd-smi list", "rocm-smi"],
         how="Card 0 now appears as eight devices."),
     task("cap", "Cap the power", "Limit GPU 0 to 500 W.", _capped, ["amd-smi set --power-cap 500 --gpu 0", "amd-smi metric -p"],
          ["amd-smi set --power-cap WATTS --gpu N"]),
     task("restore", "Restore the whole card", "Return GPU 0 to SPX, keeping the cap.", both(_partitioned("SPX", "partition"), _capped),
          ["amd-smi set --compute-partition SPX --gpu 0"], ["The same option, with SPX."])),
    ("Why does amd-smi refuse to repartition a busy GPU?",
     ["Licensing", "Running processes hold the device that would disappear", "The fan is slow", "It never refuses"], 1,
     "Changing the partition mode removes and recreates the device nodes."),
    setup=_amd_setup, sim_type="gpu", hostname="gpu-node-07")


AMD_PROD = lesson(
    "amd-node-maintenance", "AMD GPU", "production", "Maintain an Instinct node: baseline, reset, prove",
    "Save a health baseline, pin ROCm, reset a GPU and compare before and after.",
    "You write down how the server looks, do the risky step, and show it looks the same or better afterwards.",
    "Photographing the fuse box before you touch it.",
    "Without a baseline nobody can tell whether a repair helped or an upgrade broke something.",
    ["baseline | readings taken while healthy", "bad page | HBM page retired after errors", "GPU reset | reinitialise one device without a reboot",
     "package hold | stop apt upgrading the tested stack"],
    "flowchart LR\n  b[\"baseline file\"] --> h[\"hold ROCm\"] --> r[\"amd-smi reset\"] --> a[\"after file\"] --> c[\"compare and return\"]",
    ["baseline | evidence before the change | no way to show what changed", "hold | keeps kernel driver and ROCm together | a patch run breaks GPU jobs",
     "reset | recovers a hung GPU | a full reboot and lost jobs", "comparison | proves the node is fit | faults return to production"],
    ["Reset refused | amd-smi process | stop the jobs using the card", "Bad page count rising | amd-smi bad-pages | plan the card replacement",
     "No GPUs after a kernel update | dkms status | build or install the module for the running kernel"],
    "Attach both files to the change record. Hardware and figures here are simulated.",
    (task("baseline", "Save the baseline", "Write the GPU list and ECC counters to /root/before.txt.",
          after(has_text("/root/before.txt", r"(?i)gpu"), (r"amd-smi\s+metric", "amd-smi metric -e")), ["amd-smi metric -e > /root/before.txt", "amd-smi bad-pages"],
          ["amd-smi metric -e shows the error counters; redirect it with >."]),
     task("hold", "Pin the stack", "Hold amdgpu-dkms and rocm.",
          after(lambda env: (bool(content_of(env, "/root/holds.txt")) and "amdgpu-dkms" in content_of(env, "/root/holds.txt")
                             and "rocm" in content_of(env, "/root/holds.txt"), "Hold both packages, then save apt-mark showhold to /root/holds.txt."),
                (r"apt-mark\s+hold\b", "apt-mark hold")),
          ["apt-mark hold amdgpu-dkms rocm", "apt-mark showhold > /root/holds.txt"], ["apt-mark hold, then apt-mark showhold > FILE"]),
     see("reset", "Reset one GPU", "Check that nothing is using the cards, then reset GPU 0.",
         ["amd-smi process", "amd-smi reset --gpureset --gpu 0"], how="Never reset a card with running processes."),
     task("after", "Prove it came back", "Write the same ECC reading to /root/after.txt.",
          after(has_text("/root/after.txt", r"(?i)gpu"), (r"amd-smi\s+reset", "the GPU reset"), (r"amd-smi\s+metric", "amd-smi metric -e")),
          ["amd-smi metric -e > /root/after.txt", "amd-smi list"], ["The same command as the baseline, another file."]),
     see("logs", "Check the module and log", "Confirm the module is built and read the kernel log.", ["dkms status", "dmesg"],
         how="The module must be installed for the running kernel.")),
    ("What makes a post-repair reading useful?",
     ["It is long", "The same reading was taken before, so they can be compared", "It is in colour", "It was run twice"], 1,
     "A single reading cannot show change."),
    setup=_amd_setup, sim_type="gpu", hostname="gpu-node-07")


AI_INT = lesson(
    "ai-infra-capacity-inventory", "AI infrastructure", "intermediate", "Turn a node inventory into schedulable capacity",
    "Query each GPU in machine-readable form, read the topology and publish what one node can offer.",
    "Planners need numbers in a table, not a screen of text: how many GPUs, how much memory, how well connected.",
    "A warehouse stock sheet before anyone takes orders.",
    "A scheduler that believes in capacity which is not there leaves jobs queued or crashing with out of memory.",
    ["CSV query | output meant for programs", "topology | which GPUs share fast links", "allocatable | what the scheduler may hand out"],
    "flowchart LR\n  smi[\"nvidia-smi query\"] --> csv[\"inventory.csv\"] --> plan[\"capacity plan\"] --> sched[\"scheduler\"]\n  topo[\"topology\"] --> plan",
    ["query output | stable columns | screen scraping breaks on upgrades", "topology | places multi-GPU jobs well | slow collectives",
     "kubectl describe node | shows what the cluster believes | plan and cluster disagree"],
    ["Fewer GPUs than expected | nvidia-smi -L and dmesg | check for a fallen GPU", "Cluster reports 0 GPUs | kubectl describe node | device plugin not running",
     "Out of memory on a new model | memory.total in the inventory | schedule on a larger GPU or shard"],
    "Capacity reports are generated from every node nightly and compared with the purchase record. Simulated node.",
    (task("inventory", "Export the inventory", "Save index, name and total memory of each GPU as CSV in /root/inventory.csv.",
          after(has_text("/root/inventory.csv", r"(?i)memory\.total", r"(?i)^7,"), (r"nvidia-smi\s+--query-gpu", "the nvidia-smi query")),
          ["nvidia-smi --query-gpu=index,name,memory.total --format=csv > /root/inventory.csv", "cat /root/inventory.csv"],
          ["nvidia-smi --query-gpu=FIELDS --format=csv"]),
     see("links", "Read the topology", "Show how the GPUs connect.", ["nvidia-smi topo -m"], how="NVxx or NV entries are NVLink paths."),
     see("cluster", "What the cluster believes", "Describe the Kubernetes node.", ["kubectl describe node gpu-node-07"],
         how="If nvidia.com/gpu is missing under Capacity, the device plugin is not running and the scheduler sees no GPUs at all."),
     task("plan", "Publish the plan", "A service needs 2 GPUs per replica. Write gpus=8 and replicas=N to /root/plan.txt.",
          after(has_text("/root/plan.txt", r"gpus=8", r"replicas=4\b"), (r"nvidia-smi\s+--query-gpu", "the inventory query"),
                (r"kubectl\s+describe\s+node", "kubectl describe node")), ["echo gpus=8 replicas=4 > /root/plan.txt"],
          ["Divide the GPUs on this node by the GPUs per replica."])),
    ("Why query in CSV instead of reading the table?",
     ["It is prettier", "Programs can rely on the columns", "It is faster to type", "The table is wrong"], 1,
     "The human table changes layout between driver releases."),
    setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07")


AI_ADV = lesson(
    "ai-infra-gpu-containers", "AI infrastructure", "advanced", "Give containers the GPUs",
    "Wire the NVIDIA container toolkit into containerd, verify the config and check the node in the cluster.",
    "A container cannot see a GPU until the runtime is told how to hand over the device and the matching driver libraries.",
    "A visitor badge that opens exactly the rooms the visitor needs.",
    "The most common 'no GPU in my pod' fault is this layer, not the hardware.",
    ["container runtime | containerd starts containers", "container toolkit | adds devices and driver libraries",
     "device plugin | tells Kubernetes how many GPUs a node has", "runtime class | selects the NVIDIA runtime"],
    "flowchart LR\n  pod[\"pod requests nvidia.com/gpu\"] --> kubelet --> ctd[\"containerd\"] --> ctk[\"nvidia runtime\"] --> gpu[\"GPU\"]\n"
    "  dp[\"device plugin\"] --> kubelet",
    ["toolkit config | registers the nvidia runtime | containers start without devices",
     "containerd restart | loads the new config | the edit has no effect", "device plugin | advertises GPUs | pods stay Pending"],
    ["libnvidia-ml not found in the container | nvidia-ctk not configured | configure and restart containerd",
     "Pods Pending: insufficient nvidia.com/gpu | kubectl describe node | fix the device plugin",
     "Works on one node only | compare /etc/containerd/config.toml | apply the same config everywhere"],
    "In production the GPU Operator manages these pieces; knowing them by hand is how you debug it. Simulated node.",
    (task("configure", "Register the runtime", "Configure containerd for NVIDIA with the toolkit.",
          has_text("/etc/containerd/config.toml", r"runtimes\.nvidia\]"), ["nvidia-ctk runtime configure --runtime=containerd"],
          ["nvidia-ctk runtime configure --runtime=NAME"]),
     see("apply", "Load the change", "Restart containerd and check it.", ["systemctl restart containerd", "systemctl status containerd"],
         how="A config change does nothing until the daemon restarts."),
     see("verify", "Read the result", "Look at the runtime entry that was written.", ["cat /etc/containerd/config.toml"],
         how="Find the runtime named nvidia and the binary it calls."),
     task("evidence", "Record the node state", "Save the node description to /root/node.txt.",
          after(has_text("/root/node.txt", r"Capacity:"), (r"kubectl\s+describe\s+node", "kubectl describe node")),
          ["kubectl describe node gpu-node-07 > /root/node.txt", "cat /root/node.txt"], ["kubectl describe node NAME > FILE"]),
     see("gap", "Find the missing layer", "Search the description for the GPU resource.", ["grep nvidia.com /root/node.txt"],
         how="Only a label matches. There is no nvidia.com/gpu under Capacity: the runtime is ready, but pods can request GPUs only once the device plugin is deployed.")),
    ("Which component tells Kubernetes how many GPUs a node has?",
     ["The device plugin", "The CNI plugin", "CoreDNS", "etcd"], 0, "The kubelet learns extended resources from device plugins."),
    setup=_unconfigured_runtime, sim_type="gpu", hostname="gpu-node-07")


_REQUESTS = "node,gpu_hours_used,gpu_hours_total,failed_jobs\n" + "".join(
    f"{n},{u},{t},{f}\n" for n, u, t, f in (("gpu-a", 150, 192, 1), ("gpu-b", 40, 192, 0), ("gpu-c", 182, 192, 9), ("gpu-d", 160, 192, 0)))

AI_PROD = lesson(
    "ai-infra-fleet-report", "AI infrastructure", "production", "Run the weekly fleet review",
    "Turn a week of usage and failures into utilisation, a sick-node list and an action for on-call.",
    "A platform is run by looking at the same few numbers every week and acting on the ones that moved.",
    "A shop stocktake: what sold, what sat on the shelf, what broke.",
    "Idle GPUs waste money and a flaky node silently wastes other teams' jobs.",
    ["utilisation | used hours divided by available hours", "sick node | fails far more jobs than its peers",
     "cordon | keep new work off a suspect node", "SLO | the agreed target you report against"],
    "flowchart LR\n  metrics[\"DCGM and scheduler data\"] --> csv[\"weekly.csv\"] --> rep[\"report\"] --> act[\"cordon, repair, reassign\"]",
    ["usage data | shows waste | capacity is bought that was not needed", "failure counts | finds bad nodes | users retry on the same bad node",
     "action list | turns data into work | the same report next week"],
    ["Numbers do not add up | wc -l and the header | exclude the header row", "One node looks idle | check it is not cordoned | return or reassign it",
     "Failures blamed on user code | compare the same job on other nodes | cordon the outlier and test it"],
    "Send the report with owners and dates; a list nobody owns is not a review.",
    (see("look", "Read the data", "Look at the week.", ["cat /srv/fleet/weekly.csv"], how="Four nodes of 8 GPUs, 24 hours a day."),
     task("util", "Fleet utilisation", "Write the fleet utilisation as a whole percentage, util=NN, to /root/util.txt.",
          after(has_text("/root/util.txt", r"^util=69\b"), (r"(?:cat|awk|sort|head|cut|column|grep)\\b.*weekly\\.csv", "a command that reads weekly.csv")),
          ["awk -F, 'NR>1 {u+=$2; t+=$3} END {printf \"util=%d\\n\", u*100/t}' /srv/fleet/weekly.csv > /root/util.txt", "cat /root/util.txt"],
          ["Sum used and total with awk, skipping the header (NR>1)."]),
     task("sick", "Find the sick node", "Write the node with the most failed jobs, sick=NAME, to /root/sick.txt.",
          after(has_text("/root/sick.txt", r"^sick=gpu-c\b"), (r"sort\b.*weekly\.csv", "a sort of weekly.csv by the failures column")),
          ["sort -t, -k4 -nr /srv/fleet/weekly.csv", "echo sick=gpu-c > /root/sick.txt"], ["Sort by the fourth column."]),
     see("rank", "Show the evidence", "Rank the nodes by failures.", ["sort -t, -k4 -nr /srv/fleet/weekly.csv"],
         how="One node stands far above the rest.")),
    ("gpu-c is busy but fails many jobs. What first?",
     ["Praise its utilisation", "Cordon it and run diagnostics", "Delete the metrics", "Add more jobs"], 1,
     "High use on a faulty node is wasted use."),
    setup=files({"/srv/fleet/weekly.csv": _REQUESTS}))


_PRED = "id,label,score\n" + "".join(f"{i},{y},{s}\n" for i, (y, s) in enumerate(
    (("1", "0.91"), ("0", "0.12"), ("1", "0.74"), ("0", "0.55"), ("1", "0.40"), ("0", "0.08"), ("1", "0.83"), ("0", "0.22")), 1))
_TRAIN = "".join(f"{v}\n" for v in (20, 22, 19, 21, 20, 23, 18, 21))
_LIVE = "".join(f"{v}\n" for v in (31, 29, 34, 30, 33, 28, 35, 32))

AI_ML_INT = lesson(
    "aiml-detect-data-drift", "AI/ML", "intermediate", "Catch data drift before accuracy falls",
    "Compare a live feature with its training baseline and re-check predictions at your threshold.",
    "A model learned from yesterday's data. When today's data looks different, its answers get worse quietly.",
    "A map drawn before the new road was built.",
    "Labels arrive late, so watching the inputs is often the first warning you get.",
    ["feature | an input value the model uses", "drift | live data differs from training data", "threshold | the score that counts as positive",
     "false negative | a real positive the model missed"],
    "flowchart LR\n  train[\"training data\"] --> model\n  live[\"live data\"] --> model\n  train -.compare.- live\n  model --> preds[\"predictions\"] --> mon[\"monitoring\"]",
    ["baseline | what normal looked like | drift cannot be measured", "input monitoring | early warning | users report bad results first",
     "threshold | trades misses against false alarms | the trade-off is left to chance"],
    ["Means differ widely | compare baseline and live | find the upstream change, then retrain",
     "Sudden drift overnight | check the data pipeline units | fix the pipeline, not the model",
     "Recall fell | count false negatives | lower the threshold only with the owner's agreement"],
    "Alert on drift, but retrain only after checking the data is real and not a broken pipeline.",
    (task("means", "Compare the means", "Write train=N and live=N (mean of each file, one decimal) to /root/drift.txt.",
          after(has_text("/root/drift.txt", r"train=20\.5", r"live=31\.5"), (r"(?:awk|cat|paste)\b.*train_age", "a command that reads train_age.txt"),
                (r"(?:awk|cat|paste)\b.*live_age", "a command that reads live_age.txt")),
          ["awk '{s+=$1} END {printf \"train=%.1f\\n\", s/NR}' /srv/ml/train_age.txt > /root/drift.txt",
           "awk '{s+=$1} END {printf \"live=%.1f\\n\", s/NR}' /srv/ml/live_age.txt >> /root/drift.txt", "cat /root/drift.txt"],
          ["awk can sum a column and divide by NR at the END.", "Use >> for the second line."]),
     see("preds", "Read the predictions", "Look at labels and scores.", ["cat /srv/ml/predictions.csv"], how="Label 1 is a real positive."),
     task("misses", "Count the misses", "At threshold 0.5, write fn=N (real positives scored below 0.5) to /root/fn.txt.",
          after(has_text("/root/fn.txt", r"^fn=1\b"), (r"(?:awk|grep|cat)\b.*predictions\.csv", "a command that reads predictions.csv")),
          ["awk -F, 'NR>1 && $2==1 && $3<0.5 {n++} END {print \"fn=\" n+0}' /srv/ml/predictions.csv > /root/fn.txt", "cat /root/fn.txt"],
          ["Filter rows where the label is 1 and the score is below 0.5."]),
     see("shape", "Check the sample size", "Count the live rows.", ["wc -l /srv/ml/live_age.txt"],
         how="Eight rows is far too few to act on in real life; production monitors use large windows.")),
    ("Live inputs drift sharply in one hour. What do you check first?",
     ["Retrain at once", "Whether the upstream data pipeline changed", "Delete the model", "Raise the threshold"], 1,
     "Many drift alarms are data bugs."),
    setup=files({"/srv/ml/train_age.txt": _TRAIN, "/srv/ml/live_age.txt": _LIVE, "/srv/ml/predictions.csv": _PRED}))


_LOG = "".join(f"2026-12-01T10:00:{i:02d}Z model=v7 latency_ms={ms} status={st}\n" for i, (ms, st) in enumerate(
    ((80, 200), (95, 200), (88, 200), (102, 200), (91, 200), (99, 200), (105, 200), (87, 200), (93, 200), (97, 200),
     (84, 200), (90, 200), (101, 200), (89, 200), (96, 200), (92, 200), (86, 200), (100, 200), (620, 500), (710, 200))))

AI_ML_ADV = lesson(
    "aiml-serving-latency-slo", "AI/ML", "advanced", "Is the model server meeting its SLO?",
    "Compute p95 latency and error rate from serving logs and judge them against the target.",
    "Averages hide the slow requests. A percentile says how bad it is for the unlucky ones.",
    "Judging a bus line by the worst waits, not the typical one.",
    "A model can be accurate and still fail its users by being slow or erroring.",
    ["latency | time to answer a request", "p95 | 95 percent of requests are at least this fast", "error rate | share of failed requests",
     "SLO | the agreed limit"],
    "flowchart LR\n  client --> lb[\"load balancer\"] --> srv[\"model server\"] --> gpu[\"GPU\"]\n  srv --> log[\"serving log\"] --> slo[\"SLO check\"]",
    ["serving log | per-request facts | only anecdotes", "percentile | shows the tail | the average looks fine while users wait",
     "error rate | shows failures | retries hide outages"],
    ["p95 high, mean fine | sort the latencies | look for queueing or cold starts", "Errors only under load | GPU memory | cap batch size or add replicas",
     "Every request slow after release | compare versions in the log | roll back"],
    "Page on SLO burn, not on a single slow request.",
    (see("look", "Read the log", "Look at the last requests.", ["tail -n 5 /var/log/model/serving.log"], how="Two requests are far slower than the rest."),
     task("p95", "Compute p95", "With 20 requests, p95 is the 19th smallest latency. Write p95=N to /root/slo.txt.",
          after(has_text("/root/slo.txt", r"^p95=620\b"), (r"(?:grep|awk|cut)\\b.*serving\\.log", "a command that extracts the figures from serving.log")),
          ["grep -o 'latency_ms=[0-9]*' /var/log/model/serving.log | cut -d= -f2 | sort -n | sed -n '19p'", "echo p95=620 > /root/slo.txt"],
          ["Extract the numbers, sort them, take line 19."]),
     task("errors", "Error rate", "Append errors=N (percent of requests with status 500) to /root/slo.txt.",
          after(has_text("/root/slo.txt", r"^p95=620\b", r"errors=5\b"), (r"grep\b.*status=500.*serving\.log", "a count of the status=500 lines")),
          ["grep -c 'status=500' /var/log/model/serving.log", "echo errors=5 >> /root/slo.txt"], ["One failed request out of twenty."]),
     task("verdict", "Give the verdict", "The SLO is p95 under 300 ms and errors under 1 percent. Append verdict=breached or verdict=met.",
          after(has_text("/root/slo.txt", r"verdict=breached"), (r"grep\b.*latency_ms.*serving\.log", "the latency extraction"),
                (r"grep\b.*status=500.*serving\.log", "the error count")), ["echo verdict=breached >> /root/slo.txt", "cat /root/slo.txt"],
          ["Compare both numbers with their limits."])),
    ("Why is the mean a poor latency target?",
     ["It is hard to compute", "A few very slow requests barely move it", "It is always zero", "It needs a GPU"], 1,
     "Users feel the tail."),
    setup=files({"/var/log/model/serving.log": _LOG}))


_CURRENT = "accuracy=0.912\nrecall=0.871\np95_ms=140\n"
_CANDIDATE = "accuracy=0.934\nrecall=0.802\np95_ms=135\n"


def _release_setup(env):
    files({"/srv/models/v1/metrics.txt": _CURRENT, "/srv/models/v1/model.bin": "weights-v1\n",
           "/srv/models/v2/metrics.txt": _CANDIDATE, "/srv/models/v2/model.bin": "weights-v2\n",
           "/srv/models/gate.txt": "recall must not fall more than 0.01\np95_ms must not rise\n",
           "/srv/models/active": "v1\n"})(env)


AI_ML_PROD = lesson(
    "aiml-release-gate", "AI/ML", "production", "Gate a model release and keep a way back",
    "Compare a candidate with the live model, record a checksum and a decision, and prove which version serves.",
    "A new model ships only if it passes written rules, and the old one stays ready in case it does not work out.",
    "A new recipe is tasted against the old one before it goes on the menu, and the old card is kept.",
    "Higher accuracy can hide lower recall on the cases that matter. A written gate stops that release.",
    ["gate | rules a candidate must pass", "checksum | fingerprint proving which file was tested", "rollback | return to the previous version",
     "registry | where versions and their metrics live"],
    "flowchart LR\n  cand[\"candidate v2\"] --> gate{\"gate\"}\n  live[\"live v1\"] --> gate\n  gate -- pass --> rel[\"release\"]\n  gate -- fail --> keep[\"keep v1\"]",
    ["metrics file | evidence per version | decisions by memory", "gate | protects users | a worse model ships", "checksum | ties evidence to a file | a different file is deployed"],
    ["Accuracy up, recall down | compare each metric | hold the release", "Cannot say which model served | checksums in the log | record them at release",
     "Rollback fails | old version deleted | keep the last good version"],
    "The decision and checksum go into the change record that the release pipeline reads.",
    (see("compare", "Compare the versions", "Read the gate and both metric files.",
         ["cat /srv/models/gate.txt", "cat /srv/models/v1/metrics.txt", "cat /srv/models/v2/metrics.txt"],
         how="Check each rule, not only accuracy."),
     task("sum", "Fingerprint the candidate", "Save the SHA-256 of the candidate model to /root/release.txt.",
          after(has_text("/root/release.txt", r"[0-9a-f]{64}\s+.*v2/model\.bin"), (r"sha256sum\b", "sha256sum")),
          ["sha256sum /srv/models/v2/model.bin > /root/release.txt", "cat /root/release.txt"], ["sha256sum FILE > FILE"]),
     task("decide", "Decide", "Append decision=release or decision=reject.",
          after(has_text("/root/release.txt", r"decision=reject"), (r"cat\b.*gate\.txt", "cat on gate.txt"),
                (r"cat\b.*v1/metrics", "cat on the v1 metrics"), (r"cat\b.*v2/metrics", "cat on the v2 metrics")),
          ["echo decision=reject >> /root/release.txt"], ["Recall fell from 0.871 to 0.802."]),
     task("live", "Confirm what serves", "Append serving=VERSION from /srv/models/active to /root/release.txt.",
          after(has_text("/root/release.txt", r"decision=reject", r"serving=v1\b"), (r"cat\b.*models/active", "cat /srv/models/active")),
          ["cat /srv/models/active", "echo serving=v1 >> /root/release.txt"], ["Read the file, do not assume."])),
    ("The candidate is more accurate but misses more real cases. Release?",
     ["Yes, accuracy wins", "No, it fails the written recall rule", "Yes, quietly", "Only on weekends"], 1,
     "The gate exists for exactly this."),
    setup=_release_setup)


LESSONS = (NVIDIA_PROD, AMD_ADV, AMD_PROD, AI_INT, AI_ADV, AI_PROD, AI_ML_INT, AI_ML_ADV, AI_ML_PROD)
