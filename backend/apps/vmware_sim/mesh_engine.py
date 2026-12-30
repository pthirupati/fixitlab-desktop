"""Service-mesh console engine (Istio-like model) for the graded `mesh-*` labs.

Same contract as the sibling engines. The learner edits manifest files, applies them with kubectl-style commands, changes namespace
labels, restarts deployments and sends test requests; the grader sends its own probes through the model (mesh_traffic) afterwards.
There is no "fix" action: only kubectl/istioctl/curl equivalents mutate the state.
"""

from __future__ import annotations

import difflib
import re
import time

import yaml

from apps.labs.provisioner.simulation import sim_store

from . import cfglab
from . import graded_labs
from . import mesh_cli as cli
from . import mesh_labs as ml
from . import mesh_model as mm
from . import mesh_shell
from . import mesh_traffic as mt
from .mesh_labs import LABS

PREFIX = "mesh"
cfglab.register(PREFIX)
MAX_FILE = 60_000
LOG = 80
TEXT = {200: "OK", 403: "Forbidden", 404: "Not Found", 500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable",
        504: "Gateway Timeout", 0: "-"}


def _h200(n: str) -> int:
    import hashlib
    return int(hashlib.blake2b(n.encode(), digest_size=2).hexdigest(), 16) % 200


def _sandbox() -> dict:
    from .mesh_labs_a import _reviews_world
    st: dict = {}
    ml.setup(st, _reviews_world(), {"routing.yaml": "# sandbox: no objects\n"}, {"shop": {"istio-injection": "enabled"}, "istio-system": {}})
    st["files"] = {"routing.yaml": ""}
    st["objs"] = {}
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
            st = _sandbox()
        entry = {"session_id": sid, "scenario_slug": scenario_slug, "state": st, "cmdlog": [], "traffic": [], "created": time.time()}
        cfglab.save_session(PREFIX, sid, entry)
    return entry


_ensure_session = _ensure


def drop_session(session_id: str) -> None:
    cfglab.drop(PREFIX, str(session_id))


def _resources(entry: dict) -> list[dict]:
    from . import fabric_k8s

    return fabric_k8s.resources("mesh", entry)


sim_store.register(PREFIX, prefix=f"{PREFIX}_session", ttl=cfglab.SESSION_TTL, resources=_resources)


# ------------------------------------------------------------------------------------------------ views

def _obj_summary(o: dict) -> str:
    s, k = o["spec"], o["kind"]
    if k == "VirtualService":
        return f"hosts={s.get('hosts')} gateways={s.get('gateways') or ['mesh']} rules={len(s.get('http') or [])}"
    if k == "DestinationRule":
        return f"host={s.get('host')} subsets={[x.get('name') for x in s.get('subsets') or []]}"
    if k == "Gateway":
        return f"selector={s.get('selector')} servers={[(x['port']['number'], x.get('hosts')) for x in s.get('servers', [])]}"
    if k == "ServiceEntry":
        return f"hosts={s.get('hosts')} {s.get('location', 'MESH_EXTERNAL')}/{s.get('resolution', 'NONE')}"
    if k == "PeerAuthentication":
        return f"mode={(s.get('mtls') or {}).get('mode', 'UNSET')} selector={(s.get('selector') or {}).get('matchLabels')}"
    if k == "AuthorizationPolicy":
        return f"action={s.get('action', 'ALLOW')} rules={len(s.get('rules') or [])}"
    return ""


