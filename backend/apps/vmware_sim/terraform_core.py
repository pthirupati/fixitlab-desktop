"""Configuration loading, static validation, planning and applying for the Terraform lab engine.

The pipeline mirrors Terraform Core: parse every `.tf` file of the root module and of each local child module, validate the
configuration statically (`terraform validate`), then walk the dependency graph evaluating each resource block against the
refreshed state, producing per-instance actions (create / update / replace / delete / import / move). `apply` is the same
walk with the cloud actually being changed, after a clean plan. A configuration the simulator cannot model is a diagnostic,
never a silent pass.
"""

from __future__ import annotations

import copy
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from . import terraform_provider as prov
from . import terraform_provisioners as provisioners
from .terraform_lang import (
    UNKNOWN, Attr, Block, EvalCtx, ResObj, TFError, TFSet, convert, evaluate, has_unknown, is_unknown, parse_body, parse_type,
    traversals, type_name, value_type_name,
)

RESERVED_ROOTS = {"var", "local", "module", "data", "each", "count", "path", "terraform", "self"}
META_ARGS = {"count", "for_each", "depends_on", "provider", "lifecycle"}
LIFECYCLE_KEYS = {"create_before_destroy", "prevent_destroy", "ignore_changes", "replace_triggered_by"}
TOP_BLOCKS = {"terraform", "provider", "variable", "locals", "output", "resource", "data", "module", "moved", "import", "removed", "check"}


class SkipBlock(Exception):
    """A dependency failed to apply, so this block is not attempted."""


# ── configuration model ──────────────────────────────────────────────────────

@dataclass
class VarDecl:
    name: str
    block: Block
    type: Any = "any"
    has_default: bool = False
    default_expr: Any = None
    sensitive: bool = False
    nullable: bool = True
    validations: list = field(default_factory=list)   # (cond_expr, msg_expr, line, col)


@dataclass
class RBlock:
    key: str
    mode: str
    type: str
    name: str
    block: Block
    attrs: dict
    nested: list
    lifecycle: dict
    count: Attr | None
    for_each: Attr | None
    file: str
    line: int
    conds: list = field(default_factory=list)   # (kind, cond Attr, message Attr | None) for pre/postconditions
    provider: str = ""   # alias named by the `provider = aws.<alias>` meta-argument
    provisioners: list = field(default_factory=list)   # `provisioner` blocks, in order
    connection: Block | None = None

    @property
    def context(self) -> str:
        return f'{"resource" if self.mode == "managed" else "data"} "{self.type}" "{self.name}"'

    @property
    def address(self) -> str:
        return self.key if self.mode == "managed" else f"data.{self.key}"


@dataclass
class OBlock:
    name: str
    expr: Any
    sensitive: bool
    file: str
    line: int
    description: str = ""


@dataclass
class MBlock:
    name: str
    source: str
    block: Block
    attrs: dict
    count: Attr | None
    for_each: Attr | None
    file: str
    line: int


@dataclass
class ModuleCfg:
    path: str
    variables: dict = field(default_factory=dict)
    locals: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    modules: dict = field(default_factory=dict)
    moved: list = field(default_factory=list)       # (from_expr, to_expr, file, line)
    imports: list = field(default_factory=list)     # (to_expr, id_expr, file, line)
    removed: list = field(default_factory=list)     # (from_expr, destroy: bool, file, line)
    checks: list = field(default_factory=list)      # (name, [(condition Attr, error_message Attr)], file, line)
    required_version: str = ""
    required_providers: dict = field(default_factory=dict)   # local name -> {"source","version","line","file"}
    backend: dict | None = None                     # {"type","attrs":{name:Attr},"file","line"}
    providers: list = field(default_factory=list)
    files: list = field(default_factory=list)


@dataclass
class Config:
    root: ModuleCfg
    modules: dict            # path -> ModuleCfg (includes root at "")
    errors: list             # TFError list (syntax / load problems)
    files: dict


def _dir_of(name: str) -> str:
    return name.rsplit("/", 1)[0] if "/" in name else ""


def tf_files_in(files: dict, directory: str) -> dict:
    out = {}
    for name, content in (files or {}).items():
        if isinstance(name, str) and name.endswith(".tf") and isinstance(content, str) and _dir_of(name) == directory:
            out[name] = content
    return out


def _static_str(attr: Attr | None) -> str | None:
    if attr is None:
        return None
    e = attr.expr
    return e[1] if e[0] == "lit" and isinstance(e[1], str) else None


def _lit_bool(attr: Attr | None, default: bool = False) -> bool:
    if attr is None:
        return default
    e = attr.expr
    return e[1] if e[0] == "lit" and isinstance(e[1], bool) else default


def load_module(files: dict, directory: str, errors: list) -> ModuleCfg:
    mc = ModuleCfg(path=directory)
    for fname, src in sorted(tf_files_in(files, directory).items()):
        mc.files.append(fname)
        try:
            body = parse_body(src, fname)
        except TFError as exc:
            errors.append(exc)
            continue
        for bl in body.blocks:
            try:
                _load_block(mc, bl, fname)
            except TFError as exc:
                errors.append(exc.anchored(fname, bl.line, bl.col))
        for a in body.attrs.values():
            errors.append(TFError("Unsupported argument", f'An argument named "{a.name}" is not expected here.', fname, a.line, a.col))
    return mc


def _dup(mc_map: dict, key: str, kind: str, bl: Block, fname: str) -> None:
    if key in mc_map:
        raise TFError(f"Duplicate {kind} definition", f"A {kind} named {key!r} was already defined at {mc_map[key].block.file if hasattr(mc_map[key], 'block') else ''}.",
                      fname, bl.line)


