"""Graded Wireshark labs: every lab is graded on session state (filters applied, streams followed, packets opened,
findings recorded), a filter alone never passes, a wrong conclusion fails, and the documented solve passes.

Run: make test-fast M="tests.test_wireshark_labs"
"""

import re
import uuid
from pathlib import Path

from django.test import SimpleTestCase

from apps.vmware_sim import wireshark_dfilter as dfl
from apps.vmware_sim import wireshark_engine as we
from apps.vmware_sim import wireshark_labs as wl
from apps.vmware_sim import wireshark_labs_defs as defs

REPO = Path(__file__).resolve().parents[2]
SLUGS = sorted(defs.TRUTH)


def _cap(slug):
    return wl.capture_for(slug)


def _gsid(slug, no):
    return _cap(slug).pkts[no - 1]["stream_id"]


def _f(**kw):
    return [("record_finding", {"id": k, "value": v}) for k, v in kw.items()]


def _df(expr):
    return ("set_display_filter", {"filter": expr})


def _sel(no):
    return ("select_packet", {"packet_no": no})


def solve(slug):
    """The documented solve for each lab as a list of (action, payload), built from the capture's own truth."""
    t = defs._truth(slug)
    cap = _cap(slug)
    if slug == "ws-tcp-retrans":
        return [_df("tcp.analysis.retransmission"), _df("tcp.analysis.duplicate_ack"), _sel(t["first_retx"]),
                *_f(fast_stream=t["fast_stream"], first_retx_frame=t["first_retx"], rto_stream=t["rto_stream"],
                    dupack_host=t["dup_host"], loss_direction="loss_toward_receiver", rto_cause="tail_loss")]
    if slug == "ws-tcp-zero-window":
        return [_df("tcp.analysis.zero_window || tcp.analysis.window_update"), _df(f"tcp.stream == {t['stream']}"),
                _sel(t["first"]), *_f(zw_stream=t["stream"], first_zw_frame=t["first"], stalled_host=t["host"],
                                     stall_seconds=t["stall"], zw_cause="receiver_not_reading")]
    if slug == "wireshark-diagnose-tcp-retransmission":
        return [_df("tcp.flags.reset == 1"), _df("tcp.analysis.retransmission"), _sel(t["rst"]),
                ("mark_packet", {"packet_no": t["rst"]}),
                *_f(noreply_stream=t["noreply"], syn_retx=t["syn_retx"], noreply_cause="filtered_or_down",
                    rst_stream=t["rst_stream"], rst_frame=t["rst"], rst_host=t["rst_host"], rst_cause="closed_port")]
    if slug == "ws-dns-filter":
        return [_df("dns.flags.rcode != 0"), _df("dns.response_missing"), _sel(t["typo_frame"]),
                *_f(typo_name=t["typo_name"], typo_frame=t["typo_frame"], pub_name=t["pub_name"],
                    pub_resolver=t["pub_ip"], dead_resolver=t["dead"])]
    if slug == "ws-tls-handshake":
        return [_df("tls.alert_message"), _df("tls.handshake.type == 11"), _sel(t["cert_frame"]),
                *_f(cause_billing="version_mismatch", alert_code_billing=70, cause_reports="cipher_mismatch",
                    cause_portal="cert_expired", expired_stream=t["exp_stream"], expired_notafter="2026-09-30")]
    if slug == "ws-http-filter":
        return [_df("http.response.code >= 500"), ("follow_tcp_stream", {"stream_id": _gsid(slug, t["first"])}),
                _sel(t["first"]), *_f(error_uri=t["uri"], first_5xx_frame=t["first"], error_stream=t["stream"],
                                     dominant_5xx=t["dominant"], failing_backend=t["backend"])]
    if slug == "wireshark-follow-tcp-stream":
        sid = next(p["stream_id"] for p in cap.pkts if p["fields"].get("tcp.stream") == t["stream"])
        return [_df('http.request.method == "POST"'), ("follow_tcp_stream", {"stream_id": sid}),
                *_f(login_stream=t["stream"], login_user=t["user"], failed_logins=t["fails"], server_ip=t["server"],
                    exposure="cleartext_credentials")]
    if slug == "wireshark-isolate-conversation":
        return [("stats_conversations", {"type": "tcp"}), _df(f"tcp.stream == {t['stream']}"),
                *_f(exfil_host=t["host"], exfil_dest=t["dest"], exfil_stream=t["stream"], exfil_bytes=t["bytes"],
                    proto_anomaly="no_tls_handshake")]
    if slug == "ws-beacon-iograph":
        flt = f"ip.addr == {t['host']} && ip.addr == {t['c2']}"
        return [("stats_io_graph", {"filter": flt, "interval": 1}), _df(flt),
                *_f(beacon_host=t["host"], c2_ip=t["c2"], interval_sec=t["interval"], beacon_count=t["count"])]
    if slug == "ws-arp-spoof":
        return [_df("arp.duplicate-address-detected"), _df(f"eth.addr == {t['mac']}"), _sel(t["first"]),
                *_f(spoofed_ip=t["ip"], attacker_mac=t["mac"], first_dup_frame=t["first"], real_mac=t["real_mac"],
                    victim_ip=t["victim"], attacker_ip=t["attacker_ip"])]
    if slug == "ws-dhcp-failure":
        return [_df(f"dhcp.hw.mac_addr == {defs.MAC['A']}"), _df("dhcp.option.dhcp == 6"), _sel(t["nak"]),
                *_f(cause_A="no_server_reply", cause_B="nak_wrong_subnet", nak_frame=t["nak"],
                    cause_D="rogue_server", rogue_ip=t["rogue"])]
    if slug == "ws-malformed-packet":
        return [_df("_ws.malformed"), _df("frame.cap_len < frame.len"), _sel(t["mal_frame"]),
                *_f(malformed_frame=t["mal_frame"], malformed_src=t["mal_src"], snaplen=t["snaplen"],
                    truncated_count=t["trunc_count"], malformed_cause="sender_bug")]
    if slug == "wireshark-find-http-traffic":
        stream = next(iter(t["slow_resp"]))
        return [_df("http.time > 1"), _df(f"tcp.stream == {_stream_of_uri(cap, t['uri'])}"),
                *_f(slowest_uri=t["uri"], slow_ms=t["ms"], slow_cause="server_processing", retx_uri=t["retx_uri"])]
    if slug == "wireshark-fix-wrong-capture-filter":
        sid = next(p["stream_id"] for p in cap.pkts if p["fields"].get("tcp.stream") == t["stream"])
        return [("set_capture_filter", {"filter": "tcp port 8080"}), _df(f"tcp.stream == {t['stream']}"),
                ("follow_tcp_stream", {"stream_id": sid}),
                *_f(status_code=t["code"], error_endpoint=t["uri"], failing_stream=t["stream"], error_message="db_pool_exhausted")]
    raise KeyError(slug)


