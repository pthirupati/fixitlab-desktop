"""A small model of a PAN-OS firewall's security rulebase and CLI: candidate and running configuration, `set`, `delete`,
`move`, `commit`, `show` and `test security-policy-match`. Modelled after PAN-OS, not PAN-OS: a command or option that is
not listed in `HELP` is refused, never accepted silently.
"""
from __future__ import annotations

import copy
import ipaddress
import shlex

HOST = "PA-FW-01"
ZONES = ("trust", "untrust", "dmz")
ACTIONS = ("allow", "deny", "drop", "reset-client", "reset-server", "reset-both")
PROFILES = {"virus": ("default",), "spyware": ("default", "strict"), "vulnerability": ("default", "strict"),
            "url-filtering": ("default",)}
APPS = {"ssl": ("tcp", 443), "web-browsing": ("tcp", 80), "dns": ("udp", 53), "ssh": ("tcp", 22), "ms-rdp": ("tcp", 3389),
        "ms-ds-smb": ("tcp", 445), "smtp": ("tcp", 25)}
SERVICES = {"service-http": ("tcp", (80, 8080)), "service-https": ("tcp", (443,))}
LISTS = ("from", "to", "source", "destination", "application", "service")
REQUIRED = LISTS + ("action",)
HELP = ("operational mode: show running security-policy | test security-policy-match from <zone> to <zone> source <ip> "
        "destination <ip> protocol <n> destination-port <n> [application <app>] | configure\n"
        "configuration mode: show rulebase security | set rulebase security rules <name> [from|to|source|destination|"
        "application|service <value|[ a b ]>] [action <action>] [disabled yes|no] [profile-setting profiles <type> <name>] | "
        "delete rulebase security rules <name> | move rulebase security rules <name> top|bottom|before <rule>|after <rule> | "
        "commit | exit")


def _rule(name, action, **fields):
    rule = {key: ["any"] for key in LISTS}
    rule.update(name=name, action=action, profiles={}, disabled=False)
    rule.update(fields)
    return rule


def seed() -> dict:
    rules = [_rule("Block-Threats", "reset-both", destination=["185.220.101.42"]),
             _rule("Allow-Corp-Web", "allow", **{"from": ["trust"], "to": ["untrust"], "application": ["ssl"],
                                                  "service": ["application-default"]})]
    return {"running": rules, "candidate": copy.deepcopy(rules), "mode": "operational", "console": [], "commits": 1}


def _values(tokens: list) -> "tuple[list, list]":
    if not tokens:
        raise ValueError("Invalid syntax.")
    if tokens[0] == "[":
        if "]" not in tokens or tokens.index("]") == 1:
            raise ValueError("Invalid syntax.")
        end = tokens.index("]")
        return tokens[1:end], tokens[end + 1:]
    return [tokens[0]], tokens[1:]


def _check(key: str, values: list) -> None:
    for value in values:
        if value == "any":
            continue
        if key in ("from", "to") and value not in ZONES:
            raise ValueError(f"{value} is not a valid reference\n{key} is invalid")
        if key in ("source", "destination"):
            try:
                ipaddress.ip_network(value, strict=False)
            except ValueError:
                raise ValueError(f"{value} is not a valid reference\n{key} is invalid") from None
        if key == "application" and value not in APPS:
            raise ValueError(f"{value} is not a valid reference\napplication is invalid")
        if key == "service" and value not in SERVICES and value != "application-default":
            raise ValueError(f"{value} is not a valid reference\nservice is invalid")


def _set(config: dict, tokens: list) -> str:
    if len(tokens) < 3:
        raise ValueError("Invalid syntax.")
    name, rest = tokens[0], tokens[1:]
    rules = config["candidate"]
    found = next((r for r in rules if r["name"] == name), None)
    rule = copy.deepcopy(found) if found else {"name": name, "profiles": {}, "disabled": False}
    while rest:
        key = rest.pop(0)
        if key in LISTS:
            values, rest = _values(rest)
            _check(key, values)
            rule[key] = values
        elif key == "action" and rest and rest[0] in ACTIONS:
            rule["action"] = rest.pop(0)
        elif key == "disabled" and rest and rest[0] in ("yes", "no"):
            rule["disabled"] = rest.pop(0) == "yes"
        elif key == "profile-setting" and len(rest) >= 3 and rest[0] == "profiles" and rest[1] in PROFILES:
            kind, value = rest[1], rest[2]
            if value not in PROFILES[kind]:
                raise ValueError(f"{value} is not a valid reference\n{kind} is invalid")
            rule["profiles"][kind] = value
            rest = rest[3:]
        else:
            raise ValueError("Invalid syntax.")
    if found:
        rules[rules.index(found)] = rule
    else:
        rules.append(rule)
    return ""


def _named(rules: list, name: str) -> dict:
    found = next((r for r in rules if r["name"] == name), None)
    if not found:
        raise ValueError(f"Object doesn't exist: {name}")
    return found


def _show(rules: list) -> str:
    if not rules:
        return "No security rules."
    out = []
    for r in rules:
        lines = [f'"{r["name"]}" {{']
        for key in LISTS:
            values = r.get(key) or []
            lines.append(f"        {key} {values[0] if len(values) == 1 else '[ ' + ' '.join(values) + ' ]'};")
        lines.append(f"        action {r.get('action', '')};")
        if r.get("profiles"):
            lines.append("        profiles " + " ".join(f"{k}:{v}" for k, v in sorted(r["profiles"].items())) + ";")
        if r.get("disabled"):
            lines.append("        disabled yes;")
        out.append("\n".join(lines) + "\n}")
    return "\n".join(out)