def _load_block(mc: ModuleCfg, bl: Block, fname: str) -> None:
    t, labels, body = bl.type, bl.labels, bl.body
    if t not in TOP_BLOCKS:
        raise TFError("Unsupported block type", f'Blocks of type "{t}" are not expected here.', fname, bl.line, bl.col)
    if t == "terraform":
        rv = body.attrs.get("required_version")
        if rv is not None:
            mc.required_version = _static_str(rv) or ""
        for sub in body.blocks:
            if sub.type == "required_providers":
                for name, a in sub.body.attrs.items():
                    e = a.expr
                    entry = {"source": f"hashicorp/{name}", "version": "", "line": a.line, "file": fname}
                    if e[0] == "obj":
                        for k, v in e[1]:
                            kn = k[1] if k[0] == "lit" else (k[1] if k[0] == "trav" else "")
                            if kn in ("source", "version") and v[0] == "lit":
                                entry[kn] = v[1]
                    elif e[0] == "lit" and isinstance(e[1], str):
                        entry["version"] = e[1]
                    mc.required_providers[name] = entry
            elif sub.type == "backend":
                if not sub.labels:
                    raise TFError("Missing backend type", "The backend block requires a type label.", fname, sub.line)
                mc.backend = {"type": sub.labels[0], "attrs": sub.body.attrs, "file": fname, "line": sub.line}
            elif sub.type not in ("cloud", "provider_meta", "experiments"):
                raise TFError("Unsupported block type", f'Blocks of type "{sub.type}" are not expected here.', fname, sub.line)
        return
    if t == "provider":
        mc.providers.append({"name": labels[0] if labels else "", "attrs": body.attrs, "file": fname, "line": bl.line})
        return
    if t == "variable":
        if len(labels) != 1:
            raise TFError("Missing name for variable", "All variable blocks must have 1 labels (name).", fname, bl.line)
        v = VarDecl(name=labels[0], block=bl)
        for k in body.attrs:
            if k not in ("type", "default", "description", "sensitive", "nullable", "ephemeral"):
                a = body.attrs[k]
                raise TFError("Unsupported argument", f'An argument named "{k}" is not expected here.', fname, a.line, a.col)
        if "type" in body.attrs:
            try:
                v.type = parse_type(body.attrs["type"].expr)
            except TFError as exc:
                raise exc.anchored(fname, body.attrs["type"].line, body.attrs["type"].col, f'variable "{labels[0]}"')
        if "default" in body.attrs:
            v.has_default, v.default_expr = True, body.attrs["default"].expr
        v.sensitive = _lit_bool(body.attrs.get("sensitive"))
        v.nullable = _lit_bool(body.attrs.get("nullable"), True)
        for sub in body.blocks:
            if sub.type == "validation":
                cond, msg = sub.body.attrs.get("condition"), sub.body.attrs.get("error_message")
                if cond is None or msg is None:
                    missing = "condition" if cond is None else "error_message"
                    raise TFError("Missing required argument", f'The argument "{missing}" is required, but no definition was found.', fname, sub.line)
                v.validations.append((cond.expr, msg.expr, cond.line, cond.col))
            else:
                raise TFError("Unsupported block type", f'Blocks of type "{sub.type}" are not expected here.', fname, sub.line)
        _dup(mc.variables, v.name, "variable", bl, fname)
        mc.variables[v.name] = v
        return
    if t == "locals":
        for name, a in body.attrs.items():
            if name in mc.locals:
                raise TFError("Duplicate local value definition", f'A local value named "{name}" was already defined.', fname, a.line)
            mc.locals[name] = a
        return
    if t == "output":
        if len(labels) != 1:
            raise TFError("Missing name for output", "All output blocks must have 1 labels (name).", fname, bl.line)
        if "value" not in body.attrs:
            raise TFError("Missing required argument", 'The argument "value" is required, but no definition was found.', fname, bl.line)
        for k, a in body.attrs.items():
            if k not in ("value", "description", "sensitive", "depends_on", "precondition"):
                raise TFError("Unsupported argument", f'An argument named "{k}" is not expected here.', fname, a.line, a.col)
        mc.outputs[labels[0]] = OBlock(labels[0], body.attrs["value"].expr, _lit_bool(body.attrs.get("sensitive")), fname, bl.line,
                                       _static_str(body.attrs.get("description")) or "")
        return
    if t in ("resource", "data"):
        want = 2
        if len(labels) != want:
            raise TFError(f"Missing {'name' if len(labels) == 1 else 'type and name'} for {t}",
                          f"All {t} blocks must have 2 labels (type, name).", fname, bl.line)
        mode = "managed" if t == "resource" else "data"
        key = f"{labels[0]}.{labels[1]}"
        store = mc.resources if mode == "managed" else mc.data
        if key in store:
            raise TFError(f"Duplicate {t} configuration", f'A {t} named "{labels[0]}" "{labels[1]}" was already declared at {store[key].file}:{store[key].line}. '
                          f"Resource names must be unique per type in each module.", fname, bl.line)
        life: dict = {}
        conds: list = []
        nested: list[Block] = []
        provs: list[Block] = []
        connection = None
        for sub in body.blocks:
            if sub.type == "lifecycle":
                for k, a in sub.body.attrs.items():
                    if k not in LIFECYCLE_KEYS:
                        raise TFError("Unsupported argument", f'An argument named "{k}" is not expected here.', fname, a.line, a.col)
                    life[k] = a
                for cb in sub.body.blocks:
                    if cb.type not in ("precondition", "postcondition"):
                        raise TFError("Unsupported block type", f'Blocks of type "{cb.type}" are not expected here.', fname, cb.line)
                    cond, msg = cb.body.attrs.get("condition"), cb.body.attrs.get("error_message")
                    if cond is None or msg is None:
                        missing = "condition" if cond is None else "error_message"
                        raise TFError("Missing required argument", f'The argument "{missing}" is required, but no definition was found.', fname, cb.line)
                    conds.append((cb.type, cond, msg))
            elif sub.type in ("provisioner", "connection") and mode == "managed":
                if sub.type == "provisioner":
                    provs.append(sub)
                elif connection is None:
                    connection = sub
                else:
                    raise TFError("Duplicate connection block", "Each resource may have only one connection block.", fname, sub.line)
            else:
                nested.append(sub)
        attrs, alias = dict(body.attrs), ""
        ref = attrs.pop("provider", None)
        if ref is not None:
            e = ref.expr
            if e[0] == "trav" and len(e) > 2 and len(e[2]) == 1 and e[2][0][0] == "attr":
                alias = e[2][0][1]
            elif not (e[0] == "trav" and e[1] == labels[0].split("_")[0] and (len(e) < 3 or not e[2])):
                raise TFError("Invalid provider reference", "The provider argument must be a reference such as aws or aws.<alias>.", fname, ref.line, ref.col)
        store[key] = RBlock(key, mode, labels[0], labels[1], bl, attrs, nested, life,
                            body.attrs.get("count"), body.attrs.get("for_each"), fname, bl.line, conds, alias, provs, connection)
        return
    if t == "module":
        if len(labels) != 1:
            raise TFError("Missing name for module", "All module blocks must have 1 labels (name).", fname, bl.line)
        src = _static_str(body.attrs.get("source"))
        if src is None:
            raise TFError("Missing required argument", 'The argument "source" is required, but no definition was found.', fname, bl.line)
        if body.blocks:
            raise TFError("Unsupported block type", f'Blocks of type "{body.blocks[0].type}" are not expected here.', fname, body.blocks[0].line)
        mc.modules[labels[0]] = MBlock(labels[0], src, bl, dict(body.attrs), body.attrs.get("count"), body.attrs.get("for_each"), fname, bl.line)
        return
    if t == "moved":
        fr, to = body.attrs.get("from"), body.attrs.get("to")
        if fr is None or to is None:
            raise TFError("Missing required argument", 'The arguments "from" and "to" are required in a moved block.', fname, bl.line)
        mc.moved.append((fr.expr, to.expr, fname, bl.line))
        return
    if t == "removed":
        fr = body.attrs.get("from")
        if fr is None:
            raise TFError("Missing required argument", 'The argument "from" is required, but no definition was found.', fname, bl.line)
        destroy = True
        for sub in body.blocks:
            if sub.type != "lifecycle":
                raise TFError("Unsupported block type", f'Blocks of type "{sub.type}" are not expected here.', fname, sub.line)
            d = sub.body.attrs.get("destroy")
            if d is not None:
                destroy = d.expr != ("lit", False)
        mc.removed.append((fr.expr, destroy, fname, bl.line))
        return
    if t == "import":
        to, iid = body.attrs.get("to"), body.attrs.get("id")
        if to is None or iid is None:
            raise TFError("Missing required argument", 'The arguments "to" and "id" are required in an import block.', fname, bl.line)
        mc.imports.append((to.expr, iid.expr, fname, bl.line))
        return
    if t == "check":
        if len(labels) != 1:
            raise TFError("Missing name for check", "All check blocks must have 1 labels (name).", fname, bl.line)
        asserts = []
        for sub in body.blocks:
            if sub.type != "assert":
                raise TFError("Unsupported block type", f'Blocks of type "{sub.type}" are not expected here. This simulator supports only "assert" inside check blocks.',
                              fname, sub.line)
            cond, msg = sub.body.attrs.get("condition"), sub.body.attrs.get("error_message")
            if cond is None or msg is None:
                missing = "condition" if cond is None else "error_message"
                raise TFError("Missing required argument", f'The argument "{missing}" is required, but no definition was found.', fname, sub.line)
            asserts.append((cond, msg))
        if not asserts:
            raise TFError("Missing assert blocks", "Check blocks must have at least one assert block.", fname, bl.line)
        if any(c[0] == labels[0] for c in mc.checks):
            raise TFError("Duplicate check configuration", f'A check block named "{labels[0]}" was already declared.', fname, bl.line)
        mc.checks.append((labels[0], asserts, fname, bl.line))
        return


def resolve_source(parent_dir: str, source: str) -> str | None:
    if source.startswith("./") or source.startswith("../"):
        return posixpath.normpath(posixpath.join(parent_dir, source)) if parent_dir else posixpath.normpath(source)
    return None


def load_config(files: dict) -> Config:
    errors: list[TFError] = []
    modules: dict[str, ModuleCfg] = {}
    pending = [""]
    while pending:
        d = pending.pop()
        if d in modules:
            continue
        mc = load_module(files, d, errors)
        modules[d] = mc
        for call in mc.modules.values():
            tgt = resolve_source(d, call.source)
            if tgt is not None and tgt not in modules:
                pending.append(tgt)
    return Config(modules[""], modules, errors, files)


# ── static validation (terraform validate) ───────────────────────────────────

def _err(summary: str, detail: str, file: str, line: int, ctx: str = "") -> TFError:
    return TFError(summary, detail, file, line, 0, ctx)


def _walk_attr_exprs(rb_attrs: dict, nested: list, lifecycle: dict):
    for a in rb_attrs.values():
        yield a
    for blk in nested:
        yield from _walk_attr_exprs(blk.body.attrs, blk.body.blocks, {})


def _iterator_names(blocks: list) -> set[str]:
    """Names bound by `dynamic` blocks (default: the block label, or `iterator`), including nested dynamics."""
    names: set[str] = set()
    for blk in blocks:
        if blk.type == "dynamic" and blk.labels:
            it = blk.body.attrs.get("iterator")
            names.add(it.expr[1] if it is not None and it.expr[0] == "trav" else blk.labels[0])
            for sub in blk.body.blocks:
                if sub.type == "content":
                    names |= _iterator_names(sub.body.blocks)
    return names


def _static_blocks(blocks: list, out: list[TFError] | None = None, ctx: str = "", file: str = "") -> list:
    """Nested blocks with `dynamic` blocks replaced by their `content` (typed by the dynamic label) and `timeouts` dropped."""
    res = []
    for blk in blocks:
        if blk.type == "timeouts":
            continue
        if blk.type == "dynamic":
            if len(blk.labels) != 1:
                if out is not None:
                    out.append(_err("Missing block type for dynamic", "All dynamic blocks must have 1 labels (block type).", file, blk.line, ctx))
                continue
            content = [b for b in blk.body.blocks if b.type == "content"]
            if "for_each" not in blk.body.attrs:
                if out is not None:
                    out.append(_err("Missing required argument", 'The argument "for_each" is required, but no definition was found.', file, blk.line, ctx))
                continue
            if len(content) != 1:
                if out is not None:
                    out.append(_err("Missing dynamic content block" if not content else "Too many dynamic content blocks",
                                    'A dynamic block requires exactly one "content" block.', file, blk.line, ctx))
                continue
            for k, a in blk.body.attrs.items():
                if k not in ("for_each", "iterator", "labels") and out is not None:
                    out.append(_err("Unsupported argument", f'An argument named "{k}" is not expected here.', file, a.line, ctx))
            inner = Block(blk.labels[0], [], content[0].body, blk.line, blk.col, blk.file)
            res.extend(_static_blocks([inner], out, ctx, file))
            continue
        res.append(blk)
    return res


def validate_config(cfg: Config) -> list[TFError]:
    out: list[TFError] = list(cfg.errors)
    if out:
        return out
    for path, mc in cfg.modules.items():
        label = f"module {path or 'root'}"
        _validate_module(cfg, mc, out)
    cyc = _find_cycle(cfg)
    if cyc:
        out.append(TFError("Cycle: " + ", ".join(cyc), ""))
    return out


