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


# name -> the release installed when none is asked for (recent releases that still support Python 3.9)
PIP_VERSIONS = dict(row.split("=") for row in """
ansible=8.7.0 ansible-core=2.15.12 ansible-lint=6.22.2 boto3=1.34.131 botocore=1.34.131 awscli=1.33.13 requests=2.31.0 urllib3=2.2.2
flask=3.0.3 django=4.2.13 fastapi=0.111.0 uvicorn=0.30.1 gunicorn=22.0.0 numpy=1.26.4 pandas=2.2.2 scipy=1.13.1 scikit-learn=1.5.0
matplotlib=3.9.0 seaborn=0.13.2 torch=2.3.1 torchvision=0.18.1 torchaudio=2.3.1 tensorflow=2.16.1 keras=3.4.1 transformers=4.42.3
datasets=2.20.0 accelerate=0.31.0 peft=0.11.1 trl=0.9.4 tokenizers=0.19.1 sentencepiece=0.2.0 sentence-transformers=3.0.1
diffusers=0.29.1 deepspeed=0.14.4 bitsandbytes=0.43.1 vllm=0.5.0 sglang=0.1.20 openai=1.35.7 anthropic=0.30.0 tiktoken=0.7.0
langchain=0.2.6 langgraph=0.1.4 llama-index=0.10.51 chromadb=0.5.3 faiss-cpu=1.8.0 qdrant-client=1.10.1 pinecone-client=4.1.1
pymilvus=2.4.4 weaviate-client=4.6.5 ragas=0.1.10 mlflow=2.14.1 wandb=0.17.3 ray=2.31.0 jupyter=1.0.0 jupyterlab=4.2.3
notebook=7.2.1 ipython=8.18.1 pytest=8.2.2 pytest-cov=5.0.0 black=24.4.2 flake8=7.1.0 ruff=0.4.10 mypy=1.10.1 pylint=3.2.5
isort=5.13.2 bandit=1.7.9 semgrep=1.77.0 pip-audit=2.7.3 safety=3.2.3 pip-tools=7.4.1 pipenv=2024.0.1 poetry=1.8.3
virtualenv=20.26.3 wheel=0.43.0 setuptools=65.5.1 pip=23.2.1 build=1.2.1 twine=5.1.1 pyyaml=6.0.1 jinja2=3.1.4 click=8.1.7
rich=13.7.1 typer=0.12.3 pydantic=2.7.4 sqlalchemy=2.0.31 alembic=1.13.2 psycopg=3.2.1 psycopg2=2.9.9 psycopg2-binary=2.9.9
pymysql=1.1.1 mysqlclient=2.2.4 redis=5.0.6 celery=5.4.0 kafka-python=2.0.2 pika=1.3.2 httpx=0.27.0 aiohttp=3.9.5
beautifulsoup4=4.12.3 lxml=5.2.2 pillow=10.3.0 opencv-python=4.10.0.84 nltk=3.8.1 spacy=3.7.5 gensim=4.3.2 xgboost=2.1.0
lightgbm=4.4.0 catboost=1.2.5 statsmodels=0.14.2 plotly=5.22.0 dash=2.17.1 streamlit=1.36.0 gradio=4.37.2 airflow=2.9.2
apache-airflow=2.9.2 pyspark=3.5.1 dbt-core=1.8.3 great-expectations=0.18.18 prometheus-client=0.20.0 opentelemetry-api=1.25.0
opentelemetry-sdk=1.25.0 opentelemetry-exporter-otlp=1.25.0 opentelemetry-instrumentation=0.46b0 kubernetes=30.1.0 docker=7.1.0
paramiko=3.4.0 fabric=3.2.2 netmiko=4.3.0 napalm=5.0.0 nornir=3.4.1 ncclient=0.6.15 cryptography=42.0.8 bcrypt=4.1.3
passlib=1.7.4 pyjwt=2.8.0 python-dotenv=1.0.1 tqdm=4.66.4 joblib=1.4.2 dask=2024.6.2 polars=1.0.0 pyarrow=16.1.0 openpyxl=3.1.5
xlsxwriter=3.2.0 nvidia-ml-py=12.555.43 pynvml=11.5.0 onnx=1.16.1 onnxruntime=1.18.1 optuna=3.6.1 evidently=0.4.30 shap=0.46.0
checkov=3.2.150 yamllint=1.35.1 molecule=24.6.0 hvac=2.3.0 azure-identity=1.17.1 azure-storage-blob=12.20.0
google-cloud-storage=2.17.0 python-openstackclient=6.6.0 pyvmomi=8.0.2.0.1
""".split())
# projects that put a command on PATH
PIP_SCRIPTS = {"flask": "flask", "django": "django-admin", "uvicorn": "uvicorn", "gunicorn": "gunicorn", "ansible-core": "ansible",
               "ansible": "ansible-community", "ansible-lint": "ansible-lint", "awscli": "aws", "pytest": "pytest", "black": "black",
               "flake8": "flake8", "ruff": "ruff", "mypy": "mypy", "pylint": "pylint", "isort": "isort", "bandit": "bandit",
               "semgrep": "semgrep", "pip-audit": "pip-audit", "safety": "safety", "poetry": "poetry", "pipenv": "pipenv",
               "virtualenv": "virtualenv", "twine": "twine", "celery": "celery", "jupyterlab": "jupyter-lab", "ipython": "ipython",
               "mlflow": "mlflow", "wandb": "wandb", "ray": "ray", "streamlit": "streamlit", "checkov": "checkov",
               "yamllint": "yamllint", "molecule": "molecule", "apache-airflow": "airflow", "alembic": "alembic", "vllm": "vllm",
               "python-openstackclient": "openstack", "httpx": "httpx", "dbt-core": "dbt"}
