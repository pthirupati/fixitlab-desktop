"""Network-facing and workload commands of the GPU node model: `curl` against modelled listeners (DCGM exporter, Prometheus,
vLLM, Triton), dcgmi, promtool, NCCL tests, vLLM / Triton launchers and their systemd units, and the lab's scripts.

Everything the servers answer is computed from state. Benchmarks and bandwidth numbers are MODELLED and labelled as such in
their own output; no GPU, NIC or inference server exists behind them.
"""

from __future__ import annotations

import json
import re
import shlex

from . import gpu_model as M
from . import gpu_ops as ops
from . import gpu_serving as serving
from . import gpu_smi
from . import gpu_stack as stack
from . import gpu_shell as sh
from .gpu_shell import R, cmd, fail, flags_and_args, ok

HTTP: dict = {}  # svc -> fn(S, method, path, body) -> (status, text)


# ── listeners and curl ──────────────────────────────────────────────────────────────────────────────────────────────────
def listen(S: dict, port: int, svc: str, bind: str = "0.0.0.0") -> None:
    unlisten(S, svc)
    S["ports"][str(port)] = {"svc": svc, "bind": bind}


def unlisten(S: dict, svc: str) -> None:
    for p in [k for k, v in S["ports"].items() if v["svc"] == svc]:
        del S["ports"][p]


def resolve(S: dict, host: str) -> str:
    me = {S["host"]["name"], S["host"]["ip"], S["host"]["name"] + ".lab"}
    if host in ("localhost", "127.0.0.1", "::1", "[::1]"):
        return "loopback"
    if host in me:
        return "self"
    if host in S.get("remote_hosts", {}):
        return "remote:" + host
    return "unknown"


def http_probe(S: dict, host: str, port: int, path: str, method: str = "GET", body: str = "", from_remote: bool = False) -> tuple[str, int, str]:
    where = resolve(S, host)
    if where == "unknown":
        return "dns", 0, ""
    if where.startswith("remote:"):
        return "refused", 0, ""
    ent = S["ports"].get(str(port))
    if ent is None:
        return "refused", 0, ""
    if ent["bind"] in ("127.0.0.1", "::1") and (where != "loopback" or from_remote):
        return "refused", 0, ""
    h = HTTP.get(ent["svc"])
    if h is None:
        return "empty", 0, ""
    st, text = h(S, method, path, body)
    return "ok", st, text


