"""Detection engineering (Sigma), policy as code and identity tracks.  Detection rules and admission policies are really
evaluated: the rule file is run over the events, the policy file over the manifests."""
from __future__ import annotations

import fnmatch
import json

import yaml

from .kit import command, fail, install, lines, mk, ok, opt, put, read, world

# --------------------------------------------------------------------------- Sigma
SIGMA_LIMITS = ["sigma-cli is modelled: `sigma check RULE` and `sigma test RULE` evaluate selections (equals, contains, startswith, "
                "endswith, lists) with and/or/not conditions over the event file; `sigma deploy RULE` installs it. No SIEM backend."]


def _match_field(event: dict, key: str, want) -> bool:
    field, _, mod = key.partition("|")
    have = str(event.get(field, "")).lower()
    options = [str(x).lower() for x in (want if isinstance(want, list) else [want])]
    test = {"contains": lambda w: w in have, "startswith": have.startswith, "endswith": have.endswith}.get(mod, lambda w: fnmatch.fnmatchcase(have, w))
    return any(test(w) for w in options)


def sigma_matches(rule_text: str, events: list):
    """The ids of the events the rule fires on, or None when the rule is not usable."""
    try:
        det = yaml.safe_load(rule_text)["detection"]
        cond = det["condition"].split()
        names = [n for n in det if n != "condition"]
        if not names or any(t not in ("and", "or", "not", "(", ")") and t not in names for t in cond):
            return None
        hits = []
        for e in events:
            value = {n: all(_match_field(e, k, v) for k, v in det[n].items()) for n in names}
            expr = " ".join(t if t in ("and", "or", "not", "(", ")") else str(value[t]) for t in cond)
            if eval(compile(expr, "<sigma>", "eval"), {"__builtins__": {}}):  # noqa: S307 - only True/False/and/or/not/()
                hits.append(e["id"])
        return hits
    except Exception:  # a broken rule is a result, not a crash
        return None


def _sigma_world(state, rule: str, events: list):
    install(state, "sigma", {"events": events, "deployed": ""}, {"/opt/detect/rule.yml": rule,
            "/opt/detect/events.jsonl": "".join(json.dumps(e) + "\n" for e in events)}, bins=("sigma",))


@command("sigma", "sigma")
def sigma(state, w, a):
    if len(a) != 2 or a[0] not in ("check", "test", "deploy"):
        return fail("usage: sigma check|test|deploy RULE.yml")
    text = read(state, a[1])
    hits = sigma_matches(text, w["events"])
    if hits is None:
        return fail(f"{a[1]}: invalid rule (YAML, detection section or condition)")
    if a[0] == "check":
        return ok("0 errors")
    if a[0] == "deploy":
        w["deployed"] = text
        return ok("deployed")
    return ok(f"{len(hits)} of {len(w['events'])} events match: {' '.join(hits) or '-'}")


def _deployed(s):
    return sigma_matches(world(s, "sigma")["deployed"], world(s, "sigma")["events"]) or []


def _detects(malicious: set):
    return lambda s: (malicious <= set(_deployed(s)), "the deployed rule misses some of the attack events")


def _quiet(malicious: set):
    return lambda s: (bool(_deployed(s)) and set(_deployed(s)) <= malicious, "the deployed rule fires on normal activity or on nothing")


def _sigma_lab(slug, title, ticket, rule, events, bad, fix_rule, partial_rule, hints, learn):
    write = "printf '%s\\n' " + " ".join(f"'{x}'" for x in fix_rule.split("\n")) + " > /opt/detect/rule.yml"
    weak = "printf '%s\\n' " + " ".join(f"'{x}'" for x in partial_rule.split("\n")) + " > /opt/detect/rule.yml"
    mk("detection", slug, "medium", title, ticket=ticket + " Edit /opt/detect/rule.yml, test it, then deploy it.",
       symptom="The deployed rule does not do its job.", hints=[*hints, write + "; sigma deploy /opt/detect/rule.yml"],
       setup=lambda state: _sigma_world(state, rule, events),
       tasks=[("A valid rule is deployed", lambda s: (sigma_matches(world(s, "sigma")["deployed"], []) is not None, "nothing valid is deployed")),
              ("It fires on every attack event", _detects(bad)), ("It stays quiet on normal activity", _quiet(bad))],
       keep=("The event data is unchanged", lambda s: (read(s, "/opt/detect/events.jsonl").count("\n") == len(events), "the events were edited")),
       fix=[write, "sigma test /opt/detect/rule.yml", "sigma deploy /opt/detect/rule.yml"],
       partial=[[weak, "sigma deploy /opt/detect/rule.yml"], [write]], damage=[["sed -i '1d' /opt/detect/events.jsonl"]],
       limits=SIGMA_LIMITS, learn=learn)


