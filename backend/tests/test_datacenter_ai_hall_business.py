"""AI hall: repair bugs that must stay fixed, power and heat, richer shells, the build-and-grow game and the
graded hall labs (each solved by its reference route)."""
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_ai_colo as colo
from apps.vmware_sim import datacenter_ai_hall as hall_mod
from apps.vmware_sim import datacenter_engine as dc

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-ai-business"}}
LABS = ("dc-aihall-gpu-rma", "dc-aihall-psu-hot-swap", "dc-aihall-bad-cable", "dc-aihall-heatsink",
        "dc-aihall-restore", "dc-aihall-router-failover", "dc-aihall-first-customer")


@override_settings(CACHES=LOCMEM)
class HallCase(SimpleTestCase):
    slug = "dc-dimm-ecc-replace"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.clock = 1_000.0
        patcher = mock.patch.object(hall_mod, "now", lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.start(self.slug)

    def start(self, slug):
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, slug)

    def act(self, action, ok=True, **payload):
        if ok and action == "aihall_part" and payload.get("op") == "remove":
            # A part is only pulled under a change record; opening a second one is refused and harmless.
            dc.apply_action(self.sid, "aihall_change", {"server": payload["server"], "op": "open"})
        res = dc.apply_action(self.sid, action, payload)
        self.assertEqual(res.get("ok"), ok, f"{action} {payload}: {res}")
        return res

    def sh(self, line, host=""):
        res = self.act("aihall_exec", line=line, host=host)
        return res["output"]

    def wait(self, seconds):
        self.clock += seconds
        self.act("aihall_tick")

    def hall(self):
        return dc.get_state(self.sid)["state"]["ai_hall"]

    def device(self, did):
        return next(d for d in self.hall()["devices"] if d["id"] == did)

    def issues(self, did=None):
        return [i["text"] for i in self.hall()["issues"] if did is None or i["device"] == did]

    def inject(self, name):
        entry = dc._load(self.sid)
        self.assertTrue(hall_mod.inject(entry["state"]["ai_hall_model"], name))
        dc._save(self.sid, entry)

    def cords(self, did, connected):
        for cable in self.device(did)["cables"]:
            if cable["type"] == "power":
                self.act("aihall_cable", server=did, cable=cable["id"], connected=connected)

    def take_apart(self, did):
        self.act("aihall_power", server=did, op="off")
        self.cords(did, False)
        self.act("aihall_lid", server=did, open=True)
        self.act("aihall_esd", on=True)

    def put_back(self, did):
        self.act("aihall_lid", server=did, open=False)
        self.cords(did, True)
        self.act("aihall_power", server=did, op="on")

    def part(self, did, pid, op, ok=True, **extra):
        return self.act("aihall_part", ok=ok, server=did, part=pid, op=op, **extra)

    def ticket(self, op, ok=True, **extra):
        return self.act("aihall_ticket", ok=ok, op=op, **extra)

    def open_case(self, did, pid, vendor):
        self.ticket("open", device=did, part=pid, vendor=vendor)
        return self.hall()["tickets"][-1]["id"]


