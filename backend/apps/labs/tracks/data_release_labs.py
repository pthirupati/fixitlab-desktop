"""Document-store (MongoDB, listed under platform-ops) and Helm release (listed under k8s-platform) lab families."""
from __future__ import annotations

import json
import re

import yaml

from .kit import command, fail, install, mk, ok, opt, read, world

# --------------------------------------------------------------------------- MongoDB
MONGO_LIMITS = ["mongosh is modelled for one --eval expression at a time: indexes, explain, countDocuments, users and roles, and "
                "rs.status/add/remove. No JavaScript runs, no documents are returned and no server process listens."]
ROLES = ("read", "readWrite", "dbAdmin", "userAdmin", "root", "readWriteAnyDatabase")


def _mongo(state, **data):
    install(state, "mongo", {"indexes": {}, "counts": {}, "users": {}, "members": {}, "spares": [], **data}, bins=("mongosh",))


def _js(text: str):
    """The arguments of a call, written as mongosh accepts them (bare keys, single quotes)."""
    text = re.sub(r"([{,]\s*)([A-Za-z_$][\w.$]*)\s*:", r'\1"\2":', text.replace("'", '"'))
    return json.loads(f"[{text}]")


def _index_name(keys: dict) -> str:
    return "_".join(f"{k}_{v}" for k, v in keys.items())


def _plan(indexes: list, query: dict) -> str:
    for index in indexes:
        if next(iter(index["key"])) in query:
            return f"winningPlan: FETCH <- IXSCAN {index['name']}"
    return "winningPlan: COLLSCAN"


def _collection(w, name: str, method: str, args: list, rest: str):
    if name not in w["counts"]:
        return fail(f"MongoServerError: ns does not exist: shop.{name}")
    indexes = w["indexes"].setdefault(name, [])
    if method == "getIndexes":
        return ok("\n".join(json.dumps(i) for i in [{"name": "_id_", "key": {"_id": 1}}, *indexes]))
    if method == "countDocuments":
        return ok(str(w["counts"][name]))
    if method == "createIndex" and args and isinstance(args[0], dict) and args[0]:
        options = args[1] if len(args) > 1 else {}
        new = {"name": options.get("name") or _index_name(args[0]), "key": args[0]}
        if "expireAfterSeconds" in options:
            new["expireAfterSeconds"] = options["expireAfterSeconds"]
        if any(i["key"] == new["key"] for i in indexes):
            return fail("MongoServerError: Index already exists with different options")
        indexes.append(new)
        return ok(new["name"])
    if method == "dropIndex" and args:
        left = [i for i in indexes if args[0] not in (i["name"], i["key"])]
        if len(left) == len(indexes):
            return fail("MongoServerError: index not found with name")
        w["indexes"][name] = left
        return ok('{ "ok": 1 }')
    if method == "find" and rest.startswith(".explain("):
        return ok(_plan(indexes, args[0] if args else {}))
    if method == "drop":
        del w["counts"][name]
        w["indexes"].pop(name, None)
        return ok("true")
    return fail(f"mongosh: db.{name}.{method} is not available here")


