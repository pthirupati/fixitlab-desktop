"""Dell-style field-support workflow and the dc2-* labs: every result is computed from the twin state, a case cannot be
advanced out of order, one-click shortcuts are refused, and each lab passes only with its own documented fix."""

import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl
from apps.vmware_sim import dc_support_actions as act
from apps.vmware_sim import dc_support_model as m

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-support"}}

WEB1, WEB2, DB, STORE, APP, EDGE = ("srv-r01-u12", "srv-r01-u14", "srv-r02-u10", "srv-r04-u06", "srv-r05-u10", "srv-r06-u08")
PSU, DIMM, DRIVE, FAN, CHAIN, NICFW, TRIAGE, CART, AUDIT, CMDB = (
    "dc2-support-psu-case", "dc2-support-dimm-case", "dc2-support-drive-case", "dc2-support-fan-case",
    "dc2-fw-bios-prereq-chain", "dc2-fw-nic-after-swap", "dc2-epsa-triage", "dc2-idrac-crash-cart-ip",
    "dc2-idrac-mgmt-audit", "dc2-cmdb-swap-reconcile")
SLUGS = [PSU, DIMM, DRIVE, FAN, CHAIN, NICFW, TRIAGE, CART, AUDIT, CMDB]
BYSTANDER = {PSU: WEB1, DIMM: WEB2, DRIVE: WEB1, FAN: WEB2, CHAIN: WEB1, NICFW: WEB2, TRIAGE: WEB2, CART: WEB1, AUDIT: WEB2, CMDB: WEB1}