def _graph(entry: dict) -> dict:
    """Kiali-style service graph: workloads (grouped by app, with versions), application dependencies (dashed) and the traffic
    observed through the console's `curl` (solid, with response split). Derived, never stored."""
    st = entry["state"]
    world, net = st["world"], mt.Net(st)
    nodes: dict[str, dict] = {}
    for key, d in world["deploys"].items():
        ns, name = key.split("/")
        app = d["labels"].get("app", name)
        nid = f"{ns}/{app}"
        n = nodes.setdefault(nid, {"id": nid, "ns": ns, "app": app, "versions": {}, "sidecar": True, "service": False})
        n["versions"][d["labels"].get("version", "v1")] = n["versions"].get(d["labels"].get("version", "v1"), 0) + d.get("replicas", 1)
        pods = st["cluster"]["pods"].get(key, [])
        n["sidecar"] = n["sidecar"] and all(p["sidecar"] for p in pods) if pods else n["sidecar"]
    svc_app = {}
    for skey, s in world["services"].items():
        sns, sname = skey.split("/")
        app = s["selector"].get("app")
        svc_app[skey] = f"{sns}/{app}"
        if f"{sns}/{app}" in nodes:
            nodes[f"{sns}/{app}"]["service"] = True

    def target(host: str, src_ns: str):
        kind, tgt, fq = mt.resolve(net, host, src_ns)
        return svc_app.get(tgt) if kind == "svc" else None

    edges: dict[tuple, dict] = {}
    for key, d in world["deploys"].items():
        ns = key.split("/")[0]
        src = f"{ns}/{d['labels'].get('app', key.split('/')[1])}"
        for c in d.get("calls") or []:
            dst = target(c["host"], ns)
            if dst and dst != src:
                edges.setdefault((src, dst), {"src": src, "dst": dst, "dependency": True, "n": 0, "ok": 0, "fail": 0, "versions": {}, "flags": []})
    for tr in entry.get("traffic", []):
        src_key = tr.get("from", "")
        dep = world["deploys"].get(src_key)
        if not dep:
            continue
        ns = src_key.split("/")[0]
        src = f"{ns}/{dep['labels'].get('app', src_key.split('/')[1])}"
        host = re.sub(r"^https?://", "", tr.get("url", "")).split("/")[0].split(":")[0]
        if host.split(".")[0] == "istio-ingressgateway":
            continue
        dst = target(host, ns)
        if not dst:
            continue
        e = edges.setdefault((src, dst), {"src": src, "dst": dst, "dependency": False, "n": 0, "ok": 0, "fail": 0, "versions": {}, "flags": []})
        e["dependency"] = False
        for r in tr.get("results", []):
            e["n"] += r["n"]
            if 200 <= (r["code"] or 0) < 400:
                e["ok"] += r["n"]
                if r.get("version") and r["version"] != "-":
                    e["versions"][r["version"]] = e["versions"].get(r["version"], 0) + r["n"]
            else:
                e["fail"] += r["n"]
                tag = r["flags"] if r["flags"] != "-" else (f"HTTP {r['code']}" if r["code"] else f"curl {r['exit']}")
                if tag not in e["flags"]:
                    e["flags"].append(tag)
    used = {x for e in edges for x in e}
    return {"nodes": [n for n in nodes.values() if n["id"] in used or n["ns"] != "istio-system"], "edges": list(edges.values())}


def _views(entry: dict) -> dict:
    st = entry["state"]
    cl = st["cluster"]
    pods = [{"ns": p["ns"], "name": p["name"], "deploy": p["deploy"], "ready": "2/2" if p["sidecar"] else "1/1", "sidecar": p["sidecar"], "labels": p["labels"],
             "serviceAccount": p["sa"]} for pl in cl["pods"].values() for p in pl if p["ns"] != "istio-system"]
    return {"namespaces": [{"name": n, "labels": l, "injection": ml.injected(l)} for n, l in cl["ns_labels"].items()],
            "pods": pods,
            "objects": [{"kind": o["kind"], "ns": o["metadata"]["namespace"], "name": o["metadata"]["name"], "summary": _obj_summary(o)}
                        for o in sorted(st["objs"].values(), key=lambda x: (x["metadata"]["namespace"], x["kind"], x["metadata"]["name"]))],
            "analysis": mm.analyze(st), "outbound": st["meshconfig"]["outbound"], "graph": _graph(entry),
            "traffic": entry.get("traffic", [])[-20:]}


def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    st = entry["state"]
    files = [{"name": n, "content": c, "editable": True, "dirty": False} for n, c in st["files"].items()]
    files += [{"name": n, "content": c, "editable": False, "dirty": False} for n, c in (st.get("readonly") or {}).items()]
    graded = bool(st.get("graded"))
    return {"session_id": str(session_id), "scenario_slug": entry.get("scenario_slug") or scenario_slug, "graded": graded, "goal": st.get("goal"),
            "files": files, "views": _views(entry), "commands": entry.get("cmdlog", [])[-LOG:],
            "lab": LABS.lab_block(st, st["lab_slug"]) if graded else None,
            "limitations": (LABS.labs[st["lab_slug"]]["limitations"] if graded else ml.LIMITATIONS)}


# ------------------------------------------------------------------------------------------------ commands

