"""OpenShift behaviour for the learner's own "openshift" cluster profile (`state["openshift"]`): the `oc` client's
project commands, Routes and SecurityContextConstraints. Every other `oc` verb is the kubectl one, as in real `oc`.

Simulated, and said so: there is no router, so a Route is admitted and listed but its host name cannot be reached from
the lab; SCC admission checks the fields below (user id, privileged, host namespaces, hostPath, added capabilities),
not SELinux or seccomp; builds, image streams, `oc new-app`, templates and OperatorHub are not modelled.
"""
from __future__ import annotations

from . import k8s_model as M
from .k8s_model import K8sError

SERVER = "https://10.0.0.10:6443"
DOMAIN = "apps.ocp.lab.example.com"
UID_RANGE = (1000650000, 1000659999)
KINDS = {
    "Route": ("routes", "route.openshift.io/v1", True, ()),
    "SecurityContextConstraints": ("securitycontextconstraints", "security.openshift.io/v1", False, ("scc",)),
}
SCCS = {  # name: (privileged, runAsUser strategy, priority)
    "anyuid": (False, "RunAsAny", "10"), "nonroot-v2": (False, "MustRunAsNonRoot", "<no value>"),
    "privileged": (True, "RunAsAny", "<no value>"), "restricted-v2": (False, "MustRunAsRange", "<no value>"),
}
_OC_ONLY = ("new-app", "new-build", "start-build", "login", "logout", "status", "process", "rsync", "rsh", "debug",
            "import-image", "tag", "registry", "observe", "extract")


def enabled(state: dict) -> bool:
    return bool(state.get("openshift"))


def install(state: dict) -> None:
    """Turn a new cluster into the OpenShift profile."""
    state["openshift"] = True
    M.scoped(_built_ins)(state)


def _built_ins(state: dict) -> None:
    for name, (privileged, strategy, priority) in SCCS.items():
        M.objs(state, "SecurityContextConstraints")[M.key("SecurityContextConstraints", "", name)] = {
            "apiVersion": "security.openshift.io/v1", "kind": "SecurityContextConstraints",
            "metadata": {"name": name, "uid": f"scc-{name}", "_t": 0, "creationTimestamp": "2026-10-20T08:00:00Z"},
            "allowPrivilegedContainer": privileged, "runAsUser": {"type": strategy}, "_priority": priority}
    nginx = state["registry"]["docker.io"]["repos"]
    for repo, entry in nginx.items():
        if repo.rsplit("/", 1)[-1] == "nginx":  # the official image writes to root-owned directories at start
            entry["def"]["needs_root"] = True


def root_error(state: dict, pod: dict, defn: dict) -> list[str]:
    """Log lines of an image that needs root when the pod runs as an arbitrary user id."""
    scc = (pod["metadata"].get("annotations") or {}).get("openshift.io/scc")
    if not (defn.get("needs_root") and scc in ("restricted-v2", "nonroot-v2")):
        return []
    return ['nginx: [warn] the "user" directive makes sense only if the master process runs with super-user privileges, ignored',
            'nginx: [emerg] mkdir() "/var/cache/nginx/client_temp" failed (13: Permission denied)']


# --------------------------------------------------------------------------- SCC admission

def _violations(scc: str, pod: dict) -> list[str]:
    if scc == "privileged":
        return []
    spec = pod.get("spec") or {}
    out = [f".spec.securityContext.{f}: Invalid value: true: {f[0].upper() + f[1:]} is not allowed to be used"
           for f in ("hostNetwork", "hostPID", "hostIPC") if spec.get(f)]
    out += [".volumes[0]: Invalid value: \"hostPath\": hostPath volumes are not allowed to be used"
            for v in spec.get("volumes") or [] if "hostPath" in v][:1]
    pod_uid = (spec.get("securityContext") or {}).get("runAsUser")
    for i, c in enumerate((spec.get("initContainers") or []) + (spec.get("containers") or [])):
        sc = c.get("securityContext") or {}
        uid = sc.get("runAsUser", pod_uid)
        if sc.get("privileged"):
            out.append(f".containers[{i}].privileged: Invalid value: true: Privileged containers are not allowed")
        if sc.get("allowPrivilegeEscalation") and scc == "restricted-v2":
            out.append(f".containers[{i}].allowPrivilegeEscalation: Invalid value: true: Allowing privilege escalation for containers is not allowed")
        for cap in (sc.get("capabilities") or {}).get("add") or []:
            if cap != "NET_BIND_SERVICE":
                out.append(f'.containers[{i}].capabilities.add: Invalid value: "{cap}": capability may not be added')
        if uid is None:
            continue
        if scc == "restricted-v2" and not UID_RANGE[0] <= int(uid) <= UID_RANGE[1]:
            out.append(f".containers[{i}].runAsUser: Invalid value: {uid}: must be in the ranges: [{UID_RANGE[0]}, {UID_RANGE[1]}]")
        if scc == "nonroot-v2" and int(uid) == 0:
            out.append(f".containers[{i}].runAsUser: Invalid value: 0: running with the root UID is forbidden")
    return out