class RepairBugTests(HallCase):
    def test_pulling_the_failed_part_first_no_longer_softlocks_the_repair(self):
        self.take_apart("dgx-01")
        self.part("dgx-01", "gpu3", "remove")
        case = self.open_case("dgx-01", "gpu3", "NVIDIA")  # no bundle: the machine is open and unpowered
        self.wait(hall_mod.SHIP_SECONDS + 1)
        self.ticket("receive", ticket=case)
        self.part("dgx-01", "gpu3", "install")
        self.put_back("dgx-01")
        self.ticket("verify", ticket=case)
        self.ticket("return", ticket=case)
        self.ticket("close", ticket=case)

    def test_a_broken_rail_pulled_before_the_case_can_still_be_replaced(self):
        self.inject("rail-xe")
        self.act("aihall_power", server="xe-02", op="off")
        self.cords("xe-02", False)
        self.act("aihall_cable", server="xe-02", cable="all", connected=False)
        self.act("aihall_rack", server="xe-02", racked=False)
        self.part("xe-02", "rail0", "remove")
        self.open_case("xe-02", "rail0", "Dell")

    def test_a_healthy_removed_part_is_still_no_fault_found(self):
        self.part("xe-01", "drive3", "remove")
        self.assertIn("no fault found", self.ticket("open", ok=False, device="xe-01", part="drive3", vendor="Dell")["error"])

    def test_only_the_matching_model_fits_a_slot(self):
        self.part("nas-01", "drive7", "remove")
        key = next(k for k in self.hall()["stock"] if k.startswith("Dell:drive:3.84TB"))
        wrong = self.part("nas-01", "drive7", "install", ok=False, spare=key)["error"]
        self.assertIn("does not fit", wrong)
        right = next(k for k in self.hall()["stock"] if k.startswith("Dell:drive:7.68TB"))
        self.part("nas-01", "drive7", "install", spare=right)

    def test_a_server_supply_does_not_fit_another_model(self):
        self.act("aihall_cable", server="xe-01", cable="psu2", connected=False)
        self.part("xe-01", "psu2", "remove")
        wrong = next(k for k in self.hall()["stock"] if k.startswith("Dell:psu:1400W"))
        self.assertIn("does not fit", self.part("xe-01", "psu2", "install", ok=False, spare=wrong)["error"])

    def test_utility_loss_runs_the_batteries_until_the_generator_takes_over(self):
        self.act("aihall_plant", unit="UTILITY", on=False)
        self.assertEqual(self.hall()["power_source"], "battery")
        self.wait(hall_mod.GEN_START_SECONDS + 1)
        self.assertEqual(self.hall()["power_source"], "generator")
        self.assertEqual(self.device("dgx-02")["status"], "up")

    def test_utility_and_generator_loss_drains_the_ups_and_drops_the_hall(self):
        self.act("aihall_plant", unit="GENERATOR", on=False)
        self.act("aihall_plant", unit="UTILITY", on=False)
        self.wait(30)
        self.assertLess(self.hall()["battery_s"], hall_mod.UPS_SECONDS)
        self.assertGreater(self.hall()["inlet_c"], 22)
        self.wait(hall_mod.UPS_SECONDS)
        self.assertEqual(self.hall()["power_source"], "dead")
        self.assertTrue(all(d["status"] == "no-power" for d in self.hall()["devices"]))
        self.act("aihall_plant", unit="UTILITY", on=True)
        self.assertEqual(self.device("dgx-02")["status"], "off")  # servers stay off until someone powers them on

    def test_a_server_left_critically_hot_shuts_itself_down(self):
        for unit in ("CRAC-1", "CRAC-2"):
            self.act("aihall_plant", unit=unit, on=False)
        self.inject("dimm-hpe")
        entry = dc._load(self.sid)
        hall_mod._break_part(entry["state"]["ai_hall_model"], "dgx-02", "fan0", "fan failed")
        hall_mod._settle(entry["state"]["ai_hall_model"])
        dc._save(self.sid, entry)
        self.assertEqual(self.device("dgx-02")["status"], "up")
        self.wait(hall_mod.THERMAL_SECONDS + 1)
        self.assertEqual(self.device("dgx-02")["status"], "off")
        self.assertIn("Thermal shutdown", str(self.device("dgx-02")["sel"]))

    def test_amd_machines_run_amd_services_and_tools(self):
        amd = self.device("amd-01")["services"]
        self.assertNotIn("dcgm", amd)
        self.assertFalse([n for n in amd if n.startswith("nvidia")])
        for tool in ("nvidia-smi", "nvidia-bug-report.sh", "dcgmi diag -r 1"):
            self.assertIn("command not found", self.sh(tool, "amd-01"), tool)
        self.assertIn("BDF", self.sh("amd-smi list", "amd-01"))
        self.assertFalse([p for p in self.device("amd-01")["parts"] if p["kind"] == "nvswitch"])
        self.assertEqual(len([p for p in self.device("dgx-01")["parts"] if p["kind"] == "nvswitch"]), 4)