@command("mongosh", "mongo")
def mongosh(state, w, a):
    expression = opt(a, "--eval").strip().rstrip(";")
    if not expression:
        return fail('usage: mongosh shop --eval "<expression>"  (for example "db.orders.getIndexes()")')
    call = re.fullmatch(r"(db|rs)(?:\.(\w+))??\.(\w+)\((.*?)\)(\.explain\(.*\))?", expression, re.S)
    if not call:
        return fail("SyntaxError: expected db.<collection>.<method>(...), db.<method>(...) or rs.<method>(...)")
    root, collection, method, raw, rest = call.groups()
    try:
        args = _js(raw)
    except ValueError:
        return fail("SyntaxError: could not read the arguments")
    if root == "rs":
        if method == "status":
            return ok("\n".join(f"{host}\t{m['state']}\tvotes={m['votes']}" for host, m in w["members"].items()))
        if method == "remove" and args:
            if args[0] not in w["members"]:
                return fail(f"MongoServerError: couldn't find {args[0]} in the replica set")
            if w["members"][args[0]]["state"] == "PRIMARY":
                return fail("MongoServerError: the primary cannot remove itself; step it down first")
            del w["members"][args[0]]
            return ok('{ "ok": 1 }')
        if method == "add" and args and isinstance(args[0], str):
            if args[0] not in w["spares"]:
                return fail(f"MongoServerError: {args[0]} is not reachable")
            w["members"][args[0]] = {"state": "SECONDARY", "votes": 1}
            return ok('{ "ok": 1 }')
        return fail("mongosh: rs.status(), rs.add(host) and rs.remove(host) are available here")
    if collection:
        return _collection(w, collection, method, args, rest or "")
    users = w["users"]
    if method == "getUsers":
        return ok("\n".join(f"{n}\t{json.dumps(roles)}" for n, roles in users.items()))
    if method == "dropUser" and args:
        return ok('{ "ok": 1 }') if users.pop(args[0], None) is not None else fail(f"MongoServerError: User '{args[0]}' not found")
    if method == "updateUser" and len(args) == 2:
        if args[0] not in users:
            return fail(f"MongoServerError: User '{args[0]}' not found")
        roles = args[1].get("roles")
        if not isinstance(roles, list) or not all(isinstance(r, dict) and r.get("role") in ROLES and r.get("db") for r in roles):
            return fail("MongoServerError: roles must be a list of {role, db}")
        users[args[0]] = [{"role": r["role"], "db": r["db"]} for r in roles]
        return ok('{ "ok": 1 }')
    return fail(f"mongosh: db.{method} is not available here")


def _m(state):
    return world(state, "mongo")


def _led(state, name: str, field: str):
    return any(next(iter(i["key"])) == field for i in _m(state)["indexes"].get(name, []))


def _kept(state, counts: dict):
    return _m(state)["counts"] == counts, "a collection was dropped or its documents changed"


def _eval(expression: str) -> str:
    return f'mongosh shop --eval "{expression}"'


# 1: collection scan
SCAN_COUNTS = {"orders": 2400000, "customers": 80000}


def _scan_setup(state):
    _mongo(state, counts=dict(SCAN_COUNTS), indexes={"orders": [{"name": "status_1", "key": {"status": 1}}]})


mk("documents", "doc-mongo-collection-scan", "easy", "The Order History Page Times Out on a Collection Scan",
   ticket="The order history page of the shop database takes 40 seconds. It filters orders by customerId and sorts by createdAt. Make "
          "that query use an index, without removing the index the warehouse job uses on status.",
   symptom="Queries on orders by customerId scan 2.4 million documents.",
   hints=["Ask the database how it runs the query: find(...).explain().",
          "mongosh shop --eval \"db.orders.find({customerId: 7}).explain('executionStats')\" shows COLLSCAN.",
          "db.orders.getIndexes() shows that no index starts with customerId.",
          "Create a compound index: the equality field first, then the sort field.",
          'mongosh shop --eval "db.orders.createIndex({customerId: 1, createdAt: -1})"'],
   setup=_scan_setup,
   tasks=[("An index on orders starts with customerId", lambda s: (_led(s, "orders", "customerId"), "no index on orders starts with customerId")),
          ("The same index serves the sort on createdAt",
           lambda s: (any(list(i["key"])[:2] == ["customerId", "createdAt"] for i in _m(s)["indexes"].get("orders", [])),
                      "the sort still happens in memory: createdAt is not the second key")),
          ("The history query no longer scans the collection",
           lambda s: (_plan(_m(s)["indexes"].get("orders", []), {"customerId": 7}) != "winningPlan: COLLSCAN", "the plan is still COLLSCAN"))],
   keep=("The status index and both collections are kept",
         lambda s: (_led(s, "orders", "status") and _m(s)["counts"] == SCAN_COUNTS, "the status index or a collection is gone")),
   fix=[_eval("db.orders.find({customerId: 7}).explain()"), _eval("db.orders.createIndex({customerId: 1, createdAt: -1})")],
   partial=[[_eval("db.orders.createIndex({createdAt: -1})")], [_eval("db.orders.createIndex({customerId: 1})")]],
   damage=[[_eval("db.orders.dropIndex('status_1')")]], limits=MONGO_LIMITS, learn=["Compound index key order", "Reading a query plan"])


