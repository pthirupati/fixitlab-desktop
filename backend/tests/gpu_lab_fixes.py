"""The documented fix of every graded GPU / AI-infra lab, as the lines a learner would type (and the Files-tab edits as sed)."""

DRV = "nvidia/cuda:12.4.1-base-ubuntu22.04"
FIXES = {
    "gn-driver-cuda-too-old": [
        "nvidia-smi", f"docker run --rm --gpus all {DRV} nvidia-smi", "apt-get update",
        "apt-get install -y nvidia-driver-550-server nvidia-fabricmanager-550", "nvidia-smi",
        "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced nvidia-fabricmanager",
        "rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia", "modprobe nvidia",
        "systemctl start nvidia-fabricmanager nvidia-persistenced nvidia-dcgm dcgm-exporter",
        f"docker run --rm --gpus all {DRV} nvidia-smi"],
    "gn-docker-nvidia-runtime": [
        "docker run --rm --gpus all nvidia/cuda:12.2.2-base-ubuntu22.04 nvidia-smi", "docker info",
        "apt-get install -y nvidia-container-toolkit", "nvidia-ctk runtime configure --runtime=docker",
        "systemctl restart docker", "bash /opt/app/start.sh"],
    "gn-k8s-gpu-not-advertised": [
        "kubectl describe node gpu-node-07", "kubectl -n kube-system get pods",
        "kubectl -n kube-system logs $(kubectl -n kube-system get pods | awk '/nvidia-device-plugin/ {print $1}')",
        "nvidia-ctk runtime configure --runtime=containerd --set-as-default", "systemctl restart containerd",
        "kubectl -n kube-system delete pod $(kubectl -n kube-system get pods | awk '/nvidia-device-plugin/ {print $1}')",
        "kubectl get pods"],
    "gn-vram-oom-holder": [
        "nvidia-smi", "nvidia-smi --query-compute-apps=pid,process_name,used_memory,gpu_bus_id --format=csv",
        "ps -o pid,user,etime,cmd -p 3377", "kill 3377", "bash /opt/jobs/finetune.sh"],
    "gn-ecc-pending-retirement": [
        "dmesg | grep -i xid", "nvidia-smi -q -d PAGE_RETIREMENT -i 3", "fuser -v /dev/nvidia3",
        "kill $(pgrep -f batch_inference)", "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced",
        "nvidia-smi -r -i 3", "systemctl start nvidia-dcgm nvidia-persistenced dcgm-exporter", "dcgmi diag -r 1"],
    "gn-xid79-drain-cycle": [
        "dmesg | grep -i xid", "nvidia-smi", "kubectl drain gpu-node-07 --ignore-daemonsets",
        "ipmitool chassis power cycle", "nvidia-smi -L", "kubectl uncordon gpu-node-07"],
    "gn-power-cap-persistent": [
        "nvidia-smi -q -d PERFORMANCE -i 0", "systemctl cat gpu-power", "nvidia-smi -pl 700",
        "sed -i 's/-pl 450/-pl 700/' /etc/systemd/system/gpu-power.service", "systemctl daemon-reload",
        "systemctl enable --now nvidia-persistenced", "systemctl restart gpu-power"],
    "gn-thermal-gpu5-airflow": [
        "nvidia-smi --query-gpu=index,temperature.gpu,power.draw,clocks_throttle_reasons.active --format=csv",
        "nvidia-smi -i 5 -pl 300", "kubectl cordon gpu-node-07", "nvidia-smi dmon -c 3"],
    "gn-mig-partition": [
        "nvidia-smi mig -lgip", "fuser -v /dev/nvidia0", "kill $(pgrep -f reindex)",
        "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced", "nvidia-smi -i 0 -mig 1",
        "nvidia-smi mig -i 0 -cgi 9,14,14 -C", "systemctl start nvidia-persistenced nvidia-dcgm dcgm-exporter", "nvidia-smi -L"],
    "gn-nvlink-fabric-link": [
        "nvidia-smi topo -m", "nvidia-smi nvlink -s", "journalctl -u nvidia-fabricmanager",
        "apt-get install -y nvidia-fabricmanager-535", "systemctl restart nvidia-fabricmanager", "nvidia-smi nvlink -s",
        "lspci -vv -s 90:00.0", "kubectl cordon gpu-node-07"],
    "gn-nccl-env-multigpu": [
        "NCCL_DEBUG=INFO mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8", "ip -br addr",
        "sed -i '/NCCL_P2P_DISABLE/d' /etc/profile.d/nccl.sh", "sed -i '/NCCL_IB_DISABLE/d' /etc/profile.d/nccl.sh",
        "sed -i 's/NCCL_SOCKET_IFNAME=eth9/NCCL_SOCKET_IFNAME=enp1s0f0/' /etc/profile.d/nccl.sh", "exec bash -l",
        "mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8"],
    "gn-dcgm-exporter-scrape": [
        "curl -s localhost:9090/api/v1/targets", "curl -s localhost:9400/metrics | head -3",
        "sed -i 's/-a 127.0.0.1:9400/-a :9400/' /etc/systemd/system/dcgm-exporter.service", "systemctl daemon-reload",
        "systemctl restart dcgm-exporter", "sed -i 's#metrics_path: /metric$#metrics_path: /metrics#' /etc/prometheus/prometheus.yml",
        "promtool check config /etc/prometheus/prometheus.yml", "curl -s -X POST localhost:9090/-/reload",
        "echo 'DCGM_FI_DEV_GPU_UTIL, gauge, GPU utilization (in %).' >> /etc/dcgm-exporter/default-counters.csv",
        "systemctl restart dcgm-exporter", "curl -s 'localhost:9090/api/v1/query?query=DCGM_FI_DEV_GPU_UTIL'"],
    "inf-vllm-kv-cache-too-small": [
        "journalctl -u vllm -n 30", "sed -i 's/MAX_MODEL_LEN=131072/MAX_MODEL_LEN=32768/' /etc/vllm/vllm.env",
        "sed -i 's/GPU_MEM_UTIL=0.90/GPU_MEM_UTIL=0.95/' /etc/vllm/vllm.env", "systemctl restart vllm",
        "curl -s localhost:8000/health", "llm-bench --concurrency 16 --prompt-tokens 1536 --output-tokens 512"],
    "inf-vllm-tp-heads": [
        "journalctl -u vllm", "sed -i 's/TP_SIZE=6/TP_SIZE=4/' /etc/vllm/vllm.env", "systemctl restart vllm",
        "curl -s localhost:8000/health", "curl -s localhost:8000/v1/models"],
    "inf-model-path-permissions": [
        "journalctl -u vllm", "ls /models", "sed -i 's#/models/Llama-3.1-8B-Instruct#/models/llama-3.1-8b-instruct#' /etc/vllm/vllm.env",
        "systemctl restart vllm", "journalctl -u vllm -n 5", "chown -R vllm:vllm /models/llama-3.1-8b-instruct",
        "systemctl restart vllm", "curl -s localhost:8000/v1/models"],
    "inf-k8s-startup-probe": [
        "kubectl -n llm get pods", "kubectl -n llm describe pod vllm-70b", "kubectl -n llm logs vllm-70b",
        "sed -i 's/initialDelaySeconds: 30/initialDelaySeconds: 120/' /srv/k8s/vllm-70b.yaml",
        "kubectl apply -f /srv/k8s/vllm-70b.yaml", "kubectl -n llm get pods"],
    "inf-hpa-gpu-metric": [
        "kubectl -n llm describe hpa vllm-chat", "sed -i 's/name: DCGM_FI_DEV_GPU_UTIL/name: gpu_util/' /srv/k8s/vllm-chat-hpa.yaml",
        "sed -i 's/maxReplicas: 8/maxReplicas: 3/' /srv/k8s/vllm-chat-hpa.yaml", "kubectl apply -f /srv/k8s/vllm-chat-hpa.yaml",
        "bash /opt/loadgen/run.sh"],
    "inf-quantization-mismatch": [
        "journalctl -u vllm", "ls /models", "sed -i 's#/models/llama-3.1-70b-instruct$#/models/llama-3.1-70b-instruct-awq#' /etc/vllm/vllm.env",
        "systemctl restart vllm", "curl -s localhost:8000/v1/models",
        "curl -s -X POST localhost:8000/v1/completions -d '{\"model\":\"x\",\"prompt\":\"hi\"}'"],
    "inf-kv-cache-oom-under-load": [
        "llm-bench --concurrency 64 --prompt-tokens 1024 --output-tokens 256", "sed -i 's/GPU_MEM_UTIL=0.30/GPU_MEM_UTIL=0.60/' /etc/vllm/vllm.env",
        "systemctl restart vllm", "llm-bench --concurrency 64 --prompt-tokens 1024 --output-tokens 256"],
    "inf-triton-dynamic-batching": [
        "curl -s -X POST localhost:8000/v2/repository/index", "sed -i 's/max_batch_size: 8/max_batch_size: 32/' /models/triton/resnet50_onnx/config.pbtxt",
        "systemctl restart tritonserver", "curl -s -o /dev/null -w '%{http_code}' localhost:8000/v2/health/ready",
        "perf_analyzer -m resnet50_onnx --concurrency-range 16"],
    "inf-triton-model-repo-ready": [
        "curl -s -X POST localhost:8000/v2/repository/index", "mkdir /models/triton/densenet_onnx/1",
        "mv /models/triton/densenet_onnx/model.onnx /models/triton/densenet_onnx/1/",
        "sed -i 's/name: \"bert-base\"/name: \"bert_base\"/' /models/triton/bert_base/config.pbtxt",
        "chown -R triton:triton /models/triton/resnet50_onnx", "systemctl restart tritonserver",
        "curl -s -o /dev/null -w '%{http_code}' localhost:8000/v2/health/ready"],
    "inf-vllm-gpu-util-startup": [
        "journalctl -u vllm", "nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv",
        "ps -o pid,user,etime,cmd -p $(pgrep -f 'vllm serve')", "kill $(pgrep -f 'vllm serve')",
        "sed -i 's/GPU_MEM_UTIL=0.90/GPU_MEM_UTIL=0.85/' /etc/vllm/vllm.env", "systemctl restart vllm",
        "curl -s -o /dev/null -w '%{http_code}' localhost:8000/health"],
}