class HardwareAndShellTests(HallCase):
    def test_cpu_comes_out_only_after_its_heatsink(self):
        self.take_apart("r760-02")
        self.assertIn("heatsink", self.part("r760-02", "cpu1", "remove", ok=False)["error"])
        self.part("r760-02", "heatsink1", "remove")
        self.part("r760-02", "cpu1", "remove")

    def test_new_assemblies_have_real_effects(self):
        self.inject("nvswitch-dgx")
        self.assertIn("NVLink fabric: FAIL", self.sh("dcgmi diag -r 1", "dgx-02"))
        self.inject("bmcmod-hpe")
        self.assertFalse(self.device("hpe-01")["bmc_reachable"])

    def test_a_cable_can_be_moved_and_the_vlan_follows_the_port(self):
        ports = {c["to_port"] for d in self.hall()["devices"] for c in d["cables"] if c["to"] == "leaf-eth-01"}
        free = next(f"swp{i}" for i in range(1, 25) if f"swp{i}" not in ports)
        self.assertIn("does not fit", self.act("aihall_cable", ok=False, server="r760-01", cable="eno1",
                                               to="leaf-ib-01", to_port="swp20")["error"])
        self.act("aihall_cable", server="r760-01", cable="eno1", to="leaf-eth-01", to_port=free)
        self.assertIn(f"eno1 is patched into leaf-eth-01 {free}, which is not in VLAN 40", self.issues("r760-01"))
        self.assertIn("No route", self.sh("ssh 10.40.0.21"))

    def test_a_bad_cable_is_replaced_from_stock_or_ordered(self):
        self.inject("cable-bad")
        self.assertIn("Unplug", self.act("aihall_cable", ok=False, server="dgx-02", cable="ib2", op="replace")["error"])
        self.act("aihall_cable", server="dgx-02", cable="ib2", connected=False)
        self.act("aihall_cable", server="dgx-02", cable="ib2", op="replace")
        self.act("aihall_cable", server="dgx-02", cable="ib2", connected=True)
        self.assertEqual(self.issues("dgx-02"), [])
        coins = self.hall()["colo"]["coins"]
        self.act("aihall_order", key="any:cable:infiniband")
        self.assertEqual(self.hall()["colo"]["coins"], coins - hall_mod.ORDER_PRICE["cable"])
        self.wait(hall_mod.ORDER_SECONDS + 1)
        self.assertEqual(self.hall()["stock"]["any:cable:infiniband"], 2)
        self.assertIn("only on an RMA", self.act("aihall_order", ok=False, key="NVIDIA:gpu:x")["error"])

    def test_the_vendor_reviews_before_shipping(self):
        self.act("aihall_diag", server="dgx-01")
        case = self.open_case("dgx-01", "gpu3", "NVIDIA")
        self.assertEqual(self.hall()["tickets"][0]["status"], "triage")
        self.wait(hall_mod.TRIAGE_SECONDS + 1)
        self.assertEqual(self.hall()["tickets"][0]["status"], "shipped")
        self.assertIn("RMA approved", str(self.hall()["tickets"][0]["history"]))
        self.ticket("receive", ok=False, ticket=case)

    def test_the_backup_router_takes_over_when_the_primary_loses_its_carrier(self):
        self.inject("wan-rtr01")
        self.assertTrue(self.hall()["wan_up"])
        self.assertIn("rtr-02", self.sh("traceroute 8.8.8.8"))
        self.assertIn("State: Master", self.sh("show vrrp", "rtr-02"))
        self.sh("router bgp 65001", "rtr-02(config)")
        self.sh("neighbor 203.0.113.1 shutdown", "rtr-02(config-router)")
        self.assertIn("Idle (Admin)", self.sh("show ip bgp summary", "rtr-02"))
        self.assertIn("100% packet loss", self.sh("ping 8.8.8.8"))

    def test_software_and_address_changes_take_effect(self):
        self.sh("apt-get remove nvidia-driver-550", "dgx-02")
        self.assertIn("couldn't communicate", self.sh("nvidia-smi", "dgx-02"))
        self.sh("apt-get install -y nvidia-driver-550", "dgx-02")
        self.assertIn("NVIDIA-SMI 550", self.sh("nvidia-smi", "dgx-02"))
        self.sh("echo nameserver 10.40.0.5 > /etc/resolv.conf", "dgx-02")
        self.assertEqual(self.sh("cat /etc/resolv.conf", "dgx-02"), "nameserver 10.40.0.5")
        self.assertIn("No such file or directory", self.sh("echo x > /etc/../boot/x", "dgx-02"))
        self.sh("systemctl stop sshd", "dgx-02")
        self.assertIn("Connection refused", self.sh("ssh 10.40.0.15"))
        self.act("aihall_power", server="dgx-02", op="cycle")
        self.assertIn("Welcome", self.sh("ssh 10.40.0.15"))
        self.sh("ip addr add 10.40.0.115/24 dev eno1", "dgx-02")
        self.sh("ip addr del 10.40.0.15/24 dev eno1", "dgx-02")
        self.assertIn("timed out", self.sh("ssh 10.40.0.15"))
        self.assertIn("Welcome", self.sh("ssh 10.40.0.115"))

    def test_redfish_and_serial_console(self):
        curl = "curl -k -u admin:admin@bmc https://10.40.1.12/redfish/v1"
        self.assertIn("System.Embedded.1", self.sh(curl + "/Systems"))
        self.assertIn('"PowerState": "On"', self.sh(curl + "/Systems/System.Embedded.1"))
        self.assertIn("401", self.sh("curl https://10.40.1.12/redfish/v1/Systems"))
        self.sh(curl + "/UpdateService/Actions/UpdateService.SimpleUpdate -X POST -d '{\"ImageURI\":\"http://x/idrac-7.20.bin\"}'")
        self.assertIn('"FirmwareVersion": "7.20"', self.sh(curl + "/Managers/System.Embedded.1"))
        self.assertIn("iDRAC", self.sh(curl))
        self.assertIn("login:", self.sh("ipmitool -I lanplus -H 10.40.1.12 -U admin -P 'admin@bmc' sol activate"))

    def test_tape_handling_schedules_and_restoring_a_lost_volume(self):
        self.sh("tape unload 0", "lib-01")
        self.assertIn("no tape loaded", self.sh("job run weekly-offsite", "lib-01"))
        self.sh("tape load 3 1", "lib-01")
        self.assertIn("success", self.sh("job run weekly-offsite", "lib-01"))
        self.sh("job schedule datasets-nightly hourly", "bak-01")
        self.assertIn("Schedule:  hourly", self.sh("show job datasets-nightly", "bak-01"))
        self.inject("vol-lost")
        self.assertIn("job not run", self.sh("job run datasets-nightly", "bak-01"))
        self.assertIn("restored", self.sh("job restore datasets-nightly", "bak-01"))
        self.assertEqual(self.issues("nas-01"), ["Slot 7 has failed"])


