"""Swarm mode on the lab's one Docker host: `docker swarm`, `node`, `service` and `stack`.

The host is the only node, so it is the manager and runs every task. Tasks are real containers of the runtime model
(`docker ps`, logs, networks and published ports all see them) and the service's replica count is reconciled before
every command, as the orchestrator would. A second machine cannot join, and `secret` / `config` are not modelled.
"""
from __future__ import annotations

import json
import shlex

from . import docker_cli as cli
from . import docker_rt as rtm

NOT_MANAGER = ('Error response from daemon: This node is not a swarm manager. Use "docker swarm init" or "docker swarm join" '
               "to connect this node to swarm and try again.")
ADDRESS = "192.168.56.10"
NODE = "lab-docker-01"
HISTORY = 5


def swarm(state: dict) -> dict | None:
    return rtm.rt(state).get("swarm")


def _id(state: dict, *parts) -> str:
    sw = swarm(state) or {}
    sw["seq"] = int(sw.get("seq") or 0) + 1
    return (rtm._h("swarm", sw["seq"], *parts) + rtm._h("swarm2", sw["seq"], *parts))[:25]


def _out(text: str = "", code: int = 0) -> cli.Out:
    o = cli.Out()
    if code:
        return o.err(text, code)
    if text:
        o.p(text)
    return o


def _overlay(state: dict, name: str, driver: str = "overlay") -> None:
    net = rtm.new_network(state, name, driver, "", False)
    net["scope"] = "swarm" if driver == "overlay" else "local"
    state.setdefault("networks", []).append(net)


def _err(text: str) -> cli.Out:
    return cli.Out().err(text, 1)


def _parse(cmd: str, args: list[str], value: str = "", boolean: str = "", alias: dict | None = None, stop: bool = False):
    opts, pos, err = cli.Flags(cmd, value=value, boolean=boolean + " --help", alias=alias, stop=stop).parse(args)
    return opts, pos, err


def _one(opts: dict, name: str, default=None):
    return opts[name][-1] if name in opts else default


# ── tasks ───────────────────────────────────────────────────────────────────

def _container(state: dict, task: dict) -> dict | None:
    c = rtm.find_container(state, task["container"]) if task.get("container") else None
    return c


def _live(state: dict, task: dict) -> bool:
    c = _container(state, task)
    return task["desired"] == "Running" and c is not None and c["state"] in ("running", "restarting")


def _drop(state: dict, task: dict) -> None:
    c = _container(state, task)
    if c is not None:
        if c["state"] in ("running", "restarting"):
            rtm.deliver_signal(state, c, "TERM")
        cli.remove_container(state, c, force=True)
    task["container"] = ""


def _shutdown(state: dict, task: dict) -> None:
    c = _container(state, task)
    if c is not None and c["state"] in ("running", "restarting"):
        rtm.deliver_signal(state, c, "TERM")
    task["desired"] = "Shutdown"
    if task["state"] == "Running":
        task["state"] = "Shutdown"


def _wanted(sw: dict, svc: dict) -> int:
    if sw["availability"] != "active":
        return 0 if sw["availability"] == "drain" else sum(1 for t in svc["tasks"] if t["desired"] == "Running")
    return 1 if svc["mode"] == "global" else svc["replicas"]


def _start_task(state: dict, sw: dict, svc: dict, slot: int) -> None:
    tid = _id(state, svc["name"], slot)
    name = f"{svc['name']}.{slot}.{tid}"
    task = {"id": tid, "slot": slot, "image": svc["image"], "desired": "Running", "state": "Running", "error": "",
            "container": "", "version": svc["version"]}
    svc["tasks"].append(task)
    args = ["-d", "--name", name, "--label", f"com.docker.swarm.service.name={svc['name']}",
            "--label", f"com.docker.swarm.task.name={svc['name']}.{slot}"]
    if svc.get("stack"):
        args += ["--label", f"com.docker.stack.namespace={svc['stack']}"]
    for env in svc["env"]:
        args += ["-e", env]
    for net in svc["networks"]:
        args += ["--network", net, "--network-alias", svc.get("alias") or svc["name"]]
    # The routing mesh publishes a port once for the whole service: the first live task holds it.
    if not any(_live(state, t) for t in svc["tasks"] if t is not task):
        for port in svc["ports"]:
            args += ["-p", f"{port['published']}:{port['target']}/{port['protocol']}"]
    args += [svc["image"], *svc["command"]]
    out = cli.cmd_run(state, args)
    c = rtm.find_container(state, name)
    task["container"] = name if c is not None else ""
    if out.code or c is None:
        task["state"] = "Rejected" if c is None else "Failed"
        task["error"] = next((ln.replace("docker: ", "").replace("Error response from daemon: ", "")
                              for ln in out.lines if "rror" in ln), "task failed to start")[:120]
        task["desired"] = "Shutdown"


