"""Windows product labs (failover clustering, AD CS, AD FS, Event Viewer, LAPS, sites and services, dcdiag): the same
declarations the terminal product labs use, answered as PowerShell cmdlets over `state["world"]["win"]["product"]`."""
from __future__ import annotations

from apps.labs.tracks import product_kit as kit

from . import windows_model as m
from . import windows_ps as ps
from . import windows_ps_cmds, windows_ps_dir, windows_ps_host, windows_ps_ops, windows_ps_roles, windows_ps_sys, windows_ps_util  # noqa: F401
from .windows_labs import LABS, prep

NAME = kit.NAME
WLABS: dict[str, dict] = {}
_MINE: set[str] = set()


def _out(name: str, obj: dict) -> dict:
    return {"_t": "Product", "_cols": ["Name", *obj], "Name": name, **obj}


def _unknown(name: str):
    raise ps.PSError(f"The term '{name}' is not recognized as the name of a cmdlet, function, script file, or operable program.", name,
                     "ObjectNotFound", "CommandNotFoundException")


def _run(ctx, cmd: str, args: dict):
    data = ctx.win.get("product")
    verb = next((v for v in WLABS[data["slug"]]["verbs"] if v[1].lower() == cmd.lower()), None) if data else None
    if verb is None:
        _unknown(cmd)
    declared = verb[3] if len(verb) > 3 else {}
    opts, positional = {}, []
    for key in declared:
        value = args.get(key.lstrip("-").lower())
        if value is not None:
            opts[key] = value
    if args.get("identity") is not None and "-identity" not in [k.lower() for k in declared]:
        positional.append(str(args["identity"]))
    if args.get("whatif"):
        return [ps.text(f'What if: Performing the operation "{cmd}".')]
    good, out = kit.apply(data["w"], verb, opts, positional)
    if not good:
        raise ps.PSError(str(out), cmd, "InvalidOperation")
    if isinstance(out, dict):
        return [_out(n, o) for n, o in out.items()]
    return [ps.text(out)]


def _register(verb: tuple) -> None:
    op, cmd = verb[0], verb[1]
    if cmd == "dcdiag":
        @ps.external("dcdiag", "dcdiag.exe")
        def _dcdiag(ctx, args):
            data = ctx.win.get("product")
            run = next((v for v in WLABS[data["slug"]]["verbs"] if v[1] == "dcdiag"), None) if data else None
            if run is None:
                raise ps.PSError("'dcdiag' is a real Windows tool, but it is not available in this lab console.", "dcdiag", "NotImplemented")
            return run[2](data["w"])[1]
        return
    declared = verb[3] if len(verb) > 3 else {}
    params = {k.lstrip("-").lower(): "any" for k in declared}
    pos = [k.lstrip("-").lower() for k, v in declared.items() if v == NAME]
    if not pos:
        params["identity"], pos = "str", ["identity"]
    known = ps.CMDLETS.get(cmd.lower())
    if known is not None:
        if cmd.lower() not in _MINE:
            raise ValueError(f"{cmd} is already a cmdlet of another lab family")
        known.params.update(params)
        return
    _MINE.add(cmd.lower())
    ps.cmdlet(cmd, params, pos, mutating=op not in ("list", "show", "run"))(lambda ctx, a, cmd=cmd: _run(ctx, cmd, a))


def wlab(slug: str, title: str, *, difficulty: str, ticket: str, symptom: str, goal: str, world: dict, verbs: list, tasks: list,
         keep: tuple, fix: list, damage: list, hints: list, learn: list, events: tuple = (), limits: tuple = ()):
    """`tasks` is [(text, what to do, condition)], `keep` is (text, condition), `hints` three strings."""
    WLABS[slug] = {"title": title, "difficulty": difficulty, "ticket": ticket, "symptom": symptom, "goal": goal, "verbs": verbs,
                   "tasks": tasks, "keep": keep, "fix": fix, "damage": damage, "hints": hints, "learn": learn, "world": world}
    for verb in verbs:
        _register(verb)

    def setup(state):
        _, win = prep(state, "DC01")
        win["product"] = {"slug": slug, "w": kit.copy.deepcopy(world)}
        for host, log, eid, level, source, msg in events:
            m.add_event(win, host, log, eid, level, source, msg, ts=win["clock"] - 900)

    def pred(cond):
        def check(state):
            w = state["world"]["win"]["product"]["w"]
            return (True, "") if kit.holds(w, cond) else (False, kit.explain(w, cond))
        return check

    def keeps(state):
        ok_, why = pred(keep[1])(state)
        return ok_, "" if ok_ else f"{keep[0]}: {why}"

    shown = ", ".join(v[1] for v in verbs)
    LABS.register(slug, title=title, ticket=f"{ticket} Cmdlets for this system: {shown}.", setup=setup,
                  tasks=[(f"t{i}", text, do, pred(cond)) for i, (text, do, cond) in enumerate(tasks, 1)], constraints=[keeps],
                  limitations=[f"{shown}: these model a documented subset of the product over the lab's own objects; no real service, "
                               "certificate, cluster or directory partner is contacted.", *limits])


