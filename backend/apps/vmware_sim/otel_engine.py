"""OpenTelemetry console engine (Collector config + SDK settings + backends) for the graded `otel-*` labs.

Same contract as the sibling engines: get_state / apply_action / drop_session, `_ensure` (alias used by the provisioner),
validate_otel_lab, lab_task_results, validate_otel_task. The learner EDITS two files and applies them; there is NO "fix" action.
What the backends then contain is computed by otel_sim from the applied files (never stored), so it cannot be edited or faked.
"""

from __future__ import annotations

import copy
import difflib
import json
import re
import time

from apps.labs.provisioner.simulation import sim_adapters, sim_store

from . import cfglab
from . import graded_labs
from . import mesh_shell
from . import otel_collector as oc
from . import otel_http
from . import otel_labs as ol
from . import otel_sim as S
from .otel_labs import LABS

PREFIX = "otel"
cfglab.register(PREFIX, resources=sim_adapters.otel)
EDITABLE = ("collector.yaml", "services.yaml")
MAX_FILE = 60_000
CMD_LOG_CAP = 80


def _sandbox_state() -> dict:
    from .otel_labs_a import world
    from .otel_labs_b import _std
    st: dict = {}
    ol.setup(st, world(), _std(logs=False), ol.svc_yaml())
    st["graded"] = False
    return st


def _ensure(session_id: str, scenario_slug: str = "") -> dict:
    sid = str(session_id)
    entry = cfglab.load_session(PREFIX, sid)
    if entry is None:
        if LABS.has_lab(scenario_slug):
            st: dict = {}
            LABS.setup_lab(st, scenario_slug)
        else:
            st = _sandbox_state()
        entry = {"session_id": sid, "scenario_slug": scenario_slug, "state": st, "created": time.time(), "cmdlog": []}
        cfglab.save_session(PREFIX, sid, entry)
    return entry


_ensure_session = _ensure


def drop_session(session_id: str) -> None:
    cfglab.drop(PREFIX, str(session_id))


# ------------------------------------------------------------------------------------------------ views

def _trace_rows(res: S.Result, limit: int = 60, detail: bool = True) -> tuple[list[dict], int]:
    by: dict[str, list] = {}
    for s in res.visible("traces", "tempo") + [s for b, st in res.stores.items() if b != "tempo" for s in st.get("traces", [])]:
        by.setdefault(s["trace_id"], []).append(s)
    rows = []
    for tid, sp in by.items():
        sp.sort(key=lambda x: (x["start"], x["parent_id"] is not None))
        roots = [x for x in sp if x["parent_id"] is None]
        root = roots[0] if roots else sp[0]
        t0 = min(x["start"] for x in sp)
        rows.append({"trace_id": tid[:16], "root": f"{root['res'].get('service.name', '?')}: {root['name']}", "spans": len(sp),
                     "services": sorted({x["res"].get("service.name", "?") for x in sp}), "roots": len(roots),
                     "detail": [] if not detail else [{"id": x["span_id"], "parent": x["parent_id"], "service": x["res"].get("service.name", "?"), "name": x["name"],
                                 "offset_ms": x["start"] - t0, "duration_ms": x["end"] - x["start"], "status": "error" if x["status_code"] == 2 else "ok",
                                 "kind": {1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}.get(x["kind"], "unspecified"),
                                 "attrs": {k: str(v) for k, v in sorted(x["attrs"].items())}, "resource": {k: str(v) for k, v in sorted(x["res"].items())},
                                 "message": x.get("status_msg", "")} for x in sp],
                     "duration_ms": max(x["end"] for x in sp) - min(x["start"] for x in sp),
                     "status": "error" if any(x["status_code"] == 2 for x in sp) else "ok", "start": min(x["start"] for x in sp)})
    rows.sort(key=lambda r: r["start"])
    return rows[:limit], len(rows)


