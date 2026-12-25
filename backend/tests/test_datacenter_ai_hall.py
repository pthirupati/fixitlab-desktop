"""AI GPU hall: parts, cables, plant, switch and storage changes show up in the BMC and the shells, the
vendor replacement process is enforced, and the graded floor never moves."""
import threading
import time
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_ai_hall as hall_mod
from apps.vmware_sim import datacenter_engine as dc

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-ai-hall"}}
BMC = "ipmitool -I lanplus -H 10.40.1.11 -U admin -P 'admin@bmc' "


@override_settings(CACHES=LOCMEM)
class AiHallTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.clock = 1_000.0
        patcher = mock.patch.object(hall_mod, "now", lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def act(self, action, ok=True, **payload):
        if ok and action == "aihall_part" and payload.get("op") == "remove":
            # A part is only pulled under a change record; opening a second one is refused and harmless.
            dc.apply_action(self.sid, "aihall_change", {"server": payload["server"], "op": "open"})
        res = dc.apply_action(self.sid, action, payload)
        self.assertEqual(res.get("ok"), ok, f"{action} {payload}: {res}")
        return res

    def sh(self, line, host=""):
        res = self.act("aihall_exec", line=line, host=host)
        return res["output"], res["host"]

    def hall(self):
        return dc.get_state(self.sid)["state"]["ai_hall"]

    def device(self, did):
        return next(d for d in self.hall()["devices"] if d["id"] == did)

    def issues(self, did=None):
        return [i["text"] for i in self.hall()["issues"] if did is None or i["device"] == did]

    def cold_swap(self, device, part):
        self.act("aihall_power", server=device, op="off")
        for i in range(6):
            if any(c["id"] == f"psu{i}" for c in self.device(device)["cables"]):
                self.act("aihall_cable", server=device, cable=f"psu{i}", connected=False)
        self.act("aihall_lid", server=device, open=True)
        self.act("aihall_esd", on=True)
        self.act("aihall_part", server=device, part=part, op="remove")

    def restore_power(self, device):
        self.act("aihall_lid", server=device, open=False)
        for cable in self.device(device)["cables"]:
            if cable["type"] == "power":
                self.act("aihall_cable", server=device, cable=cable["id"], connected=True)
        self.act("aihall_power", server=device, op="on")

    def test_the_shift_opens_healthy_apart_from_the_four_faults(self):
        self.assertEqual({i["device"] for i in self.hall()["issues"]}, {"dgx-01", "xe-01", "amd-01", "nas-01"})
        down = [(d["id"], c["id"]) for d in self.hall()["devices"] for c in d["cables"] if not c["link"]]
        self.assertEqual(down, [("amd-01", "ib1")])
        self.assertTrue(self.hall()["wan_up"])
        self.assertIn("3 received", self.sh("ping 8.8.8.8")[0])

    def test_gpu_replacement_goes_through_diagnosis_case_dock_and_closure(self):
        out, host = self.sh("ssh root@10.40.0.11")
        self.assertEqual(host, "dgx-01")
        self.assertIn("Unable to determine the device handle", self.sh("nvidia-smi", host)[0])
        self.assertIn("Xid", self.sh("dmesg | grep -i xid", host)[0])
        self.assertIn("GPU 3: FAIL", self.sh("dcgmi diag -r 1", host)[0])

        ticket = {"op": "open", "device": "dgx-01", "part": "gpu3"}
        self.assertIn("support bundle", self.act("aihall_ticket", ok=False, vendor="NVIDIA", **ticket)["error"])
        self.sh("nvidia-bug-report.sh", host)
        self.assertIn("rejects", self.act("aihall_ticket", ok=False, vendor="Dell", **ticket)["error"])
        self.act("aihall_ticket", ok=False, vendor="NVIDIA", op="open", device="dgx-01", part="gpu0")
        self.act("aihall_ticket", vendor="NVIDIA", **ticket)
        case = self.hall()["tickets"][0]["id"]
        self.assertIn("not arrived", self.act("aihall_ticket", ok=False, op="receive", ticket=case)["error"])

        self.sh("scontrol update nodename=dgx-01 state=drain reason=rma")
        self.cold_swap("dgx-01", "gpu3")
        self.assertIn("No NVIDIA spare", self.act("aihall_part", ok=False, server="dgx-01", part="gpu3", op="install")["error"])
        self.clock += hall_mod.SHIP_SECONDS + 1
        self.act("aihall_tick")
        self.assertEqual(self.hall()["tickets"][0]["status"], "at-dock")
        self.act("aihall_ticket", op="receive", ticket=case)
        self.act("aihall_part", server="dgx-01", part="gpu3", op="install")
        self.assertIn("Verification failed", self.act("aihall_ticket", ok=False, op="verify", ticket=case)["error"])
        self.restore_power("dgx-01")
        self.assertEqual(self.sh("nvidia-smi -L | grep -c GPU-", "dgx-01")[0], "8")
        self.act("aihall_ticket", ok=False, op="close", ticket=case)
        self.act("aihall_ticket", op="verify", ticket=case)
        self.assertIn("Return", self.act("aihall_ticket", ok=False, op="close", ticket=case)["error"])
        self.act("aihall_ticket", op="return", ticket=case)
        before = self.hall()["score"]
        self.act("aihall_ticket", op="close", ticket=case)
        self.assertEqual(self.hall()["score"], before + 100)
        self.assertTrue(all(self.hall()["tickets"][0]["steps"].values()))

    def test_stock_spares_fix_the_other_opening_faults(self):
        self.act("aihall_cable", server="xe-01", cable="psu2", connected=False)
        self.act("aihall_part", server="xe-01", part="psu2", op="remove")
        self.act("aihall_part", server="xe-01", part="psu2", op="install")
        self.act("aihall_cable", server="xe-01", cable="psu2", connected=True)
        self.act("aihall_cable", server="amd-01", cable="ib1", connected=True)
        self.act("aihall_part", server="nas-01", part="drive7", op="remove")
        self.act("aihall_part", server="nas-01", part="drive7", op="install")
        self.assertIn("REBUILDING", self.sh("show pools", "nas-01")[0])
        self.clock += hall_mod.REBUILD_SECONDS + 1
        self.assertIn("OPTIMAL", self.sh("show pools", "nas-01")[0])
        self.assertEqual({i["device"] for i in self.hall()["issues"]}, {"dgx-01"})

    def test_refitting_a_healthy_part_needs_no_vendor_and_earns_nothing_twice(self):
        self.act("aihall_part", server="xe-01", part="drive3", op="remove")
        self.act("aihall_part", server="xe-01", part="drive3", op="install")
        score = self.hall()["score"]
        for _ in range(3):
            self.act("aihall_part", server="xe-01", part="drive3", op="remove")
            self.act("aihall_part", server="xe-01", part="drive3", op="install")
        self.assertEqual(self.hall()["score"], score)

    def test_cold_parts_need_the_server_dead_the_lid_open_and_a_strap(self):
        self.act("aihall_part", ok=False, server="xe-01", part="gpu0", op="remove")
        self.act("aihall_power", server="xe-01", op="off")
        self.assertIn("standby power", self.act("aihall_part", ok=False, server="xe-01", part="gpu0", op="remove")["error"])
        for i in range(6):
            self.act("aihall_cable", server="xe-01", cable=f"psu{i}", connected=False)
        self.act("aihall_lid", server="xe-01", open=True)
        self.assertIn("ESD", self.act("aihall_part", ok=False, server="xe-01", part="gpu0", op="remove")["error"])
        self.act("aihall_esd", on=True)
        self.act("aihall_part", server="xe-01", part="gpu0", op="remove")
        self.restore_power("xe-01")
        self.assertEqual(self.sh("lspci | grep -c H100", "xe-01")[0], "7")

    def test_cables_and_interfaces_drive_link_state(self):
        self.act("aihall_cable", server="dgx-01", cable="ib0", connected=False)
        self.assertIn("State: Down", self.sh("ibstat", "dgx-01")[0])
        self.act("aihall_cable", server="dgx-01", cable="eno1", connected=False)
        _, host = self.sh("hostname", "dgx-01")
        self.assertEqual(host, "workstation")
        self.assertIn("100% packet loss", self.sh("ping 10.40.0.11")[0])
        self.assertIn("No route", self.sh("ssh 10.40.0.11")[0])
        self.assertIn("System Power         : on", self.sh(BMC + "chassis status")[0])

    def test_switch_config_is_applied_and_lost_on_reload_unless_saved(self):
        port = next(c["to_port"] for c in self.device("r760-01")["cables"] if c["id"] == "eno1")
        _, host = self.sh("ssh admin@leaf-eth-01")
        _, host = self.sh("configure terminal", host)
        _, host = self.sh(f"interface {port}", host)
        self.assertEqual(host, f"leaf-eth-01(config-if {port})")
        self.sh("switchport access vlan 99", host)
        self.assertIn("No route", self.sh("ssh 10.40.0.21")[0])
        self.assertIn(f"port {port} is in VLAN 99, expected 40", self.issues("leaf-eth-01"))
        self.sh("switchport access vlan 40", host)
        self.sh("shutdown", host)
        self.assertIn("disabled", self.sh("show interfaces status", "leaf-eth-01")[0])
        self.sh("reload", "leaf-eth-01")
        self.assertEqual(self.issues("leaf-eth-01"), [])

    def test_router_route_controls_outside_reachability(self):
        _, host = self.sh("conf t", "rtr-01")
        self.sh("no ip route 0.0.0.0/0", host)
        self.assertIn("100% packet loss", self.sh("ping 8.8.8.8")[0])
        self.sh("ip route 0.0.0.0/0 203.0.113.1", host)
        self.assertIn("3 received", self.sh("ping 8.8.8.8")[0])

    def test_storage_and_backup_commands_change_state(self):
        self.sh("volume create logs 5", "nas-01")
        self.assertIn("logs", self.sh("show volumes", "nas-01")[0])
        self.assertIn("checksums verified", self.sh("job restore datasets-nightly", "bak-01")[0])
        self.act("aihall_power", server="nas-01", op="off")
        self.assertIn("unreachable", self.sh("job run datasets-nightly", "bak-01")[0])

    def test_a_downed_management_port_is_recovered_by_a_power_cycle(self):
        _, host = self.sh("ssh 10.40.0.11")
        _, host = self.sh("ip link set eno1 down", host)
        self.assertEqual(host, "workstation")
        self.assertIn("No route", self.sh("ssh 10.40.0.11")[0])
        self.sh(BMC + "chassis power cycle")
        self.assertEqual(self.sh("ssh 10.40.0.11")[1], "dgx-01")

    def test_bmc_needs_credentials_and_controls_power(self):
        self.assertIn("Unable to establish", self.sh(BMC.replace("admin@bmc", "wrong") + "sel list")[0])
        self.assertIn("fallen off the bus", self.sh(BMC + "sel list")[0])
        self.sh(BMC + "chassis power off")
        self.assertEqual(self.device("dgx-01")["status"], "off")

    def test_plant_failures_reach_the_servers(self):
        self.act("aihall_plant", unit="UTILITY", on=False)
        self.assertTrue(self.hall()["generator_running"])
        self.assertEqual(self.device("dgx-02")["status"], "up")
        self.act("aihall_plant", unit="CRAC-1", on=False)
        self.act("aihall_plant", unit="CRAC-2", on=False)
        self.assertTrue(self.device("dgx-02")["throttling"])
        self.act("aihall_plant", unit="CRAC-1", on=True)
        self.act("aihall_plant", unit="UPS-A", on=False)
        # DGX needs 4 of 6 supplies and loses 3; the Dell needs 3 and rides through on the other feed.
        self.assertEqual(self.device("dgx-02")["status"], "off")
        self.assertEqual(self.device("xe-02")["status"], "up")

    def test_every_injected_fault_shows_up_as_an_issue(self):
        for name in hall_mod.FAULTS:
            hall = hall_mod.new_hall()
            hall_mod.apply(hall, "aihall_reset", {})
            before = len(hall_mod.issues(hall))
            if hall_mod.inject(hall, name):
                self.assertGreater(len(hall_mod.issues(hall)), before, name)

    def test_two_requests_at_once_do_not_undo_each_other(self):
        real = dc._load

        def slow_load(session_id):
            entry = real(session_id)
            time.sleep(0.15)  # hold the loaded copy long enough for the other request to overlap
            return entry

        with mock.patch.object(dc, "_load", slow_load):
            threads = [threading.Thread(target=dc.apply_action, args=(self.sid, action, payload))
                       for action, payload in (("aihall_badge", {}), ("aihall_esd", {"on": True}))]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        hall = self.hall()
        self.assertEqual((hall["badge"], hall["esd"]), (True, True))

    def test_hall_actions_answer_with_the_hall_only(self):
        res = self.act("aihall_badge")
        self.assertTrue(res["ai_hall"]["badge"])
        self.assertNotIn("state", res)

    def test_a_hall_saved_by_the_old_layout_is_rebuilt(self):
        state = {"ai_hall_model": {"servers": []}}
        self.assertEqual(hall_mod.ensure(state)["version"], hall_mod.VERSION)
        self.assertIs(hall_mod.ensure(state), state["ai_hall_model"])

    def test_the_graded_floor_is_untouched(self):
        before = dc.lab_task_results(self.sid, "dc-dimm-ecc-replace")
        for unit in ("UPS-A", "UPS-B", "CRAC-1"):
            self.act("aihall_plant", unit=unit, on=False)
        self.assertEqual(dc.lab_task_results(self.sid, "dc-dimm-ecc-replace"), before)

    def full_case(self, device, part, vendor, remove, refit):
        """Bundle, case, dock, swap (callbacks take the machine apart and back), verify, return, close."""
        self.act("aihall_diag", server=device)
        self.act("aihall_ticket", op="open", device=device, part=part, vendor=vendor)
        case = self.hall()["tickets"][-1]["id"]
        self.clock += hall_mod.SHIP_SECONDS + 1
        self.act("aihall_ticket", op="receive", ticket=case)
        remove()
        self.act("aihall_part", server=device, part=part, op="install")
        refit()
        self.act("aihall_ticket", op="verify", ticket=case)
        self.act("aihall_ticket", op="return", ticket=case)
        self.act("aihall_ticket", op="close", ticket=case)

    def inject(self, name):
        entry = dc._load(self.sid)
        self.assertTrue(hall_mod.inject(entry["state"]["ai_hall_model"], name))
        dc._save(self.sid, entry)

    def test_a_system_board_swap_leaves_the_bmc_to_be_configured(self):
        self.inject("board-r760")
        self.assertEqual(self.device("r760-01")["status"], "post-failed")

        def remove():
            self.cold_swap("r760-01", "board0")

        def refit():
            self.restore_power("r760-01")
            self.assertIn("BMC network is not configured", self.issues("r760-01"))
            self.assertIn("Unable to establish", self.sh(BMC.replace(".11 ", ".21 ") + "sel list")[0])
            self.assertIn("0.0.0.0", self.sh("ipmitool lan print 1", "r760-01")[0])
            self.sh("ipmitool lan set 1 ipsrc static", "r760-01")
            self.sh("ipmitool lan set 1 ipaddr 10.40.1.21", "r760-01")

        self.full_case("r760-01", "board0", "Dell", remove, refit)
        self.assertEqual(self.issues("r760-01"), [])

    def test_a_rail_swap_needs_the_chassis_out_of_the_rack(self):
        self.inject("rail-xe")

        def remove():
            self.assertIn("out of the rack before", self.act("aihall_part", ok=False, server="xe-02", part="rail0", op="remove")["error"])
            self.assertIn("Power xe-02 off", self.act("aihall_rack", ok=False, server="xe-02", racked=False)["error"])
            self.act("aihall_power", server="xe-02", op="off")
            self.assertIn("Unplug every rear cable", self.act("aihall_rack", ok=False, server="xe-02", racked=False)["error"])
            self.act("aihall_cable", server="xe-02", cable="all", connected=False)
            self.act("aihall_rack", server="xe-02", racked=False)
            self.assertIn("back in the rack", self.act("aihall_cable", ok=False, server="xe-02", cable="all", connected=True)["error"])
            self.assertIn("fit a good left rail", self.act("aihall_rack", ok=False, server="xe-02", racked=True)["error"])
            self.act("aihall_part", server="xe-02", part="rail0", op="remove")

        def refit():
            self.act("aihall_rack", server="xe-02", racked=True)
            self.act("aihall_cable", server="xe-02", cable="all", connected=True)
            self.act("aihall_power", server="xe-02", op="on")

        self.full_case("xe-02", "rail0", "Dell", remove, refit)
        self.assertEqual(self.issues("xe-02"), [])

    def test_a_cable_arm_is_swapped_from_the_shelf_with_the_server_running(self):
        self.inject("cma-hpe")
        self.act("aihall_part", server="hpe-01", part="cma0", op="remove")
        self.act("aihall_part", server="hpe-01", part="cma0", op="install")
        self.assertEqual(self.device("hpe-01")["status"], "up")
        self.assertEqual(self.issues("hpe-01"), [])

    def test_hpe_and_amd_cases_close_end_to_end(self):
        for fault, device, part, vendor in (("dimm-hpe", "hpe-01", "dimm-C2", "HPE"), ("gpu-amd", "amd-01", "gpu5", "AMD")):
            self.inject(fault)
            self.act("aihall_cable", server="amd-01", cable="ib1", connected=True)
            self.full_case(device, part, vendor, lambda d=device, p=part: self.cold_swap(d, p),
                           lambda d=device: self.restore_power(d))
            self.assertEqual(self.issues(device), [])

    def test_the_bmc_can_be_set_from_the_crash_cart_without_a_network(self):
        self.act("aihall_part", ok=False, server="r760-01", part="board0", op="remove")
        self.cold_swap("r760-01", "board0")
        self.act("aihall_part", server="r760-01", part="board0", op="install")
        self.assertIn("no power", self.act("aihall_bmc", ok=False, server="r760-01")["error"])
        self.restore_power("r760-01")
        self.act("aihall_cable", server="r760-01", cable="eno1", connected=False)
        self.assertFalse(self.device("r760-01")["bmc_configured"])
        self.act("aihall_bmc", server="r760-01")
        self.assertTrue(self.device("r760-01")["bmc_reachable"])

    def test_switches_have_no_rails(self):
        self.assertIn("fixed-mount", self.act("aihall_rack", ok=False, server="leaf-ib-01", racked=False)["error"])

    def test_linux_tools_answer_in_their_usual_formats(self):
        out = self.sh("nvidia-smi --query-gpu=index,temperature.gpu,power.limit --format=csv,noheader,nounits", "dgx-02")[0]
        self.assertEqual(len(out.splitlines()), 8)
        self.assertRegex(out.splitlines()[0], r"^0, \d+, 700\.00$")
        self.assertIn("is not a valid field", self.sh("nvidia-smi --query-gpu=nope --format=csv", "dgx-02")[0])
        self.assertIn("NVSMI LOG", self.sh("nvidia-smi -q -d TEMPERATURE", "dgx-02")[0])
        self.assertIn("NV18", self.sh("nvidia-smi topo -m", "dgx-02")[0])
        self.assertIn("ROCm System Management Interface", self.sh("rocm-smi --showtemp", "amd-01")[0])
        for line, expect in (("nvme list", "/dev/nvme0n1"), ("smartctl -a /dev/nvme0n1", "PASSED"), ("ethtool eno1", "Speed: 25000Mb/s"),
                             ("ibstatus", "4: ACTIVE"), ("ip -s link show eno1", "RX: bytes"), ("numactl -H", "node distances"),
                             ("dmidecode -t baseboard", "Base Board"), ("uname -a", "GNU/Linux"), ("lsmod", "mlx5_core"),
                             ("ipmitool sdr type fan", "RPM"), ("ipmitool mc info", "IPMI Version")):
            self.assertIn(expect, self.sh(line, "dgx-02")[0], line)
        self.assertIn("Asserted", self.sh("ipmitool sel elist", "dgx-01")[0])
        self.sh("ipmitool chassis identify", "dgx-02")
        self.assertTrue(self.device("dgx-02")["identify"])

    def test_switch_storage_backup_and_scheduler_views(self):
        for host, line, expect in (
                ("leaf-ib-01", "show inventory", "QSFP transceiver"), ("leaf-ib-01", "show interfaces transceiver", "Rx(dBm)"),
                ("leaf-ib-01", "show lldp neighbors", "dgx-01"), ("leaf-eth-01", "show mac address-table", "DYNAMIC"),
                ("leaf-eth-01", "show interfaces counters errors", "FCS-Err"), ("leaf-eth-01", "show spanning-tree", "rstp"),
                ("rtr-01", "show arp", "10.40.2.13"), ("rtr-01", "show ip interface brief", "mgmt0"),
                ("nas-01", "show disks detail", "Wear"), ("nas-01", "show ports", "100GbE"), ("nas-01", "show hosts", "NVMe/TCP"),
                ("nas-01", "show capacity", "Usable"), ("bak-01", "show job datasets-nightly", "Schedule"),
                ("lib-01", "show media", "VolumeTag"), ("", "squeue", "llm-train"), ("", "scontrol show node dgx-02", "gpu:h100:8"),
                ("", "traceroute 8.8.8.8", "rtr-01"), ("", "arp -a", "nas-01")):
            self.assertIn(expect, self.sh(line, host)[0], f"{host}: {line}")
        self.sh("job run datasets-nightly", "bak-01")
        self.assertIn("datasets-nightly", self.sh("show history", "bak-01")[0])
        self.inject("optic-ib")
        self.assertIn("-40.0", self.sh("show interfaces transceiver", "leaf-ib-01")[0])

    def test_shell_refuses_oversized_and_unknown_input(self):
        self.act("aihall_exec", ok=False, line="x" * (hall_mod.MAX_LINE + 1))
        self.assertIn("command not found", self.sh("rm -rf /")[0])
        self.assertIn("command not found", self.sh("rocm-smi", "dgx-01")[0])
        self.assertIn("Invalid input", self.sh("rm -rf /", "leaf-eth-01")[0])