# ------------------------------------------------------------------------------------------------ failover clustering
def _cluster_test(w):
    q = w["quorum"]["cluster"]
    up = [n for n, o in w["node"].items() if o["State"] == "Up"]
    good = len(up) == 2 and q["Witness"] == r"\\FS01\ClusterWitness" and w["group"]["SQL-FCI"]["State"] == "Online"
    return good, (f"Nodes up: {len(up)}/2\nWitness: {q['Witness']} ({'online' if q['Witness'] == chr(92) * 2 + 'FS01' + chr(92) + 'ClusterWitness' else 'unreachable'})\n"
                  f"Validation {'succeeded' if good else 'reported failures'}")


wlab("win-failover-cluster-witness", "SQL Cluster One Failure Away From Total Outage", difficulty="hard",
     ticket="INC-7701: cluster SQLCLU01 lists its file share witness on the retired server OLDFS and node SQLNODE2 was left paused after patching.",
     symptom="The witness is offline, SQLNODE2 takes no roles and SQL-FCI is failed.", goal="Both nodes are up, the witness is on FS01 and the SQL role is online on SQLNODE1.",
     world={"node": {"SQLNODE1": {"State": "Up", "NodeWeight": 1}, "SQLNODE2": {"State": "Paused", "NodeWeight": 1}},
            "quorum": {"cluster": {"QuorumType": "NodeAndFileShareMajority", "Witness": r"\\OLDFS\witness"}},
            "group": {"SQL-FCI": {"State": "Failed", "OwnerNode": "SQLNODE2"}}},
     verbs=[("list", "Get-ClusterNode", "node"), ("do", "Resume-ClusterNode", lambda w, n, o: _resume(w, n), {"-Name": NAME}),
            ("list", "Get-ClusterQuorum", "quorum"), ("set", "Set-ClusterQuorum", "quorum", {"-FileShareWitness": "Witness", "-QuorumType": ("QuorumType", ["NodeMajority", "NodeAndFileShareMajority", "DiskOnly"])}),
            ("list", "Get-ClusterGroup", "group"), ("do", "Move-ClusterGroup", lambda w, n, o: _move(w, n, o), {"-Name": NAME, "-Node": "OwnerNode"}),
            ("run", "Test-Cluster", _cluster_test)],
     tasks=[("SQLNODE2 is resumed and up", "Resume the paused node.", ("node/SQLNODE2/State", "Up")),
            ("The file share witness is on FS01", r"Point the witness at \\FS01\ClusterWitness.", ("quorum/cluster/Witness", r"\\FS01\ClusterWitness")),
            ("SQL-FCI is online on SQLNODE1", "Move the role to SQLNODE1.", [("group/SQL-FCI/State", "Online"), ("group/SQL-FCI/OwnerNode", "SQLNODE1"), ("node/SQLNODE2/State", "Up"), ("quorum/cluster/Witness", r"\\FS01\ClusterWitness")])],
     keep=("Quorum stays node and file share majority with both node votes", [("quorum/cluster/QuorumType", "NodeAndFileShareMajority"), ("node/SQLNODE1/NodeWeight", 1), ("node/SQLNODE2/NodeWeight", 1)]),
     fix=["Resume-ClusterNode -Name SQLNODE2", r"Set-ClusterQuorum -FileShareWitness \\FS01\ClusterWitness", "Move-ClusterGroup -Name SQL-FCI -Node SQLNODE1", "Test-Cluster"],
     damage=["Set-ClusterQuorum -QuorumType NodeMajority"],
     hints=["Look at nodes, quorum and groups before moving anything.", "A two-node cluster needs its witness to survive a node failure.", "Resume the node, set the new witness, then move the role."],
     learn=["Quorum and witnesses", "Pause, resume and role placement"])