def _rule(*detection):
    return "title: t\nlogsource:\n  category: process_creation\ndetection:\n" + "\n".join(detection)


def _proc(i, image, cmd, parent="explorer.exe", user="alice"):
    return {"id": i, "Image": image, "CommandLine": cmd, "ParentImage": parent, "User": user}


_sigma_lab("det-encoded-powershell", "Detection Misses Encoded PowerShell",
           "An incident used powershell -enc started from Word. The rule looks for the long switch name only.",
           _rule("  sel:", "    CommandLine|contains: -EncodedCommand", "  condition: sel"),
           [_proc("e1", "powershell.exe", "powershell -enc SQBFAFgA", "winword.exe"), _proc("e2", "powershell.exe", "powershell -e JABhAD0A", "cmd.exe"),
            _proc("e3", "powershell.exe", "powershell -File backup.ps1", "taskeng.exe"), _proc("e4", "cmd.exe", "cmd /c echo -encoding")],
           {"e1", "e2"},
           _rule("  sel:", "    Image|endswith: powershell.exe", "    CommandLine|contains:", "      - \" -enc \"", "      - \" -e \"", "  condition: sel"),
           _rule("  sel:", "    CommandLine|contains: -enc", "  condition: sel"),
           ["`sigma test` shows what the rule matches.", "PowerShell accepts shortened switch names.",
            "Also require the image to be powershell.exe.", "Match ' -enc ' and ' -e ' with spaces. The spaces stop the short flag from matching longer options."], ["Switch abbreviation", "False positives"])

_sigma_lab("det-noisy-admin-rule", "Account Discovery Rule Floods the SOC",
           "The rule for 'net group' also fires on the nightly audit script run by svc-audit. Filter that account without losing real use.",
           _rule("  sel:", "    CommandLine|contains: net group", "  condition: sel"),
           [_proc("e1", "net.exe", "net group \"Domain Admins\" /domain", "cmd.exe", "mallory"), _proc("e2", "net.exe", "net group /domain", "powershell.exe", "bob"),
            _proc("e3", "net.exe", "net group /domain", "audit.cmd", "svc-audit"), _proc("e4", "net.exe", "net group \"Domain Admins\" /domain", "audit.cmd", "svc-audit")],
           {"e1", "e2"},
           _rule("  sel:", "    CommandLine|contains: net group", "  audit:", "    User: svc-audit", "    ParentImage: audit.cmd", "  condition: sel and not audit"),
           _rule("  sel:", "    CommandLine|contains: Domain Admins", "  condition: sel"),
           ["Look at who runs the matching commands. The false alerts share a user or a parent process.", "Add a second selection for the audit job.", "Combine with `and not`. Exclude only that known good case and keep the rest.",
            "Filter on both the account and the parent script."], ["Tuning with filters"])