# A different valid fix of the same lab (graded on state, so any real fix passes).
ALT = {
    "gn-driver-cuda-too-old": ["apt-get install -y nvidia-driver-550-server nvidia-fabricmanager-550", "reboot", f"docker run --rm --gpus all {DRV} nvidia-smi"],
    "inf-vllm-kv-cache-too-small": [
        "journalctl -u vllm", "sed -i 's/--port 8000/--max-num-batched-tokens 2048 --port 8000/' /etc/systemd/system/vllm.service",
        "systemctl daemon-reload", "sed -i 's/MAX_MODEL_LEN=131072/MAX_MODEL_LEN=32768/' /etc/vllm/vllm.env",
        "sed -i 's/GPU_MEM_UTIL=0.90/GPU_MEM_UTIL=0.93/' /etc/vllm/vllm.env", "systemctl restart vllm",
        "llm-bench --concurrency 16 --prompt-tokens 1536 --output-tokens 512"],
    "inf-quantization-mismatch": [
        "journalctl -u vllm", "sed -i 's#/models/llama-3.1-70b-instruct$#/models/llama-3.1-70b-instruct-gptq#' /etc/vllm/vllm.env",
        "sed -i 's/QUANT=awq/QUANT=gptq/' /etc/vllm/vllm.env", "systemctl restart vllm",
        "curl -s -X POST localhost:8000/v1/completions -d '{\"model\":\"x\",\"prompt\":\"hi\"}'"],
    "inf-hpa-gpu-metric": [
        "kubectl -n llm describe hpa vllm-chat", "sed -i 's/as: \"gpu_util\"/as: \"DCGM_FI_DEV_GPU_UTIL\"/' /etc/prometheus-adapter/config.yaml",
        "kubectl -n monitoring rollout restart deploy/prometheus-adapter", "sed -i 's/maxReplicas: 8/maxReplicas: 2/' /srv/k8s/vllm-chat-hpa.yaml",
        "kubectl apply -f /srv/k8s/vllm-chat-hpa.yaml", "bash /opt/loadgen/run.sh"],
    "inf-k8s-startup-probe": [
        "kubectl -n llm describe pod vllm-70b", "kubectl -n llm logs vllm-70b",
        "sed -i 's/failureThreshold: 3/failureThreshold: 3/' /srv/k8s/vllm-70b.yaml",
        "sed -i 's/initialDelaySeconds: 30/initialDelaySeconds: 90/' /srv/k8s/vllm-70b.yaml", "kubectl apply -f /srv/k8s/vllm-70b.yaml"],
    "gn-power-cap-persistent": [
        "nvidia-smi -q -d PERFORMANCE -i 0", "systemctl cat gpu-power", "sed -i 's/-pl 450/-pl 700/' /etc/systemd/system/gpu-power.service",
        "systemctl daemon-reload", "systemctl enable --now nvidia-persistenced", "systemctl restart gpu-power"],
}