def _validate_module(cfg: Config, mc: ModuleCfg, out: list[TFError]) -> None:
    where = "the root module" if not mc.path else f"module.{posixpath.basename(mc.path)}"
    for rb in list(mc.resources.values()) + list(mc.data.values()):
        _validate_rblock(cfg, mc, rb, out, where)
    for fr, _destroy, rfile, rline in mc.removed:
        if fr[0] == "trav" and fr[2] and fr[2][0][0] == "attr" and f"{fr[1]}.{fr[2][0][1]}" in mc.resources:
            out.append(_err("Removed resource still exists", f'The configuration still declares resource "{fr[1]}" "{fr[2][0][1]}"; a removed block may only be used after '
                            f'the resource block has been deleted from the configuration.', rfile, rline))
    for ob in mc.outputs.values():
        _validate_refs(cfg, mc, ob.expr, ob.file, ob.line, f'output "{ob.name}"', out, where, {})
    for name, asserts, cfile, _line in mc.checks:
        for cond, msg in asserts:
            for a in (cond, msg):
                _validate_refs(cfg, mc, a.expr, cfile, a.line, f'check "{name}"', out, where, {})
    for name, a in mc.locals.items():
        _validate_refs(cfg, mc, a.expr, mc.files[0] if mc.files else "", a.line, "locals", out, where, {}, a.file or mc.files[0])
    for call in mc.modules.values():
        tgt = resolve_source(mc.path, call.source)
        ctx = f'module "{call.name}"'
        if tgt is None:
            continue   # a registry/git module is reported by `init`, which is where Terraform reports it
        child = cfg.modules.get(tgt)
        if child is None or not child.files:
            out.append(_err("Unreadable module directory", f'Unable to evaluate directory symlink: lstat {call.source}: no such file or directory\n'
                            f'The directory could not be read for module "{call.name}" at {call.file}:{call.line}.', call.file, call.line, ctx))
            continue
        for aname, a in call.attrs.items():
            if aname in ("source", "version", "count", "for_each", "depends_on", "providers"):
                continue
            if aname not in child.variables:
                out.append(_err("Unsupported argument", f'An argument named "{aname}" is not expected here.', call.file, a.line, ctx))
        for vname, vd in child.variables.items():
            if not vd.has_default and vname not in call.attrs:
                out.append(_err("Missing required argument", f'The argument "{vname}" is required, but no definition was found.', call.file, call.line, ctx))
        for aname, a in call.attrs.items():
            _validate_refs(cfg, mc, a.expr, call.file, a.line, ctx, out, where, _iter_scope(call))


def _iter_scope(rb: Any) -> dict:
    return {"count": rb.count is not None, "each": rb.for_each is not None}


def _validate_rblock(cfg: Config, mc: ModuleCfg, rb: RBlock, out: list[TFError], where: str) -> None:
    ctx = rb.context
    schema = prov.schema_for(rb.type, rb.mode)
    if schema is None:
        kind = "resource type" if rb.mode == "managed" else "data source"
        out.append(_err(f"Invalid {kind}", f'The provider hashicorp/{prov.provider_of(rb.type)} does not support {kind} "{rb.type}".', rb.file, rb.line, ctx))
        return
    if rb.count is not None and rb.for_each is not None:
        out.append(_err('Invalid combination of "count" and "for_each"',
                        'The "count" and "for_each" meta-arguments are mutually-exclusive, only one should be used to be explicit about the number of resources to be created.',
                        rb.file, rb.for_each.line, ctx))
    for name, a in rb.attrs.items():
        if name in META_ARGS:
            continue
        if name not in schema["attrs"] or "c" in schema["attrs"][name]["f"] and "o" not in schema["attrs"][name]["f"]:
            out.append(_err("Unsupported argument", f'An argument named "{name}" is not expected here.', rb.file, a.line, ctx))
    for name in prov.required_attrs(rb.type, rb.mode):
        if name not in rb.attrs:
            out.append(_err("Missing required argument", f'The argument "{name}" is required, but no definition was found.', rb.file, rb.line, ctx))
    counts: dict[str, int] = {}
    for blk in _static_blocks(rb.nested, out, ctx, rb.file):
        spec = schema.get("blocks", {}).get(blk.type)
        if spec is None:
            msg = f'Blocks of type "{blk.type}" are not expected here.'
            out.append(_err("Unsupported block type", msg, rb.file, blk.line, ctx))
            continue
        counts[blk.type] = counts.get(blk.type, 0) + 1
        for aname, a in blk.body.attrs.items():
            if aname not in spec["attrs"]:
                out.append(_err("Unsupported argument", f'An argument named "{aname}" is not expected here.', rb.file, a.line, ctx))
        for aname, aspec in spec["attrs"].items():
            if "r" in aspec["f"] and aname not in blk.body.attrs:
                out.append(_err("Missing required argument", f'The argument "{aname}" is required, but no definition was found.', rb.file, blk.line, ctx))
    for bname, spec in schema.get("blocks", {}).items():
        if spec.get("min") and counts.get(bname, 0) < spec["min"]:
            out.append(_err(f"Insufficient {bname} blocks", f'At least {spec["min"]} "{bname}" blocks are required.', rb.file, rb.line, ctx))
        if spec.get("max") and counts.get(bname, 0) > spec["max"]:
            out.append(_err(f"Too many {bname} blocks", f'No more than {spec["max"]} "{bname}" blocks are allowed', rb.file, rb.line, ctx))
    scope = _iter_scope(rb)
    scope["iters"] = _iterator_names(rb.nested)
    out.extend(provisioners.validate(rb, lambda summary, detail, line: _err(summary, detail, rb.file, line, ctx)))
    for blk in rb.provisioners + ([rb.connection] if rb.connection else []):
        blocks = [blk] + [b for b in blk.body.blocks if b.type == "connection"]
        for a in [a for b in blocks for name, a in b.body.attrs.items() if name not in provisioners.COMMON and name != "type"]:
            if blk.type == "provisioner" and provisioners.when_of(blk) == "destroy":
                if any(t[0] not in ("self", "count", "each", "path", "terraform") for t in traversals(a.expr)):
                    out.append(_err("Invalid reference from destroy provisioner",
                                    "Destroy-time provisioners and their connection configurations may only reference attributes of the related resource, via 'self', 'count.index', or 'each.key'.",
                                    rb.file, a.line, ctx))
                continue
            _validate_refs(cfg, mc, a.expr, rb.file, a.line, ctx, out, where, {**scope, "self": True})
    for a in _walk_attr_exprs(rb.attrs, rb.nested, rb.lifecycle):
        _validate_refs(cfg, mc, a.expr, rb.file, a.line, ctx, out, where, scope)
    for kind, cond, msg in rb.conds:
        for a in (cond, msg):
            _validate_refs(cfg, mc, a.expr, rb.file, a.line, ctx, out, where, {**scope, "self": kind == "postcondition"})
    for k, a in rb.lifecycle.items():
        if k == "ignore_changes" and a.expr[0] == "tuple":
            for item in a.expr[1]:
                if item[0] == "trav" and item[1] not in schema["attrs"] and item[1] != "all" and item[1] not in schema.get("blocks", {}):
                    out.append(_err("Unsupported argument", f'The attribute "{item[1]}" in ignore_changes is not defined for {rb.type}.', rb.file, a.line, ctx))


def _validate_refs(cfg: Config, mc: ModuleCfg, expr: Any, file: str, line: int, ctx: str, out: list[TFError],
                   where: str, scope: dict, fallback_file: str = "") -> None:
    file = file or fallback_file
    for root, steps, ln in traversals(expr):
        first = steps[0][1] if steps and steps[0][0] == "attr" else None
        second = steps[1][1] if len(steps) > 1 and steps[1][0] == "attr" else None
        if root in scope.get("iters", ()):
            continue
        if root == "var":
            if first is not None and first not in mc.variables:
                out.append(_err("Reference to undeclared input variable",
                                f'An input variable with the name "{first}" has not been declared. This variable can be declared with a variable "{first}" {{}} block.',
                                file, ln, ctx))
        elif root == "local":
            if first is not None and first not in mc.locals:
                out.append(_err("Reference to undeclared local value", f'A local value with the name "{first}" has not been declared.', file, ln, ctx))
        elif root == "module":
            if first is not None and first not in mc.modules:
                out.append(_err("Reference to undeclared module", f'No module call named "{first}" is declared in {where}.', file, ln, ctx))
            elif first is not None:
                call = mc.modules[first]
                tgt = resolve_source(mc.path, call.source)
                child = cfg.modules.get(tgt) if tgt is not None else None
                idx_steps = 1 if call.count is not None or call.for_each is not None else 0
                key_pos = 1 + idx_steps
                oname = steps[key_pos][1] if len(steps) > key_pos and steps[key_pos][0] == "attr" else None
                if child is not None and oname is not None and oname not in child.outputs:
                    out.append(_err("Unsupported attribute", f'This object does not have an attribute named "{oname}".', file, ln, ctx))
        elif root == "data":
            if first is not None and second is not None and f"{first}.{second}" not in mc.data:
                out.append(_err("Reference to undeclared resource",
                                f'A data resource "{first}" "{second}" has not been declared in {where}.', file, ln, ctx))
        elif root == "each":
            if not scope.get("each"):
                out.append(_err('Reference to "each" in context without for_each',
                                'The "each" object can be used only in "module" or "resource" blocks, and only when the "for_each" argument is set.', file, ln, ctx))
        elif root == "count":
            if not scope.get("count"):
                out.append(_err('Reference to "count" in non-counted context',
                                'The "count" object can only be used in "module", "resource", and "data" blocks, and only when the "count" argument is set.', file, ln, ctx))
        elif root in ("path", "terraform", "self"):
            continue
        else:
            if first is None:
                continue
            key = f"{root}.{first}"
            if key not in mc.resources:
                out.append(_err("Reference to undeclared resource", f'A managed resource "{root}" "{first}" has not been declared in {where}.', file, ln, ctx))
            else:
                rb = mc.resources[key]
                attr_step = 1
                if rb.count is not None or rb.for_each is not None:
                    attr_step = 2 if (len(steps) > 1 and steps[1][0] == "idx") else 99
                schema = prov.schema_for(rb.type)
                if schema and attr_step < len(steps) and steps[attr_step][0] == "attr":
                    an = steps[attr_step][1]
                    if an not in schema["attrs"] and an not in schema.get("blocks", {}):
                        out.append(_err("Unsupported attribute", f'This object has no argument, nested block, or exported attribute named "{an}".', file, ln, ctx))