HELP = """commands:
  ls | cat <file> | diff <file>
  kubectl apply -f <file> [-n ns]        validate (Istio admission) and apply the objects of a manifest
  kubectl delete -f <file> | kubectl delete <kind> <name> -n <ns>
  kubectl get pods|ns|vs|dr|gw|pa|authorizationpolicy|se|sidecar [-n <ns> | -A] [-o yaml] [--show-labels]
  kubectl label namespace <ns> key=value [--overwrite]      (key- removes)
  kubectl rollout restart deployment[/<name>] -n <ns>       (sidecars are injected when pods are created)
  kubectl logs <pod-or-deployment> -n <ns> [-c istio-proxy]
  kubectl exec <pod> -n <ns> [-c c] -- curl <options> <url>
  curl [-s] [-i] [-H 'k: v'] [-X METHOD] [-w '%{http_code}'] [--count N] [--concurrent N] <url>      (runs from sleep.shop)
  istioctl analyze [-n <ns> | -A] [file]
  istioctl install -f mesh-config.yaml -y
  istioctl proxy-config endpoints <pod>.<ns>
  (the ingress gateway is http://istio-ingressgateway.istio-system ; send a Host header with -H)"""


def _flag(a: list[str], *names, default=None):
    for n in names:
        if n in a:
            i = a.index(n)
            if i + 1 < len(a):
                return a[i + 1]
    return default


def _ns_of(a: list[str], default="default") -> str:
    return _flag(a, "-n", "--namespace", default=default)


def _table(rows: list[list], header: list[str]) -> str:
    cols = [header] + [[str(c) for c in r] for r in rows]
    w = [max(len(r[i]) for r in cols) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in cols)


def _find_pods(st: dict, name: str, ns: str) -> list[dict]:
    pods = [p for pl in st["cluster"]["pods"].values() for p in pl if p["ns"] == ns]
    return [p for p in pods if p["name"] == name or p["name"].startswith(name + "-") or p["deploy"] == name]


def _apply_file(st: dict, fname: str, ns: str) -> tuple[bool, str]:
    text = st["files"].get(fname)
    if text is None:
        return False, f'error: the path "{fname}" does not exist'
    if fname == "mesh-config.yaml":
        return False, ('error: resource mapping not found: no matches for kind "IstioOperator" in version "install.istio.io/v1alpha1"\n'
                       "hint: mesh settings are changed with `istioctl install -f mesh-config.yaml -y`")
    objs, errs = mm.parse_manifests(text, ns)
    out = []
    for o in objs:
        k = mm.okey(o)
        verb = "created" if k not in st["objs"] else ("unchanged" if st["objs"][k] == o else "configured")
        st["objs"][k] = o
        out.append(f"{mm.SHORT[o['kind']]}/{o['metadata']['name']} {verb}")
    out += errs
    return (not errs), "\n".join(out) or "(nothing to apply)"


def _kind_arg(s: str):
    return mm.ALIASES.get(s.lower())


def _get(st: dict, a: list[str]) -> tuple[bool, str]:
    what = a[0] if a else ""
    allns = "-A" in a or "--all-namespaces" in a
    ns = _ns_of(a)
    out_fmt = _flag(a, "-o", "--output")
    if what in ("ns", "namespace", "namespaces"):
        rows = [[n, "Active", ",".join(f"{k}={v}" for k, v in l.items()) if "--show-labels" in a else ""] for n, l in st["cluster"]["ns_labels"].items()]
        hdr = ["NAME", "STATUS", "LABELS"] if "--show-labels" in a else ["NAME", "STATUS"]
        return True, _table([r if "--show-labels" in a else r[:2] for r in rows], hdr)
    if what in ("pods", "pod", "po"):
        pods = [p for pl in st["cluster"]["pods"].values() for p in pl if allns or p["ns"] == ns]
        if not pods:
            return True, f"No resources found in {ns} namespace."
        rows = [([p["ns"]] if allns else []) + [p["name"], "2/2" if p["sidecar"] else "1/1", "Running", "0", "1m"] + ([",".join(f"{k}={v}" for k, v in p["labels"].items())] if "--show-labels" in a else []) for p in pods]
        return True, _table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "READY", "STATUS", "RESTARTS", "AGE"] + (["LABELS"] if "--show-labels" in a else []))
    kind = _kind_arg(what)
    if not kind:
        return False, f'error: the server doesn\'t have a resource type "{what}"'
    objs = [o for o in st["objs"].values() if o["kind"] == kind and (allns or o["metadata"]["namespace"] == ns)]
    if len(a) > 1 and not a[1].startswith("-"):
        objs = [o for o in objs if o["metadata"]["name"] == a[1]]
        if not objs:
            return False, f'Error from server (NotFound): {kind.lower()}s "{a[1]}" not found'
    if out_fmt == "yaml":
        return True, "\n---\n".join(yaml.safe_dump({"apiVersion": o["apiVersion"], "kind": o["kind"], "metadata": o["metadata"], "spec": o["spec"]}, sort_keys=False) for o in objs)
    if not objs:
        return True, "No resources found" + ("." if allns else f" in {ns} namespace.")
    rows = [([o["metadata"]["namespace"]] if allns else []) + [o["metadata"]["name"], _obj_summary(o), "5m"] for o in objs]
    return True, _table(rows, (["NAMESPACE"] if allns else []) + ["NAME", "DETAILS", "AGE"])


