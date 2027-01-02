"""istioctl, linkerd, otelcol, the Commvault command line, Solutions Enabler (symcli) and the ansible-* helpers.

symcli and the Commvault commands read and change the same session the web console shows. The mesh tools read the Kubernetes
cluster that kubectl shows.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re

from .tech_cli import CmdOut, Usage, flags, store, unknown

ISTIO_VERSION = "1.23.2"
LINKERD_VERSION = "stable-2.14.10"


# ── service mesh ─────────────────────────────────────────────────────────────

def _cluster(shell):
    return shell.k8s_cluster()


def _pods(cluster, ns: str | None = None):
    return [p for p in cluster.pods if ns is None or p.namespace == ns]


def _injected(pod) -> bool:
    return any(c in ("istio-proxy", "linkerd-proxy") for c in pod.containers)


def _istiod(cluster) -> bool:
    return any(p.namespace == "istio-system" and p.name.startswith("istiod") and p.status == "Running" for p in cluster.pods)


def _ns_opt(opts: dict) -> str | None:
    return opts.get("-n") or opts.get("--namespace")


def _pod_ref(cluster, ref: str, ns: str | None):
    name = ref.split("/", 1)[-1]
    if "." in name and ns is None:
        name, ns = name.split(".", 1)
    for p in _pods(cluster, ns or "default"):
        if p.name == name or (ref.startswith(("deploy/", "deployment/")) and p.owner == name):
            return p
    raise Usage(f"Error: pods \"{name}\" not found")


def istioctl(shell, argv):
    from .k8s_cluster import K8sPod

    args = argv[1:]
    sub = args[0] if args else ""
    if sub in ("", "-h", "--help", "help"):
        return "Istio configuration command line utility\n\nCommands: analyze, install, proxy-config, proxy-status, uninstall, verify-install, version, x"
    cluster = _cluster(shell)
    values = ("-n", "--namespace", "-o", "--output", "--set", "-f", "--filename", "--fqdn", "--level", "--port", "--revision")
    switches = ("-A", "--all-namespaces", "-y", "--skip-confirmation", "--purge", "--remote")
    if sub == "version":
        opts, _ = flags(args[1:], values, switches + ("--short", "-s"), "istioctl version")
        if opts.get("--remote") is False:
            return f"client version: {ISTIO_VERSION}"
        if not _istiod(cluster):
            return f"Istio is not present in the cluster with namespace \"istio-system\"\nclient version: {ISTIO_VERSION}"
        return (f"client version: {ISTIO_VERSION}\ncontrol plane version: {ISTIO_VERSION}\n"
                f"data plane version: {ISTIO_VERSION} ({sum(_injected(p) for p in cluster.pods)} proxies)")
    if sub == "install":
        opts, _ = flags(args[1:], values, switches, "istioctl install")
        for value in [opts[k] for k in ("-f", "--filename") if k in opts]:
            if shell.state.read_file(shell.state.resolve_path(value)) is None:
                raise Usage(f"Error: open {value}: no such file or directory")
        profile = str(opts.get("--set", "profile=default")).partition("profile=")[2] or "default"
        if profile not in ("default", "demo", "minimal", "empty", "preview", "ambient"):
            raise Usage(f"Error: failed to read profile {profile}: unknown profile")
        if not (opts.get("-y") or opts.get("--skip-confirmation")):
            raise Usage(f"This will install the Istio {ISTIO_VERSION} \"{profile}\" profile into the cluster. Proceed? (y/N)\n"
                        "Error: this terminal cannot answer the prompt; re-run with -y")
        if hasattr(cluster, "install_mesh"):  # the company cluster: a real Deployment, and new pods get the sidecar
            if not _istiod(cluster):
                cluster.install_mesh(ISTIO_VERSION)
        elif "istio-system" not in cluster.namespaces:
            cluster.namespaces.append("istio-system")
        if not hasattr(cluster, "install_mesh") and not _istiod(cluster):
            cluster.pods.append(K8sPod("istiod-7f9c6d8b5-q2xvn", namespace="istio-system", image=f"istio/pilot:{ISTIO_VERSION}",
                                       labels={"app": "istiod"}, owner="istiod"))
        return "✔ Istio core installed\n✔ Istiod installed\n✔ Installation complete"
    if sub == "uninstall":
        opts, _ = flags(args[1:], values, switches, "istioctl uninstall")
        if not opts.get("--purge") or not (opts.get("-y") or opts.get("--skip-confirmation")):
            raise Usage("Error: at least one of the --revision or --purge flags must be set, with -y to confirm")
        if hasattr(cluster, "uninstall_mesh"):
            cluster.uninstall_mesh()
        else:
            cluster.pods = [p for p in cluster.pods if p.namespace != "istio-system"]
        return "✔ Uninstall complete"
    if sub == "verify-install":
        flags(args[1:], values, switches, "istioctl verify-install")
        if not _istiod(cluster):
            raise Usage("Error: could not load IstioOperator from cluster: no Istio installation found")
        return "✔ Deployment: istiod.istio-system checked successfully\n✔ Istio is installed and verified successfully"
    if sub == "analyze":
        opts, files = flags(args[1:], values, switches + ("-R", "--recursive"), "istioctl analyze")
        for path in files:
            if shell.state.read_file(shell.state.resolve_path(path)) is None:
                raise Usage(f"Error: open {path}: no such file or directory")
        ns = _ns_opt(opts)
        if ns and ns not in cluster.namespaces:
            raise Usage(f"Error: namespace \"{ns}\" not found")
        targets = [n for n in cluster.namespaces if not n.startswith(("kube-", "istio-"))] if opts.get("-A") or opts.get("--all-namespaces") else [ns or "default"]
        labels = getattr(cluster, "ns_labels", {})
        lines = []
        for n in targets:
            injecting = labels.get(n, {}).get("istio-injection") == "enabled" or "istio.io/rev" in labels.get(n, {})
            if not injecting:
                lines.append(f"Info [IST0102] (Namespace {n}) The namespace is not enabled for Istio injection. Run 'kubectl label namespace {n} "
                             "istio-injection=enabled' to enable it, or 'kubectl label namespace " + n + " istio-injection=disabled' to explicitly mark it as not needing injection.")
            else:
                lines += [f"Warning [IST0103] (Pod {n}/{p.name}) The pod is missing the Istio proxy. This can often be resolved by restarting or redeploying the workload."
                          for p in _pods(cluster, n) if not _injected(p)]
        if not lines:
            return f"\n✔ No validation issues found when analyzing namespace: {targets[0]}."
        return "\n".join(lines)
    if sub in ("proxy-status", "ps"):
        flags(args[1:], values, switches, "istioctl proxy-status")
        if not _istiod(cluster):
            raise Usage("Error: no running Istio pods in \"istio-system\"")
        rows = [f"{p.name + '.' + p.namespace:<44}Kubernetes     SYNCED   SYNCED   SYNCED   SYNCED   istiod-7f9c6d8b5-q2xvn   {ISTIO_VERSION}"
                for p in cluster.pods if _injected(p)]
        return "\n".join([f"{'NAME':<44}{'CLUSTER':<15}CDS      LDS      EDS      RDS      {'ISTIOD':<25}VERSION"] + rows)
    if sub in ("proxy-config", "pc"):
        what = args[1] if len(args) > 1 else ""
        kinds = {"cluster": "cluster", "clusters": "cluster", "c": "cluster", "listener": "listener", "listeners": "listener", "l": "listener",
                 "route": "route", "routes": "route", "r": "route", "endpoint": "endpoint", "endpoints": "endpoint", "ep": "endpoint",
                 "log": "log", "secret": "secret", "s": "secret"}
        if what not in kinds:
            raise unknown("istioctl proxy-config", what or "<missing>")
        opts, pos = flags(args[2:], values, switches, f"istioctl proxy-config {what}")
        if not pos:
            raise Usage(f"Error: proxy-config {what} requires a pod name")
        pod = _pod_ref(cluster, pos[0], _ns_opt(opts))
        if not _injected(pod):
            raise Usage(f"Error: failed to execute command on {pod.name}.{pod.namespace} sidecar: pod has no istio-proxy container")
        kind = kinds[what]
        svcs = [s for s in cluster.services if not opts.get("--fqdn") or opts["--fqdn"] == f"{s.name}.{s.namespace}.svc.cluster.local"]
        if kind == "log":
            return f"{pod.name}.{pod.namespace}:\nactive loggers:\n  rbac: {str(opts.get('--level', 'rbac:warning')).split(':')[-1]}"
        if kind == "secret":
            return "RESOURCE NAME   TYPE           STATUS   VALID CERT\ndefault         Cert Chain     ACTIVE   true\nROOTCA          CA             ACTIVE   true"
        if kind == "endpoint":
            rows = [f"{e:<24}HEALTHY     OK                outbound|{s.port}||{s.name}.{s.namespace}.svc.cluster.local" for s in svcs for e in s.endpoints]
            return "\n".join(["ENDPOINT                STATUS      OUTLIER CHECK     CLUSTER"] + rows)
        rows = [{"name": f"outbound|{s.port}||{s.name}.{s.namespace}.svc.cluster.local", "type": "EDS"} for s in svcs]
        if (opts.get("-o") or opts.get("--output")) == "json":
            return json.dumps(rows, indent=2)
        if kind == "listener":
            return "\n".join(["ADDRESS        PORT   DESTINATION", "0.0.0.0        15006  Inline Route: virtualInbound"] +
                             [f"{s.cluster_ip:<15}{s.port:<7}Cluster: outbound|{s.port}||{s.name}.{s.namespace}.svc.cluster.local" for s in svcs])
        if kind == "route":
            return "\n".join(["NAME    DOMAINS                                 MATCH   VIRTUAL SERVICE"] +
                             [f"{s.port:<8}{s.name + '.' + s.namespace + '.svc.cluster.local':<40}/*" for s in svcs])
        return "\n".join(["SERVICE FQDN                                 PORT   DIRECTION   TYPE"] +
                         [f"{s.name + '.' + s.namespace + '.svc.cluster.local':<45}{s.port:<7}outbound    EDS" for s in svcs])
    raise unknown("istioctl", sub)


def linkerd(shell, argv):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub in ("", "-h", "--help", "help"):
        return "linkerd manages the Linkerd service mesh.\n\nCommands: check, version"
    cluster = _cluster(shell)
    installed = any(p.namespace == "linkerd" for p in cluster.pods)
    if sub == "version":
        flags(args[1:], (), ("--client", "--short", "--proxy"), "linkerd version")
        return f"Client version: {LINKERD_VERSION}\nServer version: {LINKERD_VERSION if installed else 'unavailable'}"
    if sub == "check":
        opts, _ = flags(args[1:], ("-n", "--namespace"), ("--pre", "--proxy"), "linkerd check")
        head = "kubernetes-api\n--------------\n√ can initialize the client\n√ can query the Kubernetes API\n\n"
        if opts.get("--pre"):
            return head + "pre-kubernetes-setup\n--------------------\n√ control plane namespace does not already exist\n\nStatus check results are √"
        if not installed:
            return CmdOut(head + "linkerd-existence\n-----------------\n× control plane namespace exists\n    The \"linkerd\" namespace does not exist\n\nStatus check results are ×", 1)
        head += "linkerd-existence\n-----------------\n√ control plane namespace exists\n√ control plane pods are ready\n\n"
        if "cert-expired" in (getattr(shell.state, "scenario_slug", "") or ""):
            return CmdOut(head + "linkerd-identity\n----------------\n√ certificate config is valid\n× issuer cert is within its validity period\n"
                          "    issuer certificate is not valid anymore. Expired on 2026-12-01T00:00:00Z\n\nStatus check results are ×", 1)
        return head + "Status check results are √"
    raise unknown("linkerd", sub)


# ── OpenTelemetry Collector binary ───────────────────────────────────────────

def otelcol(shell, argv):
    from apps.vmware_sim import otel_collector as oc

    prog, args = argv[0].rsplit("/", 1)[-1], argv[1:]
    if args[:1] in (["--version"], ["-v"]):
        return f"{prog} version 0.104.0"
    if not args or args[0] in ("-h", "--help", "help"):
        return f"Usage:\n  {prog} [flags]\n  {prog} [command]\n\nAvailable Commands: components, validate"
    if args[0] == "components":
        table = (("receivers", oc.RECEIVERS), ("processors", oc.PROCESSORS), ("exporters", oc.EXPORTERS),
                 ("connectors", oc.CONNECTORS), ("extensions", oc.EXTENSIONS))
        return "buildinfo:\n    command: " + prog + "\n    version: 0.104.0\n" + "".join(
            f"{kind}:\n" + "".join(f"    - name: {n}\n" for n in sorted(names)) for kind, names in table).rstrip()
    if args[0] == "validate":
        opts, _ = flags(args[1:], ("--config",), (), f"{prog} validate")
        path = opts.get("--config", "")
        if not path:
            raise Usage("Error: at least one config flag must be provided")
        path = path.removeprefix("file:")
        text = shell.state.read_file(shell.state.resolve_path(path))
        if text is None:
            raise Usage(f"Error: failed to get config: cannot resolve the configuration: unable to read the file {path}: no such file or directory")
        col = oc.load(text, dict(getattr(shell.state, "env_vars", {}) or {}))
        if col.ok:
            return "\n".join(f"warn: {w}" for w in col.warnings)
        return CmdOut("Error: failed to get config: invalid configuration: " + "; ".join(col.errors), 1)
    if args[0].startswith("--config"):
        raise Usage(f"The collector runs as a service on this host; use `systemctl restart otelcol`, or `{prog} validate --config <file>` to check a file")
    raise unknown(prog, args[0])


# ── Commvault command line ───────────────────────────────────────────────────

def _sid(shell) -> str:
    return str(getattr(shell.state, "session_id", "") or "terminal-" + shell.state.hostname)


def _cv(shell) -> dict:
    from apps.vmware_sim import commvault_engine as ce
    return ce.get_state(_sid(shell), getattr(shell.state, "scenario_slug", "") or "")["state"]


def _cv_login_required(shell) -> None:
    if not store(shell, "qlogin", {"user": ""})["user"]:
        raise Usage("Error 0x9: You are not logged into the CommServe. Please run qlogin first.", 2)


def _rows(header: list[str], rows: list[list]) -> str:
    table = [header] + [[str(c) for c in r] for r in rows]
    width = [max(len(r[i]) for r in table) for i in range(len(header))]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip()  # noqa: E731
    return "\n".join([line(table[0]), "  ".join("-" * w for w in width)] + [line(r) for r in table[1:]])


def qlogin(shell, argv):
    from apps.vmware_sim import commvault_engine as ce
    args = argv[1:]
    opts = {args[i]: args[i + 1] for i in range(0, len(args) - 1) if args[i].startswith("-")}
    user = opts.get("-u")
    if not user:
        raise Usage("Usage: qlogin -u <user> [-ps <password>] [-cs <commserve>]", 2)
    _cv(shell)
    ce.apply_action(_sid(shell), "login", {"user": user})
    store(shell, "qlogin", {"user": ""})["user"] = user
    return "User logged in successfully."


def qlogout(shell, argv):
    store(shell, "qlogin", {"user": ""})["user"] = ""
    return "User logged out successfully."


def qlist(shell, argv):
    args = argv[1:]
    what = args[0].lower() if args else ""
    _cv_login_required(shell)
    state = _cv(shell)
    client = args[args.index("-c") + 1] if "-c" in args[:-1] else None
    if what == "client":
        return _rows(["CLIENT NAME", "OS", "IP", "STATUS", "PROTECTION"],
                     [[c["name"], c.get("os", ""), c.get("ip", ""), c.get("status", ""), c.get("backup_health", "")] for c in state.get("clients", [])])
    if what == "job":
        return _rows(["JOBID", "OPERATION", "SUBCLIENT", "TYPE", "STATUS", "PROGRESS"],
                     [[j["id"], j.get("kind", ""), j.get("subclient", ""), j.get("type", ""), j.get("status", ""), f"{j.get('progress', 0)}%"]
                      for j in state.get("jobs", [])])
    if what == "mediaagent":
        return _rows(["MEDIAAGENT", "STATUS", "OS", "STREAMS", "FREE GB"],
                     [[m["name"], m.get("status", ""), m.get("os", ""), m.get("streams", ""), m.get("free_space_gb", "")] for m in state.get("media_agents", [])])
    if what in ("storagepolicy", "storagepolicies"):
        return _rows(["STORAGE POLICY", "ENABLED", "RETENTION DAYS", "LIBRARY"],
                     [[p["name"], "Yes" if p.get("enabled", True) else "No", p.get("retention_days", ""), p.get("library", "")] for p in state.get("storage_policies", [])])
    if what == "library":
        return _rows(["LIBRARY", "TYPE", "CAPACITY GB", "USED GB"],
                     [[lib["name"], lib.get("type", ""), lib.get("capacity_gb", ""), lib.get("used_gb", "")] for lib in state.get("libraries", [])])
    if what in ("subclient", "backupset"):
        if not client:
            raise Usage(f"Usage: qlist {what} -c <client>", 2)
        rows = [[s.get("client", ""), s.get("name", ""), s.get("policy", ""), ",".join(s.get("content") or [])]
                for s in state.get("subclients", []) if s.get("client") == client]
        if not rows:
            raise Usage(f"Error 0x100: Client [{client}] has no subclient, or does not exist.", 2)
        return _rows(["CLIENT", "SUBCLIENT", "STORAGE POLICY", "CONTENT"], rows)
    raise Usage("Usage: qlist <client|job|mediaagent|storagepolicy|library|subclient|backupset> [-c <client>]", 2)


def qoperation(shell, argv):
    from apps.vmware_sim import commvault_engine as ce
    args = argv[1:]
    if not args:
        raise Usage("Usage: qoperation backup -c <client> [-b Full|Incremental|Differential]", 2)
    _cv_login_required(shell)
    opts = {args[i]: args[i + 1] for i in range(1, len(args) - 1) if args[i].startswith("-")}
    if args[0] != "backup":
        raise Usage(f"qoperation {args[0]}: only `backup` is available from this command line; use the Command Center console for other operations", 2)
    client = opts.get("-c")
    if not client:
        raise Usage("Error: -c <client> is required", 2)
    if not any(c["name"] == client for c in _cv(shell).get("clients", [])):
        raise Usage(f"Error 0x100: Client [{client}] does not exist.", 2)
    kind = {"full": "Full", "incremental": "Incremental", "incr": "Incremental", "differential": "Differential"}.get(opts.get("-b", "Incremental").lower())
    if not kind:
        raise Usage("Error: -b must be Full, Incremental or Differential", 2)
    res = ce.apply_action(_sid(shell), "run_backup", {"client": client, "type": kind})
    if res.get("ok") is False:
        raise Usage(f"Error: {res.get('error')}", 2)
    job = max((j["id"] for j in _cv(shell).get("jobs", [])), default=0)
    return f"Backup job [{job}] started for client [{client}] ({kind})."


def commvault(shell, argv):
    """The `commvault` service command of a Linux client."""
    args = argv[1:]
    sub = args[0] if args else ""
    services = store(shell, "cv_services", lambda: {"up": getattr(shell.state.services.get("commvault"), "active", "active") != "failed"})
    if sub in ("list", "status"):
        up = services["up"]
        return "\n".join([f"[Instance001]  CommVault 11.36", ""] + [
            f"  {name:<10} {'RUNNING (pid ' + str(2100 + i) + ')' if up else 'DOWN'}" for i, name in enumerate(("cvlaunchd", "cvd", "ClMgrS"))])
    if sub in ("start", "stop", "restart"):
        services["up"] = sub != "stop"
        svc = shell.state.services.get("commvault")
        if svc:
            svc.active, svc.sub_state = ("active", "running") if services["up"] else ("inactive", "dead")
        return f"{'Stopping' if sub == 'stop' else 'Starting'} CommVault services for Instance001 ... done"
    raise Usage("Usage: commvault <list|status|start|stop|restart> [-all]", 2)


# ── Solutions Enabler (PowerMax) ─────────────────────────────────────────────

def _dell(shell) -> dict:
    from apps.vmware_sim import dellemc_engine as de
    return de.get_state(_sid(shell), getattr(shell.state, "scenario_slug", "") or "")["state"]


def _sym_opts(argv: list[str]) -> tuple[dict, list[str]]:
    names = ("-sid", "-sg", "-type", "-devs", "-rdfg", "-name", "-view")
    switches = ("-v", "-nop", "-noprompt", "-offline", "-detail", "-force")
    return flags(argv, names, switches, argv and "symcli" or "symcli")


def _sym_header(state: dict, opts: dict) -> str:
    sid = state["arrays"][0]["id"]
    want = opts.get("-sid")
    if want and not sid.endswith(want.lstrip("0") or "0"):
        raise Usage(f"The specified Symmetrix ID {want} was not found in the SYMAPI database")
    return f"\nSymmetrix ID: {sid}\n\n"


def symcli(shell, argv):
    prog, args = argv[0].rsplit("/", 1)[-1], argv[1:]
    if prog == "symcli":
        return "Symmetrix Command Line Interface (SYMCLI) Version V10.1.0.0 (Edit Level: 3000)\nbuilt with SYMAPI Version V10.1.0.0"
    opts, pos = _sym_opts(args)
    verb = pos[0] if pos else ""
    state = _dell(shell)
    head = _sym_header(state, opts)
    array = state["arrays"][0]
    if prog == "symcfg":
        if verb == "discover":
            return "This operation may take up to a few minutes. Please be patient..."
        if verb != "list":
            raise Usage("Usage: symcfg <list|discover> [-sid <SymmID>]")
        return "\n                                S Y M M E T R I X\n\n" + _rows(
            ["SymmID", "Attachment", "Model", "Usable GB", "Used GB"],
            [[array["id"], "Local", array["model"].replace(" ", "_"), array.get("usable_gb", ""), array.get("baseline_used_gb", "")]])
    if prog == "symdev":
        if verb == "list":
            return head + _rows(["Sym", "Cap (GB)", "Allocated GB", "Status", "Storage Group"],
                                [[v["id"], v["size_gb"], v.get("allocated_gb", 0), v.get("status", ""), v.get("storage_group") or "-"] for v in state["volumes"]])
        if verb == "show" and len(pos) > 1:
            v = next((v for v in state["volumes"] if v["id"].lstrip("0") == pos[1].lstrip("0")), None)
            if not v:
                raise Usage(f"Device {pos[1]} was not found on Symmetrix {array['id']}")
            return head + "\n".join(f"    {k.replace('_', ' ').title():<28}: {val}" for k, val in v.items() if not isinstance(val, (dict, list)))
        raise Usage("Usage: symdev <list|show <dev>> -sid <SymmID>")
    if prog == "symsg":
        if verb == "list":
            return head + _rows(["Storage Group", "Devs", "SLO", "Compression"],
                                [[s["name"], len(s["volumes"]), s.get("slo", ""), "Yes" if s.get("compression") else "No"] for s in state["storage_groups"]])
        if verb == "show" and len(pos) > 1:
            s = next((s for s in state["storage_groups"] if s["name"] == pos[1]), None)
            if not s:
                raise Usage(f"Storage group {pos[1]} does not exist on Symmetrix {array['id']}")
            return head + f"Name: {s['name']}\n  SLO: {s.get('slo')}\n  Devices: {' '.join(s['volumes']) or 'none'}"
        raise Usage("Usage: symsg <list|show <name>> -sid <SymmID>")
    if prog == "symaccess":
        if verb == "list" and pos[1:] == ["view"]:
            return head + _rows(["Masking View", "Host/Initiator Group", "Port Group", "Storage Group"],
                                [[m["name"], m["host"], m["port_group"], m["storage_group"]] for m in state["masking_views"]])
        if verb == "list":
            kind = opts.get("-type")
            if kind == "initiator":
                return head + _rows(["Initiator Group", "WWNs"], [[h["name"], " ".join(h["initiators"])] for h in state["hosts"]])
            if kind == "port":
                return head + _rows(["Port Group", "Director:Port"], [[g["name"], " ".join(g["ports"])] for g in state["port_groups"]])
            if kind == "storage":
                return head + _rows(["Storage Group", "Devices"], [[s["name"], " ".join(s["volumes"])] for s in state["storage_groups"]])
        raise Usage("Usage: symaccess -sid <SymmID> list view | list -type <initiator|port|storage>")
    if prog == "symsnapvx":
        name = opts.get("-sg")
        if verb == "list":
            return head + _rows(["Storage Group", "Snapshot", "Gen", "Allocated GB", "Linked"],
                                [[s["storage_group"], s["name"], s.get("generation", 0), s.get("allocated_gb", 0), "Yes" if s.get("links") else "No"]
                                 for s in state["snapshots"] if not name or s["storage_group"] == name])
        if verb == "establish":
            if not name or not opts.get("-name"):
                raise Usage("Usage: symsnapvx -sid <SymmID> -sg <group> -name <snapshot> establish")
            return _sym_action(shell, "create_snapshot", {"storage_group": name, "name": opts["-name"]})
        raise Usage("Usage: symsnapvx -sid <SymmID> [-sg <group>] <list|establish>")
    if prog == "symrdf":
        groups = state.get("srdf") or []
        if verb == "list" or verb == "query":
            name = opts.get("-sg")
            chosen = [g for g in groups if not name or g.get("storage_group") == name or g["name"] == name]
            if name and not chosen:
                raise Usage(f"The storage group {name} has no SRDF devices")
            return head + _rows(["RDF Group", "Storage Group", "Mode", "Pair State", "Link", "Invalid GB"],
                                [[g["name"], g.get("storage_group", ""), g["mode"], g["state"], g["link"], sum(p["invalids_gb"] for p in g["pairs"])] for g in chosen])
        if verb in ("suspend", "resume", "split", "establish", "failover", "failback"):
            group = next((g for g in groups if opts.get("-sg") in (g.get("storage_group"), g["name"]) or str(g.get("rdfg")) == opts.get("-rdfg")), None)
            if not group:
                raise Usage("Specify the SRDF group with -sg <storage group> or -rdfg <number>")
            return _sym_action(shell, f"srdf_{verb}", {"group": group["name"], "name": group["name"], "rdfg": group.get("rdfg")})
        raise Usage("Usage: symrdf -sid <SymmID> -sg <group> <query|suspend|resume|split|establish|failover|failback>")
    raise Usage(f"{prog}: unknown command")


def _sym_action(shell, action: str, payload: dict) -> str:
    from apps.vmware_sim import dellemc_engine as de
    de.apply_action(_sid(shell), "login", {"user": "admin"})  # symcli authenticates through the management host's own session
    res = de.apply_action(_sid(shell), action, payload)
    if res.get("ok") is False:
        raise Usage(res.get("error") or res.get("message") or f"{action} failed")
    return res.get("message") or "The operation completed successfully."


# ── ansible helpers ──────────────────────────────────────────────────────────

ANSIBLE_CORE = "[core 2.15.3]"


def _inventory(shell, path: str | None) -> tuple[str, dict[str, list[str]]]:
    tried = [path] if path else ["inventory", "inventory.ini", "hosts", "/etc/ansible/hosts"]
    for p in tried:
        text = shell.state.read_file(shell.state.resolve_path(p))
        if text is not None and not text.lstrip().startswith("{"):
            groups: dict[str, list[str]] = {}
            group = "ungrouped"
            for line in text.splitlines():
                line = line.split("#")[0].strip()
                if not line:
                    continue
                if line.startswith("["):
                    group = line.strip("[]")
                elif ":" not in group and "=" not in line.split()[0]:
                    groups.setdefault(group, []).append(line.split()[0])
            if groups:
                return p, groups
    if path:
        raise Usage(f"[WARNING]: Unable to parse {path} as an inventory source\nERROR! No inventory was parsed, please check your configuration and options.")
    slug = (getattr(shell.state, "scenario_slug", "") or "").lower()
    if "ai-infra" in slug or "gpu" in slug:
        return "/etc/ansible/hosts", {"gpu_nodes": ["gpu-node-01", "gpu-node-02", "gpu-node-03"]}
    return "/etc/ansible/hosts", {"webservers": ["web1", "web2"]}


def ansible_inventory(shell, argv):
    if argv[1:2] == ["--version"]:
        return f"ansible-inventory {ANSIBLE_CORE}"
    opts, pos = flags(argv[1:], ("-i", "--inventory", "--host"), ("--list", "--graph", "-y", "--yaml", "--vars"), "ansible-inventory")
    _, groups = _inventory(shell, opts.get("-i") or opts.get("--inventory"))
    hosts = [h for hs in groups.values() for h in hs]
    if opts.get("--host"):
        if opts["--host"] not in hosts:
            raise Usage(f"ERROR! Could not match supplied host pattern, ignoring: {opts['--host']}")
        return "{}"
    if opts.get("--graph"):
        return "@all:\n  |--@ungrouped:\n" + "\n".join(
            f"  |--@{g}:\n" + "\n".join(f"  |  |--{h}" for h in hs) for g, hs in groups.items())
    if opts.get("--list"):
        doc = {"_meta": {"hostvars": {}}, "all": {"children": ["ungrouped"] + list(groups)}, **{g: {"hosts": hs} for g, hs in groups.items()}}
        return json.dumps(doc, indent=4)
    raise Usage("ERROR! No action selected, at least one of --host, --graph or --list needs to be specified.", 2)


def ansible_galaxy(shell, argv):
    args = [a for a in argv[1:]]
    if args[:1] == ["--version"]:
        return f"ansible-galaxy {ANSIBLE_CORE}"
    kind = "role"
    if args[:1] in (["role"], ["collection"]):
        kind, args = args[0], args[1:]
    sub = args[0] if args else ""
    opts, pos = flags(args[1:], ("-p", "--roles-path", "--init-path", "--collections-path"), ("--force", "-f"), "ansible-galaxy")
    root = shell.state.resolve_path(opts.get("-p") or opts.get("--roles-path") or "/etc/ansible/roles")
    installed = store(shell, "galaxy", lambda: {"role": {}, "collection": {"ansible.posix": "1.5.4", "community.general": "8.6.0"}})
    if sub == "list":
        if kind == "collection":
            return "\n# /usr/lib/python3.11/site-packages/ansible_collections\nCollection        Version\n----------------- -------\n" + "\n".join(
                f"{n:<17} {v}" for n, v in sorted(installed["collection"].items()))
        on_disk = sorted({p[len(root) + 1:].split("/")[0] for p in shell.state.vfs if p.startswith(root + "/")})
        names = {**{n: "(unknown version)" for n in on_disk}, **installed["role"]}
        return f"# {root}" + "".join(f"\n- {n}, {v}" for n, v in sorted(names.items()))
    if sub == "init":
        if not pos:
            raise Usage(f"ERROR! - you must specify a user/{kind} name", 5)
        base = shell.state.resolve_path(f"{opts.get('--init-path') or '.'}/{pos[0]}")
        if shell.state.is_dir(base) and not (opts.get("--force") or opts.get("-f")):
            raise Usage(f"ERROR! - the directory {base} already exists. You can use --force to re-initialize this directory.")
        for name in ("defaults/main.yml", "handlers/main.yml", "meta/main.yml", "tasks/main.yml", "vars/main.yml", "README.md"):
            shell.state.write_file(f"{base}/{name}", "---\n" if name.endswith(".yml") else f"{pos[0]}\n")
        return f"- {kind.title()} {pos[0]} was created successfully"
    if sub == "install":
        if not pos:
            raise Usage(f"ERROR! - you must specify a user/{kind} name or a requirements file", 5)
        name = pos[0].split(",")[0]
        if not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", name):
            raise Usage(f"ERROR! - sorry, {name} was not found on https://galaxy.ansible.com/api/.")
        if name.split(".")[0] not in ("geerlingguy", "community", "ansible", "nvidia", "kubernetes", "amazon", "azure", "google", "dev_sec", "cisco", "vyos"):
            raise Usage(f"ERROR! - sorry, {name} was not found on https://galaxy.ansible.com/api/.")
        installed[kind][name] = "1.0.0"
        return f"Starting galaxy {kind} install process\n- {name} was installed successfully"
    raise Usage(f"usage: ansible-galaxy [role|collection] <init|install|list>\nERROR! unsupported action: {sub or '(none)'}", 2)


def ansible_vault(shell, argv):
    args = argv[1:]
    sub = args[0] if args else ""
    if sub == "--version":
        return f"ansible-vault {ANSIBLE_CORE}"
    if sub not in ("encrypt", "decrypt", "view", "rekey", "create", "edit", "encrypt_string"):
        raise Usage("usage: ansible-vault <encrypt|decrypt|view|rekey|create|edit|encrypt_string>\nERROR! unsupported action", 2)
    if sub == "rekey":
        raise Usage("ansible-vault rekey needs an interactive prompt, which this terminal does not have; use decrypt, then encrypt")
    opts, pos = flags(args[1:], ("--vault-password-file", "--vault-pass-file", "--vault-id", "--name"), ("--ask-vault-pass", "-J"), f"ansible-vault {sub}")
    pw_file = opts.get("--vault-password-file") or opts.get("--vault-pass-file")
    if not pw_file:
        raise Usage("ERROR! This terminal cannot prompt for a password; pass --vault-password-file <file>")
    password = shell.state.read_file(shell.state.resolve_path(pw_file))
    if password is None:
        raise Usage(f"ERROR! The vault password file {pw_file} was not found")
    tag = hashlib.sha256(password.strip().encode()).hexdigest()[:32]
    head = "$ANSIBLE_VAULT;1.1;AES256\n"
    if sub == "encrypt_string":
        body = "\n".join("          " + x for x in [head.strip(), tag, base64.b64encode((pos[0] if pos else "").encode()).decode()])
        return f"{opts.get('--name', 'secret')}: !vault |\n{body}"
    if not pos:
        raise Usage("ERROR! no file given")
    path = shell.state.resolve_path(pos[0])
    text = shell.state.read_file(path)
    if sub == "create" and text is not None:
        raise Usage(f"ERROR! {pos[0]} exists, please use 'edit' instead")
    if sub == "create" or (sub == "edit" and text is not None and text.startswith(head)):
        return _vault_edit(shell, path, text, head, tag)
    if text is None:
        raise Usage(f"ERROR! {pos[0]}: No such file or directory")
    if sub == "encrypt":
        if text.startswith(head):
            raise Usage("ERROR! input is already encrypted")
        shell.state.write_file(path, head + tag + "\n" + base64.b64encode(text.encode()).decode() + "\n")
        return "Encryption successful"
    if not text.startswith(head):
        raise Usage("ERROR! input is not vault encrypted data")
    used, payload = text[len(head):].split("\n", 1)
    if used != tag:
        raise Usage(f"ERROR! Decryption failed (no vault secrets were found that could decrypt) on {pos[0]}")
    plain = base64.b64decode(payload).decode()
    if sub == "view":
        return plain.rstrip("\n")
    shell.state.write_file(path, plain)
    return "Decryption successful"


def _vault_edit(shell, path, text, head, tag):
    """``ansible-vault create|edit``: the editor works on the plain text, the file is stored encrypted."""
    from .editor_mode import open_temp

    plain = ""
    if text is not None:
        used, payload = text[len(head):].split("\n", 1)
        if used != tag:
            raise Usage(f"ERROR! Decryption failed (no vault secrets were found that could decrypt) on {path}")
        plain = base64.b64decode(payload).decode()

    def on_quit(written, _choice):
        if written is not None and written != plain:
            shell.state.write_file(path, head + tag + "\n" + base64.b64encode(written.encode()).decode() + "\n")
        return {"done": ""}

    return open_temp(shell, "/tmp/ansible-vault-edit.yml", plain, on_quit)


def ansible_doc(shell, argv):
    from apps.vmware_sim.awx_cli import DOC
    if argv[1:2] == ["--version"]:
        return f"ansible-doc {ANSIBLE_CORE}"
    opts, pos = flags(argv[1:], ("-t", "--type"), ("-l", "--list", "-s", "--snippet"), "ansible-doc")
    if opts.get("-l") or opts.get("--list"):
        return "\n".join(f"ansible.builtin.{n:<20}{d}" for n, d in sorted(DOC.items()))
    if not pos:
        raise Usage("ERROR! Incorrect options passed", 5)
    name = pos[0].removeprefix("ansible.builtin.")
    if name not in DOC:
        raise Usage(f"[WARNING]: module {pos[0]} not found in: /usr/lib/python3.11/site-packages/ansible/modules")
    if opts.get("-s") or opts.get("--snippet"):
        return f"- name: {DOC[name]}\n  {name}:"
    return f"> ANSIBLE.BUILTIN.{name.upper()}\n\n  {DOC[name]}"


def ansible_config(shell, argv):
    args = argv[1:]
    if args[:1] == ["--version"]:
        return f"ansible-config {ANSIBLE_CORE}"
    sub = args[0] if args else ""
    flags(args[1:], ("-t", "--type", "-c", "--config"), ("--only-changed",), "ansible-config")
    text = shell.state.read_file("/etc/ansible/ansible.cfg") or ""
    if sub == "view":
        if not text:
            raise Usage("ERROR! Invalid or no config file was supplied")
        return text.rstrip("\n")
    if sub == "dump":
        pairs = re.findall(r"(?m)^\s*([a-z_]+)\s*=\s*(.+?)\s*$", text)
        return "\n".join(f"DEFAULT_{k.upper()}(/etc/ansible/ansible.cfg) = {v}" for k, v in pairs) or "DEFAULT_FORKS(default) = 5"
    if sub == "list":
        return "DEFAULT_BECOME, DEFAULT_FORKS, DEFAULT_HOST_LIST, DEFAULT_REMOTE_USER, HOST_KEY_CHECKING"
    raise Usage("usage: ansible-config <list|dump|view>\nERROR! unsupported action", 2)


COMMANDS = {
    "istioctl": istioctl, "linkerd": linkerd, "otelcol": otelcol, "otelcol-contrib": otelcol,
    "qlogin": qlogin, "qlogout": qlogout, "qlist": qlist, "qoperation": qoperation, "commvault": commvault,
    **{n: symcli for n in ("symcli", "symcfg", "symdev", "symsg", "symaccess", "symsnapvx", "symrdf")},
    "ansible-inventory": ansible_inventory, "ansible-galaxy": ansible_galaxy, "ansible-vault": ansible_vault,
    "ansible-doc": ansible_doc, "ansible-config": ansible_config,
}
