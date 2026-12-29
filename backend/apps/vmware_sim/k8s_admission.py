"""Admission control.

Pod Security Admission: the `pod-security.kubernetes.io/enforce` namespace label checked at pod creation against the
baseline and restricted Pod Security Standards (kubernetes.io/docs/concepts/security/pod-security-standards/).
Only `enforce` is modelled (no warn or audit modes, no version pinning, no sysctl/AppArmor/SELinux checks).

ValidatingAdmissionPolicy evaluates a subset of CEL: field access, indexing, has(), size(), all/exists/filter/map,
startsWith/endsWith/contains/matches, comparisons, &&, ||, !, `in`, arithmetic and literals (no ternaries or variables).
Only the Deny action is enforced. A validating webhook is answered by the image behind its Service: when that Service has no
ready endpoint the call fails and the webhook's failurePolicy decides.
"""
from __future__ import annotations

import ast
import re

from . import k8s_model as M
from . import k8s_sched

ENFORCE = "pod-security.kubernetes.io/enforce"
_BASE_CAPS = {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "SETFCAP",
              "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
_RESTRICTED_VOLUMES = {"configMap", "csi", "downwardAPI", "emptyDir", "ephemeral", "persistentVolumeClaim", "projected", "secret"}


def violations(level: str, spec: dict) -> list[str]:
    if level not in ("baseline", "restricted"):
        return []
    out: list[str] = []
    containers = list(spec.get("initContainers") or []) + list(spec.get("containers") or [])
    psc = spec.get("securityContext") or {}
    sc = lambda c: c.get("securityContext") or {}  # noqa: E731

    def names(bad) -> str:
        return ", ".join(f'"{c.get("name", "")}"' for c in containers if bad(c))

    def check(bad, title: str, advice: str) -> None:
        who = names(bad)
        if who:
            out.append(f"{title} (container {who} {advice})")

    hosts = [f"{k}=true" for k in ("hostNetwork", "hostPID", "hostIPC") if spec.get(k)]
    if hosts:
        out.append(f"host namespaces ({', '.join(hosts)})")
    check(lambda c: sc(c).get("privileged"), "privileged", "must not set securityContext.privileged=true")
    check(lambda c: any(p.get("hostPort") for p in c.get("ports") or []), "hostPort", "uses hostPort")
    check(lambda c: set((sc(c).get("capabilities") or {}).get("add") or []) - (_BASE_CAPS if level == "baseline" else {"NET_BIND_SERVICE"}),
          "non-default capabilities", "must not add those capabilities")
    check(lambda c: (sc(c).get("seccompProfile") or psc.get("seccompProfile") or {}).get("type") == "Unconfined",
          "seccompProfile", "must not set securityContext.seccompProfile.type to Unconfined")
    volumes = spec.get("volumes") or []
    host_paths = [v.get("name", "") for v in volumes if "hostPath" in v]
    if host_paths:
        out.append("hostPath volumes (volume " + ", ".join(f'"{n}"' for n in host_paths) + ")")
    if level == "baseline":
        return out
    other = [v.get("name", "") for v in volumes if set(v) - {"name"} - _RESTRICTED_VOLUMES and "hostPath" not in v]
    if other:
        out.append("restricted volume types (volume " + ", ".join(f'"{n}"' for n in other) + ")")
    check(lambda c: sc(c).get("allowPrivilegeEscalation") is not False, "allowPrivilegeEscalation != false",
          "must set securityContext.allowPrivilegeEscalation=false")
    check(lambda c: "ALL" not in ((sc(c).get("capabilities") or {}).get("drop") or []), "unrestricted capabilities",
          'must set securityContext.capabilities.drop=["ALL"]')
    check(lambda c: sc(c).get("runAsNonRoot", psc.get("runAsNonRoot")) is not True, "runAsNonRoot != true",
          "must set securityContext.runAsNonRoot=true")
    check(lambda c: sc(c).get("runAsUser", psc.get("runAsUser")) == 0, "runAsUser=0", "must not set securityContext.runAsUser=0")
    check(lambda c: (sc(c).get("seccompProfile") or psc.get("seccompProfile") or {}).get("type") not in ("RuntimeDefault", "Localhost"),
          "seccompProfile", 'must set securityContext.seccompProfile.type to "RuntimeDefault" or "Localhost"')
    return out


def admit(state: dict, ns: str, pod: dict) -> str | None:
    refused = k8s_sched.admit_priority(state, pod)
    if refused:
        return refused
    """Everything that can refuse a pod at creation: Pod Security, then admission policies and webhooks."""
    return _pod_security(state, ns, pod) or review(state, pod, "CREATE", ns)


def _pod_security(state: dict, ns: str, pod: dict) -> str | None:
    namespace = M.get(state, "Namespace", "", ns)
    level = (((namespace or {}).get("metadata") or {}).get("labels") or {}).get(ENFORCE)
    found = violations(level, pod.get("spec") or {})
    if found:
        return f'pods "{M.name_of(pod)}" is forbidden: violates PodSecurity "{level}:latest": {", ".join(found)}'
    return None


# --------------------------------------------------------------------------- a small CEL evaluator

class CELError(Exception):
    pass


_TOKEN = re.compile(r"""\s+|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|&&|\|\||!=|==|<=|>=|[A-Za-z_]\w*|\d+(?:\.\d+)?|.)""")
_WORDS = {"&&": " and ", "||": " or ", "!": " not ", "true": " True ", "false": " False ", "null": " None "}


def parse_cel(expression: str) -> ast.AST:
    text = "".join(_WORDS.get(t, t) if t else " " for t in _TOKEN.findall(str(expression or "")))
    try:
        return ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        raise CELError(f"compilation failed: ERROR: <input>: Syntax error in expression: {expression}") from None


_COMPARE = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
            ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _eval(node: ast.AST, names: dict):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in names:
            return names[node.id]
        raise CELError(f"undeclared reference to '{node.id}'")
    if isinstance(node, (ast.Attribute, ast.Subscript)):
        base = _eval(node.value, names)
        key = node.attr if isinstance(node, ast.Attribute) else _eval(node.slice, names)
        try:
            return base[key]
        except (KeyError, IndexError, TypeError):
            raise CELError(f"no such key: {key}") from None
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(x, names) for x in node.elts]
    if isinstance(node, ast.BoolOp):
        both = isinstance(node.op, ast.And)
        for value in node.values:
            if bool(_eval(value, names)) != both:
                return not both
        return both
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
        value = _eval(node.operand, names)
        return (not value) if isinstance(node.op, ast.Not) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        left, right = _eval(node.left, names), _eval(node.right, names)
        return left + right if isinstance(node.op, ast.Add) else left - right
    if isinstance(node, ast.Compare):
        left = _eval(node.left, names)
        for op, right_node in zip(node.ops, node.comparators):
            right = _eval(right_node, names)
            try:
                if not _COMPARE[type(op)](left, right):
                    return False
            except (KeyError, TypeError):
                raise CELError("no such overload") from None
            left = right
        return True
    if isinstance(node, ast.Call):
        return _call(node, names)
    raise CELError("unsupported expression (a subset of CEL is modelled)")


