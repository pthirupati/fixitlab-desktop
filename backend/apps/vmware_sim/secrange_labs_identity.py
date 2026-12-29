"""Range labs: single sign-on abuse (authentication) and web server forensics."""

from __future__ import annotations

from . import secrange_tools as tools
from .secrange_kit import (all_of, answers, check, lab, load_yaml, only_blocked, only_isolated)
from .secrange_world import account, ev, hosts, world

# ══ 1. single sign-on ════════════════════════════════════════════════════════════════════════════════════════════════

_APPS = ["https://shop.fixitlab.local/callback", "fixitshop://callback"]
_SPRAY = "198.51.100.88"
_LOOKALIKE = "https://shop.fixitlab.local.example.net/callback"
SSO = f"""\
# Identity provider settings of the shop's single sign-on (modelled)
redirect_uris:
  - https://shop.fixitlab.local/callback
  - fixitshop://callback
  - https://*                      # added to unblock a test environment
pkce_required: false
implicit_flow: true
legacy_basic_auth: true            # old mail clients; bypasses the second factor
access_token_minutes: 1440
mfa_required_for: [admins]
"""
SSO_GOOD = """\
redirect_uris:
  - https://shop.fixitlab.local/callback
  - fixitshop://callback
pkce_required: true
implicit_flow: false
legacy_basic_auth: false
access_token_minutes: 30
mfa_required_for: [everyone]
"""


def _sso(state):
    data, err = load_yaml(state, "sso.yml")
    return (data or {}), err


def _redirects(state):
    cfg, err = _sso(state)
    if err:
        return False, err
    uris = cfg.get("redirect_uris")
    if not isinstance(uris, list) or any("*" in str(u) for u in uris):
        return False, "a wildcard still accepts redirect addresses nobody registered"
    if set(map(str, uris)) != set(_APPS):
        return False, "exactly the web shop's and the mobile app's redirect addresses belong in the list"
    if cfg.get("pkce_required") is not True or cfg.get("implicit_flow") is not False:
        return False, "a stolen authorization code or a token in the address bar is still usable"
    return True, ""


def _strong_sign_in(state):
    cfg, err = _sso(state)
    if err:
        return False, err
    if cfg.get("legacy_basic_auth") is not False:
        return False, "a password alone still signs in through the legacy protocol"
    if "everyone" not in [str(x).lower() for x in cfg.get("mfa_required_for") or []]:
        return False, "the second factor is not required for everyone"
    minutes = cfg.get("access_token_minutes")
    if not isinstance(minutes, int) or not 5 <= minutes <= 60:
        return False, "access tokens should live between 5 and 60 minutes"
    return True, ""


def _sso_world():
    events = [ev(f"2026-12-28T02:{m:02d}:00", "idp", "auth", user=u, result="failure", method="basic", src_ip=_SPRAY)
              for m, u in enumerate(["admin", "a.nair", "j.doe", "maria.s", "r.kim", "s.okafor", "t.lind", "v.rao"], 1)]
    events += [ev("2026-12-28T02:14:00", "idp", "auth", user="maria.s", result="success", method="basic", src_ip=_SPRAY),
               ev("2026-12-28T02:21:00", "idp", "oauth", user="maria.s", action="code_issued", redirect_uri=_LOOKALIKE, src_ip=_SPRAY),
               ev("2026-12-28T08:02:00", "idp", "oauth", user="a.nair", action="code_issued", redirect_uri=_APPS[0], src_ip="10.20.40.17"),
               ev("2026-12-28T08:30:00", "idp", "oauth", user="j.doe", action="code_issued", redirect_uri=_APPS[1], src_ip="10.20.40.31"),
               ev("2026-12-28T08:41:00", "idp", "auth", user="j.doe", result="failure", method="password", src_ip="10.20.40.31")]
    names = ("maria.s", "a.nair", "j.doe")
    return world(hosts=hosts("web-prod-01", "dc-01"), events=events,
                 accounts={n: account("Staff", mfa=n != "maria.s") for n in names})


def _session_cut(state):
    a = state["world"]["accounts"]["maria.s"]
    if not (a["password_reset"] and a["sessions_revoked"]):
        return False, "the compromised account can still use its password or an existing session"
    return a["mfa"], "the account still has no second factor"


