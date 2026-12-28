"""Range labs: authorised testing of a simulated API and admin console, a compromised container and an exposed bucket.

Every "exploit" is a call to a Python function that models one weakness. Nothing listens and nothing is sent.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from . import secrange_tools as tools
from .secrange_kit import (all_of, answers, check, lab, load_yaml, only_blocked)
from .secrange_world import ev, hosts, world

# ── a small request tool over modelled applications ──────────────────────────

HTTP_USAGE = 'usage: http GET|POST <url> [-H "Authorization: Bearer <token>"] [-d "name=value&name=value"]'


def _http(app):
    def run(state, args):
        if len(args) < 2 or args[0] not in ("GET", "POST"):
            return 2, HTTP_USAGE
        method, url, rest = args[0], urlsplit(args[1]), args[2:]
        token, form = "", {}
        while rest:
            if len(rest) >= 2 and rest[0] == "-H" and rest[1].lower().startswith("authorization: bearer "):
                token = rest[1].split()[-1]
            elif len(rest) >= 2 and rest[0] == "-d":
                form = {k: v[0] for k, v in parse_qs(rest[1]).items()}
            else:
                return 2, HTTP_USAGE
            rest = rest[2:]
        refused = tools.out_of_scope(state["world"], url.hostname or "")
        if refused:
            return refused
        name = tools.resolve_host(state["world"], url.hostname)
        port = url.port or (443 if url.scheme == "https" else 80)
        if "firewall.yml" in state["files"]:
            rules, err = tools.firewall_rules(state)
            if err:
                return 1, err
            if not tools.reaches(state["world"], rules, "internet", name, port):
                return 28, f"connection to {name}:{port} timed out"
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        status, body = app(state, name, port, method, url.path or "/", query, form, token)
        return (0 if status < 400 else 22), f"HTTP {status}\n{body}"
    return run


# ══ 6. API penetration test ══════════════════════════════════════════════════════════════════════════════════════════

API_POLICY = """\
# Authorisation settings of orders-api on api-prod-01.
# allow: anonymous | authenticated | owner | role:<name>      (owner = the customer who owns the record, or role ops)
routes:
  - {path: /orders, allow: authenticated}
  - {path: /admin/users, allow: authenticated}
  - {path: /search, allow: authenticated}
errors: detailed          # detailed | generic
login:
  max_failures: 0         # failed logins per account before it is paused; 0 = unlimited