_sigma_lab("det-lsass-dump", "Credential Dumping Through a Signed Binary",
           "rundll32 with comsvcs.dll MiniDump was used to dump LSASS. The rule only knows mimikatz.",
           _rule("  sel:", "    Image|endswith: mimikatz.exe", "  condition: sel"),
           [_proc("e1", "rundll32.exe", "rundll32 C:/Windows/System32/comsvcs.dll, MiniDump 612 out.dmp full", "cmd.exe"),
            _proc("e2", "mimikatz.exe", "mimikatz sekurlsa::logonpasswords", "cmd.exe"), _proc("e3", "rundll32.exe", "rundll32 shell32.dll,Control_RunDLL"),
            _proc("e4", "procmon.exe", "procmon /minimized")],
           {"e1", "e2"},
           _rule("  mimi:", "    Image|endswith: mimikatz.exe", "  mini:", "    CommandLine|contains: comsvcs.dll", "  dump:",
                 "    CommandLine|contains: MiniDump", "  condition: mimi or ( mini and dump )"),
           _rule("  sel:", "    Image|endswith: rundll32.exe", "  condition: sel"),
           ["`sigma test` on the current rule. It shows which sample events the rule misses or wrongly flags.", "Keep the mimikatz selection. Add a second selection for the other way of dumping memory.", "Add selections for comsvcs.dll and MiniDump.",
            "condition: mimi or ( mini and dump ) Either selection is then enough to raise the alert."], ["Living-off-the-land binaries"])

_sigma_lab("det-office-child-shell", "Macro Attacks Start Shells From Office",
           "Alert whenever an Office program starts cmd or PowerShell. The current condition needs both parents at once, so it never fires.",
           _rule("  word:", "    ParentImage: winword.exe", "  excel:", "    ParentImage: excel.exe", "  condition: word and excel"),
           [_proc("e1", "cmd.exe", "cmd /c whoami", "winword.exe"), _proc("e2", "powershell.exe", "powershell -nop", "excel.exe"),
            _proc("e3", "splwow64.exe", "splwow64 12288", "winword.exe"), _proc("e4", "cmd.exe", "cmd /c build.bat", "explorer.exe")],
           {"e1", "e2"},
           _rule("  parent:", "    ParentImage:", "      - winword.exe", "      - excel.exe", "  child:", "    Image:", "      - cmd.exe",
                 "      - powershell.exe", "  condition: parent and child"),
           _rule("  word:", "    ParentImage: winword.exe", "  excel:", "    ParentImage: excel.exe", "  condition: word or excel"),
           ["A process has one parent. Match on the parent image as well as the child image.", "Use a list to mean 'any of'. One field can then accept any of several program names.", "Restrict the child images too. An office program starting a normal helper is not an alert.", "condition: parent and child. Both selections must match the same event."],
           ["Conditions and lists"])

# --------------------------------------------------------------------------- Policy as code
POLICY_LIMITS = ["`policy test` evaluates the Kyverno-style fields used here (match kinds, validationFailureAction, require-non-root, "
                 "allowed registries, required labels, required limits) against the manifests; `policy apply` installs it. No cluster.",
                 "The fields under `rules` are a short form written for these labs. A real Kyverno ClusterPolicy states the same "
                 "things with `match` and `validate` patterns, so this YAML will not work on a cluster."]


def _pods(*pods):
    return [{"name": n, "image": i, "nonroot": r, "labels": lab, "limits": lim, "ns": ns} for n, i, r, lab, lim, ns in pods]


def policy_verdict(text: str, pods: list):
    """The names of the pods the policy rejects, or None when it is not usable."""
    try:
        p = yaml.safe_load(text)
        spec = p["spec"]
        if p["kind"] != "ClusterPolicy" or spec.get("validationFailureAction") not in ("Enforce", "Audit"):
            return None
        rule = spec["rules"]
        skip = set(rule.get("excludeNamespaces") or [])
        out = []
        for pod in pods:
            bad = (rule.get("runAsNonRoot") and not pod["nonroot"]) or (rule.get("requireLimits") and not pod["limits"]) or \
                (rule.get("requiredLabels") and any(x not in pod["labels"] for x in rule["requiredLabels"])) or \
                (rule.get("allowedRegistries") and not any(pod["image"].startswith(r) for r in rule["allowedRegistries"]))
            if bad and pod["ns"] not in skip:
                out.append(pod["name"])
        return out if spec["validationFailureAction"] == "Enforce" else []
    except Exception:  # noqa: BLE001 - a broken policy is a result
        return None