def _covers(entries: list, address) -> bool:
    return any(e == "any" or address in ipaddress.ip_network(e, strict=False) for e in entries)


def match(rules: list, query: dict) -> "tuple[int, dict] | None":
    """First enabled rule that matches, top down: (1-based index, rule)."""
    src, dst = ipaddress.ip_address(query["source"]), ipaddress.ip_address(query["destination"])
    proto = {"6": "tcp", "17": "udp"}[query["protocol"]]
    port, app = int(query["destination-port"]), query.get("application")
    for index, r in enumerate(rules, 1):
        if r.get("disabled") or not any(z in r["from"] for z in ("any", query["from"])) \
                or not any(z in r["to"] for z in ("any", query["to"])):
            continue
        if not _covers(r["source"], src) or not _covers(r["destination"], dst):
            continue
        if "any" not in r["application"] and (app not in r["application"]):
            continue
        ok = False
        for service in r["service"]:
            if service == "any":
                ok = True
            elif service == "application-default":
                names = [app] if app else [a for a in r["application"] if a != "any"]
                ok = ok or any(APPS.get(a) == (proto, port) for a in names)
            else:
                wanted_proto, ports = SERVICES[service]
                ok = ok or (proto == wanted_proto and port in ports)
        if ok:
            return index, r
    return None


def _test(config: dict, tokens: list) -> str:
    keys = ("from", "to", "source", "destination", "protocol", "destination-port", "application")
    if len(tokens) % 2 or any(k not in keys for k in tokens[::2]):
        raise ValueError("Invalid syntax.")
    query = dict(zip(tokens[::2], tokens[1::2]))
    missing = [k for k in keys[:-1] if k not in query]
    if missing:
        raise ValueError(f"test security-policy-match: {', '.join(missing)} required")
    if query["protocol"] not in ("6", "17") or not query["destination-port"].isdigit():
        raise ValueError("Invalid syntax.")
    try:
        hit = match(config["running"], query)
    except ValueError:
        raise ValueError("Invalid syntax.") from None
    if not hit:
        return "No rule matched"
    index, rule = hit
    return (f'"{rule["name"]}; index: {index}" {{\n        from {query["from"]};\n        source {query["source"]};\n'
            f'        to {query["to"]};\n        destination {query["destination"]};\n'
            f'        application/service {query.get("application", "any")}/{query["protocol"]}/any/{query["destination-port"]};\n'
            f'        action {rule["action"]};\n        terminal yes;\n}}')


def _command(config: dict, tokens: list) -> str:
    if tokens in (["help"], ["?"]):
        return HELP
    if config["mode"] == "operational":
        if tokens == ["configure"]:
            config["mode"] = "configure"
            return "Entering configuration mode"
        if tokens == ["show", "running", "security-policy"]:
            return _show(config["running"])
        if tokens[:2] == ["test", "security-policy-match"]:
            return _test(config, tokens[2:])
    else:
        if tokens == ["exit"]:
            config["mode"] = "operational"
            return "Exiting configuration mode"
        if tokens == ["show", "rulebase", "security"]:
            return _show(config["candidate"])
        if tokens[1:4] == ["rulebase", "security", "rules"]:
            verb, rest = tokens[0], tokens[4:]
            rules = config["candidate"]
            if verb == "set":
                return _set(config, rest)
            if verb == "delete" and len(rest) == 1:
                rules.remove(_named(rules, rest[0]))
                return ""
            if verb == "move" and len(rest) >= 2:
                rule = _named(rules, rest[0])
                if rest[1:] in (["top"], ["bottom"]):
                    rules.remove(rule)
                    rules.insert(0 if rest[1] == "top" else len(rules), rule)
                    return ""
                if len(rest) == 3 and rest[1] in ("before", "after") and rest[2] != rest[0]:
                    other = _named(rules, rest[2])
                    rules.remove(rule)
                    rules.insert(rules.index(other) + (rest[1] == "after"), rule)
                    return ""
        if tokens == ["commit"]:
            for r in config["candidate"]:
                missing = [k for k in REQUIRED if not r.get(k)]
                if missing:
                    raise ValueError(f"Validation Error:\n rulebase -> security -> rules -> {r['name']} is missing "
                                     f"'{missing[0]}'\nCommit failed")
            if config["candidate"] == config["running"]:
                return "There are no changes to commit."
            config["running"] = copy.deepcopy(config["candidate"])
            config["commits"] += 1
            return "Configuration committed successfully"
    raise ValueError(f"Unknown command: {tokens[0]}" if tokens[0] not in ("set", "show", "test", "delete", "move", "commit")
                     else "Invalid syntax.")


def run(config: dict, line: str, user: str) -> "tuple[str, bool]":
    prompt = f"{user}@{HOST}{'>' if config['mode'] == 'operational' else '#'}"
    try:
        tokens = shlex.split(line.replace("[", " [ ").replace("]", " ] "))
        output, ok = (_command(config, tokens) if tokens else ""), True
    except ValueError as exc:
        output, ok = str(exc), False
    config["console"].append({"prompt": prompt, "line": line[:500], "output": output})
    del config["console"][:-60]
    return output, ok