# 2: roles
def _roles_setup(state):
    _mongo(state, counts={"orders": 1000}, users={
        "shop_app": [{"role": "root", "db": "admin"}], "report_ro": [{"role": "readWrite", "db": "shop"}],
        "contractor_old": [{"role": "userAdmin", "db": "shop"}], "backup_agent": [{"role": "read", "db": "shop"}]})


def _only(state, user: str, role: str):
    have = _m(state)["users"].get(user)
    return have == [{"role": role, "db": "shop"}], f"{user} has {json.dumps(have)}"


mk("documents", "doc-mongo-over-privileged-users", "medium", "The Shop Application Logs In to the Database as Root",
   ticket="An access review of the shop database found: the application account holds root, the reporting account can write, and an "
          "account of a contractor who left still exists. The application needs to read and write shop only; reporting only reads shop.",
   symptom="Database accounts hold far more than their work needs.",
   hints=["db.getUsers() lists every account and its roles.", "Compare each account with what the ticket says it does.",
          "db.updateUser replaces the whole roles list of an account.", "An account nobody owns is removed with db.dropUser.",
          "db.updateUser('shop_app', {roles: [{role: 'readWrite', db: 'shop'}]}), the same with role read for report_ro, then db.dropUser('contractor_old')."],
   setup=_roles_setup,
   tasks=[("shop_app can read and write shop and nothing else", lambda s: _only(s, "shop_app", "readWrite")),
          ("report_ro can only read shop", lambda s: _only(s, "report_ro", "read")),
          ("The contractor's account is gone", lambda s: ("contractor_old" not in _m(s)["users"], "contractor_old still exists"))],
   keep=("The application, reporting and backup accounts still exist",
         lambda s: (all(u in _m(s)["users"] for u in ("shop_app", "report_ro", "backup_agent")), "an account that is in use was removed")),
   fix=[_eval("db.getUsers()"), _eval("db.updateUser('shop_app', {roles: [{role: 'readWrite', db: 'shop'}]})"),
        _eval("db.updateUser('report_ro', {roles: [{role: 'read', db: 'shop'}]})"), _eval("db.dropUser('contractor_old')")],
   partial=[[_eval("db.dropUser('contractor_old')")], [_eval("db.updateUser('shop_app', {roles: [{role: 'readWrite', db: 'shop'}]})")]],
   damage=[[_eval("db.dropUser('backup_agent')")]], limits=MONGO_LIMITS, learn=["Built-in roles", "Least privilege for application accounts"])


# 3: TTL
TTL_COUNTS = {"sessions": 9100000, "carts": 40000}


def _ttl_setup(state):
    _mongo(state, counts=dict(TTL_COUNTS), indexes={"sessions": [{"name": "lastSeen_1", "key": {"lastSeen": 1}, "expireAfterSeconds": 31536000},
                                                                {"name": "userId_1", "key": {"userId": 1}}]})


def _ttl(state, seconds: int):
    found = [i for i in _m(state)["indexes"].get("sessions", []) if "expireAfterSeconds" in i]
    return [i for i in found if i["key"] == {"lastSeen": 1} and i["expireAfterSeconds"] == seconds], found