_CURL_VALUE_OPTS = {"-H", "--header", "-X", "--request", "-w", "--write-out", "-o", "--output", "--count", "--concurrent", "--max-time", "-m", "-d", "--data",
                    "--data-raw", "--data-binary", "-A", "--user-agent", "-u", "--user", "-b", "--cookie", "-e", "--referer", "--resolve", "--connect-timeout",
                    "-x", "--proxy", "--retry", "-T", "--max-redirs"}


def _curl_parse(a: list[str]) -> tuple[dict, str | None]:
    """curl argv -> options + URL. Understands combined short flags (-sSL, -sI), -H/-X/-d/-w/-o, --opt=value and the lab's --count/--concurrent."""
    o: dict = {"headers": {}, "flags": set(), "vals": {}}
    url = None
    i = 0
    while i < len(a):
        x = a[i]
        if x.startswith("--"):
            name, eq, val = x.partition("=")
            if name in _CURL_VALUE_OPTS:
                if not eq:
                    i += 1
                    val = a[i] if i < len(a) else ""
                o["vals"].setdefault(name, []).append(val)
            else:
                o["flags"].add(name)
        elif x.startswith("-") and len(x) > 1:
            letters = x[1:]
            j = 0
            while j < len(letters):
                f = "-" + letters[j]
                if f in _CURL_VALUE_OPTS:
                    rest = letters[j + 1:]
                    if rest:
                        val = rest
                    else:
                        i += 1
                        val = a[i] if i < len(a) else ""
                    o["vals"].setdefault(f, []).append(val)
                    break
                o["flags"].add(f)
                j += 1
        elif url is None:
            url = x
        i += 1
    for h in o["vals"].get("-H", []) + o["vals"].get("--header", []):
        if ":" in h:
            k, v = h.split(":", 1)
            o["headers"][k.strip()] = v.strip()
    return o, url


def _opt(o: dict, *names, default=None):
    for n in names:
        if o["vals"].get(n):
            return o["vals"][n][-1]
    return default


def _has(o: dict, *names) -> bool:
    return any(n in o["flags"] for n in names)


def _curl_once(st: dict, entry: dict, src_ref: str, host: str, port: int, path: str, method: str, hdr: dict, count: int, conc: int, via_gw: bool):
    if via_gw:
        rs, net = ml.probe(st, src_ref, f"http://{hdr.get('Host', host)}{path}", method, hdr or {"Host": host}, n=count, concurrent=conc, via_gateway=True)
    else:
        rs, net = ml.probe(st, src_ref, f"http://{host}:{port}{path}", method, hdr, n=count, concurrent=conc)
    logs = st.setdefault("access_logs", {})
    for pod, line in net.logs[-300:]:
        logs.setdefault(pod, []).append(line)
        logs[pod] = logs[pod][-50:]
    return rs, net


