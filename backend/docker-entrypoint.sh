#!/bin/sh
# FixitLab backend entrypoint: fix volume ownership as root, then drop privileges.
#
# Why this shape: the compose files mount named volumes (static/media) that may
# already be root-owned, an SSH identity at /root/.ssh (700, unreadable by another
# uid) and the host docker.sock whose group is granted through `group_add:
# DOCKER_GID`. A bare `USER app` in the Dockerfile would break all three. Instead
# the container starts as root, repairs ownership, stages the SSH identity for the
# unprivileged user and then execs the real command via `setpriv`, which (unlike
# gosu/su-exec) lets us keep the supplementary groups, so the docker.sock group
# survives the drop.
#
# Escape hatch: RUN_AS_ROOT=1 keeps the previous behaviour (stay root).
set -eu

APP_USER=fixitlab
APP_UID=10001
APP_GID=10001
APP_HOME=/home/fixitlab

if [ "$(id -u)" != "0" ] || [ "${RUN_AS_ROOT:-0}" = "1" ]; then
  exec "$@"
fi

# Writable state the app needs. `! -user` keeps restarts cheap on big volumes.
for d in /app/staticfiles /app/media /app/private /app/infra; do
  [ -d "$d" ] || continue
  # /app/infra is a read-only bind in compose; chown fails there, ignore.
  find "$d" -xdev ! -user "$APP_UID" -exec chown "$APP_UID:$APP_GID" {} + 2>/dev/null || true
done

# SSH identity for the remote lab engine is mounted read-only at /root/.ssh.
if [ -d /root/.ssh ]; then
  install -d -m 700 -o "$APP_UID" -g "$APP_GID" "$APP_HOME/.ssh"
  for f in /root/.ssh/*; do
    [ -f "$f" ] || continue
    install -m 600 -o "$APP_UID" -g "$APP_GID" "$f" "$APP_HOME/.ssh/$(basename "$f")"
  done
fi

# Supplementary groups: keep what the runtime granted (group_add), drop gid 0, and
# add the docker.sock group if the socket is mounted without a group_add.
groups=""
for g in $(id -G); do
  [ "$g" = "0" ] && continue
  groups="$groups,$g"
done
if [ -S /var/run/docker.sock ]; then
  sock_gid="$(stat -c %g /var/run/docker.sock)"
  case ",$groups," in *",$sock_gid,"*) ;; *) groups="$groups,$sock_gid" ;; esac
fi
groups="${groups#,}"

export HOME="$APP_HOME"
if [ -n "$groups" ]; then
  exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --groups="$groups" --no-new-privs "$@"
fi
exec setpriv --reuid="$APP_UID" --regid="$APP_GID" --clear-groups --no-new-privs "$@"
