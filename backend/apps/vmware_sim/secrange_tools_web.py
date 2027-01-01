"""Web testing tool of the range: request history, repeater and an intruder-like payload run against a modelled
application. Modelled after an intercepting proxy, not one: nothing listens and nothing is sent; a "request" calls a
Python function that models the application.

An application is `app(state, method, path, params, headers) -> (status, body)`.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import secrange_tools as tools

USAGE = ('usage: web history | web show <n>\n'
         '       web send GET|POST <url> [-H "Name: value"] [-d "a=1&b=2"]\n'
         '       web repeat <n> [--url <url>] [--set name=value] [-H "Name: value"] [--drop-header <Name>]\n'
         '       web intruder <n> <parameter> <payload-file>     (parameter `path` replaces the last part of the path)\n'
         'Simulated: modelled after an intercepting proxy (history, repeater, intruder); other options are refused.')
MAX_PAYLOADS = 50
MAX_HISTORY = 200


def _call(state: dict, app, method: str, url: str, headers: dict, body: str) -> "tuple[int, str, str]":
    """(rc, refusal, "") or (0, status, response)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return 2, "web: the url must start with http:// or https://", ""
    refused = tools.out_of_scope(state["world"], parts.hostname)
    if refused:
        return refused[0], refused[1], ""
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    params.update(parse_qsl(body, keep_blank_values=True))
    status, response = app(state, method, parts.path or "/", params, {k.lower(): v for k, v in headers.items()})
    return 0, str(status), response


def record(history: list, method: str, url: str, headers: dict, body: str, status: int, response: str) -> int:
    number = (history[-1]["n"] + 1) if history else 1
    history.append({"n": number, "method": method, "url": url, "headers": dict(headers), "body": body,
                    "status": int(status), "response": response})
    del history[:-MAX_HISTORY]
    return number


def _options(rest: list, allowed: tuple) -> "dict | None":
    out = {"headers": {}, "drop": [], "set": [], "body": None, "url": None}
    while rest:
        if len(rest) < 2 or rest[0] not in allowed:
            return None
        flag, value, rest = rest[0], rest[1], rest[2:]
        if flag == "-H":
            name, sep, content = value.partition(":")
            if not sep or not name.strip():
                return None
            out["headers"][name.strip()] = content.strip()
        elif flag == "-d":
            out["body"] = value
        elif flag == "--url":
            out["url"] = value
        elif flag == "--drop-header":
            out["drop"].append(value.lower())
        elif flag == "--set":
            name, sep, content = value.partition("=")
            if not sep or not name:
                return None
            out["set"].append((name, content))
    return out


def _replace(url: str, body: str, method: str, name: str, value: str) -> "tuple[str, str]":
    parts = urlsplit(url)
    if name == "path":
        head = parts.path.rsplit("/", 1)[0]
        return urlunsplit(parts._replace(path=f"{head}/{value}")), body
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    form = dict(parse_qsl(body, keep_blank_values=True))
    if name in query or (method == "GET" and name not in form):
        query[name] = value
        return urlunsplit(parts._replace(query=urlencode(query))), body
    form[name] = value
    return url, urlencode(form)


def make(app):
    """The `web` console command over `app`."""
    def run(state: dict, args: list) -> tuple:
        history = state["world"].setdefault("history", [])
        if args == ["history"]:
            if not history:
                return 0, "The history is empty."
            return 0, tools.table([(h["n"], h["method"], h["url"], h["status"], len(h["response"])) for h in history[-40:]],
                                  ("#", "METHOD", "URL", "STATUS", "LENGTH"))
        entry = None
        if args[:1] and args[0] in ("show", "repeat", "intruder") and len(args) >= 2:
            entry = next((h for h in history if str(h["n"]) == args[1]), None)
            if entry is None:
                return 1, f"web: no request {args[1]} in the history"
        if args[:1] == ["show"] and len(args) == 2:
            head = "".join(f"{k}: {v}\n" for k, v in entry["headers"].items())
            return 0, (f"{entry['method']} {entry['url']}\n{head}\n{entry['body']}\n"
                       f"--- response ---\nHTTP {entry['status']}\n{entry['response']}")
        if args[:1] == ["send"] and len(args) >= 3 and args[1] in ("GET", "POST"):
            opts = _options(args[3:], ("-H", "-d"))
            if opts is None:
                return 2, USAGE
            return _send(state, history, args[1], args[2], opts["headers"], opts["body"] or "")
        if args[:1] == ["repeat"] and entry is not None:
            opts = _options(args[2:], ("-H", "--url", "--set", "--drop-header"))
            if opts is None:
                return 2, USAGE
            headers = {k: v for k, v in entry["headers"].items() if k.lower() not in opts["drop"]}
            headers.update(opts["headers"])
            url, body = opts["url"] or entry["url"], entry["body"]
            for name, value in opts["set"]:
                url, body = _replace(url, body, entry["method"], name, value)
            return _send(state, history, entry["method"], url, headers, body)
        if args[:1] == ["intruder"] and len(args) == 4:
            payloads = state["files"].get(args[3])
            if payloads is None:
                return 1, f"web: {args[3]}: no such payload file"
            rows = []
            for payload in [p for p in payloads.splitlines() if p.strip()][:MAX_PAYLOADS]:
                url, body = _replace(entry["url"], entry["body"], entry["method"], args[2], payload.strip())
                rc, status, response = _call(state, app, entry["method"], url, entry["headers"], body)
                if rc:
                    return rc, status
                record(history, entry["method"], url, entry["headers"], body, int(status), response)
                rows.append((history[-1]["n"], payload.strip(), status, len(response), response.splitlines()[0][:60] if response else ""))
            return 0, tools.table(rows, ("#", "PAYLOAD", "STATUS", "LENGTH", "FIRST LINE"))
        return 2, USAGE

    def _send(state, history, method, url, headers, body):
        rc, status, response = _call(state, app, method, url, headers, body)
        if rc:
            return rc, status
        number = record(history, method, url, headers, body, int(status), response)
        return 0, f"request {number}\nHTTP {status}\n{response}"

    return (run, "request history, repeater and intruder (web history | show | send | repeat | intruder)")