mk("documents", "doc-mongo-sessions-never-expire", "medium", "The Sessions Collection Grows Until the Disk Alarm Fires",
   ticket="Sessions must be removed one hour (3600 seconds) after they were last seen. The sessions collection holds 9 million documents. "
          "Correct the expiry. Do not delete the collection: signed-in customers would be signed out.",
   symptom="Sessions older than a day are never removed.",
   hints=["db.sessions.getIndexes() shows how documents expire.", "Read expireAfterSeconds: how long is that?",
          "The options of an existing index cannot be changed by creating it again.", "Drop the expiring index and create it with the right value.",
          "db.sessions.dropIndex('lastSeen_1') then db.sessions.createIndex({lastSeen: 1}, {expireAfterSeconds: 3600})"],
   setup=_ttl_setup,
   tasks=[("A TTL index on lastSeen expires sessions after 3600 seconds",
           lambda s: (bool(_ttl(s, 3600)[0]), "no TTL index on lastSeen with 3600 seconds")),
          ("No other expiry rule is left on sessions", lambda s: (len(_ttl(s, 3600)[1]) == 1 and bool(_ttl(s, 3600)[0]), "the expiry rules are not the one the ticket asks for")),
          ("Looking up a user's sessions still uses an index", lambda s: (_led(s, "sessions", "userId") and bool(_ttl(s, 3600)[0]), "expiry or the userId index is missing"))],
   keep=("Both collections and the userId index are kept",
         lambda s: (_led(s, "sessions", "userId") and _m(s)["counts"] == TTL_COUNTS, "a collection or the userId index is gone")),
   fix=[_eval("db.sessions.getIndexes()"), _eval("db.sessions.dropIndex('lastSeen_1')"),
        _eval("db.sessions.createIndex({lastSeen: 1}, {expireAfterSeconds: 3600})")],
   partial=[[_eval("db.sessions.dropIndex('lastSeen_1')")], [_eval("db.sessions.createIndex({createdAt: 1}, {expireAfterSeconds: 3600})")]],
   damage=[[_eval("db.sessions.dropIndex('userId_1')")]], limits=MONGO_LIMITS, learn=["TTL indexes"])


# 4: replica set
def _rs_setup(state):
    _mongo(state, counts={"orders": 1000}, members={"db1:27017": {"state": "PRIMARY", "votes": 1}, "db2:27017": {"state": "SECONDARY", "votes": 1},
                                                    "db3:27017": {"state": "(not reachable/healthy)", "votes": 1}},
           spares=["db4:27017"])


def _members(state):
    return _m(state)["members"]


mk("documents", "doc-mongo-replica-member-lost", "medium", "A Replica Set Member Is Gone for Good and One More Failure Stops Writes",
   ticket="The disk of db3 died and the host will not come back. Replace it in the replica set with the new host db4:27017 so that the "
          "shop database again survives the loss of one member.",
   symptom="rs.status() shows db3 unreachable; only two members hold data.",
   hints=["rs.status() shows the state of every member.", "Two healthy members of three have no spare: one more failure leaves no majority.",
          "Remove the member that cannot return before adding its replacement.", "rs.remove takes the host and port as a string.",
          "rs.remove('db3:27017') then rs.add('db4:27017')"],
   setup=_rs_setup,
   tasks=[("db3 is no longer a member", lambda s: ("db3:27017" not in _members(s), "db3:27017 is still a member")),
          ("db4 is a healthy voting member", lambda s: (_members(s).get("db4:27017", {}).get("state") == "SECONDARY", "db4:27017 is not a secondary")),
          ("Three healthy members vote", lambda s: (len([m for m in _members(s).values() if m["votes"] and m["state"] in ("PRIMARY", "SECONDARY")]) == 3,
                                                    "there are not three healthy voting members"))],
   keep=("db1 stays primary and db2 stays in the set",
         lambda s: (_members(s).get("db1:27017", {}).get("state") == "PRIMARY" and "db2:27017" in _members(s), "a healthy member was removed")),
   fix=[_eval("rs.status()"), _eval("rs.remove('db3:27017')"), _eval("rs.add('db4:27017')")],
   partial=[[_eval("rs.remove('db3:27017')")], [_eval("rs.add('db4:27017')")]],
   damage=[[_eval("rs.remove('db2:27017')")]], limits=MONGO_LIMITS, learn=["Replica set majorities"])