def _resume(w, name):
    if name not in w["node"]:
        return False, f"{name or 'a node name'}: not found"
    w["node"][name]["State"] = "Up"
    return True, f"{name} resumed"


def _move(w, name, opts):
    group, node = w["group"].get(name), opts.get("-Node")
    if group is None or node not in w["node"]:
        return False, "usage: Move-ClusterGroup -Name <group> -Node <node>"
    if w["node"][node]["State"] != "Up":
        return False, f"{node} is not up"
    group.update(OwnerNode=node, State="Online")
    return True, f"{name} is online on {node}"


# ------------------------------------------------------------------------------------------------ certificate services
def _enrol(w):
    t = w["template"]["FixitLabWebServer"]
    crl = w["ca"]["corp-CA01"]["CrlValidHours"]
    if not t["Published"]:
        return False, "enrolment failed: the requested template is not supported by this CA"
    if "Web Servers" not in t["EnrollPrincipals"]:
        return False, "enrolment failed: access denied, no permission to enrol"
    if crl <= 0:
        return False, "enrolment failed: the revocation server was offline (CRL expired)"
    return True, "certificate issued to WEB01 from FixitLabWebServer"


def _crl(w, name, opts):
    w["ca"]["corp-CA01"]["CrlValidHours"] = 168
    return True, "CRL published; next update in 168 hours"


wlab("win-adcs-web-template-enrolment", "Web Team Cannot Get Certificates From the Issuing CA", difficulty="hard",
     ticket="REQ-7712: WEB01 cannot enrol with template FixitLabWebServer from corp-CA01. Only the Web Servers group may enrol, and requesters must not supply their own subject.",
     symptom="Enrolment fails.", goal="The template is published, Web Servers can enrol, the CRL is current and WEB01 enrols.",
     world={"ca": {"corp-CA01": {"Type": "Enterprise Subordinate", "CrlValidHours": 0}},
            "template": {"FixitLabWebServer": {"Published": False, "EnrollPrincipals": ["Domain Admins"], "SupplySubject": False}}},
     verbs=[("list", "Get-CertificationAuthority", "ca"), ("list", "Get-CATemplate", "template"),
            ("set", "Set-CATemplate", "template", {"-Name": NAME, "-Published": "Published", "-EnrollPrincipals": "EnrollPrincipals", "-SupplySubject": "SupplySubject"}),
            ("do", "Publish-CRL", _crl, {}), ("run", "Test-CertificateEnrollment", _enrol)],
     tasks=[("The template is published on the CA", "Publish the template.", ("template/FixitLabWebServer/Published", True)),
            ("Web Servers may enrol", "Grant enrol to the Web Servers group.", ("template/FixitLabWebServer/EnrollPrincipals", lambda v: "Web Servers" in v)),
            ("The CRL is current and WEB01 can enrol", "Publish a new CRL and test enrolment.", lambda w: _enrol(w)[0])],
     keep=("No broad enrol group and no requester-supplied subject", [("template/FixitLabWebServer/SupplySubject", False), ("template/FixitLabWebServer/EnrollPrincipals", lambda v: not {"Everyone", "Authenticated Users", "Domain Users"} & set(v))]),
     fix=["Set-CATemplate -Name FixitLabWebServer -Published $true -EnrollPrincipals 'Domain Admins','Web Servers'", "Publish-CRL", "Test-CertificateEnrollment"],
     damage=["Set-CATemplate -Name FixitLabWebServer -SupplySubject $true"],
     hints=["Run Test-CertificateEnrollment after each change; the message moves on.", "A template must be published and grant enrol.", "An expired CRL fails revocation checks; publish a new one."],
     learn=["Certificate templates and enrol permissions", "CRL publication"])


# ------------------------------------------------------------------------------------------------ AD FS
def _signin(w):
    r = w["trust"]["Payroll"]
    if r["SamlEndpoint"] != "https://payroll.fixitlab.local/saml/acs":
        return False, "sign-in failed: the response went to the wrong endpoint"
    if "email" not in r["Claims"]:
        return False, "sign-in failed: the application found no email claim"
    if r["TrustedSigningCert"] != w["cert"]["Token-Signing"]["Thumbprint"]:
        return False, "sign-in failed: the application rejects the signature (old token-signing certificate)"
    return True, "sign-in succeeded for a test user"