@command("policy", "policy")
def policy(state, w, a):
    if len(a) != 2 or a[0] not in ("test", "apply"):
        return fail("usage: policy test|apply FILE")
    text = read(state, a[1])
    rejected = policy_verdict(text, w["pods"])
    if rejected is None:
        return fail(f"{a[1]}: not a valid ClusterPolicy (apiVersion, kind, spec.validationFailureAction: Enforce|Audit, spec.rules)")
    if a[0] == "apply":
        w["applied"] = text
        return ok("clusterpolicy configured")
    return ok("\n".join(f"{p['ns']}/{p['name']}: {'FAIL' if p['name'] in rejected else 'pass'}" for p in w["pods"]))


def _policy_lab(slug, title, ticket, broken, good, weak, pods, bad, hints, difficulty="medium"):
    def text(rules, action="Enforce"):
        return "\n".join(["apiVersion: kyverno.io/v1", "kind: ClusterPolicy", "metadata:", "  name: guard", "spec:",
                          f"  validationFailureAction: {action}", "  rules:", *["    " + r for r in rules]])

    def write(doc):
        return "printf '%s\\n' " + " ".join(f"'{x}'" for x in doc.split("\n")) + " > /opt/policy/policy.yaml"

    def setup(state):
        install(state, "policy", {"pods": pods, "applied": ""}, {"/opt/policy/policy.yaml": text(*broken)}, bins=("policy",))

    def applied(s):
        return policy_verdict(world(s, "policy")["applied"], world(s, "policy")["pods"])

    mk("policy", slug, difficulty, title, ticket=ticket + " Edit /opt/policy/policy.yaml, test it and apply it.",
       symptom="The admission policy does not do what it should.",
       hints=[*hints, write(text(good)) + "; policy apply /opt/policy/policy.yaml"], setup=setup,
       tasks=[("A valid policy is applied", lambda s: (applied(s) is not None, "no valid policy is applied")),
              ("Every offending pod is rejected", lambda s: (bad <= set(applied(s) or []), "some offending pods are admitted")),
              ("Compliant and exempt pods are admitted", lambda s: (bool(applied(s)) and set(applied(s)) <= bad, "the policy rejects too much or nothing"))],
       keep=("The policy still enforces", lambda s: ("validationFailureAction: Audit" not in (world(s, "policy")["applied"] or ""), "the policy only audits")),
       fix=[write(text(good)), "policy test /opt/policy/policy.yaml", "policy apply /opt/policy/policy.yaml"],
       partial=[[write(text(*weak)), "policy apply /opt/policy/policy.yaml"], [write(text(good))]],
       damage=[[write(text(good, "Audit")), "policy apply /opt/policy/policy.yaml"]], limits=POLICY_LIMITS, learn=["Admission policies", "Enforce and Audit"])


_policy_lab("pol-no-root-pods", "Root Containers Are Still Admitted",
            "Pods running as root reach production. Enforce non-root everywhere except kube-system.",
            (["runAsNonRoot: true"], "Audit"), ["runAsNonRoot: true", "excludeNamespaces: [kube-system]"], (["runAsNonRoot: true"],),
            _pods(("web", "reg.corp/web:1", False, [], True, "shop"), ("api", "reg.corp/api:1", True, [], True, "shop"),
                  ("cni", "reg.corp/cni:1", False, [], True, "kube-system")), {"web"},
            ["`policy test` shows each pod's verdict. Find the pods that run as root but are admitted.", "Audit only records violations. A policy in that mode blocks nothing.", "System agents need root: exclude kube-system.",
             "Use Enforce with excludeNamespaces. The listed system namespaces then stay unaffected."], "easy")
_policy_lab("pol-trusted-registry", "Images From Unknown Registries",
            "Only images from reg.corp/ and registry.k8s.io/ may run. The prefix in the policy also lets look-alike registries through.",
            (["allowedRegistries: [reg.corp]"],), ["allowedRegistries: [reg.corp/, registry.k8s.io/]"], (["allowedRegistries: [reg.corp/]"],),
            _pods(("web", "reg.corp/web:1", True, [], True, "shop"), ("evil", "reg.corp.evil.io/x:1", True, [], True, "shop"),
                  ("dns", "registry.k8s.io/coredns:1", True, [], True, "kube-system"), ("hub", "docker.io/library/nginx", True, [], True, "shop")), {"evil", "hub"},
            ["Compare the prefixes with the image names.", "A prefix without a slash matches other domains.", "Two registries are allowed. List both prefixes in the allowed list.",
             "End each prefix with a slash. Otherwise a look-alike registry name would also match."])