lab("cyr-sso-token-abuse",
    title="Single sign-on: a password spray and a code sent somewhere else",
    area="Authentication", difficulty="medium", minutes=35, xp=240,
    summary="Find how an account was taken through sign-on, fix the identity provider and end the attacker's access.",
    ticket="A user reports sign-ins she did not make. Find the account, the address used and where her authorization code was "
           "sent, record it in report.yml, make sso.yml safe without breaking the web shop or the mobile app, and end the access.",
    hints=["`siem source=auth result=success` shows who got in; `siem source=oauth` shows where codes were sent.",
           "`siem source=auth result=failure | stats count by src_ip` shows one address trying many names with one method.",
           "Basic authentication never asks for a second factor, and `https://*` accepts any redirect address.",
           "In sso.yml keep only the two registered addresses, require PKCE, turn off implicit flow and legacy basic auth, shorten tokens and require MFA for everyone.",
           "report.yml: compromised_account: maria.s, attacker_ip: 198.51.100.88, rogue_redirect: the .example.net address. Then `iam reset maria.s`, `iam require-mfa maria.s` and `fw block 198.51.100.88`."],
    solution="Record maria.s, 198.51.100.88 and the lookalike redirect address, apply an exact redirect list, PKCE, no implicit "
             "flow, no basic authentication, 30 minute tokens and MFA for everyone, then reset the account and block the address.",
    learn=["Password spraying", "Redirect URI matching", "PKCE", "Legacy protocols bypass MFA", "Revoking sessions"],
    tags=["cybersecurity", "authentication", "oauth", "identity"],
    files={"sso.yml": SSO, "report.yml": tools.report_template(
        [("compromised_account", "account name"), ("attacker_ip", "where it came from"), ("rogue_redirect", "where the code was sent")])},
    tools_used=("siem", "iam", "fw"), world=_sso_world, open_file="sso.yml",
    tasks=[("t1", "The report names the account, the address and where the code went", "Read the auth and oauth logs.",
            answers(compromised_account="maria.s", attacker_ip=_SPRAY, rogue_redirect=_LOOKALIKE)),
           ("t2", "Only the registered applications can receive codes, and codes cannot be replayed", "Edit sso.yml.", _redirects),
           ("t3", "A password alone no longer signs in and tokens are short lived", "Edit sso.yml.", all_of(_redirects, _strong_sign_in)),
           ("t4", "The attacker's access is ended", "Use iam and fw.",
            all_of(_session_cut, check(lambda s: _SPRAY in s["world"]["blocked"], "the spraying address is not blocked")))],
    constraints=(only_blocked(_SPRAY),
                 check(lambda s: all(a["enabled"] for a in s["world"]["accounts"].values()), "a user was locked out of work")),
    fix={"files": {"sso.yml": SSO_GOOD, "report.yml": f"compromised_account: maria.s\nattacker_ip: {_SPRAY}\nrogue_redirect: {_LOOKALIKE}\n"},
         "commands": ["iam reset maria.s", "iam require-mfa maria.s", f"fw block {_SPRAY}"]},
    shortcuts=({"files": {"sso.yml": "redirect_uris: []\n"}},),
    toolbar=(("Failures", "siem source=auth result=failure | stats count by src_ip"),))

# ══ 2. web server forensics ══════════════════════════════════════════════════════════════════════════════════════════

_INTRUDER = "203.0.113.140"
_SHELL = "/var/www/shop/uploads/avatar.php"
_SHELL_TEXT = ("SIMULATED ARTEFACT - inert text, not a program.\n"
               "Stands for an uploaded script that would run whatever a request parameter names.\nMARKER: FIXIT-WEBSHELL-SIM\n")
UPLOAD = """\
# How the shop accepts profile pictures (modelled)
allowed_types: [png, jpg, php]
execute_scripts_in_uploads: true
check_content_not_just_name: false
"""
UPLOAD_GOOD = """\
allowed_types: [png, jpg]
execute_scripts_in_uploads: false
check_content_not_just_name: true
"""


def _web_world():
    def hit(ts, src, method, path, status):
        return ev(ts, "web-prod-01", "web", src_ip=src, method=method, path=path, status=status)

    events = [hit("2026-12-27T22:10:04", "192.0.2.44", "POST", "/profile/avatar", 200),
              hit("2026-12-27T22:10:09", "192.0.2.44", "GET", "/uploads/me.png", 200),
              hit("2026-12-27T23:47:31", _INTRUDER, "POST", "/profile/avatar", 200),
              hit("2026-12-27T23:48:02", _INTRUDER, "GET", "/uploads/avatar.php?c=id", 200),
              hit("2026-12-27T23:49:40", _INTRUDER, "GET", "/uploads/avatar.php?c=ls+/var/www/shop/private", 200),
              hit("2026-12-27T23:52:15", _INTRUDER, "GET", "/uploads/avatar.php?c=cat+/var/www/shop/private/customers.csv", 200),
              hit("2026-12-28T00:30:00", "192.0.2.51", "GET", "/", 200)]
    files = {_SHELL: {"content": _SHELL_TEXT, "owner": "www", "mtime": "2026-12-27 23:47"},
             "/var/www/shop/uploads/me.png": {"content": "PNG picture (simulated)\n", "owner": "www", "mtime": "2026-12-27 22:10"},
             "/var/www/shop/index.html": {"content": "<h1>Shop</h1>\n", "owner": "deploy", "mtime": "2026-12-20 10:00"}}
    return world(hosts=hosts("web-prod-01", "api-prod-01"), events=events,
                 endpoints={"web-prod-01": {"files": files, "procs": [], "conns": [], "autoruns": []}})