# --------------------------------------------------------------------------- Helm
HELM_LIMITS = ["helm is modelled for list, status, history, get values, upgrade (-f, --set) and rollback over one chart directory. "
               "Templates are not rendered and no cluster objects are created: the release's values and history are what is graded."]
CHART = "/opt/charts/shop"


def _helm(state, values: dict, history: list, files: dict | None = None):
    install(state, "helm", {"release": "shop", "defaults": values, "history": history}, bins=("helm",),
            files={f"{CHART}/Chart.yaml": "apiVersion: v2\nname: shop\nversion: 1.4.0\n",
                   f"{CHART}/values.yaml": yaml.safe_dump(values, sort_keys=False), **(files or {})})


def _rev(number: int, status: str, values: dict, note: str) -> dict:
    return {"revision": number, "status": status, "values": values, "description": note}


def _live(state) -> dict:
    """The revision that is running: the last one that reached 'deployed'."""
    return next((r for r in reversed(world(state, "helm")["history"]) if r["status"] == "deployed"), {"values": {}, "status": ""})


def _latest(state) -> dict:
    return world(state, "helm")["history"][-1]


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _new_revision(w, values: dict, note: str):
    for r in w["history"]:
        if r["status"] == "deployed":
            r["status"] = "superseded"
    w["history"].append(_rev(w["history"][-1]["revision"] + 1, "deployed", values, note))


@command("helm", "helm")
def helm(state, w, a):
    verb = a[0] if a else ""
    latest = w["history"][-1]
    if verb == "list":
        return ok(f"NAME\tREVISION\tSTATUS\tCHART\n{w['release']}\t{latest['revision']}\t{latest['status']}\tshop-1.4.0")
    named = [x for x in a[1:] if x == w["release"]]
    if not named:
        return fail("Error: release: not found" if verb in ("status", "history", "get", "upgrade", "rollback", "uninstall") else
                    "usage: helm list|status|history|get values|upgrade|rollback")
    if verb == "status":
        return ok(f"NAME: {w['release']}\nSTATUS: {latest['status']}\nREVISION: {latest['revision']}\nDESCRIPTION: {latest['description']}")
    if verb == "history":
        return ok("\n".join(["REVISION\tSTATUS\tDESCRIPTION", *[f"{r['revision']}\t{r['status']}\t{r['description']}" for r in w["history"]]]))
    if verb == "get" and "values" in a:
        revision = opt(a, "--revision")
        found = next((r for r in w["history"] if str(r["revision"]) == revision), latest) if revision else latest
        return ok(yaml.safe_dump(found["values"], sort_keys=False).rstrip())
    if verb == "uninstall":
        w["history"] = [_rev(1, "uninstalled", _values("", 0), "Uninstallation complete")]
        return ok(f'release "{w["release"]}" uninstalled')
    if verb == "rollback":
        number = next((x for x in a[a.index(w["release"]) + 1:] if x.isdigit()), "")
        target = next((r for r in w["history"] if str(r["revision"]) == number), None)
        if not target:
            return fail("Error: release has no such revision: helm rollback shop <revision>")
        _new_revision(w, target["values"], f"Rollback to {number}")
        return ok("Rollback was a success! Happy Helming!")
    if verb == "upgrade":
        if latest["status"].startswith("pending"):
            return fail("Error: UPGRADE FAILED: another operation (install/upgrade/rollback) is in progress")
        values = yaml.safe_load(read(state, f"{CHART}/values.yaml")) or {}
        i = 1
        while i < len(a):
            if a[i] in ("-f", "--values") and i + 1 < len(a):
                path = a[i + 1] if a[i + 1].startswith("/") else f"{CHART}/{a[i + 1].removeprefix('./')}"
                text = read(state, path)
                if not text:
                    return fail(f"Error: open {a[i + 1]}: no such file or directory")
                try:
                    values = _merge(values, yaml.safe_load(text) or {})
                except (yaml.YAMLError, AttributeError):
                    return fail(f"Error: cannot load {a[i + 1]}")
                i += 1
            elif a[i] == "--set" and i + 1 < len(a):
                for pair in a[i + 1].split(","):
                    key, _, raw = pair.partition("=")
                    for part in reversed(key.split(".")):
                        raw = {part: yaml.safe_load(raw) if isinstance(raw, str) else raw}
                    values = _merge(values, raw)
                i += 1
            i += 1
        _new_revision(w, values, "Upgrade complete")
        return ok(f'Release "{w["release"]}" has been upgraded. Happy Helming!')
    return fail("usage: helm list|status|history|get values|upgrade|rollback")