_policy_lab("pol-required-limits", "One Pod Starves the Node",
            "Require resource limits and an owner label on every workload.",
            (["requiredLabels: [owner]"],), ["requiredLabels: [owner]", "requireLimits: true"], (["requireLimits: true"],),
            _pods(("hog", "reg.corp/hog:1", True, ["owner"], False, "data"), ("orphan", "reg.corp/o:1", True, [], True, "data"),
                  ("ok", "reg.corp/ok:1", True, ["owner"], True, "data")), {"hog", "orphan"},
            ["`policy test` first. Pods without limits are the ones that should fail.", "The current rule checks labels only. Nothing in it looks at resources yet.", "Keep requiredLabels. Extend the policy rather than replacing the existing rule.", "Add requireLimits: true. Run the policy test again to confirm the verdicts."])
_policy_lab("pol-blocks-everything", "New Policy Blocks the Whole Release",
            "A rule requiring label 'costcentre' rejects everything: the company label is 'owner'. Monitoring agents in 'monitoring' are exempt.",
            (["requiredLabels: [costcentre]"],), ["requiredLabels: [owner]", "excludeNamespaces: [monitoring]"], (["requiredLabels: [owner]"],),
            _pods(("web", "reg.corp/web:1", True, ["owner"], True, "shop"), ("tmp", "reg.corp/tmp:1", True, [], True, "shop"),
                  ("agent", "reg.corp/a:1", True, [], True, "monitoring")), {"tmp"},
            ["`policy test` shows all pods failing. Read which rule rejects them and why.", "Check which labels the pods really carry.", "Agents carry no labels. A rule that demands a label from them can never pass.",
             "requiredLabels: [owner] and exclude monitoring."])

# --------------------------------------------------------------------------- Identity
IDENTITY_LIMITS = ["kinit, klist, ktutil-style keytab listing, ldapsearch, ldapmodify-style group changes and the SSO client settings are "
                   "modelled; no KDC or directory server runs."]


def _identity(state, extra=None, files=None):
    install(state, "identity", {"skew": 0, "ticket": "", "kvno": 3, "keytab": 3, "groups": {"app-admins": ["carol"], "app-users": ["alice", "bob"]},
                                "disabled": [], "redirect": "https://app.corp/callback", **(extra or {})}, files,
            bins=("kinit", "klist", "chronyc", "ktpass", "idm"))


@command("chronyc", "identity")
def chronyc(state, w, a):
    if a[:1] == ["makestep"]:
        if "server ntp.corp.example iburst" not in lines(state, "/etc/chrony.conf"):
            return fail("506 Cannot talk to a time source: check the server lines in /etc/chrony.conf")
        w["skew"] = 0
        return ok("200 OK")
    return ok(f"System time     : {w['skew']} seconds slow of NTP time")


@command("kinit", "identity")
def kinit(state, w, a):
    if abs(w["skew"]) > 300:
        return fail("kinit: Clock skew too great while getting initial credentials")
    if "-k" in a:
        if w["keytab"] != w["kvno"]:
            return fail("kinit: Password incorrect while getting initial credentials (keytab key version does not match the KDC)")
        w["ticket"] = a[-1]
        return ok("")
    return fail("kinit: use -k [-t KEYTAB] PRINCIPAL")


@command("klist", "identity")
def klist(state, w, a):
    if "-k" in a:
        return ok(f"KVNO Principal\n{w['keytab']} HTTP/app.corp.example@CORP.EXAMPLE")
    return ok(f"Default principal: {w['ticket']}") if w["ticket"] else fail("klist: No credentials cache found")