@override_settings(CACHES=LOCMEM)
class Base(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        dc.get_state(sid, slug)
        return sid

    def st(self, sid):
        return dc._load(sid)["state"]

    def srv(self, sid, asset):
        return dl.server(self.st(sid), asset)

    def act(self, sid, action, payload=None, ok=True):
        res = dc.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def refused(self, sid, action, payload, *needles):
        res = self.act(sid, action, payload, ok=False)
        self.assertFalse(res.get("ok"), f"{action} {payload} should have been refused: {res}")
        for n in needles:
            self.assertIn(n, res.get("error", ""))
        return res

    def done(self, sid, slug):
        return [t["done"] for t in dc.lab_task_results(sid, slug)]

    def passed(self, sid, slug):
        return dc.validate_datacenter_lab(sid, slug)


# ── fixes: generators yielding (action, payload), evaluated lazily so they can read live state ──

def login(asset):
    return ("bmc_login", {"asset_id": asset, "username": "root", "password": "calvin"})


class Fixes:
    def __init__(self, t, sid):
        self.t, self.sid = t, sid

    def tag(self, asset):
        return self.t.srv(self.sid, asset)["service_tag"]

    def case(self, asset):
        return next(c for c in self.t.st(self.sid)["support"]["cases"] if c["asset_id"] == asset)

    def serial(self, asset, pid):
        return m.ensure_parts(self.t.srv(self.sid, asset))[pid]["serial"]

    def spine(self, asset, symptom, pid, suite, between_receive_and_pre=(), between_pre_and_replace=(), after_replace=(), epsa_after=None):
        yield ("support_run_epsa", {"asset_id": asset, "suite": suite})
        yield ("support_open_case", {"asset_id": asset, "service_tag": self.tag(asset), "symptom": symptom})
        yield ("support_attach_diagnostics", {"case_id": self.case(asset)["id"]})
        yield ("support_dispatch_part", {"case_id": self.case(asset)["id"], "part_id": pid})
        yield ("support_receive_part", {"case_id": self.case(asset)["id"], "serial": self.case(asset)["dispatch"]["ship_serial"]})
        yield from between_receive_and_pre
        yield ("support_prechecks", {"case_id": self.case(asset)["id"], "service_tag": self.tag(asset)})
        yield from between_pre_and_replace
        yield ("support_replace_part", {"case_id": self.case(asset)["id"], "part_id": pid, "removed_serial": self.serial(asset, pid)})
        yield from after_replace
        yield ("support_run_epsa", {"asset_id": asset, "suite": epsa_after or suite})
        yield login(asset)
        yield ("support_clear_sel", {"asset_id": asset})
        yield ("support_postchecks", {"case_id": self.case(asset)["id"]})
        yield ("support_cmdb_sync", {"asset_id": asset})
        yield ("support_close_case", {"case_id": self.case(asset)["id"], "resolution": f"Replaced {pid} under the case; post-checks passed"})

    def fix(self, slug):
        return getattr(self, "fix_" + slug.replace("dc2-", "").replace("-", "_"))()

    def fix_support_psu_case(self):
        yield from self.spine(WEB2, "psu_failure", "PSU2", "Power")

    def fix_support_dimm_case(self):
        yield from self.spine(
            DB, "memory_ecc", "C2", "Memory",
            between_receive_and_pre=[("bmc_power", {"asset_id": DB, "mode": "off"})],
            between_pre_and_replace=[("service_mode_action", {"asset_id": DB, "op": "extend_rails"}),
                                     ("service_mode_action", {"asset_id": DB, "op": "open_cover"})],
            after_replace=[("service_mode_action", {"asset_id": DB, "op": "close_cover"}),
                           ("service_mode_action", {"asset_id": DB, "op": "retract_rails"}),
                           ("bmc_power", {"asset_id": DB, "mode": "on"}), ("bios_run_post", {"asset_id": DB})])

    def fix_support_drive_case(self):
        yield from self.spine(STORE, "drive_failure", "PD3", "Storage",
                              after_replace=[("live_tick", {})] * 8)

    def fix_support_fan_case(self):
        yield from self.spine(APP, "fan_failure", "FAN3", "Thermal", epsa_after="Thermal")

    def fix_fw_bios_prereq_chain(self):
        yield login(EDGE)
        yield ("support_update_firmware", {"asset_id": EDGE, "component": "BMC", "version": "6.10.30.00", "method": "idrac"})
        yield login(EDGE)
        yield ("support_update_firmware", {"asset_id": EDGE, "component": "BIOS", "version": "2.14.0", "method": "idrac"})
        yield ("bios_run_post", {"asset_id": EDGE})

    def fix_fw_nic_after_swap(self):
        yield ("support_run_epsa", {"asset_id": WEB1, "suite": "Network"})
        yield login(WEB1)
        yield ("support_update_firmware", {"asset_id": WEB1, "component": "NIC", "version": "22.31.6", "method": "idrac"})
        yield ("support_run_epsa", {"asset_id": WEB1, "suite": "Network"})
        yield ("support_cmdb_sync", {"asset_id": WEB1})

    def fix_epsa_triage(self):
        for a in (WEB1, APP, EDGE):
            yield ("support_run_epsa", {"asset_id": a, "suite": "Quick"})
        yield ("support_open_case", {"asset_id": APP, "service_tag": self.tag(APP), "symptom": "memory_ecc"})
        yield ("support_attach_diagnostics", {"case_id": self.case(APP)["id"]})
        yield ("support_dispatch_part", {"case_id": self.case(APP)["id"], "part_id": "A1"})

    def fix_idrac_crash_cart_ip(self):
        yield ("support_crash_cart", {"asset_id": STORE, "op": "connect"})
        yield ("bmc_update_network", {"asset_id": STORE, "ipv4": "10.90.0.57", "netmask": "255.255.255.0", "gateway": "10.90.0.1", "vlan": 90})
        yield ("support_bmc_probe", {"asset_id": STORE})

    def fix_idrac_mgmt_audit(self):
        for a in (WEB1, APP, EDGE, DB):
            yield ("support_bmc_probe", {"asset_id": a})
        yield ("support_crash_cart", {"asset_id": WEB1, "op": "connect"})
        yield ("support_idrac_settings", {"asset_id": WEB1, "vlan": 90})
        yield ("support_crash_cart", {"asset_id": APP, "op": "connect"})
        yield ("support_idrac_settings", {"asset_id": APP, "ipv4": "10.90.0.42"})
        yield ("support_crash_cart", {"asset_id": DB, "op": "connect"})
        yield ("support_bmc_reset", {"asset_id": DB})
        for a in (WEB1, APP, EDGE, DB):
            yield ("support_bmc_probe", {"asset_id": a})

    def fix_cmdb_swap_reconcile(self):
        yield ("support_cmdb_audit", {})
        yield ("support_crash_cart", {"asset_id": EDGE, "op": "connect"})
        yield ("support_idrac_settings", {"asset_id": EDGE, "vlan": 90})
        for a in (WEB2, APP, EDGE):
            yield ("support_cmdb_sync", {"asset_id": a})
        yield ("support_cmdb_sync", {"asset_id": WEB1, "confirm_removed": True})


class LabTests(Base):
    def test_registered_with_constraints_limits_and_tasks(self):
        dl._load_families()
        for slug in SLUGS:
            lab = dl.LABS[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(any("not Dell" in x or "model" in x for x in lab["limitations"]), slug)

    def test_untouched_fails_with_reason_and_last_task_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.passed(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                done = self.done(sid, slug)
                self.assertFalse(done[-1])
                self.assertFalse(any(done), f"{slug} has a task already true at the start: {done}")

    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                steps = list(Fixes(self, sid).fix(slug)) if False else None
                fx = Fixes(self, sid)
                n = 0
                for action, payload in fx.fix(slug):
                    self.assertFalse(self.passed(sid, slug)[0], f"{slug} passed before step {n} ({action})")
                    self.act(sid, action, payload)
                    n += 1
                ok, why = self.passed(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")
                self.assertTrue(all(self.done(sid, slug)))
                del steps

    def test_other_labs_fixes_do_not_pass(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    fx = Fixes(self, sid)
                    try:
                        for action, payload in fx.fix(other):
                            self.act(sid, action, payload, ok=False)
                    except (StopIteration, KeyError, TypeError):
                        pass  # the other fix refers to a case/part this lab does not have
                    self.assertFalse(self.passed(sid, slug)[0])

    def test_collateral_damage_fails_the_constraint(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for action, payload in Fixes(self, sid).fix(slug):
                    self.act(sid, action, payload)
                self.assertTrue(self.passed(sid, slug)[0])
                self.act(sid, "bmc_power", {"asset_id": BYSTANDER[slug], "mode": "off"})
                ok, why = self.passed(sid, slug)
                self.assertFalse(ok)
                self.assertIn("powered", why)

    def test_one_click_tools_refused_in_every_support_lab(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for action, payload in [("clear_failure", {}), ("inject_failure", {"preset": "psu_failure"}),
                                        ("replace_psu", {"asset_id": WEB2}), ("replace_fan", {"asset_id": APP}),
                                        ("replace_disk", {"asset_id": STORE}), ("replace_dimm_slot", {"asset_id": DB, "slot_id": "C2"}),
                                        ("update_firmware", {"asset_id": EDGE, "version": "9.9.9"}),
                                        ("bios_flash", {"asset_id": EDGE, "version": "2.14.0"}),
                                        ("bmc_flash_target", {"asset_id": EDGE, "target": "BMC", "version": "next"}),
                                        ("open_vendor_ticket", {"asset_id": WEB2}), ("resolve_vendor_ticket", {"ticket_id": "x"}),
                                        ("service_mode_action", {"asset_id": WEB2, "op": "hotswap_psu", "psu_id": "PSU2"})]:
                    self.assertFalse(self.act(sid, action, payload, ok=False).get("ok"), action)
                self.assertFalse(self.passed(sid, slug)[0])
                srv = self.srv(sid, WEB2)
                if slug != PSU:
                    self.assertEqual(m.part_health(srv, m.ensure_parts(srv)["PSU2"])[0], "healthy")
                else:
                    self.assertEqual(m.part_health(srv, m.ensure_parts(srv)["PSU2"])[0], "failed")


class ReplayTests(Base):
    def test_replaying_the_twin_journal_repairs_nothing_in_any_support_lab(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.act(sid, "login", {"user": "t"})
                self.act(sid, "service_mode_action", {"asset_id": WEB2, "op": "extend_rails"})
                self.assertTrue(self.act(sid, "replay_twin_journal", {}).get("ok"))
                self.assertFalse(self.passed(sid, slug)[0])
                self.assertTrue(self.st(sid).get("support_graded"))


class CaseLifecycleTests(Base):
    def setUp(self):
        super().setUp()
        self.sid = self.start(PSU)
        self.fx = Fixes(self, self.sid)
        self.tag = self.fx.tag(WEB2)

    def open(self):
        return self.act(self.sid, "support_open_case", {"asset_id": WEB2, "service_tag": self.tag, "symptom": "psu_failure"})["case"]

    def test_out_of_order_steps_are_refused_with_a_reason(self):
        self.refused(self.sid, "support_open_case", {"asset_id": WEB2, "service_tag": "WRONG12", "symptom": "psu_failure"}, "does not belong")
        self.refused(self.sid, "support_open_case", {"asset_id": WEB2, "service_tag": self.tag, "symptom": "bogus"}, "Unknown symptom")
        self.refused(self.sid, "support_open_case", {"service_tag": "NOSUCH1", "symptom": "psu_failure"}, "No asset")
        cid = self.open()["id"]
        self.refused(self.sid, "support_open_case", {"asset_id": WEB2, "service_tag": self.tag, "symptom": "psu_failure"}, "already an open")
        self.refused(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "PSU2"}, "attach the ePSA report first")
        self.refused(self.sid, "support_attach_diagnostics", {"case_id": cid}, "run the")
        self.refused(self.sid, "support_replace_part", {"case_id": cid, "part_id": "PSU2", "removed_serial": "x"}, "refused")
        self.refused(self.sid, "support_postchecks", {"case_id": cid}, "after the part has been replaced")
        self.refused(self.sid, "support_close_case", {"case_id": cid, "resolution": "closing early please"}, "post-checks")
        self.refused(self.sid, "support_prechecks", {"case_id": cid, "service_tag": self.tag}, "after the part has been received")

    def advance_to_dispatch(self):
        cid = self.open()["id"]
        self.act(self.sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Power"})
        self.act(self.sid, "support_attach_diagnostics", {"case_id": cid})
        return cid

    def test_dispatch_rules_follow_the_diagnostics(self):
        cid = self.advance_to_dispatch()
        self.refused(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "PSU1"}, "no fault on PSU1")
        self.refused(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "FAN1"}, "can only dispatch psu")
        self.refused(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "NOPE"}, "not in the inventory")
        res = self.act(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "PSU2"})
        self.assertEqual(res["case"]["status"], "part_dispatched")
        self.refused(self.sid, "support_receive_part", {"case_id": cid, "serial": "CN0000000000"}, "packing slip")
        self.act(self.sid, "support_receive_part", {"case_id": cid, "serial": res["case"]["dispatch"]["ship_serial"].lower()})

    def test_wrong_report_suite_does_not_cover_the_symptom(self):
        cid = self.open()["id"]
        self.act(self.sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Memory"})
        self.refused(self.sid, "support_attach_diagnostics", {"case_id": cid}, "Power")

    def test_prechecks_use_the_real_state_and_replace_checks_the_pulled_serial(self):
        cid = self.advance_to_dispatch()
        case = self.act(self.sid, "support_dispatch_part", {"case_id": cid, "part_id": "PSU2"})["case"]
        self.act(self.sid, "support_receive_part", {"case_id": cid, "serial": case["dispatch"]["ship_serial"]})
        res = self.refused(self.sid, "support_prechecks", {"case_id": cid, "service_tag": "XXXXXXX"}, "wrong server")
        self.assertTrue(any(not c["ok"] for c in res["checks"]))
        # the surviving supply fails too: pulling PSU2 would drop the server
        state = self.st(self.sid)
        for p in dl.server(state, WEB2)["hardware"]["psus"]:
            if p["id"] == "PSU1":
                p["status"] = "failed"
        entry = dc._load(self.sid)
        entry["state"] = state
        dc._save(self.sid, entry)
        self.refused(self.sid, "support_prechecks", {"case_id": cid, "service_tag": self.tag}, "no healthy second supply")
        for p in dl.server(state, WEB2)["hardware"]["psus"]:
            p["status"] = "failed" if p["id"] == "PSU2" else "healthy"
        entry["state"] = state
        dc._save(self.sid, entry)
        self.act(self.sid, "support_prechecks", {"case_id": cid, "service_tag": self.tag})
        self.refused(self.sid, "support_replace_part", {"case_id": cid, "part_id": "PSU1", "removed_serial": self.fx.serial(WEB2, "PSU1")}, "wrong slot")
        self.refused(self.sid, "support_replace_part", {"case_id": cid, "part_id": "PSU2", "removed_serial": "CN123"}, "wrong part removed")

    def test_replace_changes_serial_inventory_history_and_resets_post_for_cold_parts(self):
        sid = self.start(DIMM)
        fx = Fixes(self, sid)
        before = fx.serial(DB, "C2")
        for action, payload in fx.fix(DIMM):
            self.act(sid, action, payload)
            if action == "support_replace_part":
                srv = self.srv(sid, DB)
                self.assertNotEqual(m.ensure_parts(srv)["C2"]["serial"], before)
                self.assertEqual(srv["bios"]["post_state"], "idle")  # POST must be seen again
                hist = srv["inventory"]["replacement_history"][0]
                self.assertEqual((hist["old_serial"], hist["part"]), (before, "C2"))
                # discovered serial changed but the CMDB record is stale until reconciled
                self.assertTrue(any(d["type"] == "serial_mismatch" for d in m.cmdb_drift(self.st(sid), srv)))
                self.refused(sid, "support_postchecks", {"case_id": fx.case(DB)["id"]}, "run POST", "diagnostics again")
        srv = self.srv(sid, DB)
        self.assertEqual(m.cmdb_drift(self.st(sid), srv), [])
        rollup = dc.get_state(sid, DIMM)["state"]["inventory"]
        row = next(r for r in rollup if r["server_id"] == DB)
        self.assertNotIn(before, [p["serial"] for p in row["parts"]])

    def test_dimm_is_not_hot_swappable_and_needs_the_cover_open(self):
        sid = self.start(DIMM)
        fx = Fixes(self, sid)
        gen = fx.fix(DIMM)
        for _ in range(5):  # epsa, open, attach, dispatch, receive
            self.act(sid, *next(gen))
        cid = fx.case(DB)["id"]
        self.refused(sid, "support_prechecks", {"case_id": cid, "service_tag": fx.tag(DB)}, "shut down")
        self.act(sid, "bmc_power", {"asset_id": DB, "mode": "off"})
        self.act(sid, "support_prechecks", {"case_id": cid, "service_tag": fx.tag(DB)})
        self.refused(sid, "support_replace_part", {"case_id": cid, "part_id": "C2", "removed_serial": fx.serial(DB, "C2")}, "cover")
        self.act(sid, "bmc_power", {"asset_id": DB, "mode": "on"})
        self.refused(sid, "support_replace_part", {"case_id": cid, "part_id": "C2", "removed_serial": fx.serial(DB, "C2")}, "powered off")

    def test_close_needs_the_cmdb_to_show_the_new_serial(self):
        sid = self.start(PSU)
        fx = Fixes(self, sid)
        for action, payload in fx.fix(PSU):
            if action == "support_cmdb_sync":
                self.refused(sid, "support_close_case", {"case_id": fx.case(WEB2)["id"], "resolution": "long enough note"}, "CMDB")
            self.act(sid, action, payload)

    def test_postcheck_failures_name_each_cause(self):
        sid = self.start(PSU)
        fx = Fixes(self, sid)
        gen = fx.fix(PSU)
        for action, payload in gen:
            if action == "support_run_epsa" and fx.case(WEB2) if False else False:
                break
            self.act(sid, action, payload)
            if action == "support_replace_part":
                break
        res = self.refused(sid, "support_postchecks", {"case_id": fx.case(WEB2)["id"]}, "Post-checks failed")
        failing = {c["name"] for c in res["checks"] if not c["ok"]}
        self.assertEqual(failing, {"ePSA after the repair", "iDRAC SEL"})


class DiagnosticsTests(Base):
    def test_epsa_is_computed_from_hardware_state_not_random(self):
        sid = self.start(PSU)
        runs = [self.act(sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Power"})["report"] for _ in range(3)]
        self.assertEqual({r["result"] for r in runs}, {"FAIL"})
        self.assertEqual([f["part"] for f in runs[0]["findings"]], ["PSU2"])
        # a healthy server on the same floor passes the same suite, every time
        self.assertEqual({self.act(sid, "support_run_epsa", {"asset_id": WEB1, "suite": "Power"})["report"]["result"] for _ in range(3)}, {"PASS"})
        # other suites do not see a power fault
        self.assertEqual(self.act(sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Memory"})["report"]["result"], "PASS")
        self.assertEqual(self.act(sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Quick"})["report"]["result"], "FAIL")

    def test_epsa_distinguishes_fail_from_warn_and_follows_the_part(self):
        sid = self.start(FAN)
        rep = self.act(sid, "support_run_epsa", {"asset_id": APP, "suite": "Quick"})["report"]
        by = {f["part"] or f["kind"]: f["status"] for f in rep["findings"]}
        self.assertEqual((by["FAN3"], by["A1"]), ("FAIL", "WARN"))
        self.assertEqual(by["thermal"], "WARN")
        thermal = self.act(sid, "support_run_epsa", {"asset_id": APP, "suite": "Thermal"})["report"]
        self.assertNotIn("A1", [f["part"] for f in thermal["findings"]])  # memory is outside this suite
        tested = {t["part"]: t["serial"] for t in rep["tested"]}
        self.assertEqual(tested["FAN3"], m.ensure_parts(self.srv(sid, APP))["FAN3"]["serial"])

    def test_warn_findings_are_not_dispatched(self):
        sid = self.start(TRIAGE)
        fx = Fixes(self, sid)
        self.act(sid, "support_run_epsa", {"asset_id": WEB1, "suite": "Quick"})  # FAN2 runs slow: WARN
        self.act(sid, "support_open_case", {"asset_id": WEB1, "service_tag": fx.tag(WEB1), "symptom": "fan_failure"})
        cid = fx.case(WEB1)["id"]
        self.act(sid, "support_attach_diagnostics", {"case_id": cid})
        self.refused(sid, "support_dispatch_part", {"case_id": cid, "part_id": "FAN2"}, "only warns")
        self.refused(sid, "support_dispatch_part", {"case_id": cid, "part_id": "FAN1"}, "no fault on FAN1")

    def test_memory_warning_is_not_dispatchable_under_a_fan_case(self):
        sid = self.start(FAN)
        fx = Fixes(self, sid)
        self.act(sid, "support_run_epsa", {"asset_id": APP, "suite": "Quick"})
        self.act(sid, "support_open_case", {"asset_id": APP, "service_tag": fx.tag(APP), "symptom": "fan_failure"})
        cid = fx.case(APP)["id"]
        self.act(sid, "support_attach_diagnostics", {"case_id": cid})
        self.refused(sid, "support_dispatch_part", {"case_id": cid, "part_id": "A1"}, "can only dispatch fan")
        self.act(sid, "support_dispatch_part", {"case_id": cid, "part_id": "FAN3"})

    def test_epsa_needs_a_powered_host_and_a_known_suite(self):
        sid = self.start(PSU)
        self.refused(sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Nonsense"}, "Unknown diagnostics suite")
        self.act(sid, "bmc_power", {"asset_id": WEB2, "mode": "off"})
        self.refused(sid, "support_run_epsa", {"asset_id": WEB2, "suite": "Power"}, "powered off")

    def test_legacy_diagnostics_action_is_routed_through_the_model_in_support_labs(self):
        sid = self.start(PSU)
        res = self.act(sid, "bmc_run_diagnostics", {"asset_id": WEB2, "suite": "Power"})
        self.assertEqual(res["report"]["result"], "FAIL")
        self.assertEqual(self.act(sid, "bmc_run_diagnostics", {"asset_id": WEB2, "suite": "Memory"})["report"]["result"], "PASS")

    def test_non_support_labs_keep_the_legacy_behaviour(self):
        sid = self.start("dc-fan-thermal-replace")
        res = self.act(sid, "bmc_run_diagnostics", {"asset_id": "srv-r05-u10", "suite": "Memory"})
        self.assertNotIn("report", res)
        self.assertTrue(self.act(sid, "replace_fan", {"asset_id": "srv-r05-u10"})["ok"])


class FirmwareTests(Base):
    def setUp(self):
        super().setUp()
        self.sid = self.start(CHAIN)

    def fw(self, comp, ver, method="idrac", **kw):
        return self.act(self.sid, "support_update_firmware", {"asset_id": EDGE, "component": comp, "version": ver, "method": method, **kw}, ok=False)

    def test_compat_rules(self):
        self.assertFalse(self.fw("BIOS", "2.14.0")["ok"])  # no session yet
        self.act(self.sid, *login(EDGE)[:1], login(EDGE)[1])
        r = self.fw("BIOS", "2.14.0")
        self.assertIn("requires BMC 6.10.30.00", r["error"])
        self.assertIn("update BMC first", r["error"])
        self.assertIn("through the 6.10.30.00 release", self.fw("BMC", "7.00.00.00")["error"])
        self.assertIn("not in the catalogue", self.fw("BMC", "9.9.9")["error"])
        self.assertIn("unknown component", self.fw("CPLD", "1.0")["error"])
        self.assertIn("method must be", self.fw("BMC", "6.10.30.00", method="ftp")["error"])
        self.assertIn("already at", self.fw("BIOS", "2.12.0")["error"])

    def test_downgrade_needs_an_explicit_flag(self):
        self.act(self.sid, *login(EDGE))
        self.assertTrue(self.fw("BMC", "6.10.30.00")["ok"])
        self.act(self.sid, *login(EDGE))
        self.assertIn("downgrade", self.fw("BMC", "6.00.10.00")["error"])
        self.assertTrue(self.fw("BMC", "6.00.10.00", allow_downgrade=True)["ok"])

    def test_bmc_update_ends_the_session_and_inventory_follows(self):
        self.act(self.sid, *login(EDGE))
        self.fw("BMC", "6.10.30.00")
        srv = self.srv(self.sid, EDGE)
        self.assertEqual((srv["bmc"]["firmware"], srv["inventory"]["firmware"]["bmc"]), ("6.10.30.00", "6.10.30.00"))
        self.assertFalse(srv["bmc"]["session"]["authenticated"])
        self.assertIn("sign in", self.fw("BIOS", "2.14.0")["error"])

    def test_lifecycle_controller_needs_the_crash_cart(self):
        self.assertIn("crash cart", self.fw("BMC", "6.10.30.00", method="lifecycle_controller")["error"])
        self.act(self.sid, "support_crash_cart", {"asset_id": EDGE, "op": "connect"})
        self.assertTrue(self.fw("BMC", "6.10.30.00", method="lifecycle_controller")["ok"])

    def test_idrac_method_needs_a_reachable_idrac(self):
        self.act(self.sid, *login(EDGE))
        state = self.st(self.sid)
        dl.server(state, EDGE)["bmc"]["network"]["vlan"] = 100
        entry = dc._load(self.sid)
        entry["state"] = state
        dc._save(self.sid, entry)
        self.assertIn("not reachable", self.fw("BMC", "6.10.30.00")["error"])

    def test_raid_flash_is_refused_while_an_array_is_degraded(self):
        sid = self.start(DRIVE)
        self.act(sid, *login(STORE))
        res = self.act(sid, "support_update_firmware", {"asset_id": STORE, "component": "RAID", "version": "52.22.0-4606", "method": "idrac"}, ok=False)
        self.assertIn("not optimal", res["error"])

    def test_host_side_update_needs_the_host_on(self):
        self.act(self.sid, *login(EDGE))
        self.act(self.sid, "bmc_power", {"asset_id": EDGE, "mode": "off"})
        self.assertIn("power the host on", self.fw("BIOS", "2.13.1")["error"])

    def test_nic_prerequisite_and_baseline(self):
        sid = self.start(NICFW)
        self.act(sid, *login(WEB1))
        res = self.act(sid, "support_update_firmware", {"asset_id": WEB1, "component": "NIC", "version": "22.38.1", "method": "idrac"}, ok=False)
        self.assertIn("requires BIOS 2.13.1", res["error"])
        self.assertTrue(self.act(sid, "support_update_firmware", {"asset_id": WEB1, "component": "NIC", "version": "22.31.6", "method": "idrac"})["ok"])
        self.assertEqual(m.below_baseline(self.srv(sid, WEB1)), [])

    def test_epsa_flags_old_nic_firmware_until_updated(self):
        sid = self.start(NICFW)
        rep = self.act(sid, "support_run_epsa", {"asset_id": WEB1, "suite": "Network"})["report"]
        self.assertEqual((rep["result"], rep["findings"][0]["code"]), ("WARN", "SIM-NIC-FW"))
        self.act(sid, *login(WEB1))
        self.act(sid, "support_update_firmware", {"asset_id": WEB1, "component": "NIC", "version": "22.31.6", "method": "idrac"})
        self.assertEqual(self.act(sid, "support_run_epsa", {"asset_id": WEB1, "suite": "Network"})["report"]["result"], "PASS")


class IdracNetworkTests(Base):
    def test_each_fault_shows_up_in_the_probe_checks(self):
        sid = self.start(AUDIT)
        failing = lambda a: {c["name"] for c in self.act(sid, "support_bmc_probe", {"asset_id": a})["probe"]["checks"] if not c["ok"]}
        self.assertEqual(failing(WEB1), {"VLAN"})
        self.assertEqual(failing(APP), {"unique IP"})
        self.assertEqual(failing(EDGE), {"unique IP"})
        self.assertEqual(failing(DB), {"iDRAC responding"})
        self.assertEqual(failing(WEB2), set())
        sid = self.start(CART)
        self.assertEqual(failing(STORE), {"VLAN", "IP and netmask", "default gateway"})

    def test_remote_configuration_is_blocked_when_unreachable_and_validated_at_the_cart(self):
        sid = self.start(CART)
        self.act(sid, *login(STORE))
        self.refused(sid, "bmc_update_network", {"asset_id": STORE, "ipv4": "10.90.0.57"}, "crash cart")
        self.act(sid, "support_crash_cart", {"asset_id": STORE, "op": "connect"})
        for payload, needle in [({"ipv4": "10.90.0.999"}, "valid IPv4"), ({"ipv4": "10.90.0.0", "gateway": "10.90.0.1", "netmask": "255.255.255.0", "vlan": 90}, "network or broadcast"),
                                ({"ipv4": "10.90.0.57", "netmask": "255.0.255.0"}, "netmask"), ({"ipv4": "10.90.0.57", "gateway": "10.91.0.1", "netmask": "255.255.255.0", "vlan": 90}, "gateway"),
                                ({"ipv4": "10.90.0.57", "gateway": "10.90.0.1", "netmask": "255.255.255.0", "vlan": 5000}, "VLAN"),
                                ({"ipv4": "10.90.0.57", "gateway": "10.90.0.1", "netmask": "255.255.255.0", "vlan": 90, "mode": "Weird"}, "NIC selection")]:
            self.refused(sid, "bmc_update_network", {"asset_id": STORE, **payload}, "rejected", needle)
        before = dict(self.srv(sid, STORE)["bmc"]["network"])
        self.assertEqual(before["ipv4"], "192.168.0.120")  # nothing partially applied

    def test_a_wrong_address_still_probes_unreachable_and_the_right_one_works(self):
        sid = self.start(CART)
        self.act(sid, "support_crash_cart", {"asset_id": STORE, "op": "connect"})
        self.act(sid, "bmc_update_network", {"asset_id": STORE, "ipv4": "10.90.0.58", "netmask": "255.255.255.0", "gateway": "10.90.0.1", "vlan": 90})
        self.assertTrue(self.act(sid, "support_bmc_probe", {"asset_id": STORE})["probe"]["reachable"])  # reachable, but not the IPAM address
        self.assertFalse(self.passed(sid, CART)[0])
        self.act(sid, "bmc_update_network", {"asset_id": STORE, "ipv4": "10.90.0.57"})
        self.act(sid, "support_bmc_probe", {"asset_id": STORE})
        self.assertTrue(self.passed(sid, CART)[0])

    def test_probing_before_the_fix_does_not_satisfy_verify(self):
        sid = self.start(CART)
        self.act(sid, "support_bmc_probe", {"asset_id": STORE})
        self.act(sid, "support_crash_cart", {"asset_id": STORE, "op": "connect"})
        self.act(sid, "bmc_update_network", {"asset_id": STORE, "ipv4": "10.90.0.57", "netmask": "255.255.255.0", "gateway": "10.90.0.1", "vlan": 90})
        self.assertEqual(self.done(sid, CART), [True, True, False])

    def test_crash_cart_needs_a_running_host_and_serves_one_server(self):
        sid = self.start(AUDIT)
        self.act(sid, "support_crash_cart", {"asset_id": WEB1, "op": "connect"})
        self.act(sid, "support_crash_cart", {"asset_id": APP, "op": "connect"})
        self.refused(sid, "support_idrac_settings", {"asset_id": WEB1, "vlan": 90}, "crash cart")
        self.act(sid, "bmc_power", {"asset_id": EDGE, "mode": "off"})
        self.refused(sid, "support_crash_cart", {"asset_id": EDGE, "op": "connect"}, "Power")

    def test_hung_idrac_resets_only_through_the_cart_and_keeps_the_host_up(self):
        sid = self.start(AUDIT)
        self.refused(sid, "support_bmc_reset", {"asset_id": DB}, "crash cart")
        self.act(sid, "support_crash_cart", {"asset_id": DB, "op": "connect"})
        self.act(sid, "support_bmc_reset", {"asset_id": DB})
        self.assertEqual(self.srv(sid, DB)["power_state"], "on")
        self.assertEqual(m.srv_support(self.srv(sid, DB))["bmc_state"], "ok")

    def test_audit_lab_requires_every_fix_and_not_moving_the_rightful_owner(self):
        sid = self.start(AUDIT)
        self.act(sid, "support_crash_cart", {"asset_id": EDGE, "op": "connect"})
        self.act(sid, "support_idrac_settings", {"asset_id": EDGE, "ipv4": "10.90.0.43"})  # moves the wrong server
        for action, payload in Fixes(self, sid).fix(AUDIT):
            self.act(sid, action, payload)
        ok, why = self.passed(sid, AUDIT)
        self.assertFalse(ok)
        self.assertIn("edge-cache-01", why)


class CmdbTests(Base):
    def test_audit_lists_each_kind_of_drift(self):
        sid = self.start(CMDB)
        drift = self.act(sid, "support_cmdb_audit", {})["drift"]
        got = {(d["hostname"], d["part_id"], d["type"]) for d in drift}
        self.assertEqual(got, {("web-prod-02", "PSU1", "serial_mismatch"), ("app-prod-01", "A2", "serial_mismatch"),
                               ("edge-cache-01", "PSU2", "serial_mismatch"), ("web-prod-01", "PD9", "not_discovered")})

    def test_sync_needs_a_reachable_idrac_and_confirmation_to_retire_a_record(self):
        sid = self.start(CMDB)
        self.refused(sid, "support_cmdb_sync", {"asset_id": EDGE}, "not reachable")
        self.refused(sid, "support_cmdb_sync", {"asset_id": WEB1}, "confirm_removed")
        self.act(sid, "support_cmdb_sync", {"asset_id": WEB2})
        self.refused(sid, "support_cmdb_sync", {"asset_id": WEB2}, "already matches")

    def test_sync_logs_an_unrecorded_swap_but_not_a_recorded_one(self):
        sid = self.start(CMDB)
        before_web2 = len(self.srv(sid, WEB2)["inventory"]["replacement_history"])
        self.act(sid, "support_cmdb_sync", {"asset_id": WEB2})
        self.assertEqual(len(self.srv(sid, WEB2)["inventory"]["replacement_history"]), before_web2)  # already logged by the field tech
        self.act(sid, "support_cmdb_sync", {"asset_id": APP})
        hist = self.srv(sid, APP)["inventory"]["replacement_history"][0]
        self.assertEqual((hist["part"], hist["action"]), ("A2", "reconciled"))

    def test_cmdb_lab_fails_if_a_part_is_physically_replaced_instead(self):
        sid = self.start(CMDB)
        for action, payload in Fixes(self, sid).fix(CMDB):
            self.act(sid, action, payload)
        self.assertTrue(self.passed(sid, CMDB)[0])
        state = self.st(self.sid if False else sid)
        dl.server(state, DB)["support"]["parts"]["PSU1"]["origin"] = "SR000000001"
        entry = dc._load(sid)
        entry["state"] = state
        dc._save(sid, entry)
        self.assertFalse(self.passed(sid, CMDB)[0])


class ModelTests(SimpleTestCase):
    def test_serials_and_tags_are_deterministic(self):
        self.assertEqual(m.stable_tag("srv-r01-u12"), m.stable_tag("srv-r01-u12"))
        self.assertNotEqual(m.stable_tag("srv-r01-u12"), m.stable_tag("srv-r01-u14"))
        self.assertEqual(len(m.stable_tag("x")), 7)
        a, b = m.part_serial("TAG1234", "PSU1", "factory"), m.part_serial("TAG1234", "PSU1", "SR1")
        self.assertNotEqual(a, b)
        self.assertEqual(a, m.part_serial("TAG1234", "PSU1", "factory"))

    def test_version_compare(self):
        self.assertLess(m.vtuple("5.10.50.00"), m.vtuple("6.10.30.00"))
        self.assertLess(m.vtuple("2.9.0"), m.vtuple("2.14.0"))
        self.assertLess(m.vtuple("51.16.0-4076"), m.vtuple("52.22.0-4606"))
        self.assertEqual(m.vtuple(None), (0,))

    def test_every_symptom_maps_to_known_suites_and_kinds(self):
        for symptom, (suites, kinds) in act.SYMPTOMS.items():
            self.assertTrue(suites <= set(m.SUITE_KINDS), symptom)
            self.assertTrue(kinds <= set(m.HOT_SWAP), symptom)