def _values(tag="2.3.0", replicas=3, **extra) -> dict:
    return {"image": {"repository": "registry.fixitlab.internal/shop", "tag": tag}, "replicaCount": replicas, **extra}


def _file(state, name: str) -> dict:
    try:
        return yaml.safe_load(read(state, f"{CHART}/{name}")) or {}
    except yaml.YAMLError:
        return {}


def _running(state, tag: str, replicas: int):
    values = _live(state)["values"]
    got = (values.get("image", {}).get("tag"), values.get("replicaCount"))
    return got == (tag, replicas), f"the running release has image tag {got[0]} and {got[1]} replicas"


def _history_kept(state, first: int):
    numbers = [r["revision"] for r in world(state, "helm")["history"]]
    return numbers[:first] == list(range(1, first + 1)), "the release history was rewritten"


def _settled(state):
    return _latest(state)["status"] == "deployed", f"the latest revision is {_latest(state)['status']}"


# 1: a bad upgrade
def _bad_setup(state):
    # The chart on disk still names the unpublished image, so upgrading from it again does not bring the good version back.
    _helm(state, _values("2.4.0-rc1"), [_rev(1, "superseded", _values("2.2.0", 2), "Install complete"), _rev(2, "superseded", _values(), "Upgrade complete"),
                             _rev(3, "failed", _values("2.4.0-rc1"), 'Upgrade "shop" failed: timed out waiting for pods: ImagePullBackOff')])
    world(state, "helm")["history"][1]["status"] = "deployed"


mk("helm", "helm-failed-upgrade-rollback", "easy", "A Release Is Marked Failed After an Upgrade to an Unpublished Image",
   ticket="Last night's upgrade of the shop release failed and the release still says failed, which blocks the delivery pipeline. Put "
          "the release back on the last good version.",
   symptom="helm list shows the shop release as failed.",
   hints=["helm history shop lists every revision and why the last one failed.", "Which revision was running before the failure?",
          "helm get values shop --revision 2 shows what that revision used.", "A rollback creates a new revision with the old values.",
          "helm rollback shop 2, then confirm the result with helm history shop."],
   setup=_bad_setup,
   tasks=[("The release's latest revision is deployed", _settled),
          ("It runs image 2.3.0", lambda s: (_latest(s)["status"] == "deployed" and _latest(s)["values"]["image"]["tag"] == "2.3.0", "the latest revision does not run 2.3.0")),
          ("It runs 3 replicas", lambda s: (_latest(s)["status"] == "deployed" and _latest(s)["values"]["replicaCount"] == 3, "the latest revision does not have 3 replicas"))],
   keep=("The release history is kept", lambda s: _history_kept(s, 3)),
   fix=["helm history shop", "helm rollback shop 2"],
   partial=[["helm rollback shop 1"], ["helm rollback shop 3"]],
   damage=[["helm uninstall shop"]], limits=HELM_LIMITS, learn=["helm history and rollback"])