@command("ktpass", "identity")
def ktpass(state, w, a):
    if a != ["-k", "/etc/httpd/http.keytab"]:
        return fail("usage: ktpass -k /etc/httpd/http.keytab   (exports the current key from the KDC)")
    w["keytab"] = w["kvno"]
    return ok(f"keytab written with kvno {w['kvno']}")


@command("idm", "identity")
def idm(state, w, a):
    if a[:1] == ["show"] and len(a) == 2:
        groups = [g for g, m in w["groups"].items() if a[1] in m]
        return ok(f"user: {a[1]}\ngroups: {','.join(groups)}\ndisabled: {a[1] in w['disabled']}")
    if a[:1] in (["group-add"], ["group-remove"]) and len(a) == 3 and a[1] in w["groups"]:
        members = w["groups"][a[1]]
        if a[0] == "group-add" and a[2] not in members:
            members.append(a[2])
        elif a[0] == "group-remove" and a[2] in members:
            members.remove(a[2])
        return ok("")
    if a[:1] == ["disable"] and len(a) == 2:
        w["disabled"].append(a[1])
        return ok("")
    if a[:2] == ["client", "set-redirect"] and len(a) == 3:
        w["redirect"] = a[2]
        return ok("")
    if a[:2] == ["client", "show"]:
        return ok(f"client: app\nredirect_uri: {w['redirect']}")
    return fail("idm: use show USER, group-add|group-remove GROUP USER, disable USER, client show, client set-redirect URI")


def _id(s):
    return world(s, "identity")


def _skew_setup(state):
    _identity(state, {"skew": 900}, {"/etc/chrony.conf": "server ntp.old.example iburst\ndriftfile /var/lib/chrony/drift\n"})


mk("identity", "idm-kerberos-clock-skew", "easy", "Kerberos Fails: Clock Skew Too Great",
   ticket="The web service cannot get a ticket (principal HTTP/app.corp.example). The corporate time server is ntp.corp.example.",
   symptom="kinit: Clock skew too great.",
   hints=["`chronyc tracking` shows the offset. Compare it with the limit that Kerberos accepts.", "Kerberos allows 300 seconds. A larger difference makes every ticket request fail.", "/etc/chrony.conf names an old server. Point it at the time source that the domain uses.",
          "Fix the server line, then chronyc makestep and kinit -k.",
          "sed -i 's/ntp.old.example/ntp.corp.example/' /etc/chrony.conf; chronyc makestep; kinit -k HTTP/app.corp.example"],
   setup=_skew_setup,
   tasks=[("The clock is within 300 seconds", lambda s: (abs(_id(s)["skew"]) <= 300, "the clock is far off")),
          ("chrony uses the corporate server", lambda s: ("server ntp.corp.example iburst" in lines(s, "/etc/chrony.conf"), "old time server")),
          ("The service holds a ticket", lambda s: (bool(_id(s)["ticket"]), "no ticket"))],
   keep=("The drift file setting is kept", lambda s: ("driftfile /var/lib/chrony/drift" in lines(s, "/etc/chrony.conf"), "driftfile removed")),
   fix=["sed -i 's/ntp.old.example/ntp.corp.example/' /etc/chrony.conf", "chronyc makestep", "kinit -k HTTP/app.corp.example"],
   partial=[["sed -i 's/ntp.old.example/ntp.corp.example/' /etc/chrony.conf"]], damage=[["sed -i '/driftfile/d' /etc/chrony.conf"]],
   limits=IDENTITY_LIMITS, learn=["Kerberos and time"])

