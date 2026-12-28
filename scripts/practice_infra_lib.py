"""Compose two coding labs' specs into one workspace (shared by the screener and the authoring script)."""
import re

def part_info(d, ref):
    spec = d["coding_spec"]
    files = {f["path"]: f for f in spec["files"]}
    return {"slug": d["slug"], "d": d, "spec": spec, "files": files, "ref": ref, "entry": spec["entrypoint"],
            "lang": spec.get("language"), "dialect": spec.get("dialect")}

def top_names(src):
    return set(re.findall(r"^(?:def|class)\s+(\w+)|^([A-Za-z_]\w*)\s*=", src, re.M) and
               [a or b for a, b in re.findall(r"^(?:def|class)\s+(\w+)|^([A-Za-z_]\w*)\s*=", src, re.M)])

def compatible(a, b):
    if a["lang"] != b["lang"] or (a["dialect"] and b["dialect"] and a["dialect"] != b["dialect"]) or a["entry"] != b["entry"]:
        return False
    if set(a["ref"]) - set(a["files"]) or set(b["ref"]) - set(b["files"]):
        return False
    shared = {p for p in set(a["files"]) & set(b["files"]) if not p.endswith(".sql") and p != a["entry"]}
    if shared:
        return False
    if a["lang"] == "python":
        ea, eb = a["entry"], b["entry"]
        if set(a["files"]) != {ea} or set(b["files"]) != {eb}:
            return False
        if top_names(a["ref"].get(ea, "")) & top_names(b["ref"].get(eb, "")):
            return False
    return True

def _join(x, y, sql):
    if sql:
        code = [ln.split("-- ")[0].rstrip() for ln in x.splitlines()]
        code = [ln for ln in code if ln and not ln.lstrip().startswith(("--", "#"))]
        if code and not code[-1].endswith((";", "\\G")):
            x = x.rstrip() + "\n;"
    return x.rstrip() + "\n\n\n" + y.rstrip() + "\n"

def ticket_prose(text):
    """In a combined lab the fixtures are renamed per ticket, so no file is called schema.sql any more."""
    text = re.sub(r"(?<![\w./])schema\.sql is read-only and applied", "The ticket schema files are read-only and applied", text)
    text = re.sub(r"(?<![\w./])schema\.sql(?![\w])", "the ticket schema file", text)
    return text.replace(". the ticket schema file", ". The ticket schema file")

def compose(a, b):
    sql = a["lang"] == "sql"
    entry, files, ref = a["entry"], [], {}
    mark = "--" if sql else "#"
    text = {}
    for key in ("start", "ref"):
        chunks = []
        for n, p in ((1, a), (2, b)):
            src = p["files"][entry]["content"] if key == "start" else p["ref"].get(entry, p["files"][entry]["content"])
            if sql and "schema.sql" in p["files"]:
                src = ticket_prose(src)
            chunks.append(f"{mark} ===== Ticket {'AB'[n - 1]}: {p['d']['title']} =====\n{src}")
        text[key] = _join(chunks[0], chunks[1], sql)
    for tag, p in (("a", a), ("b", b)):
        for path, f in p["files"].items():
            if path == entry:
                continue
            name = f"ticket_{tag}_{path}" if path.endswith(".sql") else path
            files.append({"path": name, "content": f["content"], "readonly": bool(f.get("readonly"))})
            if path in p["ref"]:
                ref[name] = p["ref"][path]
    files.sort(key=lambda f: (not f["readonly"], f["path"]))
    files.append({"path": entry, "content": text["start"], "readonly": False})
    ref[entry] = text["ref"]
    spec = dict(a["spec"])
    spec["files"] = files
    spec["timeout"] = min(30, int(a["spec"].get("timeout", 8)) + int(b["spec"].get("timeout", 8)))
    for k in ("visible_tests", "hidden_tests"):
        spec[k] = [{**t, "name": f"{'AB'[n]}: {t.get('name', '')}"} for n, p in enumerate((a, b)) for t in p["spec"].get(k) or []]
    if b["dialect"] and not a["dialect"]:
        spec["dialect"] = b["dialect"]
    spec.pop("instructions", None)
    if a["spec"].get("instructions"):
        spec["instructions"] = f"Ticket A: {a['spec']['instructions']}\nTicket B: {b['spec'].get('instructions', '')}"
    spec["kind"] = "fix"
    if sql and spec.get("instructions") and any("schema.sql" in p["files"] for p in (a, b)):
        spec["instructions"] = ticket_prose(spec["instructions"])
    return spec, ref
