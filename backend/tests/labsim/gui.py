"""Console labs with no recipe elsewhere: the clicks a learner makes, as the engine actions those buttons send.

Each entry is ``slug -> (console, steps)``; a step is ``(action, payload)`` or a callable(act) for one that depends on
what the console shows.  Cross-technology steps name their own console as ``(action, payload, console)``.
"""
from __future__ import annotations

import importlib

from .providers import Solution


def _engine(console: str):
    return importlib.import_module(f"apps.vmware_sim.{console}_engine" if console else "apps.vmware_sim.engine")


def _node(node_id, kind, config):
    return ("add_node", {"id": node_id, "type": kind, "config": config})


def _wire(*chain):
    return [("connect", {"from": a, "to": b}) for a, b in zip(chain, chain[1:])]


def _branch(cond, target, branch="true"):
    return ("connect", {"from": cond, "to": target, "branch": branch})


def _config(node_id, config):
    return ("configure_node", {"id": node_id, "config": config, "merge": True})


_HIGH = {"field": "priority", "op": "equals", "value": "high"}
_RUN = ("run_workflow", {})

AGENT = {
    "agent-support-ticket-triage": [
        _node("llm-9", "llm", {"mode": "classify", "input_field": "text"}), _node("cond-9", "condition", _HIGH),
        _node("tool-9", "tool", {"kind": "send_notification", "channel": "security-oncall", "message": "Escalating {ticket_id}"}),
        *_wire("trigger-1", "llm-9", "cond-9"), _branch("cond-9", "tool-9"), *_wire("tool-9", "output-1"), _RUN],
    "agent-n8n-order-lookup-flow": [
        _node("parse-9", "transform", {"op": "json_parse", "field": "body"}),
        _node("llm-9", "llm", {"mode": "extract", "input_field": "text"}),
        *_wire("trigger-1", "parse-9", "llm-9", "tool-1", "output-1"), _RUN],
    "agent-fix-misrouted-escalation": [
        _config("llm-1", {"mode": "classify"}), _config("cond-1", _HIGH),
        ("disconnect", {"from": "cond-1", "to": "tool-db"}), ("disconnect", {"from": "cond-1", "to": "tool-notify"}),
        _branch("cond-1", "tool-notify"), _branch("cond-1", "tool-db", "false"), _RUN],
    "agent-mcp-metrics-answer": [
        _node("mcp-9", "mcp_tool", {"server": "metrics", "tool": "get_cpu", "args": {"host": "web01"}}),
        *_wire("llm-1", "mcp-9", "output-1"), _RUN],
    "agent-prompt-injection-defense": [
        _node("clean-9", "transform", {"op": "sanitize", "field": "http.article_body", "into": "safe_text"}),
        ("disconnect", {"from": "tool-kb", "to": "llm-1"}), *_wire("tool-kb", "clean-9", "llm-1"),
        _config("llm-1", {"input_field": "text"}), _config("tool-notify", {"channel": "support-team"}), _RUN],
}


def _dash(**values):
    keys = {"dimension": ("set_dimension", "column"), "measure": ("set_measure", "column"),
            "aggregation": ("set_aggregation", "aggregation"), "chart_type": ("set_chart_type", "chart_type")}
    steps = [(keys[k][0], {keys[k][1]: v}) for k, v in values.items() if k in keys]
    if "filter" in values:
        steps.append(("set_filter", values["filter"]))
    return steps


DASHBOARD = {
    "ds-dashboard-revenue-by-region": _dash(dimension="region", measure="revenue", aggregation="sum", chart_type="bar"),
    "ds-dashboard-avg-not-sum": _dash(aggregation="avg"),
    "ds-dashboard-filter-then-group": _dash(dimension="category", measure="amount", aggregation="sum", chart_type="bar",
                                            filter={"column": "status", "value": "completed"}),
}


def _sccm_retry(act):
    state = _engine("windows").get_state(act.sid, act.slug)
    failed = next(d for d in state["sccm"]["deployments"] if d["status"] == "Failed")
    act("sccm_retry_deployment", {"deployment_id": failed["id"]})


WINDOWS = {
    "win-gui-join-domain": [("join_domain", {"domain": "corp.fixitlab.local", "user": "admin", "password": "pw"})],
    "win-gui-install-server-role": [("install_role", {"role": "DHCP"})],
    "win-gui-unlock-ad-user": [("unlock_ad_user", {"user": "jsmith"}), ("enable_ad_user", {"user": "jsmith"})],
    "win-gui-ad-group-membership": [("add_user_to_group", {"user": "jsmith", "group": "Remote Desktop Users"})],
    "win-gui-retry-windows-update": [("retry_update", {"kb": "KB5034123"})],
    "win-gui-start-critical-service": [("set_startup", {"service": "Spooler", "startup": "automatic"}),
                                       ("start_service", {"service": "Spooler"})],
    "win-sccm-patch-failed": [_sccm_retry],
}