def reconcile(state: dict) -> None:
    """Make every service run its wanted number of tasks. A failed task is replaced once per command."""
    sw = swarm(state)
    if not sw:
        return
    for svc in sw["services"].values():
        for task in svc["tasks"]:
            if task["desired"] != "Running":
                continue
            c = _container(state, task)
            if c is None:
                task.update(desired="Shutdown", state="Failed", error="task: non-zero exit (137)", container="")
            elif c["state"] not in ("running", "restarting"):
                code = c.get("exitCode") or 0
                task.update(desired="Shutdown", state="Failed" if code else "Complete",
                            error=f"task: non-zero exit ({code})" if code else "")
        wanted = _wanted(sw, svc)
        running = sorted((t for t in svc["tasks"] if t["desired"] == "Running"), key=lambda t: t["slot"])
        for task in running[wanted:]:
            _shutdown(state, task)
        taken = {t["slot"] for t in running[:wanted]}
        for slot in range(1, wanted + 1):
            if len(taken) >= wanted:
                break
            if slot in taken:
                continue
            last = next((t for t in reversed(svc["tasks"]) if t["slot"] == slot), None)
            policy = svc["restart"]
            if last and last["version"] == svc["version"] and (
                    (policy == "none" and last["state"] in ("Failed", "Complete"))
                    or (policy == "on-failure" and last["state"] == "Complete")):
                continue
            _start_task(state, sw, svc, slot)
            taken.add(slot)
        for slot in {t["slot"] for t in svc["tasks"]}:
            old = [t for t in svc["tasks"] if t["slot"] == slot and t["desired"] != "Running"]
            for task in old[:-HISTORY]:
                _drop(state, task)
                svc["tasks"].remove(task)


def _replicas(state: dict, sw: dict, svc: dict) -> str:
    live = sum(1 for t in svc["tasks"] if _live(state, t))
    if svc["mode"] == "global":
        return f"{live}/{1 if sw['availability'] == 'active' else 0}"
    return f"{live}/{svc['replicas']}"


def _ports(svc: dict) -> str:
    return ", ".join(f"*:{p['published']}->{p['target']}/{p['protocol']}" for p in svc["ports"])


def _progress(state: dict, sw: dict, o: cli.Out, svc: dict) -> None:
    live = sum(1 for t in svc["tasks"] if _live(state, t))
    wanted = 1 if svc["mode"] == "global" else svc["replicas"]
    o.p(f"overall progress: {live} out of {wanted} tasks")
    for slot in range(1, wanted + 1):
        task = next((t for t in reversed(svc["tasks"]) if t["slot"] == slot), None)
        if task is None:
            o.p(f"{slot}/{wanted}: no suitable node (scheduling constraints not satisfied on 1 node)")
        elif _live(state, task):
            o.p(f"{slot}/{wanted}: running   [==================================================>]")
        else:
            o.p(f"{slot}/{wanted}: {task['error'] or task['state'].lower()}")
    if live == wanted:
        o.p("verify: Service converged")
    else:
        o.err("service update paused: the tasks do not reach the running state (see docker service ps)", 1)


# ── swarm and node ──────────────────────────────────────────────────────────