def _refs_of_block(mc: ModuleCfg, rb: Any) -> set[str]:
    refs: set[str] = set()
    exprs = []
    if isinstance(rb, RBlock):
        exprs = [a.expr for a in _walk_attr_exprs(rb.attrs, rb.nested, rb.lifecycle)]
    elif isinstance(rb, MBlock):
        exprs = [a.expr for a in rb.attrs.values()]
    for e in exprs:
        for root, steps, _ in traversals(e):
            first = steps[0][1] if steps and steps[0][0] == "attr" else None
            if root == "data" and len(steps) >= 2:
                refs.add(f"data.{first}.{steps[1][1]}")
            elif root == "module" and first:
                refs.add(f"module.{first}")
            elif root == "local" and first and first in mc.locals:
                for r2, s2, _ in traversals(mc.locals[first].expr):
                    f2 = s2[0][1] if s2 and s2[0][0] == "attr" else None
                    if r2 not in RESERVED_ROOTS and f2:
                        refs.add(f"{r2}.{f2}")
            elif root not in RESERVED_ROOTS and first:
                refs.add(f"{root}.{first}")
    return refs


def _find_cycle(cfg: Config) -> list[str] | None:
    for mc in cfg.modules.values():
        nodes: dict[str, Any] = {}
        for k, rb in mc.resources.items():
            nodes[k] = rb
        for k, rb in mc.data.items():
            nodes[f"data.{k}"] = rb
        for k, mb in mc.modules.items():
            nodes[f"module.{k}"] = mb
        graph = {k: [r for r in _refs_of_block(mc, v) if r in nodes and r != k] for k, v in nodes.items()}
        state: dict[str, int] = {}
        stack: list[str] = []

        def dfs(n: str) -> list[str] | None:
            state[n] = 1
            stack.append(n)
            for m in graph[n]:
                if state.get(m) == 1:
                    return stack[stack.index(m):] + [m]
                if state.get(m) is None:
                    c = dfs(m)
                    if c:
                        return c
            stack.pop()
            state[n] = 2
            return None

        for n in graph:
            if state.get(n) is None:
                c = dfs(n)
                if c:
                    return c[:-1] if len(c) > 1 else c
    return None


# ── values / formatting ──────────────────────────────────────────────────────

def hcl_value(v: Any, sens: bool = False) -> str:
    if sens:
        return "(sensitive value)"
    if v is UNKNOWN:
        return "(known after apply)"
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(int(v)) if isinstance(v, float) and v == int(v) else str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(hcl_value(x) for x in v) + "]"
    if isinstance(v, dict):
        inner = ", ".join(f'{k} = {hcl_value(x)}' for k, x in v.items())
        return "{ " + inner + " }" if inner else "{}"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def plain(v: Any) -> Any:
    """JSON-safe copy (sets -> lists, no unknowns)."""
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return v


def _norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    if isinstance(v, float) and v == int(v):
        return int(v)
    return v


def _is_empty(v: Any) -> bool:
    return v is None or v == [] or v == {}


# ── instance addresses ───────────────────────────────────────────────────────

def inst_key_str(key: Any) -> str:
    if key is None:
        return ""
    if isinstance(key, int):
        return f"[{key}]"
    return f'["{key}"]'


def instance_address(mod_addr: str, rkey: str, mode: str, key: Any) -> str:
    base = rkey if mode == "managed" else f"data.{rkey}"
    pre = f"{mod_addr}." if mod_addr else ""
    return f"{pre}{base}{inst_key_str(key)}"


_ADDR_SEG = re.compile(r'\.?([A-Za-z_][\w-]*)(\[(?:\d+|"[^"]*")\])?')


def split_address(addr: str) -> list[tuple[str, Any]]:
    """'module.a["x"].aws_s3_bucket.b[0]' -> [("module",None),("a","x"),("aws_s3_bucket",None),("b",0)] (indexes attach to names)."""
    segs: list[tuple[str, Any]] = []
    pos = 0
    while pos < len(addr):
        m = _ADDR_SEG.match(addr, pos)
        if not m or m.end() == pos:
            raise ValueError(f'Invalid address "{addr}"')
        idx: Any = None
        if m.group(2):
            raw = m.group(2)[1:-1]
            idx = int(raw) if raw.isdigit() else raw.strip('"')
        segs.append((m.group(1), idx))
        pos = m.end()
    return segs


def valid_address(addr: str) -> bool:
    try:
        segs = split_address(addr.strip())
    except ValueError:
        return False
    return bool(segs)


# ── planning / applying ──────────────────────────────────────────────────────

@dataclass
class Change:
    addr: str
    rtype: str
    name: str
    module: str
    key: Any
    action: str                  # create update replace delete no-op read
    before: dict
    after: dict
    changes: dict = field(default_factory=dict)       # attr -> (before, after)
    force_new: list = field(default_factory=list)
    sens: set = field(default_factory=set)
    reason: str = ""
    cbd: bool = False
    importing: str = ""
    moved_from: str = ""
    new_id: str = ""
    block_key: str = ""
    file: str = ""
    line: int = 0
    stage: str = ""
    region: str = ""             # set when an aliased provider places the object outside the default region


class ModInst:
    def __init__(self, planner: "Planner", cfg: ModuleCfg, address: str, parent: "ModInst | None" = None,
                 call: MBlock | None = None, scope: dict | None = None):
        self.p, self.cfg, self.address, self.parent, self.call = planner, cfg, address, parent, call
        self.call_scope = scope or {}
        self.vars: dict[str, tuple[Any, bool]] = {}
        self.locals: dict[str, tuple[Any, bool]] = {}
        self.local_busy: set[str] = set()
        self.children: dict[str, dict] = {}
        self.blocks: dict[str, "BlockResult"] = {}
        self.outputs: dict[str, tuple[Any, bool]] = {}


@dataclass
class BlockResult:
    mode: str                     # single count for_each
    insts: dict                   # key -> ResObj
    failed: bool = False