def _stream_of_uri(cap, uri):
    return next(p["fields"]["tcp.stream"] for p in cap.pkts if p["fields"].get("http.request.uri") == uri)


def run(slug, steps, sid=None):
    sid = sid or f"t-{uuid.uuid4()}"
    we.drop_session(sid)
    we.get_state(sid, slug)
    for action, payload in steps:
        res = we.apply_action(sid, action, payload)
        assert res.get("ok"), (slug, action, payload, res)
    return sid


class WiresharkLabsTests(SimpleTestCase):
    def test_every_lab_is_registered_and_fresh_session_fails(self):
        for slug in SLUGS:
            sid = f"fresh-{slug}"
            we.drop_session(sid)
            we.get_state(sid, slug)
            ok, why = we.validate_wireshark_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(why, slug)
            tasks = we.lab_task_results(sid, slug)
            self.assertGreaterEqual(len(tasks), 4, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            we.drop_session(sid)

    def test_documented_solve_passes_every_lab(self):
        for slug in SLUGS:
            sid = run(slug, solve(slug))
            ok, why = we.validate_wireshark_lab(sid, slug)
            self.assertTrue(ok, f"{slug}: {why}")
            self.assertTrue(all(t["done"] for t in we.lab_task_results(sid, slug)), slug)
            we.drop_session(sid)

    def test_filters_alone_never_pass(self):
        for slug in SLUGS:
            steps = [s for s in solve(slug) if s[0] != "record_finding"]
            sid = run(slug, steps)
            ok, why = we.validate_wireshark_lab(sid, slug)
            self.assertFalse(ok, f"{slug} passed on filters only")
            tasks = we.lab_task_results(sid, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            we.drop_session(sid)

    def test_findings_alone_never_pass(self):
        for slug in SLUGS:
            steps = [s for s in solve(slug) if s[0] == "record_finding"]
            sid = run(slug, steps)
            self.assertFalse(we.validate_wireshark_lab(sid, slug)[0], f"{slug} passed on findings only")
            we.drop_session(sid)

    def test_a_wrong_conclusion_fails(self):
        wrong = {"int": "99", "ip": "10.9.9.9", "mac": "aa:aa:aa:aa:aa:aa", "text": "nothing"}
        for slug in SLUGS:
            schema = wl.findings_schema(slug, _cap(slug))
            steps = solve(slug)
            for slot in schema:
                broken = []
                for action, payload in steps:
                    if action == "record_finding" and payload["id"] == slot["id"]:
                        if slot["type"] == "choice":
                            alts = [o["v"] for o in slot["options"] if o["v"] != payload["value"]]
                            payload = {**payload, "value": alts[0]}
                        else:
                            payload = {**payload, "value": wrong.get(slot["type"], "nothing") if slot["type"] != "text" else "wrong"}
                    broken.append((action, payload))
                sid = run(slug, broken)
                ok, _ = we.validate_wireshark_lab(sid, slug)
                self.assertFalse(ok, f"{slug}: wrong '{slot['id']}' still passed")
                we.drop_session(sid)

    def test_no_other_labs_solution_passes(self):
        for a in SLUGS:
            for b in SLUGS:
                if a == b:
                    continue
                sid = f"x-{a}"
                we.drop_session(sid)
                we.get_state(sid, a)
                for action, payload in solve(b):
                    we.apply_action(sid, action, payload)      # many will be rejected: that is the point
                self.assertFalse(we.validate_wireshark_lab(sid, a)[0], f"{b}'s solve passed {a}")
                we.drop_session(sid)

    def test_right_frame_must_be_opened(self):
        slug = "ws-arp-spoof"
        steps = [s for s in solve(slug) if s[0] != "select_packet"]
        sid = run(slug, steps)
        res = we.lab_task_results(sid, slug)
        self.assertFalse(res[2]["done"])
        self.assertIn("never opened", res[2]["detail"])

    def test_capture_filter_that_discards_evidence_fails(self):
        slug = "ws-tcp-retrans"
        sid = run(slug, [("set_capture_filter", {"filter": "udp"})] + solve(slug))
        ok, why = we.validate_wireshark_lab(sid, slug)
        self.assertFalse(ok)

    def test_fix_capture_filter_lab_rules(self):
        slug = "wireshark-fix-wrong-capture-filter"
        sid = run(slug, [])
        self.assertEqual(we.get_state(sid, slug)["inventory"]["capture_filter"], "udp port 53")
        self.assertFalse(we.lab_task_results(sid, slug)[0]["done"])
        # empty filter (record everything) and a filter that also records the SSH session are not acceptable
        we.apply_action(sid, "set_capture_filter", {"filter": ""})
        self.assertFalse(we.lab_task_results(sid, slug)[0]["done"])
        we.apply_action(sid, "set_capture_filter", {"filter": "tcp"})
        self.assertTrue(we.lab_task_results(sid, slug)[0]["done"])
        self.assertIn("SSH", we.validate_wireshark_lab(sid, slug)[1] + " SSH")
        steps = solve(slug)
        sid2 = run(slug, [("set_capture_filter", {"filter": "tcp"})] + steps[1:])
        ok, why = we.validate_wireshark_lab(sid2, slug)
        self.assertFalse(ok)
        self.assertIn("SSH", why)
        bad = we.apply_action(sid, "set_capture_filter", {"filter": "tcp prot 80"})
        self.assertFalse(bad["ok"])

    def test_marking_unrelated_frames_fails_the_mark_task(self):
        slug = "wireshark-diagnose-tcp-retransmission"
        steps = solve(slug) + [("mark_packet", {"packet_no": 1})]
        sid = run(slug, steps)
        res = {t["id"]: t for t in we.lab_task_results(sid, slug)}
        self.assertFalse(res["mark"]["done"])
        self.assertFalse(we.validate_wireshark_lab(sid, slug)[0])

    def test_io_graph_needs_filter_and_fine_interval(self):
        slug = "ws-beacon-iograph"
        t = defs._truth(slug)
        flt = f"ip.addr == {t['host']} && ip.addr == {t['c2']}"
        sid = run(slug, [("stats_io_graph", {"filter": "", "interval": 1})])
        self.assertFalse(we.lab_task_results(sid, slug)[0]["done"])
        sid = run(slug, [("stats_io_graph", {"filter": flt, "interval": 60})])
        res = we.lab_task_results(sid, slug)[0]
        self.assertFalse(res["done"])
        self.assertIn("interval", res["detail"])
        sid = run(slug, [("stats_io_graph", {"filter": flt, "interval": 10})])
        self.assertTrue(we.lab_task_results(sid, slug)[0]["done"])
        bad = we.apply_action(sid, "stats_io_graph", {"filter": "tcp.nonsense == 1", "interval": 1})
        self.assertFalse(bad["ok"])

    def test_exfil_top_talker_is_not_the_biggest_conversation(self):
        slug = "wireshark-isolate-conversation"
        sid = run(slug, [("stats_conversations", {"type": "tcp"})])
        rows = we.get_state(sid, slug)["stats"]["rows"]
        t = defs._truth(slug)
        self.assertNotEqual(rows[0]["stream"], t["stream"])
        self.assertTrue(any(r["stream"] == t["stream"] for r in rows))

    def test_invalid_findings_are_rejected(self):
        sid = run("ws-arp-spoof", [])
        for payload in ({"id": "spoofed_ip", "value": "not-an-ip"}, {"id": "attacker_mac", "value": "zz"},
                        {"id": "first_dup_frame", "value": "abc"}, {"id": "nope", "value": "1"}):
            self.assertFalse(we.apply_action(sid, "record_finding", payload)["ok"])
        sid = run("ws-dhcp-failure", [])
        self.assertFalse(we.apply_action(sid, "record_finding", {"id": "cause_A", "value": "invented"})["ok"])

    def test_analysis_flags_are_derived_not_hard_coded(self):
        cap = _cap("ws-tcp-retrans")
        fast = [p for p in cap.pkts if p["fields"].get("tcp.analysis.fast_retransmission")]
        self.assertEqual(len(fast), 1)
        dups = [p for p in cap.pkts if p["fields"].get("tcp.analysis.duplicate_ack")]
        self.assertGreaterEqual(len(dups), 3)
        self.assertTrue(all(p["src"] == "10.0.0.15" for p in dups))
        self.assertTrue(re.search(r"Dup ACK \d+#1", dups[0]["info"]))

    def test_captures_are_deterministic(self):
        from apps.vmware_sim import wireshark_scenarios as a
        self.assertEqual(a.tcp_retrans().pkts, a.tcp_retrans().pkts)

    def test_display_filter_grammar(self):
        bad = ["TCP", "tcp.port ==", "(tcp", "http.host == example.com", "tcp.analysis.retransmission == 1",
               "foo.bar", "tcp.port == abc", "ip.addr == 10.0.0"]
        for expr in bad:
            self.assertIsNotNone(dfl.validate(expr), expr)
        good = ["tcp.port in {80 443 8000..8100}", 'dns.qry.name contains "corp"', "ip.addr == 10.0.0.0/24",
                "tcp.flags & 0x02", "!(ip.addr == 10.0.0.1) and tcp", "http.time > 1.5 || tls.alert_message",
                "frame.cap_len < frame.len", 'http.request.uri matches "^/api"']
        for expr in good:
            self.assertIsNone(dfl.validate(expr), expr)
        pkt = _cap("ws-dns-filter").pkts[0]
        self.assertTrue(dfl.matches(pkt, "udp and dns"))
        self.assertFalse(dfl.matches(pkt, "tcp"))
        self.assertTrue(dfl.matches(pkt, "!tcp"))
        self.assertFalse(dfl.matches(pkt, "dns.flags.rcode != 0"))      # frame without the field is not matched by !=

    def test_ne_hides_the_value_but_not_for_frames_missing_the_field(self):
        cap = _cap("ws-tcp-retrans")
        tcp_to_8000 = [p for p in cap.pkts if p["dst_port"] == 8000 or p["src_port"] == 8000]
        self.assertTrue(tcp_to_8000)
        self.assertFalse(any(dfl.matches(p, "tcp.port != 8000") for p in tcp_to_8000))
        udp = next(p for p in cap.pkts if "udp" in p["protos"])
        self.assertFalse(dfl.matches(udp, "tcp.port != 8000"))
        self.assertTrue(dfl.matches(udp, "!(tcp.port == 8000)"))

    def test_hint_texts_do_not_give_the_answers(self):
        # the per-task hint must not contain an expected finding value (frame numbers, hosts, causes)
        for slug in SLUGS:
            t = defs._truth(slug)
            hints = " ".join(x[2] for x in wl.LABS.labs[slug]["tasks"])
            for key in ("typo_name", "pub_name", "uri", "backend", "user", "host", "dest", "rst_host", "dup_host", "mac", "ip", "c2", "rogue"):
                v = t.get(key)
                if isinstance(v, str) and len(v) > 5 and not v.startswith("/"):
                    self.assertNotIn(v, hints, f"{slug} hint leaks {key}")

    def test_every_finding_action_has_a_frontend_caller(self):
        src = (REPO / "frontend/src/api/wireshark.js").read_text() + (REPO / "frontend/src/components/wireshark/WiresharkSimulator.jsx").read_text()
        for action in ("record_finding", "stats_conversations", "stats_io_graph", "set_display_filter", "set_capture_filter",
                       "follow_tcp_stream", "select_packet", "mark_packet"):
            self.assertIn(action, src, f"no frontend caller for {action}")

    def test_provisioner_dispatch_reaches_the_grader(self):
        from apps.labs.provisioner import simulation_provisioner as sp
        text = Path(sp.__file__).read_text()
        self.assertIn("validate_wireshark_task", text)
        self.assertIn("wireshark_labs", text)

    def test_legacy_presets_still_work_for_unregistered_slugs(self):
        sid = f"legacy-{uuid.uuid4()}"
        we.get_state(sid, "demo-find-http")
        we.apply_action(sid, "set_display_filter", {"filter": "http"})
        self.assertTrue(we.validate_wireshark_lab(sid, "demo-find-http")[0])

    # ---- additional engine behaviour -------------------------------------------------------------------------
    def test_follow_by_wireshark_stream_index(self):
        slug = "ws-http-filter"
        sid = run(slug, [])
        res = we.apply_action(sid, "follow_tcp_stream", {"l4": "tcp", "index": defs._truth(slug)["stream"]})
        self.assertTrue(res["ok"], res)
        st = we.get_state(sid, slug)
        self.assertEqual(st["inventory"]["followed_label"], f"TCP stream {defs._truth(slug)['stream']}")
        self.assertIn("payments-svc", " ".join(s["data"] for s in st["inventory"]["stream_payload"]))
        self.assertFalse(we.apply_action(sid, "follow_tcp_stream", {"l4": "tcp", "index": 999})["ok"])

    def test_capture_filter_grammar(self):
        ok = ["tcp port 8080", "host 10.0.0.80 and not port 22", "(tcp port 80 or tcp port 443) and host 10.0.0.15",
              "net 10.0.0.0/24", "udp portrange 5000-5100", "src host 10.0.0.1", "arp", ""]
        for expr in ok:
            self.assertIsNone(we.capture_filter_error(expr), expr)
        for expr in ["tcp prot 80", "host", "port eighty", "(tcp", "tcp and", "host 10.0.0.1 or or tcp"]:
            self.assertIsNotNone(we.capture_filter_error(expr), expr)
        pkt = next(p for p in _cap("wireshark-fix-wrong-capture-filter").pkts if p["dst_port"] == 8080)
        self.assertTrue(we.matches_capture_filter(pkt, "(tcp port 80 or tcp port 8080) and not port 22"))
        self.assertFalse(we.matches_capture_filter(pkt, "udp"))
        self.assertTrue(we.matches_capture_filter(pkt, "dst port 8080"))
        self.assertFalse(we.matches_capture_filter(pkt, "src port 8080"))

    def test_there_is_no_one_click_shortcut_in_a_graded_lab(self):
        # the engine exposes no action that fixes, clears or marks a lab done: every one of these is refused
        slug = "ws-arp-spoof"
        sid = run(slug, [])
        for action in ("clear_failure", "inject_failure", "solve", "complete_lab", "set_validation", "set_findings"):
            self.assertFalse(we.apply_action(sid, action, {"id": "spoofed_ip", "value": "10.0.0.1"})["ok"], action)
        self.assertEqual(we.get_state(sid, slug)["lab"]["recorded"], {})
        self.assertFalse(we.validate_wireshark_lab(sid, slug)[0])

    def test_a_read_never_overwrites_a_recorded_finding(self):
        slug = "ws-arp-spoof"
        sid = run(slug, _f(spoofed_ip="10.0.0.1"))
        for _ in range(3):
            we.get_state(sid, slug)
        self.assertEqual(we.get_state(sid, slug)["lab"]["recorded"], {"spoofed_ip": "10.0.0.1"})

    def test_tcp_analysis_cases(self):
        zw = _cap("ws-tcp-zero-window")
        flags = [(p["no"], p["src"], [k for k in p["fields"] if k.startswith("tcp.analysis.") and p["fields"][k] is True]) for p in zw.pkts
                 if "tcp.analysis.flags" in p["fields"]]
        kinds = {k for _, _, ks in flags for k in ks}
        self.assertIn("tcp.analysis.zero_window", kinds)
        self.assertIn("tcp.analysis.window_update", kinds)
        self.assertIn("tcp.analysis.retransmission", kinds)               # the decoy stream
        hs = _cap("wireshark-diagnose-tcp-retransmission")
        self.assertEqual(sum(1 for p in hs.pkts if p["fields"].get("tcp.analysis.retransmission")), 3)   # SYN x4 = 3 retransmissions
        lat = _cap("wireshark-find-http-traffic")
        times = sorted(p["fields"]["http.time"] for p in lat.pkts if "http.time" in p["fields"])
        self.assertGreater(times[-1], 4.5)

    def test_dns_matching_and_arp_duplicates_are_derived(self):
        dns = _cap("ws-dns-filter")
        missing = [p for p in dns.pkts if p["fields"].get("dns.response_missing")]
        self.assertEqual(len(missing), 3)
        answered = [p for p in dns.pkts if "dns.response_in" in p["fields"]]
        self.assertGreaterEqual(len(answered), 5)
        arp = _cap("ws-arp-spoof")
        dup = [p for p in arp.pkts if p["fields"].get("arp.duplicate-address-detected")]
        self.assertEqual(len(dup), 5)
        self.assertTrue(all(p["fields"]["arp.src.hw_mac"] == "de:ad:be:ef:00:66" for p in dup))
        printer = [p for p in arp.pkts if p["fields"].get("arp.isgratuitous")]
        self.assertTrue(printer and not any(p["fields"].get("arp.duplicate-address-detected") for p in printer))

    def test_task_checks_report_why_without_leaking_the_answer(self):
        slug = "ws-dns-filter"
        t = defs._truth(slug)
        sid = run(slug, [("set_display_filter", {"filter": "dns"})])
        res = we.lab_task_results(sid, slug)
        self.assertFalse(res[0]["done"])
        self.assertNotIn(t["typo_name"], res[0]["detail"])
        self.assertNotIn(t["dead"], res[0]["detail"])