def admit(state: dict, ns: str, pod: dict) -> str | None:
    """The first SCC the pod's service account may use that accepts the pod, highest priority first."""
    if not enabled(state) or ns.startswith(("kube-", "openshift-")):
        return None
    who = f"{ns}/{pod['spec'].get('serviceAccountName') or 'default'}"
    granted = [name for name, subjects in (state.get("scc_grants") or {}).items() if who in subjects]
    refused = []
    for scc in sorted(set(granted) | {"restricted-v2"}, key=lambda n: (n != "anyuid", n == "privileged", n != "restricted-v2", n)):
        found = _violations(scc, pod)
        if not found:
            pod["metadata"].setdefault("annotations", {})["openshift.io/scc"] = scc
            return None
        refused += [f"provider {scc}: {line}" for line in found]
    return (f'pods "{M.name_of(pod)}" is forbidden: unable to validate against any security context constraint: ['
            + ", ".join(refused) + "]")


# --------------------------------------------------------------------------- objects

def route(state: dict, name: str, ns: str, service: str, host: str = "", path: str = "", port: str = "",
          termination: str = "") -> dict:
    spec: dict = {"host": host or f"{name}-{ns}.{DOMAIN}", "to": {"kind": "Service", "name": service, "weight": 100},
                  "wildcardPolicy": "None"}
    if path:
        spec["path"] = path
    if port:
        spec["port"] = {"targetPort": port}
    if termination:
        spec["tls"] = {"termination": termination}
    return {"apiVersion": "route.openshift.io/v1", "kind": "Route", "metadata": {"name": name, "namespace": ns}, "spec": spec}


def validate(o: dict, inv) -> None:
    if o["kind"] == "SecurityContextConstraints":
        raise K8sError("error: creating or changing SecurityContextConstraints is not modelled by this simulator; grant one of "
                       "the built-in ones with `oc adm policy add-scc-to-user`")
    spec = o.get("spec") or {}
    if not (spec.get("to") or {}).get("name"):
        raise inv("spec.to.name", "Required value")
    term = (spec.get("tls") or {}).get("termination")
    if term is not None and term not in ("edge", "passthrough", "reencrypt"):
        raise inv("spec.tls.termination", f'Unsupported value: "{term}": supported values: "edge", "passthrough", "reencrypt"')
    spec.setdefault("host", f"{M.name_of(o)}-{M.ns_of(o)}.{DOMAIN}")
    o["status"] = {"ingress": [{"host": spec["host"], "routerName": "default",
                                "conditions": [{"type": "Admitted", "status": "True"}]}]}


def columns(kind: str, items: list[dict]) -> tuple[list[str], list[list[str]]]:
    if kind == "Route":
        return (["NAME", "HOST/PORT", "PATH", "SERVICES", "PORT", "TERMINATION", "WILDCARD"],
                [[M.name_of(o), o["spec"].get("host", ""), o["spec"].get("path", ""), o["spec"]["to"]["name"],
                  str((o["spec"].get("port") or {}).get("targetPort", "")), (o["spec"].get("tls") or {}).get("termination", ""),
                  o["spec"].get("wildcardPolicy", "None")] for o in items])
    return (["NAME", "PRIV", "RUNASUSER", "PRIORITY"],
            [[M.name_of(o), str(o["allowPrivilegedContainer"]).lower(), o["runAsUser"]["type"], o.get("_priority", "")] for o in items])


# --------------------------------------------------------------------------- oc

def _flags(args: list[str], allowed: tuple[str, ...]) -> tuple[list[str], dict[str, str]]:
    pos, flags, rest = [], {}, list(args)
    while rest:
        word = rest.pop(0)
        if not word.startswith("-"):
            pos.append(word)
            continue
        name, eq, value = word.partition("=")
        if name not in allowed:
            raise K8sError(f"error: unknown or unmodelled flag: {name}")
        if not eq:
            if not rest:
                raise K8sError(f"error: flag needs an argument: {name}")
            value = rest.pop(0)
        flags[{"--namespace": "-n", "--serviceaccount": "-z"}.get(name, name)] = value
    return pos, flags


def _current(state: dict) -> str:
    return (state.get("context") or {}).get("namespace") or "default"


def _switch(state: dict, name: str) -> None:
    state.setdefault("context", {})["namespace"] = name


def _projects(ctx) -> None:
    from . import k8s_describe as D
    ctx.out.say(D.table(["NAME", "DISPLAY NAME", "STATUS"],
                        [[M.name_of(n), "", "Terminating" if n["metadata"].get("deletionTimestamp") else "Active"]
                         for n in M.listing(ctx.state, "Namespace")]))


