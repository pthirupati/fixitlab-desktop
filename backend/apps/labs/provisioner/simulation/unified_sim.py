"""Single unified simulation engine — one RHEL OS, scenario-driven behavior."""

from __future__ import annotations

import logging
import threading
import time

from .base_sim import BaseRHELSimulator
from .boot_sequence import BootState
from .devops_state import DevOpsState
from .docker_state import DockerState
from .k8s_cluster import K8sCluster
from .networking_state import NetworkingState
from .rhel_shell import RHELShell
from .shell import SimulationStreamHolder
from .sim_types import boot_console_for, hostname_for_type, infer_sim_type, lab_server_banner
from .simulation_modules import apply_simulation_context, register_modules


logger = logging.getLogger(__name__)

class UnifiedSimulationEngine(BaseRHELSimulator):
    """
    One simulation engine for all scenarios.
    simulation_type selects the technology persona; scenario slug sets the broken state.
    Full RHEL command set always available.
    """

    def __init__(self, scenario_slug: str = "", simulation_type: str = "generic"):
        self.scenario_slug = scenario_slug
        self.simulation_type = infer_sim_type(simulation_type, scenario_slug)
        hostname = hostname_for_type(self.simulation_type, scenario_slug)
        self.scenario_slug = scenario_slug
        self.hostname = hostname

        super().__init__(scenario_slug=scenario_slug, hostname=hostname)

        self.cluster: K8sCluster | None = None
        self.devops: DevOpsState | None = None
        self.networking: NetworkingState | None = None
        self.docker: DockerState | None = None
        self._ssh_key_fixed = False
        self._ansible_playbook_ok = False
        self._ansible_requires_playbook = False
        self.lab_session_id = None
        self._container_running = False
        self._power_state = "on"
        self.boot: BootState | None = None

        apply_simulation_context(self)
        register_modules(self)

        if boot_console_for(scenario_slug, self.simulation_type):
            self.boot = BootState()
            self.boot.apply_issue(scenario_slug)
            if self.boot.start_at_shell:
                self.shell.state.patching_done = False
                self._sync_boot_to_state()

        self.shell._engine = self  # noqa: SLF001 — simulation shell needs reboot hook
        self._stream_holder: SimulationStreamHolder | None = None
        self._grub_countdown_token = 0

    def _register_extras(self) -> None:
        pass

    def _register_extras_on(self, shell: RHELShell) -> None:
        register_modules(self, shell)
        shell._engine = self  # noqa: SLF001

    def _sync_boot_to_state(self) -> None:
        """Keep BootState flags aligned with RHELOSState for validation."""
        if not self.boot:
            return
        st = self.shell.state
        st.patching_done = st.patching_done or self.boot.patching_done
        st.rebooted_after_patch = st.rebooted_after_patch or self.boot.rebooted_after_patch
        st.kernel = self.boot.kernel
        st.grub_fixed = st.grub_fixed or self.boot.grub_fixed
        st.initramfs_fixed = st.initramfs_fixed or self.boot.initramfs_fixed
        st.mbr_fixed = st.mbr_fixed or self.boot.mbr_fixed
        st.kernel_fixed = st.kernel_fixed or self.boot.kernel_fixed
        self.boot.patching_done = st.patching_done
        self.boot.rebooted_after_patch = st.rebooted_after_patch

    def create_stream(self) -> SimulationStreamHolder:
        if self.boot and not self.boot.logged_in and not self.boot.start_at_shell:
            return self._create_boot_stream()
        return self._create_shell_stream()

    def _create_shell_stream(self) -> SimulationStreamHolder:
        engine = self
        get_ed, clear_ed = self._stream_callbacks()

        def handler(line: str) -> str:
            out = engine._handle_shell(line)
            from apps.labs.provisioner.simulation.shell import StreamedCommandResult
            if isinstance(out, StreamedCommandResult):
                return out
            # Pace classic network tools when handlers return a plain string.
            name = ((line or "").strip().split() or [""])[0].rsplit("/", 1)[-1]
            if name in ("ping", "ping6") and out:
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=1.0)
            if name in ("traceroute", "tracepath") and out:
                return StreamedCommandResult(lines=str(out).split("\n"), delay_s=0.45)
            return out

        holder = SimulationStreamHolder(
            handler,
            prompt=engine.shell.prompt,
            dynamic_prompt=lambda: engine.shell.prompt,
            get_editor_state=get_ed,
            clear_editor=clear_ed,
            banner=lab_server_banner(engine.simulation_type, engine.scenario_slug),
            shell=engine.shell,
        )
        engine._stream_holder = holder
        if engine.boot and engine.boot.start_at_shell and not getattr(engine, "_patch_hint_shown", False):
            engine._patch_hint_shown = True
            holder._emit(
                "\r\n\x1b[1;36m[FixitLab Patching Lab]\x1b[0m\r\n"
                "1) Jira: @backup team @database team @application team — stop services & backup (~30s)\r\n"
                "2) Run \x1b[1;33m/opt/fixitlab/precheck.sh\x1b[0m → \x1b[1;33mdnf update -y\x1b[0m → \x1b[1;33mreboot\x1b[0m\r\n"
                "3) If mount issue after reboot: \x1b[1;33mmount -a\x1b[0m then ask teams to start in Jira\r\n"
                "4) \x1b[1;33m/opt/fixitlab/postcheck.sh\x1b[0m → close Jira ticket\r\n"
                "Login: \x1b[1;33mroot\x1b[0m / \x1b[1;33mredhat\x1b[0m\r\n"
            )
        return holder

    def _create_boot_stream(self) -> SimulationStreamHolder:
        engine = self
        get_ed, clear_ed = self._stream_callbacks()

        def handler(line: str) -> str:
            return engine._handle_boot(line)

        def dyn_prompt() -> str:
            if engine.boot and engine.boot.phase in ("shell",) and engine.boot.logged_in:
                return engine.shell.prompt
            if engine.boot and engine.boot.phase == "grub_rescue":
                return "grub rescue> "
            if engine.boot and engine.boot.phase == "grub_edit":
                return "grub edit> "
            if engine.boot and engine.boot.phase == "grub":
                return "grub> "
            if engine.boot and engine.boot.phase == "login":
                return "rhel-lab login: "
            if engine.boot and engine.boot.phase == "password_wait":
                return ""
            return engine.shell.prompt

        holder = SimulationStreamHolder(
            handler,
            prompt="grub> ",
            secret_line=lambda: bool(engine.boot and engine.boot.phase == "password_wait"),
            dynamic_prompt=dyn_prompt,
            get_editor_state=get_ed,
            clear_editor=clear_ed,
        )
        engine._stream_holder = holder
        if engine.boot and not engine.boot.grub_shown:
            holder._emit(engine.boot.grub_banner())
            engine.boot.grub_shown = True
            engine._start_grub_countdown(holder)
        return holder

    def _start_grub_countdown(self, holder: SimulationStreamHolder) -> None:
        boot = self.boot
        if not boot or boot.phase != "grub":
            return
        self._grub_countdown_token += 1
        token = self._grub_countdown_token

        def run() -> None:
            for remaining in range(boot.grub_timeout, 0, -1):
                time.sleep(1)
                if token != self._grub_countdown_token or boot.phase != "grub" or boot.logged_in:
                    return
                if remaining > 1:
                    holder._emit(
                        f"\r\n\x1b[2m  >> auto-boot in {remaining - 1}s "
                        f"(Enter to boot now, 'e' to edit)\x1b[0m\r\ngrub> "
                    )
            if token != self._grub_countdown_token or boot.phase != "grub" or boot.logged_in:
                return
            out = boot.start_boot()
            if out:
                holder._emit(out if out.endswith("\r\n") else out + "\r\n")
            if boot.phase == "login":
                holder.set_prompt("rhel-sim login: ")

        threading.Thread(target=run, daemon=True).start()

    def _cancel_grub_countdown(self) -> None:
        self._grub_countdown_token += 1

    def _reboot_from_shell(self, from_platform: bool = False) -> str:
        # Cross-technology bridge: a reboot reveals any VMware-hot-added disk that
        # a SCSI rescan could not (Scenario B), recovers a guest that VMware reset,
        # and surfaces a hot-added NIC. Safe no-ops when nothing is pending.
        st = self.shell.state
        if not st.__dict__.pop("_platform_told", False) and not from_platform:
            if st.__dict__.get("_peer_of") is not None:
                self.shell._tell_platform(True)  # noqa: SLF001 - `reboot` typed on an ssh session to another machine
            else:
                self.shell._tell_cloud()  # noqa: SLF001 - the lab's own server, rebooted without a shell command
            st.__dict__.pop("_platform_told", None)
        # A reboot restarts the clock: boot_time becomes "now" so `uptime` and
        # /proc/uptime report time-since-reboot, not the original session start.
        st.boot_time = time.time()
        from . import bmc_sel
        bmc_sel.record(st, "System Boot", "Restart initiated by OS")
        revealed = st.reveal_hidden_disks(after_reboot=True)
        st.reveal_bridge_nic()
        st.recover_from_vmware_reset()
        from . import event_bus
        try:
            event_bus.terminal_reboot(st)
        except Exception:  # noqa: BLE001 - what runs on the machine must not break its reboot
            logger.warning("could not restart what runs on %s", getattr(st, "hostname", ""), exc_info=True)
        from . import lw_boot
        if lw_boot.applicable(st):
            result = lw_boot.reboot(self.shell)
            self._persist_lab_snapshot()
            return lw_boot.banner(result, st)
        if not self.boot:
            extra = ""
            if revealed:
                extra = f"\r\n\x1b[2m[ OK ] Detected new block device(s): {', '.join(revealed)}\x1b[0m\r\n"
            self._persist_lab_snapshot()
            try:
                from .vmware_bridge import set_terminal_link_state
                sid = getattr(st, "session_id", "") or ""
                if sid:
                    set_terminal_link_state(sid, "rebooting")
                    set_terminal_link_state(sid, "connected")
            except Exception:
                pass
            return (
                "\r\n\x1b[1;31mConnection closed — Lab Server is rebooting…\x1b[0m\r\n"
                "\x1b[1;33mReconnecting after reboot…\x1b[0m"
                f"{extra}\r\n"
                "\x1b[1;32mConnected — Lab Server is up.\x1b[0m\r\n"
            )
        self._sync_boot_to_state()
        if self.boot.issue == "patching" and not self.shell.state.patching_done:
            return (
                "\r\n\x1b[1;31mCannot reboot yet — apply patches first "
                "(dnf update -y).\x1b[0m\r\n"
            )
        if self.boot.issue == "patching" and self.shell.state.patching_done:
            self.shell.state.rebooted_after_patch = True
            self.boot.rebooted_after_patch = True
            from .boot_sequence import NEW_KERNEL
            self.boot.kernel = NEW_KERNEL
            self.shell.state.kernel = NEW_KERNEL
        self.shell.state.current_user = "root"
        self.shell.state.cwd = "/root"
        self.boot.logged_in = False
        self.boot.phase = "grub"
        out = self.boot.reboot()
        self.boot.grub_shown = True
        if self._stream_holder:
            self._start_grub_countdown(self._stream_holder)
        self._persist_lab_snapshot()
        return f"\r\n\x1b[1;33mConnection to lab host closed by remote host.\x1b[0m\r\n{out}"

    def _persist_lab_snapshot(self) -> None:
        """Flush engine state after reboot so uptime survives worker/server restarts."""
        sid = getattr(self.shell.state, "session_id", "") or ""
        if not sid:
            return
        try:
            from .sim_persistence import persist_session_snapshot
            persist_session_snapshot(sid)
        except Exception:  # noqa: BLE001
            pass

    def _handle_shell(self, line: str) -> str:
        # VMware console reboot/power-on must disconnect this Lab Server terminal
        # and run the same boot path so console + terminal stay in sync.
        try:
            from .vmware_bridge import consume_hypervisor_reboot, set_terminal_link_state
            sid = getattr(self.shell.state, "session_id", "") or ""
            if sid and consume_hypervisor_reboot(sid):
                out = self._reboot_from_shell(from_platform=True)
                set_terminal_link_state(sid, "connected")
                return out
        except Exception:
            pass
        if self.boot and not self.boot.logged_in and self.boot.phase in (
            "grub", "grub_edit", "grub_rescue", "login", "password_wait", "emergency",
            "mbr", "booting", "initramfs", "panic",
        ):
            return self._handle_boot(line)
        if self.boot and self.boot.phase == "emergency_shell" and self.boot.logged_in:
            low = line.strip().lower()
            if low in ("reboot", "systemctl reboot", "init 6", "shutdown -r now"):
                if self.boot.initramfs_fixed or self.shell.state.fstab_valid:
                    self.shell.state.emergency_mode = False
                    return self._reboot_from_shell()
                return "\r\n\x1b[1;31mFix /etc/fstab or run dracut -f before reboot.\x1b[0m\r\n"
        low = line.strip().lower()
        if low in ("reboot", "systemctl reboot", "init 6", "shutdown -r now", "shutdown -r now"):
            from apps.itsm.change import blocked
            if refusal := blocked(getattr(self.shell.state, "session_id", None), "reboot"):
                return refusal
            return self._reboot_from_shell()
        out = self.shell.run(line)
        if out == "__REBOOT__":
            return self._reboot_from_shell()
        # Z5-1 write-through: keep Redis/cache hot after every mutating command
        # so another uvicorn worker can rehydrate without waiting on DB debounce.
        try:
            sid = getattr(self.shell.state, "session_id", "") or ""
            if sid:
                from .sim_persistence import cache_touch_engine
                cache_touch_engine(sid, engine=self)
        except Exception:
            pass
        if self.boot:
            patch = self.boot.run_patch_command(line)
            if patch:
                self.shell.state.patching_done = True
                self.boot.patching_done = True
                return patch
            self._sync_boot_to_state()
        return out

    def _handle_boot(self, line: str) -> str:
        if not self.boot:
            return self.shell.run(line)
        fix = self.boot.fix_command(line)
        if fix:
            self._sync_boot_to_state()
            return fix
        if self.boot.phase in ("shell",) and self.boot.logged_in:
            return self._handle_shell(line)
        if low := line.strip().lower():
            if low in ("reboot", "systemctl reboot", "init 6", "shutdown -r now"):
                return self._reboot_from_shell()
        if self.boot.phase == "grub":
            self._cancel_grub_countdown()
            return self.boot.handle_grub(line)
        if self.boot.phase == "grub_edit":
            self._cancel_grub_countdown()
            return self.boot.handle_grub_edit(line)
        if self.boot.phase == "grub_rescue":
            return self.boot.handle_grub_rescue(line)
        if self.boot.phase in ("booting", "initramfs", "panic", "mbr"):
            if self.boot.initramfs_fixed or self.boot.mbr_fixed or self.boot.kernel_fixed:
                return self.boot.start_boot()
            return "System halted — fix boot issue then reboot"
        if self.boot.phase == "login":
            return self.boot.handle_login(line)
        if self.boot.phase == "emergency":
            return self.boot.handle_login(line)
        if self.boot.phase == "password_wait":
            if not self.boot.verify_password(line):
                self.boot.phase = "login" if self.boot.issue != "fstab" else "emergency"
                self.boot.username = ""
                return "\r\nLogin incorrect\r\nrhel-sim login: "
            self.boot.logged_in = True
            if self.boot.phase == "password_wait" and self.boot.issue == "fstab":
                self.boot.phase = "emergency_shell"
                self.shell.state.emergency_mode = True
                self.shell.state.set_prompt_user(self.boot.username or "root")
                self._sync_boot_to_state()
                return self.boot.complete_emergency_login()
            self.boot.phase = "shell"
            self.shell.state.set_prompt_user(self.boot.username or "root")
            self._sync_boot_to_state()
            return self.boot.complete_login()
        return ""