def cmd_swarm(state: dict, args: list[str]) -> cli.Out:
    if not args or args[0] in ("--help", "-h"):
        return _out("Usage:  docker swarm COMMAND\n\nCommands:\n  init, join, join-token, leave")
    sub, rest = args[0], args[1:]
    sw = swarm(state)
    in_swarm = 'Error response from daemon: This node is already part of a swarm. Use "docker swarm leave" to leave this swarm and join another one.'
    if sub == "init":
        opts, pos, err = _parse("swarm init", rest, value="--advertise-addr --listen-addr")
        if err or pos:
            return _err(err or '"docker swarm init" accepts no arguments.')
        if sw:
            return _err(in_swarm)
        addr = str(_one(opts, "--advertise-addr", ADDRESS)).split(":")[0]
        state_sw = rtm.rt(state)["swarm"] = {"seq": 0, "addr": addr, "availability": "active", "labels": {}, "services": {}}
        state_sw["node_id"] = _id(state, "node")
        state_sw["tokens"] = {role: f"SWMTKN-1-{(rtm._h('token', role) * 4)[:50]}-{(rtm._h('mgr', role) * 3)[:25]}"
                              for role in ("worker", "manager")}
        _overlay(state, "ingress")
        _overlay(state, "docker_gwbridge", "bridge")
        return _out(f"Swarm initialized: current node ({state_sw['node_id']}) is now a manager.\n\n"
                    "To add a worker to this swarm, run the following command:\n\n"
                    f"    docker swarm join --token {state_sw['tokens']['worker']} {addr}:2377\n\n"
                    "To add a manager to this swarm, run 'docker swarm join-token manager' and follow the instructions.")
    if sub == "join":
        opts, pos, err = _parse("swarm join", rest, value="--token --advertise-addr --listen-addr --availability")
        if err or len(pos) != 1:
            return _err(err or '"docker swarm join" requires exactly 1 argument.')
        if sw:
            return _err(in_swarm)
        if not str(_one(opts, "--token", "")).startswith("SWMTKN-1-"):
            return _err("Error response from daemon: invalid join token")
        target = pos[0] if ":" in pos[0] else pos[0] + ":2377"
        return _err("Error response from daemon: rpc error: code = Unavailable desc = connection error: desc = \"transport: Error while "
                    f'dialing: dial tcp {target}: connect: connection refused"\n(this lab has one Docker host: there is no other manager to join)')
    if not sw:
        return _err("Error response from daemon: This node is not part of a swarm" if sub == "leave" else NOT_MANAGER)
    if sub == "join-token":
        opts, pos, err = _parse("swarm join-token", rest, boolean="--quiet", alias={"-q": "--quiet"})
        if err or pos not in (["worker"], ["manager"]):
            return _err(err or '"docker swarm join-token" requires exactly 1 argument: worker or manager.')
        token = sw["tokens"][pos[0]]
        if "--quiet" in opts:
            return _out(token)
        return _out(f"To add a {pos[0]} to this swarm, run the following command:\n\n    docker swarm join --token {token} {sw['addr']}:2377\n")
    if sub == "leave":
        opts, pos, err = _parse("swarm leave", rest, boolean="--force", alias={"-f": "--force"})
        if err or pos:
            return _err(err or '"docker swarm leave" accepts no arguments.')
        if "--force" not in opts:
            return _err("Error response from daemon: You are attempting to leave the swarm on a node that is participating as a manager. "
                        "Removing the last manager erases all current state of the swarm. Use `--force` to ignore this message.")
        for name in list(sw["services"]):
            _remove_service(state, sw, name)
        rtm.rt(state).pop("swarm")
        state["networks"] = [n for n in state.get("networks", []) if n.get("driver") != "overlay" and n["name"] != "docker_gwbridge"]
        return _out("Node left the swarm.")
    return _err(f"docker swarm {sub}: not available in this lab environment (init, join, join-token and leave are)")