def _metric_rows(res: S.Result, limit: int = 80) -> tuple[list[dict], int]:
    last: dict = {}
    for b, st in res.stores.items():
        for it in sorted(st.get("metrics", []), key=lambda x: x["arrival"]):
            if it["arrival"] <= res.world["observe_after_ms"]:
                last[(it["name"], json.dumps(it["attrs"], sort_keys=True), it["res"].get("service.name"))] = (b, it)
    rows = []
    for (name, attrs, svc), (b, it) in last.items():
        rows.append({"name": name, "service": svc, "labels": json.loads(attrs), "backend": b, "type": it["kind"],
                     "temporality": it.get("temporality", ""), "value": (it["value"] if it["kind"] == "sum" else None),
                     "count": it.get("count"), "sum": round(it["sum"], 4) if it.get("sum") is not None else None})
    rows.sort(key=lambda r: (r["name"], r["service"] or "", json.dumps(r["labels"], sort_keys=True)))
    return rows[:limit], len(rows)


def _log_rows(res: S.Result, limit: int = 60) -> tuple[list[dict], int]:
    items = sorted(res.visible("logs"), key=lambda x: x["time"])
    return [{"time_ms": i["time"], "service": i["res"].get("service.name"), "severity": i["severity"], "body": i["body"],
             "trace_id": (i.get("trace_id") or "")[:16], "attrs": i.get("attrs", {})} for i in items[:limit]], len(items)


def _views(state: dict) -> dict:
    res = ol.run_state(state)
    tr, ntr = _trace_rows(res)
    mr, nmr = _metric_rows(res)
    lr, nlr = _log_rows(res)
    sdk = {n: res.sdk_diag.get(n, []) for n in res.sdk}
    return {
        "collector": {"status": res.status, "detail": res.status_detail, "log": res.collector_log[-60:], "debug_lines": res.debug_lines,
                      "pipelines": [{"id": pl.pid, "signal": pl.signal, "receivers": list(pl.receivers), "processors": list(pl.processors), "exporters": list(pl.exporters)}
                                    for pl in res.col.pipelines.values()] if res.col.ok else [],
                      "extensions": list(res.col.extensions) if res.col.ok else [],
                      "oom": res.oom, "errors": res.col.errors, "stage": res.col.stage, "warnings": res.col.warnings},
        "sdk": [{"service": n, "resource_service_name": s.res.get("service.name"), "protocol": s.proto,
                 "endpoint": f"{s.scheme}://{s.host}:{s.port}", "propagators": s.propagators,
                 "sampler": ("parentbased_" if s.parentbased else "") + s.sampler + (f"({s.ratio})" if s.sampler == "traceidratio" else ""),
                 "exports_ok": res.reach.get((n, "traces"), (False, ""))[0], "messages": sdk[n]} for n, s in res.sdk.items()],
        "traces": {"rows": tr, "total": ntr}, "metrics": {"rows": mr, "total": nmr}, "logs": {"rows": lr, "total": nlr},
        "summary": {"spans_stored": len(res.visible("traces")), "traces_stored": ntr, "metric_series": nmr, "logs_stored": nlr,
                    "requests_sent": len(res.truth)},
    }


def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    st = entry["state"]
    files = [{"name": n, "content": st["files"][n], "editable": True, "dirty": st["files"][n] != st["applied"][n]} for n in EDITABLE]
    files += [{"name": n, "content": c, "editable": False, "dirty": False} for n, c in (st.get("readonly") or {}).items()]
    graded = bool(st.get("graded"))
    return {"session_id": str(session_id), "scenario_slug": entry.get("scenario_slug") or scenario_slug, "graded": graded,
            "goal": st.get("goal"), "files": files, "views": _views(st), "commands": entry.get("cmdlog", [])[-CMD_LOG_CAP:],
            "lab": LABS.lab_block(st, st["lab_slug"]) if graded else None,
            "limitations": (LABS.labs[st["lab_slug"]]["limitations"] if graded else ol.LIMITATIONS)}


# ------------------------------------------------------------------------------------------------ CLI