class Planner:
    def __init__(self, cfg: Config, state: dict, cloud: prov.Cloud, *, root_vars: dict, workspace: str = "default",
                 apply: bool = False, targets: list[str] | None = None, replace: list[str] | None = None,
                 destroy: bool = False, ami_registry: list | None = None, seq_start: int = 0):
        self.cfg, self.state, self.cloud = cfg, state, cloud
        self.root_vars_values = root_vars          # name -> (value, sensitive)
        self.workspace, self.apply_mode = workspace, apply
        self.targets, self.replace_addrs, self.destroy = targets or [], replace or [], destroy
        self.registry = ami_registry
        self.res = state.setdefault("resources", {})
        self.changes: list[Change] = []
        self.errors: list[TFError] = []
        self.apply_errors: list[tuple[TFError, Change]] = []
        self.order: list[str] = []
        self.root = ModInst(self, cfg.root, "")
        self.busy: set[tuple[str, str]] = set()
        self.done_blocks: dict[tuple[str, str], BlockResult] = {}
        self.stack: list[tuple[str, str]] = []
        self.importing: dict[str, str] = {}
        self.moves: list[tuple[str, str]] = []
        self.seq = seq_start
        self.touched_addrs: set[str] = set()
        self.warnings: list[str] = []
        self.deps: dict = {}
        self.skipped: set = set()
        self.touched_blocks: dict = {}
        self.replaced_ids: list = []
        self.move_origin: dict = {}
        self.block_modes: dict = {}
        self.pending_deletes: list = []     # (rtype, old_id, Change) of create_before_destroy replacements, removed after dependents moved
        self.provision_log: dict = {}       # address -> lines the provisioners printed

    # -- context ---------------------------------------------------------------
    def ctx(self, mi: ModInst, file: str, context: str, scope: dict | None = None) -> EvalCtx:
        c = EvalCtx(lambda cx, name, line, _mi=mi: self.resolve_root(_mi, cx, name, line), file, context)
        c.scope = dict(scope or {})
        return c

    def resolve_root(self, mi: ModInst, cx: EvalCtx, name: str, line: int) -> Any:
        if name == "var":
            return _Namespace(lambda n: self.var_value(mi, n, cx))
        if name == "local":
            return _Namespace(lambda n: self.local_value(mi, n, cx))
        if name == "path":
            return {"module": mi.cfg.path or ".", "root": ".", "cwd": "."}
        if name == "terraform":
            return {"workspace": self.workspace}
        if name == "module":
            return _Namespace(lambda n: self.module_value(mi, n, cx))
        if name == "data":
            return _DataNamespace(lambda t, n: self.block_value(mi, f"{t}.{n}", "data", cx))
        if name in ("each", "count", "self"):
            raise TFError(f'Reference to "{name}" is not available here', "", cx.file, line, 0, cx.context)
        return _ResNamespace(name, lambda n: self.block_value(mi, f"{name}.{n}", "managed", cx))

    # -- variables / locals ---------------------------------------------------------
    def var_value(self, mi: ModInst, name: str, cx: EvalCtx) -> Any:
        if name not in mi.vars:
            mi.vars[name] = self._compute_var(mi, name)
        v, sens = mi.vars[name]
        if sens:
            cx.touched_sensitive = True
        return v

    def _compute_var(self, mi: ModInst, name: str) -> tuple[Any, bool]:
        decl = mi.cfg.variables.get(name)
        if decl is None:
            raise TFError("Reference to undeclared input variable", f'An input variable with the name "{name}" has not been declared.')
        if mi.parent is None:
            if name not in self.root_vars_values:
                raise TFError("No value for required variable", f'The root module input variable "{name}" is not set, and has no default value. '
                              'Use a -var or -var-file command line argument to provide a value for this variable.',
                              decl.block.file, decl.block.line, 0, f'variable "{name}"')
            return self.root_vars_values[name]
        call = mi.call
        sens = decl.sensitive
        if name in call.attrs:
            pctx = self.ctx(mi.parent, call.file, f'module "{call.name}"', mi.call_scope)
            pctx.touched_sensitive = False
            raw = evaluate(call.attrs[name].expr, pctx)
            sens = sens or pctx.touched_sensitive
            try:
                val = convert(raw, decl.type)
            except ValueError as exc:
                raise TFError("Invalid value for input variable",
                              f'The given value is not suitable for module.{call.name}.var.{name} declared at {decl.block.file}:{decl.block.line},1-{len(decl.block.labels[0]) + 12}: {exc}.',
                              call.file, call.attrs[name].line, 0, f'module "{call.name}"')
        elif decl.has_default:
            val = convert(evaluate(decl.default_expr, self.ctx(mi, decl.block.file, f'variable "{name}"')), decl.type)
        else:
            raise TFError("Missing required argument", f'The argument "{name}" is required, but no definition was found.', call.file, call.line, 0, f'module "{call.name}"')
        if val is None and not decl.nullable and decl.has_default:
            val = convert(evaluate(decl.default_expr, self.ctx(mi, decl.block.file, f'variable "{name}"')), decl.type)
        check_var_validations(decl, val, sens)
        return val, sens

    def local_value(self, mi: ModInst, name: str, cx: EvalCtx) -> Any:
        if name not in mi.locals:
            if name in mi.local_busy:
                raise TFError("Cycle", f"Local value {name} refers to itself.")
            a = mi.cfg.locals.get(name)
            if a is None:
                raise TFError("Reference to undeclared local value", f'A local value with the name "{name}" has not been declared.')
            mi.local_busy.add(name)
            try:
                c2 = self.ctx(mi, a.file or (mi.cfg.files[0] if mi.cfg.files else ""), "locals")
                c2.touched_sensitive = False
                mi.locals[name] = (evaluate(a.expr, c2), c2.touched_sensitive)
            finally:
                mi.local_busy.discard(name)
        v, sens = mi.locals[name]
        if sens:
            cx.touched_sensitive = True
        return v

    # -- modules -------------------------------------------------------------------
    def module_instances(self, mi: ModInst, name: str) -> dict:
        if name not in mi.children:
            call = mi.cfg.modules.get(name)
            if call is None:
                raise TFError("Reference to undeclared module", f'No module call named "{name}" is declared.')
            tgt = resolve_source(mi.cfg.path, call.source)
            child = self.cfg.modules.get(tgt) if tgt is not None else None
            if child is None:
                raise TFError("Module not installed", f'Module "{name}" has a source Terraform cannot read: {call.source}.', call.file, call.line)
            keys, mode = self.expand(mi, call.count, call.for_each, call.file, f'module "{name}"')
            insts: dict = {}
            for key, scope in keys:
                addr = f"{mi.address + '.' if mi.address else ''}module.{name}{inst_key_str(key)}"
                insts[key] = ModInst(self, child, addr, mi, call, scope)
            mi.children[name] = {"mode": mode, "insts": insts}
        return mi.children[name]

    def module_value(self, mi: ModInst, name: str, cx: EvalCtx) -> Any:
        ex = self.module_instances(mi, name)
        vals = {k: self.module_outputs(child, cx) for k, child in ex["insts"].items()}
        if ex["mode"] == "single":
            return vals[None]
        if ex["mode"] == "count":
            return [vals[i] for i in sorted(vals)]
        return {k: vals[k] for k in vals}

    def module_outputs(self, child: ModInst, cx: EvalCtx) -> ResObj:
        out = ResObj()
        sens_names = set()
        for oname, ob in child.cfg.outputs.items():
            if oname not in child.outputs:
                c2 = self.ctx(child, ob.file, f'output "{oname}"')
                c2.touched_sensitive = False
                child.outputs[oname] = (evaluate(ob.expr, c2), ob.sensitive or c2.touched_sensitive)
            val, sens = child.outputs[oname]
            out[oname] = val
            if sens:
                sens_names.add(oname)
        out.sens = frozenset(sens_names)
        return out

    # -- count / for_each ------------------------------------------------------------
    def expand(self, mi: ModInst, count: Attr | None, for_each: Attr | None, file: str, context: str) -> tuple[list, str]:
        if count is not None:
            c = self.ctx(mi, file, context)
            val = evaluate(count.expr, c)
            if val is UNKNOWN:
                raise TFError('Invalid count argument', 'The "count" value depends on resource attributes that cannot be determined until apply, so Terraform cannot predict how many instances will be created. To work around this, use the -target argument to first apply only the resources that the count depends on.',
                              file, count.line, 0, context)
            try:
                n = convert(val, "number")
            except ValueError:
                raise TFError("Incorrect value type", f'Invalid expression: a number is required for "count".', file, count.line, 0, context)
            if n is None or n < 0 or n != int(n):
                raise TFError("Invalid count argument", f'The given "count" argument value is unsuitable: must be a non-negative whole number, got {hcl_value(n)}.',
                              file, count.line, 0, context)
            return [(i, {"count": {"index": i}}) for i in range(int(n))], "count"
        if for_each is not None:
            c = self.ctx(mi, file, context)
            val = evaluate(for_each.expr, c)
            if val is UNKNOWN or (isinstance(val, (list, dict)) and has_unknown(val if isinstance(val, dict) else list(val)) and not isinstance(val, dict)):
                raise TFError('Invalid for_each argument',
                              'The "for_each" set includes values derived from resource attributes that cannot be determined until apply, and so Terraform cannot determine the full set of keys that will identify the instances of this resource.\n\n'
                              'When working with unknown values in for_each, it\'s better to use a map value where the keys are defined statically in your configuration and where only the values contain apply-time results.\n\n'
                              'Alternatively, you could use the -target planning option to first apply only the resources that the for_each value depends on, and then apply a second time to fully converge.',
                              file, for_each.line, 0, context)
            if isinstance(val, dict):
                return [(k, {"each": {"key": k, "value": v}}) for k, v in val.items()], "for_each"
            if isinstance(val, TFSet):
                if not all(isinstance(x, str) for x in val):
                    raise TFError("Invalid for_each argument", 'The given "for_each" argument value is unsuitable: "for_each" supports maps and sets of strings, but you have provided a set containing type number.',
                                  file, for_each.line, 0, context)
                return [(k, {"each": {"key": k, "value": k}}) for k in val], "for_each"
            raise TFError("Invalid for_each argument",
                          f'The given "for_each" argument value is unsuitable: the "for_each" argument must be a map, or set of strings, and you have provided a value of type {value_type_name(val)}.',
                          file, for_each.line, 0, context)
        return [(None, {})], "single"

    # -- resource blocks --------------------------------------------------------------
    def block_value(self, mi: ModInst, key: str, mode: str, cx: EvalCtx) -> Any:
        store = mi.cfg.resources if mode == "managed" else mi.cfg.data
        rb = store.get(key)
        if rb is None:
            raise TFError("Reference to undeclared resource", f'A {"managed" if mode == "managed" else "data"} resource "{key.split(".")[0]}" "{key.split(".")[1]}" has not been declared.', cx.file, 0, 0, cx.context)
        if self.stack:
            self.deps.setdefault(self.stack[-1], set()).add((mi.address, rb.address))
        res = self.block(mi, rb)
        if res.failed:
            raise SkipBlock(rb.address)
        if res.mode == "single":
            return res.insts[None]
        if res.mode == "count":
            return [res.insts[i] for i in sorted(res.insts)]
        return dict(res.insts)

    def block(self, mi: ModInst, rb: RBlock) -> BlockResult:
        ident = (mi.address, rb.address)
        if rb.address in mi.blocks:
            return mi.blocks[rb.address]
        if ident in self.busy:
            raise TFError("Cycle", f"{ident[1]} depends on itself.", rb.file, rb.line, 0, rb.context)
        self.busy.add(ident)
        self.stack.append(ident)
        try:
            res = self._plan_block(mi, rb)
        except SkipBlock:
            res = BlockResult("single", {None: ResObj()}, failed=True)
            self.skipped.add(ident)
        finally:
            self.busy.discard(ident)
            self.stack.pop()
        mi.blocks[rb.address] = res
        self.order.append(f"{mi.address}|{rb.address}")
        return res

    def _plan_block(self, mi: ModInst, rb: RBlock) -> BlockResult:
        if rb.mode == "data":
            return self._plan_data(mi, rb)
        keys, mode = self.expand(mi, rb.count, rb.for_each, rb.file, rb.context)
        self.block_modes[instance_address(mi.address, rb.key, 'managed', None)] = mode
        insts: dict = {}
        failed = False
        seen_addrs: set[str] = set()
        for key, scope in keys:
            addr = instance_address(mi.address, rb.key, "managed", key)
            seen_addrs.add(addr)
            if self.targets and not self._targeted(addr, mi.address, rb):
                prior = self.res.get(addr)
                insts[key] = _res_obj(prior["attrs"], prior.get("sens", [])) if prior else _unknown_obj(rb.type)
                continue
            ch = self._plan_instance(mi, rb, key, scope, addr)
            self.changes.append(ch)
            if ch.action == "no-op" and not ch.importing:
                insts[key] = _res_obj(self.res[addr]["attrs"], ch.sens | set(self.res[addr].get("sens") or []))
                self._post_check(mi, rb, scope, insts[key], raise_now=True)
                continue
            if self.apply_mode and ch.action != "no-op" or (self.apply_mode and ch.importing):
                ok = self._execute(ch, mi, rb)
                if not ok:
                    failed = True
                    if addr in self.res:
                        insts[key] = _res_obj(self.res[addr]["attrs"], self.res[addr].get("sens") or [])
                    else:
                        raise SkipBlock(rb.address)
                    continue
                insts[key] = _res_obj(self.res[addr]["attrs"], self.res[addr].get("sens") or [])
                if not self._post_check(mi, rb, scope, insts[key], ch=ch):
                    failed = True
            else:
                insts[key] = self._planned_view(ch, rb)
        self.touched_blocks[(mi.address, rb.address)] = seen_addrs
        return BlockResult(mode, insts, failed)

    def _targeted(self, addr: str, mod_addr: str, rb: RBlock) -> bool:
        for t in self.targets:
            if addr == t or addr.startswith(t + "[") or addr.startswith(t + ".") or t == f"{mod_addr}.{rb.address}" or (mod_addr and mod_addr.startswith(t)):
                return True
            if (mod_addr or "") == "" and (rb.address == t):
                return True
        return False

    def _planned_view(self, ch: Change, rb: RBlock) -> ResObj:
        attrs: dict = {}
        prior = (self.res.get(ch.addr) or {}).get("attrs") or {}
        sc = prov.schema_for(rb.type) or {"attrs": {}}
        if ch.action in ("update",):
            attrs.update(prior)
        for k, spec in sc["attrs"].items():
            if "c" in spec["f"] and k not in attrs:
                attrs[k] = UNKNOWN
        attrs.update(ch.after)
        if ch.action == "replace":
            for k, spec in sc["attrs"].items():
                if "c" in spec["f"] and k not in ch.after:
                    attrs[k] = UNKNOWN
            attrs["id"] = UNKNOWN
        if ch.action == "delete":
            attrs = {}
        return _res_obj(attrs, ch.sens)

    def _plan_instance(self, mi: ModInst, rb: RBlock, key: Any, scope: dict, addr: str) -> Change:
        sc = prov.schema_for(rb.type)
        c = self.ctx(mi, rb.file, rb.context, scope)
        after: dict = {}
        sens: set[str] = set()
        for name, a in rb.attrs.items():
            if name in META_ARGS:
                continue
            c.touched_sensitive = False
            val = evaluate(a.expr, c)
            spec = sc["attrs"].get(name)
            if spec is not None and val is not UNKNOWN and val is not None:
                val = self._convert_attr(name, val, spec, rb, a)
            after[name] = val
            if c.touched_sensitive or (spec and "s" in spec["f"]):
                sens.add(name)
        for name, spec in sc["attrs"].items():
            if "s" in spec["f"] and name in after:
                sens.add(name)
        for blk in self._concrete_blocks(rb.nested, c):
            spec = sc.get("blocks", {}).get(blk.type)
            if spec is None:
                continue
            item: dict = {}
            for an, a in blk.body.attrs.items():
                c.touched_sensitive = False
                v = evaluate(a.expr, c)
                aspec = spec["attrs"].get(an)
                if aspec is not None and v is not UNKNOWN and v is not None:
                    v = self._convert_attr(an, v, aspec, rb, a)
                item[an] = v
            for an, aspec in spec["attrs"].items():
                if an not in item and aspec["d"] is not None:
                    item[an] = aspec["d"]
                elif an not in item and aspec["t"].startswith("list"):
                    item[an] = []
            for sub in blk.body.blocks:  # one more level, only where the provider model declares it (no AWS type does)
                if sub.type in spec.get("blocks", {}):
                    item.setdefault(sub.type, []).append({k: evaluate(a.expr, c) for k, a in sub.body.attrs.items()})
            after.setdefault(blk.type, []).append(item)
        for kind, cond, msg in rb.conds:
            if kind == "precondition":
                self._check_condition(c, rb, kind, cond, msg)
        life = self._lifecycle(mi, rb)
        prior_entry = self.res.get(addr)
        ch = Change(addr, rb.type, rb.name, mi.address, key, "create", {}, after, sens=sens, block_key=rb.address,
                    cbd=life["cbd"], file=rb.file, line=rb.line)
        if rb.provider:
            ch.region = self._alias_region(rb, c)
        imp = self.importing.get(addr)
        if prior_entry is None:
            if addr in self.res:
                prior_entry = self.res[addr]
        if prior_entry is None:
            return ch
        before = prior_entry["attrs"]
        ch.before = before
        ch.importing = imp or ""
        ch.moved_from = self.move_origin.get(addr) or ""
        for ign in life["ignore"]:
            # ignore_changes keeps the prior value of the argument instead of applying the configured one
            for name in (list(before) if ign == "all" else [ign]):
                if name in before and name in after and name not in prov.computed_attrs(rb.type):
                    after[name] = before[name]
        changes = diff_instance(rb.type, before, after, life["ignore"], sens)
        ch.changes = changes
        forced = [k for k in changes if k in prov.force_new_attrs(rb.type)]
        tainted = bool(prior_entry.get("tainted"))
        asked = any(addr == r or addr.startswith(r + "[") for r in self.replace_addrs)
        trig = rb.lifecycle.get("replace_triggered_by")
        triggered = False
        if trig is not None and trig.expr[0] == "tuple":
            for item in trig.expr[1]:
                if item[0] == "trav" and item[2] and item[2][0][0] == "attr":
                    ref_t, ref_n = item[1], item[2][0][1]
                    if any(o.rtype == ref_t and o.name == ref_n and o.module == mi.address and o.action in ("update", "replace") for o in self.changes):
                        triggered = True
        if tainted:
            ch.action, ch.reason = "replace", "tainted"
        elif triggered and not (asked or forced):
            ch.action, ch.reason = "replace", "replace_triggered_by"
        elif asked:
            ch.action, ch.reason = "replace", "replace requested"
        elif forced:
            ch.action, ch.force_new = "replace", sorted(forced)
            ch.reason = "forces replacement"
        elif changes:
            ch.action = "update"
        else:
            ch.action = "no-op"
        if ch.action == "replace" and life["prevent_destroy"]:
            raise TFError("Instance cannot be destroyed",
                          f"Resource {addr} has lifecycle.prevent_destroy set, but the plan calls for this resource to be destroyed. To avoid this error and continue with the plan, either disable lifecycle.prevent_destroy or reduce the scope of the plan using the -target option.",
                          rb.file, rb.line, 0, rb.context)
        return ch

    def _post_check(self, mi: ModInst, rb: RBlock, scope: dict, obj: Any, ch: Change | None = None, raise_now: bool = False) -> bool:
        """Evaluate postconditions against the resource's real attributes (apply time, or a no-op plan)."""
        for kind, cond, msg in rb.conds:
            if kind != "postcondition":
                continue
            c = self.ctx(mi, rb.file, rb.context, scope)
            try:
                self._check_condition(c, rb, kind, cond, msg, self_obj=obj)
            except TFError as exc:
                if raise_now or ch is None:
                    raise
                self.apply_errors.append((exc, ch))
                return False
        return True

    def _concrete_blocks(self, blocks: list, c: EvalCtx):
        """Yield concrete nested blocks; `dynamic` blocks are expanded with their iterator bound in `c.scope` while the consumer runs."""
        for blk in blocks:
            if blk.type == "timeouts":
                continue
            if blk.type != "dynamic":
                yield blk
                continue
            if len(blk.labels) != 1 or "for_each" not in blk.body.attrs:
                continue
            content = next((b for b in blk.body.blocks if b.type == "content"), None)
            if content is None:
                continue
            coll = evaluate(blk.body.attrs["for_each"].expr, c)
            if coll is UNKNOWN or coll is None:
                continue
            it = blk.body.attrs.get("iterator")
            iname = it.expr[1] if it is not None and it.expr[0] == "trav" else blk.labels[0]
            if isinstance(coll, dict):
                pairs = list(coll.items())
            elif isinstance(coll, TFSet):
                pairs = [(v, v) for v in sorted(coll, key=str)]
            elif isinstance(coll, (list, tuple)):
                pairs = list(enumerate(coll))
            else:
                raise TFError("Invalid dynamic for_each value", f'Cannot use a {value_type_name(coll)} value in for_each. An iterable collection is required.',
                              blk.file or "", blk.line, 0, c.context)
            saved = c.scope.get(iname, None), iname in c.scope
            try:
                for k, v in pairs:
                    c.scope[iname] = {"key": k, "value": v}
                    yield from self._concrete_blocks([Block(blk.labels[0], [], content.body, blk.line, blk.col, blk.file)], c)
            finally:
                if saved[1]:
                    c.scope[iname] = saved[0]
                else:
                    c.scope.pop(iname, None)

    def run_checks(self, mi: ModInst) -> list[str]:
        """`check` blocks of `mi` and its child modules. A failed assertion is a warning: it never stops a plan or apply."""
        out: list[str] = []
        for name, asserts, file, _line in mi.cfg.checks:
            for cond, msg in asserts:
                c = self.ctx(mi, file, f'check "{name}"')
                where = f'  on {file} line {cond.line}, in check "{name}":\n'
                try:
                    ok = evaluate(cond.expr, c)
                    if ok is UNKNOWN or has_unknown(ok):
                        out.append(f"Warning: Check block assertion known after apply\n\n{where}\nThe condition could not be evaluated at this time. Terraform will evaluate it again during apply.\n")
                    elif ok is not True:
                        text = str(evaluate(msg.expr, c)) if ok is False else f"The condition value must be bool, not {value_type_name(ok)}."
                        out.append(f"Warning: Check block assertion failed\n\n{where}\n{text}\n")
                except SkipBlock:
                    continue
                except TFError as exc:
                    out.append(f"Warning: Check block assertion failed\n\n{where}\n{exc.summary}: {exc.detail}\n")
        for name in mi.cfg.modules:
            for child in self.module_instances(mi, name)["insts"].values():
                out += self.run_checks(child)
        return out

    def _check_condition(self, c: EvalCtx, rb: RBlock, kind: str, cond: Attr, msg: Attr, self_obj: Any = None) -> None:
        if self_obj is not None:
            base = c.resolve_root
            c = EvalCtx(lambda cx, name, line, _b=base, _o=self_obj: _o if name == "self" else _b(cx, name, line), c.file, c.context)
            c.scope = dict(c.scope)
        try:
            ok = evaluate(cond.expr, c)
        except TFError as exc:
            raise exc.anchored(rb.file, cond.line, cond.col, rb.context)
        if ok is UNKNOWN or has_unknown(ok):
            return
        if not isinstance(ok, bool):
            raise TFError(f"Invalid {kind} condition", f"The condition value must be bool, not {value_type_name(ok)}.", rb.file, cond.line, 0, rb.context)
        if ok:
            return
        try:
            message = evaluate(msg.expr, c)
        except TFError:
            message = "Condition failed."
        raise TFError(f"Resource {kind} failed", str(message), rb.file, cond.line, 0, rb.context)

    def _convert_attr(self, name: str, val: Any, spec: dict, rb: RBlock, a: Attr) -> Any:
        t = spec["t"]
        want = {"string": "string", "number": "number", "bool": "bool", "list(string)": ("list", "string"),
                "map(string)": ("map", "string")}.get(t, "any")
        try:
            return convert(val, want)
        except ValueError as exc:
            pretty = {"list(string)": "list of string", "map(string)": "map of string"}.get(t, t)
            raise TFError("Incorrect attribute value type", f'Inappropriate value for attribute "{name}": {pretty} required.', rb.file, a.line, 0, rb.context)

    def _lifecycle(self, mi: ModInst, rb: RBlock) -> dict:
        life = {"cbd": False, "prevent_destroy": False, "ignore": []}
        for k, a in rb.lifecycle.items():
            if k == "create_before_destroy":
                life["cbd"] = a.expr == ("lit", True)
            elif k == "prevent_destroy":
                life["prevent_destroy"] = a.expr == ("lit", True)
            elif k == "ignore_changes":
                e = a.expr
                if e[0] == "trav" and e[1] == "all":
                    life["ignore"] = ["all"]
                elif e[0] == "tuple":
                    life["ignore"] = [i[1] for i in e[1] if i[0] == "trav"]
        return life

    def _alias_region(self, rb: RBlock, c: EvalCtx) -> str:
        for p in self.cfg.root.providers:
            a = p["attrs"].get("alias")
            if a is not None and evaluate(a.expr, c) == rb.provider:
                r = p["attrs"].get("region")
                return str(evaluate(r.expr, c)) if r is not None else prov.DEFAULT_REGION
        raise TFError("Provider configuration not present",
                      f'No provider configuration "{rb.type.split("_")[0]}.{rb.provider}" is declared in the root module.', rb.file, rb.line, 0, rb.context)

    def _remote_outputs(self, rb: RBlock, attrs: dict) -> dict:
        cfg = attrs.get("config") or {}
        if attrs.get("backend") != "s3":
            raise TFError("Unsupported remote state backend", "Only the s3 backend can be read by terraform_remote_state in this lab.", rb.file, rb.line, 0, rb.context)
        bucket = self.cloud.tfw["remote"]["buckets"].get(cfg.get("bucket"))
        obj = (bucket or {}).get("objects", {}).get(cfg.get("key"))
        if not obj:
            raise TFError("Unable to find remote state", f'No stored state was found at s3://{cfg.get("bucket")}/{cfg.get("key")}.', rb.file, rb.line, 0, rb.context)
        return {k: v.get("value") for k, v in (obj.get("outputs") or {}).items()}

    def _lookup(self, rb: RBlock, attrs: dict, c: EvalCtx) -> dict:
        """A data source that reads one existing object of the account: every argument and filter must match it."""
        rtype, wanted = prov.DATA_LOOKUPS[rb.type], {k: v for k, v in attrs.items() if v is not None}
        filters = [(evaluate(b.body.attrs["name"].expr, c), evaluate(b.body.attrs["values"].expr, c))
                   for b in rb.nested if b.type == "filter"]
        found = []
        for row in self.cloud.tfw.get("cloud", {}).values():
            if row["type"] != rtype:
                continue
            obj = row["attrs"]
            tags = obj.get("tags") or {}
            ok = all(all(tags.get(tk) == tv for tk, tv in v.items()) if k == "tags" else
                     obj.get(prov.DATA_KEYS.get((rb.type, k), k)) == v for k, v in wanted.items())
            for name, values in filters:
                cur = tags.get(name[4:]) if str(name).startswith("tag:") else obj.get({"cidr": "cidr_block"}.get(name, str(name).replace("-", "_")))
                ok = ok and cur in (values or [])
            if ok:
                found.append(obj)
        if len(found) != 1:
            why = "no matching object" if not found else "multiple objects matched; narrow the query"
            raise TFError(f"Your query returned {why}.", "", rb.file, rb.line, 0, rb.context)
        return dict(found[0], id=found[0].get("id"))

    def _plan_data(self, mi: ModInst, rb: RBlock) -> BlockResult:
        c = self.ctx(mi, rb.file, rb.context)
        attrs: dict = {}
        for name, a in rb.attrs.items():
            if name in META_ARGS:
                continue
            attrs[name] = evaluate(a.expr, c)
        if rb.type == "terraform_remote_state":
            attrs["outputs"] = self._remote_outputs(rb, attrs)
        elif rb.type in prov.DATA_LOOKUPS:
            attrs.update(self._lookup(rb, attrs, c))
        elif rb.type == "aws_ami":
            reg = [i for i in (self.registry or []) if i.get("state") == "available"]
            owners = attrs.get("owners")
            matches = []
            for img in reg:
                if isinstance(owners, list) and owners and img.get("owner") not in [str(o) for o in owners]:
                    continue
                okf = True
                for blk in rb.nested:
                    if blk.type != "filter":
                        continue
                    fname = evaluate(blk.body.attrs["name"].expr, c)
                    vals = evaluate(blk.body.attrs["values"].expr, c)
                    field_ = {"name": "name", "image-id": "id", "architecture": "architecture", "state": "state"}.get(fname, fname)
                    import fnmatch
                    if not any(fnmatch.fnmatch(str(img.get(field_, "")), str(v)) for v in (vals or [])):
                        okf = False
                if okf:
                    matches.append(img)
            if not matches:
                raise TFError("Your query returned no results. Please change your search criteria and try again.", "", rb.file, rb.line, 0, rb.context)
            if attrs.get("most_recent") is True:
                matches.sort(key=lambda i: str(i.get("creation_date")), reverse=True)
            ch = matches[0]
            attrs.update({"id": ch["id"], "name": ch.get("name"), "creation_date": ch.get("creation_date"), "architecture": ch.get("architecture")})
        elif rb.type == "aws_caller_identity":
            attrs.update({"account_id": prov.ACCOUNT_ID, "id": prov.ACCOUNT_ID, "arn": f"arn:aws:iam::{prov.ACCOUNT_ID}:user/terraform-ci",
                          "user_id": "AIDAFIXITLABEXAMPLE"})
        elif rb.type == "aws_region":
            attrs.update({"name": prov.DEFAULT_REGION, "id": prov.DEFAULT_REGION})
        elif prov.provider_of(rb.type) == "vsphere":
            found = prov.more.resolve_data(rb.type, attrs)
            if found is None:
                raise TFError("Error fetching data source", f"{rb.type}: '{attrs.get('name')}' not found in vCenter.", rb.file, rb.line, 0, rb.context)
            attrs.update(found)
        return BlockResult("single", {None: _res_obj(attrs, [])})

    # -- applying -----------------------------------------------------------------------
    def flush_deletes(self) -> None:
        """Destroy the old objects of create_before_destroy replacements, after everything that used them has been updated."""
        pending, self.pending_deletes = self.pending_deletes, []
        for rtype, old_id, ch in pending:
            try:
                self.cloud.delete(rtype, old_id)
            except ValueError as exc:
                self.apply_errors.append((TFError(str(exc), "", ch.file, ch.line, 0, ""), ch))

    def _execute(self, ch: Change, mi: ModInst, rb: RBlock) -> bool:
        addr, rtype = ch.addr, ch.rtype
        sc = prov.schema_for(rtype)
        try:
            if ch.action == "create":
                ch.stage = "create"
                attrs = self._final_attrs(ch, sc)
                rid, full = self.cloud.create(rtype, attrs, addr)
                if ch.region:
                    full["region"] = self.cloud.store[self.cloud.key(rtype, rid)]["attrs"]["region"] = ch.region
                ch.new_id = rid
                self.seq += 1
                self.res[addr] = _entry(rtype, rb.name, mi.address, ch.key, full, ch.sens, self.seq)
                if not self._provision(ch, mi, rb):
                    return False
            elif ch.action == "update":
                ch.stage = "update"
                attrs = self._final_attrs(ch, sc, keep=ch.before)
                full = self.cloud.update(rtype, ch.before.get("id"), attrs)
                ent = self.res[addr]
                ent["attrs"], ent["sens"] = full, sorted(ch.sens)
            elif ch.action == "replace":
                old_id = ch.before.get("id")
                attrs = self._final_attrs(ch, sc)
                if ch.cbd:
                    ch.stage = "create"
                    rid, full = self.cloud.create(rtype, attrs, addr + "#r")
                    ch.stage = "deposed-delete"
                    self.pending_deletes.append((rtype, old_id, ch))
                else:
                    ch.stage = "delete"
                    self.run_destroy_provisioners(mi, rb, addr, self.res[addr])
                    self.cloud.delete(rtype, old_id)
                    self.res.pop(addr, None)
                    ch.stage = "create"
                    rid, full = self.cloud.create(rtype, attrs, addr + "#r")
                ch.new_id = rid
                self.seq += 1
                self.res[addr] = _entry(rtype, rb.name, mi.address, ch.key, full, ch.sens, self.seq)
                self.replaced_ids.append((rtype, old_id))
                if not self._provision(ch, mi, rb):
                    return False
            elif ch.importing and ch.action == "no-op":
                self.res[addr]["sens"] = sorted(ch.sens)
            self.touched_addrs.add(addr)
            return True
        except ValueError as exc:
            self.apply_errors.append((TFError(str(exc), "", ch.file, ch.line, 0, rb.context), ch))
            return False

    def _self_ctx(self, mi: ModInst, rb: RBlock, key: Any, entry: dict):
        scope = {"self": _res_obj(entry["attrs"], entry.get("sens") or [])}
        if isinstance(key, int):
            scope["count"] = {"index": key}
        elif key is not None:
            value = key
            if rb.for_each is not None:
                coll = evaluate(rb.for_each.expr, self.ctx(mi, rb.file, rb.context))
                value = coll.get(key, key) if isinstance(coll, dict) else key
            scope["each"] = {"key": key, "value": value}
        return lambda: self.ctx(mi, rb.file, rb.context, scope)

    def _provision(self, ch: Change, mi: ModInst, rb: RBlock) -> bool:
        """Creation-time provisioners. A failure leaves the object created and tainted, so the next plan replaces it."""
        if not rb.provisioners:
            return True
        entry = self.res[ch.addr]
        try:
            provisioners.run(rb, self._self_ctx(mi, rb, ch.key, entry), ch.addr, self.cfg.files,
                             self.provision_log.setdefault(ch.addr, []))
        except provisioners.ProvisionError as exc:
            entry["tainted"] = True
            ch.stage = "provision"
            self.apply_errors.append((TFError(f"{exc.kind} provisioner error", exc.detail, rb.file, rb.line, 0, rb.context), ch))
            return False
        return True

    def run_destroy_provisioners(self, mi: ModInst, rb: RBlock, addr: str, entry: dict) -> None:
        """`when = destroy`. A failure raises ValueError, so the object is kept. Tainted objects are not provisioned."""
        if not rb.provisioners or entry.get("tainted"):
            return
        try:
            provisioners.run(rb, self._self_ctx(mi, rb, entry.get("key"), entry), addr, self.cfg.files,
                             self.provision_log.setdefault(addr, []), "destroy")
        except provisioners.ProvisionError as exc:
            raise ValueError(f"{exc.kind} provisioner error: {exc.detail}")

    def destroy_provisioners_for(self, addr: str, entry: dict) -> None:
        """For an object being destroyed outside a block's own walk (`destroy`, or removed instances)."""
        mi = self.root
        for name, key in re.findall(r"module\.([\w-]+)(?:\[([^\]]*)\])?", entry.get("module") or ""):
            call = mi.cfg.modules.get(name)
            child = self.cfg.modules.get(resolve_source(mi.cfg.path, call.source) or "") if call else None
            if child is None:
                return
            index = int(key) if key.isdigit() else (key.strip('"') or None)
            scope = {} if index is None else ({"count": {"index": index}} if isinstance(index, int) else {"each": {"key": index, "value": index}})
            mi = ModInst(self, child, f"{mi.address}.module.{name}".lstrip("."), mi, call, scope)
        rb = mi.cfg.resources.get(f"{entry['type']}.{entry['name']}")
        if rb is not None:
            self.run_destroy_provisioners(mi, rb, addr, entry)

    def _final_attrs(self, ch: Change, sc: dict, keep: dict | None = None) -> dict:
        out: dict = dict(keep or {}) if keep else {}
        for k, v in ch.after.items():
            out[k] = v
        for k in list(out):
            if out[k] is UNKNOWN:
                out.pop(k)
        # attributes removed from the config revert to their default
        if keep:
            for k, spec in sc["attrs"].items():
                if k not in ch.after and "c" not in spec["f"] and k in out:
                    out.pop(k)
                    if spec["d"] is not None:
                        out[k] = spec["d"]
        return plain(out)