def cmd_node(state: dict, args: list[str]) -> cli.Out:
    sw = swarm(state)
    if not args or args[0] in ("--help", "-h"):
        return _out("Usage:  docker node COMMAND\n\nCommands:\n  demote, inspect, ls, ps, rm, update")
    if not sw:
        return _err(NOT_MANAGER)
    sub, rest = args[0], args[1:]
    mine = ("self", NODE, sw["node_id"])

    def missing(name: str) -> cli.Out:
        return _err(f"Error: No such node: {name}")

    if sub in ("ls", "list"):
        opts, pos, err = _parse("node ls", rest, boolean="--quiet", alias={"-q": "--quiet"})
        if err or pos:
            return _err(err or '"docker node ls" accepts no arguments.')
        if "--quiet" in opts:
            return _out(sw["node_id"])
        return _out(cli.table([[f"{sw['node_id']} *", NODE, "Ready", sw["availability"].title(), "Leader", "24.0.7"]],
                              ["ID", "HOSTNAME", "STATUS", "AVAILABILITY", "MANAGER STATUS", "ENGINE VERSION"]))
    if sub == "ps":
        if rest and rest[0] not in mine:
            return missing(rest[0])
        return _task_table(state, sw, [(s, t) for s in sw["services"].values() for t in s["tasks"]])
    if sub == "inspect":
        opts, pos, err = _parse("node inspect", rest, boolean="--pretty")
        if err or not pos:
            return _err(err or '"docker node inspect" requires at least 1 argument.')
        if pos[0] not in mine:
            return missing(pos[0])
        if "--pretty" in opts:
            labels = "".join(f"\n - {k}={v}" for k, v in sw["labels"].items())
            return _out(f"ID:\t\t\t{sw['node_id']}\nHostname:\t\t{NODE}\n" + (f"Labels:{labels}\n" if labels else "")
                        + f"Status:\n State:\t\t\tReady\n Availability:\t\t{sw['availability'].title()}\nManager Status:\n Address:\t\t{sw['addr']}:2377\n Leader:\tYes")
        return _out(json.dumps([{"ID": sw["node_id"], "Spec": {"Labels": sw["labels"], "Role": "manager", "Availability": sw["availability"]},
                                 "Description": {"Hostname": NODE}, "Status": {"State": "ready", "Addr": sw["addr"]},
                                 "ManagerStatus": {"Leader": True, "Reachability": "reachable"}}], indent=4))
    if sub == "update":
        opts, pos, err = _parse("node update", rest, value="--availability --label-add --label-rm --role")
        if err or len(pos) != 1:
            return _err(err or '"docker node update" requires exactly 1 argument.')
        if pos[0] not in mine:
            return missing(pos[0])
        availability = _one(opts, "--availability")
        if availability and availability not in ("active", "pause", "drain"):
            return _err(f'invalid argument "{availability}" for "--availability" flag: invalid availability "{availability}"')
        if _one(opts, "--role") == "worker":
            return _err("Error response from daemon: rpc error: code = FailedPrecondition desc = attempting to demote the last manager of the swarm")
        if availability:
            sw["availability"] = availability
        for label in opts.get("--label-add", []):
            key, _, value = label.partition("=")
            sw["labels"][key] = value
        for key in opts.get("--label-rm", []):
            if key not in sw["labels"]:
                return _err(f"key {key} doesn't exist in the node's labels")
            del sw["labels"][key]
        reconcile(state)
        return _out(pos[0])
    if sub == "demote":
        return _err("Error response from daemon: rpc error: code = FailedPrecondition desc = attempting to demote the last manager of the swarm")
    if sub in ("rm", "remove"):
        if not rest or rest[-1] not in mine:
            return missing(rest[-1] if rest else "")
        return _err(f"Error response from daemon: rpc error: code = FailedPrecondition desc = node {sw['node_id']} is a cluster manager "
                    "and is a member of the raft cluster. It must be demoted to worker before removal")
    return _err(f"docker: 'node {sub}' is not a docker command.\nSee 'docker node --help'")


# ── services ────────────────────────────────────────────────────────────────

def _find(sw: dict, name: str) -> dict | None:
    return sw["services"].get(name) or next((s for s in sw["services"].values() if len(name) >= 3 and s["id"].startswith(name)), None)


def _parse_port(spec: str) -> dict | None:
    if "=" in spec:
        fields = dict(p.partition("=")[::2] for p in spec.split(","))
        published, target, proto = fields.get("published"), fields.get("target"), fields.get("protocol", "tcp")
    else:
        body, _, proto = spec.partition("/")
        published, _, target = body.rpartition(":")
        proto = proto or "tcp"
    if not str(target or "").isdigit() or proto not in ("tcp", "udp", "sctp") or (published and not str(published).isdigit()):
        return None
    return {"published": int(published or 30000), "target": int(target), "protocol": proto}


def _network_error(state: dict, name: str) -> str:
    net = rtm.find_network(state, name)
    if net is None:
        return f"Error response from daemon: network {name} not found"
    if net["driver"] != "overlay":
        return (f"Error response from daemon: The network {name} cannot be used with services. Only networks scoped to the swarm "
                "can be used, such as those created with the overlay driver.")
    return ""


def _port_conflict(state: dict, sw: dict, name: str, ports: list) -> str:
    for port in ports:
        for other in sw["services"].values():
            if other["name"] != name and any(p["published"] == port["published"] and p["protocol"] == port["protocol"] for p in other["ports"]):
                return (f"Error response from daemon: rpc error: code = InvalidArgument desc = port '{port['published']}' is already in use "
                        f"by service '{other['name']}' ({other['id']}) as an ingress port")
    return ""


def _create(state: dict, sw: dict, spec: dict) -> tuple[dict | None, list[str]]:
    notes = []
    if cli.ensure_image(state, spec["image"], cli.Out()) is None:
        notes.append(f"image {spec['image']} could not be accessed on a registry to record\nits digest. Each node will access "
                     f"{spec['image']} independently,\npossibly leading to different nodes running different\nversions of the image.")
    svc = {"id": _id(state, "service", spec["name"]), "version": 1, "tasks": [], **spec}
    sw["services"][spec["name"]] = svc
    reconcile(state)
    return svc, notes