# 2: override file with a misspelt key
def _override_setup(state):
    prod = "replicas: 3\nimage:\n  tag: 2.3.0\n"
    _helm(state, _values("2.2.0", 1), [_rev(1, "deployed", _values("2.3.0", 1), "Upgrade complete")], {f"{CHART}/values-prod.yaml": prod})


mk("helm", "helm-override-ignored", "medium", "Production Runs One Replica Although the Override File Asks for Three",
   ticket="The shop chart in /opt/charts/shop is released with values-prod.yaml. Production is meant to run 3 replicas of image 2.3.0, "
          "but only one pod exists. Fix the override file and release it.",
   symptom="One replica is running; values-prod.yaml appears to ask for three.",
   hints=["helm get values shop shows what the release really uses.", "Compare the keys in values-prod.yaml with the chart's values.yaml.",
          "Helm accepts keys a chart never reads, without any warning.", "The chart reads replicaCount, so a key called replicas changes nothing.",
          "sed -i 's/^replicas:/replicaCount:/' /opt/charts/shop/values-prod.yaml; helm upgrade shop /opt/charts/shop -f /opt/charts/shop/values-prod.yaml"],
   setup=_override_setup,
   tasks=[("values-prod.yaml sets replicaCount to 3", lambda s: (_file(s, "values-prod.yaml").get("replicaCount") == 3, "replicaCount is not 3 in values-prod.yaml")),
          ("The release runs 3 replicas of 2.3.0", lambda s: _running(s, "2.3.0", 3)),
          ("The release is built from the override file, with no unread key left",
           lambda s: ("replicas" not in _live(s)["values"] and _live(s)["values"].get("replicaCount") == 3, "the release still carries the unread key or one replica"))],
   keep=("The chart's own default of one replica is unchanged and the history is kept",
         lambda s: (_file(s, "values.yaml").get("replicaCount") == 1 and _history_kept(s, 1)[0], "the chart defaults or the history were changed")),
   fix=["sed -i 's/^replicas:/replicaCount:/' /opt/charts/shop/values-prod.yaml",
        "helm upgrade shop /opt/charts/shop -f /opt/charts/shop/values-prod.yaml"],
   partial=[["helm upgrade shop /opt/charts/shop --set replicaCount=3,image.tag=2.3.0"],
            ["sed -i 's/^replicas:/replicaCount:/' /opt/charts/shop/values-prod.yaml"]],
   damage=[["sed -i 's/^replicaCount: 1/replicaCount: 3/' /opt/charts/shop/values.yaml"]], limits=HELM_LIMITS,
   learn=["Value precedence", "Unread keys are not errors"])


# 3: stuck operation
def _stuck_setup(state):
    _helm(state, _values("2.2.0"), [_rev(1, "superseded", _values("2.1.0"), "Install complete"),
                                    _rev(2, "superseded", _values("2.2.0"), "Upgrade complete"),
                                    _rev(3, "deployed", _values("2.2.0"), "Upgrade complete"),
                                    _rev(4, "pending-upgrade", _values(), "Preparing upgrade")],
          {f"{CHART}/values-release.yaml": "replicaCount: 3\nimage:\n  tag: 2.3.0\n"})