def check_var_validations(decl: VarDecl, val: Any, sens: bool) -> None:
    for cond, msg, line, col in decl.validations:
        c = EvalCtx(lambda cx, n, ln, _d=decl, _v=val: _Namespace(lambda k: _v if k == _d.name else (_ for _ in ()).throw(
            TFError("Invalid reference", f'The condition of a validation block may only refer to var.{_d.name}.'))) if n == "var"
                    else (_ for _ in ()).throw(TFError("Invalid reference", f'The condition of a validation block may only refer to var.{_d.name} in this version of Terraform.')),
                    decl.block.file, f'variable "{decl.name}"')
        try:
            ok = evaluate(cond, c)
        except TFError as exc:
            raise exc.anchored(decl.block.file, line, col, f'variable "{decl.name}"')
        if ok is UNKNOWN:
            continue
        if not isinstance(ok, bool):
            raise TFError("Invalid validation condition", f"The validation condition must be bool, not {value_type_name(ok)}.", decl.block.file, line)
        if not ok:
            try:
                message = evaluate(msg, c)
            except TFError:
                message = "Validation failed."
            shown = "(sensitive value)" if sens else hcl_value(val)
            raise TFError("Invalid value for variable",
                          f"{message}\n\nThis was checked by the validation rule at {decl.block.file}:{line},{col}-{col + len('condition') + 1}.",
                          decl.block.file, decl.block.line, 0, "", ref=f"var.{decl.name} is {shown}")