HELP = """commands:
  ls | cat <file> | diff <file>
  otelcol validate --config <file>      validate a Collector configuration (saved file)
  otelcol components                    list the component types this Collector build knows
  kubectl apply -f <file>               deploy collector.yaml (restarts the Collector) or services.yaml (restarts the Deployments)
  kubectl get pods
  kubectl describe pod otel-collector
  kubectl logs deploy/<name>            otel-collector, frontend, checkout, payment, inventory ...
  backend traces [--service S] [--status error] [--min-spans N]
  backend trace <trace-id-prefix>
  backend metrics [name-substring]
  backend logs [--severity ERROR] [--service S] [--trace <id-prefix>]
  backend summary
  (backend is a neutral query tool for Tempo/Prometheus/Loki, not their real CLIs)
  curl [-s] [-i] [-X POST] [-H ..] [-d ..] <url>   the HTTP surfaces: http://otel-collector:13133/ (health_check), :8889/metrics (prometheus exporter),
       :4318/v1/traces (OTLP/HTTP), http://prometheus:9090/api/v1/query?query=..., http://tempo:3200/api/search?tags=service.name=payment,
       http://tempo:3200/api/traces/<id>, http://loki:3100/loki/api/v1/query_range?query={service_name="payment"}
  kubectl set env deploy/<service> NAME=value ... | NAME-     (same effect as editing and applying services.yaml)
  kubectl get cm otel-collector-config -o yaml | kubectl rollout restart deploy/<name>
  pipes and loops work: for i in $(seq 1 5); do curl -s ...; done | sort | uniq -c ; ... | grep ... | head"""


def _table(rows: list[list], header: list[str]) -> str:
    cols = [header] + [[str(c) for c in r] for r in rows]
    w = [max(len(r[i]) for r in cols) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in cols)


def _validate_text(state: dict, name: str) -> tuple[bool, str]:
    col = oc.load(state["files"][name], state["world"]["collector_env"])
    if col.ok:
        extra = ("\n" + "\n".join(f"warning: {w}" for w in col.warnings)) if col.warnings else ""
        return True, "Config validation succeeded." + extra
    return False, "\n".join(f"Error: {e}" for e in col.errors) + f"\n(stage: {col.stage})"


def _flag(args: list[str], name: str, default=None):
    if name in args:
        i = args.index(name)
        return args[i + 1] if i + 1 < len(args) else default
    return default


def _cmd(state: dict, line: str) -> tuple[bool, str]:
    """One console line: shell syntax (for loops, pipes, $( ), ;, &&) on top of the single-command interpreter."""
    return mesh_shell.run({"state": state}, line, lambda e, l: _cmd_simple(e["state"], l))