@cmd("curl")
def c_curl(S, args, stdin, env):
    silent = fail_http = False
    method, body, url = "GET", "", ""
    headers = []
    i = 0
    show_code = None
    while i < len(args):
        a = args[i]
        if a in ("-X", "--request") and i + 1 < len(args):
            method, i = args[i + 1].upper(), i + 1
        elif a in ("-d", "--data", "--data-raw") and i + 1 < len(args):
            body, method, i = args[i + 1], "POST" if method == "GET" else method, i + 1
        elif a in ("-H", "--header") and i + 1 < len(args):
            headers.append(args[i + 1])
            i += 1
        elif a in ("-o", "--connect-timeout", "-m", "--max-time") and i + 1 < len(args):
            i += 1
        elif a == "-w" and i + 1 < len(args):
            show_code, i = args[i + 1], i + 1
        elif a.startswith("-") and not a.startswith("--") and len(a) > 1:
            silent = silent or "s" in a
            fail_http = fail_http or "f" in a
        elif a in ("--fail", "--silent"):
            fail_http, silent = fail_http or a == "--fail", silent or a == "--silent"
        elif not a.startswith("-"):
            url = a
        i += 1
    m = re.match(r"^(?:https?://)?(\[[^\]]+\]|[^/:?]+)(?::(\d+))?(/[^ ]*)?$", url)
    if not m:
        return fail("curl: no URL specified!", 2)
    host, port, path = m.group(1), int(m.group(2) or 80), m.group(3) or "/"
    S["_req_headers"] = headers  # for listeners that authenticate
    res, st, text = http_probe(S, host, port, path, method, body)
    S.pop("_req_headers", None)
    M.note(S, "curl", f"{host}:{port}{path.split('?')[0]}")
    if res == "dns":
        return fail(f"curl: (6) Could not resolve host: {host}", 6)
    if res == "refused":
        return fail(f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused", 7)
    if res == "empty":
        return fail("curl: (52) Empty reply from server", 52)
    if st >= 400 and fail_http:
        return fail(f"curl: (22) The requested URL returned error: {st}", 22)
    out = text
    if show_code:
        out += show_code.replace("%{http_code}", str(st))
    return R(out if out.endswith("\n") or show_code else out + ("\n" if out else ""))


# ── DCGM and its exporter ───────────────────────────────────────────────────────────────────────────────────────────────
DCGM_FIELDS = {
    "DCGM_FI_DEV_SM_CLOCK": ("gauge", "SM clock frequency (in MHz).", lambda S, g, v: v["clock"]),
    "DCGM_FI_DEV_GPU_TEMP": ("gauge", "GPU temperature (in C).", lambda S, g, v: v["temp"]),
    "DCGM_FI_DEV_POWER_USAGE": ("gauge", "Power draw (in W).", lambda S, g, v: v["draw"]),
    "DCGM_FI_DEV_GPU_UTIL": ("gauge", "GPU utilization (in %).", lambda S, g, v: v["util"]),
    "DCGM_FI_DEV_FB_USED": ("gauge", "Framebuffer memory used (in MiB).", lambda S, g, v: v["mem_used"]),
    "DCGM_FI_DEV_XID_ERRORS": ("gauge", "Value of the last XID error encountered.", lambda S, g, v: g.get("last_xid", 0)),
}


def exporter_state(S: dict) -> dict:
    return S["serving"].setdefault("dcgm", {"fields": [], "bind": "0.0.0.0", "port": 9400})


def dcgm_exporter_start(S: dict, unit: str) -> tuple[bool, str]:
    if not S["drv"]["kmod"] or S["drv"]["kmod"] != S["drv"]["lib"]:
        return False, "driver"
    ex = unit_exec(unit)
    addr = re.search(r"(?:-a|--address)[ =]+(\S+)", ex)
    coll = re.search(r"(?:-f|--collectors)[ =]+(\S+)", ex)
    a = addr.group(1) if addr else ":9400"
    host, _, port = a.rpartition(":")
    path = coll.group(1) if coll else "/etc/dcgm-exporter/default-counters.csv"
    txt = sh.read_file(S, path)
    if txt is None:
        M.jlog(S, "dcgm-exporter", f"{ops.hms(S)} dcgm-exporter[2201]: Error reading metrics file {path}: no such file")
        return False, "collectors"
    fields = [ln.split(",")[0].strip() for ln in txt.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    ex_s = exporter_state(S)
    ex_s.update(fields=fields, bind=host or "0.0.0.0", port=int(port or 9400))
    listen(S, int(port or 9400), "dcgm-exporter", "127.0.0.1" if host in ("127.0.0.1", "localhost") else "0.0.0.0")
    ops.daemon_start(S, "dcgm-exporter", "dcgm-exporter", ex.strip(), cmp=False)
    M.jlog(S, "dcgm-exporter", f"{ops.hms(S)} dcgm-exporter[2201]: Starting webserver on {a}")
    return True, ""


def dcgm_exporter_stop(S: dict) -> None:
    unlisten(S, "dcgm-exporter")
    ops.daemon_stop(S, "dcgm-exporter")


def unit_exec(unit: str) -> str:
    m = re.search(r"^ExecStart=(.*)$", unit, re.M)
    return m.group(1).strip() if m else ""


def exporter_http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    if path.split("?")[0] != "/metrics":
        return 404, "404 page not found"
    out = []
    for f in exporter_state(S)["fields"]:
        if f not in DCGM_FIELDS:
            continue
        typ, hlp, fn = DCGM_FIELDS[f]
        out += [f"# HELP {f} {hlp}", f"# TYPE {f} {typ}"]
        for g in S["gpus"]:
            if g["off_bus"]:
                continue
            v = M.view(S, g)
            out.append(f'{f}{{gpu="{g["idx"]}",UUID="{g["uuid"]}",device="nvidia{g["idx"]}",modelName="{M.sku_of(g)["name"]}",Hostname="{S["host"]["name"]}"}} {fn(S, g, v)}')
    return 200, "\n".join(out)


HTTP["dcgm-exporter"] = exporter_http
ops.SVC["dcgm-exporter"] = {"start": dcgm_exporter_start, "stop": dcgm_exporter_stop}


def simple_daemon(name: str, pname: str, cmp: bool = False):
    def start(S, unit):
        if not S["drv"]["kmod"] or S["drv"]["kmod"] != S["drv"]["lib"]:
            why = "Driver Not Loaded" if not S["drv"]["kmod"] else "Driver/library version mismatch"
            M.jlog(S, name, f"{ops.hms(S)} {name}[1301]: Failed to initialize NVML: {why}")
            return False, "nvml"
        ops.daemon_start(S, name, pname, unit_exec(unit) or pname)
        if name == "nvidia-persistenced":
            for g in S["gpus"]:
                g["pm"] = True
        return True, ""

    def stop(S):
        ops.daemon_stop(S, name)
        if name == "nvidia-persistenced":
            for g in S["gpus"]:
                g["pm"] = False
    return {"start": start, "stop": stop}


ops.SVC["nvidia-persistenced"] = simple_daemon("nvidia-persistenced", "nvidia-persiste")
ops.SVC["nvidia-dcgm"] = simple_daemon("nvidia-dcgm", "nv-hostengine")


def fm_start(S: dict, unit: str) -> tuple[bool, str]:
    d = S["drv"]
    if not d["kmod"]:
        return False, "no driver"
    fmv = d["pkgs"].get("nvidia-fabricmanager")
    if fmv != d["kmod"]:
        M.jlog(S, "nvidia-fabricmanager", f"{ops.hms(S)} nv-fabricmanager[1502]: fabric manager NVIDIA GPU driver interface version {fmv} don't match with driver version {d['kmod']}. Please update with matching NVIDIA driver package.")
        M.jlog(S, "nvidia-fabricmanager", f"{ops.hms(S)} nv-fabricmanager[1502]: failed to initialize the NVSwitch fabric")
        return False, "version"
    ops.daemon_start(S, "nvidia-fabricmanager", "nv-fabricmanager", unit_exec(unit) or "nv-fabricmanager")
    S["kernlog"].append(f"[{S['clock'] % 100000}.210000] nvidia-nvswitch: fabric manager started: all NVSwitch links trained")
    return True, ""


def fm_stop(S: dict) -> None:
    if any(p.get("prod") and not p.get("daemon") for p in S["procs"]):
        S["fm_stopped_under_jobs"] = True
    ops.daemon_stop(S, "nvidia-fabricmanager")


ops.SVC["nvidia-fabricmanager"] = {"start": fm_start, "stop": fm_stop}


@cmd("dcgmi")
def c_dcgmi(S, args, stdin, env):
    if "nvidia-dcgm" not in S["services"] or S["services"]["nvidia-dcgm"]["active"] != "active":
        return fail("Error: unable to establish a connection to the specified host: localhost\nError: Unable to connect to host engine. Host engine connection invalid/disconnected. (start nv-hostengine or the nvidia-dcgm service)", 255)
    if args[:2] == ["discovery", "-l"]:
        rows = [f"{len(S['gpus'])} GPUs found.", "+--------+----------------------------------------------------------------------+", "| GPU ID | Device Information                                                   |", "+--------+----------------------------------------------------------------------+"]
        for g in S["gpus"]:
            rows += [f"| {g['idx']:<6} | Name: {M.sku_of(g)['name']:<62} |", f"|        | PCI Bus ID: {g['bus']:<56} |"]
        M.note(S, "dcgmi-discovery")
        return ok("\n".join(rows))
    if args[:1] == ["diag"]:
        lvl = next((args[i + 1] for i, a in enumerate(args) if a == "-r" and i + 1 < len(args)), "1")
        findings: list[tuple[str, str]] = []
        for g in S["gpus"]:
            if g["off_bus"]:
                findings.append((f"GPU{g['idx']}", "GPU is lost"))
            elif g["retired"]["pending"]:
                findings.append((f"GPU{g['idx']}", "pending page retirement"))
        for g in S["gpus"]:
            if not g["pm"] and not g["off_bus"]:
                findings.append(("Persistence", f"GPU{g['idx']}: persistence mode is disabled; enable it with 'nvidia-smi -i {g['idx']} -pm 1'"))
        for var in ("CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES"):
            if env.get(var):
                findings.append(("Environment", f"{var} is set to '{env[var]}' in the environment of this shell; unset it and run the diagnostic again"))
        for p in S["procs"]:
            if p.get("gfx"):
                findings.append(("Graphics", f"GPU{p['gpu'][0]}: graphics process {p['name']} (pid {p['pid']}) is using the GPU; stop the display manager"))
        line = "+---------------------------+------------------------------------------------+"
        rows = ["Successfully ran diagnostic for group.", line, f"| {'Diagnostic':<25} | {'Result':<46} |", line.replace("-", "="),
                f"| {'Deployment':<25} | {'Fail' if findings else 'Pass':<46} |"]
        for kind, text in findings:
            rows.append(f"| {kind:<25} | " + text[:46].ljust(46) + " |")
            if len(text) > 46:
                rows.append(f"| {'':<25} | " + text[46:92].ljust(46) + " |")
        rows.append(line)
        S["serving"]["diag_last"] = {"t": S["clock"], "ok": not findings, "kinds": sorted({k for k, _ in findings})}
        M.note(S, "dcgmi-diag", lvl)
        if findings:
            M.note(S, "dcgmi-diag-fail", ",".join(sorted({k for k, _ in findings})))
        return ok("\n".join(rows))
    return fail("dcgmi: this lab supports 'dcgmi discovery -l' and 'dcgmi diag -r 1|2'", 1)


# ── Prometheus ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def prom_load(S: dict, unit: str = "") -> tuple[bool, str]:
    txt = sh.read_file(S, "/etc/prometheus/prometheus.yml")
    if txt is None:
        return False, "no config"
    ok_, err = prom_validate(txt)
    if not ok_:
        M.jlog(S, "prometheus", f"{ops.hms(S)} prometheus[1900]: Error loading config (--config.file=/etc/prometheus/prometheus.yml): {err}")
        return False, err
    S["prom"]["loaded"] = txt
    listen(S, 9090, "prometheus")
    return True, ""


def prom_validate(txt: str) -> tuple[bool, str]:
    import yaml
    try:
        d = yaml.safe_load(txt) or {}
    except yaml.YAMLError as exc:
        return False, "parsing YAML file /etc/prometheus/prometheus.yml: " + str(exc).splitlines()[0]
    if not isinstance(d.get("scrape_configs"), list):
        return False, "no scrape_configs in config"
    for sc in d["scrape_configs"]:
        if not sc.get("job_name"):
            return False, "scrape config is missing job_name"
    return True, ""


def prom_targets(S: dict) -> list[dict]:
    import yaml
    d = yaml.safe_load(S["prom"].get("loaded") or "scrape_configs: []") or {}
    out = []
    for sc in d.get("scrape_configs") or []:
        path = sc.get("metrics_path", "/metrics")
        for stc in sc.get("static_configs") or []:
            for t in stc.get("targets") or []:
                host, _, port = str(t).rpartition(":")
                res, st, text = http_probe(S, host, int(port or 80), path, from_remote=host not in ("localhost", "127.0.0.1"))
                if res == "refused":
                    health, err = "down", f"Get \"http://{t}{path}\": dial tcp {S['host']['ip'] if host != 'localhost' else '127.0.0.1'}:{port}: connect: connection refused"
                elif res == "dns":
                    health, err = "down", f"Get \"http://{t}{path}\": dial tcp: lookup {host} on 10.20.0.2:53: no such host"
                elif res != "ok" or st != 200:
                    health, err = "down", f"server returned HTTP status {st} {'Not Found' if st == 404 else ''}".strip()
                else:
                    health, err = "up", ""
                out.append({"job": sc["job_name"], "instance": str(t), "health": health, "lastError": err, "path": path, "body": text if health == "up" else ""})
    return out


def prom_http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    p = path.split("?")[0]
    if p == "/-/ready" or p == "/-/healthy":
        return 200, "Prometheus Server is Ready."
    if p == "/-/reload":
        if method != "POST":
            return 405, "Method Not Allowed"
        okk, err = prom_load(S)
        return (200, "") if okk else (500, f"failed to reload config: {err}")
    if p == "/api/v1/targets":
        ts = prom_targets(S)
        return 200, json.dumps({"status": "success", "data": {"activeTargets": [{"labels": {"job": t["job"], "instance": t["instance"]}, "scrapeUrl": f"http://{t['instance']}{t['path']}", "health": t["health"], "lastError": t["lastError"]} for t in ts]}})
    if p == "/api/v1/query":
        q = re.search(r"query=([^&]+)", path)
        expr = re.sub(r"%7B|%7D|%22|%3D", lambda m: {"%7B": "{", "%7D": "}", "%22": '"', "%3D": "="}[m.group(0)], q.group(1)) if q else ""
        name = re.match(r"\s*([A-Za-z_:][\w:]*)", expr)
        nm = name.group(1) if name else ""
        ts = prom_targets(S)
        if nm == "up":
            return 200, json.dumps({"status": "success", "data": {"resultType": "vector", "result": [{"metric": {"__name__": "up", "job": t["job"], "instance": t["instance"]}, "value": [S["clock"], "1" if t["health"] == "up" else "0"]} for t in ts]}})
        res = []
        for t in ts:
            if t["health"] != "up":
                continue
            for line in t["body"].splitlines():
                if line.startswith(nm + "{"):
                    lab = dict(re.findall(r'(\w+)="([^"]*)"', line))
                    res.append({"metric": {"__name__": nm, **lab, "job": t["job"]}, "value": [S["clock"], line.rsplit(" ", 1)[1]]})
        return 200, json.dumps({"status": "success", "data": {"resultType": "vector", "result": res}})
    return 404, "404 page not found"


HTTP["prometheus"] = prom_http
ops.SVC["prometheus"] = {"start": prom_load, "stop": lambda S: unlisten(S, "prometheus"), "reload": lambda S: prom_load(S)}


def prom_reload_verb(S: dict) -> None:
    prom_load(S)


@cmd("promtool")
def c_promtool(S, args, stdin, env):
    if args[:2] == ["check", "config"] and len(args) > 2:
        txt = sh.read_file(S, args[2])
        if txt is None:
            return fail(f"Checking {args[2]}\n  FAILED: open {args[2]}: no such file or directory", 1)
        okk, err = prom_validate(txt)
        M.note(S, "promtool", args[2])
        return ok(f"Checking {args[2]}\n  SUCCESS: 1 rule files found" if okk else f"Checking {args[2]}\n  FAILED: {err}") if okk else R("", f"Checking {args[2]}\n  FAILED: {err}\n", 1)
    return fail("promtool: this lab supports 'promtool check config <file>'", 1)


# ── NCCL ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def login_env(S: dict) -> dict:
    """The environment a fresh login shell gets from /etc/profile.d/*.sh (what a production job launcher inherits)."""
    e: dict = {}
    for path in sorted(k for k in S["fs"] if k.startswith("/etc/profile.d/") and k.endswith(".sh")):
        for ln in S["fs"][path]["c"].splitlines():
            m = re.match(r"^\s*export\s+([A-Za-z_]\w*)=(.*)$", ln)
            if m:
                val = m.group(2).strip().strip("'\"")
                known = {**sh.BASE_ENV, **e}
                e[m.group(1)] = re.sub(r"\$\{?(\w+)\}?", lambda mm: known.get(mm.group(1), ""), val).strip(":")
    return e


def nccl_perf(S: dict, env: dict, nodes: int) -> dict:
    """MODELLED busbw (GB/s) and the transports NCCL would log, from the environment and the node's fabric state."""
    n = len(S["gpus"])
    p2p_off = env.get("NCCL_P2P_DISABLE") == "1"
    ib_off = env.get("NCCL_IB_DISABLE") == "1"
    ifname = env.get("NCCL_SOCKET_IFNAME", "")
    fabric = gpu_smi.fabric_ok(S) and M.all_links_up(S) and any(g["links_up"] for g in S["gpus"])
    intra = 232.0 if (fabric and not p2p_off) else (96.0 if not p2p_off else 17.5)
    transport = "P2P/CUMEM" if not p2p_off and fabric else "SHM/direct/direct"
    hang = ""
    ib_error = ""
    if nodes > 1:
        down = set((S.get("ib") or {}).get("down", []))
        hcas = [f"mlx5_{i}" for i in range(4)]
        sel_env = env.get("NCCL_IB_HCA", "")
        if sel_env:
            # NCCL_IB_HCA semantics: a comma list of name[:port] prefixes ("mlx5" selects mlx5_0..3); "=" makes it exact, "^" excludes.
            exclude = sel_env.startswith("^")
            spec = sel_env[1:] if exclude else sel_env
            exact = spec.startswith("=")
            names = [x.strip().split(":")[0] for x in spec.lstrip("=").split(",") if x.strip()]
            sel = [h for h in hcas if any(h == n if exact else h.startswith(n) for n in names) != exclude]
        else:
            sel = hcas
        bad = [h for h in sel if h in down]
        if bad and not ib_off:
            ib_error = (f"NCCL WARN NET/IB : Got completion from peer 10.40.0.18<45711> with status=12 opcode=0 len=0 vendor err 129 (Recv) "
                        f"localGid ::ffff:10.40.0.17 remoteGidsRaw ... on {bad[0]}:1 (transport retry counter exceeded)")
        if ib_off:
            net, net_bw = "Socket", 2.7
            if ifname in ("eth0",) or ifname == "":
                net_bw = 0.11 if ifname == "eth0" else 2.7
        elif not sel:
            net, net_bw = "Socket", 2.7
        else:
            net, net_bw = "IB", round(168.0 * len(sel) / 4, 2)
        known = S["nccl"].get("ifaces") or ["lo", "eth0", "enp1s0f0", "ibs1"]
        if ifname and ifname.lstrip("=^") not in known:
            hang = f"NCCL WARN Bootstrap: no socket interface found (NCCL_SOCKET_IFNAME={ifname})"
        bus = min(intra, net_bw * (1.0 if net == "IB" else 1.0))
    else:
        net, bus = "none", intra
    return {"bus": round(bus, 2), "transport": transport, "net": net, "hang": hang, "fabric": fabric, "ib_off": ib_off, "ib_error": ib_error,
            "rails": len(sel) if nodes > 1 and not ib_off else 0}


@cmd("all_reduce_perf", "all_gather_perf")
def c_nccl(S, args, stdin, env):
    if "-g" not in args:
        return fail("all_reduce_perf: usage: all_reduce_perf -b 8 -e 1G -f 2 -g <ngpus>   (nccl-tests)", 1)
    okk, why = stack.cuda_runtime_ok(S)
    if not okk:
        return fail(f"NCCL WARN Cuda failure 'system not yet initialized'\n{S['host']['name']}: Test CUDA failure common.cu:1018 'system not yet initialized'\n .. {S['host']['name']} pid 4412: Test failure common.cu:891", 3)
    if gpu_smi.nvml_error(S):
        return fail("CUDA failure: driver is not usable; check nvidia-smi", 1)
    e = dict(env)
    if e.get("NCCL_DEBUG") == "INFO":
        S["nccl"]["debug_seen"] = True
    nodes = int(e.get("NCCL_TEST_NODES", S["nccl"].get("nodes", 1)))
    perf = nccl_perf(S, e, nodes)
    g = int(args[args.index("-g") + 1])
    if perf.get("ib_error"):
        S["nccl"]["last"] = {"bus": 0.0, "t": S["clock"], "env_ok": False, "nodes": nodes, "p2p_off": e.get("NCCL_P2P_DISABLE") == "1", "ib_off": False, "ib_error": True}
        M.note(S, "nccl-test", "ib-error")
        host = S["host"]["name"]
        return R(f"{host}:4412:4412 [0] {perf['ib_error']}\n", f"{host}: NCCL error: remote process exited or there was a network error (modelled)\n", 1)
    lines = []
    if e.get("NCCL_DEBUG") in ("INFO", "WARN", "TRACE"):
        host = S["host"]["name"]
        if perf["hang"]:
            lines.append(f"{host}:4412:4412 [0] {perf['hang']}")
        lines += [f"{host}:4412:4412 [0] NCCL INFO NET/{perf['net'] if perf['net'] != 'none' else 'Plugin'} : Using [0]{'mlx5_0:1/IB' if perf['net'] == 'IB' else 'eth0:' + S['host']['ip'] + '<0>' if perf['net'] == 'Socket' else 'none'}",
                  f"{host}:4412:4412 [0] NCCL INFO Using network {perf['net'] if perf['net'] != 'none' else 'Socket'}",
                  f"{host}:4412:4412 [0] NCCL INFO Channel 00/24 : 0[0] -> 1[1] via {perf['transport']}"]
        if not perf["fabric"]:
            lines.append(f"{host}:4412:4412 [0] NCCL INFO NVLS multicast support is not available on dev 0")
    if perf["hang"]:
        S["nccl"]["last"] = {"bus": 0.0, "t": S["clock"], "env_ok": False, "nodes": nodes, "p2p_off": e.get("NCCL_P2P_DISABLE") == "1", "ib_off": e.get("NCCL_IB_DISABLE") == "1"}
        M.note(S, "nccl-test", "hang")
        return R("\n".join(lines) + "\n", f"{S['host']['name']}: NCCL init timed out: bootstrap could not connect (modelled)\n", 1)
    hdr = ["# nccl-tests (MODELLED OUTPUT: this node has no GPUs; numbers are computed from the environment, not measured)",
           f"# nThread 1 nGpus {g} minBytes 8 maxBytes 1073741824 step: 2(factor) warmup iters: 5 iters: 20 agg iters: 1 validation: 1 graph: 0", "#",
           "#                                                              out-of-place                       in-place",
           "#       size         count      type   redop    root     time   algbw   busbw #wrong     time   algbw   busbw #wrong",
           "#        (B)    (elements)                               (us)  (GB/s)  (GB/s)            (us)  (GB/s)  (GB/s)"]
    rows = []
    for sz in (1048576, 16777216, 268435456, 1073741824):
        scale = {1048576: 0.07, 16777216: 0.55, 268435456: 0.95, 1073741824: 1.0}[sz]
        bw = perf["bus"] * scale
        alg = bw / (2 * (g * nodes - 1) / (g * nodes))
        t = sz / (alg * 1e3)
        rows.append(f"{sz:>12}{sz // 4:>14}{'float':>10}{'sum':>8}{-1:>8}{t:>9.1f}{alg:>8.2f}{bw:>8.2f}{0:>6}{t * 0.99:>11.1f}{alg:>8.2f}{bw:>8.2f}{0:>6}")
    S["nccl"]["last"] = {"bus": perf["bus"], "t": S["clock"], "env_ok": not perf["hang"], "nodes": nodes, "p2p_off": e.get("NCCL_P2P_DISABLE") == "1", "ib_off": e.get("NCCL_IB_DISABLE") == "1",
                         "rails": perf.get("rails", 0), "net": perf["net"]}
    M.note(S, "nccl-test", perf["bus"])
    return ok("\n".join(lines + hdr + rows + [f"# Avg bus bandwidth    : {perf['bus'] * 0.74:.4f}", "#"]))


@cmd("mpirun")
def c_mpirun(S, args, stdin, env):
    if "all_reduce_perf" not in args:
        return fail("mpirun: this lab runs 'mpirun ... all_reduce_perf -g 8' across the node pair", 1)
    nodes = max(2, len(re.findall(r"gpu-node-\d+", " ".join(args))))
    return c_nccl(S, args[args.index("all_reduce_perf") + 1:], stdin, {**env, "NCCL_TEST_NODES": str(nodes)})


# ── vLLM and Triton ─────────────────────────────────────────────────────────────────────────────────────────────────────
def expand_unit_env(S: dict, unit: str) -> tuple[dict, str]:
    envd: dict = {}
    for m in re.finditer(r"^Environment=(.*)$", unit, re.M):
        for tok in shlex.split(m.group(1)):
            k, _, v = tok.partition("=")
            envd[k] = v
    for m in re.finditer(r"^EnvironmentFile=-?(.*)$", unit, re.M):
        txt = sh.read_file(S, m.group(1).strip())
        if txt is None and not m.group(0).startswith("EnvironmentFile=-"):
            return envd, f"Failed to load environment files: No such file or directory ({m.group(1).strip()})"
        for ln in (txt or "").splitlines():
            mm = re.match(r"^\s*([A-Za-z_]\w*)=(.*)$", ln)
            if mm:
                envd[mm.group(1)] = mm.group(2).strip().strip("'\"")
    return envd, ""


def start_vllm_runtime(S: dict, cfg: serving.VllmCfg, svc: str, label: str) -> tuple[bool, list[str]]:
    res = serving.evaluate_vllm(S, cfg)
    if not res["ok"]:
        return False, res["logs"]
    old = [p for p in S["procs"] if p.get("serving") == svc]
    for p in old:
        S["procs"].remove(p)
    for gi in res["use"]:
        p = M.add_proc(S, cfg.user, "VLLM::EngineCore", f"vllm serve {cfg.model}", gi, res["mem_per_gpu"], 85 if False else 3, age=0, prod=True)
        p["serving"] = svc
    S["serving"]["vllm"] = {"svc": svc, "run": {k: v for k, v in res.items() if k != "cfg"}, "cfg": cfg.__dict__.copy(), "started": S["clock"]}
    listen(S, cfg.port, "vllm", "0.0.0.0")
    return True, res["logs"]


def vllm_unit_start(S: dict, unit: str) -> tuple[bool, str]:
    envd, err = expand_unit_env(S, unit)
    if err:
        M.jlog(S, "vllm", f"{ops.hms(S)} systemd[1]: vllm.service: {err}")
        return False, err
    ex = unit_exec(unit)
    for k, v in envd.items():
        ex = ex.replace("${" + k + "}", v).replace("$" + k, v)
    ex = re.sub(r"\$\{?\w+\}?", "", ex)
    try:
        argv = shlex.split(ex)
    except ValueError:
        return False, "bad ExecStart"
    if "serve" not in argv:
        M.jlog(S, "vllm", f"{ops.hms(S)} systemd[1]: vllm.service: ExecStart does not run 'vllm serve'")
        return False, "exec"
    cfg, perr = serving.parse_vllm_args(argv[argv.index("serve"):])
    user = unit_key_user(unit)
    cfg.user = user
    cvd = envd.get("CUDA_VISIBLE_DEVICES")
    cfg.visible = [int(x) for x in cvd.split(",") if x.strip().isdigit()] if cvd else []
    cfg.hf_token = bool(envd.get("HF_TOKEN"))
    if perr:
        M.jlog(S, "vllm", f"{ops.hms(S)} vllm[2301]: {perr}")
        return False, perr
    okk, logs = start_vllm_runtime(S, cfg, "vllm", "vllm")
    for ln in logs:
        M.jlog(S, "vllm", f"{ops.hms(S)} vllm[2301]: {ln}")
    return okk, logs[-1] if logs else ""


def unit_key_user(unit: str) -> str:
    m = re.search(r"^User=(\S+)", unit, re.M)
    return m.group(1) if m else "root"


def vllm_stop(S: dict) -> None:
    S["procs"] = [p for p in S["procs"] if p.get("serving") != "vllm"]
    unlisten(S, "vllm")
    S["serving"].pop("vllm", None)


def vllm_http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    run = (S["serving"].get("vllm") or {}).get("run")
    p = path.split("?")[0]
    if not run:
        return 503, ""
    if p == "/health":
        return 200, ""
    if p == "/v1/models":
        return 200, json.dumps({"object": "list", "data": [{"id": run["name"], "object": "model", "max_model_len": (S["serving"]["vllm"]["cfg"].get("max_model_len") or 0)}]})
    if p == "/metrics":
        return 200, f"# HELP vllm:gpu_cache_usage_perc GPU KV-cache usage.\nvllm:gpu_cache_usage_perc{{model_name=\"{run['name']}\"}} 0.0\nvllm:num_requests_waiting{{model_name=\"{run['name']}\"}} 0.0\nvllm:num_requests_running{{model_name=\"{run['name']}\"}} 0.0"
    if p in ("/v1/completions", "/v1/chat/completions") and method == "POST":
        return 200, json.dumps({"id": "cmpl-" + M.h("c", S["clock"])[:8], "object": "text_completion", "model": run["name"], "choices": [{"index": 0, "text": " (modelled completion)", "finish_reason": "length"}]})
    return 404, '{"detail":"Not Found"}'


HTTP["vllm"] = vllm_http
ops.SVC["vllm"] = {"start": vllm_unit_start, "stop": vllm_stop}


@cmd("vllm")
def c_vllm(S, args, stdin, env):
    if not args or args[0] != "serve":
        return fail("usage: vllm serve <model> [--tensor-parallel-size N] [--max-model-len N] [--gpu-memory-utilization F] ...\n(this lab supports 'vllm serve')", 2)
    cfg, perr = serving.parse_vllm_args(args)
    if perr:
        return fail(perr, 2)
    cfg.hf_token = bool(env.get("HF_TOKEN"))
    cvd = env.get("CUDA_VISIBLE_DEVICES")
    cfg.visible = [int(x) for x in cvd.split(",") if x.strip().isdigit()] if cvd else []
    if str(cfg.port) in S["ports"]:
        return fail(f"ERROR:    [Errno 98] error while attempting to bind on address ('{cfg.host}', {cfg.port}): address already in use", 1)
    okk, logs = start_vllm_runtime(S, cfg, "vllm-cli", "vllm")
    M.note(S, "vllm-serve", cfg.model)
    if okk:
        S["serving"]["vllm"]["svc"] = "vllm-cli"
        return ok("\n".join(logs + ["(the server keeps running in the background of this lab terminal; stop it with 'pkill -f \"vllm serve\"')"]))
    return R("\n".join(logs[:-1]) + ("\n" if len(logs) > 1 else ""), logs[-1] + "\n", 1)


@cmd("llm-bench")
def c_llm_bench(S, args, stdin, env):
    run = (S["serving"].get("vllm") or {}).get("run")
    if not run:
        return fail("llm-bench: connection refused: no vLLM server is listening (start it first)", 1)
    _, val, _ = flags_and_args([a for a in args], "")
    conc = int(next((args[i + 1] for i, a in enumerate(args) if a == "--concurrency"), 32))
    pt = int(next((args[i + 1] for i, a in enumerate(args) if a == "--prompt-tokens"), 1024))
    ot = int(next((args[i + 1] for i, a in enumerate(args) if a == "--output-tokens"), 256))
    cfg = serving.VllmCfg(**S["serving"]["vllm"]["cfg"])
    r = serving.vllm_bench(S, {**run, "cfg": cfg}, conc, pt, ot)
    S["serving"]["bench"] = dict(r, conc=conc, prompt=pt, out=ot, t=S["clock"])
    S["serving"].setdefault("bench_hist", []).append(S["serving"]["bench"])
    M.note(S, "llm-bench", conc)
    return ok(f"llm-bench (MODELLED: computed from the KV-cache size and max_num_seqs, not measured)\nconcurrency={conc} prompt_tokens={pt} output_tokens={ot}\nrunning={r['running']} waiting={r['waiting']} preemptions={r['preemptions']}\nthroughput={r['tok_s']} tok/s  p95_ttft={r['p95_ttft_ms']} ms  success_rate={r['ok_rate']:.2f}\n" + (f"WARNING scheduler.py: Sequence group preempted by PreemptionMode.RECOMPUTE because there is not enough KV cache space ({r['preemptions']} requests)\n" if r["preemptions"] else ""))


def triton_start(S: dict, unit: str) -> tuple[bool, str]:
    ex = unit_exec(unit)
    m = re.search(r"--model-repository[ =](\S+)", ex)
    repo = m.group(1) if m else "/models/triton"
    user = unit_key_user(unit)
    res = serving.evaluate_triton(S, repo, 0, user)
    for ln in res["logs"]:
        M.jlog(S, "tritonserver", f"{ops.hms(S)} tritonserver[2410]: {ln}")
    S["serving"]["triton"] = res
    p = M.add_proc(S, user, "tritonserver", f"tritonserver --model-repository={repo}", 0, res["used_mib"] + 300, 3, age=0, prod=True)
    p["serving"] = "tritonserver"
    listen(S, 8000, "triton")
    if not res["ok"] and not any(m["state"] == "READY" for m in res["models"].values()):
        pass
    return True, ""


def triton_stop(S: dict) -> None:
    S["procs"] = [p for p in S["procs"] if p.get("serving") != "tritonserver"]
    unlisten(S, "triton")
    S["serving"].pop("triton", None)


def triton_http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    t = S["serving"].get("triton")
    p = path.split("?")[0]
    if not t:
        return 503, ""
    if p == "/v2/health/live":
        return 200, ""
    if p == "/v2/health/ready":
        return (200, "") if t["ok"] else (400, "")
    m = re.fullmatch(r"/v2/models/([^/]+)(/ready)?", p)
    if m:
        mod = t["models"].get(m.group(1))
        if mod is None:
            return 400, json.dumps({"error": f"Request for unknown model: '{m.group(1)}' is not found"})
        if m.group(2):
            return (200, "") if mod["state"] == "READY" else (400, json.dumps({"error": f"Request for unknown model: '{m.group(1)}' has no available versions"}))
        return 200, json.dumps({"name": m.group(1), "versions": ["1"], "platform": "onnxruntime_onnx"})
    if p == "/v2/repository/index":
        return 200, json.dumps([{"name": n, "version": "1", "state": m["state"], "reason": m["reason"]} for n, m in t["models"].items()])
    return 404, ""


HTTP["triton"] = triton_http
ops.SVC["tritonserver"] = {"start": triton_start, "stop": triton_stop}


@cmd("tritonserver")
def c_tritonserver(S, args, stdin, env):
    m = next((a.split("=", 1)[1] for a in args if a.startswith("--model-repository=")), None)
    if m is None:
        return fail("error: --model-repository is required", 1)
    S["services"].setdefault("tritonserver", {"active": "inactive", "enabled": False, "desc": "Triton"})
    okk, _ = triton_start(S, f"ExecStart=tritonserver --model-repository={m}")
    t = S["serving"]["triton"]
    return ok("\n".join(t["logs"]) + "\n(Triton keeps running in the background of this lab terminal)")


@cmd("perf_analyzer")
def c_perf(S, args, stdin, env):
    t = S["serving"].get("triton")
    if not t:
        return fail("error: failed to connect to server: Connection refused (is tritonserver running?)", 1)
    mname = next((args[i + 1] for i, a in enumerate(args) if a in ("-m",) and i + 1 < len(args)), "")
    mod = t["models"].get(mname)
    if mod is None or mod["state"] != "READY":
        return fail(f"error: unable to get model metadata: Request for unknown model: '{mname}' is not found", 1)
    conc = int(next((args[i + 1] for i, a in enumerate(args) if a == "--concurrency-range"), 8))
    cfg = serving.parse_pbtxt((S["fs"].get(f"/models/triton/{mname}/config.pbtxt") or {"c": ""})["c"])
    dyn = bool(cfg["dyn"])
    batch = max(1, cfg["max_batch_size"])
    base = 410.0 * mod.get("instances", 1)
    thr = base * (min(conc, batch, 16) ** 0.55 if dyn else 1.0)
    S["serving"]["perf"] = {"model": mname, "thr": round(thr, 1), "dyn": dyn}
    M.note(S, "perf-analyzer", mname)
    return ok(f"*** Measurement Settings (MODELLED: not a real Triton) ***\nRequest concurrency: {conc}\n  Throughput: {thr:.1f} infer/sec\n  p99 latency: {int(1e6 * conc / thr * 1.4)} usec")


# ── scripts and shells ──────────────────────────────────────────────────────────────────────────────────────────────────
PROGRAMS: dict = {}  # kind -> fn(S, params, argv) -> R


def run_script(S: dict, path: str, argv: list[str]) -> R:
    full = sh.norm(S, path)
    node = S["fs"].get(full)
    if node is None:
        return fail(f"bash: {path}: No such file or directory", 127)
    prog = S.get("programs", {}).get(full)
    if prog:
        fn = PROGRAMS.get(prog["kind"])
        if fn:
            return fn(S, prog, argv)
    out = []
    for ln in node["c"].splitlines():
        if ln.strip() and not ln.lstrip().startswith("#"):
            r = sh.run_line(S, ln, 1, record=False)
            if r["out"]:
                out.append(r["out"])
    return ok("\n".join(out))


def _script(S, argv, stdin, env):
    name = argv[0]
    if name in ("bash", "sh", "python", "python3") and len(argv) > 1:
        if argv[1] == "-c" and len(argv) > 2:
            if name in ("bash", "sh"):
                r = sh.run_line(S, argv[2], 1, record=False)
                return R(r["out"] + "\n" if r["out"] else "", "", r["exit"])
            return fail(f"{name}: inline python is not available on the host; use a container (docker run ... python3 -c ...)")
        if argv[1] in ("-l", "--login"):
            return R()
        return run_script(S, argv[1], argv[2:])
    if name in ("bash", "sh"):
        return R()
    if name.startswith(("./", "/")):
        n = S["fs"].get(sh.norm(S, name))
        if n is None:
            return fail(f"bash: {name}: No such file or directory", 127)
        if int(n["m"], 8) & 0o111 == 0:
            return fail(f"bash: {name}: Permission denied", 126)
        return run_script(S, name, argv[1:])
    return fail(f"bash: {name}: command not found", 127)


sh.COMMANDS["__script__"] = _script
for _n in ("bash", "sh", "python3", "python"):
    sh.COMMANDS[_n] = lambda S, args, stdin, env, _n=_n: _script(S, [_n] + args, stdin, env)


def relogin(S: dict) -> R:
    S["env"] = dict(login_env(S))
    M.note(S, "relogin")
    return R()


sh.COMMANDS["exec"] = lambda S, args, stdin, env: relogin(S) if args[:1] and args[0] in ("bash", "sh", "su") else fail("exec: only 'exec bash -l' is supported")
sh.COMMANDS["su"] = lambda S, args, stdin, env: relogin(S)
sh.COMMANDS["login"] = lambda S, args, stdin, env: relogin(S)
_orig_bash = sh.COMMANDS["bash"]
sh.COMMANDS["bash"] = lambda S, args, stdin, env: relogin(S) if args[:1] in (["-l"], ["--login"]) else _orig_bash(S, args, stdin, env)


@cmd("ip")
def c_ip(S, args, stdin, env):
    if args and args[0] in ("-br", "-brief") and args[1:2] in (["addr"], ["a"], ["address"]) or args[:1] in (["addr"], ["a"]):
        rows = ["lo               UNKNOWN        127.0.0.1/8", f"eth0             UP             {S['host']['ip']}/24   # 1 GbE management",
                "enp1s0f0         UP             10.30.0.17/24   # 25 GbE data", "ibs1             UP             10.40.0.17/24   # InfiniBand IPoIB"]
        return ok("\n".join(rows))
    return fail("ip: this lab supports 'ip -br addr'", 1)


@cmd("ibdev2netdev")
def c_ibdev(S, args, stdin, env):
    down = set((S.get("ib") or {}).get("down", []))
    M.note(S, "ibdev2netdev")
    return ok("\n".join(f"mlx5_{i} port 1 ==> ibs{i + 1} ({'Down' if f'mlx5_{i}' in down else 'Up'})" for i in range(4)))