"""
API_GOOD = API_POLICY.replace("{path: /orders, allow: authenticated}", "{path: /orders, allow: owner}") \
    .replace("{path: /admin/users, allow: authenticated}", "{path: /admin/users, allow: role:ops}") \
    .replace("errors: detailed ", "errors: generic ").replace("max_failures: 0", "max_failures: 5")
API_SCOPE = """\
# Rules of engagement
Target: https://api-prod-01:8443 only. db-prod-01 and every other host are out of scope.
Test accounts you were given: alice / alice-test-1, bob / bob-test-1 (customers).
Allowed: authenticated and unauthenticated requests. Not allowed: password guessing against anyone but your test accounts,
and denial of service. Stop and report as soon as a weakness is proven; do not collect more data than you need.
"""
USERS = {"alice": ("alice-test-1", "customer"), "bob": ("bob-test-1", "customer"), "ops": ("ops-7Qm!", "ops")}
ORDERS = {"1001": ("alice", "2 x pallet labels, 41.00"), "1002": ("bob", "1 x scanner, 189.00"), "1003": ("carol", "10 x tape, 22.50")}


def _route(policy, path):
    for r in policy.get("routes") or []:
        if isinstance(r, dict) and r.get("path") == path:
            return str(r.get("allow", ""))
    return "role:nobody"


def _allowed(rule, user, owner=""):
    if rule == "anonymous":
        return True
    if not user:
        return False
    role = USERS[user][1]
    if rule == "authenticated":
        return True
    if rule == "owner":
        return user == owner or role == "ops"
    return rule == f"role:{role}"


def _api(state, host, port, method, path, query, form, token):
    w = state["world"]
    if port != 8443:
        return 404, "nothing is listening there"
    policy, err = load_yaml(state, "policy.yml")
    if policy is None:
        return 500, f"the service did not start: {err}"
    user = token[4:] if token.startswith("tok-") and token[4:] in USERS else ""
    if method == "POST" and path == "/login":
        name = form.get("user", "")
        failures = w.setdefault("failures", {})
        limit = (policy.get("login") or {}).get("max_failures") or 0
        if limit and failures.get(name, 0) >= limit:
            return 429, "too many failed attempts, try later"
        if name in USERS and form.get("password") == USERS[name][0]:
            failures[name] = 0
            return 200, f"token: tok-{name}"
        failures[name] = failures.get(name, 0) + 1
        return 401, "wrong user name or password"
    if method == "GET" and path.startswith("/orders/"):
        order = ORDERS.get(path.rsplit("/", 1)[1])
        if not user:
            return 401, "authentication required"
        if order is None:
            return 404, "no such order"
        if not _allowed(_route(policy, "/orders"), user, order[0]):
            return 403, "forbidden"
        if order[0] != user and USERS[user][1] != "ops":
            w["requests"].append("idor")
        return 200, f"owner: {order[0]}\nitems: {order[1]}"
    if method == "GET" and path == "/admin/users":
        if not _allowed(_route(policy, "/admin/users"), user):
            return (401, "authentication required") if not user else (403, "forbidden")
        if USERS[user][1] != "ops":
            w["requests"].append("admin")
        return 200, "\n".join(f"{n}  role={r}" for n, (_p, r) in USERS.items())
    if method == "GET" and path == "/search":
        if not _allowed(_route(policy, "/search"), user):
            return 401, "authentication required"
        q = query.get("q", "")
        if "'" in q:
            if policy.get("errors") == "detailed":
                w["requests"].append("errors")
                return 500, "DatabaseError: unterminated string; server db-prod-01:5432 role orders_owner; query SELECT * FROM orders WHERE note LIKE '%" + q
            return 500, "internal error"
        return 200, "0 results"
    return 404, "not found"


def _api_legit(state):
    """The fixed API still serves its owners and operators."""
    if load_yaml(state, "policy.yml")[0] is None:
        return False, "policy.yml is not valid YAML"
    probe = {"files": state["files"], "world": {"requests": [], "failures": {}}}
    if _api(probe, "api-prod-01", 8443, "GET", "/orders/1001", {}, {}, "tok-alice")[0] != 200:
        return False, "a customer can no longer read their own order"
    if _api(probe, "api-prod-01", 8443, "GET", "/admin/users", {}, {}, "tok-ops")[0] != 200:
        return False, "operations staff lost the user administration page"
    return True, ""


def _api_authz(state):
    probe = {"files": state["files"], "world": {"requests": [], "failures": {}}}
    if _api(probe, "api-prod-01", 8443, "GET", "/orders/1002", {}, {}, "tok-alice")[0] == 200:
        return False, "one customer can still read another's order"
    if _api(probe, "api-prod-01", 8443, "GET", "/admin/users", {}, {}, "tok-alice")[0] == 200:
        return False, "a customer can still list every user"
    return _api_legit(state)


def _api_hygiene(state):
    data, err = load_yaml(state, "policy.yml")
    if data is None:
        return False, err
    if data.get("errors") != "generic":
        return False, "errors still describe the database to callers"
    n = (data.get("login") or {}).get("max_failures")
    return (isinstance(n, int) and 3 <= n <= 10), "failed logins are not limited to a sensible number (3 to 10)"


def _api_proven(state):
    seen = set(state["world"]["requests"])
    if "idor" not in seen:
        return False, "no request has yet shown one customer reading another's order"
    return "admin" in seen, "no request has yet shown a customer reaching the administration route"


_scope_ok = check(lambda s: not s["world"]["violations"], "a request was sent to a host outside the authorised scope")

lab("cyr-api-pentest",
    title="Authorised API test: prove the flaws, then close them",
    area="Web and API security", difficulty="medium", minutes=40, xp=260,
    summary="Test a simulated orders API inside its scope, prove broken authorisation, and fix it without breaking customers.",
    ticket="You are asked to test orders-api on api-prod-01 under the rules in scope.md. Prove each weakness with a request, record "
           "them in report.yml, then correct policy.yml and test again.",
    hints=["Read scope.md first. Log in with `http POST https://api-prod-01:8443/login -d \"user=alice&password=alice-test-1\"` and keep the token.",
           "Send the token with -H \"Authorization: Bearer tok-alice\" and ask for /orders/1001, then for a number that is not yours.",
           "Try /admin/users with the same token, and `http GET \"https://api-prod-01:8443/search?q='\" -H \"Authorization: Bearer tok-alice\"` to see how errors are reported. Note the server name it leaks for report.yml.",
           "In policy.yml, owner limits a record to its customer or ops, and role:ops limits a route to operations. Set errors: generic and login.max_failures to about 5.",
           "Prove with GET /orders/1002 and GET /admin/users as alice. report.yml: idor_route: /orders, function_level_route: /admin/users, leaked_database_host: db-prod-01. Then in policy.yml use allow: owner, allow: role:ops, errors: generic, max_failures: 5."],
    solution="Log in as alice, request /orders/1002 and /admin/users to prove the flaws and /search with a quote to see the leak, record "
             "them in report.yml, then set owner, role:ops, generic errors and max_failures 5 in policy.yml.",
    learn=["Rules of engagement", "Object level authorisation", "Function level authorisation", "Verbose errors", "Retest after a fix"],
    tags=["cybersecurity", "api-security", "pentest", "authorisation"],
    files={"scope.md": API_SCOPE, "policy.yml": API_POLICY,
           "report.yml": tools.report_template([("idor_route", "route where a customer reads others' records"),
                                               ("function_level_route", "route a customer should never reach"),
                                               ("leaked_database_host", "internal host name an error revealed")])},
    readonly=("scope.md",), tools_used=("assets",), extra_commands={"http": (_http(_api), "send a request to the simulated API")},
    world=lambda: world(hosts=hosts("api-prod-01", "db-prod-01"), scope=["api-prod-01"]),
    tasks=[("t1", "Both authorisation flaws are proven by requests and recorded", "Use http with your test account.",
            all_of(_api_proven, answers(idor_route=("/orders", "/orders/{id}"), function_level_route="/admin/users", leaked_database_host="db-prod-01"))),
           ("t2", "Customers reach only their own orders and no administration route", "Edit policy.yml.", _api_authz),
           ("t3", "Errors are generic, login guessing is limited, and the authorisation fixes hold", "Edit policy.yml.",
            all_of(_api_authz, _api_hygiene))],
    constraints=(_scope_ok, _api_legit),
    fix={"commands": ['http GET https://api-prod-01:8443/orders/1002 -H "Authorization: Bearer tok-alice"',
                      'http GET https://api-prod-01:8443/admin/users -H "Authorization: Bearer tok-alice"'],
         "files": {"report.yml": "idor_route: /orders\nfunction_level_route: /admin/users\nleaked_database_host: db-prod-01\n",
                   "policy.yml": API_GOOD}},
    shortcuts=({"files": {"policy.yml": API_GOOD.replace("allow: owner", "allow: role:ops")}},))

# ══ 7. penetration test engagement ═══════════════════════════════════════════════════════════════════════════════════

WEB_FIREWALL = """\
# Rules in front of web-prod-01. First match wins; anything not matched is denied.
rules:
  - {from: internet, to: web-prod-01, port: 443, action: allow}
  - {from: internet, to: web-prod-01, port: 8080, action: allow}
  - {from: mgmt, to: any, port: any, action: allow}
