"""AI infrastructure, NVIDIA GPU and AMD GPU: the levels that had fewer than three lessons.

GPU lessons run on the modelled GPU node: there is no hardware behind them and every figure is simulated."""
from __future__ import annotations

from ._kit import write
from .rest_dev_data import _lines
from .rest_dev_kit import edit, finding, has, lab, sh
from .track_kit import after

_AI, _NV, _AMD = "AI infrastructure", "NVIDIA GPU", "AMD GPU"


def _nvidia(env):
    from .tracks_gpu_ai import _nvidia_setup

    _nvidia_setup(env)


def _amd(env):
    from .tracks_gpu_ai import _amd_setup

    _amd_setup(env)


def _node(vendor_setup):
    return {"setup": vendor_setup, "sim_type": "gpu", "hostname": "gpu-node-07", "cwd": "/root"}


def _saved(path, *patterns, need, why):
    """Output saved to `path` by the command named in `need`: typing the text in is not enough."""
    return after(has(path, *patterns, why=why), need)


def _cards(test, why):
    """`test(card)` holds for every Instinct card on the node."""
    def check(env):
        from apps.vmware_sim.gpu_fleet.amd import host

        return all(test(card) for card in host.managed(env.state)["gpus"]), why
    return check


def _card(idx, test, why):
    def check(env):
        from apps.vmware_sim.gpu_fleet.amd import host

        return test(host.managed(env.state)["gpus"][idx]), why
    return check


