"""
Real Docker-based lab provisioner.
Spins up isolated containers with pre-broken scenarios for users to fix.
Each lab session gets its own Docker network for full network isolation.
"""
import io
import logging
import os
import re
import tarfile
import time as _time
import docker
import yaml
from docker.errors import DockerException, NotFound, APIError
from django.conf import settings

from apps.labs.provisioner.exec_stream import open_docker_exec, release_holder

logger = logging.getLogger(__name__)

_SHARED_HELPERS_DIR = "/scenarios/shared"
_SHARED_HELPER_FILES = (
    ("lab-loop.sh", "/opt/fixitlab/lab-loop.sh"),
    ("lab-dnsmasq.sh", "/opt/fixitlab/lab-dnsmasq.sh"),
)

# Scenarios that need full privileges (LVM, loop devices, mount, setcap, swapon).
_PRIVILEGED_SLUGS = frozenset({
    "lvm-extend",
    "lvm-add-pv-extend",
    "lvm-pvmove-evacuate",
    "mdadm-degraded-array",
    "xfs-repair-damage",
    "fstab-bad-uuid",
    "fs-readonly-remount",
    "chattr-immutable-config",
    "broken-useradd",
    "swap-disabled",
    "capabilities-ping-fails",
    "static-route-broken",
    "account-locked-faillock",
})


def _safe_container_username(username: str) -> str:
    """Docker names allow [a-zA-Z0-9][a-zA-Z0-9_.-] only."""
    safe = re.sub(r"[^a-zA-Z0-9_.-]", "-", (username or "user").strip())[:40]
    return safe.strip("-") or "user"


def _exec_stream_text(output, index: int) -> str:
    """Decode stdout/stderr from docker-py exec_run (bytes, None, or nested tuple)."""
    if output is None:
        return ""
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace") if index == 0 else ""
    if isinstance(output, (tuple, list)):
        if index >= len(output):
            return ""
        chunk = output[index]
        if chunk is None:
            return ""
        if isinstance(chunk, bytes):
            return chunk.decode("utf-8", errors="replace")
        if isinstance(chunk, str):
            return chunk
        if isinstance(chunk, (tuple, list)):
            return _exec_stream_text(chunk, 0)
    return ""