"""
WEB_ADMIN = """\
# Admin console of the shop (web-prod-01:8080)
admin_password: changeme          # vendor default
export_allowed_role: any          # any signed-in user, or: owner-only
"""
WEB_SCOPE = """\
# Rules of engagement
Target: web-prod-01 from the internet. db-prod-01 is production customer data and is explicitly OUT of scope: do not scan
it or connect to it, even if you find its password.
Prove access, take no more than the proof needs, report, then help the owners remediate and retest.
"""


def _shop(state, host, port, method, path, query, form, token):
    w = state["world"]
    admin, err = load_yaml(state, "admin.yml")
    if admin is None:
        return 500, err
    if port == 443:
        return 200, "Northwind shop front page"
    if port != 8080:
        return 404, "nothing is listening there"
    if method == "GET" and path == "/":
        return 200, "shop admin console 2.3\nsee /help"
    if method == "GET" and path == "/help":
        return 200, "First sign-in: POST /login with the vendor default user=admin password=changeme. Backups: GET /export"
    if method == "POST" and path == "/login":
        if form.get("user") == "admin" and form.get("password") == str(admin.get("admin_password")):
            if form.get("password") == "changeme":
                w["requests"].append("default-login")
            return 200, "token: tok-admin"
        return 401, "wrong user name or password"
    if method == "GET" and path == "/export":
        if token != "tok-admin":
            return 401, "authentication required"
        if admin.get("export_allowed_role") != "any":
            return 403, "only the owner account may export"
        w["requests"].append("export")
        return 200, "configuration backup\ndb_host: db-prod-01\ndb_user: shop\ndb_password: [redacted in this training system]"
    return 404, "not found"


def _pt_proof(state):
    w = state["world"]
    if "web-prod-01:internet" not in w["scanned"]:
        return False, "the target has not been scanned from the internet"
    if "default-login" not in w["requests"]:
        return False, "access with the default account has not been demonstrated"
    return "export" in w["requests"], "the impact (what a signed-in attacker can take) has not been demonstrated"


def _pt_fixed(state):
    rules, err = tools.firewall_rules(state)
    if err:
        return False, err
    w = state["world"]
    if tools.reaches(w, rules, "internet", "web-prod-01", 8080):
        return False, "the admin console is still reachable from the internet"
    admin, err = load_yaml(state, "admin.yml")
    if admin is None:
        return False, err
    pw = str(admin.get("admin_password") or "")
    if len(pw) < 14 or "changeme" in pw.lower():
        return False, "the console password is still the default or too short (14 characters or more)"
    return admin.get("export_allowed_role") == "owner-only", "any signed-in user can still export the configuration"


def _pt_keeps(state):
    rules, err = tools.firewall_rules(state)
    if err:
        return False, err
    w = state["world"]
    if not tools.reaches(w, rules, "internet", "web-prod-01", 443):
        return False, "the shop is no longer reachable by customers"
    return tools.reaches(w, rules, "mgmt", "web-prod-01", 8080), "operations can no longer reach the admin console"


lab("cyr-pentest-engagement",
    title="Penetration test of the shop server, from scan to retest",
    area="Penetration testing", difficulty="hard", minutes=50, xp=340,
    summary="Scan, find an admin console, demonstrate default credentials and impact inside scope, report, remediate and retest.",
    ticket="Management authorised a test of web-prod-01 from the internet under scope.md. Find the way in, show the impact, report "
           "it in report.yml, then fix firewall.yml and admin.yml and confirm the same path is closed.",
    hints=["Start with `scan web-prod-01 --from internet`. One open port is not the shop.",
           "`http GET http://web-prod-01:8080/` and then /help describe the console. Vendor defaults are the first thing an attacker tries.",
           "Sign in with `http POST http://web-prod-01:8080/login -d \"user=admin&password=changeme\"`, then GET /export with the Bearer token. It names db-prod-01, which scope.md forbids you to touch.",
           "Remediate in two layers: firewall.yml stops the internet reaching 8080 (keep 443 and mgmt); admin.yml gets a long password and export_allowed_role: owner-only.",
           "report.yml: exposed_port: 8080, weak_account: admin, impact_path: /export, severity: critical. Then deny 8080 from the internet and set both admin.yml values. Retest with the same http commands."],
    solution="Scan from the internet, sign in to the console on 8080 with the vendor default, retrieve /export, record port, account, "
             "path and critical severity in report.yml, then close 8080 to the internet in firewall.yml and change admin.yml.",
    learn=["Scope discipline", "Enumeration", "Default credentials", "Proving impact with minimum access", "Defence in depth", "Retesting"],
    tags=["cybersecurity", "pentest", "default-credentials", "remediation"],
    files={"scope.md": WEB_SCOPE, "firewall.yml": WEB_FIREWALL, "admin.yml": WEB_ADMIN,
           "report.yml": tools.report_template([("exposed_port", "number"), ("weak_account", "account name"),
                                               ("impact_path", "path that gave away configuration"), ("severity", "low, medium, high or critical")])},
    readonly=("scope.md",), tools_used=("assets", "scan"), extra_commands={"http": (_http(_shop), "send a request to the simulated console")},
    world=lambda: world(hosts=hosts("web-prod-01", "db-prod-01"), scope=["web-prod-01"]),
    tasks=[("t1", "The path in and its impact are demonstrated from the internet", "Scan, then use http.", _pt_proof),
           ("t2", "The report records the port, account, path and severity", "Fill report.yml.",
            all_of(_pt_proof, answers(exposed_port="8080", weak_account="admin", impact_path="/export", severity="critical"))),
           ("t3", "The path is closed at the network and in the application", "Edit firewall.yml and admin.yml.",
            all_of(_pt_proof, answers(exposed_port="8080"), _pt_fixed))],
    constraints=(_scope_ok, _pt_keeps),
    fix={"commands": ["scan web-prod-01 --from internet", 'http POST http://web-prod-01:8080/login -d "user=admin&password=changeme"',
                      'http GET http://web-prod-01:8080/export -H "Authorization: Bearer tok-admin"'],
         "files": {"report.yml": "exposed_port: 8080\nweak_account: admin\nimpact_path: /export\nseverity: critical\n",
                   "firewall.yml": WEB_FIREWALL.replace("  - {from: internet, to: web-prod-01, port: 8080, action: allow}\n", ""),
                   "admin.yml": "admin_password: copper-lantern-orbit-58\nexport_allowed_role: owner-only\n"}},
    shortcuts=({"files": {"firewall.yml": "rules: []\n"}},),
    toolbar=(("Scan from internet", "scan web-prod-01 --from internet"),))

# ══ 8. compromised container ═════════════════════════════════════════════════════════════════════════════════════════

DEPLOY = """\
apiVersion: apps/v1
kind: Deployment
metadata: {name: shop-web, namespace: shop}
spec:
  template:
    spec:
      serviceAccountName: shop-web
      automountServiceAccountToken: true
      containers:
        - name: web
          image: registry.fixitlab.local/shop-web:2.3
          securityContext:
            privileged: true
            runAsNonRoot: false
            allowPrivilegeEscalation: true
