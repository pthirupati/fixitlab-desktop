"""Ansible's Jinja additions for the AWX training model: the commonly used filters and tests, `lookup()` / `query()` and `omit`.

Everything runs inside the sandboxed environment built in `awx_runner`. Lookups never touch the server: `file` and `template`
read the project checkout of the run, `env` returns a fixed execution-environment environment, and plugins that would reach out
(`pipe`, `url`, `password`...) are refused with a message that says so.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import posixpath
import re
import shlex
from typing import Any

import yaml
from jinja2 import TemplateError, pass_context

CUR_RUN: contextvars.ContextVar = contextvars.ContextVar("awx_current_run", default=None)
OMIT = "__omit_place_holder__"

EE_ENV = {"HOME": "/runner", "USER": "runner", "LANG": "C.UTF-8", "ANSIBLE_FORCE_COLOR": "1", "PWD": "/runner/project",
          "ANSIBLE_HOST_KEY_CHECKING": "False", "SHELL": "/bin/bash"}


def _as_list(v) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def _flatten(v, levels=None, skip_nulls=True) -> list:
    out: list = []
    for item in _as_list(v):
        if isinstance(item, (list, tuple)) and (levels is None or levels > 0):
            out.extend(_flatten(item, None if levels is None else levels - 1, skip_nulls))
        elif item is None and skip_nulls:
            continue
        else:
            out.append(item)
    return out


def _dict2items(d, key_name="key", value_name="value"):
    if not isinstance(d, dict):
        raise TemplateError(f"dict2items requires a dictionary, got {type(d).__name__} instead.")
    return [{key_name: k, value_name: v} for k, v in d.items()]


def _items2dict(items, key_name="key", value_name="value"):
    out = {}
    for it in _as_list(items):
        if not isinstance(it, dict) or key_name not in it or value_name not in it:
            raise TemplateError(f"items2dict requires each element to have '{key_name}' and '{value_name}'")
        out[it[key_name]] = it[value_name]
    return out


def _combine(*dicts, recursive=False, list_merge="replace"):
    def merge(a, b):
        out = dict(a)
        for k, v in b.items():
            if recursive and isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = merge(out[k], v)
            else:
                out[k] = v
        return out
    res: dict = {}
    for d in dicts:
        if not isinstance(d, dict):
            raise TemplateError("|combine expects dictionaries, got " + type(d).__name__)
        res = merge(res, d)
    return res


def _b64decode(v):
    try:
        return base64.b64decode(str(v)).decode()
    except Exception as exc:
        raise TemplateError(f"b64decode failed: {exc}") from exc


def _hash(v, kind="sha1"):
    try:
        return hashlib.new(kind, str(v).encode()).hexdigest()
    except ValueError as exc:
        raise TemplateError(f"hash type {kind} is not available") from exc


def _regex_findall(v, pattern, **_):
    return re.findall(pattern, str(v))


def _regex_escape(v, **_):
    return re.escape(str(v))


def _unique(v):
    out: list = []
    for i in _as_list(v):
        if i not in out:
            out.append(i)
    return out


def _union(a, b):
    return _unique(_as_list(a) + _as_list(b))


def _intersect(a, b):
    return [i for i in _unique(a) if i in _as_list(b)]


def _difference(a, b):
    return [i for i in _unique(a) if i not in _as_list(b)]


def _symdiff(a, b):
    return _difference(a, b) + _difference(b, a)


def _zip(a, *rest, **_):
    return [list(t) for t in zip(_as_list(a), *[_as_list(r) for r in rest])]


def _zip_longest(a, *rest, fillvalue=None, **_):
    import itertools
    return [list(t) for t in itertools.zip_longest(_as_list(a), *[_as_list(r) for r in rest], fillvalue=fillvalue)]


def _product(a, *rest):
    import itertools
    return [list(t) for t in itertools.product(_as_list(a), *[_as_list(r) for r in rest])]


def _subelements(obj, sub, skip_missing=False):
    out = []
    for item in _as_list(obj):
        children = item.get(sub) if isinstance(item, dict) else None
        if children is None:
            if skip_missing:
                continue
            raise TemplateError(f"could not find '{sub}' key in iterated item")
        for c in _as_list(children):
            out.append([item, c])
    return out


def _human_readable(v, **_):
    n = float(v)
    for unit in ("Bytes", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.2f} {unit}" if unit != "Bytes" else f"{int(n)} Bytes"
        n /= 1024
    return str(v)


def _plain(v):
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    if isinstance(v, (bool, int, float)) or v is None:
        return v
    return str(v)


def _to_nice_yaml(v, indent=2, **_):
    return yaml.safe_dump(_plain(v), default_flow_style=False, indent=indent)


def _splitext(v):
    root, ext = posixpath.splitext(str(v))
    return [root, ext]


def _type_debug(v):
    return type(v).__name__


def _comment(text, style="plain", **_):
    prefix = {"plain": "# ", "erlang": "% ", "c": "// ", "cblock": " * "}.get(style, "# ")
    return "\n".join(prefix + line for line in str(text).splitlines())


def _password_hash(*_a, **_k):
    raise TemplateError("password_hash needs a real crypt library, which the training model does not include; use a vaulted value")


def _json_query(*_a, **_k):
    raise TemplateError("json_query needs the community.general collection and jmespath, which the training model does not include")


def _ipaddr(*_a, **_k):
    raise TemplateError("ipaddr needs the ansible.utils collection, which the training model does not include")


FILTERS: dict[str, Any] = {
    "dict2items": _dict2items, "items2dict": _items2dict, "combine": _combine, "flatten": _flatten,
    "b64decode": _b64decode, "hash": _hash, "checksum": lambda v: _hash(v, "sha1"), "md5": lambda v: _hash(v, "md5"),
    "sha256": lambda v: _hash(v, "sha256"),
    "regex_findall": _regex_findall, "regex_escape": _regex_escape, "unique": _unique, "union": _union, "intersect": _intersect,
    "difference": _difference, "symmetric_difference": _symdiff, "zip": _zip, "zip_longest": _zip_longest, "product": _product,
    "subelements": _subelements, "human_readable": _human_readable, "to_nice_yaml": _to_nice_yaml, "to_yaml": lambda v, **k: yaml.safe_dump(_plain(v), default_flow_style=False),
    "to_nice_json": lambda v, **k: json.dumps(_plain(v), indent=4, sort_keys=True), "from_yaml": yaml.safe_load,
    "splitext": _splitext, "type_debug": _type_debug, "comment": _comment, "expanduser": lambda v: str(v).replace("~", "/runner", 1),
    "realpath": lambda v: posixpath.normpath(str(v)), "to_uuid": lambda v: hashlib.md5(str(v).encode()).hexdigest(),
    "password_hash": _password_hash, "json_query": _json_query, "ipaddr": _ipaddr,
    "path_join": lambda v: posixpath.join(*[str(p) for p in _as_list(v)]),
    "shuffle": lambda v: list(v), "random": lambda v, *a, **k: _as_list(v)[0] if _as_list(v) else None,
    "from_json": json.loads, "to_json": lambda v, **k: json.dumps(_plain(v)), "quote": shlex.quote,
    "b64encode": lambda v: base64.b64encode(str(v).encode()).decode(),
    "split": lambda v, sep=None: str(v).split(sep),
}


def _res(r) -> dict:
    return r if isinstance(r, dict) else {}


TESTS: dict[str, Any] = {
    "subset": lambda a, b: set(_as_list(a)) <= set(_as_list(b)), "superset": lambda a, b: set(_as_list(a)) >= set(_as_list(b)),
    "contains": lambda a, b: b in a, "truthy": lambda v: bool(v), "falsy": lambda v: not v,
    "regex": lambda v, p, **k: bool(re.search(p, str(v))),
    "file": lambda v: False, "directory": lambda v: False, "exists": lambda v: False,
    "finished": lambda r: bool(_res(r).get("finished", True)), "started": lambda r: True,
    "any": lambda v: any(_as_list(v)), "all": lambda v: all(_as_list(v)),
    "version_compare": None,
}
TESTS.pop("version_compare")


def install(env) -> None:
    env.filters.update(FILTERS)
    for name in list(env.filters):
        if "." not in name:
            env.filters.setdefault(f"ansible.builtin.{name}", env.filters[name])
    for name, fn in TESTS.items():
        env.tests.setdefault(name, fn)
    for name in list(env.tests):
        if "." not in name:
            env.tests.setdefault(f"ansible.builtin.{name}", env.tests[name])
    env.globals["lookup"] = lookup
    env.globals["query"] = query
    env.globals["q"] = query
    env.globals["omit"] = OMIT


def _project_file(run, name: str):
    files = (run.files if run is not None else {}) or {}
    for cand in (name, f"files/{name}", f"templates/{name}"):
        if cand in files:
            return files[cand]
    return None


@pass_context
def lookup(ctx, plugin: str, *terms, wantlist: bool = False, **kw):
    res = _lookup(ctx, plugin, terms, kw)
    if wantlist:
        return res
    if len(res) == 1:
        return res[0]
    return ",".join(str(r) for r in res)


@pass_context
def query(ctx, plugin: str, *terms, **kw):
    return _lookup(ctx, plugin, terms, kw)


def _lookup(ctx, plugin: str, terms: tuple, kw: dict) -> list:
    name = str(plugin).split(".")[-1]
    run = CUR_RUN.get()
    flat = _flatten(list(terms))
    if name == "env":
        return [EE_ENV.get(str(t), "") for t in flat]
    if name == "file":
        out = []
        for t in flat:
            text = _project_file(run, str(t))
            if text is None:
                raise TemplateError(f"could not locate file in lookup: {t}")
            out.append(text.rstrip("\n") if not kw.get("rstrip") is False else text)
        return out
    if name == "template":
        out = []
        for t in flat:
            text = _project_file(run, str(t))
            if text is None:
                raise TemplateError(f"the template file {t} could not be found for the lookup")
            from .awx_runner import ENV
            out.append(ENV.from_string(text).render(**{k: v for k, v in ctx.get_all().items()}))
        return out
    if name in ("items", "list"):
        return _flatten(list(terms), levels=1, skip_nulls=False) if name == "items" else list(terms)
    if name == "flattened":
        return _flatten(list(terms))
    if name == "dict":
        out = []
        for t in terms:
            out.extend(_dict2items(t))
        return out
    if name == "vars":
        out = []
        for t in flat:
            key = str(t)
            val = ctx.get(key)
            if val is None and key not in ctx.get_all():
                if "default" in kw:
                    val = kw["default"]
                else:
                    raise TemplateError(f"No variable found with this name: {key}")
            out.append(val)
        return out
    if name == "sequence":
        out = []
        for t in flat:
            spec = dict(re.findall(r"(\w+)=(\S+)", str(t))) if isinstance(t, str) else dict(t)
            m = re.match(r"^(\d+)-(\d+)$", str(t)) if isinstance(t, str) else None
            if m:
                spec = {"start": m.group(1), "end": m.group(2)}
            spec.update(kw)
            try:
                start, stride = int(spec.get("start", 1)), int(spec.get("stride", 1))
                end = int(spec["end"]) if "end" in spec else start + int(spec["count"]) * stride - 1
            except (KeyError, ValueError) as exc:
                raise TemplateError("lookup('sequence') needs start/end or count integers") from exc
            if stride == 0 or abs(end - start) > 1000:
                raise TemplateError("sequence is empty or too large for the training model")
            fmt = spec.get("format", "%d")
            rng = range(start, end + (1 if stride > 0 else -1), stride)
            out.extend(fmt % i for i in rng)
        return out
    if name == "first_found":
        for t in flat:
            if _project_file(run, str(t)) is not None:
                return [str(t)]
        if kw.get("skip"):
            return []
        raise TemplateError("No file was found when using first_found.")
    raise TemplateError(f"lookup plugin '{plugin}' is not available in the training model (the control node has no network, shell or secret store)")