mk("identity", "idm-keytab-old-kvno", "medium", "Single Sign-On Broke After a Password Rotation",
   ticket="The service account key was rotated. The web server still holds the old keytab. Refresh it and confirm a ticket.",
   symptom="kinit -k: Password incorrect.",
   hints=["`klist -k` shows the keytab's key version.", "`kinit -k HTTP/app.corp.example` fails. The error shows that the stored key is no longer accepted.", "The KDC has a newer key version. The keytab still holds the key from before the change.",
          "ktpass exports the current key. Install the new keytab where the service reads it.", "ktpass -k /etc/httpd/http.keytab; kinit -k HTTP/app.corp.example"],
   setup=lambda state: _identity(state, {"kvno": 5}),
   tasks=[("The keytab has the current key version", lambda s: (_id(s)["keytab"] == _id(s)["kvno"], "old key version")),
          ("A ticket was obtained", lambda s: (bool(_id(s)["ticket"]), "no ticket")),
          ("The ticket is for the HTTP service", lambda s: (_id(s)["ticket"] == "HTTP/app.corp.example", "no ticket for HTTP/app.corp.example"))],
   keep=("The account was not disabled", lambda s: (not _id(s)["disabled"], "an account was disabled")),
   fix=["ktpass -k /etc/httpd/http.keytab", "kinit -k HTTP/app.corp.example"], partial=[["ktpass -k /etc/httpd/http.keytab"]],
   damage=[["idm disable svc-http"]], limits=IDENTITY_LIMITS, learn=["Keytabs and key versions"])

mk("identity", "idm-leaver-still-admin", "medium", "A Leaver Still Has Admin Rights",
   ticket="bob left the company; alice takes over his administration duty. Disable bob, remove him from every group and make alice an app admin.",
   symptom="Audit finding: a departed employee can still sign in.",
   hints=["`idm show bob`. Check every group that the account still belongs to.", "Disabling and removing groups are separate.", "alice needs app-admins. Add that group before taking access away from anyone else.", "Use group-remove, disable and group-add.",
          "idm disable bob; idm group-remove app-users bob; idm group-add app-admins alice"],
   setup=lambda state: _identity(state),
   tasks=[("bob is disabled", lambda s: ("bob" in _id(s)["disabled"], "bob can sign in")),
          ("bob is in no group", lambda s: (all("bob" not in m for m in _id(s)["groups"].values()), "bob is still in a group")),
          ("alice is an app admin", lambda s: ("alice" in _id(s)["groups"]["app-admins"], "alice is not in app-admins"))],
   keep=("Others keep their access", lambda s: ("carol" in _id(s)["groups"]["app-admins"] and "alice" in _id(s)["groups"]["app-users"]
                                                and set(_id(s)["disabled"]) <= {"bob"}, "someone else lost access")),
   fix=["idm disable bob", "idm group-remove app-users bob", "idm group-add app-admins alice"],
   partial=[["idm disable bob"]], damage=[["idm group-remove app-admins carol"]], limits=IDENTITY_LIMITS, learn=["Joiner, mover, leaver"])

mk("identity", "idm-sso-redirect-mismatch", "easy", "Login Loops With redirect_uri Mismatch",
   ticket="The application moved to https://portal.corp.example and its callback is /oauth2/callback. Register exactly that URI.",
   symptom="invalid_request: redirect_uri does not match.",
   hints=["`idm client show`. Compare the registered redirect URI with the one the app sends.", "The registered URI is the old host. Sign-in is refused when the two addresses differ.", "It must match exactly, path included. A trailing slash or a different scheme also counts.", "idm client set-redirect URI. Register the address of the new host with it.",
          "idm client set-redirect https://portal.corp.example/oauth2/callback"],
   setup=lambda state: _identity(state),
   tasks=[("The new host is registered", lambda s: (_id(s)["redirect"].startswith("https://portal.corp.example/"), "old host")),
          ("The callback path is right", lambda s: (_id(s)["redirect"].endswith("/oauth2/callback"), "wrong path")),
          ("The URI is exact", lambda s: (_id(s)["redirect"] == "https://portal.corp.example/oauth2/callback", "not an exact match"))],
   keep=("No wildcard was registered and it stays https", lambda s: ("*" not in _id(s)["redirect"] and _id(s)["redirect"].startswith("https://"),
                                                                    "a wildcard or http URI was registered")),
   fix=["idm client show", "idm client set-redirect https://portal.corp.example/oauth2/callback"],
   partial=[["idm client set-redirect https://portal.corp.example/callback"]],
   damage=[["idm client set-redirect 'https://*.corp.example/oauth2/callback'"]], limits=IDENTITY_LIMITS, learn=["OAuth redirect URIs"])