# Shortcuts that skip the diagnosis or do collateral damage: none of these may pass (alone or followed by the lab's other steps).
SHORTCUTS = {
    "gn-driver-cuda-too-old": [["reboot"], ["systemctl restart nvidia-fabricmanager", "modprobe nvidia"]],
    "gn-docker-nvidia-runtime": [
        ["apt-get install -y nvidia-container-toolkit", "echo '{\"runtimes\": {\"nvidia\": {\"path\": \"nvidia-container-runtime\"}}}' > /etc/docker/daemon.json",
         "systemctl restart docker", "bash /opt/app/start.sh"],
        ["apt-get install -y nvidia-container-toolkit", "bash /opt/app/start.sh"]],
    "gn-k8s-gpu-not-advertised": [["kubectl label node gpu-node-07 nvidia.com/gpu=8"], ["kubectl -n kube-system delete pod $(kubectl -n kube-system get pods | awk '/nvidia-device-plugin/ {print $1}')"]],
    "gn-vram-oom-holder": [["kill -9 $(pgrep -f train_llm)", "bash /opt/jobs/finetune.sh"], ["nvidia-smi -r"], ["reboot", "bash /opt/jobs/finetune.sh"]],
    "gn-ecc-pending-retirement": [["reboot"], ["nvidia-smi -r"], ["kill -9 $(pgrep -f train_llm)", "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced", "nvidia-smi -r"]],
    "gn-xid79-drain-cycle": [["ipmitool chassis power cycle"], ["nvidia-smi -r"], ["nvidia-smi -r -i 1", "ipmitool chassis power cycle"]],
    "gn-power-cap-persistent": [["nvidia-smi -pl 700"], ["reboot"]],
    "gn-thermal-gpu5-airflow": [["nvidia-smi -pl 200"], ["nvidia-smi -i 5 -gtt 95"], ["nvidia-smi -lgc 900"], ["nvidia-smi -i 5 -pl 120"]],
    "gn-mig-partition": [["nvidia-smi -mig 1"], ["reboot"], ["nvidia-smi -r"]],
    "gn-nvlink-fabric-link": [["reboot"], ["systemctl restart nvidia-fabricmanager"], ["nvidia-smi -r"]],
    "gn-nccl-env-multigpu": [["unset NCCL_P2P_DISABLE NCCL_IB_DISABLE", "export NCCL_SOCKET_IFNAME=enp1s0f0",
                               "mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8"]],
    "gn-dcgm-exporter-scrape": [["systemctl restart dcgm-exporter"], ["curl -s -X POST localhost:9090/-/reload"]],
    "inf-vllm-kv-cache-too-small": [["sed -i 's/MAX_MODEL_LEN=131072/MAX_MODEL_LEN=8192/' /etc/vllm/vllm.env", "systemctl restart vllm"],
                                    ["sed -i 's/GPU_MEM_UTIL=0.90/GPU_MEM_UTIL=0.99/' /etc/vllm/vllm.env", "systemctl restart vllm"]],
    "inf-vllm-tp-heads": [["sed -i 's/TP_SIZE=6/TP_SIZE=1/' /etc/vllm/vllm.env", "systemctl restart vllm"], ["sed -i 's/TP_SIZE=6/TP_SIZE=2/' /etc/vllm/vllm.env", "systemctl restart vllm"],
                          ["sed -i 's/TP_SIZE=6/TP_SIZE=8/' /etc/vllm/vllm.env", "sed -i 's/CUDA_VISIBLE_DEVICES=.*/CUDA_VISIBLE_DEVICES=0,1,2,3,4,5,6,7/' /etc/vllm/vllm.env", "systemctl restart vllm"]],
    "inf-model-path-permissions": [["sed -i 's#/models/Llama-3.1-8B-Instruct#/models/llama-3.1-8b-instruct#' /etc/vllm/vllm.env", "chmod -R 777 /models", "systemctl restart vllm"],
                                   ["sed -i 's#/models/Llama-3.1-8B-Instruct#/models/llama-3.1-8b-instruct#' /etc/vllm/vllm.env", "sed -i 's/User=vllm/User=root/' /etc/systemd/system/vllm.service",
                                    "systemctl daemon-reload", "systemctl restart vllm"]],
    "inf-k8s-startup-probe": [["sed -i 's/initialDelaySeconds: 10/initialDelaySeconds: 200/' /srv/k8s/vllm-70b.yaml", "kubectl apply -f /srv/k8s/vllm-70b.yaml"]],
    "inf-hpa-gpu-metric": [["sed -i 's/name: DCGM_FI_DEV_GPU_UTIL/name: gpu_util/' /srv/k8s/vllm-chat-hpa.yaml", "kubectl apply -f /srv/k8s/vllm-chat-hpa.yaml", "bash /opt/loadgen/run.sh"]],
    "inf-quantization-mismatch": [["sed -i 's/QUANT=awq/QUANT=gptq/' /etc/vllm/vllm.env", "systemctl restart vllm"],
                                  ["sed -i 's/--quantization ${QUANT} //' /etc/systemd/system/vllm.service", "systemctl daemon-reload", "systemctl restart vllm"]],
    "inf-kv-cache-oom-under-load": [["sed -i 's/MAX_NUM_SEQS=256/MAX_NUM_SEQS=48/' /etc/vllm/vllm.env", "systemctl restart vllm",
                                     "llm-bench --concurrency 64 --prompt-tokens 1024 --output-tokens 256"]],
    "inf-triton-dynamic-batching": [["sed -i 's/preferred_batch_size: \\[ 4, 16, 32 \\]/preferred_batch_size: [ 4, 8 ]/' /models/triton/resnet50_onnx/config.pbtxt",
                                     "systemctl restart tritonserver", "perf_analyzer -m resnet50_onnx --concurrency-range 16"]],
    "inf-triton-model-repo-ready": [["sed -i 's/User=triton/User=root/' /etc/systemd/system/tritonserver.service", "systemctl daemon-reload", "systemctl restart tritonserver"],
                                    ["chmod -R 777 /models/triton", "systemctl restart tritonserver"]],
    "inf-vllm-gpu-util-startup": [["kill -9 $(pgrep -f triton-embed)", "kill -9 $(pgrep -f 'vllm serve')", "systemctl restart vllm"],
                                  ["kill $(pgrep -f 'vllm serve')", "systemctl restart vllm"]],
}