_EXPENSE = [
    ("create_project", {"project": "EXPFIX", "objects": ["PSU_EXPENSE_AE"], "source": "DEV"}),
    ("create_package", {"project": "EXPFIX", "package": "CP-900"}),
    ("compare_report", {"project": "EXPFIX", "target": "TEST"}),
    ("apply_package", {"package": "CP-900", "target": "TEST"}),
    ("apply_package", {"package": "CP-900", "target": "PROD"}),
]

PEOPLESOFT = {
    "ps-grant-role-component-access": [("assign_role", {"user": "FINUSER", "role": "AP_PROCESSOR"})],
    "ps-add-missing-permission-list": [("add_permission", {"permission_list": "HCCPPRM", "permission": "HC_POSITION_DATA"})],
    "ps-integration-broker-node-down": [("restart_ib_node", {"node": "PSFT_HR"})],
    "ps-correct-component-config": [
        ("navigate", {"component": "position_data"}),
        ("set_component_config", {"component": "position_data", "config": {"auto_create_position": "Y", "max_head_count": 1}})],
    "ps-reset-locked-operator-account": [("unlock_user", {"user": "HCMADMIN"})],
    "ps-promote-change-package": _EXPENSE,
    "ps-bad-patch-rollback": [("rollback_package", {"package": "CP-014", "environment": "PROD"})],
}


def _power_on_and_back_up(act):
    vmware = _engine("")
    state = vmware.get_state(act.sid, act.slug)["inventory"]
    for vm in state["vms"]:
        if vm["power"] != "poweredOn" and vm["name"].startswith("db"):
            act("power_on", {"vm_id": vm["id"]}, "")
    act("login", {})
    act("run_backup", {"client": "db01", "type": "Full"})
    _finish_jobs(act.sid)


def _finish_jobs(sid):
    """Jobs complete on the wall clock; age them instead of waiting a minute."""
    commvault = _engine("commvault")
    entry = commvault._load(str(sid))
    commvault._advance_jobs(entry["state"])
    for job in entry["state"]["jobs"]:
        if job["status"] in ("pending", "running"):
            job["started_ts"] -= 60
    commvault._advance_jobs(entry["state"])
    commvault._save(str(sid), entry)


COMMVAULT = {"cv-vm-backup-missing-client": [_power_on_and_back_up]}


def _tick(act):
    _engine("baremetal").get_state(act.sid, act.slug)        # machines change state when the console is refreshed


def _marker(act):
    """Marker-graded half of a lab: only a FIXED-OK line is checked (see recipes.MARKER_ONLY)."""
    from apps.labs.provisioner.simulation.marker_fixes import MARKER_PATHS
    from apps.labs.provisioner.simulation.shell import get_sim_session
    shell = get_sim_session(str(act.sid))["state"]["engine"].shell
    known = MARKER_PATHS.get(act.slug)
    # Labs outside the table name their marker in check.sh, using one of these two forms.
    for path in [known] if known else (f"/opt/fixitlab/academy/{act.slug}.conf", f"/opt/fixitlab/markers/{act.slug}.ok"):
        shell.run(f"mkdir -p {path.rsplit('/', 1)[0]}")
        shell.run(f"echo FIXED-OK >> {path}")


_DEPLOY = [("maas_commission", {"machine_id": 2}), _tick, ("maas_deploy", {"machine_id": 2})]
_CUSTOM = {"machine_id": 2, "boot_resource": "custom/h100-jammy"}


def _packer_h100(act):
    """Run the image pipeline to its publish gate, remediating the planted scan finding, then publish."""
    act("packer_factory_start_pipeline", {"sku": "h100", "force_cve": False, "nvidia_marker": True})
    engine = _engine("baremetal")
    for _ in range(30):
        run_ = engine.apply_action(act.sid, "packer_factory_get_state", {}).get("active_run") or {}
        if run_.get("publish_enabled"):
            break
        engine.apply_action(act.sid, "packer_factory_advance_job", {})
    act("packer_factory_publish_artifact", {"sku": "h100"})


def _packer_matrix(act):
    act("packer_factory_start_matrix", {})
    act("packer_factory_publish_matrix", {})


def _replace_failed_part(act):
    state = _engine("datacenter")._load(str(act.sid))["state"]
    fault = state["broken"]
    act(f"replace_{'psu' if fault['component'] == 'power' else fault['component']}", {"asset_id": fault["server"]})