class _Namespace(dict):
    """Lazy `var.` / `local.` / `module.` namespace: attribute lookups call back into the planner."""

    def __init__(self, getter):
        super().__init__()
        self._getter = getter

    def __contains__(self, k):
        return True

    def __getitem__(self, k):
        return self._getter(k)


class _DataNamespace(dict):
    def __init__(self, getter):
        super().__init__()
        self._getter = getter

    def __contains__(self, k):
        return True

    def __getitem__(self, t):
        return _Namespace(lambda n: self._getter(t, n))


class _ResNamespace(_Namespace):
    def __init__(self, rtype: str, getter):
        super().__init__(getter)
        self.rtype = rtype


def _res_obj(attrs: dict, sens: Any) -> ResObj:
    o = ResObj(attrs)
    o.sens = frozenset(sens or ())
    return o


def _unknown_obj(rtype: str) -> ResObj:
    sc = prov.schema_for(rtype) or {"attrs": {}}
    return _res_obj({k: UNKNOWN for k in sc["attrs"]}, [])


def _entry(rtype: str, name: str, module: str, key: Any, attrs: dict, sens: Any, seq: int) -> dict:
    return {"type": rtype, "name": name, "module": module, "key": key, "attrs": plain(attrs), "sens": sorted(sens),
            "seq": seq, "tainted": False, "id": attrs.get("id")}


