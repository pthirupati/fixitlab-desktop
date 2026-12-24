"""What the simulated registries and repositories hold, so that a mistyped or invented name fails as it would for real."""
from __future__ import annotations

import re

from .lw_core import CmdOut

PIP = frozenset("""
ansible ansible-core ansible-lint boto3 botocore awscli requests urllib3 flask django fastapi uvicorn gunicorn numpy pandas scipy
scikit-learn matplotlib seaborn torch torchvision torchaudio tensorflow keras transformers datasets accelerate peft trl tokenizers
sentencepiece sentence-transformers diffusers deepspeed bitsandbytes vllm sglang openai anthropic tiktoken langchain langgraph
llama-index chromadb faiss-cpu qdrant-client pinecone-client pymilvus weaviate-client ragas mlflow wandb ray jupyter jupyterlab
notebook ipython pytest pytest-cov black flake8 ruff mypy pylint isort bandit semgrep pip-audit safety pip-tools pipenv poetry
virtualenv wheel setuptools pip build twine pyyaml jinja2 click rich typer pydantic sqlalchemy alembic psycopg psycopg2
psycopg2-binary pymysql mysqlclient redis celery kafka-python pika httpx aiohttp beautifulsoup4 lxml pillow opencv-python nltk
spacy gensim xgboost lightgbm catboost statsmodels plotly dash streamlit gradio airflow apache-airflow pyspark dbt-core
great-expectations prometheus-client opentelemetry-api opentelemetry-sdk opentelemetry-exporter-otlp
opentelemetry-instrumentation kubernetes docker paramiko fabric netmiko napalm nornir ncclient cryptography bcrypt passlib pyjwt
python-dotenv tqdm joblib dask polars pyarrow openpyxl xlsxwriter nvidia-ml-py pynvml onnx onnxruntime optuna evidently shap
checkov yamllint molecule hvac azure-identity azure-storage-blob google-cloud-storage python-openstackclient pyvmomi
""".split())

DOCKER_OFFICIAL = frozenset("""
alpine ubuntu debian centos rockylinux almalinux fedora busybox nginx httpd redis postgres mysql mariadb mongo node python
golang openjdk eclipse-temurin maven gradle ruby php rust dotnet tomcat jetty haproxy traefik caddy memcached rabbitmq kafka
zookeeper elasticsearch kibana logstash grafana prometheus registry hello-world wordpress nextcloud jenkins sonarqube vault
consul nats etcd influxdb telegraf couchdb cassandra neo4j solr adminer amazonlinux oraclelinux photon scratch bash curl
docker buildpack-deps
""".split())
DOCKER_VENDORS = frozenset("library bitnami nvidia grafana prom rancher kindest hashicorp ollama vllm pytorch tensorflow "
                           "curlimages nicolaka portainer minio otel jaegertracing istio envoyproxy apache confluentinc "
                           "gitea gitlab sonatype aquasec anchore linuxserver rocm huggingface ghcr".split())


PACKAGES = frozenset("""
acl amanda audit autofs bash bash-completion bc bind bind-utils bzip2 ca-certificates chrony cloud-init cockpit containerd
containerd.io coreutils cronie cron crypto-policies curl dbus device-mapper-multipath dhcp-server dnf-automatic dnf-plugins-core dnsmasq
dnsutils docker docker.io docker-ce docker-ce-cli dos2unix e2fsprogs ethtool expect fail2ban file findutils fio firewalld ftp
fwupd gawk gcc gcc-c++ gdb gdisk git glibc-devel gnupg2 grep grub2 gzip haproxy hdparm htop httpd httpd-tools ipmitool iproute
iproute2 iptables iptables-services iputils iputils-ping iscsi-initiator-utils iotop iperf3 java-11-openjdk java-17-openjdk
java-17-openjdk-devel jq kernel kernel-devel kernel-headers kexec-tools keepalived kmod krb5-workstation less libcap2-bin libc6-dev
libnss-myhostname libpam-modules libpam-modules-bin libwrap0 libyaml-devel lm_sensors lm-sensors lldpd logrotate login lshw lsof
lvm2 lynx mailx make man-db man-pages mariadb mariadb-server maven mdadm mlocate mtr mysql mysql-server nano net-snmp net-tools
netcat nc nmap nmap-ncat nfs-common nfs-utils nginx nodejs npm nvme-cli nvidia-driver nvidia-container-toolkit
nvidia-fabricmanager-535 nvidia-fabricmanager-550 nvidia-driver-550-server nvidia-dkms openldap openldap-clients openssh
openssh-client openssh-clients openssh-server openssl parted passwd patch pciutils perl php php-fpm pip podman policycoreutils
policycoreutils-python-utils postfix postgresql postgresql-contrib postgresql-server procps procps-ng psmisc python3 python3-devel
python3-pip python3-yaml quota redis redis-server rpm-build rsync rsyslog ruby samba samba-client screen sed selinux-policy
setools-console smartmontools sos sssd strace stress stress-ng sudo sysstat systemd tar tcpdump telnet tmux tomcat traceroute tree
tuned unzip usbutils util-linux vim vim-enhanced vsftpd wget which whois xfsdump xfsprogs yum-utils zip zsh apache2 apt-transport-https
build-essential software-properties-common libssl-dev openssl-devel python3-venv nginx-core mysql-client postgresql-client
kubectl kubelet kubeadm helm terraform ansible ansible-core awscli azure-cli google-cloud-sdk grafana prometheus node_exporter
certbot unbound squid chkconfig initscripts network-scripts NetworkManager bridge-utils ebtables nftables conntrack-tools
socat jq lsscsi sg3_utils multipath-tools open-iscsi targetcli edac-utils rasdaemon freeipmi OpenIPMI dmidecode numactl
""".split())