def _cmd_simple(state: dict, line: str) -> tuple[bool, str]:
    try:
        a = cfglab.split_cmd(line)
    except ValueError as exc:
        return False, str(exc)
    if not a:
        return True, ""
    c = a[0]
    if c == "help":
        return True, HELP
    if c == "ls":
        return True, "\n".join(list(EDITABLE) + list((state.get("readonly") or {})))
    if c in ("cat", "diff"):
        if len(a) < 2:
            return False, f"usage: {c} <file>"
        n = a[1]
        if c == "cat":
            txt = state["files"].get(n) or (state.get("readonly") or {}).get(n)
            return (True, txt) if txt is not None else (False, f"{n}: No such file")
        if n not in EDITABLE:
            return False, f"{n}: no such editable file"
        d = list(difflib.unified_diff(state["applied"][n].splitlines(), state["files"][n].splitlines(), "applied/" + n, "saved/" + n, lineterm=""))
        return True, "\n".join(d) or "(no difference between the saved file and what is deployed)"
    if c in ("otelcol", "otelcol-contrib"):
        if a[1:2] == ["components"]:
            lines = []
            for kind, table in (("receivers", oc.RECEIVERS), ("processors", oc.PROCESSORS), ("exporters", oc.EXPORTERS),
                                ("connectors", oc.CONNECTORS), ("extensions", {e: None for e in oc.EXTENSIONS})):
                lines.append(f"{kind}: " + " ".join(f"{t}{'' if t in oc.MODELLED else '*'}" for t in sorted(table)))
            lines.append("(* accepted by the config grammar but not simulated: it does nothing in this lab)")
            return True, "\n".join(lines)
        if a[1:2] == ["validate"]:
            f = _flag(a, "--config") or next((x.split("=", 1)[1] for x in a if x.startswith("--config=")), None)
            if f and f.startswith("file:"):
                f = f[5:]
            if f in ("/etc/otelcol/config.yaml", "/etc/otelcol-contrib/config.yaml", "./collector.yaml"):
                f = "collector.yaml"
            if f != "collector.yaml":
                return False, "Error: --config must be collector.yaml (the file shown in the editor)"
            return _validate_text(state, f)
        return False, "usage: otelcol validate --config <file> | otelcol components"
    if c == "kubectl":
        sub = a[1] if len(a) > 1 else ""
        if sub == "apply":
            f = _flag(a, "-f")
            if f not in EDITABLE:
                return False, f"error: the path \"{f}\" does not exist (files: {', '.join(EDITABLE)})"
            return _apply(state, f)
        if sub == "get" and a[2:3] in (["pods"], ["pod"]):
            res = ol.run_state(state)
            rows = [["otel-collector-7d9c5f8b6-x2k4p", "1/1" if res.status == "running" else "0/1",
                     {"running": "Running", "crashloop": "CrashLoopBackOff", "notready": "Running"}[res.status] if res.status != "notready" else "Running (not ready)",
                     "1" if res.oom else "0"]]
            rows += [[f"{n}-5c6d8f7b9-{i}", "1/1", "Running", "0"] for i, n in enumerate(state["world"]["services"])]
            return True, _table(rows, ["NAME", "READY", "STATUS", "RESTARTS"])
        if sub == "describe":
            res = ol.run_state(state)
            return True, (f"Name: otel-collector\nStatus: {res.status}\nLimits: memory {state['world']['collector_limit_mib']}Mi\n"
                          f"Last State: {'Terminated (OOMKilled)' if res.oom else 'n/a'}\nDetail: {res.status_detail or 'none'}")
        if sub == "set" and a[2:3] == ["env"]:
            return _set_env(state, a[3:])
        if sub == "rollout" and a[2:3] == ["restart"]:
            tgt = next((x for x in a[3:] if not x.startswith("-")), "").replace("deployment/", "").replace("deploy/", "")
            if tgt == "otel-collector":
                state["history"].append(("restart", tgt))
                return True, "deployment.apps/otel-collector restarted"
            if tgt in state["world"]["services"]:
                state["history"].append(("restart", tgt))
                return True, f"deployment.apps/{tgt} restarted"
            return False, f'Error from server (NotFound): deployments.apps "{tgt}" not found'
        if sub == "get" and a[2:3] in (["cm"], ["configmap"], ["configmaps"]):
            body = "\n".join("    " + ln for ln in state["applied"]["collector.yaml"].splitlines())
            return True, ("apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: otel-collector-config\n  namespace: observability\ndata:\n  config.yaml: |\n" + body)
        if sub == "get" and a[2:3] in (["deploy"], ["deployment"], ["deployments"]):
            rows = [["otel-collector", "1/1", 1, 1, "5m"]] + [[n, "1/1", 1, 1, "5m"] for n in state["world"]["services"]]
            return True, _table(rows, ["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "AGE"])
        if sub == "logs":
            tgt = next((x for k, x in enumerate(a[2:], 2) if not x.startswith("-") and a[k - 1] not in ("-n", "--namespace", "-c", "--container", "--tail", "--since")), "")
            tgt = tgt.replace("deploy/", "").replace("deployment/", "")
            res = ol.run_state(state)
            if tgt == "otel-collector":
                out = list(res.collector_log)
                if res.debug_lines:
                    out.append(f"... debug exporter wrote {res.debug_lines} lines during the run")
                return True, "\n".join(out) or "(no warnings or errors)"
            if tgt in res.sdk:
                return True, "\n".join(res.sdk_diag.get(tgt) or ["(no SDK warnings)"])
            return False, f"Error from server (NotFound): deployments.apps \"{tgt}\" not found"
        return False, "unsupported kubectl command (try: apply -f, get pods, describe pod, logs deploy/<name>)"
    if c == "backend":
        return _backend(state, a[1:])
    if c == "curl":
        return otel_http.curl(state, ol.run_state(state), a[1:])
    return False, f"{c}: command not found (type `help`)"


def _set_env(state: dict, a: list[str]) -> tuple[bool, str]:
    """`kubectl set env deploy/<svc> K=V K2-`: edits the Deployment's environment (saves AND applies services.yaml, like a real rollout)."""
    import yaml
    target = next((x for x in a if "/" in x and not x.startswith("-")), "")
    svc = target.split("/", 1)[1] if target.startswith(("deploy/", "deployment/")) else ""
    if svc not in state["world"]["services"]:
        return False, 'error: usage: kubectl set env deploy/<service> NAME=value [NAME2-] (services: ' + ", ".join(state["world"]["services"]) + ")"
    ops = [x for x in a if x != target and not x.startswith("-")]
    if not ops:
        return False, "error: at least one environment variable must be provided (NAME=value or NAME-)"
    try:
        doc = cfglab.load_yaml(state["files"]["services.yaml"])
    except cfglab.YamlError as exc:
        return False, f"error: services.yaml does not parse: {exc}"
    node = doc["services"].setdefault(svc, {})
    env = node.setdefault("env", {})
    msgs = []
    for op in ops:
        if op.endswith("-") and "=" not in op:
            env.pop(op[:-1], None)
            msgs.append(f"{op[:-1]} unset")
        elif "=" in op:
            k, v = op.split("=", 1)
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
                return False, f"error: invalid environment variable name {k!r}"
            env[k] = str(v)
            msgs.append(f"{k} set")
        else:
            return False, f"error: invalid env var spec {op!r}"
    text = "# Per-service environment, as set in each Deployment of namespace 'shop' (values are strings).\n" + yaml.safe_dump(
        {"services": doc["services"]}, sort_keys=False, default_style=None, width=200)
    state["files"]["services.yaml"] = text
    ok, out = _apply(state, "services.yaml")
    return ok, f"deployment.apps/{svc} env updated ({', '.join(msgs)})" + ("" if ok else "\n" + out)


def _backend(state: dict, a: list[str]) -> tuple[bool, str]:
    res = ol.run_state(state)
    sub = a[0] if a else "summary"
    if sub == "summary":
        v = _views(state)["summary"]
        return True, "\n".join(f"{k}: {x}" for k, x in v.items())
    if sub == "traces":
        rows, total = _trace_rows(res, 500, detail=False)
        svc, status, mn = _flag(a, "--service"), _flag(a, "--status"), int(_flag(a, "--min-spans", "0") or 0)
        sel = [r for r in rows if (not svc or svc in r["services"]) and (not status or r["status"] == status) and r["spans"] >= mn]
        out = _table([[r["trace_id"], r["root"], r["spans"], ",".join(r["services"]), r["duration_ms"], r["status"]] for r in sel[:40]],
                     ["TRACE", "ROOT", "SPANS", "SERVICES", "MS", "STATUS"])
        return True, f"{out}\n({len(sel)} of {total} traces; showing {min(40, len(sel))})"
    if sub == "trace":
        pre = a[1] if len(a) > 1 else ""
        sp = [s for s in res.visible("traces") if s["trace_id"].startswith(pre)] if pre else []
        if not sp:
            return False, f"trace {pre or '?'} not found"
        sp.sort(key=lambda x: x["start"])
        lines = [f"trace {sp[0]['trace_id']}  {len(sp)} spans"]
        for s in sp:
            lines.append(f"  {s['res'].get('service.name', '?'):<14} {s['name']:<22} {s['end'] - s['start']:>5} ms  "
                         f"{'ERROR' if s['status_code'] == 2 else 'ok':<5} parent={'-' if not s['parent_id'] else s['parent_id'][:6]}")
            for k, v in sorted(s["attrs"].items()):
                lines.append(f"        {k} = {v}")
        return True, "\n".join(lines)
    if sub == "metrics":
        rows, total = _metric_rows(res, 400)
        pat = a[1] if len(a) > 1 else ""
        sel = [r for r in rows if pat in r["name"]]
        out = _table([[r["name"], r["service"], ",".join(f"{k}={v}" for k, v in r["labels"].items()), r["temporality"],
                       r["value"] if r["value"] is not None else f"count={r['count']} sum={r['sum']}"] for r in sel[:50]],
                     ["METRIC", "SERVICE", "LABELS", "TEMP", "VALUE"])
        return True, f"{out}\n({len(sel)} series of {total}; showing {min(50, len(sel))})"
    if sub == "logs":
        rows, total = _log_rows(res, 500)
        sev, svc, tr = _flag(a, "--severity"), _flag(a, "--service"), _flag(a, "--trace")
        sel = [r for r in rows if (not sev or r["severity"] == sev.upper()) and (not svc or r["service"] == svc) and (not tr or r["trace_id"].startswith(tr))]
        out = _table([[r["time_ms"], r["service"], r["severity"], r["body"], r["trace_id"] or "-"] for r in sel[:40]],
                     ["T(ms)", "SERVICE", "SEV", "BODY", "TRACE"])
        return True, f"{out}\n({len(sel)} of {total} log records; showing {min(40, len(sel))})"
    return False, "usage: backend traces|trace|metrics|logs|summary"


def _apply(state: dict, name: str) -> tuple[bool, str]:
    text = state["files"][name]
    if name == "services.yaml":
        _, errs = S.parse_services(text, state["world"])
        if errs:
            return False, "error: the Deployments are invalid:\n" + "\n".join(f"  {e}" for e in errs)
        state["applied"][name] = text
        state["history"].append(("apply", name))
        return True, "deployment.apps/frontend configured\ndeployment.apps/checkout configured\ndeployment.apps/payment configured\ndeployment.apps/inventory configured\n(rolling restart: SDKs pick up the new environment)"
    col = oc.load(text, state["world"]["collector_env"])
    state["applied"][name] = text
    state["history"].append(("apply", name))
    if col.ok:
        return True, "configmap/otel-collector-config configured\ndeployment.apps/otel-collector restarted (the configuration validated)"
    return True, ("configmap/otel-collector-config configured\ndeployment.apps/otel-collector restarted\n"
                  "WARNING: the Collector rejected its configuration and is in CrashLoopBackOff:\n  " + "\n  ".join(col.errors))


# ------------------------------------------------------------------------------------------------ actions

@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _ensure(session_id)
    st = entry["state"]
    if action == "edit_file":
        name, content = payload.get("file"), payload.get("content")
        if name not in EDITABLE:
            return {"ok": False, "message": f"{name}: this file is read-only or does not exist"}
        if not isinstance(content, str) or len(content) > MAX_FILE:
            return {"ok": False, "message": "content must be text of at most 60 KB"}
        st["files"][name] = content
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": f"saved {name} (not deployed until you apply it)"}
    if action == "reset_file":
        name = payload.get("file")
        if name not in EDITABLE:
            return {"ok": False, "message": f"{name}: no such editable file"}
        st["files"][name] = st["applied"][name]
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": f"{name} reset to what is deployed"}
    if action == "apply_file":
        name = payload.get("file")
        if name not in EDITABLE:
            return {"ok": False, "message": f"{name}: no such editable file"}
        ok, out = _apply(st, name)
        entry["cmdlog"].append({"cmd": f"kubectl apply -f {name}", "ok": ok, "out": out})
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": ok, "message": out.splitlines()[0] if out else ""}
    if action == "promql":
        # read-only: the expression browser of the Prometheus tab (instant queries over what the Collector's prometheus exporter exposes)
        expr = str(payload.get("expr", "")).strip()[:500]
        if not expr:
            return {"ok": False, "error": "enter a PromQL expression, e.g. sum(app_orders_placed_total)"}
        try:
            data = otel_http._promql(ol.run_state(st), expr)
        except otel_http.pq.PromQLError as exc:
            return {"ok": False, "error": str(exc), "message": str(exc)}
        return {"ok": True, "message": f"{len(data['result']) if isinstance(data['result'], list) else 1} result(s)", "promql": data}
    if action == "run_command":
        line = str(payload.get("command", "")).strip()[:500]
        ok, out = _cmd(st, line)
        entry["cmdlog"].append({"cmd": line, "ok": ok, "out": out})
        entry["cmdlog"] = entry["cmdlog"][-CMD_LOG_CAP:]
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": out[:200], "command_ok": ok}
    return {"ok": False, "message": graded_labs.GRADED_REFUSAL + f" (unknown action {action!r})"}


# ------------------------------------------------------------------------------------------------ grading

def validate_otel_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    st = _ensure(session_id, scenario_slug)["state"]
    if not st.get("graded"):
        return False, "NO_VALIDATION_SCRIPT"
    return LABS.validate(st, st["lab_slug"])


def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    st = _ensure(session_id, scenario_slug)["state"]
    if not st.get("graded"):
        return None
    return LABS.task_results(st, st["lab_slug"])


def validate_otel_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    res = lab_task_results(session_id, scenario_slug)
    if res is None:
        return False, "This lab has no per-task checks"
    for r in res:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"
