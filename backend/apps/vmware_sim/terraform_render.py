"""Render plans, applies, state and outputs the way the Terraform CLI prints them (without colour or box drawing)."""

from __future__ import annotations

from typing import Any

from . import terraform_provider as prov
from .terraform_core import Change, hcl_value, plain
from .terraform_core import _norm as core_norm
from .terraform_lang import UNKNOWN

SYMBOL = {"create": "+", "update": "~", "delete": "-", "replace": "-/+", "no-op": " ", "read": "<="}
RES_SYM = {"create": "+", "update": "~", "delete": "-", "replace": "-/+", "no-op": " ", "forget": "."}


def _val(v: Any, sens: bool = False) -> str:
    return hcl_value(v, sens)


def _fmt_map(prefix: str, key: str, value: dict, mark: str, indent: str, sens: bool) -> list[str]:
    if sens:
        return [f"{indent}{mark} {key} = (sensitive value)"]
    if not value:
        return [f"{indent}{mark} {key} = {{}}"]
    out = [f"{indent}{mark} {key} = {{"]
    for k in sorted(value):
        out.append(f'{indent}    {mark} "{k}" = {_val(value[k])}')
    out.append(f"{indent}  }}")
    return out


def _attr_lines(ch: Change, schema: dict) -> list[str]:
    ind = "      "
    lines: list[str] = []
    after, before, sens = ch.after, ch.before, ch.sens
    if ch.action == "create":
        names = set(after) | {k for k, s in schema["attrs"].items() if "c" in s["f"]}
        width = max((len(n) for n in names), default=0)
        for n in sorted(names):
            spec = schema["attrs"].get(n)
            if n in after:
                a = after[n]
                if isinstance(a, dict):
                    lines.extend(_fmt_map("", n.ljust(width), a, "+", ind, n in sens))
                else:
                    lines.append(f"{ind}+ {n.ljust(width)} = {_val(a, n in sens)}")
            elif spec is not None and "c" in spec["f"]:
                lines.append(f"{ind}+ {n.ljust(width)} = (known after apply)")
        return lines
    if ch.action == "replace":
        shown: list[tuple[str, str]] = []
        for n in sorted(set(after) | set(before)):
            spec = schema["attrs"].get(n)
            a, b = after.get(n), before.get(n)
            forced = n in ch.force_new
            if n in after and core_norm(a) != core_norm(b):
                shown.append((n, f"~ {n} = {_val(b, n in sens)} -> {_val(a, n in sens)}" + (" # forces replacement" if forced else "")))
            elif n not in after and spec is not None and "c" in spec["f"] and n in before:
                shown.append((n, f"~ {n} = {_val(b, n in sens)} -> (known after apply)"))
        for n in schema["attrs"]:
            if n not in after and n not in before and "c" in schema["attrs"][n]["f"]:
                shown.append((n, f"+ {n} = (known after apply)"))
        width = max((len(n) for n, _ in shown), default=0)
        for n, text in sorted(shown):
            head, _, rest = text.partition(f" {n} = ")
            lines.append(f"{ind}{head} {n.ljust(width)} = {rest}")
        unchanged = max(0, len(before) - len([1 for n, t in shown if n in before]))
        if unchanged:
            lines.append(f"{ind}  # ({unchanged} unchanged attributes hidden)")
        return lines
    if ch.action == "update":
        names = sorted(ch.changes)
        width = max((len(n) for n in names), default=0)
        for n in names:
            b, a = ch.changes[n]
            if isinstance(a, dict) and isinstance(b, dict):
                lines.append(f"{ind}~ {n.ljust(width)} = {{")
                for k in sorted(set(a) | set(b)):
                    if k not in b:
                        lines.append(f'{ind}    + "{k}" = {_val(a[k])}')
                    elif k not in a:
                        lines.append(f'{ind}    - "{k}" = {_val(b[k])}')
                    elif a[k] != b[k]:
                        lines.append(f'{ind}    ~ "{k}" = {_val(b[k])} -> {_val(a[k])}')
                lines.append(f"{ind}  }}")
                continue
            sens_n = n in sens
            if a is None:
                lines.append(f"{ind}- {n.ljust(width)} = {_val(b, sens_n)} -> null")
            elif b is None or b == [] or b == {}:
                lines.append(f"{ind}+ {n.ljust(width)} = {_val(a, sens_n)}")
            else:
                lines.append(f"{ind}~ {n.ljust(width)} = {_val(b, sens_n)} -> {_val(a, sens_n)}")
        hidden = len([k for k in schema["attrs"]]) - len(names) - 1
        shown_unchanged = max(0, len(before) - len(names))
        if shown_unchanged:
            lines.append(f"{ind}  # ({shown_unchanged} unchanged attributes hidden)")
        return lines
    if ch.action == "delete":
        width = max((len(k) for k in before), default=0)
        for k in sorted(before):
            sens_k = k in (ch.sens or ())
            if k in schema["attrs"] and "s" in schema["attrs"][k]["f"]:
                sens_k = True
            lines.append(f"{ind}- {k.ljust(width)} = {_val(before[k], sens_k)} -> null")
        return lines
    if ch.action == "no-op":
        width = len("id")
        lines.append(f"{ind}  {'id'.ljust(width)} = {_val(before.get('id'))}")
        lines.append(f"{ind}  # ({max(0, len(before) - 1)} unchanged attributes hidden)")
    return lines