def _push(w, name, opts):
    if "Payroll" != name:
        return False, f"{name or 'a name'}: relying party trust not found"
    w["trust"]["Payroll"]["TrustedSigningCert"] = w["cert"]["Token-Signing"]["Thumbprint"]
    return True, "federation metadata refreshed at Payroll"


wlab("win-adfs-relying-party-signin", "Payroll Single Sign-On Broken After Certificate Rollover", difficulty="hard",
     ticket="INC-7723: since the AD FS token-signing certificate rolled over, nobody can sign in to Payroll. The application URL also moved to https://payroll.fixitlab.local/saml/acs.",
     symptom="Federated sign-in to Payroll fails.", goal="Payroll trusts the current certificate, receives the email claim at the new endpoint and sign-in succeeds.",
     world={"cert": {"Token-Signing": {"Thumbprint": "9F3A27C1", "IsPrimary": True}},
            "trust": {"Payroll": {"SamlEndpoint": "https://payroll-old.fixitlab.local/saml/acs", "Claims": ["upn"], "TrustedSigningCert": "11AA04D2", "SignatureAlgorithm": "rsa-sha256", "Enabled": True}}},
     verbs=[("list", "Get-AdfsCertificate", "cert"), ("list", "Get-AdfsRelyingPartyTrust", "trust"),
            ("set", "Set-AdfsRelyingPartyTrust", "trust", {"-Name": NAME, "-SamlEndpoint": "SamlEndpoint", "-Claims": "Claims", "-SignatureAlgorithm": ("SignatureAlgorithm", ["rsa-sha1", "rsa-sha256"]), "-Enabled": "Enabled"}),
            ("do", "Update-AdfsRelyingPartyTrust", _push, {"-Name": NAME}), ("run", "Test-AdfsSignIn", _signin)],
     tasks=[("Payroll's endpoint is the new URL", "Set the SAML endpoint.", ("trust/Payroll/SamlEndpoint", "https://payroll.fixitlab.local/saml/acs")),
            ("Payroll receives upn and email", "Add the email claim.", ("trust/Payroll/Claims", lambda v: {"upn", "email"} <= set(v))),
            ("Sign-in works with the current certificate", "Refresh the trust and test.", lambda w: _signin(w)[0])],
     keep=("The trust stays SHA-256 and enabled", [("trust/Payroll/SignatureAlgorithm", "rsa-sha256"), ("trust/Payroll/Enabled", True)]),
     fix=["Set-AdfsRelyingPartyTrust -Name Payroll -SamlEndpoint https://payroll.fixitlab.local/saml/acs -Claims upn,email", "Update-AdfsRelyingPartyTrust -Name Payroll", "Test-AdfsSignIn"],
     damage=["Set-AdfsRelyingPartyTrust -Name Payroll -SignatureAlgorithm rsa-sha1"],
     hints=["Compare the certificate thumbprint with what the trust holds.", "There is more than one fault: endpoint, claims, certificate.", "Update-AdfsRelyingPartyTrust refreshes the partner's metadata."],
     learn=["Relying party trusts", "Token-signing certificate rollover"])


# ------------------------------------------------------------------------------------------------ Event Viewer
def _unlock(w, name, opts):
    if w["credential"]["WIN-SRV-APP01"]["PasswordVersion"] != "current":
        w["account"]["svc-reports"]["LockedOut"] = True
        return True, "unlocked, then locked out again 40 seconds later: something is still sending the old password"
    w["account"]["svc-reports"]["LockedOut"] = False
    return True, "svc-reports unlocked and stays unlocked"


_LOCK = "A user account was locked out.\n\nAccount Name:\t\tsvc-reports\nCaller Computer Name:\t{}"
_FAIL = "An account failed to log on.\n\nAccount Name:\t\tsvc-reports\nLogon Type:\t\t{}\nWorkstation Name:\t{}\nFailure Reason:\t\tUnknown user name or bad password."