def _curl(entry: dict, src_ref: str, a: list[str]) -> tuple[bool, str]:
    st = entry["state"]
    o, url = _curl_parse(a)
    if not url or not re.match(r"^(https?://)?[\w.-]+(:\d+)?(/.*)?(\?.*)?$", url):
        return False, "curl: try 'curl --help' for more information (a URL is required)" if not url else f"curl: (3) URL rejected: Bad hostname ({url})"
    hdr = dict(o["headers"])
    data = _opt(o, "-d", "--data", "--data-raw", "--data-binary")
    head = _has(o, "-I", "--head")
    method = _opt(o, "-X", "--request") or ("HEAD" if head else "POST" if data is not None else "GET")
    try:
        count = max(1, min(int(_opt(o, "--count", default="1") or 1), 500))
        conc = max(1, min(int(_opt(o, "--concurrent", default="1") or 1), 500))
    except ValueError:
        return False, "curl: (2) --count and --concurrent need a number"
    m = re.match(r"^(?:https?://)?([^/:?]+)(?::(\d+))?(/[^?]*)?(\?.*)?$", url)
    host, path = m.group(1), (m.group(3) or "/") + (m.group(4) or "")
    port = int(m.group(2) or (443 if url.startswith("https") else 80))
    if url.startswith("https") and not _has(o, "-k", "--insecure"):
        pass   # TLS to in-cluster services is modelled as plaintext HTTP; the scheme only selects the default port
    via_gw = host.split(".")[0] == "istio-ingressgateway"
    follow = _has(o, "-L", "--location")
    try:
        rs, net = _curl_once(st, entry, src_ref, host, port, path, method, hdr, count, conc, via_gw)
    except KeyError:
        return False, f"error: pod {src_ref} not found"
    redirects = 0
    while follow and count == 1 and rs[0]["code"] in (301, 302, 303, 307, 308) and redirects < 5:
        loc = rs[0].get("headers", {}).get("location", "")
        mm_ = re.match(r"^(?:https?://)?([^/:?]+)(?::(\d+))?(/[^?]*)?(\?.*)?$", loc)
        if not mm_:
            break
        host, port, path = mm_.group(1), int(mm_.group(2) or 80), (mm_.group(3) or "/") + (mm_.group(4) or "")
        rs, net = _curl_once(st, entry, src_ref, host, port, path, "GET" if rs[0]["code"] in (301, 302, 303) else method, hdr, 1, 1, via_gw)
        redirects += 1
    summary = {}
    for r in rs:
        key = (r["code"], r["flags"], r["version"] or "-", r["exit"])
        summary[key] = summary.get(key, 0) + 1
    entry["traffic"].append({"from": src_ref, "url": url, "method": method, "count": count,
                             "results": [{"code": k[0], "flags": k[1], "version": k[2], "exit": k[3], "n": v} for k, v in summary.items()],
                             "note": (rs[0].get("notes") or [""])[0], "latency_ms": rs[0].get("latency", 0)})
    entry["traffic"] = entry["traffic"][-40:]
    if count > 1:
        rows = [[k[0] if k[0] else f"curl exit {k[3]}", k[1], k[2], v] for k, v in sorted(summary.items(), key=lambda kv: -kv[1])]
        out = _table(rows, ["HTTP", "FLAGS", "VERSION", "COUNT"])
        out += f"\n({count} requests; backend deliveries: " + ", ".join(f"{k}={v}" for k, v in sorted(net.hits.items()) if "/" not in k) + ")"
        return True, out
    r = rs[0]
    if r["exit"]:
        msg = {56: "curl: (56) Recv failure: Connection reset by peer", 7: f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused",
               6: f"curl: (6) Could not resolve host: {host}"}.get(r["exit"], f"curl: ({r['exit']}) error")
        return False, msg
    parts = []
    if _has(o, "-i", "--include", "-v", "--verbose", "-I", "--head"):
        parts.append(f"HTTP/1.1 {r['code']} {TEXT.get(r['code'], '')}")
        parts += [f"{k}: {v}" for k, v in r.get("headers", {}).items()]
        parts.append("")
    out_file = _opt(o, "-o", "--output")
    if not head and not out_file:
        parts.append(r["body"])
    elif out_file and out_file not in ("/dev/null", "-"):
        pass
    w = _opt(o, "-w", "--write-out")
    if w:
        f = (w.replace("%{http_code}", str(r["code"])).replace("%{time_total}", f"{r['latency'] / 1000:.6f}").replace("%{time_starttransfer}", f"{r['latency'] / 1000:.6f}")
             .replace("%{num_redirects}", str(redirects)).replace("%{redirect_url}", r.get("headers", {}).get("location", ""))
             .replace("%{size_download}", str(len(r["body"]))).replace("%{remote_ip}", "10.96.12.4").replace("\\n", "\n").replace("\\t", "\t"))
        parts.append(f)
    text = "\n".join(parts).rstrip("\n") if w else "\n".join(parts)
    if _has(o, "-f", "--fail") and r["code"] >= 400:
        return False, f"curl: (22) The requested URL returned error: {r['code']}"
    return True, text