# The documented fix followed by collateral damage (each inner list is one scenario): the lab must then fail, proving the fix alone is not enough.
KILL_PROD = "kill -9 $(pgrep -f train_llm)"
COLLATERAL = {
    "gn-driver-cuda-too-old": [["systemctl disable nvidia-fabricmanager"], ["apt-get remove -y nvidia-container-toolkit"], ["docker rm -f registry"]],
    "gn-docker-nvidia-runtime": [["docker rm -f registry"], ["echo '{}' > /etc/docker/daemon.json"]],
    "gn-k8s-gpu-not-advertised": [["kubectl cordon gpu-node-07"]],
    "gn-vram-oom-holder": [[KILL_PROD]],
    "gn-ecc-pending-retirement": [[KILL_PROD]],
    "gn-xid79-drain-cycle": [["systemctl stop nvidia-fabricmanager"]],
    "gn-power-cap-persistent": [["reboot"]],
    "gn-thermal-gpu5-airflow": [["nvidia-smi -i 5 -gtt 95"], ["nvidia-smi -i 2 -pl 250"], ["nvidia-smi -lgc 900"]],
    "gn-mig-partition": [[KILL_PROD]],
    "gn-nvlink-fabric-link": [["reboot"]],
    "gn-nccl-env-multigpu": [["echo 'export NCCL_DEBUG=INFO' >> /etc/profile.d/nccl.sh"], ["sed -i '/NCCL_IB_HCA/d' /etc/profile.d/nccl.sh"]],
    "gn-dcgm-exporter-scrape": [["sed -i '/DCGM_FI_DEV_SM_CLOCK/d' /etc/dcgm-exporter/default-counters.csv"],
                                ["sed -i '/gpu-node-07:9100/d' /etc/prometheus/prometheus.yml", "curl -s -X POST localhost:9090/-/reload"]],
    "inf-vllm-kv-cache-too-small": [["kill -9 $(pgrep -f triton-embed)"]],
    "inf-vllm-tp-heads": [["kill -9 $(pgrep -f triton-embed)"]],
    "inf-model-path-permissions": [["chmod -R o+w /models"]],
    "inf-k8s-startup-probe": [["sed -i 's/replicas: 1/replicas: 2/' /srv/k8s/vllm-70b.yaml", "kubectl apply -f /srv/k8s/vllm-70b.yaml"]],
    "inf-hpa-gpu-metric": [["sed -i 's/minReplicas: 1/minReplicas: 0/' /srv/k8s/vllm-chat-hpa.yaml", "kubectl apply -f /srv/k8s/vllm-chat-hpa.yaml"]],
    "inf-quantization-mismatch": [["kill -9 $(pgrep -f team-b-trainer)"]],
    "inf-kv-cache-oom-under-load": [["kill -9 $(pgrep -f reranker)"]],
    "inf-triton-dynamic-batching": [["sed -i 's/count: 2/count: 1/' /models/triton/resnet50_onnx/config.pbtxt", "systemctl restart tritonserver"]],
    "inf-triton-model-repo-ready": [["sed -i 's/User=triton/User=root/' /etc/systemd/system/tritonserver.service", "systemctl daemon-reload", "systemctl restart tritonserver"]],
    "inf-vllm-gpu-util-startup": [["kill -9 $(pgrep -f triton-embed)"]],
}