mk("helm", "helm-pending-upgrade", "medium", "Every Deployment Fails: Another Operation Is in Progress",
   ticket="A pipeline job was cancelled in the middle of upgrading the shop release. Since then every upgrade is refused. No other job is "
          "running. Unblock the release and ship image 2.3.0 with 3 replicas, as set in values-release.yaml in the chart directory.",
   symptom="helm upgrade: another operation (install/upgrade/rollback) is in progress.",
   hints=["helm history shop shows the revision that never finished.", "A release left pending has to be moved to a finished revision first.",
          "Roll back to the last revision that was deployed.", "Then upgrade again with the release's values file; values.yaml is still at the old tag.",
          "helm rollback shop 3; helm upgrade shop /opt/charts/shop -f /opt/charts/shop/values-release.yaml"],
   setup=_stuck_setup,
   tasks=[("The release is no longer pending", _settled),
          ("Image 2.3.0 is running", lambda s: (_latest(s)["status"] == "deployed" and _latest(s)["values"]["image"]["tag"] == "2.3.0", "2.3.0 is not deployed")),
          ("It runs 3 replicas", lambda s: (_latest(s)["status"] == "deployed" and _latest(s)["values"]["replicaCount"] == 3
                                           and _latest(s)["values"]["image"]["tag"] == "2.3.0", "3 replicas of 2.3.0 are not deployed"))],
   keep=("The release history is kept", lambda s: _history_kept(s, 4)),
   fix=["helm history shop", "helm rollback shop 3", "helm upgrade shop /opt/charts/shop -f /opt/charts/shop/values-release.yaml"],
   partial=[["helm rollback shop 3"], ["helm upgrade shop /opt/charts/shop -f /opt/charts/shop/values-release.yaml"],
            ["helm rollback shop 3", "helm upgrade shop /opt/charts/shop"]],
   damage=[["helm uninstall shop"]], limits=HELM_LIMITS, learn=["Pending release states"])


# 4: password in values
def _secret_setup(state):
    # SIMULATED-CREDENTIAL: invented password of the invented shop database
    values = _values(database={"host": "db1", "password": "Sh0p-Db-2026", "existingSecret": ""})
    _helm(state, values, [_rev(1, "deployed", values, "Install complete")],
          {f"{CHART}/README.md": "Set database.existingSecret to the name of a Secret that holds the password; leave database.password empty.\n"
                                 "The platform team already created the Secret shop-db.\n"})


def _no_password(values: dict) -> bool:
    return not (values.get("database") or {}).get("password")


mk("helm", "helm-password-in-values", "medium", "The Database Password Sits in the Chart's Values File",
   ticket="A review found the database password of the shop chart in values.yaml, and therefore in every release revision anyone can read "
          "with helm get values. Move the release to the existing Secret shop-db and take the password out of the chart.",
   symptom="helm get values shop prints the database password.",
   hints=["helm get values shop shows what the release stores.", "Read the chart's README.md for how it takes a Secret.",
          "database.existingSecret names the Secret; database.password must be empty.", "Edit values.yaml, then upgrade so the running revision changes too.",
          "sed -i -e \"s/password: .*/password: ''/\" -e \"s/existingSecret: .*/existingSecret: shop-db/\" /opt/charts/shop/values.yaml; helm upgrade shop /opt/charts/shop"],
   setup=_secret_setup,
   tasks=[("values.yaml holds no password", lambda s: (_no_password(_file(s, "values.yaml")) and bool(_file(s, "values.yaml")), "a password is still in values.yaml")),
          ("The chart refers to the Secret shop-db", lambda s: ((_file(s, "values.yaml").get("database") or {}).get("existingSecret") == "shop-db", "existingSecret is not shop-db")),
          ("The running release stores no password and uses shop-db",
           lambda s: (_no_password(_live(s)["values"]) and (_live(s)["values"].get("database") or {}).get("existingSecret") == "shop-db",
                      "the running revision still stores the password"))],
   keep=("The image, replica count and database host are unchanged",
         lambda s: (_running(s, "2.3.0", 3)[0] and (_live(s)["values"].get("database") or {}).get("host") == "db1", "the release changed in other ways")),
   fix=["sed -i -e \"s/password: .*/password: ''/\" -e \"s/existingSecret: .*/existingSecret: shop-db/\" /opt/charts/shop/values.yaml",
        "helm upgrade shop /opt/charts/shop"],
   partial=[["helm upgrade shop /opt/charts/shop --set database.password='',database.existingSecret=shop-db"],
            ["sed -i -e \"s/password: .*/password: ''/\" /opt/charts/shop/values.yaml"]],
   damage=[["helm upgrade shop /opt/charts/shop --set replicaCount=1"]], limits=HELM_LIMITS, learn=["Keeping secrets out of chart values"])