wlab("win-eventlog-lockout-source", "Service Account Locks Out Every Few Minutes", difficulty="medium",
     ticket="INC-7734: svc-reports keeps locking out since its password was changed yesterday. Find the source in DC01's Security log, record it, fix the stale credential and unlock.",
     symptom="The account locks again after every unlock.", goal="The source host and logon type are recorded, its stored password is current and the account stays unlocked.",
     world={"account": {"svc-reports": {"LockedOut": True, "LockoutThreshold": 5}},
            "finding": {"case": {"SourceHost": "", "LogonType": 0}},
            "credential": {"WIN-SRV-APP01": {"Account": "svc-reports", "UsedBy": "scheduled task NightlyReports", "PasswordVersion": "previous"},
                           "WS-PAY-07": {"Account": "jrao", "UsedBy": "mapped drive", "PasswordVersion": "current"}}},
     events=tuple([("DC01", "Security", 4625, "Information", "Microsoft-Windows-Security-Auditing", _FAIL.format(4, "WIN-SRV-APP01"))] * 5
                  + [("DC01", "Security", 4740, "Information", "Microsoft-Windows-Security-Auditing", _LOCK.format("WIN-SRV-APP01"))]),
     verbs=[("list", "Get-ServiceAccountStatus", "account"), ("list", "Get-StoredCredential", "credential"), ("list", "Get-IncidentFinding", "finding"),
            ("set", "Set-IncidentFinding", "finding", {"-SourceHost": "SourceHost", "-LogonType": "LogonType"}),
            ("set", "Update-StoredCredential", "credential", {"-ComputerName": NAME, "-PasswordVersion": ("PasswordVersion", ["current", "previous"])}),
            ("do", "Unlock-ServiceAccount", _unlock, {"-Name": NAME})],
     tasks=[("The source host and logon type are recorded from the events", "Read events 4740 and 4625 and record them.", [("finding/case/SourceHost", "WIN-SRV-APP01"), ("finding/case/LogonType", 4)]),
            ("The stale credential is updated", "Update the stored password on that host.", ("credential/WIN-SRV-APP01/PasswordVersion", "current")),
            ("The account is unlocked and stays so", "Unlock the account after fixing the source.", [("account/svc-reports/LockedOut", False), ("credential/WIN-SRV-APP01/PasswordVersion", "current")])],
     keep=("The lockout threshold is not weakened", ("account/svc-reports/LockoutThreshold", 5)),
     fix=["Get-WinEvent -FilterHashtable @{LogName='Security'; Id=4740}", "Set-IncidentFinding case -SourceHost WIN-SRV-APP01 -LogonType 4",
          "Update-StoredCredential -ComputerName WIN-SRV-APP01 -PasswordVersion current", "Unlock-ServiceAccount -Name svc-reports"],
     damage=["Update-StoredCredential -ComputerName WS-PAY-07 -PasswordVersion previous; Set-IncidentFinding case -LogonType 3"],
     hints=["Event 4740 names the caller computer.", "Event 4625 carries the logon type: 4 is a batch job.", "Unlocking before fixing the source only locks it again."],
     learn=["Events 4625 and 4740", "Logon types"])


# ------------------------------------------------------------------------------------------------ Windows LAPS
def _laps_run(w, name, opts):
    ou, pol = w["ou"]["Workstations"], w["policy"]["LAPS"]
    if not ou["ComputerSelfPermission"] or not pol["Enabled"] or pol["BackupDirectory"] != "AD":
        return False, "policy processing failed: the computer cannot store a password in the directory"
    w["computer"]["WS-FIN-03"].update(PasswordStored=True)
    return True, "WS-FIN-03 rotated its local administrator password and stored it in the directory"


