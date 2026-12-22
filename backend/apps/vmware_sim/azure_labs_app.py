"""Azure application and monitoring labs: App Service and Function misconfiguration, a metric alert that never fires."""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops


def _world(st: dict, vm: str = "vm-ops01") -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-app", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-app", "10.10.2.0/24", "nsg-app")])
    al.add_vm(st, vm, "10.10.2.4", vnet="vnet-prod", subnet="snet-app")


# ── az-webapp-port-https ──────────────────────────────────────────────────────────────────────────────────────────
APP = "app-orders-api"
NEW_DB = "sql-fixitlab-prod.database.windows.net"


def _setup_webapp(st: dict) -> None:
    _world(st)
    st["sql_servers"] = [{"name": "sql-fixitlab-prod", "fqdn": NEW_DB, "state": "Ready"},
                         {"name": "sql-fixitlab-old", "fqdn": "sql-fixitlab-old.database.windows.net", "state": "Decommissioned"}]
    st["app_service_plans"] = [{"id": "asp-prod", "name": "asp-prod", "resource_group": al.RG, "location": al.REGION, "sku": "P1v3", "os": "Linux", "apps": 1}]
    st["web_apps"] = [{"id": "app-orders", "name": APP, "kind": "web", "lab_app": True, "resource_group": al.RG, "location": al.REGION, "plan": "asp-prod",
                       "runtime": "DOCKER|fixitlab/orders-api:1.8", "state": "Running", "url": f"https://{APP}.azurewebsites.net", "https_only": False,
                       "always_on": True, "container_port": 8080, "needs_db": True, "slots": [{"name": "production", "traffic_pct": 100}],
                       "app_settings": [{"name": "DB_HOST", "value": "sql-fixitlab-old.database.windows.net"},
                                        {"name": "WEBSITES_ENABLE_APP_SERVICE_STORAGE", "value": "false"},
                                        {"name": "APPLICATIONINSIGHTS_CONNECTION_STRING", "value": "InstrumentationKey=00000000-lab"}]}]


def _app() -> str:
    return APP


def _port_ok(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, APP)
    return al.ok(ops.setting(a, "WEBSITES_PORT") == str(a["container_port"]), f"WEBSITES_PORT is {ops.setting(a, 'WEBSITES_PORT') or 'not set'}: App Service probes port 80 unless told the container listens on {a['container_port']}")


def _db_ok(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, APP)
    ready = {s["fqdn"] for s in st["sql_servers"] if s["state"] == "Ready"}
    return al.ok(ops.setting(a, "DB_HOST") in ready, f"DB_HOST is {ops.setting(a, 'DB_HOST')}, which is not a Ready SQL server (az sql server list)")


def _https_ok(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, APP)
    return al.ok(a["https_only"] is True, "HTTPS Only is off: plain http requests are served instead of redirected")


def _app_settings_kept(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, APP)
    return al.ok(ops.setting(a, "WEBSITES_ENABLE_APP_SERVICE_STORAGE") == "false" and ops.setting(a, "APPLICATIONINSIGHTS_CONNECTION_STRING"), "An unrelated app setting was removed or changed")


al.LABS.register(
    "az-webapp-port-https",
    title="App Service Returns 503: Container Port, Database Host and HTTPS Only",
    ticket="app-orders-api (a Linux container listening on 8080) returns 503 since the last deploy. After you get it started, security also wants plain HTTP redirected to HTTPS.",
    setup=_setup_webapp,
    tasks=[
        ("logs", "Read the app's log stream and note the first error",
         "App Service > Log stream (az webapp log tail --name app-orders-api).",
         lambda st: al.ok(bool(ops.evidence(st, "app_logs", app=APP)), "Read the log stream of app-orders-api first")),
        ("port", "Tell App Service which port the container listens on (WEBSITES_PORT = 8080)",
         "Settings > Environment variables, or az webapp config appsettings set --settings WEBSITES_PORT=8080.", _port_ok),
        ("db", "Point DB_HOST at the live SQL server instead of the decommissioned one",
         "With the port fixed the log shows a database name error. List the SQL servers and use the Ready one.",
         lambda st: al.ok(_port_ok(st)[0] and _db_ok(st)[0], _port_ok(st)[1] if not _port_ok(st)[0] else _db_ok(st)[1])),
        ("https", "Turn on HTTPS Only and confirm https returns 200 and http redirects",
         "Settings > Configuration > HTTPS Only (az webapp update --https-only true), then probe both schemes.",
         lambda st: al.ok(_port_ok(st)[0] and _db_ok(st)[0] and _https_ok(st)[0] and ops.app_health(st, ops.app_of(st, APP), "https")["status"] == 200
                          and ops.app_health(st, ops.app_of(st, APP), "http")["status"] == 301
                          and any(e.get("status") == 200 for e in ops.evidence(st, "app_probe", app=APP)),
                          "The app must answer 200 on https and 301 on http, and you must have probed it successfully")),
    ],
    constraints=[_app_settings_kept, lambda st: al.ok(ops.app_of(st, APP)["state"] == "Running" and ops.app_of(st, APP)["always_on"], "The app was stopped or Always On was turned off")],
    limitations=al.LIMITS + ["The app is a model: health is derived from WEBSITES_PORT, DB_HOST and HTTPS Only, not from running a container."],
)