def _remove_service(state: dict, sw: dict, name: str) -> None:
    for task in sw["services"].pop(name)["tasks"]:
        _drop(state, task)


def _redeploy(state: dict, svc: dict) -> None:
    svc["version"] += 1
    for task in svc["tasks"]:
        if task["desired"] == "Running":
            _shutdown(state, task)
    reconcile(state)


_CREATE_VALUES = "--name --replicas --publish --env --network --mode --restart-condition"


def _service_create(state: dict, sw: dict, args: list[str]) -> cli.Out:
    opts, pos, err = _parse("service create", args, value=_CREATE_VALUES, boolean="--detach --quiet",
                            alias={"-p": "--publish", "-e": "--env", "-d": "--detach", "-q": "--quiet"}, stop=True)
    if err:
        return cli.Out().err(err, 125)
    if "--help" in opts:
        return _out("Usage:  docker service create [OPTIONS] IMAGE [COMMAND] [ARG...]\n\nOptions modelled in this lab:\n  "
                    + " ".join(_CREATE_VALUES.split()) + " --detach --quiet")
    if not pos:
        return _err('"docker service create" requires at least 1 argument.\nSee \'docker service create --help\'.')
    name = _one(opts, "--name") or f"service_{rtm._h('svc', len(sw['services']), pos[0])[:8]}"
    if name in sw["services"]:
        return _err("Error response from daemon: rpc error: code = AlreadyExists desc = name conflicts with an existing object")
    mode = _one(opts, "--mode", "replicated")
    if mode not in ("replicated", "global"):
        return _err(f"Unknown mode: {mode}, only replicated and global supported")
    if mode == "global" and "--replicas" in opts:
        return _err("replicas can only be used with replicated or replicated-job mode")
    replicas = str(_one(opts, "--replicas", "1"))
    if not replicas.isdigit():
        return _err(f'invalid argument "{replicas}" for "--replicas" flag: strconv.ParseUint: parsing "{replicas}": invalid syntax')
    restart = _one(opts, "--restart-condition", "any")
    if restart not in ("none", "on-failure", "any"):
        return _err(f"invalid restart condition: {restart}")
    ports = [_parse_port(p) for p in opts.get("--publish", [])]
    if None in ports:
        return _err(f'invalid argument "{opts["--publish"][ports.index(None)]}" for "-p, --publish" flag: invalid containerPort')
    for net in opts.get("--network", []):
        if problem := _network_error(state, net):
            return _err(problem)
    if problem := _port_conflict(state, sw, name, ports):
        return _err(problem)
    svc, notes = _create(state, sw, {"name": name, "image": pos[0], "command": pos[1:], "replicas": int(replicas), "mode": mode,
                                      "ports": ports, "env": opts.get("--env", []), "networks": opts.get("--network", []),
                                      "restart": restart, "stack": "", "alias": ""})
    o = cli.Out()
    for note in notes:
        o.p(note)
    o.p(svc["id"])
    if "--detach" not in opts and "--quiet" not in opts:
        _progress(state, sw, o, svc)
    return o


def _task_table(state: dict, sw: dict, rows: list) -> cli.Out:
    table = []
    for svc, task in sorted(rows, key=lambda r: (r[0]["name"], r[1]["slot"], not r[1]["desired"] == "Running")):
        c = _container(state, task)
        current = "Running" if _live(state, task) else task["state"]
        table.append([task["id"][:12], f"{svc['name']}.{task['slot']}", task["image"], NODE, task["desired"],
                      f"{current} {rtm.human_ago(max(0, rtm.rt(state).get('clock', 0) - ((c or {}).get('rtst') or {}).get('started_at', 0)))}",
                      f'"{task["error"]}"' if task["error"] else "", ""])
    return _out(cli.table(table, ["ID", "NAME", "IMAGE", "NODE", "DESIRED STATE", "CURRENT STATE", "ERROR", "PORTS"]))


def _service_rows(state: dict, sw: dict, services: list, stack: bool = False) -> cli.Out:
    rows = [[s["id"][:12], s["name"], s["mode"], _replicas(state, sw, s), s["image"] if ":" in s["image"] else s["image"] + ":latest", _ports(s)]
            for s in sorted(services, key=lambda s: s["name"])]
    return _out(cli.table(rows, ["ID", "NAME", "MODE", "REPLICAS", "IMAGE", "PORTS"]))


