"""Shared helpers for the configuration-driven labs (OpenTelemetry Collector, Istio-like service mesh).

* strict YAML loading (duplicate keys are an error, as in the Collector's own loader and in `kubectl`),
* a tiny shell-style tokenizer,
* cache-backed session storage, same pattern as the sibling engines (JSON in the Django cache, 2 h TTL).
"""

from __future__ import annotations

import shlex
from typing import Any

import yaml
from apps.labs.provisioner.simulation import sim_store

SESSION_TTL = 7200


class YamlError(ValueError):
    pass


class _StrictLoader(yaml.SafeLoader):
    pass


def _no_dupes(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"mapping key {key!r} already defined at line {key_node.start_mark.line + 1}", key_node.start_mark)
            seen.add(key)
        except TypeError:
            pass
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_dupes)


def load_yaml_docs(text: str) -> list[Any]:
    """All documents of a (possibly multi-document) YAML text; raises YamlError with a line number."""
    try:
        return [d for d in yaml.load_all(text or "", Loader=_StrictLoader) if d is not None]
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        raise YamlError(f"yaml: {problem}{where}") from None


def load_yaml(text: str) -> Any:
    docs = load_yaml_docs(text)
    if len(docs) > 1:
        raise YamlError("yaml: expected a single document")
    return docs[0] if docs else {}


def split_cmd(line: str) -> list[str]:
    try:
        return shlex.split(line)
    except ValueError as exc:
        raise ValueError(f"unable to parse command: {exc}") from None


# ---------------------------------------------------------------------------------------------- session storage

def register(prefix: str, resources=None) -> None:
    """Keep this engine's sessions in the durable store, under the name `prefix`."""
    sim_store.register(prefix, prefix=f"{prefix}_session", ttl=SESSION_TTL, resources=resources)


def load_session(prefix: str, sid: str) -> dict | None:
    return sim_store.load(str(sid), prefix)


def save_session(prefix: str, sid: str, entry: dict) -> None:
    sim_store.save(str(sid), prefix, entry)


def drop(prefix: str, sid: str) -> None:
    sim_store.delete(str(sid), prefix)


def parse_duration(v: Any, field: str = "duration") -> float:
    """Go time.Duration strings ('200ms', '1.5s', '5m', '1h30m'), in seconds. A bare number is an error, as in the Collector."""
    import re
    if isinstance(v, bool) or v is None:
        raise ValueError(f"invalid {field}: {v!r}")
    if isinstance(v, (int, float)):
        if v == 0:
            return 0.0
        raise ValueError(f"time: missing unit in duration {v!r} for {field}")
    s = str(v).strip()
    if not s:
        raise ValueError(f"invalid {field}: empty")
    units = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1.0, "m": 60.0, "h": 3600.0}
    total, pos = 0.0, 0
    for m in re.finditer(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h)", s):
        if m.start() != pos:
            break
        total += float(m.group(1)) * units[m.group(2)]
        pos = m.end()
    if pos != len(s):
        raise ValueError(f'time: invalid duration "{s}" for {field}')
    return total