# ── az-function-runtime ───────────────────────────────────────────────────────────────────────────────────────────
FUNC = "func-invoices"


def _setup_function(st: dict) -> None:
    _world(st)
    al.add_storage(st, "stfixitlabprod", containers=["invoices"])
    st["function_apps"] = [{"id": "func-invoices", "name": FUNC, "kind": "function", "lab_app": True, "resource_group": al.RG, "location": al.REGION,
                            "plan": "Consumption", "state": "Running", "url": f"https://{FUNC}.azurewebsites.net", "runtime": "python", "version": "3.11",
                            "code_language": "python", "queue": {"name": "invoices-in", "depth": 37},
                            "functions": [{"name": "QueueProcessor", "trigger": "queue", "auth_level": "function", "invocations_24h": 0}],
                            "app_settings": [{"name": "FUNCTIONS_EXTENSION_VERSION", "value": "~4"},
                                             {"name": "FUNCTIONS_WORKER_RUNTIME", "value": "node"},
                                             {"name": "AzureWebJobsStorage", "value": "DefaultEndpointsProtocol=https;AccountName=stfixitlabprd;AccountKey=lab-simulated;EndpointSuffix=core.windows.net"},
                                             {"name": "APPLICATIONINSIGHTS_CONNECTION_STRING", "value": "InstrumentationKey=00000000-lab"}]}]


def _worker_ok(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, FUNC)
    return al.ok(ops.setting(a, "FUNCTIONS_WORKER_RUNTIME") == a["code_language"], f"FUNCTIONS_WORKER_RUNTIME is {ops.setting(a, 'FUNCTIONS_WORKER_RUNTIME')} but the deployed code is {a['code_language']}")


def _store_ok(st: dict) -> tuple[bool, str]:
    a = ops.app_of(st, FUNC)
    acct = ops._storage_account_name(ops.setting(a, "AzureWebJobsStorage") or "")
    return al.ok(bool(acct) and ops.sa_of(st, acct) is not None, f"AzureWebJobsStorage names storage account '{acct or '(none)'}', which does not exist (az storage account list)")


al.LABS.register(
    "az-function-runtime",
    title="Function App Not Processing Its Queue: Worker Runtime and Storage Connection",
    ticket="func-invoices (Python code) stopped processing the invoices-in queue (37 messages waiting) after a configuration change. Find what the host reports and repair the settings without touching the rest.",
    setup=_setup_function,
    tasks=[
        ("logs", "Read the function host's log stream and note both errors",
         "Function app > Log stream (az webapp log tail --name func-invoices).",
         lambda st: al.ok(bool(ops.evidence(st, "app_logs", app=FUNC)), "Read the host log of func-invoices first")),
        ("worker", "Make the worker runtime match the deployed code (python)",
         "az functionapp config appsettings set --settings FUNCTIONS_WORKER_RUNTIME=python.", _worker_ok),
        ("storage", "Point AzureWebJobsStorage at a storage account that exists",
         "Storage accounts lists the real name; az storage account show-connection-string gives the string to paste.", _store_ok),
        ("verify", "Confirm the host is running, the queue drains, and a probe returns 200",
         "Probe the function app after both settings are fixed.",
         lambda st: al.ok(_worker_ok(st)[0] and _store_ok(st)[0] and ops.app_health(st, ops.app_of(st, FUNC))["status"] == 200
                          and any(e.get("status") == 200 for e in ops.evidence(st, "app_probe", app=FUNC)),
                          "Probe func-invoices after fixing both settings; the host must report 200")),
    ],
    constraints=[lambda st: al.ok(ops.setting(ops.app_of(st, FUNC), "FUNCTIONS_EXTENSION_VERSION") == "~4" and ops.setting(ops.app_of(st, FUNC), "APPLICATIONINSIGHTS_CONNECTION_STRING"),
                                  "The runtime version or the Application Insights setting was changed: only the two faulty settings should change")],
    limitations=al.LIMITS + ["The host is a model: health comes from the worker setting and the storage account named in AzureWebJobsStorage; the queue drains instantly once healthy."],
)


# ── az-monitor-alert-silent ───────────────────────────────────────────────────────────────────────────────────────
NEW_RECEIVER = "oncall-sre@fixitlab.example"