def _call(node: ast.Call, names: dict):
    fn, args = node.func, node.args
    if isinstance(fn, ast.Name) and fn.id == "has" and len(args) == 1:
        try:
            _eval(args[0], names)
            return True
        except CELError:
            return False
    if isinstance(fn, ast.Name) and fn.id in ("size", "string", "int") and len(args) == 1:
        return {"size": len, "string": str, "int": int}[fn.id](_eval(args[0], names))
    if not isinstance(fn, ast.Attribute):
        raise CELError("unsupported function")
    base, method = _eval(fn.value, names), fn.attr
    if method in ("all", "exists", "exists_one", "filter", "map") and len(args) == 2 and isinstance(args[0], ast.Name):
        items = list(base) if isinstance(base, (list, dict)) else []
        results = [_eval(args[1], {**names, args[0].id: item}) for item in items]
        if method == "all":
            return all(results)
        if method == "exists":
            return any(results)
        if method == "exists_one":
            return sum(map(bool, results)) == 1
        return [item for item, keep in zip(items, results) if keep] if method == "filter" else results
    values = [_eval(a, names) for a in args]
    if method == "size" and not values:
        return len(base)
    if method in ("startsWith", "endsWith", "contains", "matches") and len(values) == 1 and isinstance(base, str):
        other = str(values[0])
        if method == "startsWith":
            return base.startswith(other)
        if method == "endsWith":
            return base.endswith(other)
        if method == "contains":
            return other in base
        return len(other) < 200 and re.search(other, base) is not None
    raise CELError(f"found no matching overload for '{method}'")


def cel(expression: str, obj: dict) -> bool:
    public = {k: v for k, v in obj.items() if k != "status"}
    return _eval(parse_cel(expression), {"object": public}) is True


# --------------------------------------------------------------------------- policies and webhooks