def _inspect(state: dict, sw: dict, svc: dict) -> dict:
    mode = {"Global": {}} if svc["mode"] == "global" else {"Replicated": {"Replicas": svc["replicas"]}}
    return {"ID": svc["id"], "Version": {"Index": svc["version"]},
            "Spec": {"Name": svc["name"], "Mode": mode,
                     "Labels": {"com.docker.stack.namespace": svc["stack"]} if svc["stack"] else {},
                     "TaskTemplate": {"ContainerSpec": {"Image": svc["image"], "Env": svc["env"], "Args": svc["command"]},
                                      "RestartPolicy": {"Condition": svc["restart"]}},
                     "Networks": [{"Target": n} for n in svc["networks"]],
                     "EndpointSpec": {"Ports": [{"Protocol": p["protocol"], "TargetPort": p["target"], "PublishedPort": p["published"],
                                                 "PublishMode": "ingress"} for p in svc["ports"]]}}}


def cmd_service(state: dict, args: list[str]) -> cli.Out:
    if not args or args[0] in ("--help", "-h"):
        return _out("Usage:  docker service COMMAND\n\nCommands:\n  create, inspect, logs, ls, ps, rm, scale, update")
    sw = swarm(state)
    if not sw:
        return _err(NOT_MANAGER)
    sub, rest = args[0], args[1:]
    if sub == "create":
        return _service_create(state, sw, rest)
    if sub in ("ls", "list"):
        opts, pos, err = _parse("service ls", rest, boolean="--quiet", alias={"-q": "--quiet"})
        if err or pos:
            return _err(err or '"docker service ls" accepts no arguments.')
        if "--quiet" in opts:
            return _out("\n".join(s["id"][:12] for s in sw["services"].values()))
        return _service_rows(state, sw, list(sw["services"].values()))
    if sub == "scale":
        if not rest:
            return _err('"docker service scale" requires at least 1 argument.')
        o = cli.Out()
        for item in rest:
            name, _, count = item.partition("=")
            if not count.isdigit():
                return _err(f"Invalid scale specifier '{item}'.\nSee 'docker service scale --help'.")
            svc = _find(sw, name)
            if svc is None:
                o.err(f"{name}: Error response from daemon: service {name} not found", 1)
                continue
            if svc["mode"] != "replicated":
                o.err(f"{name}: scale can only be used with replicated or replicated-job mode", 1)
                continue
            svc["replicas"] = int(count)
            reconcile(state)
            o.p(f"{svc['name']} scaled to {count}")
            _progress(state, sw, o, svc)
        return o
    if sub == "update":
        opts, pos, err = _parse("service update", rest, value="--replicas --image --env-add --env-rm --publish-add --publish-rm --network-add --network-rm",
                                boolean="--force --detach --quiet", alias={"-d": "--detach", "-q": "--quiet"})
        if err or len(pos) != 1:
            return cli.Out().err(err or '"docker service update" requires exactly 1 argument.', 125 if err else 1)
        svc = _find(sw, pos[0])
        if svc is None:
            return _err(f"Error response from daemon: service {pos[0]} not found")
        added = [_parse_port(p) for p in opts.get("--publish-add", [])]
        if None in added:
            return _err('invalid argument for "--publish-add" flag: invalid containerPort')
        for net in opts.get("--network-add", []):
            if problem := _network_error(state, net):
                return _err(problem)
        if problem := _port_conflict(state, sw, svc["name"], added):
            return _err(problem)
        replicas = _one(opts, "--replicas")
        if replicas is not None:
            if not str(replicas).isdigit() or svc["mode"] != "replicated":
                return _err("replicas can only be used with replicated or replicated-job mode")
            svc["replicas"] = int(replicas)
        removed = {e.split("=")[0] for e in opts.get("--env-rm", []) + opts.get("--env-add", [])}
        env = [e for e in svc["env"] if e.split("=")[0] not in removed] + opts.get("--env-add", [])
        ports = [p for p in svc["ports"] if str(p["target"]) not in opts.get("--publish-rm", [])] + added
        networks = [n for n in svc["networks"] if n not in opts.get("--network-rm", [])] + opts.get("--network-add", [])
        image = _one(opts, "--image", svc["image"])
        changed = (env, ports, networks, image) != (svc["env"], svc["ports"], svc["networks"], svc["image"]) or "--force" in opts
        svc.update(env=env, ports=ports, networks=networks, image=image)
        if changed:
            cli.ensure_image(state, image, cli.Out())
            _redeploy(state, svc)
        else:
            reconcile(state)
        o = _out(pos[0])
        if "--detach" not in opts and "--quiet" not in opts:
            _progress(state, sw, o, svc)
        return o
    opts, pos, err = _parse(f"service {sub}", rest, boolean="--pretty --quiet --no-trunc --follow --timestamps --no-task-ids",
                            alias={"-q": "--quiet", "-f": "--follow", "-t": "--timestamps"})
    if sub not in ("ps", "rm", "remove", "inspect", "logs"):
        return _err(f"docker: 'service {sub}' is not available in this lab environment.\nSee 'docker service --help'")
    if err or not pos:
        return _err(err or f'"docker service {sub}" requires at least 1 argument.')
    o = cli.Out()
    rows: list = []
    for name in pos:
        svc = _find(sw, name)
        if svc is None:
            o.err(f"no such service: {name}" if sub == "ps" else f"Error: no such service: {name}", 1)
            continue
        if sub in ("rm", "remove"):
            _remove_service(state, sw, svc["name"])
            o.p(name)
        else:
            rows.append(svc)
    if not rows:
        return o
    if sub == "ps":
        return _task_table(state, sw, [(s, t) for s in rows for t in s["tasks"]])
    if sub == "inspect":
        if "--pretty" in opts:
            for s in rows:
                o.p(f"ID:\t\t{s['id']}\nName:\t\t{s['name']}\nService Mode:\t{s['mode'].title()}"
                    + (f"\n Replicas:\t{s['replicas']}" if s["mode"] == "replicated" else "")
                    + f"\nContainerSpec:\n Image:\t\t{s['image']}" + (f"\nPorts:\n PublishedPort = {s['ports'][0]['published']}\n  TargetPort = {s['ports'][0]['target']}" if s["ports"] else ""))
        else:
            o.p(json.dumps([_inspect(state, sw, s) for s in rows], indent=4))
        return o
    if "--follow" in opts:
        o.p("(lab terminal: --follow is not interactive; showing the log so far)")
    for s in rows:
        for task in s["tasks"]:
            c = _container(state, task)
            if c is not None:
                for line in rtm.log_lines(state, c):
                    o.p(f"{s['name']}.{task['slot']}.{task['id'][:12]}@{NODE}    | {line}")
    return o