def render_change(ch: Change) -> list[str]:
    schema = prov.schema_for(ch.rtype) or {"attrs": {}}
    if ch.moved_from and ch.action == "no-op" and not ch.importing:
        out = [f"  # {ch.moved_from} has moved to {ch.addr}", f'    resource "{ch.rtype}" "{ch.name}" {{']
        out += _attr_lines(ch, schema)
        out += ["    }", ""]
        return out
    if ch.importing and ch.action == "no-op":
        head = f"  # {ch.addr} will be imported"
        out = [head, f'    resource "{ch.rtype}" "{ch.name}" {{']
        out += _attr_lines(ch, schema)
        out += ["    }", ""]
        return out
    if ch.action == "create":
        head = f"  # {ch.addr} will be created"
    elif ch.action == "update":
        head = f"  # {ch.addr} will be updated in-place"
        if ch.importing:
            head = f"  # {ch.addr} will be updated in-place\n  # (imported from \"{ch.importing}\")"
    elif ch.action == "replace":
        if ch.reason == "tainted":
            head = f"  # {ch.addr} is tainted, so must be replaced"
        elif ch.reason == "replace requested":
            head = f"  # {ch.addr} will be replaced, as requested"
        elif ch.reason == "replace_triggered_by":
            head = f"  # {ch.addr} will be replaced due to changes in replace_triggered_by"
        else:
            head = f"  # {ch.addr} must be replaced"
    elif ch.action == "forget":
        head = f"  # {ch.addr} will no longer be managed by Terraform, but will not be destroyed\n  # ({ch.reason})"
        return [head, f'  . resource "{ch.rtype}" "{ch.name}" {{}}', ""]
    elif ch.action == "delete":
        head = f"  # {ch.addr} will be destroyed"
        if ch.reason:
            head += f"\n  # ({ch.reason})"
    else:
        head = f"  # {ch.addr}"
    sym = RES_SYM[ch.action]
    pad = " " if len(sym) == 1 else ""
    out = [head, f'{pad} {sym} resource "{ch.rtype}" "{ch.name}" {{' if len(sym) == 1 else f'{sym} resource "{ch.rtype}" "{ch.name}" {{']
    if ch.action == "replace" and ch.cbd:
        out[0] += "\n  # (create before destroy)"
    out += _attr_lines(ch, schema)
    out += ["    }", ""]
    return out


def counts(changes: list[Change]) -> dict:
    add = sum(1 for c in changes if c.action in ("create", "replace"))
    chg = sum(1 for c in changes if c.action == "update")
    dst = sum(1 for c in changes if c.action in ("delete", "replace"))
    imp = sum(1 for c in changes if c.importing)
    return {"add": add, "change": chg, "destroy": dst, "import": imp}


def summary_line(changes: list[Change]) -> str:
    n = counts(changes)
    if n["import"]:
        return f"Plan: {n['import']} to import, {n['add']} to add, {n['change']} to change, {n['destroy']} to destroy."
    return f"Plan: {n['add']} to add, {n['change']} to change, {n['destroy']} to destroy."


def actionable(changes: list[Change]) -> list[Change]:
    return [c for c in changes if c.action != "no-op" or c.importing or c.moved_from]