SITE = "/usr/local/lib/python3.9/site-packages"


def _pip_place(state, name: str, version: str) -> None:
    """The files an installed project leaves: its metadata and, where it has one, its command."""
    parent = f"{SITE}/{name.replace('-', '_')}-{version}.dist-info"
    parts = parent.split("/")[1:]
    for depth in range(1, len(parts) + 1):
        here = "/" + "/".join(parts[:depth])
        if here not in state.vfs:
            state._mkdir(here)  # noqa: SLF001
    state.write_file(f"{parent}/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    command = PIP_SCRIPTS.get(name)
    if command:
        path = f"/usr/local/bin/{command}"
        state.write_file(path, f"#!/usr/bin/python3\n# console script of {name} {version}\n")
        state.vfs[path]["mode"] = "755"
        state.vfs[path]["pkg_bin"] = command
        state.installed_binaries[command] = path


def _pip_drop(state, name: str, version: str) -> None:
    parent = f"{SITE}/{name.replace('-', '_')}-{version}.dist-info"
    for path in [p for p in state.vfs if p == parent or p.startswith(parent + "/")]:
        del state.vfs[path]
    command = PIP_SCRIPTS.get(name)
    if command and state.installed_binaries.get(command) == f"/usr/local/bin/{command}":
        state.vfs.pop(f"/usr/local/bin/{command}", None)
        state.installed_binaries.pop(command)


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
        return "pip 23.2.1 from /usr/lib/python3.9/site-packages/pip (python 3.9)"
    if not sub or sub == "help":
        return "Usage:\n  pip3 <command> [options]\n\nCommands: install, uninstall, list, freeze, show, check"
    if sub == "list":
        return "Package      Version\n------------ -------\n" + "\n".join(f"{n:<12} {v}" for n, v in sorted(installed.items()))
    if sub == "freeze":
        return "\n".join(f"{n}=={v}" for n, v in sorted(installed.items()) if n not in ("pip", "setuptools"))
    if sub == "check":
        return "No broken requirements found."
    if sub == "show":
        out = [f"Name: {n}\nVersion: {installed[n]}\nLocation: {SITE}" for n in (r.lower() for r in rest) if n in installed]
        return "\n---\n".join(out) if out else CmdOut(f"WARNING: Package(s) not found: {', '.join(rest)}", 1)
    if sub == "uninstall":
        names = [r.lower() for r in rest if not r.startswith("-")]
        out = []
        for n in names:
            if n in installed:
                gone = installed.pop(n)
                _pip_drop(shell.state, n, gone)
                out.append(f"Successfully uninstalled {n}-{gone}")
            else:
                out.append(f"WARNING: Skipping {n} as it is not installed.")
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
        version = m[4] if m[3] == "==" else installed.get(name) or PIP_VERSIONS.get(name, "1.0.0")
        if installed.get(name) == version:
            done.append(f"Requirement already satisfied: {name}")
        else:
            if name in installed:
                _pip_drop(shell.state, name, installed[name])
            installed[name] = version
            _pip_place(shell.state, name, version)
            done.append(f"Successfully installed {name}-{version}")
    return "\n".join(done)
