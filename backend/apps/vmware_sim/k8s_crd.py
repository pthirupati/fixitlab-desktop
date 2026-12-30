"""CustomResourceDefinitions (apiextensions.k8s.io/v1): the definition's own rules, structural schema validation,
defaulting and strict field checking of custom resources, and their printer columns.

A custom resource here is data the API server stores: nothing acts on it (operators and controllers you deploy are not
run by this model). Schema features that are not evaluated (CEL rules, allOf/anyOf/oneOf/not, list types, conversion
webhooks, the scale subresource) are refused when the definition is created, never silently ignored.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any

from . import k8s_model as M
from .k8s_model import K8sError

CLEANUP = "customresourcecleanup.apiextensions.k8s.io"
TYPES = ("object", "array", "string", "integer", "number", "boolean")
FORMATS = ("int32", "int64", "date-time")
SCHEMA_KEYS = {"type", "properties", "required", "items", "enum", "pattern", "minLength", "maxLength", "minimum", "maximum",
               "exclusiveMinimum", "exclusiveMaximum", "minItems", "maxItems", "minProperties", "maxProperties", "nullable",
               "default", "format", "description", "title", "example", "additionalProperties",
               "x-kubernetes-preserve-unknown-fields", "x-kubernetes-int-or-string"}
_IMPLICIT = ("apiVersion", "kind", "metadata")


def _q(v: Any) -> str:
    return json.dumps(v) if isinstance(v, (str, bool)) or v is None else str(v)


def _type_of(v: Any) -> str:
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "null" if v is None else "object"


# --------------------------------------------------------------------------- the definition itself

def validate_definition(state: dict, o: dict, old: dict | None, inv) -> None:
    """`inv(field, message)` builds the API error for the object."""
    spec = o.get("spec") or {}
    names = spec.get("names") or {}
    group, plural, kind = spec.get("group"), names.get("plural"), names.get("kind")
    for field, value in (("spec.group", group), ("spec.names.plural", plural), ("spec.names.kind", kind)):
        if not value:
            raise inv(field, "Required value")
    if "." not in group:
        raise inv("spec.group", f'Invalid value: "{group}": should be a domain with at least one dot')
    if M.name_of(o) != f"{plural}.{group}":
        raise inv("metadata.name", f'Invalid value: "{M.name_of(o)}": must be spec.names.plural+"."+spec.group')
    if spec.get("scope") not in ("Namespaced", "Cluster"):
        raise inv("spec.scope", f'Unsupported value: "{spec.get("scope", "")}": supported values: "Cluster", "Namespaced"'
                  if spec.get("scope") else "Required value")
    if (spec.get("conversion") or {}).get("strategy", "None") != "None":
        raise K8sError("error: conversion webhooks are not modelled by this simulator (only conversion strategy None)")
    if old is not None:
        for field in ("group", "scope"):
            if spec.get(field) != old["spec"].get(field):
                raise inv(f"spec.{field}", f'Invalid value: "{spec.get(field)}": field is immutable')
        if kind != old["spec"]["names"]["kind"] or plural != old["spec"]["names"]["plural"]:
            raise inv("spec.names", "Invalid value: changing the kind or plural name is not modelled by this simulator")
    else:
        taken = {w for k, v in M.KINDS.items() for w in (k.lower(), v[0], *v[3])}
        wanted = [kind.lower(), plural, *(names.get("shortNames") or [])]
        clash = next((w for w in wanted if w in taken), None)
        if clash:
            raise K8sError(f'error: the name "{clash}" is already used by another resource; this simulator does not model '
                           "two resources sharing a name")
    versions = spec.get("versions") or []
    if not versions:
        raise inv("spec.versions", "Required value: must have at least one version")
    if sum(1 for v in versions if v.get("storage")) != 1:
        raise inv("spec.versions", "Invalid value: must have exactly one version marked as storage version")
    for i, v in enumerate(versions):
        path = f"spec.versions[{i}]"
        if not v.get("name"):
            raise inv(f"{path}.name", "Required value")
        if "served" not in v:
            raise inv(f"{path}.served", "Required value")
        schema = (v.get("schema") or {}).get("openAPIV3Schema")
        if not schema:
            raise inv(f"{path}.schema.openAPIV3Schema", "Required value: schemas are required")
        if "scale" in (v.get("subresources") or {}):
            raise K8sError("error: the scale subresource of a custom resource is not modelled by this simulator")
        if schema.get("type") != "object":
            raise inv(f"{path}.schema.openAPIV3Schema.type", "Required value: must not be empty at the root")
        _check_schema(schema, f"{path}.schema.openAPIV3Schema", inv)


def _check_schema(s: Any, path: str, inv) -> None:
    if not isinstance(s, dict):
        raise inv(path, "Invalid value: must be a schema object")
    for key in s:
        if key not in SCHEMA_KEYS:
            raise K8sError(f"error: {path}.{key}: this OpenAPI keyword is not modelled by this simulator, so the "
                           "CustomResourceDefinition is refused rather than accepted without enforcing it")
    loose = s.get("x-kubernetes-int-or-string") or s.get("x-kubernetes-preserve-unknown-fields")
    if "type" not in s and not loose:
        raise inv(f"{path}.type", "Required value: must not be empty for specified object fields")
    if "type" in s and s["type"] not in TYPES:
        raise inv(f"{path}.type", f'Unsupported value: "{s["type"]}": supported values: ' + ", ".join(f'"{t}"' for t in TYPES))
    if "format" in s and s["format"] not in FORMATS:
        raise K8sError(f'error: {path}.format: the format "{s["format"]}" is not modelled by this simulator')
    if "pattern" in s:
        try:
            re.compile(s["pattern"])
        except (re.error, TypeError):
            raise inv(f"{path}.pattern", f"Invalid value: {_q(s['pattern'])}: must be a valid regular expression") from None
    for name, sub in (s.get("properties") or {}).items():
        if path.endswith("openAPIV3Schema") and name in _IMPLICIT:
            continue
        _check_schema(sub, f"{path}.properties[{name}]", inv)
    if s.get("type") == "array":
        if "items" not in s:
            raise inv(f"{path}.items", "Required value: must be specified")
        _check_schema(s["items"], f"{path}.items", inv)
    if isinstance(s.get("additionalProperties"), dict):
        _check_schema(s["additionalProperties"], f"{path}.additionalProperties", inv)


def establish(o: dict) -> None:
    """The names are accepted and the endpoint is served: what the apiextensions controllers report."""
    names = o["spec"]["names"]
    names.setdefault("singular", names["kind"].lower())
    names.setdefault("listKind", names["kind"] + "List")
    o["spec"].setdefault("conversion", {"strategy": "None"})
    stored = next(v["name"] for v in o["spec"]["versions"] if v.get("storage"))
    o["status"] = {"acceptedNames": copy.deepcopy(names), "storedVersions": [stored], "conditions": [
        {"type": "NamesAccepted", "status": "True", "reason": "NoConflicts", "message": "no conflicts found"},
        {"type": "Established", "status": "True", "reason": "InitialNamesAccepted",
         "message": "the initial names have been accepted"}]}


# --------------------------------------------------------------------------- custom resources

def served_version(crd: dict, api_version: str) -> dict | None:
    group, _, version = (api_version or "").rpartition("/")
    if group != crd["spec"]["group"]:
        return None
    return next((v for v in crd["spec"]["versions"] if v["name"] == version and v.get("served")), None)


def apply_defaults(value: Any, schema: dict) -> Any:
    if isinstance(value, dict):
        for name, sub in (schema.get("properties") or {}).items():
            if name not in value and "default" in sub:
                value[name] = copy.deepcopy(sub["default"])
            if name in value:
                apply_defaults(value[name], sub)
        extra = schema.get("additionalProperties")
        if isinstance(extra, dict):
            for name, item in value.items():
                if name not in (schema.get("properties") or {}):
                    apply_defaults(item, extra)
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for item in value:
            apply_defaults(item, schema["items"])
    return value


def unknown_fields(value: Any, schema: dict, path: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        extra = schema.get("additionalProperties")
        keep = schema.get("x-kubernetes-preserve-unknown-fields") or schema.get("x-kubernetes-int-or-string")
        for name, item in value.items():
            where = f"{path}.{name}" if path else name
            if not path and name in _IMPLICIT:
                continue
            if name in props:
                out += unknown_fields(item, props[name], where)
            elif isinstance(extra, dict):
                out += unknown_fields(item, extra, where)
            elif not (keep or extra):
                out.append(where)
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            out += unknown_fields(item, schema["items"], f"{path}[{i}]")
    return out


def violations(value: Any, s: dict, path: str) -> list[tuple[str, str]]:
    """[(field, message)] in the wording of the apiextensions validator."""
    if value is None:
        return [] if s.get("nullable") else [(path, f'Invalid value: "null": {path} in body must be of type {s.get("type", "object")}: "null"')]
    want, got = s.get("type"), _type_of(value)
    if s.get("x-kubernetes-int-or-string"):
        if got not in ("integer", "string"):
            return [(path, f'Invalid value: "{got}": {path} in body must be of type integer,string: "{got}"')]
    elif want and got != want and not (want == "number" and got == "integer"):
        return [(path, f'Invalid value: "{got}": {path} in body must be of type {want}: "{got}"')]
    out: list[tuple[str, str]] = []

    def bad(message: str, field: str = "") -> None:
        out.append((field or path, message))

    if "enum" in s and value not in s["enum"]:
        bad(f"Unsupported value: {_q(value)}: supported values: " + ", ".join(_q(e) for e in s["enum"]))
    if got == "string":
        if "pattern" in s and not re.search(s["pattern"], value):
            bad(f"Invalid value: {_q(value)}: {path} in body should match '{s['pattern']}'")
        if "minLength" in s and len(value) < s["minLength"]:
            bad(f"Invalid value: {_q(value)}: {path} in body should be at least {s['minLength']} chars long")
        if "maxLength" in s and len(value) > s["maxLength"]:
            bad(f"Too long: may not be longer than {s['maxLength']}")
        if s.get("format") == "date-time" and not re.fullmatch(r"\d{4}-\d\d-\d\d[Tt ]\d\d:\d\d:\d\d(\.\d+)?([Zz]|[+-]\d\d:\d\d)", value):
            bad(f"Invalid value: {_q(value)}: {path} in body must be of type date-time: {_q(value)}")
    if got in ("integer", "number"):
        low, high = s.get("minimum"), s.get("maximum")
        if low is not None and (value < low or (s.get("exclusiveMinimum") and value == low)):
            word = "greater than" if s.get("exclusiveMinimum") else "greater than or equal to"
            bad(f"Invalid value: {value}: {path} in body should be {word} {low}")
        if high is not None and (value > high or (s.get("exclusiveMaximum") and value == high)):
            word = "less than" if s.get("exclusiveMaximum") else "less than or equal to"
            bad(f"Invalid value: {value}: {path} in body should be {word} {high}")
    if got == "array":
        if "minItems" in s and len(value) < s["minItems"]:
            bad(f"Invalid value: {len(value)}: {path} in body should have at least {s['minItems']} items")
        if "maxItems" in s and len(value) > s["maxItems"]:
            bad(f"Too many: {len(value)}: must have at most {s['maxItems']} items")
        for i, item in enumerate(value):
            out += violations(item, s.get("items") or {}, f"{path}[{i}]")
    if got == "object":
        props = s.get("properties") or {}
        for name in s.get("required") or []:
            if name not in value and not (not path and name in _IMPLICIT):
                bad("Required value", f"{path}.{name}" if path else name)
        if "minProperties" in s and len(value) < s["minProperties"]:
            bad(f"Invalid value: {len(value)}: {path} in body should have at least {s['minProperties']} properties")
        if "maxProperties" in s and len(value) > s["maxProperties"]:
            bad(f"Too many: {len(value)}: must have at most {s['maxProperties']} items")
        extra = s.get("additionalProperties")
        for name, item in value.items():
            if not path and name in _IMPLICIT:
                continue
            sub = props.get(name) or (extra if isinstance(extra, dict) else None)
            if sub is not None:
                out += violations(item, sub, f"{path}.{name}" if path else name)
    return out


def admit(crd: dict, o: dict, create: bool, filename: str) -> None:
    """Default, strictly decode and validate a custom resource as it is about to be stored."""
    version = served_version(crd, o.get("apiVersion", ""))
    if version is None:
        raise K8sError(f'error: resource mapping not found for name: "{M.name_of(o)}" namespace: "" from "{filename or "STDIN"}": '
                       f'no matches for kind "{o["kind"]}" in version "{o.get("apiVersion")}"\nensure CRDs are installed first')
    schema = version["schema"]["openAPIV3Schema"]
    apply_defaults(o, schema)
    extra = unknown_fields(o, schema)
    verb = "creating" if create else "applying patch to"
    if extra:
        raise K8sError(f'Error from server (BadRequest): error when {verb} "{filename or "STDIN"}": {o["kind"]} in version '
                       f'"{version["name"]}" cannot be handled as a {o["kind"]}: strict decoding error: '
                       + ", ".join(f'unknown field "{f}"' for f in extra))
    found = violations(o, schema, "")
    if found:
        qual = f'{o["kind"]}.{crd["spec"]["group"]}'
        lines = [f"{field}: {message}" for field, message in found]
        if create:
            body = lines[0] if len(lines) == 1 else "[" + ", ".join(lines) + "]"
            raise K8sError(f'Error from server (Invalid): error when creating "{filename or "STDIN"}": {qual} "{M.name_of(o)}" is invalid: {body}')
        body = lines[0] if len(lines) == 1 else "\n" + "\n".join(f"* {line}" for line in lines)
        raise K8sError(f'The {o["kind"]} "{M.name_of(o)}" is invalid: {body}')
    o["apiVersion"] = f'{crd["spec"]["group"]}/{M.crd_version(crd)}'  # conversion strategy None only changes the version


# --------------------------------------------------------------------------- kubectl get / describe

def columns(state: dict, kind: str, items: list[dict], wide: bool) -> tuple[list[str], list[list[str]]]:
    from . import k8s_kubectl_ext as KX
    crd = M.custom_definitions()[kind]
    version = next(v for v in crd["spec"]["versions"] if v["name"] == M.crd_version(crd))
    extra = [c for c in version.get("additionalPrinterColumns") or [] if wide or not int(c.get("priority", 0))]
    if not extra:
        return ["NAME", "AGE"], [[M.name_of(o), M.age(state, o)] for o in items]

    def cell(o: dict, column: dict) -> str:
        path = column.get("jsonPath") or ""
        if path == ".metadata.creationTimestamp":
            return M.age(state, o)
        try:
            return KX.jsonpath("{" + path + "}", M.public(o))
        except K8sError:
            return ""

    return (["NAME"] + [c["name"].upper() for c in extra],
            [[M.name_of(o)] + [cell(o, c) for c in extra] for o in items])


def _title(key: str) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", key)) or key


def _tree(value: Any, indent: int) -> list[str]:
    pad = " " * indent
    if isinstance(value, dict):
        out = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{_title(k)}:")
                out += _tree(v, indent + 2)
            else:
                out.append(f"{pad}{(_title(k) + ':').ljust(22)}{v if not isinstance(v, bool) else str(v).lower()}")
        return out
    out = []
    for item in value:
        if isinstance(item, (dict, list)):
            out += _tree(item, indent + 2)
        else:
            out.append(f"{pad}{item}")
    return out


def describe_lines(o: dict) -> list[str]:
    """API Version, Kind, Metadata and every remaining top level field, as kubectl prints an unstructured object."""
    md = M.public(o)["metadata"]
    shown = {k: md[k] for k in ("creationTimestamp", "deletionTimestamp", "finalizers", "generation", "resourceVersion", "uid") if md.get(k)}
    out = [f"{'API Version:'.ljust(24)}{o['apiVersion']}", f"{'Kind:'.ljust(24)}{o['kind']}", "Metadata:", *_tree(shown, 2)]
    for key, value in M.public(o).items():
        if key in _IMPLICIT:
            continue
        if isinstance(value, (dict, list)):
            out += [f"{_title(key)}:", *_tree(value, 2)]
        else:
            out.append(f"{(_title(key) + ':').ljust(24)}{value}")
    return out