LESSONS = (
    lab(_NV, "beginner", "nvidia-identify-gpus-and-driver", "What exactly is in this server?", "List the GPUs, their names and the driver version.",
        ("nvidia-smi can list every card with a unique ID and report the driver that runs them.",
         "Reading the serial plates before ordering spare parts.",
         "Support cases, driver choices and capacity plans all start from these facts."),
        "UUID=unique ID of a GPU; driver=software that runs the card; index=position number; topology=how cards are connected",
        "nvidia-smi > list > query > record",
        ["-L | one line per GPU | unknown count", "--query-gpu | chosen fields | screen scraping", "topo -m | the links | poor job placement"],
        ["Fewer GPUs than expected | a card dropped off the bus | check dmesg", "Index changed after reboot | order is not fixed | use the UUID", "Command fails | driver not loaded | check lsmod"],
        "Record UUIDs in the inventory; indexes can change.",
        [sh("list", "List the cards", "One line per GPU with its UUID.", "nvidia-smi -L", "Count the lines."),
         edit("save", "Save the driver report", "Write index, name and driver_version as CSV to /root/gpus.csv.",
              _saved("/root/gpus.csv", r"driver_version", r"^7,", need=(r"nvidia-smi\s+--query-gpu", "the nvidia-smi query"), why="/root/gpus.csv needs the query output for all GPUs."),
              "nvidia-smi --query-gpu=index,name,driver_version --format=csv > /root/gpus.csv", "--query-gpu with --format=csv, redirected."),
         sh("topo", "See how they are linked", "Print the topology matrix.", "nvidia-smi topo -m", "NV entries are NVLink paths.")],
        ("Which identifier stays with a card across reboots?", "The UUID", ["The index", "The fan speed", "The process ID"], "Indexes follow discovery order."),
        **_node(_nvidia)),

    lab(_AMD, "beginner", "amd-find-the-cards", "Which accelerators does this host have?", "List Instinct cards and read their memory size.",
        ("amd-smi lists the cards and their fixed properties.",
         "Reading the label before using the tool.",
         "You cannot size a model without knowing the card and its memory."),
        "amd-smi=AMD's management tool; BDF=PCI address; HBM=memory stacked on the GPU; static=facts that do not change under load",
        "amd-smi list > static > record",
        ["list | cards and addresses | unknown count", "static | product facts | wrong sizing", "BDF | locates a card | replacing the wrong one"],
        ["A card missing | not on the bus | check dmesg", "Tool not found | not an AMD host | use nvidia-smi", "Driver error | amdgpu not loaded | check dkms status"],
        "Keep the BDF with each asset record.",
        [sh("list", "List the cards", "Show each card and its PCI address.", "amd-smi list", "Eight cards."),
         edit("vram", "Record the memory", "Save the VRAM facts to /root/vram.txt.",
              _saved("/root/vram.txt", r"SIZE: \d+ GB", need=(r"amd-smi\s+static", "amd-smi static -v"), why="Save amd-smi static -v output to /root/vram.txt."),
              "amd-smi static -v > /root/vram.txt", "static -v, redirected."),
         sh("name", "Read the product name", "Ask rocm-smi.", "rocm-smi --showproductname", "The card series.")],
        ("What is HBM?", "Memory stacked on the accelerator", ["A network", "A driver", "A fan"], "It sets how large a model fits."),
        **_node(_amd)),

    lab(_AMD, "beginner", "amd-check-the-software-stack", "Is the ROCm stack installed?", "Confirm the module, the release and the health readings.",
        ("The kernel module drives the card and ROCm sits on top. Check both.",
         "Engine first, then the dashboard.",
         "A missing layer looks like broken hardware."),
        "ROCm=AMD's compute software; amdgpu=the kernel driver; DKMS=rebuilds modules for each kernel; release=version of the stack",
        "kernel > amdgpu module > ROCm > application",
        ["DKMS | module per kernel | no GPU after update", "driver version | must match support list | odd errors", "temperature | early warning | throttling"],
        ["No cards after reboot | module not built | dkms status", "Application cannot see GPU | user groups | render and video", "Version mismatch | partial upgrade | check the support matrix"],
        "Record the versions before any upgrade.",
        [sh("dkms", "Check the module", "Is amdgpu built for this kernel?", "dkms status", "installed for the running kernel."),
         edit("version", "Record the driver", "Save the driver version to /root/driver.txt.",
              _saved("/root/driver.txt", r"ROCm \d+\.\d+ release", need=(r"rocm-smi\s+--showdriverversion", "rocm-smi --showdriverversion"), why="Save the rocm-smi driver version output."),
              "rocm-smi --showdriverversion > /root/driver.txt", "--showdriverversion, redirected."),
         sh("temp", "Read temperatures", "Check the cards are cool.", "rocm-smi --showtemp", "All near idle.")],
        ("What does DKMS do?", "Rebuilds kernel modules for new kernels", ["Manages users", "Cools the GPU", "Schedules jobs"], "Without it an update can leave no driver."),
        **_node(_amd)),

    lab(_AMD, "intermediate", "amd-check-xgmi-links", "Are the eight cards connected?", "Read the topology and link state.",
        ("Instinct cards talk to each other over XGMI. A broken link slows multi-GPU jobs.",
         "Roads between buildings in a campus.",
         "Training speed depends on these links."),
        "XGMI=AMD's GPU to GPU link; topology=which connects to which; collective=data exchange by all GPUs; hive=the linked set",
        "GPU0 > XGMI > GPU1 > collective",
        ["topology | expected paths | assumptions", "link status | current health | slow training", "record | a baseline | nothing to compare"],
        ["Slow collectives | one link down | check xgmi status", "Uneven speed | jobs span a bad link | place around it", "After service | cable or seating | compare with baseline"],
        "Save a healthy baseline on the day the node is commissioned.",
        [sh("topo", "Read the matrix", "Show link types.", "amd-smi topology", "XGMI between every pair."),
         sh("links", "Check the links", "Show each card's link state.", "amd-smi xgmi", "All links up."),
         edit("baseline", "Save the baseline", "Write the link state to /root/xgmi.txt.",
              _saved("/root/xgmi.txt", r"GPU7 .*all links UP", need=(r"amd-smi\s+xgmi", "amd-smi xgmi"), why="Save amd-smi xgmi output to /root/xgmi.txt."),
              "amd-smi xgmi > /root/xgmi.txt", "Redirect the same command.")],
        ("What uses XGMI?", "GPU to GPU transfers", ["Disk access", "Management traffic", "User logins"], "It carries the collectives."),
        **_node(_amd)),

    lab(_AMD, "advanced", "amd-performance-level", "A benchmark needs steady clocks", "Set the performance level for one card and return it.",
        ("The performance level decides how clocks behave. Change it for a test, then put it back.",
         "Holding a car at a steady speed for a fuel test.",
         "Varying clocks make benchmarks hard to compare."),
        "performance level=clock policy; AUTO=driver decides; HIGH=hold high clocks; baseline=normal behaviour",
        "read AUTO > set HIGH > test > reset AUTO",
        ["level | clock policy | noisy results", "one card | limits impact | whole node changed", "restore | back to normal | power wasted"],
        ["Results vary run to run | clocks scaling | fix the level for the test", "Power stays high | level not restored | set AUTO", "Setting refused | wrong value | AUTO, LOW or HIGH"],
        "Note the level next to every benchmark figure.",
        [sh("before", "Read the current level", "Show all cards.", "amd-smi metric -l", "AUTO."),
         edit("high", "Raise GPU 0", "Set its performance level to HIGH.", _card(0, lambda c: c["perf"] == "high", "GPU 0 is not at HIGH."),
              "amd-smi set --perf-level HIGH --gpu 0", "amd-smi set --perf-level."),
         edit("back", "Put it back", "Return GPU 0 to AUTO.", after(_card(0, lambda c: c["perf"] == "auto", "GPU 0 is not back to AUTO."), (r"amd-smi\s+set\b.*HIGH", "the change to HIGH")),
              "amd-smi set --perf-level AUTO --gpu 0", "Same flag, AUTO.")],
        ("Why reset the level after a test?", "To restore normal power and behaviour", ["The card breaks", "amd-smi stops", "It saves memory"], "Temporary changes stay temporary."),
        **_node(_amd)),

    lab(_AMD, "production", "amd-rack-power-cap", "The rack is over its power budget", "Cap all cards, verify and record the change.",
        ("A power cap limits what each card may draw. Apply it evenly and prove it.",
         "A speed limit on every lane.",
         "Exceeding a rack budget trips breakers and takes down neighbours."),
        "power cap=upper limit in watts; rack budget=power one rack may use; change record=what was done; throttle=slowing to stay within limits",
        "read cap > set 600 W on all > verify > record",
        ["cap | bounds draw | tripped breaker", "all cards | even performance | one slow straggler", "record | explains slower jobs | mystery slowdown"],
        ["Jobs slower after change | expected with a cap | tell owners", "Cap gone after reboot | runtime setting | apply at boot", "Value refused | above the maximum | stay within the rating"],
        "Agree the figure with the facilities team, not by guesswork.",
        [sh("before", "Read the current caps", "Show power for all cards.", "amd-smi metric -p", "750 W each."),
         edit("cap", "Cap every card", "Set 600 W on all GPUs.", _cards(lambda c: c["power_cap"] == 600, "Not every card is capped at 600 W."),
              "amd-smi set --power-cap 600 --gpu all", "--gpu all selects every card."),
         edit("record", "Record the proof", "Save the new power readings to /root/power.txt.",
              _saved("/root/power.txt", r"POWER_CAP: 600 W", need=(r"amd-smi\s+metric\s+-p", "amd-smi metric -p"), why="Save amd-smi metric -p after the change."),
              "amd-smi metric -p > /root/power.txt", "Redirect the reading.")],
        ("Why cap all cards equally?", "A slower card holds back the whole job", ["It is required by amd-smi", "It saves disk", "It raises clocks"], "Collectives run at the pace of the slowest."),
        **_node(_amd)),

    lab(_AI, "beginner", "ai-infra-model-memory", "Will the model fit on the card?", "Estimate memory from parameters and precision.",
        ("Weights need parameters times bytes per parameter, plus room to work.",
         "Checking the sofa fits through the door before buying.",
         "An oversized model fails to load or falls back to slow paths."),
        "parameter=a learned number; FP16=2 bytes each; INT8=1 byte each; headroom=memory kept free for serving",
        "parameters x bytes > plus headroom > compare with card",
        ["precision | sets the size | wrong estimate", "headroom | activations and cache | out of memory", "card memory | the limit | a failed load"],
        ["Out of memory at load | weights too large | quantise or shard", "Fails under traffic | no headroom | lower batch size", "Quality drop | aggressive quantising | measure it"],
        "Leave headroom for the key value cache of long conversations.",
        [sh("read", "Read the sizes", "Look at the model and the card.", ["cat model.txt", "cat card.txt"], "70 billion parameters, 80 GB card."),
         edit("size", "Weights at FP16", "Billions of parameters times 2 bytes gives GB. Write it to fp16.txt.",
              finding("fp16.txt", r"\A\s*140\s*\Z", need=(r"cat\s+model\.txt", "cat model.txt"), why="70 billion times 2 bytes."), "echo '140' > fp16.txt", "In gigabytes."),
         edit("pick", "Choose a precision", "Set precision: int8 in serving.yaml.",
              has("serving.yaml", r"^precision: int8$", why="Only the 70 GB INT8 weights fit on one 80 GB card."), "sed -i 's/^precision: fp16$/precision: int8/' serving.yaml", "70 GB fits, 140 does not."),
         sh("review", "Review", "Read the setting.", "grep precision serving.yaml", "int8.")],
        ("How many bytes per parameter in FP16?", "2", ["1", "4", "16"], "16 bits."),
        files={"model.txt": "parameters_billion: 70\n", "card.txt": "memory_gb: 80\n", "serving.yaml": "precision: fp16\n"}),

    lab(_AI, "beginner", "ai-infra-read-the-job-queue", "Why is my job waiting?", "Read a scheduler queue.",
        ("The scheduler starts a job when enough GPUs are free.",
         "Waiting for a table for eight.",
         "The first support question on a shared cluster."),
        "scheduler=assigns jobs to nodes; pending=waiting; request=GPUs asked for; capacity=GPUs that exist",
        "queue > running uses GPUs > free > pending waits",
        ["request | what a job needs | guessing", "free count | what is left | false hope", "reason | why it waits | repeated resubmits"],
        ["Job pending for ever | asks more than exists | reduce the request", "Pending while GPUs idle | held by a reservation | ask the admin", "Small jobs overtake | backfill | expected"],
        "Ask for what you use; oversized requests wait longer.",
        [sh("read", "Read the queue", "What is running?", "cat queue.csv", "Two running jobs and one pending."),
         sh("used", "Add up the GPUs in use", "Sum the running jobs.", "awk -F, '$3==\"running\" {n+=$2} END {print n}' queue.csv", "6 of 8."),
         edit("free", "Record the free count", "Write it to free.txt.", finding("free.txt", r"\A\s*2\s*\Z", need=(r"awk\s", "the awk sum"), why="8 GPUs minus those in use."), "echo '2' > free.txt", "The node has 8."),
         edit("request", "Make the job fit", "Change train-c to request 2 GPUs.", has("job.yaml", r"^gpus: 2$", why="Request 2 GPUs."), "sed -i 's/^gpus: 4$/gpus: 2/' job.yaml", "Edit job.yaml.")],
        ("A job asks for 4 GPUs and 2 are free. It...", "Waits", ["Runs on 2", "Fails at once", "Takes them from others"], "Requests are all or nothing by default."),
        files={"queue.csv": _lines("job,gpus,state", "train-a,4,running", "eval-b,2,running", "train-c,4,pending"), "job.yaml": "name: train-c\ngpus: 4\n"}),

    lab(_AI, "intermediate", "ai-infra-checkpoint-interval", "Twelve hours of training lost", "Save checkpoints often enough and somewhere durable.",
        ("A checkpoint is a saved state to resume from. The interval sets how much work you can lose.",
         "Saving a document as you write.",
         "Long jobs on many GPUs will see a failure."),
        "checkpoint=saved training state; durable storage=survives the node; resume=continue from a checkpoint; retention=how many are kept",
        "train > checkpoint every 30 min > shared storage > resume",
        ["interval | bounds lost work | hours lost", "shared path | survives the node | lost with the disk", "resume | uses it | restart from zero"],
        ["Restarts from zero | resume not enabled | turn it on", "Checkpoints vanished | local scratch | use shared storage", "Disk full | all kept | keep the last few"],
        "Test a resume before you need one.",
        [sh("read", "Read the settings", "Where and how often?", "cat train.yaml", "Every 12 hours, on local scratch."),
         edit("often", "Shorten the interval", "Set checkpoint_minutes: 30.", has("train.yaml", r"^checkpoint_minutes: 30$", why="Set 30 minutes."),
              "sed -i 's/^checkpoint_minutes: 720$/checkpoint_minutes: 30/' train.yaml", "Minutes."),
         edit("durable", "Move it off the node", "Set checkpoint_dir: /shared/ckpt.", has("train.yaml", r"^checkpoint_dir: /shared/ckpt$", why="Use shared storage."),
              "sed -i 's|^checkpoint_dir: .*|checkpoint_dir: /shared/ckpt|' train.yaml", "Use | as the sed delimiter."),
         edit("keep", "Resume and tidy", "Add resume: true and keep_last: 3.", has("train.yaml", r"^resume: true$", r"^keep_last: 3$", why="Add both."),
              ["echo 'resume: true' >> train.yaml", "echo 'keep_last: 3' >> train.yaml"], "Two lines.")],
        ("What does the checkpoint interval bound?", "The work lost in a failure", ["GPU memory", "Accuracy", "Network speed"], "Shorter means less to redo."),
        files={"train.yaml": "checkpoint_minutes: 720\ncheckpoint_dir: /tmp/ckpt\n"}),

    lab(_AI, "advanced", "ai-infra-data-loader-bottleneck", "Expensive GPUs waiting for data", "Find a starved training job.",
        ("If the GPU waits for the next batch, the bottleneck is the input pipeline.",
         "A fast chef waiting for ingredients.",
         "Idle accelerators are the most expensive kind of waste."),
        "data loader=prepares batches; worker=process loading in parallel; utilisation=share of time busy; step time=duration of one batch",
        "storage > loader workers > batch > GPU",
        ["step breakdown | where time goes | guessing", "workers | parallel loading | starved GPU", "prefetch | batches ready early | stalls"],
        ["Low utilisation | waiting on data | add workers", "Adding GPUs does not help | input bound | fix loading first", "CPU pegged | too many workers | find the balance"],
        "Measure after each change; more workers is not always faster.",
        [sh("read", "Read the step log", "Where does the time go?", "cat steps.log", "Mostly waiting for data."),
         sh("wait", "Total the waiting", "Sum data_ms and gpu_ms.", "awk '{d+=$2; g+=$4} END {print d, g}' steps.log", "Waiting is far larger."),
         edit("cause", "Name the bottleneck", "Write input or gpu to cause.txt.", finding("cause.txt", r"\A\s*input\s*\Z", need=(r"awk\s", "the awk totals"), why="Compare the two totals."), "echo 'input' > cause.txt", "Which total is bigger?"),
         edit("tune", "Load in parallel", "Set num_workers: 8 and prefetch: 4.", has("loader.yaml", r"^num_workers: 8$", r"^prefetch: 4$", why="Set both."),
              ["sed -i 's/^num_workers: 0$/num_workers: 8/' loader.yaml", "echo 'prefetch: 4' >> loader.yaml"], "Workers and prefetch.")],
        ("GPU utilisation is 20 percent during training. Check first...", "The data pipeline", ["The fan", "The hostname", "The licence"], "It is usually waiting."),
        files={"steps.log": _lines("data_ms 420 gpu_ms 110", "data_ms 390 gpu_ms 108", "data_ms 450 gpu_ms 112"), "loader.yaml": "num_workers: 0\n"}),

    lab(_AI, "advanced", "ai-infra-fair-share-quotas", "One team takes the whole cluster", "Set quotas that add up to capacity.",
        ("Give each team a guaranteed share and allow borrowing within limits.",
         "Reserved parking with overflow.",
         "Without quotas the fastest submitter wins."),
        "quota=guaranteed GPUs; borrow=use idle capacity of others; preemption=stop a borrower when the owner returns; fair share=balanced access",
        "cluster 32 > team quotas > borrow > reclaim",
        ["quota | a guarantee | starvation", "borrow limit | uses idle GPUs | one team takes all", "preemption | returns capacity | owners still wait"],
        ["Team waits despite quota | no preemption | enable it", "Idle GPUs with a queue | no borrowing | allow it", "Quotas exceed capacity | over promised | make them add up"],
        "Review quotas with real usage figures.",
        [sh("read", "Read the quotas", "Do they add up to 32?", "cat quotas.csv", "Research has 32 and the others are promised more on top."),
         sh("sum", "Add them up", "Total the guaranteed GPUs.", "awk -F, 'NR>1 {n+=$2} END {print n}' quotas.csv", "56, on 32 GPUs."),
         edit("fix", "Make them fit", "Set research to 8 and leave the others.",
              finding("quotas.csv", r"^research,8$", r"^serving,16$", r"^platform,8$", need=(r"awk\s", "the awk total"), why="8 + 16 + 8 = 32."),
              "sed -i 's/^research,32$/research,8/' quotas.csv", "One row."),
         edit("borrow", "Allow borrowing safely", "Add borrowing: true and preemption: true to policy.yaml.", has("policy.yaml", r"^borrowing: true$", r"^preemption: true$", why="Add both."),
              ["echo 'borrowing: true' >> policy.yaml", "echo 'preemption: true' >> policy.yaml"], "Two lines.")],
        ("Why pair borrowing with preemption?", "So owners get their GPUs back", ["To save power", "To shorten logs", "It is optional"], "Otherwise a guarantee is empty."),
        files={"quotas.csv": _lines("team,gpus", "research,32", "serving,16", "platform,8"), "policy.yaml": "cluster_gpus: 32\n"}),

    lab(_AI, "production", "ai-infra-gpu-chargeback", "Who is paying for idle GPUs?", "Report allocated against used hours.",
        ("Compare the hours a team held GPUs with the hours they were busy.",
         "Paying for hotel rooms left empty.",
         "The bill is for allocation, not use."),
        "allocated hours=GPUs held times time; used hours=time busy; utilisation=used divided by allocated; chargeback=billing teams",
        "usage export > per team ratio > lowest > action",
        ["allocated | what costs money | hidden waste", "used | the value | arguments by feeling", "action | changes behaviour | report ignored"],
        ["Low ratio | idle notebooks | time them out", "Ratio near zero | forgotten job | contact owner", "Disputed numbers | unclear method | publish it"],
        "Start by showing teams their own numbers.",
        [sh("read", "Read the export", "Look at the columns.", "cat usage.csv", "team, allocated, used."),
         sh("ratio", "Utilisation per team", "Divide used by allocated.", "awk -F, 'NR>1 {print $1, $3/$2*100}' usage.csv", "One team is far below."),
         edit("low", "Name the team", "Write it to low.txt.", finding("low.txt", r"\A\s*research\s*\Z", need=(r"awk\s", "the ratio"), why="The smallest percentage."), "echo 'research' > low.txt", "The lowest ratio."),
         edit("policy", "Act", "Add idle_timeout_minutes: 60 to notebooks.yaml.", has("notebooks.yaml", r"^idle_timeout_minutes: 60$", why="Add the timeout."),
              "echo 'idle_timeout_minutes: 60' >> notebooks.yaml", "Idle sessions release GPUs.")],
        ("Which figure drives cost?", "Allocated hours", ["Used hours", "Job count", "Lines of code"], "A held GPU is unavailable to others."),
        files={"usage.csv": _lines("team,allocated,used", "serving,1000,720", "research,2000,300", "platform,500,350"), "notebooks.yaml": "image: base\n"}),

    lab(_AI, "production", "ai-infra-inference-autoscaling", "Traffic spike, queue growing", "Scale model replicas on the right signal.",
        ("Scale on how many requests are waiting, within a floor and a ceiling.",
         "Opening more tills when the queue grows.",
         "Model servers take minutes to start, so scale early and keep a minimum."),
        "replica=one copy of the server; queue depth=requests waiting; cold start=time to load a model; ceiling=maximum replicas",
        "queue depth > autoscaler > add replicas > within GPU quota",
        ["floor | survives spikes | long cold start", "signal | reflects demand | scales too late", "ceiling | protects the quota | runaway cost"],
        ["Latency spikes each morning | starting from one | raise the floor", "CPU based scaling never triggers | GPU bound | use queue depth", "Replicas Pending | ceiling above quota | lower it"],
        "Load test to find how many requests one replica can carry.",
        [sh("read", "Read the current policy", "What does it scale on?", "cat autoscale.yaml", "CPU, between 1 and 50."),
         edit("signal", "Scale on the queue", "Set metric: queue_depth and target: 10.", has("autoscale.yaml", r"^metric: queue_depth$", r"^target: 10$", why="Set both."),
              ["sed -i 's/^metric: cpu$/metric: queue_depth/' autoscale.yaml", "sed -i 's/^target: 80$/target: 10/' autoscale.yaml"], "Two edits."),
         edit("bounds", "Set the bounds", "Floor 3; ceiling 8, the GPU quota.", has("autoscale.yaml", r"^min_replicas: 3$", r"^max_replicas: 8$", why="Set min 3 and max 8."),
              ["sed -i 's/^min_replicas: 1$/min_replicas: 3/' autoscale.yaml", "sed -i 's/^max_replicas: 50$/max_replicas: 8/' autoscale.yaml"], "One GPU per replica."),
         sh("review", "Review", "Read the policy.", "cat autoscale.yaml", "Demand driven and bounded.")],
        ("Why not scale a model server on CPU?", "The GPU is the busy resource", ["CPU cannot be measured", "It costs more", "Kubernetes forbids it"], "Pick a signal that moves with demand."),
        files={"autoscale.yaml": "metric: cpu\ntarget: 80\nmin_replicas: 1\nmax_replicas: 50\n"}),
)

ANSWER_ONLY: tuple = tuple(
    (slug, step, [f"echo '{value}' > /opt/app/{name}"]) for slug, step, name, value in (
        ("ai-infra-model-memory", "size", "fp16.txt", "140"),
        ("ai-infra-read-the-job-queue", "free", "free.txt", "2"),
        ("ai-infra-data-loader-bottleneck", "cause", "cause.txt", "input"),
        ("ai-infra-gpu-chargeback", "low", "low.txt", "research"),
    ))