def diff_instance(rtype: str, before: dict, after: dict, ignore: list, sens: set) -> dict:
    sc = prov.schema_for(rtype) or {"attrs": {}, "blocks": {}}
    out: dict = {}
    if "all" in ignore:
        return out
    for k, spec in sc["attrs"].items():
        if k in ignore:
            continue
        flags = spec["f"]
        if "c" in flags and "o" not in flags:
            continue
        if k in after:
            want = after[k]
        elif "c" in flags:
            continue
        else:
            want = spec["d"]
        have = before.get(k)
        if want is UNKNOWN:
            out[k] = (have, UNKNOWN)
            continue
        if _norm(have) != _norm(want) and not (_is_empty(have) and _is_empty(want)):
            out[k] = (have, want)
    for bname, bspec in sc.get("blocks", {}).items():
        if bname in ignore:
            continue
        cfg_blocks = after.get(bname)
        if cfg_blocks is None:
            if bspec.get("computed"):
                continue
            cfg_blocks = []
        have = before.get(bname) or []
        if _sorted_blocks(have) != _sorted_blocks(cfg_blocks) and not (not have and not cfg_blocks):
            out[bname] = (have, cfg_blocks)
    return out


def _sorted_blocks(items: Any) -> list:
    import json
    norm = [_norm(i) for i in items or []]
    for i in norm:
        for k, v in list(i.items()):
            if v in (None, [], ""):
                i.pop(k)
    return sorted(norm, key=lambda x: json.dumps(x, sort_keys=True, default=str))