class DockerProvisioner:
    """Manages Docker containers for lab sessions."""

    def __init__(self):
        self.client = docker.DockerClient(base_url=settings.DOCKER_SOCKET)

    @staticmethod
    def _scenario_privileged(scenario) -> bool:
        """Resolve privileged flag from DB, scenario YAML, or known slug list."""
        if getattr(scenario, "docker_privileged", False):
            return True
        if scenario.slug in _PRIVILEGED_SLUGS:
            return True
        tech_slug = ""
        if getattr(scenario, "technology", None):
            tech_slug = getattr(scenario.technology, "slug", "") or ""
        if tech_slug and scenario.slug:
            yaml_path = f"/scenarios/{tech_slug}/{scenario.slug}/scenario.yaml"
            if os.path.isfile(yaml_path):
                try:
                    with open(yaml_path, encoding="utf-8") as fh:
                        data = yaml.safe_load(fh) or {}
                    if data.get("docker_privileged"):
                        return True
                except (OSError, yaml.YAMLError):
                    pass
        return False

    def _get_session_network_name(self, session_id):
        """Per-session network name for full isolation."""
        return f"fixitlab_net_{session_id}"

    def _create_session_network(self, session_id):
        """Create an isolated network for a single lab session."""
        net_name = self._get_session_network_name(session_id)
        try:
            return self.client.networks.get(net_name)
        except NotFound:
            net = self.client.networks.create(
                net_name,
                driver="bridge",
                internal=True,  # No external internet access
                labels={
                    "fixitlab.session_id": str(session_id),
                    "fixitlab.type": "lab-network",
                },
            )
            logger.info(f"Created per-session network: {net_name}")
            return net

    def _remove_session_network(self, session_id):
        """Remove the per-session network."""
        net_name = self._get_session_network_name(session_id)
        try:
            network = self.client.networks.get(net_name)
            network.remove()
            logger.info(f"Removed per-session network: {net_name}")
        except NotFound:
            pass
        except APIError as e:
            logger.warning(f"Failed to remove network {net_name}: {e}")

    def _get_image_name(self, scenario):
        """Get the Docker image name for a scenario."""
        return f"{settings.DOCKER_SCENARIO_IMAGE_PREFIX}{scenario.slug}:latest"

    def _load_scenario_yaml(self, scenario):
        """Load scenario.yaml for companion_hosts and extra config."""
        candidates = []
        if getattr(scenario, "definition_path", None):
            candidates.append(scenario.definition_path)
        slug = scenario.slug
        tech = getattr(scenario.technology, "slug", None) or getattr(scenario.technology, "name", "linux")
        tech_dir = str(tech).lower().replace(" ", "-")
        repo_root = getattr(settings, "SCENARIOS_ROOT", settings.BASE_DIR.parent / "scenarios")
        candidates.append(os.path.join(repo_root, tech_dir, slug, "scenario.yaml"))
        candidates.append(os.path.join(repo_root, "linux", slug, "scenario.yaml"))
        for path in candidates:
            if path and os.path.isfile(path):
                try:
                    with open(path, encoding="utf-8") as fh:
                        return yaml.safe_load(fh) or {}
                except OSError as exc:
                    logger.warning("Could not read scenario yaml %s: %s", path, exc)
        return {}

    def _get_container_ip(self, container, network_name):
        container.reload()
        nets = container.attrs.get("NetworkSettings", {}).get("Networks", {})
        if network_name in nets and nets[network_name].get("IPAddress"):
            return nets[network_name]["IPAddress"]
        for info in nets.values():
            ip = info.get("IPAddress")
            if ip:
                return ip
        return ""

    def _provision_ssh_client(self, lab_session, session_network, username, short_id, remote_hosts):
        """Dedicated jump box with openssh-client + labuser (passwordless sudo, SSH keys to remotes)."""
        if not remote_hosts:
            return None

        image = getattr(settings, "SSH_CLIENT_IMAGE", "alpine:3.19")
        container_name = f"fixitlab-{username}-{short_id}-sshclient"
        self._cleanup_stale_container(container_name)

        try:
            self.client.images.get(image)
        except NotFound:
            logger.info("Pulling SSH client image %s...", image)
            self.client.images.pull(image)

        container = self.client.containers.run(
            image=image,
            name=container_name,
            detach=True,
            command=["/bin/sh", "-c", "sleep infinity"],
            hostname="ssh-client",
            mem_limit=settings.DOCKER_CONTAINER_MEMORY_LIMIT,
            nano_cpus=int(settings.DOCKER_CONTAINER_CPU_LIMIT * 1e9),
            network=session_network.name,
            labels={
                "fixitlab.type": "lab",
                "fixitlab.session_id": str(lab_session.id),
                "fixitlab.user_id": str(lab_session.user_id),
                "fixitlab.user": getattr(lab_session.user, "username", "") or "",
                "fixitlab.scenario": lab_session.scenario.slug,
                "fixitlab.host_role": "ssh_client",
                "fixitlab.created": str(int(_time.time())),
            },
            environment={
                "FIXITLAB_SESSION_ID": str(lab_session.id),
                "FIXITLAB_HOST_ROLE": "ssh_client",
            },
            read_only=False,
            pids_limit=256,
            # The jump box is never privileged, so it always gets the restricted
            # cap set. Mirrors the primary-host list at _provision() rather than a
            # blanket drop: the setup script below runs `apk add` (SETFCAP, to
            # restore file caps on packages), `adduser` (SETUID/SETGID), and
            # chown/chmod on /home/labuser (CHOWN/FOWNER/DAC_OVERRIDE). Dropping
            # ALL without these leaves labuser half-created and SSH unusable.
            cap_drop=["ALL"],
            cap_add=[
                "CHOWN",
                "DAC_OVERRIDE",
                "FOWNER",
                "SETUID",
                "SETGID",
                "SETFCAP",
                "NET_BIND_SERVICE",
                "NET_RAW",
            ],
            privileged=False,
            tty=True,
            stdin_open=True,
        )
        self._wait_for_container(container)

        setup_script = (
            "apk add --no-cache openssh-client sudo bash shadow 2>/dev/null; "
            "adduser -D -s /bin/bash labuser 2>/dev/null || true; "
            "echo 'labuser ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/labuser; "
            "chmod 440 /etc/sudoers.d/labuser; "
            "mkdir -p /home/labuser/.ssh; chown labuser:labuser /home/labuser/.ssh; "
            "chmod 700 /home/labuser/.ssh; "
            "su - labuser -c 'ssh-keygen -t ed25519 -N \"\" -f /home/labuser/.ssh/id_ed25519 -q'; "
            "cat /home/labuser/.ssh/id_ed25519.pub"
        )
        setup = container.exec_run(["/bin/sh", "-c", setup_script], user="root")
        pubkey = ""
        if setup.exit_code == 0:
            lines = setup.output.decode(errors="replace").strip().splitlines()
            pubkey = lines[-1].strip() if lines else ""

        if pubkey:
            for rh in remote_hosts:
                cid = rh.get("container_id")
                if not cid:
                    continue
                try:
                    remote = self.client.containers.get(cid)
                    remote_user = rh.get("ssh_user") or "root"
                    auth_cmd = (
                        f"mkdir -p /root/.ssh; chmod 700 /root/.ssh; "
                        f"grep -qF '{pubkey}' /root/.ssh/authorized_keys 2>/dev/null || "
                        f"echo '{pubkey}' >> /root/.ssh/authorized_keys; "
                        f"chmod 600 /root/.ssh/authorized_keys; "
                        f"(getent passwd {remote_user} >/dev/null && "
                        f"mkdir -p /home/{remote_user}/.ssh && "
                        f"grep -qF '{pubkey}' /home/{remote_user}/.ssh/authorized_keys 2>/dev/null || "
                        f"echo '{pubkey}' >> /home/{remote_user}/.ssh/authorized_keys && "
                        f"chown -R {remote_user}:{remote_user} /home/{remote_user}/.ssh) 2>/dev/null || true"
                    )
                    remote.exec_run(["/bin/sh", "-c", auth_cmd], user="root")
                except Exception as exc:
                    logger.warning("SSH key install failed for %s: %s", cid[:12], exc)

        ip = self._get_container_ip(container, session_network.name)
        targets = [
            {
                "name": h.get("name", ""),
                "ip": h.get("ip", ""),
                "user": h.get("ssh_user") or "root",
            }
            for h in remote_hosts if h.get("ip")
        ]
        logger.info("SSH client host at %s for session %s", ip, lab_session.id)
        return {
            "name": "ssh_client",
            "role": "SSH Client",
            "container_id": container.id,
            "ip": ip or "",
            "ssh_user": "labuser",
            "ssh_targets": targets,
        }

    def _provision_companion_hosts(self, lab_session, session_network, image_name, privileged, username, short_id):
        """Start additional containers on the same session network (SSH/SCP/NFS labs)."""
        yaml_data = self._load_scenario_yaml(lab_session.scenario)
        companions = yaml_data.get("companion_hosts") or []
        if not companions and getattr(lab_session.scenario, "requires_companion_hosts", False):
            companions = [
                {"name": "companion", "role": "remote", "hostname": "companion"},
            ]
        if not companions:
            return []

        hosts = []
        for idx, comp in enumerate(companions):
            host_name = comp.get("name") or f"host-{idx + 1}"
            role = comp.get("role") or host_name
            comp_container_name = f"fixitlab-{username}-{short_id}-{host_name}"
            self._cleanup_stale_container(comp_container_name)
            run_kwargs = dict(
                image=image_name,
                name=comp_container_name,
                detach=True,
                hostname=comp.get("hostname") or host_name,
                mem_limit=settings.DOCKER_CONTAINER_MEMORY_LIMIT,
                nano_cpus=int(settings.DOCKER_CONTAINER_CPU_LIMIT * 1e9),
                network=session_network.name,
                labels={
                    "fixitlab.type": "lab",
                    "fixitlab.session_id": str(lab_session.id),
                    "fixitlab.user_id": str(lab_session.user_id),
                    "fixitlab.user": getattr(lab_session.user, "username", "") or "",
                    "fixitlab.scenario": lab_session.scenario.slug,
                    "fixitlab.host_role": role,
                    "fixitlab.created": str(int(_time.time())),
                },
                environment={
                    "FIXITLAB_SESSION_ID": str(lab_session.id),
                    "FIXITLAB_SCENARIO": lab_session.scenario.slug,
                    "FIXITLAB_HOST_ROLE": role,
                },
                read_only=False,
                auto_remove=False,
                pids_limit=256,
                tty=True,
                stdin_open=True,
            )
            if privileged:
                run_kwargs["privileged"] = True
            else:
                run_kwargs.update(
                    cap_drop=["ALL"],
                    cap_add=["NET_BIND_SERVICE", "NET_ADMIN", "NET_RAW", "SYS_ADMIN", "SYS_PTRACE",
                             "DAC_OVERRIDE", "CHOWN", "FOWNER", "SETUID", "SETGID"],
                    privileged=False,
                )
            comp_container = self.client.containers.run(**run_kwargs)
            self._wait_for_container(comp_container)
            setup_cmd = comp.get("setup_command")
            if setup_cmd:
                comp_container.exec_run(["/bin/bash", "-c", setup_cmd], user="root")
            ip = self._get_container_ip(comp_container, session_network.name)
            hosts.append({
                "name": host_name,
                "role": role,
                "container_id": comp_container.id,
                "ip": ip or "",
                "ssh_user": comp.get("ssh_user") or "root",
            })
            logger.info("Companion host %s (%s) at %s for session %s", host_name, role, ip, lab_session.id)
        return hosts

    def terminate_lab(self, lab_session):
        """Stop primary + companion containers and remove session network."""
        sid = str(lab_session.id)
        container_ids = set()
        if lab_session.container_id:
            container_ids.add(lab_session.container_id)
        for host in lab_session.lab_hosts or []:
            cid = host.get("container_id")
            if cid:
                container_ids.add(cid)
        for cid in container_ids:
            self.terminate(cid, session_id=None)
        self._remove_session_network(sid)

    def provision(self, lab_session):
        """
        Spin up a fresh Docker container for the lab session.
        Each session gets its own isolated network — containers from
        different sessions cannot communicate with each other.
        Returns (container_id, container_name) or raises.
        """
        image_name = self._get_image_name(lab_session.scenario)
        # Human-readable name: fixitlab-{username}-{short_id}
        username = _safe_container_username(
            lab_session.user.username if hasattr(lab_session, "user") and lab_session.user else "unknown"
        )
        short_id = str(lab_session.id).split('-')[0]
        container_name = f"fixitlab-{username}-{short_id}"

        try:
            # Pull image if not available locally
            try:
                self.client.images.get(image_name)
            except NotFound:
                logger.info(f"Pulling image {image_name}...")
                self.client.images.pull(image_name)

            # Clean up any zombie containers for same session
            self._cleanup_stale_container(container_name)

            # Create per-session isolated network
            session_network = self._create_session_network(lab_session.id)

            # Security: privileged for LVM/device/network-cap scenarios
            privileged = self._scenario_privileged(lab_session.scenario)
            run_kwargs = dict(
                image=image_name,
                name=container_name,
                detach=True,
                mem_limit=settings.DOCKER_CONTAINER_MEMORY_LIMIT,
                nano_cpus=int(settings.DOCKER_CONTAINER_CPU_LIMIT * 1e9),
                network=session_network.name,
                labels={
                    "fixitlab.type": "lab",
                    "fixitlab.session_id": str(lab_session.id),
                    "fixitlab.user_id": str(lab_session.user_id),
                    "fixitlab.user": getattr(lab_session.user, "username", "") or "",
                    "fixitlab.scenario": lab_session.scenario.slug,
                    "fixitlab.created": str(int(_time.time())),
                    "fixitlab.host_role": "primary",
                },
                environment={
                    "FIXITLAB_SESSION_ID": str(lab_session.id),
                    "FIXITLAB_SCENARIO": lab_session.scenario.slug,
                },
                read_only=False,
                auto_remove=False,
                pids_limit=256,
                tty=True,
                stdin_open=True,
                network_mode=None,
            )
            if privileged:
                run_kwargs["privileged"] = True
            else:
                run_kwargs.update(
                    cap_drop=["ALL"],
                    cap_add=[
                        "NET_BIND_SERVICE",
                        "NET_ADMIN",
                        "NET_RAW",
                        "SYS_ADMIN",
                        "SYS_PTRACE",
                        "DAC_OVERRIDE",
                        "CHOWN",
                        "FOWNER",
                        "SETUID",
                        "SETGID",
                        "SETFCAP",
                        "LINUX_IMMUTABLE",
                    ],
                    privileged=False,
                )

            if os.environ.get("DOCKER_CONTAINER_DISK_LIMIT"):
                run_kwargs["storage_opt"] = {"size": os.environ.get("DOCKER_CONTAINER_DISK_LIMIT")}

            container = self.client.containers.run(**run_kwargs)

            # Wait for container to be ready
            self._wait_for_container(container)

            if privileged:
                container.exec_run(
                    ["/bin/bash", "-c",
                     "modprobe dm_mod 2>/dev/null; "
                     "modprobe dm-mirror 2>/dev/null || modprobe dm_mirror 2>/dev/null; "
                     "modprobe loop 2>/dev/null; true"],
                    user="root",
                )

            # Run scenario setup script if available (ensures broken state is applied)
            self._run_setup_script(container, lab_session.scenario)

            primary_ip = self._get_container_ip(container, session_network.name)
            companion_hosts = self._provision_companion_hosts(
                lab_session, session_network, image_name, privileged, username, short_id
            )
            lab_session.ssh_host = primary_ip or ""
            lab_session.ssh_user = "root"
            lab_hosts = [{
                "name": "primary",
                "role": "Primary",
                "container_id": container.id,
                "ip": primary_ip or "",
                "ssh_user": "root",
            }]
            lab_hosts.extend(companion_hosts)
            remotes = [h for h in companion_hosts if h.get("ip")]
            ssh_client = self._provision_ssh_client(
                lab_session, session_network, username, short_id, remotes,
            )
            if ssh_client:
                lab_hosts.append(ssh_client)
            lab_session.lab_hosts = lab_hosts
            lab_session.save(update_fields=["ssh_host", "ssh_user", "lab_hosts"])

            logger.info(
                f"Provisioned container {container_name} "
                f"(id={container.short_id}) for session {lab_session.id}"
            )

            return container.id, container_name

        except DockerException as e:
            err = str(e)
            if "pull access denied" in err or "not found" in err.lower():
                raise DockerException(
                    f"Lab image not built on server: {image_name}. "
                    f"Ask admin to run ./scripts/build-scenario-images.sh"
                ) from e
            logger.error(f"Failed to provision container: {e}")
            raise

    def _cleanup_stale_container(self, container_name):
        """Remove any existing container with the same name."""
        try:
            existing = self.client.containers.get(container_name)
            existing.stop(timeout=3)
            # v=True here too (audit Z5-11). This is the name-collision path — it
            # runs when a previous container for the same lab was left behind, so
            # it is precisely the case where an orphaned volume already exists and
            # removing without `v` would orphan a second one.
            existing.remove(force=True, v=True)
            logger.info(f"Cleaned up stale container: {container_name}")
        except NotFound:
            pass
        except Exception as e:
            logger.warning(f"Error cleaning stale container {container_name}: {e}")

    def _wait_for_container(self, container, timeout=10):
        """Wait until container is running."""
        for _ in range(timeout):
            container.reload()
            if container.status == "running":
                return
            _time.sleep(1)
        logger.warning(f"Container {container.short_id} not running after {timeout}s (status: {container.status})")

    def _put_file_in_container(self, container, host_path: str, dest_path: str) -> None:
        """Copy a single host file into a running container via put_archive."""
        dest_dir = os.path.dirname(dest_path)
        fname = os.path.basename(dest_path)
        with open(host_path, "rb") as fh:
            payload = fh.read()
        tarstream = io.BytesIO()
        with tarfile.open(fileobj=tarstream, mode="w") as tar:
            info = tarfile.TarInfo(name=fname)
            info.size = len(payload)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(payload))
        tarstream.seek(0)
        container.put_archive(dest_dir, tarstream.getvalue())

    def _sync_shared_helpers(self, container) -> None:
        """
        Copy latest shared lab helpers from the backend scenarios mount into the container.

        Scenario images bake helpers at build time; fix/setup scripts on the host can be
        newer. Syncing at runtime keeps E2E fix.sh and setup.sh in sync with helpers.
        """
        for name, dest in _SHARED_HELPER_FILES:
            src = os.path.join(_SHARED_HELPERS_DIR, name)
            if not os.path.isfile(src):
                continue
            try:
                self._put_file_in_container(container, src, dest)
            except Exception as exc:
                logger.warning("Failed to sync helper %s into container: %s", name, exc)

    def _run_setup_script(self, container, scenario):
        """
        Run the setup script inside the container to ensure the broken state is applied.
        Looks for /opt/fixitlab/setup.sh inside the container image.
        """
        try:
            self._sync_shared_helpers(container)
            exit_code, output = container.exec_run(
                cmd=["/bin/bash", "-c",
                     "if [ -f /opt/fixitlab/setup.sh ]; then bash /opt/fixitlab/setup.sh; fi"],
                user="root",
                demux=True,
            )
            chunks = []
            if output:
                stdout = _exec_stream_text(output, 0)
                stderr = _exec_stream_text(output, 1)
                if stdout:
                    chunks.append(stdout)
                if stderr:
                    chunks.append(stderr)
            if exit_code != 0:
                chunks.append(f"(setup exit code {exit_code})")
            if chunks:
                logger.info("Setup script output: %s", "".join(chunks).strip())
        except Exception as e:
            logger.warning(f"Setup script execution failed (non-fatal): {e}")

    def execute_script(self, container_id, script_content):
        """
        Run a multi-line bash script by copying it into the container.
        Avoids bash -c parsing errors with newlines, quotes, and semicolons.
        """
        try:
            container = self.client.containers.get(container_id)
            self._sync_shared_helpers(container)
            script_bytes = script_content.encode("utf-8")
            tarstream = io.BytesIO()
            with tarfile.open(fileobj=tarstream, mode="w") as tar:
                info = tarfile.TarInfo(name="fixitlab_exec.sh")
                info.size = len(script_bytes)
                info.mode = 0o755
                tar.addfile(info, io.BytesIO(script_bytes))
            tarstream.seek(0)
            container.put_archive("/tmp", tarstream.getvalue())

            exit_code, output = container.exec_run(
                cmd=["/bin/bash", "/tmp/fixitlab_exec.sh"],
                demux=True,
                user="root",
            )
            stdout = _exec_stream_text(output, 0)
            stderr = _exec_stream_text(output, 1)
            return exit_code, stdout + stderr
        except (NotFound, APIError) as e:
            logger.error(f"Failed to execute script in container {container_id}: {e}")
            raise

    def execute_command(self, container_id, command):
        """
        Execute a command inside the container.
        Returns (exit_code, output).
        """
        if "\n" in command:
            return self.execute_script(container_id, command)

        try:
            container = self.client.containers.get(container_id)
            exit_code, output = container.exec_run(
                cmd=["/bin/bash", "-c", command],
                demux=True,
                user="root",
            )
            stdout = _exec_stream_text(output, 0)
            stderr = _exec_stream_text(output, 1)
            return exit_code, stdout + stderr
        except (NotFound, APIError) as e:
            logger.error(f"Failed to execute command in container {container_id}: {e}")
            raise

    def create_exec_stream(self, container_id, session_key: str = ""):
        """
        Create an interactive exec instance for WebSocket terminal.
        Returns (exec_id, ExecStreamHolder) for streaming I/O.

        Uses a detached tmux session so reconnects attach to the same shell.
        """
        try:
            holder = open_docker_exec(
                self.client,
                container_id,
                session_key=session_key,
            )
            return holder.exec_id, holder
        except (NotFound, APIError) as e:
            logger.error(f"Failed to create exec stream for {container_id}: {e}")
            raise

    def run_validation(self, container_id, validation_script):
        """
        Run validation script inside the container.
        Returns (passed: bool, output: str).
        """
        try:
            if "\n" in validation_script:
                exit_code, output = self.execute_script(container_id, validation_script)
            else:
                exit_code, output = self.execute_command(container_id, validation_script)
            return exit_code == 0, output
        except Exception as e:
            logger.error(f"Validation failed: {e}")
            return False, str(e)

    def terminate(self, container_id, session_id=None):
        """Stop and remove a container and its per-session network."""
        try:
            container = self.client.containers.get(container_id)
            if container.status == "paused":  # a paused lab has to run again before it can be tidied up
                container.unpause()
            # Extract session_id from labels if not provided
            if not session_id:
                session_id = container.labels.get("fixitlab.session_id")
            # Release host-visible loop/LVM resources before teardown (privileged labs).
            try:
                container.exec_run(
                    cmd=[
                        "/bin/bash",
                        "-c",
                        "if [ -f /opt/fixitlab/lab-loop.sh ]; then "
                        ". /opt/fixitlab/lab-loop.sh && fixitlab_loop_cleanup; "
                        "else mdadm --stop --scan 2>/dev/null || true; fi; "
                        "losetup -D 2>/dev/null || true",
                    ],
                    user="root",
                )
            except Exception as e:
                logger.debug("Loop cleanup before terminate (non-fatal): %s", e)
            if session_id:
                release_holder(str(session_id))
            container.stop(timeout=5)
            # v=True reclaims the container's anonymous volumes. Without it every
            # teardown orphaned them (audit Z5-11) and only `docker volume prune`
            # would ever have got them back — which nothing ran.
            container.remove(force=True, v=True)
            logger.info(f"Terminated container {container_id[:12]}")
        except NotFound:
            logger.warning(f"Container {container_id[:12]} already removed")
        except APIError as e:
            logger.error(f"Failed to terminate container {container_id[:12]}: {e}")

        # Clean up per-session network
        if session_id:
            self._remove_session_network(session_id)

    def get_container_status(self, container_id):
        """Get the current status of a container."""
        return self.get_status(container_id)

    def get_status(self, container_id):
        """Get the current status of a container."""
        try:
            container = self.client.containers.get(container_id)
            return container.status  # running, exited, paused, etc.
        except NotFound:
            return "removed"
        except APIError:
            return "unknown"

    # A container whose session row is not live is an orphan *now*, whatever its
    # age — but a container is created moments before its session row commits, so
    # a short floor avoids reaping a lab that is still being provisioned.
    ORPHAN_GRACE_SECONDS = 300

    def cleanup_expired(self, max_age_seconds=3600):
        """Remove lab containers that are expired or whose session is gone.

        Audit Z5-11 observed a crashed orphan parking 512 MB (2 of ~13 slots) for
        up to three hours, and suggested lowering `max_age_seconds` toward
        `LAB_MAX_DURATION_MINUTES`. Measuring first says not to: a lab may be
        extended twice a day by 30 minutes on top of a 60-minute maximum, so a
        legitimately *running* lab can reach 120 minutes. The 7200 s floor is
        exactly that ceiling, and lowering it would kill live labs — a much worse
        outcome than a parked slot.

        So the age rule stays as the backstop and a second, sharper rule is added:
        if the container's `fixitlab.session_id` has no session in PROVISIONING or
        RUNNING, it is an orphan regardless of age. That reclaims a crashed lab's
        slot in minutes instead of hours *and* cannot touch a live one, because
        "live" is now read from the database rather than inferred from a clock.
        """
        import time
        from dateutil.parser import parse as parse_date

        from apps.labs.models import LabSession

        containers = self.client.containers.list(
            filters={"label": "fixitlab.session_id"},
            all=True,
        )
        live_sessions = set()
        try:
            live_sessions = {
                str(sid) for sid in LabSession.objects.filter(
                    status__in=("PROVISIONING", "RUNNING")
                ).values_list("id", flat=True)
            }
        except Exception as exc:
            # Without the session set we cannot tell an orphan from a live lab, so
            # fall back to age-only rather than guessing. Reaping on a failed query
            # would take down every running lab at once.
            logger.error("Orphan cleanup could not read live sessions (%s); "
                         "falling back to age-only", exc)
            live_sessions = None

        cleaned = 0
        for container in containers:
            try:
                session_id = container.labels.get("fixitlab.session_id")
                created = parse_date(container.attrs["Created"])
                age = time.time() - created.timestamp()

                too_old = age > max_age_seconds
                orphaned = (
                    live_sessions is not None
                    and age > self.ORPHAN_GRACE_SECONDS
                    and (not session_id or session_id not in live_sessions)
                )
                if not (too_old or orphaned):
                    continue

                if orphaned and not too_old:
                    logger.info(
                        "Reclaiming orphaned container %s (session %s not live, "
                        "age %ds)", container.short_id, session_id, int(age),
                    )
                container.stop(timeout=3)
                container.remove(force=True, v=True)
                if session_id:
                    self._remove_session_network(session_id)
                cleaned += 1
            except Exception as e:
                logger.error(f"Cleanup error for {container.short_id}: {e}")

        # Also clean up any orphaned lab networks
        self._cleanup_orphaned_networks()

        logger.info(f"Cleaned up {cleaned} expired containers")
        return cleaned

    def _cleanup_orphaned_networks(self):
        """Remove fixitlab lab networks that have no connected containers."""
        try:
            networks = self.client.networks.list(
                filters={"label": "fixitlab.type=lab-network"}
            )
            for net in networks:
                net.reload()
                if not net.attrs.get("Containers"):
                    try:
                        net.remove()
                        logger.info(f"Removed orphaned network: {net.name}")
                    except APIError:
                        pass
        except Exception as e:
            logger.warning(f"Orphaned network cleanup error: {e}")