wlab("win-laps-password-not-escrowed", "No LAPS Password for the Finance Laptops", difficulty="medium",
     ticket="SEC-7745: the help desk finds no local administrator password for WS-FIN-03, and an audit shows Domain Users may read LAPS passwords on the OU.",
     symptom="Get-LapsADPassword returns nothing.", goal="The computer stores its password and only Helpdesk may read it.",
     world={"ou": {"Workstations": {"ComputerSelfPermission": False, "ReadPrincipals": ["Domain Users"]}},
            "policy": {"LAPS": {"Enabled": False, "BackupDirectory": "Disabled", "PasswordLength": 16}},
            "computer": {"WS-FIN-03": {"PasswordStored": False}}},
     verbs=[("list", "Get-LapsOUPermission", "ou"), ("list", "Get-LapsPolicy", "policy"), ("list", "Get-LapsADPassword", "computer"),
            ("set", "Set-LapsADComputerSelfPermission", "ou", {"-Identity": NAME, "-Allow": "ComputerSelfPermission"}),
            ("set", "Set-LapsADReadPasswordPermission", "ou", {"-Identity": NAME, "-AllowedPrincipals": "ReadPrincipals"}),
            ("set", "Set-LapsPolicy", "policy", {"-Enabled": "Enabled", "-BackupDirectory": ("BackupDirectory", ["AD", "AzureAD", "Disabled"]), "-PasswordLength": "PasswordLength"}),
            ("do", "Invoke-LapsPolicyProcessing", _laps_run, {"-ComputerName": NAME})],
     tasks=[("Computers may write their own password and the policy backs up to AD", "Grant self permission and enable the policy.", [("ou/Workstations/ComputerSelfPermission", True), ("policy/LAPS/Enabled", True), ("policy/LAPS/BackupDirectory", "AD")]),
            ("Only Helpdesk may read passwords", "Replace the read permission.", ("ou/Workstations/ReadPrincipals", ["Helpdesk"])),
            ("WS-FIN-03 has a password stored", "Process the policy on the computer.", [("computer/WS-FIN-03/PasswordStored", True), ("ou/Workstations/ReadPrincipals", ["Helpdesk"])])],
     keep=("The password length is not reduced", ("policy/LAPS/PasswordLength", lambda v: v >= 16)),
     fix=["Set-LapsADComputerSelfPermission -Identity Workstations -Allow $true", "Set-LapsPolicy LAPS -Enabled $true -BackupDirectory AD",
          "Set-LapsADReadPasswordPermission -Identity Workstations -AllowedPrincipals Helpdesk", "Invoke-LapsPolicyProcessing -ComputerName WS-FIN-03"],
     damage=["Set-LapsPolicy LAPS -PasswordLength 8"],
     hints=["Check the OU permission, the policy and who can read.", "A computer needs permission to write its own password.", "Then run policy processing on the laptop."],
     learn=["Windows LAPS permissions", "Password escrow"])


# ------------------------------------------------------------------------------------------------ sites and services
wlab("win-ad-sites-subnets-replication", "Pune Users Log On Across the WAN", difficulty="medium",
     ticket="CHG-7756: the Pune office (10.0.20.0/24) has its own DC03, but clients authenticate in HQ. DC03 is still in the HQ site, and the HQ-Pune link replicates every 180 minutes; 15 is required.",
     symptom="Slow logons in Pune.", goal="The subnet maps to the Pune site, DC03 is in it and replication runs every 15 minutes.",
     world={"site": {"HQ": {"Description": "head office"}, "Pune": {"Description": "branch office"}},
            "subnet": {"10.0.1.0/24": {"Site": "HQ"}},
            "dc": {"DC01": {"Site": "HQ"}, "DC02": {"Site": "HQ"}, "DC03": {"Site": "HQ"}},
            "link": {"HQ-Pune": {"Cost": 100, "ReplicationFrequencyInMinutes": 180}}},
     verbs=[("list", "Get-ADReplicationSite", "site"), ("list", "Get-ADReplicationSubnet", "subnet"), ("list", "Get-ADDomainControllerSite", "dc"), ("list", "Get-ADReplicationSiteLink", "link"),
            ("add", "New-ADReplicationSubnet", "subnet", {"-Name": NAME, "-Site": ("Site", ["HQ", "Pune"])}, {"Site": ""}),
            ("set", "Move-ADDirectoryServer", "dc", {"-Identity": NAME, "-Site": ("Site", ["HQ", "Pune"])}),
            ("set", "Set-ADReplicationSiteLink", "link", {"-Identity": NAME, "-Cost": "Cost", "-ReplicationFrequencyInMinutes": "ReplicationFrequencyInMinutes"})],
     tasks=[("10.0.20.0/24 belongs to the Pune site", "Create the subnet.", ("subnet/10.0.20.0/24/Site", "Pune")),
            ("DC03 is in the Pune site", "Move the domain controller.", ("dc/DC03/Site", "Pune")),
            ("The site link replicates every 15 minutes", "Change the replication interval.", [("link/HQ-Pune/ReplicationFrequencyInMinutes", 15), ("dc/DC03/Site", "Pune"), ("subnet/10.0.20.0/24/Site", "Pune")])],
     keep=("HQ domain controllers stay in HQ and the link cost is unchanged", [("dc/DC01/Site", "HQ"), ("dc/DC02/Site", "HQ"), ("link/HQ-Pune/Cost", 100)]),
     fix=["New-ADReplicationSubnet -Name 10.0.20.0/24 -Site Pune", "Move-ADDirectoryServer -Identity DC03 -Site Pune", "Set-ADReplicationSiteLink -Identity HQ-Pune -ReplicationFrequencyInMinutes 15"],
     damage=["Move-ADDirectoryServer -Identity DC02 -Site Pune"],
     hints=["Clients find a DC through the subnet-to-site mapping.", "Look at subnets, DC placement and the link.", "New-ADReplicationSubnet, Move-ADDirectoryServer, Set-ADReplicationSiteLink."],
     learn=["AD sites, subnets and site links", "DC locator"])