def render_drift(drift: list[dict]) -> list[str]:
    if not drift:
        return []
    out = ["Note: Objects have changed outside of Terraform", "",
           'Terraform detected the following changes made outside of Terraform since the last "terraform apply" which may have affected this plan:', ""]
    for d in drift:
        schema = prov.schema_for(d["type"]) or {"attrs": {}}
        if d["kind"] == "deleted":
            out += [f"  # {d['addr']} has been deleted", f'  - resource "{d["type"]}" "{d["name"]}" {{']
            for k in sorted(d["before"]):
                if k == "id":
                    out.append(f'        id = {_val(d["before"][k])} -> null')
            out += ["    }", ""]
            continue
        out += [f"  # {d['addr']} has changed", f'  ~ resource "{d["type"]}" "{d["name"]}" {{', f'        id = {_val(d["before"].get("id"))}']
        for k in sorted(d["changes"]):
            b, a = d["changes"][k]
            sens = k in schema["attrs"] and "s" in schema["attrs"][k]["f"]
            out.append(f"      ~ {k} = {_val(b, sens)} -> {_val(a, sens)}")
        out += ["        # (unchanged attributes hidden)", "    }", ""]
    out += ["", "Unless you have made equivalent changes to your configuration, or ignored the relevant attributes using ignore_changes, the following plan may include actions to undo or respond to these changes.", ""]
    return out


def render_plan(changes: list[Change], outputs: list[tuple[str, str, Any, Any, bool]], drift: list[dict], *, refresh_only: bool = False,
                destroy: bool = False) -> str:
    out: list[str] = []
    out += render_drift(drift)
    todo = actionable(changes)
    if refresh_only:
        if not drift:
            return "\n".join(out + ["No changes. Your infrastructure still matches the configuration.", "",
                                    "Terraform has checked that the real remote objects still match the result of your most recent changes, and found no differences."])
        out += ["This is a refresh-only plan, so Terraform will not take any actions to undo these. If you were expecting these changes then you can apply this plan to record the updated values in the Terraform state without changing any remote objects."]
        return "\n".join(out)
    if not todo and not outputs:
        out += ["No changes. Your infrastructure matches the configuration.", "",
                "Terraform has compared your real infrastructure against your configuration and found no differences, so no changes are needed."]
        return "\n".join(out)
    kinds = {c.action for c in todo}
    out += ["Terraform used the selected providers to generate the following execution plan. Resource actions are indicated with the following symbols:"]
    if "create" in kinds:
        out.append("  + create")
    if "update" in kinds:
        out.append("  ~ update in-place")
    if "delete" in kinds:
        out.append("  - destroy")
    if "replace" in kinds:
        out.append("-/+ destroy and then create replacement")
    if "forget" in kinds:
        out.append("  . forget")
    out += ["", "Terraform will perform the following actions:", ""]
    for c in todo:
        out += render_change(c)
    if todo:
        out.append(summary_line(changes))
    else:
        out.append("No changes to resources.")
    if outputs:
        out += ["", "Changes to Outputs:"]
        for name, kind, before, after, sens in outputs:
            if kind == "create":
                out.append(f"  + {name} = {_val(after, sens) if after is not UNKNOWN else '(known after apply)'}")
            elif kind == "delete":
                out.append(f"  - {name} = {_val(before, sens)} -> null")
            else:
                out.append(f"  ~ {name} = {_val(before, sens)} -> {_val(after, sens) if after is not UNKNOWN else '(known after apply)'}")
    return "\n".join(out)


def render_output_map(outputs: dict) -> list[str]:
    if not outputs:
        return []
    width = max(len(k) for k in outputs)
    lines = ["", "Outputs:", ""]
    for k in sorted(outputs):
        o = outputs[k]
        shown = "<sensitive>" if o.get("sensitive") else hcl_value(o.get("value"))
        lines.append(f"{k.ljust(width)} = {shown}")
    return lines


def render_state_resource(addr: str, entry: dict) -> list[str]:
    schema = prov.schema_for(entry["type"]) or {"attrs": {}}
    sens = set(entry.get("sens") or [])
    attrs = entry["attrs"]
    width = max((len(k) for k in attrs), default=0)
    out = [f"# {addr}:", f'resource "{entry["type"]}" "{entry["name"]}" {{']
    for k in sorted(attrs):
        v = attrs[k]
        is_s = k in sens or ("s" in schema["attrs"].get(k, {"f": ""})["f"])
        if isinstance(v, dict) and v and not is_s:
            out.append(f"    {k.ljust(width)} = {{")
            for kk in sorted(v):
                out.append(f'        "{kk}" = {_val(v[kk])}')
            out.append("    }")
        else:
            out.append(f"    {k.ljust(width)} = {_val(v, is_s)}")
    out.append("}")
    return out