def _setup_alert(st: dict) -> None:
    al.reset_world(st)
    al.add_nsg(st, "nsg-web", [])
    al.add_vnet(st, "vnet-prod", "10.10.0.0/16", [("snet-web", "10.10.1.0/24", "nsg-web")])
    al.add_vm(st, "vm-web01", "10.10.1.4", vnet="vnet-prod", subnet="snet-web", pip=("pip-web01", "Static"), workload={"cpu_demand_vcpus": 1.8})
    al.add_vm(st, "vm-web02", "10.10.1.5", vnet="vnet-prod", subnet="snet-web")
    al.add_vm(st, "vm-db01", "10.10.1.6", vnet="vnet-prod", subnet="snet-web")
    ops.vm_of(st, "vm-web02")["metrics"] = {"Percentage CPU": 20.0}
    ops.vm_of(st, "vm-db01")["metrics"] = {"Percentage CPU": 35.0}
    st["monitor"] = {
        "action_groups": [{"name": "ag-oncall", "short_name": "oncall", "receivers": [
            {"name": "former-oncall", "type": "email", "address": "old.oncall@fixitlab.example", "enabled": False}]}],
        "alert_rules": [{"name": "alert-cpu-high", "scopes": [ops.vm_scope(st, ops.vm_of(st, "vm-web02"))], "metric": "Percentage CPU",
                         "operator": "GreaterThan", "threshold": 95.0, "window": "PT5M", "frequency": "PT1M", "severity": 2, "enabled": False,
                         "action_groups": ["ag-oncall"]}]}


def _rule(st: dict) -> dict:
    return st["monitor"]["alert_rules"][0]


def _scoped_web01(st: dict) -> tuple[bool, str]:
    return al.ok(any(ops.last_segment(s) == "vm-web01" for s in _rule(st)["scopes"]), "alert-cpu-high does not target vm-web01 (it is scoped to the wrong VM)")


def _threshold_ok(st: dict) -> tuple[bool, str]:
    r = _rule(st)
    return al.ok(r["operator"] in ("GreaterThan", "GreaterThanOrEqual") and 60 <= float(r["threshold"]) <= 89,
                 f"The condition is CPU {r['operator']} {r['threshold']}: pick a threshold between 60 and 89 so a runaway VM at 90% fires it and a healthy one does not")


def _fires_web01_only(st: dict) -> tuple[bool, str]:
    row = next(a for a in ops.alert_states(st) if a["name"] == "alert-cpu-high")
    return al.ok(row["state"] == "Fired" and "vm-web01" in row["fired_on"] and set(row["fired_on"]) <= {"vm-web01"},
                 f"alert-cpu-high is {row['state']}" + (f": {row['reason']}" if row["reason"] else "") + (" and it also fires on healthy VMs" if row["fired_on"] and set(row["fired_on"]) != {"vm-web01"} else ""))


def _notified(st: dict) -> tuple[bool, str]:
    row = next(a for a in ops.alert_states(st) if a["name"] == "alert-cpu-high")
    return al.ok(f"email:{NEW_RECEIVER}" in row["notified"], f"Nobody would be notified: no enabled receiver for {NEW_RECEIVER} is reachable through the rule's action groups")


al.LABS.register(
    "az-monitor-alert-silent",
    title="High-CPU Alert Never Fires: Disabled Rule, Wrong Scope, Impossible Threshold, Dead Receiver",
    ticket="vm-web01 has been at 90% CPU for hours and nobody was paged. The alert alert-cpu-high exists. The new on-call address is oncall-sre@fixitlab.example (the previous engineer left).",
    setup=_setup_alert,
    tasks=[
        ("enable", "Enable the alert rule alert-cpu-high",
         "Monitor > Alerts > Alert rules (az monitor metrics alert update --enabled true).", lambda st: al.ok(_rule(st)["enabled"], "alert-cpu-high is disabled")),
        ("scope", "Scope the rule to vm-web01, the VM that is actually hot",
         "Add the VM to the rule's scopes (az monitor metrics alert update --add-scopes).", _scoped_web01),
        ("threshold", "Set a threshold a 90% VM crosses: greater than a value between 60 and 89",
         "The current threshold of 95 can never be exceeded by a VM at 90%. Do not go so low that healthy VMs fire.", _threshold_ok),
        ("notify", "Make the alert fire on vm-web01 only, and notify oncall-sre@fixitlab.example through the action group",
         "Add an email receiver to ag-oncall (az monitor action-group update --add-action email ...). The old receiver is disabled.",
         lambda st: al.ok(_rule(st)["enabled"] and _scoped_web01(st)[0] and _threshold_ok(st)[0] and _fires_web01_only(st)[0] and _notified(st)[0],
                          next((m for m in (_fires_web01_only(st)[1], _notified(st)[1]) if m), "not complete yet"))),
    ],
    constraints=[lambda st: al.ok(not any(set(a["fired_on"]) - {"vm-web01"} for a in ops.alert_states(st)), "An alert now fires on a healthy VM"),
                 al.not_deleted("vm-web01", "vm-web02", "vm-db01"),
                 lambda st: al.ok(_rule(st)["metric"] == "Percentage CPU" and len(st["monitor"]["alert_rules"]) == 1, "The rule's metric was changed or the rule was replaced")],
    limitations=al.LIMITS + ["Alerts evaluate immediately from the current CPU figure (a fixed workload divided by vCPUs); frequency, window, severity routing and notification delivery are not simulated."],
)