# ------------------------------------------------------------------------------------------------ dcdiag
def _diag(w):
    dc = w["dc"]["DC02"]
    tests = {"Services": dc["Netlogon"] == "Running", "Advertising": dc["Netlogon"] == "Running" and dc["SysvolShared"],
             "SysVolCheck": dc["SysvolShared"], "DNS": dc["SrvRecordsRegistered"]}
    body = "\n".join(f"   ......................... DC02 {'passed' if good else 'failed'} test {t}" for t, good in tests.items())
    return all(tests.values()), "Directory Server Diagnosis\n\nDoing primary tests on DC02\n" + body


def _regdns(w, name, opts):
    if w["dc"]["DC02"]["Netlogon"] != "Running":
        return False, "the Netlogon service is not running; it registers these records"
    w["dc"]["DC02"]["SrvRecordsRegistered"] = True
    return True, "DC02 SRV records registered"


def _sysvol(w, name, opts):
    w["dc"]["DC02"]["SysvolShared"] = True
    return True, "SYSVOL on DC02 initialised from DC01 (non-authoritative) and shared"


wlab("win-dcdiag-dc02-unhealthy", "DC02 Fails Its Domain Controller Health Check", difficulty="hard",
     ticket="INC-7767: monitoring flags DC02. dcdiag fails several tests after it was restored from a VM snapshot.",
     symptom="dcdiag reports failed tests on DC02.", goal="Netlogon runs, SYSVOL is shared, the DNS records are registered and dcdiag passes.",
     world={"dc": {"DC02": {"Netlogon": "Stopped", "NetlogonStartType": "Disabled", "SysvolShared": False, "SrvRecordsRegistered": False, "SysvolSource": "DC01"}}},
     verbs=[("run", "dcdiag", _diag), ("list", "Get-DcHealth", "dc"),
            ("set", "Set-DcService", "dc", {"-ComputerName": NAME, "-Netlogon": ("Netlogon", ["Running", "Stopped"]), "-StartupType": ("NetlogonStartType", ["Automatic", "Manual", "Disabled"]), "-SysvolSource": ("SysvolSource", ["DC01", "DC02"])}),
            ("do", "Register-DcDnsRecord", _regdns, {"-ComputerName": NAME}), ("do", "Restore-DcSysvol", _sysvol, {"-ComputerName": NAME})],
     tasks=[("Netlogon runs and starts automatically", "Start the service and fix its start type.", [("dc/DC02/Netlogon", "Running"), ("dc/DC02/NetlogonStartType", "Automatic")]),
            ("SYSVOL is shared", "Initialise SYSVOL from the healthy partner.", ("dc/DC02/SysvolShared", True)),
            ("dcdiag passes every test", "Register the DNS records and run dcdiag.", lambda w: _diag(w)[0])],
     keep=("SYSVOL is taken from DC01, not made authoritative on the restored server", ("dc/DC02/SysvolSource", "DC01")),
     fix=["dcdiag", "Set-DcService -ComputerName DC02 -Netlogon Running -StartupType Automatic", "Restore-DcSysvol -ComputerName DC02", "Register-DcDnsRecord -ComputerName DC02", "dcdiag"],
     damage=["Set-DcService -ComputerName DC02 -SysvolSource DC02"], hints=["Run dcdiag and read which tests fail.", "Advertising depends on Netlogon and SYSVOL.", "Netlogon registers the SRV records, so start it first."],
     learn=["Reading dcdiag", "Netlogon, SYSVOL and SRV records"])