def unknown_packages(shell, names: list[str]) -> list[str]:
    from .rhel_os import PACKAGE_ALIASES, PACKAGE_CATALOG

    known = lambda n: (n in PACKAGES or n in PACKAGE_CATALOG or n in PACKAGE_ALIASES or n in shell.state.installed_packages)  # noqa: E731
    out = []
    for name in names:
        base = name.split("=")[0]
        if name.endswith((".rpm", ".deb")) or name.startswith(("@", "/")) or "*" in name:
            continue
        if not (known(base) or known(base.rsplit(".", 1)[0])):
            out.append(name)
    return out


def docker_image_exists(ref: str) -> bool:
    name, _, tag = ref.split("@")[0].rpartition(":")
    if not name or "/" in tag:
        name, tag = ref.split("@")[0], "latest"
    if tag != "latest" and not re.match(r"(v?\d|alpine|slim|stable|mainline|bookworm|bullseye|jammy|noble|jdk|jre|lts|current|management)", tag):
        return False
    parts = name.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost"):
        host = parts[0].split(":")[0]
        if host in ("docker.io", "registry-1.docker.io"):
            parts = parts[1:]
        else:
            return host.endswith((".test", ".local", "nvcr.io", "quay.io", "ghcr.io", "gcr.io", "registry.k8s.io")) or host in ("localhost", "nvcr.io", "quay.io", "ghcr.io")
    if len(parts) == 1:
        return parts[0] in DOCKER_OFFICIAL
    return parts[0] in DOCKER_VENDORS


def docker_pull_error(ref: str) -> CmdOut:
    repo = ref.split("@")[0].split(":")[0]
    return CmdOut(f"Unable to find image '{ref if ':' in ref else ref + ':latest'}' locally\n"
                  f"docker: Error response from daemon: pull access denied for {repo}, repository does not exist or may require "
                  "'docker login': denied: requested access to the resource is denied.\nSee 'docker run --help'.", 125)


def pip_command(shell, argv: list[str]):
    """pip/pip3 over the set of projects installed in this guest."""
    from .tech_cli import store

    installed = store(shell, "pip", lambda: {"pip": "23.2.1", "setuptools": "65.5.1", "requests": "2.31.0", "pyyaml": "6.0.1", "jinja2": "3.1.3"})
    args = [a for a in argv[1:]]
    sub = next((a for a in args if not a.startswith("-")), "")
    rest = args[args.index(sub) + 1:] if sub else []
    if "--version" in args or "-V" in args:
        return "pip 23.2.1 from /usr/lib/python3.11/site-packages/pip (python 3.11)"
    if not sub or sub == "help":
        return "Usage:\n  pip3 <command> [options]\n\nCommands: install, uninstall, list, freeze, show, check"
    if sub == "list":
        return "Package      Version\n------------ -------\n" + "\n".join(f"{n:<12} {v}" for n, v in sorted(installed.items()))
    if sub == "freeze":
        return "\n".join(f"{n}=={v}" for n, v in sorted(installed.items()) if n not in ("pip", "setuptools"))
    if sub == "check":
        return "No broken requirements found."
    if sub == "show":
        out = [f"Name: {n}\nVersion: {installed[n]}\nLocation: /usr/lib/python3.11/site-packages" for n in (r.lower() for r in rest) if n in installed]
        return "\n---\n".join(out) if out else CmdOut(f"WARNING: Package(s) not found: {', '.join(rest)}", 1)
    if sub == "uninstall":
        names = [r.lower() for r in rest if not r.startswith("-")]
        out = []
        for n in names:
            out.append(f"Successfully uninstalled {n}-{installed.pop(n)}" if n in installed else f"WARNING: Skipping {n} as it is not installed.")
        return "\n".join(out) or CmdOut("ERROR: You must give at least one requirement to uninstall", 1)
    if sub != "install":
        return CmdOut(f'ERROR: unknown command "{sub}"', 1)
    specs, i = [], 0
    while i < len(rest):
        a = rest[i]
        if a in ("-r", "--requirement"):
            text = shell.state.read_file(shell.state.resolve_path(rest[i + 1])) if i + 1 < len(rest) else None
            if text is None:
                return CmdOut(f"ERROR: Could not open requirements file: [Errno 2] No such file or directory: '{rest[i + 1] if i + 1 < len(rest) else ''}'", 1)
            specs += [ln.split("#")[0].strip() for ln in text.splitlines() if ln.split("#")[0].strip() and not ln.startswith("-")]
            i += 2
            continue
        if a in ("-i", "--index-url", "--extra-index-url", "-c", "--constraint", "-t", "--target"):
            i += 2
            continue
        if not a.startswith("-") and a not in (".",):
            specs.append(a)
        i += 1
    if not specs:
        return CmdOut('ERROR: You must give at least one requirement to install (see "pip help install")', 1)
    done = []
    for spec in specs:
        m = re.match(r"([A-Za-z0-9_.-]+)(\[[^\]]*\])?\s*(?:(==|>=|~=|<=|<|>|!=)\s*([\w.*]+))?", spec)
        name = m[1].lower().replace("_", "-") if m else spec
        if name not in PIP:
            return CmdOut(f"ERROR: Could not find a version that satisfies the requirement {spec} (from versions: none)\n"
                          f"ERROR: No matching distribution found for {spec}", 1)
        version = m[4] if m[3] == "==" else installed.get(name, "1.0.0")
        if installed.get(name) == version:
            done.append(f"Requirement already satisfied: {name}")
        else:
            installed[name] = version
            done.append(f"Successfully installed {name}-{version}")
    return "\n".join(done)