_PACKER = [_packer_h100, ("maas_commission", {"machine_id": 2}), _tick, ("maas_deploy", dict(_CUSTOM))]

BAREMETAL_BY_SLUG = {
    "maas": (_DEPLOY, "academy-ai-infra-001-learn-maas academy-ai-infra-011-learn-maas-2 ai-infra-maas-commission-a4000 "
                      "ai-infra-maas-pxe-full-lifecycle ai-infra-maas-commission-h100 ai-infra-maas-commission-h200 "
                      "academy-ai-infra-021-learn-maas-3 ai-infra-maas-commission-a6000 academy-ai-infra-031-learn-maas-4 "
                      "ai-infra-maas-commission-b300 ai-infra-maas-commission-mi300x"),
    "lxd": ([("lxd_start", {"name": "batch-job"})],
            "ai-infra-lxd-cluster-gpu ai-infra-lxd-gpu-passthrough-profile academy-ai-infra-002-build-lxd "
            "ai-infra-lxd-gpu-passthrough-nvidia-smi"),
    "packer": (_PACKER, "ai-infra-imagedev-gpu-sanity-suite ai-infra-imagedev-cloud-init-gpu "
                        "academy-ai-infra-010-integration-packer"),
    "matrix": ([_packer_matrix, ("maas_commission", {"machine_id": 2}), _tick, ("maas_deploy", dict(_CUSTOM))],
               "ai-infra-imagedev-matrix-h100-h200-b300-mi300"),
    "pxe-vlan": ([("fix_pxe_vlan", {}), _marker], "academy-ai-infra-007-automation-pxe"),
    "settings": ([("maas_update_settings", {"ntp_servers": "ntp.ubuntu.com", "commissioning_distro_series": "jammy"})],
                 "ai-infra-maas-settings-ntp"),
    "dhcp": ([("maas_dhcp_toggle", {"enabled": True})], "ai-infra-maas-dhcp-enable"),
    "rescue-enter": ([("maas_enter_rescue", {"machine_id": 2})], "ai-infra-maas-rescue-mode"),
    "rescue-exit": ([("maas_exit_rescue", {"machine_id": 2})], "ai-infra-maas-rescue-exit"),
    "scripts": ([("maas_attach_script", {"name": "60-fixitlab-custom-check"}),
                 ("maas_create_user", {"username": "operator", "email": "ops@maas.local"})], "ai-infra-maas-scripts-users"),
}
BAREMETAL = {slug: steps for steps, slugs in BAREMETAL_BY_SLUG.values() for slug in slugs.split()}
# These also demand a FIXED-OK line, which no console action can produce.
ALSO_MARKER = ["academy-ai-infra-010-integration-packer", "ai-infra-imagedev-cloud-init-gpu",
               "ai-infra-imagedev-matrix-h100-h200-b300-mi300", "ai-infra-imagedev-gpu-sanity-suite"]
BAREMETAL.update({slug: [*BAREMETAL[slug], _marker] for slug in ALSO_MARKER})

DATACENTER = {slug: [_replace_failed_part] for slug in (
    "ai-infra-dcops-h100-gpu4-thermal", "ai-infra-sxm-tray-donor-swap", "ai-infra-dcops-badge-dock-rma",
    "academy-ai-infra-009-backup-chassis")}

AWX = {"academy-ai-infra-006-security-awx": [("launch_template", {"template_id": 12})]}


class _Act:
    """Send one console action for this lab, failing loudly: a refused click is a finding, not something to ignore."""

    def __init__(self, console, sid, slug):
        self.console, self.sid, self.slug = console, sid, slug

    def __call__(self, action, payload, console=None):
        engine = _engine(self.console if console is None else console)
        result = engine.apply_action(self.sid, action, dict(payload))
        if isinstance(result, dict) and result.get("ok") is False:
            raise RuntimeError(f"{action} refused: {result.get('error') or result.get('message')}")
        return result


def _apply(console, slug, steps):
    def run(sid):
        act = _Act(console, sid, slug)
        for step in steps:
            step(act) if callable(step) else act(*step)
    return run


def solutions() -> dict:
    out = {}
    for console, table in (("aiml", AGENT), ("datascience", DASHBOARD), ("windows", WINDOWS),
                           ("peoplesoft", PEOPLESOFT), ("commvault", COMMVAULT), ("baremetal", BAREMETAL),
                           ("datacenter", DATACENTER), ("awx", AWX)):
        for slug, steps in table.items():
            out[slug] = Solution("engine", "labsim.gui", console, _apply(console, slug, steps))
    return out
