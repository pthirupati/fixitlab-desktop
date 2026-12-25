# Runs as root inside the Linux of shell.wasm: give an unprivileged user a writable copy of the read-only working folder,
# run the learner's script there, then report its exit status (the emulator's console carries no status of its own).
mkdir /tmp/run && cp -r /work/. /tmp/run/ || exit 125
input=/dev/null
[ -f /in/stdin ] && { cp /in/stdin /tmp/.stdin; input=/tmp/.stdin; }
[ -f /in/script ] && { cp /in/script /tmp/.script; set -- /tmp/.script; }
# WASI carries no permissions, so every shared file looks unreadable until it is given them here.
chown -R learner:learner /tmp/run /tmp/.[s]* 2>/dev/null
chmod -R u+rwX,go+rX /tmp/run
chmod u+r /tmp/.[s]* 2>/dev/null
cd /tmp/run || exit 125
setpriv --reuid=1000 --regid=1000 --clear-groups env HOME=/tmp USER=learner LOGNAME=learner bash "$1" <"$input"
printf '\n@@FIXITLAB_EXIT %d' $?