def _cmd(entry: dict, line: str) -> tuple[bool, str]:
    """One console line: shell syntax (for loops, pipes, $( ), ;, &&) on top of the single-command interpreter."""
    return mesh_shell.run(entry, line, _cmd_simple)


def _cmd_simple(entry: dict, line: str) -> tuple[bool, str]:
    st = entry["state"]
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
        return True, "\n".join(list(st["files"]) + list(st.get("readonly") or {}))
    if c in ("cat", "diff"):
        if len(a) < 2:
            return False, f"usage: {c} <file>"
        n = a[1]
        txt = st["files"].get(n) if st["files"].get(n) is not None else (st.get("readonly") or {}).get(n)
        if txt is None:
            return False, f"{n}: No such file"
        if c == "cat":
            return True, txt
        cur = []
        objs, _ = mm.parse_manifests(txt, "default")
        for o in objs:
            live = st["objs"].get(mm.okey(o))
            cur.append(f"{mm.okey(o)}: " + ("not applied yet" if live is None else "same as applied" if live == o else "DIFFERS from what is applied"))
        return True, "\n".join(cur) or "(no objects)"
    if c == "curl":
        return _curl(entry, ml.DEFAULT_CLIENT, a[1:])
    if c == "istioctl":
        sub = a[1] if len(a) > 1 else ""
        if sub == "analyze":
            files = [x for x in a[2:] if x.endswith(".yaml")]
            nsf = None if ("-A" in a or "--all-namespaces" in a) else _ns_of(a, "default")
            out = []
            for f in files:
                if f not in st["files"]:
                    return False, f"Error: open {f}: no such file or directory"
                _, errs = mm.parse_manifests(st["files"][f], nsf or "default")
                out += [f"Error [IST0106] (file {f}) Schema validation error: {e.split(': ', 2)[-1]}" for e in errs]
            out += mm.analyze(st, None if not files else nsf)
            if not out:
                return True, f"✔ No validation issues found when analyzing {'all namespaces' if nsf is None else 'namespace: ' + nsf}."
            return True, "\n".join(out) + f"\nError: Analyzers found issues when analyzing {'all namespaces' if nsf is None else 'namespace: ' + nsf}.\nSee https://istio.io/v1.22/docs/reference/config/analysis for more information about causes and resolutions."
        if sub == "install":
            f = _flag(a, "-f", "--filename")
            if f != "mesh-config.yaml" or "mesh-config.yaml" not in st["files"]:
                return False, "Error: usage: istioctl install -f mesh-config.yaml -y"
            try:
                docs = cfglab.load_yaml_docs(st["files"][f])
            except cfglab.YamlError as exc:
                return False, f"Error: {exc}"
            spec = ((docs[0] if docs else {}).get("spec") or {})
            mode = ((spec.get("meshConfig") or {}).get("outboundTrafficPolicy") or {}).get("mode", "ALLOW_ANY")
            if mode not in ("ALLOW_ANY", "REGISTRY_ONLY"):
                return False, f'Error: unknown outboundTrafficPolicy.mode "{mode}" (ALLOW_ANY or REGISTRY_ONLY)'
            st["meshconfig"]["outbound"] = mode
            return True, f"✔ Istio core installed\n✔ Istiod installed\n✔ Installation complete (outboundTrafficPolicy: {mode})"
        if sub in ("proxy-config", "pc") and a[2:3] in (["endpoints"], ["endpoint"], ["ep"]):
            ref = a[3] if len(a) > 3 else ""
            name, _, ns = ref.partition(".")
            pods = _find_pods(st, name, ns or "default")
            if not pods or not pods[0]["sidecar"]:
                return False, f"Error: unable to retrieve Pod: pod {ref} not found or has no istio-proxy"
            net = mt.Net(st)
            rows = []
            for key, svc in st["world"]["services"].items():
                if key.startswith("istio-system"):
                    continue
                sns, sname = key.split("/")
                fq = f"{sname}.{sns}.svc.cluster.local"
                for p in svc["ports"]:
                    eps = net.pods_of(key)
                    for i, e in enumerate(eps):
                        rows.append([f"10.1.{_h200(e['name'])}.{i + 1}:{p['port']}", "HEALTHY", "OK", f"outbound|{p['port']}||{fq}"])
                    for dr in net.of("DestinationRule"):
                        if mm.fqdn(dr["spec"].get("host", ""), dr["metadata"]["namespace"]) == fq:
                            for s in dr["spec"].get("subsets") or []:
                                for i, e in enumerate([x for x in eps if x["labels"].items() >= (s.get("labels") or {}).items()]):
                                    rows.append([f"10.1.{_h200(e['name'])}.{i + 1}:{p['port']}", "HEALTHY", "OK", f"outbound|{p['port']}|{s['name']}|{fq}"])
            return True, _table(rows, ["ENDPOINT", "STATUS", "OUTLIER CHECK", "CLUSTER"]) + "\n(a subset cluster with no row has no endpoints: UH)"
        extra = cli.istioctl_extra(st, a)
        if extra is not None:
            return extra
        return False, "usage: istioctl analyze | install | version | proxy-status | proxy-config routes|clusters|listeners|endpoints <pod>.<ns> | x describe pod <pod> | x authz check <pod>"
    if c == "kubectl":
        sub = a[1] if len(a) > 1 else ""
        rest = a[2:]
        if sub == "apply":
            f = _flag(a, "-f", "--filename")
            ok, out = _apply_file(st, f or "", _ns_of(a))
            return ok, out
        if sub == "delete":
            f = _flag(a, "-f", "--filename")
            if f:
                objs, _ = mm.parse_manifests(st["files"].get(f, ""), _ns_of(a))
                out = []
                for o in objs:
                    if st["objs"].pop(mm.okey(o), None) is not None:
                        out.append(f'{mm.SHORT[o["kind"]]} "{o["metadata"]["name"]}" deleted')
                return True, "\n".join(out) or "(nothing to delete)"
            kind = _kind_arg(rest[0]) if rest else None
            if not kind or len(rest) < 2:
                return False, "usage: kubectl delete <kind> <name> -n <ns>"
            key = f"{kind}/{_ns_of(a)}/{rest[1]}"
            if key not in st["objs"]:
                return False, f'Error from server (NotFound): {kind.lower()}s.{mm.SHORT[kind].split(".", 1)[1]} "{rest[1]}" not found'
            del st["objs"][key]
            return True, f'{mm.SHORT[kind]} "{rest[1]}" deleted'
        if sub == "get":
            core = cli.kget(st, rest)
            if core is not None:
                return core
            if rest and "," in rest[0]:
                return cli.kget_multi(st, rest, _get)
            return _get(st, rest)
        if sub == "describe":
            return cli.kdescribe(st, rest)
        if sub == "label":
            if len(rest) < 3 or rest[0] not in ("namespace", "ns"):
                return False, "usage: kubectl label namespace <ns> key=value [--overwrite]"
            ns, kv = rest[1], rest[2]
            if ns not in st["cluster"]["ns_labels"]:
                return False, f'Error from server (NotFound): namespaces "{ns}" not found'
            labels = st["cluster"]["ns_labels"][ns]
            if kv.endswith("-"):
                labels.pop(kv[:-1], None)
                return True, f"namespace/{ns} unlabeled"
            if "=" not in kv:
                return False, "error: invalid label spec"
            k, v = kv.split("=", 1)
            if k in labels and "--overwrite" not in a:
                return False, f"error: '{k}' already has a value ({labels[k]}), and --overwrite is false"
            labels[k] = v
            return True, f"namespace/{ns} labeled"
        if sub == "rollout" and rest[:1] == ["restart"]:
            tgt = rest[1] if len(rest) > 1 else ""
            ns = _ns_of(a)
            name = tgt.split("/", 1)[1] if "/" in tgt else ""
            if not tgt.startswith(("deploy", "deployment")):
                return False, "usage: kubectl rollout restart deployment[/<name>] -n <ns>"
            keys = [k for k in st["world"]["deploys"] if k.startswith(ns + "/") and (not name or k.split("/")[1] == name)]
            if not keys:
                return False, f'Error from server (NotFound): deployments.apps "{name}" not found'
            for k in keys:
                st["cluster"]["gen"][k] = st["cluster"]["gen"].get(k, 0) + 1
                st["cluster"]["pods"] = ml.build_pods(st["world"], st["cluster"]["ns_labels"], st["cluster"]["gen"], only=k, old=st["cluster"]["pods"])
            return True, "\n".join(f"deployment.apps/{k.split('/')[1]} restarted" for k in keys)
        if sub == "logs":
            tgt = rest[0] if rest else ""
            pods = _find_pods(st, tgt.replace("deploy/", ""), _ns_of(a))
            if not pods:
                return False, f'Error from server (NotFound): pods "{tgt}" not found'
            p = pods[0]
            cont = _flag(a, "-c", "--container", default="app")
            if cont == "istio-proxy":
                if not p["sidecar"]:
                    return False, f"Error from server (BadRequest): container istio-proxy is not valid for pod {p['name']}"
                lines = st.get("access_logs", {}).get(f"{p['ns']}/{p['name']}", [])
                return True, "\n".join(lines[-30:]) or "(no access log entries yet: send some requests)"
            return True, f"listening on :{(st['world']['services'].get(p['ns'] + '/' + p['deploy']) or {'ports': [{'port': 8080}]})['ports'][0]['port']}"
        if sub == "exec":
            if "--" not in a:
                return False, "usage: kubectl exec <pod> -n <ns> -- curl ..."
            i = a.index("--")
            head = [x for x in a[2:i]]
            skip = {"-it", "-i", "-t", "--stdin", "--tty", "-c", "--container", "-n", "--namespace"}
            target = next((x for k, x in enumerate(head) if x not in skip and not x.startswith("-") and (k == 0 or head[k - 1] not in ("-c", "--container", "-n", "--namespace"))), "")
            p = cli.find_pod(st, target, _ns_of(a[:i]))
            if p is None:
                return False, f'Error from server (NotFound): pods "{target}" not found'
            inner = a[i + 1:]
            if not inner or inner[0] != "curl":
                return False, "only curl is available inside the pods of this lab"
            if not p["sidecar"] and _flag(a[:i], "-c", "--container") == "istio-proxy":
                return False, f"Error from server (BadRequest): container istio-proxy is not valid for pod {p['name']}"
            return _curl(entry, f"{p['ns']}/{p['deploy']}", inner[1:])
        return False, "unsupported kubectl command (type `help`)"
    return False, f"{c}: command not found (type `help`)"