class BusinessTests(HallCase):
    def build(self, action, ok=True, **payload):
        return self.act(f"aihall_build_{action}", ok=ok, **payload)

    def biz(self):
        return self.hall()["colo"]

    def order(self, *items):
        for item in items:
            self.build("buy", item=item)
        self.wait(colo.DELIVERY_SECONDS)
        self.build("receive")

    def item(self, kind):
        return next(i for i in self.biz()["items"] if i["item"] == kind)["id"]

    def first_server(self):
        self.order("rack", "switch", "web", "power", "patch", "fibre")
        self.build("rack", bay="A04")
        web, switch = self.item("web"), self.item("switch")
        self.assertIn("Burn", self.build("mount", ok=False, id=web, bay="A04")["error"])
        self.build("burnin", id=web)
        self.wait(colo.BURNIN_SECONDS)
        for did in (switch, web):
            self.build("mount", id=did, bay="A04")
            self.build("cable", id=did, cable="power", feed="A")
            self.build("power", id=did, on=True)
        self.build("cable", id=web, cable="net")
        self.build("cable", id=switch, cable="fibre")
        return web, switch

    def test_buy_rack_cable_power_and_earn(self):
        self.build("mount", ok=False, id=999, bay="A04")
        web, _ = self.first_server()
        self.assertTrue(next(i for i in self.biz()["items"] if i["id"] == web)["online"])
        self.build("accept", contract="bakery")
        before = self.biz()["coins"]
        self.wait(colo.TICK_SECONDS * 4)
        self.assertEqual(self.biz()["coins"], before + 4 * 45)
        self.assertTrue({"rack", "online", "contract"} <= {g["id"] for g in self.biz()["goals"] if g["done"]})

    def test_income_stops_with_the_hall_power_and_is_capped_when_away(self):
        self.first_server()
        self.build("accept", contract="bakery")
        self.act("aihall_plant", unit="UPS-A", on=False)
        before = self.biz()["coins"]
        self.wait(colo.TICK_SECONDS * 3)
        self.assertEqual(self.biz()["coins"], before)
        self.act("aihall_plant", unit="UPS-A", on=True)
        self.wait(colo.TICK_SECONDS * 1000)
        self.assertLessEqual(self.biz()["coins"], before + colo.MAX_TICKS * 45 + 2000)

    def test_an_overloaded_feed_trips_its_breaker(self):
        rich = dc._load(self.sid)
        rich["state"]["ai_hall_model"]["colo"]["coins"] = 20000
        dc._save(self.sid, rich)
        self.order("rack", "gpu", "gpu", "power")
        self.build("rack", bay="B04")
        entry = dc._load(self.sid)
        business = entry["state"]["ai_hall_model"]["colo"]
        ids = [i["id"] for i in business["items"] if i["item"] == "gpu"]
        for i in business["items"]:
            i["state"] = "ready"
        dc._save(self.sid, entry)
        for did in ids:
            self.build("mount", id=did, bay="B04")
            self.build("cable", id=did, cable="power", feed="A")
        self.build("power", id=ids[0], on=True)
        self.assertIn("Breaker tripped", self.build("power", id=ids[1], on=True)["message"])
        self.assertFalse(any(i["on"] for i in self.biz()["items"]))
        self.build("power", ok=False, id=ids[0], on=True)
        self.build("reset_breaker", bay="B04")
        self.build("power", id=ids[0], on=True)

    def test_money_is_checked_and_a_broke_player_is_not_stuck(self):
        entry = dc._load(self.sid)
        entry["state"]["ai_hall_model"]["colo"]["coins"] = 10
        dc._save(self.sid, entry)
        self.assertIn("costs", self.build("buy", ok=False, item="web")["error"])
        self.build("sidejob")
        self.assertEqual(self.biz()["coins"], 10 + colo.SIDE_JOB)

    def test_restarting_the_shift_keeps_the_business(self):
        self.order("rack")
        self.build("rack", bay="A04")
        self.act("aihall_reset")
        self.assertIn("A04", self.biz()["racks"])