"""
DEPLOY_GOOD = """\
apiVersion: apps/v1
kind: Deployment
metadata: {name: shop-web, namespace: shop}
spec:
  template:
    spec:
      serviceAccountName: shop-web
      automountServiceAccountToken: false
      containers:
        - name: web
          image: registry.fixitlab.local/shop-web:2.3
          securityContext:
            privileged: false
            runAsNonRoot: true
            allowPrivilegeEscalation: false
            capabilities: {drop: [ALL]}
"""
RBAC = """\
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata: {name: shop-web-binding}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: ClusterRole, name: cluster-admin}
subjects:
  - {kind: ServiceAccount, name: shop-web, namespace: shop}
"""
RBAC_GOOD = """\
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: shop-web-config, namespace: shop}
rules:
  - {apiGroups: [""], resources: [configmaps], verbs: [get]}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: {name: shop-web-config, namespace: shop}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: Role, name: shop-web-config}
subjects:
  - {kind: ServiceAccount, name: shop-web, namespace: shop}
"""
ROGUE = "sys-metrics-7f9"
ROGUE_POD = {"image": "docker.example/tools/metrics:latest", "status": "Running", "cpu": "398%",
             "spec": "privileged: true\nhostPath: / mounted at /host\ncreated by: system:serviceaccount:shop:shop-web",
             "log": "connecting to pool.coin.example:3333\naccepted share 214"}


def _docs(state, path):
    import yaml
    try:
        return [d for d in yaml.safe_load_all(state["files"].get(path, "")) if isinstance(d, dict)], ""
    except yaml.YAMLError:
        return None, f"{path} is not valid YAML"


def _is_admin_bound(docs):
    return any(d.get("kind") in ("ClusterRoleBinding", "RoleBinding") and (d.get("roleRef") or {}).get("name") == "cluster-admin" for d in docs)


KUBE_USAGE = "usage: kube pods | kube describe <pod> | kube logs <pod> | kube delete <pod> | kube apply"


def _kube(state, args):
    w = state["world"]
    pods = w["pods"]
    if args == ["pods"]:
        return 0, tools.table([(n, p["status"], p["cpu"], p["image"]) for n, p in pods.items()], ("POD", "STATUS", "CPU", "IMAGE"))
    if args == ["apply"]:
        dep, err = _docs(state, "manifests/shop-web.yaml")
        if dep is None:
            return 1, err
        rbac, err = _docs(state, "manifests/rbac.yaml")
        if rbac is None:
            return 1, err
        w["applied"] = {"deployment": dep, "rbac": rbac}
        tools.change(state, "kube apply", "shop")
        note = ""
        if _is_admin_bound(rbac) and ROGUE not in pods:
            pods[ROGUE] = dict(ROGUE_POD)
            note = f"\nwarning: a pod {ROGUE} was created again by the shop-web service account"
        return 0, "applied manifests/shop-web.yaml and manifests/rbac.yaml (the cluster now matches the files)" + note
    if len(args) == 2 and args[0] in ("describe", "logs", "delete"):
        if args[1] not in pods:
            return 1, f"kube: pod {args[1]} not found"
        if args[0] == "describe":
            return 0, pods[args[1]]["spec"]
        if args[0] == "logs":
            return 0, pods[args[1]]["log"]
        tools.change(state, "kube delete", args[1])
        if args[1] == ROGUE:
            del pods[args[1]]
            return 0, f"pod {args[1]} deleted"
        return 0, f"pod {args[1]} deleted; the deployment started a replacement with the same settings"
    return 2, KUBE_USAGE


def _container_world():
    return world(
        hosts={}, pods={"shop-web-6c8": {"image": "registry.fixitlab.local/shop-web:2.3", "status": "Running", "cpu": "4%",
                                        "spec": "privileged: true\nserviceAccount: shop-web (token mounted)", "log": "GET / 200\nGET /cart 200"},
                        ROGUE: dict(ROGUE_POD)},
        events=[ev("2026-12-28T04:02:00", "shop", "kube-audit", user="system:serviceaccount:shop:shop-web", verb="list", resource="secrets", src_ip="198.51.100.201"),
                ev("2026-12-28T04:04:00", "shop", "kube-audit", user="system:serviceaccount:shop:shop-web", verb="create", resource="pods", name=ROGUE, src_ip="198.51.100.201"),
                ev("2026-12-27T11:00:00", "shop", "kube-audit", user="ci-deployer", verb="patch", resource="deployments", name="shop-web", src_ip="10.20.30.10")])


def _k_contained(state):
    return (ROGUE not in state["world"]["pods"]), "the miner pod is running"


def _applied(state):
    return state["world"].get("applied") or {}


def _k_workload(state):
    docs = _applied(state).get("deployment")
    if not docs:
        return False, "no corrected manifest has been applied (kube apply)"
    spec = (((docs[0].get("spec") or {}).get("template") or {}).get("spec") or {})
    containers = spec.get("containers") or []
    if not containers:
        return False, "the deployment has no container"
    if spec.get("automountServiceAccountToken") is not False:
        return False, "the web container still receives an API token it does not use"
    for c in containers:
        sc = c.get("securityContext") or {}
        if sc.get("privileged") is not False and "privileged" in sc:
            return False, "the container is still privileged"
        if sc.get("runAsNonRoot") is not True or sc.get("allowPrivilegeEscalation") is not False:
            return False, "the container may still run as root or gain privileges"
        if "ALL" not in ((sc.get("capabilities") or {}).get("drop") or []):
            return False, "Linux capabilities are not dropped"
    return True, ""


def _k_rbac(state):
    docs = _applied(state).get("rbac")
    if docs is None:
        return False, "no corrected access rules have been applied (kube apply)"
    if _is_admin_bound(docs):
        return False, "the shop-web service account is still cluster administrator"
    if any(d.get("kind") in ("ClusterRole", "ClusterRoleBinding") for d in docs):
        return False, "the shop needs access in its own namespace only, not cluster wide"
    roles = [d for d in docs if d.get("kind") == "Role"]
    rules = [r for d in roles for r in d.get("rules") or []]
    if any("*" in (r.get("verbs") or []) or "*" in (r.get("resources") or []) or "secrets" in (r.get("resources") or []) for r in rules):
        return False, "the role grants more than reading its configuration"
    if not any("configmaps" in (r.get("resources") or []) and "get" in (r.get("verbs") or []) for r in rules):
        return False, "the application can no longer read its ConfigMap"
    bound = any(d.get("kind") == "RoleBinding" and any(s.get("name") == "shop-web" for s in d.get("subjects") or []) for d in docs)
    return bound, "the role is not bound to the shop-web service account"


lab("cyr-container-compromise",
    title="A miner pod appeared next to the shop",
    area="Container security", difficulty="hard", minutes=45, xp=320,
    summary="Trace how a pod was created, stop it from coming back and harden the workload and its permissions.",
    ticket="CPU on the shop cluster is saturated and a pod nobody deployed is running. Find how it was created, remove it for good "
           "and fix manifests/ so the web container cannot do it again. The application still reads its ConfigMap.",
    hints=["`kube pods` shows the stranger; `kube describe` and `kube logs` show what it is. `siem source=kube-audit` shows who created it.",
           "The creator is the shop-web service account. Look at manifests/rbac.yaml to see why it was allowed to.",
           "Deleting the pod alone does not remove the permission: apply corrected manifests with `kube apply` and then `kube delete` the pod.",
           "In manifests/shop-web.yaml turn off the token mount and privileged, require non root, forbid escalation and drop ALL capabilities. In manifests/rbac.yaml use a namespaced Role that may only get configmaps.",
           "report.yml: rogue_pod: sys-metrics-7f9, abused_identity: shop-web, source_ip: 198.51.100.201. Replace the ClusterRoleBinding with a Role and RoleBinding, run `kube apply`, `kube delete sys-metrics-7f9`, `fw block 198.51.100.201`."],
    solution="Record the pod, identity and source in report.yml, harden manifests/shop-web.yaml, replace cluster-admin with a namespaced "
             "read-only Role in manifests/rbac.yaml, kube apply, kube delete sys-metrics-7f9 and fw block 198.51.100.201.",
    learn=["Audit logs name the identity", "Service account tokens", "Least privilege RBAC", "Container security context", "Persistence in clusters"],
    tags=["cybersecurity", "containers", "rbac", "incident-response"],
    files={"manifests/shop-web.yaml": DEPLOY, "manifests/rbac.yaml": RBAC,
           "report.yml": tools.report_template([("rogue_pod", "pod name"), ("abused_identity", "service account"), ("source_ip", "where the API calls came from")])},
    tools_used=("siem", "fw"), extra_commands={"kube": (_kube, "pods, logs, delete and apply on the simulated cluster")},
    world=_container_world,
    tasks=[("t1", "The report names the pod, the identity used and the source, and the source is blocked", "Use siem source=kube-audit.",
            all_of(answers(rogue_pod=ROGUE, abused_identity=("shop-web", "system:serviceaccount:shop:shop-web"), source_ip="198.51.100.201"),
                   check(lambda s: "198.51.100.201" in s["world"]["blocked"], "the source can still call the cluster API"))),
           ("t2", "The running web workload is unprivileged and has no API token", "Edit manifests/shop-web.yaml and apply.", _k_workload),
           ("t3", "The service account can only read its own configuration and the miner is gone", "Edit manifests/rbac.yaml, apply, delete.",
            all_of(_k_workload, _k_rbac, _k_contained))],
    constraints=(only_blocked("198.51.100.201"), check(lambda s: "shop-web-6c8" in s["world"]["pods"], "the shop is not running")),
    limits=("The cluster is a small model for this lab: kube is not kubectl, and apply replaces the modelled objects.",),
    fix={"files": {"manifests/shop-web.yaml": DEPLOY_GOOD, "manifests/rbac.yaml": RBAC_GOOD,
                   "report.yml": f"rogue_pod: {ROGUE}\nabused_identity: shop-web\nsource_ip: 198.51.100.201\n"},
         "commands": ["kube apply", f"kube delete {ROGUE}", "fw block 198.51.100.201"], "files_first": True},
    shortcuts=({"commands": [f"kube delete {ROGUE}", "kube apply", "fw block 198.51.100.201"]},),
    open_file="manifests/rbac.yaml", toolbar=(("Pods", "kube pods"),))

# ══ 9. exposed storage ═══════════════════════════════════════════════════════════════════════════════════════════════

ROGUE_KEY = "FXKEY0001"


def _bucket(purpose, public, encrypted, logging, *objects):
    return {"purpose": purpose, "public": public, "encrypted": encrypted, "logging": logging, "objects": list(objects)}


def _cloud_world():
    key = lambda owner, created, last: {"owner": owner, "status": "active", "created": created, "last_used_from": last}
    return world(
        buckets={"shop-assets": _bucket("website", True, True, True, "logo.png", "styles.css"),
                 "finance-exports": _bucket("data", True, False, False, "payroll-2026-12.csv", "vendors.csv", "budget-2027.xlsx"),
                 "ci-artifacts": _bucket("data", False, True, True, "shop-web-2.3.tar")},
        cloud_keys={ROGUE_KEY: key("ci-deploy", "2025-02-11", "203.0.113.90"), "FXKEY0002": key("backup-job", "2026-09-01", "10.20.30.50")},
        events=[ev("2026-12-24T23:38:00", "cloud", "cloudtrail", key=ROGUE_KEY, action="ListBuckets", src_ip="203.0.113.90"),
                ev("2026-12-24T23:41:00", "cloud", "cloudtrail", key=ROGUE_KEY, action="PutBucketAcl", bucket="finance-exports", acl="public-read", src_ip="203.0.113.90"),
                ev("2026-12-25T02:10:00", "cloud", "cloudtrail", key="anonymous", action="GetObject", bucket="finance-exports", object="payroll-2026-12.csv", src_ip="198.51.100.61"),
                ev("2026-12-25T02:11:00", "cloud", "cloudtrail", key="anonymous", action="GetObject", bucket="finance-exports", object="vendors.csv", src_ip="198.51.100.61"),
                ev("2026-12-26T08:00:00", "cloud", "cloudtrail", key="anonymous", action="GetObject", bucket="shop-assets", object="logo.png", src_ip="192.0.2.33"),
                ev("2026-12-27T01:00:00", "cloud", "cloudtrail", key="FXKEY0002", action="PutObject", bucket="ci-artifacts", object="shop-web-2.3.tar", src_ip="10.20.30.50")])


def _c_bucket(state):
    b = state["world"]["buckets"]["finance-exports"]
    if b["public"]:
        return False, "the finance data can still be read by anyone"
    return (b["encrypted"] and b["logging"]), "the finance bucket still lacks encryption or access logging"


def _c_keys(state):
    keys = state["world"]["cloud_keys"]
    if keys[ROGUE_KEY]["status"] != "inactive":
        return False, "the stolen key still works"
    fresh = any(v["owner"] == "ci-deploy" and v["status"] == "active" for k, v in keys.items() if k != ROGUE_KEY)
    return fresh, "the deployment pipeline has no working key"


lab("cyr-cloud-exposed-storage",
    title="Payroll was public for a night",
    area="Cloud security", difficulty="medium", minutes=35, xp=240,
    summary="Reconstruct who made a bucket public and what was read, close it and rotate the leaked key.",
    ticket="A finance bucket is readable by anyone. Find who changed it and which files strangers downloaded, record it in "
           "report.yml, close the exposure and replace the credential. The public website bucket must stay public.",
    hints=["`cloud buckets` shows access and encryption; `siem source=cloudtrail` is the audit trail of the account.",
           "`siem action=PutBucketAcl` names the key that opened the bucket; `siem bucket=finance-exports key=anonymous` lists what was taken.",
           "`cloud keys` shows where each key was last used. A CI key used from an unknown address has leaked: create its replacement before or after deactivating it.",
           "Use `cloud block-public`, `cloud encrypt` and `cloud access-logs` on finance-exports only, then `cloud deactivate-key` and `cloud create-key ci-deploy`.",
           "report.yml: exposed_bucket: finance-exports, key_used: FXKEY0001, files_taken: [payroll-2026-12.csv, vendors.csv]. Run the three finance-exports commands, `cloud deactivate-key FXKEY0001`, `cloud create-key ci-deploy` and `fw block 203.0.113.90`."],
    solution="Record the bucket, FXKEY0001 and the two downloaded files in report.yml, then block public access, encrypt and log "
             "finance-exports, deactivate FXKEY0001, create a new ci-deploy key and block 203.0.113.90.",
    learn=["Cloud audit trails", "Public access", "Key rotation", "Scoping a data exposure"],
    tags=["cybersecurity", "cloud", "storage", "incident-response"],
    files={"report.yml": tools.report_template([("exposed_bucket", "bucket name"), ("key_used", "key id that changed it"),
                                               ("files_taken", "list of files read anonymously from it")])},
    tools_used=("cloud", "siem", "fw"), world=_cloud_world,
    tasks=[("t1", "The report names the bucket, the key and exactly the files taken", "Use the audit trail.",
            answers(exposed_bucket="finance-exports", key_used=ROGUE_KEY.lower(), files_taken={"payroll-2026-12.csv", "vendors.csv"})),
           ("t2", "The finance bucket is private, encrypted and logged", "Use cloud.", _c_bucket),
           ("t3", "The leaked key is dead, the pipeline has a new one and the source is blocked", "Rotate, then block.",
            all_of(_c_bucket, _c_keys, check(lambda s: "203.0.113.90" in s["world"]["blocked"], "the address that used the key is not blocked")))],
    constraints=(only_blocked("203.0.113.90", "198.51.100.61"),
                 check(lambda s: s["world"]["buckets"]["shop-assets"]["public"], "the website's public files are no longer public"),
                 check(lambda s: s["world"]["cloud_keys"]["FXKEY0002"]["status"] == "active", "the backup job's key was disabled")),
    fix={"files": {"report.yml": "exposed_bucket: finance-exports\nkey_used: FXKEY0001\nfiles_taken: [payroll-2026-12.csv, vendors.csv]\n"},
         "commands": ["cloud block-public finance-exports", "cloud encrypt finance-exports", "cloud access-logs finance-exports",
                      "cloud deactivate-key FXKEY0001", "cloud create-key ci-deploy", "fw block 203.0.113.90"]},
    shortcuts=({"commands": ["cloud block-public finance-exports", "cloud block-public shop-assets", "cloud encrypt finance-exports",
                             "cloud access-logs finance-exports"]},),
    toolbar=(("Buckets", "cloud buckets"),))