# ── stacks ──────────────────────────────────────────────────────────────────

_IGNORED = ("build", "container_name", "depends_on", "restart", "links", "cgroup_parent", "devices", "tmpfs", "security_opt", "network_mode")
_USED = {"image", "command", "environment", "ports", "networks", "deploy", "expose", "labels", *_IGNORED}


def _stack_specs(state: dict, o: cli.Out, stack: str, files: list[str]) -> list | None:
    from . import docker_compose
    doc = docker_compose.load(state, o, files)
    if doc is None:
        return None
    specs, ignored = [], set()
    for sname, svc in doc["services"].items():
        unknown = sorted(k for k in svc if k not in _USED and not str(k).startswith("x-"))
        if unknown:
            o.err(f"service {sname}: the \"{unknown[0]}\" option is not modelled for stacks in this lab", 1)
            return None
        ignored.update(k for k in svc if k in _IGNORED)
        if not svc.get("image"):
            o.err(f"Error response from daemon: rpc error: code = InvalidArgument desc = ContainerSpec: image reference must be provided (service {sname})", 1)
            return None
        deploy = svc.get("deploy") or {}
        env = svc.get("environment") or []
        if isinstance(env, dict):
            env = [f"{k}={'' if v is None else v}" for k, v in env.items()]
        ports = []
        for port in svc.get("ports") or []:
            parsed = _parse_port(f"published={port.get('published', '')},target={port.get('target')},protocol={port.get('protocol', 'tcp')}"
                                 if isinstance(port, dict) else str(port))
            if parsed is None:
                o.err(f"service {sname}: invalid port specification: {port}", 1)
                return None
            ports.append(parsed)
        command = svc.get("command") or []
        nets = svc.get("networks") or ["default"]
        declared = doc.get("networks") or {}
        networks = []
        for net in list(nets):
            spec = declared.get(net) or {}
            if net != "default" and net not in declared:
                o.err(f"service {sname}: undefined network {net}", 1)
                return None
            external = spec.get("external")
            networks.append(spec.get("name") or (net if external else f"{stack}_{net}"))
        restart = (deploy.get("restart_policy") or {}).get("condition", "any")
        specs.append({"name": f"{stack}_{sname}", "image": str(svc["image"]), "stack": stack, "alias": sname,
                      "command": shlex.split(command) if isinstance(command, str) else [str(x) for x in command],
                      "replicas": int(deploy.get("replicas", 1)), "mode": deploy.get("mode", "replicated"),
                      "ports": ports, "env": [str(e) for e in env], "networks": networks, "restart": restart,
                      "_external": {n for n in networks if not n.startswith(f"{stack}_")}})
    if ignored:
        o.p(f"Ignoring unsupported options: {', '.join(sorted(ignored))}\n")
    return specs