def run(ctx, tokens: list[str]) -> None:
    from . import k8s_api as A
    from . import k8s_kubectl as K
    state, args = ctx.state, tokens[1:]
    cmd = args[0] if args else ""
    try:
        if cmd == "whoami" and len(args) == 1:
            ctx.out.say("kube:admin")
        elif cmd == "new-project":
            pos, _ = _flags(args[1:], ())
            if len(pos) != 1:
                raise K8sError("error: must have exactly one argument")
            name = pos[0]
            if name.startswith(("openshift-", "kube-")):
                raise K8sError(f'Error from server (Forbidden): project.project.openshift.io "{name}" is forbidden: cannot request '
                               "a project starting with 'openshift-' or 'kube-'")
            if M.get(state, "Namespace", "", name) is not None:
                raise K8sError(f'Error from server (AlreadyExists): project.project.openshift.io "{name}" already exists')
            A.create(state, {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name}}, "default")
            from . import k8s_world
            k8s_world.ensure_namespace(state, name)
            _switch(state, name)
            ctx.out.say(f'Now using project "{name}" on server "{SERVER}".')
        elif cmd == "project":
            pos, _ = _flags(args[1:], ())
            if not pos:
                ctx.out.say(f'Using project "{_current(state)}" on server "{SERVER}".')
            elif M.get(state, "Namespace", "", pos[0]) is None:
                raise K8sError(f'error: A project named "{pos[0]}" does not exist on "{SERVER}".')
            else:
                _switch(state, pos[0])
                ctx.out.say(f'Now using project "{pos[0]}" on server "{SERVER}".')
        elif cmd == "projects" or (cmd == "get" and args[1:] in (["projects"], ["project"])):
            _projects(ctx)
        elif cmd == "delete" and len(args) == 3 and args[1] == "project":
            A.delete(state, "Namespace", "", args[2])
            ctx.out.say(f'project.project.openshift.io "{args[2]}" deleted')
        elif cmd == "expose" and len(args) > 1 and args[1].split("/")[0] in ("svc", "service", "services"):
            pos, f = _flags(args[1:], ("-n", "--namespace", "--hostname", "--name", "--port", "--path"))
            service = pos[0].split("/", 1)[1] if "/" in pos[0] else (pos[1] if len(pos) > 1 else "")
            ns = f.get("-n") or _current(state)
            found = M.get(state, "Service", ns, service)
            if found is None:
                raise K8sError(f'Error from server (NotFound): services "{service}" not found')
            ports = found["spec"].get("ports") or [{}]
            port = f.get("--port") or ports[0].get("name") or str(ports[0].get("targetPort", ""))
            name = f.get("--name") or service
            A.create(state, route(state, name, ns, service, f.get("--hostname", ""), f.get("--path", ""), port), ns)
            ctx.out.say(f"route.route.openshift.io/{name} exposed")
        elif cmd == "create" and args[1:2] == ["route"]:
            if len(args) < 3 or args[2] not in ("edge", "passthrough"):
                raise K8sError("error: only `oc create route edge|passthrough [NAME] --service=SERVICE` is modelled")
            pos, f = _flags(args[3:], ("-n", "--namespace", "--service", "--hostname", "--port", "--path"))
            ns, service = f.get("-n") or _current(state), f.get("--service", "")
            if not service or M.get(state, "Service", ns, service) is None:
                raise K8sError("error: you must provide --service with the name of an existing service")
            name = pos[0] if pos else service
            A.create(state, route(state, name, ns, service, f.get("--hostname", ""), f.get("--path", ""), f.get("--port", ""), args[2]), ns)
            ctx.out.say(f"route.route.openshift.io/{name} created")
        elif cmd == "adm" and args[1:2] == ["policy"]:
            verb = args[2] if len(args) > 2 else ""
            if verb not in ("add-scc-to-user", "remove-scc-from-user"):
                raise K8sError("error: only `oc adm policy add-scc-to-user` and `remove-scc-from-user` are modelled")
            pos, f = _flags(args[3:], ("-n", "--namespace", "-z", "--serviceaccount"))
            if not pos or pos[0] not in SCCS:
                raise K8sError(f'Error from server (NotFound): securitycontextconstraints.security.openshift.io "{pos[0] if pos else ""}" not found')
            ns, sa = f.get("-n") or _current(state), f.get("-z", "")
            if not sa and len(pos) == 2 and pos[1].startswith("system:serviceaccount:"):
                ns, sa = pos[1].split(":")[2:4]
            if not sa:
                raise K8sError("error: only service accounts can be granted here: use -z <serviceaccount>")
            subjects = state.setdefault("scc_grants", {}).setdefault(pos[0], [])
            add = verb == "add-scc-to-user"
            if add and f"{ns}/{sa}" not in subjects:
                subjects.append(f"{ns}/{sa}")
            elif not add and f"{ns}/{sa}" in subjects:
                subjects.remove(f"{ns}/{sa}")
            ctx.out.say(f'clusterrole.rbac.authorization.k8s.io/system:openshift:scc:{pos[0]} {"added" if add else "removed"}: "{sa}"')
        elif cmd in _OC_ONLY or cmd == "adm" and args[1:2] != ["cordon"] and args[1:2] != ["drain"] and args[1:2] != ["uncordon"] and args[1:2] != ["taint"] and args[1:2] != ["top"]:
            raise K8sError(f"error: `oc {' '.join(args[:2])}` is not modelled in this simulator")
        else:
            K.run_kubectl(ctx, ["kubectl"] + (args[1:] if cmd == "adm" else args))
    except K8sError as exc:
        ctx.out.fail(str(exc), exc.code)