def _matches_rules(rules: list, obj: dict, operation: str) -> bool:
    kind = obj.get("kind", "")
    if kind not in M.KINDS or kind.startswith("Validating"):  # admission configuration is never subject to itself
        return False
    plural, api = M.KINDS[kind][0], M.KINDS[kind][1]
    group, _, version = api.rpartition("/")
    for rule in rules or []:
        wants = lambda key, value: "*" in (rule.get(key) or []) or value in (rule.get(key) or [])  # noqa: E731,B023
        if wants("apiGroups", group) and wants("apiVersions", version) and wants("operations", operation) and wants("resources", plural):
            return True
    return False


def _selected(state: dict, selector: dict | None, ns: str) -> bool:
    if not selector:
        return True
    namespace = M.get(state, "Namespace", "", ns) or {}
    labels = {**((namespace.get("metadata") or {}).get("labels") or {}), "kubernetes.io/metadata.name": ns}
    return M.sel_match(selector, labels) if (selector.get("matchLabels") or selector.get("matchExpressions")) else True


def review(state: dict, obj: dict, operation: str, ns: str = "") -> str | None:
    """The refusal of the first policy or webhook that denies this object, or None."""
    kind = obj.get("kind") or "Pod"
    if kind not in M.KINDS:
        return None
    ns = ns or (M.ns_of(obj) if M.namespaced(kind) else "")
    target = {"kind": "Pod", **obj}
    plural, group = M.KINDS[kind][0], M.GROUP.get(kind, "")
    subject = f'The {plural}{"." + group if group else ""} "{M.name_of(obj)}" is invalid: : '
    for binding in M.listing(state, "ValidatingAdmissionPolicyBinding"):
        spec = binding.get("spec") or {}
        policy = M.get(state, "ValidatingAdmissionPolicy", "", spec.get("policyName", ""))
        if policy is None or "Deny" not in (spec.get("validationActions") or []):
            continue
        constraints = (policy.get("spec") or {}).get("matchConstraints") or {}
        if not _matches_rules(constraints.get("resourceRules"), target, operation):
            continue
        if ns and not (_selected(state, constraints.get("namespaceSelector"), ns)
                       and _selected(state, (spec.get("matchResources") or {}).get("namespaceSelector"), ns)):
            continue
        for rule in (policy.get("spec") or {}).get("validations") or []:
            expression = rule.get("expression", "")
            try:
                passed, why = cel(expression, target), rule.get("message") or f"failed expression: {expression}"
            except CELError as exc:
                if (policy["spec"].get("failurePolicy") or "Fail") == "Ignore":
                    continue
                passed, why = False, f"expression '{expression}' resulted in error: {exc}"
            if not passed:
                return (f"{subject}ValidatingAdmissionPolicy '{M.name_of(policy)}' with binding '{M.name_of(binding)}' "
                        f"denied request: {why}")
    for config in M.listing(state, "ValidatingWebhookConfiguration"):
        for hook in config.get("webhooks") or []:
            if not _matches_rules(hook.get("rules"), target, operation):
                continue
            if ns and not _selected(state, hook.get("namespaceSelector"), ns):
                continue
            refused = _ask_webhook(state, hook, target)
            if refused:
                return refused
    return None


def _ask_webhook(state: dict, hook: dict, obj: dict) -> str | None:
    from . import k8s_ctl as C
    from . import k8s_net as N
    ref = ((hook.get("clientConfig") or {}).get("service")) or {}
    name, ns = ref.get("name", ""), ref.get("namespace", "")
    url = f"https://{name}.{ns}.svc:{ref.get('port', 443)}{ref.get('path', '/')}?timeout={hook.get('timeoutSeconds', 10)}s"
    service = M.get(state, "Service", ns, name)
    backends = [e for e in (C.service_endpoints(state, service) if service else []) if e["ready"] and e.get("pod") is not None]
    rule = next((r for r in (N._image_def(state, e["pod"]).get("admission_rule") for e in backends) if r), None)  # noqa: SLF001
    if rule is None:
        if (hook.get("failurePolicy") or "Fail") == "Ignore":
            return None
        reason = (f'service "{name}" not found' if service is None else f'no endpoints available for service "{name}"'
                  if not backends else "context deadline exceeded")
        return (f'Internal error occurred: failed calling webhook "{hook.get("name", "")}": failed to call webhook: '
                f'Post "{url}": {reason}')
    expression, message = rule
    try:
        passed = cel(expression, obj)
    except CELError:
        passed = False
    return None if passed else f'admission webhook "{hook.get("name", "")}" denied the request: {message}'
