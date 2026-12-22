FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# System deps (pg client for wait_for_db; util-linux provides setpriv for the
# privilege drop in docker-entrypoint.sh)
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    gnupg \
    postgresql-client \
    nodejs \
    util-linux \
    && rm -rf /var/lib/apt/lists/*

# Docker CLI only (the lab runner talks to a daemon over the mounted/remote
# socket; no daemon, compose or buildx is needed). Pinned version AND sha256 per
# architecture instead of the previous unpinned distro-independent convenience script piped to a shell.
# The digests were computed from download.docker.com over TLS; to bump the version,
# download the new tarball for both architectures, verify it against Docker's
# published release, and update the three values together.
ARG DOCKER_CLI_VERSION=27.3.1
ARG DOCKER_CLI_SHA256_X86_64=9b4f6fe406e50f9085ee474c451e2bb5adb119a03591f467922d3b4e2ddf31d3
ARG DOCKER_CLI_SHA256_AARCH64=4da6a6c7502b7ab561675a5ff5ac192d9b49d76d0b8847cf17ade246122279f4
RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
      amd64) arch=x86_64; sha="${DOCKER_CLI_SHA256_X86_64}" ;; \
      arm64) arch=aarch64; sha="${DOCKER_CLI_SHA256_AARCH64}" ;; \
      *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/docker.tgz "https://download.docker.com/linux/static/stable/${arch}/docker-${DOCKER_CLI_VERSION}.tgz"; \
    echo "${sha}  /tmp/docker.tgz" | sha256sum -c -; \
    tar -xzf /tmp/docker.tgz -C /usr/local/bin --strip-components=1 docker/docker; \
    rm -f /tmp/docker.tgz; \
    docker --version

# Unprivileged runtime user. The container still STARTS as root only so that
# docker-entrypoint.sh can repair volume ownership and stage the SSH identity,
# then it drops to this user (keeping the docker.sock group). RUN_AS_ROOT=1
# restores the old behaviour.
RUN groupadd --gid 10001 fixitlab \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin fixitlab

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Interview answer relevance uses spaCy; without the model it silently degrades
# to a weaker TF-IDF signal and under-scores correct answers (audit P0-6/P1-11).
RUN python -m spacy download en_core_web_sm

# Project code
COPY --chown=10001:10001 . .
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Create directories for static/media (+ private key dir)
RUN mkdir -p staticfiles media private \
    && chown 10001:10001 /app staticfiles media private \
    && chmod 755 /usr/local/bin/docker-entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]

# Use startup script which runs migrations + collectstatic + daphne
CMD ["/bin/sh", "/scripts/startup.sh"]