# ------------------------------------------------------------------------------------------------ actions

@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _ensure(session_id)
    st = entry["state"]
    if action == "edit_file":
        name, content = payload.get("file"), payload.get("content")
        if name not in st["files"]:
            return {"ok": False, "message": f"{name}: this file is read-only or does not exist"}
        if not isinstance(content, str) or len(content) > MAX_FILE:
            return {"ok": False, "message": "content must be text of at most 60 KB"}
        st["files"][name] = content
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": f"saved {name} (not applied until you `kubectl apply -f {name}`)"}
    if action == "apply_file":
        name = payload.get("file")
        if name not in st["files"]:
            return {"ok": False, "message": f"{name}: no such editable file"}
        line = "istioctl install -f mesh-config.yaml -y" if name == "mesh-config.yaml" else f"kubectl apply -f {name}"
        ok, out = _cmd(entry, line)
        entry["cmdlog"].append({"cmd": line, "ok": ok, "out": out})
        entry["cmdlog"] = entry["cmdlog"][-LOG:]
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": out.splitlines()[0][:200] if out else "", "command_ok": ok}
    if action == "run_command":
        line = str(payload.get("command", "")).strip()[:600]
        ok, out = _cmd(entry, line)
        entry["cmdlog"].append({"cmd": line, "ok": ok, "out": out})
        entry["cmdlog"] = entry["cmdlog"][-LOG:]
        cfglab.save_session(PREFIX, str(session_id), entry)
        return {"ok": True, "message": out[:200], "command_ok": ok}
    return {"ok": False, "message": graded_labs.GRADED_REFUSAL + f" (unknown action {action!r})"}


def validate_mesh_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    st = _ensure(session_id, scenario_slug)["state"]
    if not st.get("graded"):
        return False, "NO_VALIDATION_SCRIPT"
    return LABS.validate(st, st["lab_slug"])


def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    st = _ensure(session_id, scenario_slug)["state"]
    if not st.get("graded"):
        return None
    return LABS.task_results(st, st["lab_slug"])


def validate_mesh_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    res = lab_task_results(session_id, scenario_slug)
    if res is None:
        return False, "This lab has no per-task checks"
    for r in res:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"