def _collected_first(state):
    w = state["world"]
    kept = [c for c in w["custody"] if c["item"] == f"web-prod-01:{_SHELL}"]
    if not kept:
        return False, "the uploaded file has not been collected as evidence"
    removed = [c["seq"] for c in w["changes"] if c["action"] == "delete" and c["target"].endswith(_SHELL)]
    return not removed or kept[0]["seq"] < removed[0], "it was destroyed before it was collected"


def _removed(state):
    files = state["world"]["endpoints"]["web-prod-01"]["files"]
    if _SHELL in files:
        return False, "the uploaded script is still on the server"
    return _collected_first(state)


def _upload_safe(state):
    cfg, err = load_yaml(state, "upload.yml")
    if err:
        return False, err
    types = {str(t).lower() for t in cfg.get("allowed_types") or []}
    if types != {"png", "jpg"}:
        return False, "profile pictures should be exactly png and jpg"
    return (cfg.get("execute_scripts_in_uploads") is False and cfg.get("check_content_not_just_name") is True), \
        "an uploaded script could still run or pass as a picture"


lab("cyr-webshell-forensics",
    title="The avatar that answered commands",
    area="Digital forensics", difficulty="medium", minutes=35, xp=240,
    summary="Reconstruct a web intrusion from access logs, preserve the uploaded file, remove it and close the upload flaw.",
    ticket="The web server received odd requests overnight. Find the uploaded script, when and from where it arrived and what "
           "was read, record it in report.yml, keep the evidence, then remove it and fix upload.yml. Pictures must still upload.",
    hints=["`siem source=web method=POST` shows uploads; `siem source=web src_ip=<address>` follows one visitor.",
           "A script under /uploads answering with status 200 should not exist. `edr web-prod-01 ls /var/www/shop` lists the files.",
           "Collect before you delete: `evidence collect web-prod-01 <path>` records a hash and the order.",
           "upload.yml accepts php, runs scripts from the upload folder and trusts the file name.",
           "report.yml: uploaded_file, first_upload (23:47), attacker_ip and file_read: customers.csv. Then collect, `edr web-prod-01 delete`, fix upload.yml and `fw block 203.0.113.140`."],
    solution="Record the path, 23:47, 203.0.113.140 and customers.csv, collect the file, delete it, allow only png and jpg with "
             "content checks and no script execution in uploads, and block the address.",
    learn=["Access log reconstruction", "Unrestricted file upload", "Evidence before eradication", "Scoping what was read"],
    tags=["cybersecurity", "forensics", "web", "incident-response"],
    files={"upload.yml": UPLOAD, "report.yml": tools.report_template(
        [("uploaded_file", "full path"), ("first_upload", "HH:MM UTC it arrived"), ("attacker_ip", "source address"),
         ("file_read", "name of the file that was read")])},
    tools_used=("siem", "edr", "evidence", "fw"), world=_web_world,
    tasks=[("t1", "The report reconstructs the intrusion", "Use siem and edr.",
            answers(uploaded_file=_SHELL.lower(), first_upload="clock:23:47", attacker_ip=_INTRUDER, file_read="customers.csv")),
           ("t2", "The uploaded file is preserved and then removed", "Use evidence, then edr.", _removed),
           ("t3", "Uploads accept pictures only and nothing in them runs, and the source is blocked", "Edit upload.yml, use fw.",
            all_of(_upload_safe, check(lambda s: _INTRUDER in s["world"]["blocked"], "the address is not blocked")))],
    constraints=(only_blocked(_INTRUDER), only_isolated(),
                 check(lambda s: "/var/www/shop/uploads/me.png" in s["world"]["endpoints"]["web-prod-01"]["files"],
                       "a customer's picture was deleted")),
    fix={"files": {"upload.yml": UPLOAD_GOOD,
                   "report.yml": f"uploaded_file: {_SHELL}\nfirst_upload: '23:47'\nattacker_ip: {_INTRUDER}\nfile_read: customers.csv\n"},
         "commands": [f"evidence collect web-prod-01 {_SHELL}", f"edr web-prod-01 delete {_SHELL}", f"fw block {_INTRUDER}"]},
    shortcuts=({"commands": [f"edr web-prod-01 delete {_SHELL}", f"fw block {_INTRUDER}"], "files": {"upload.yml": UPLOAD_GOOD}},),
    toolbar=(("Uploads", "siem source=web method=POST"),))