class GradedHallLabTests(HallCase):
    """Each hall lab fails untouched and passes by its reference route."""

    def check(self, slug, solve):
        self.start(slug)
        self.assertFalse(dc.validate_datacenter_lab(self.sid, slug)[0])
        self.assertFalse(dc.lab_task_results(self.sid, slug)[-1]["done"])
        self.assertIn("graded", self.act("aihall_fault", ok=False)["error"])
        solve()
        ok, why = dc.validate_datacenter_lab(self.sid, slug)
        self.assertTrue(ok, f"{slug}: {why}")

    def rma(self, did, pid, vendor, during=None):
        self.act("aihall_change", server=did, op="open")
        self.act("aihall_diag", server=did)
        case = self.open_case(did, pid, vendor)
        self.wait(hall_mod.SHIP_SECONDS + 1)
        self.ticket("receive", ticket=case)
        self.sh(f"scontrol update nodename={did} state=drain")
        self.take_apart(did)
        if during:
            during(did)
        self.part(did, pid, "remove")
        self.part(did, pid, "install")
        if during:
            self.act("aihall_loto", server=did, on=False)
        self.put_back(did)
        self.sh(f"scontrol update nodename={did} state=resume")
        self.act("aihall_cmdb", server=did)
        for op in ("verify", "return", "close"):
            self.ticket(op, ticket=case)
        self.act("aihall_change", server=did, op="close")

    def solve(self, slug):
        """The reference route of each hall lab; tools/verify_labs.py drives the same one."""
        def lock(did):
            self.act("aihall_loto", server=did, on=True)
            self.assertIn("locked out", self.act("aihall_cable", ok=False, server=did, cable="psu0", connected=True)["error"])

        if slug == "dc-aihall-gpu-rma":
            self.rma("dgx-01", "gpu3", "NVIDIA")
        elif slug == "dc-aihall-heatsink":
            self.rma("r760-02", "heatsink0", "Dell", lock)
        elif slug == "dc-aihall-psu-hot-swap":
            self.act("aihall_cable", server="xe-01", cable="psu2", connected=False)
            self.part("xe-01", "psu2", "remove")
            self.part("xe-01", "psu2", "install")
            self.act("aihall_cable", server="xe-01", cable="psu2", connected=True)
            self.act("aihall_cmdb", server="xe-01")
        elif slug == "dc-aihall-bad-cable":
            self.sh("diagbundle", "dgx-02")
            self.act("aihall_cable", server="dgx-02", cable="ib2", connected=False)
            self.act("aihall_cable", server="dgx-02", cable="ib2", op="replace")
            self.act("aihall_cable", server="dgx-02", cable="ib2", connected=True)
        elif slug == "dc-aihall-restore":
            self.sh("job restore datasets-nightly", "bak-01")
            self.sh("snapshot create datasets", "nas-01")
            self.sh("job run datasets-nightly", "bak-01")
        elif slug == "dc-aihall-router-failover":
            self.sh("show tech", "rtr-01")
            self.act("aihall_cable", server="rtr-01", cable="wan0", connected=True)
        elif slug == "dc-aihall-first-customer":
            BusinessTests.first_server(self)
            self.act("aihall_build_accept", contract="bakery")
        else:
            raise KeyError(slug)

    def test_gpu_rma(self):
        self.check("dc-aihall-gpu-rma", lambda: self.solve("dc-aihall-gpu-rma"))

    def test_heatsink(self):
        self.check("dc-aihall-heatsink", lambda: self.solve("dc-aihall-heatsink"))

    def test_psu_hot_swap(self):
        self.check("dc-aihall-psu-hot-swap", lambda: self.solve("dc-aihall-psu-hot-swap"))

    def test_bad_cable(self):
        self.check("dc-aihall-bad-cable", lambda: self.solve("dc-aihall-bad-cable"))

    def test_restore(self):
        self.check("dc-aihall-restore", lambda: self.solve("dc-aihall-restore"))

    def test_router_failover(self):
        self.check("dc-aihall-router-failover", lambda: self.solve("dc-aihall-router-failover"))

    def test_first_customer(self):
        self.check("dc-aihall-first-customer", lambda: self.solve("dc-aihall-first-customer"))

    build = BusinessTests.build
    biz = BusinessTests.biz
    order = BusinessTests.order
    item = BusinessTests.item

    def test_a_graded_reset_replants_the_lab_fault_only(self):
        self.start("dc-aihall-bad-cable")
        res = self.act("aihall_reset")
        self.assertEqual({i["device"] for i in res["ai_hall"]["issues"]}, {"dgx-02"})
        self.assertEqual(res["lab"]["total"], 3)
        self.assertEqual(set(LABS), {s for s in LABS if dc.lab_task_results(self.sid, s) is not None})


class SharedPlantTests(HallCase):
    """The floor console and the hall are one site: utility, generator and CRACs are the same equipment."""

    def floor(self):
        return dc.get_state(self.sid)["state"]

    def test_a_utility_failure_on_the_floor_reaches_the_hall(self):
        self.start("free-roam-datacenter")
        self.act("dr_ops", op="utility_fail")
        self.assertFalse(self.floor()["ai_hall"]["utility"])
        self.act("dr_ops", op="restore_utility")
        self.assertTrue(self.floor()["ai_hall"]["utility"])

    def test_a_crac_switched_off_in_the_hall_shows_on_the_floor(self):
        self.start("free-roam-datacenter")
        self.act("aihall_plant", unit="CRAC-1", on=False)
        self.assertEqual(next(c for c in self.floor()["cooling"] if c["id"] == "CRAC-1")["status"], "failed")

    def test_a_graded_floor_is_not_changed_from_the_hall(self):
        self.act("aihall_plant", unit="CRAC-1", on=False)
        self.assertEqual(next(c for c in self.floor()["cooling"] if c["id"] == "CRAC-1")["status"], "running")