def cmd_stack(state: dict, args: list[str]) -> cli.Out:
    if not args or args[0] in ("--help", "-h"):
        return _out("Usage:  docker stack COMMAND\n\nCommands:\n  deploy, ls, ps, rm, services")
    sw = swarm(state)
    sub, rest = args[0], args[1:]
    if not sw:
        return _err(NOT_MANAGER)
    stacks: dict[str, list] = {}
    for svc in sw["services"].values():
        if svc["stack"]:
            stacks.setdefault(svc["stack"], []).append(svc)
    if sub in ("ls", "list"):
        return _out(cli.table([[n, str(len(s))] for n, s in sorted(stacks.items())], ["NAME", "SERVICES"]))
    if sub in ("deploy", "up"):
        opts, pos, err = _parse("stack deploy", rest, value="--compose-file", boolean="--prune --detach --with-registry-auth",
                                alias={"-c": "--compose-file", "-d": "--detach"})
        if err:
            return cli.Out().err(err, 125)
        if len(pos) != 1:
            return _err('"docker stack deploy" requires exactly 1 argument.')
        if "--compose-file" not in opts:
            return _err("Please specify a Compose file (with --compose-file).")
        o = cli.Out()
        specs = _stack_specs(state, o, pos[0], opts["--compose-file"])
        if specs is None:
            return o
        for spec in specs:
            external = spec.pop("_external")
            for net in spec["networks"]:
                if rtm.find_network(state, net) is None:
                    if net in external:
                        return _err(f'network "{net}" is declared as external, but could not be found. You need to create a swarm-scoped network before the stack is deployed')
                    _overlay(state, net)
                    o.p(f"Creating network {net}")
                elif problem := _network_error(state, net):
                    return _err(problem)
        for spec in specs:
            if problem := _port_conflict(state, sw, spec["name"], spec["ports"]):
                return _err(problem)
            svc = sw["services"].get(spec["name"])
            if svc is None:
                o.p(f"Creating service {spec['name']}")
                _create(state, sw, spec)
                continue
            o.p(f"Updating service {spec['name']} (id: {svc['id']})")
            changed = any(svc[k] != spec[k] for k in ("image", "command", "env", "ports", "networks", "restart"))
            svc.update(spec)
            if changed:
                cli.ensure_image(state, svc["image"], cli.Out())
                _redeploy(state, svc)
            else:
                reconcile(state)
        if "--prune" in opts:
            names = {s["name"] for s in specs}
            for svc in stacks.get(pos[0], []):
                if svc["name"] not in names:
                    o.p(f"Removing service {svc['name']}")
                    _remove_service(state, sw, svc["name"])
        return o
    names = [a for a in rest if not a.startswith("-")]
    if not names:
        return _err(f'"docker stack {sub}" requires at least 1 argument.')
    if sub == "services":
        if names[0] not in stacks:
            return _err(f"Nothing found in stack: {names[0]}")
        return _service_rows(state, sw, stacks[names[0]], True)
    if sub == "ps":
        if names[0] not in stacks:
            return _err(f"nothing found in stack: {names[0]}")
        return _task_table(state, sw, [(s, t) for s in stacks[names[0]] for t in s["tasks"]])
    if sub in ("rm", "remove", "down"):
        o = cli.Out()
        for name in names:
            found = stacks.get(name, [])
            if not found:
                o.err(f"Nothing found in stack: {name}", 1)
                continue
            for svc in sorted(found, key=lambda s: s["name"]):
                o.p(f"Removing service {svc['name']}")
                _remove_service(state, sw, svc["name"])
            for net in [n for n in list(state.get("networks", [])) if n["name"].startswith(f"{name}_")]:
                o.p(f"Removing network {net['name']}")
                state["networks"].remove(net)
        return o
    return _err(f"docker: 'stack {sub}' is not available in this lab environment.\nSee 'docker stack --help'")


COMMANDS = {"swarm": cmd_swarm, "node": cmd_node, "service": cmd_service, "stack": cmd_stack}
