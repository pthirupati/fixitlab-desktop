"""`terraform test`: the `.tftest.hcl` files of the workspace, run against their own in-memory state.

Each file starts from an empty state; its `run` blocks plan or apply in order, sharing that state, and everything they
created is destroyed afterwards. The account is a copy, so a test leaves nothing behind.
Not modelled (refused): `mock_provider`, `override_*`, `provider` blocks, `providers`, `module` blocks inside `run`, and `-json`.
"""
from __future__ import annotations

import copy
import dataclasses
import re

from . import terraform_core as core
from . import terraform_provider as prov
from .terraform_lang import UNKNOWN, TFError, convert, evaluate, has_unknown, parse_body

_RUN_ATTRS = {"command", "expect_failures"}
_RUN_BLOCKS = {"variables", "assert", "plan_options"}


def _keyword(attr, default: str) -> str:
    if attr is None:
        return default
    e = attr.expr
    return e[1] if e[0] == "trav" and not e[2] else str(e[1])


def _address(expr) -> str:
    """`var.x`, `check.name`, `output.name`, `aws_s3_bucket.b[0]` as written in expect_failures."""
    if expr[0] != "trav":
        return ""
    text = expr[1]
    for step in expr[2]:
        if step[0] == "attr":
            text += "." + step[1]
    return text


def _load(sess, name: str) -> tuple[dict, list]:
    """The file-level variables and the run blocks of one test file."""
    from .terraform_cli import Fail
    try:
        body = parse_body(sess.files[name], name)
    except TFError as exc:
        raise sess.fail_diags([exc])

    def refuse(what: str, line: int):
        return sess.fail_diags([TFError("Unsupported block or argument", f"{what} is not modelled in this lab's terraform test.", name, line)])

    shared, runs = {}, []
    for blk in body.blocks:
        if blk.type == "variables":
            shared.update(blk.body.attrs)
        elif blk.type == "run":
            if len(blk.labels) != 1:
                raise sess.fail_diags([TFError("Missing name for run", "All run blocks must have 1 labels (name).", name, blk.line)])
            for key, attr in blk.body.attrs.items():
                if key not in _RUN_ATTRS:
                    raise refuse(f'"{key}" in a run block', attr.line)
            for sub in blk.body.blocks:
                if sub.type not in _RUN_BLOCKS:
                    raise refuse(f'A "{sub.type}" block in a run block', sub.line)
            if _keyword(blk.body.attrs.get("command"), "apply") not in ("apply", "plan"):
                raise sess.fail_diags([TFError('Invalid "command" keyword', 'The "command" argument requires one of the following keywords without quotes: apply or plan.', name, blk.line)])
            runs.append(blk)
        else:
            raise refuse(f'A "{blk.type}" block', blk.line)
    for key in body.attrs:
        raise Fail(f'Error: Unsupported argument\n\nAn argument named "{key}" is not expected here ({name}).\n')
    return shared, runs


def _variables(sess, cfg, flags: dict, overrides: dict) -> tuple[dict, dict]:
    """Root variable values (command line and tfvars, then the test file on top) and the validation errors by address."""
    decls = cfg.root.variables
    cfg.root.variables = {k: dataclasses.replace(v, validations=[]) for k, v in decls.items()}
    try:
        values = sess.collect_vars(cfg, flags)
    finally:
        cfg.root.variables = decls
    for name, raw in overrides.items():
        if name not in decls:
            continue
        try:
            values[name] = (convert(raw, decls[name].type), decls[name].sensitive)
        except ValueError as exc:
            raise sess.fail_diags([TFError("Invalid value for input variable", f"The given value is not suitable for var.{name}: {exc}.", decls[name].block.file, decls[name].block.line)])
    errors = {}
    for name, (value, sens) in values.items():
        try:
            core.check_var_validations(decls[name], value, sens)
        except TFError as exc:
            errors[f"var.{name}"] = exc
    return values, errors


def _planner(sess, cfg, state, cloud, values, apply: bool, options: dict):
    return core.Planner(cfg, state, cloud, root_vars=values, workspace=sess.tfw["workspace"], apply=apply,
                        targets=options.get("target", []), replace=options.get("replace", []), ami_registry=sess.tfw.get("ami_registry"),
                        seq_start=max([e.get("seq", 0) for e in state["resources"].values()] + [0]))


def _plan_options(sess, blk, name: str) -> dict:
    out: dict = {}
    for sub in blk.body.blocks:
        if sub.type != "plan_options":
            continue
        for key, attr in sub.body.attrs.items():
            if key == "mode" and _keyword(attr, "normal") == "normal":
                continue
            if key == "refresh":
                continue   # there is nothing outside the test's own state to drift
            if key in ("target", "replace") and attr.expr[0] == "tuple":
                out[key] = [core_address(x) for x in attr.expr[1]]
                continue
            raise sess.fail_diags([TFError("Unsupported argument", f'plan_options "{key}" is not modelled in this lab\'s terraform test.', name, attr.line)])
    return out


def core_address(expr) -> str:
    from .terraform_cli import core_addr
    return core_addr(expr) or _address(expr)


def _failure_address(exc: TFError) -> str:
    """Which checkable object a condition diagnostic belongs to."""
    m = re.match(r'(resource|data) "([^"]+)" "([^"]+)"', exc.context or "")
    if not m:
        return ""
    return f"{'data.' if m.group(1) == 'data' else ''}{m.group(2)}.{m.group(3)}"


def _execute(sess, cfg, blk, name: str, state: dict, cloud, flags: dict, shared: dict, done: dict, verbose: bool):
    """One run block. Returns (diagnostics, plan text, errored): `errored` stops the file, a failed assertion does not."""
    from .terraform_cli import _orphans, _outputs_plan, _walk, Fail
    from . import terraform_render as rnd

    run_name = blk.labels[0]
    expected = {}
    attr = blk.body.attrs.get("expect_failures")
    if attr is not None:
        if attr.expr[0] != "tuple":
            raise sess.fail_diags([TFError("Invalid expect_failures", '"expect_failures" must be a list of references.', name, attr.line)])
        expected = {_address(x): attr.line for x in attr.expr[1]}
    run_ref = {k: v for k, v in done.items()}

    def value_of(a, known_vars: dict):
        def root(cx, rname, line):
            if rname == "var":
                return known_vars
            if rname == "run":
                return run_ref
            raise TFError("Invalid reference", "Only var.* and run.* can be referenced here.", name, line)
        return evaluate(a.expr, core.EvalCtx(root, name, f'run "{run_name}"'))

    overrides: dict = {}
    for source in [shared] + [sub.body.attrs for sub in blk.body.blocks if sub.type == "variables"]:
        for key, a in source.items():
            try:
                overrides[key] = value_of(a, dict(overrides))
            except TFError as exc:
                return [exc.anchored(name, a.line)], "", True
    values, var_errors = _variables(sess, cfg, flags, overrides)

    seen: set[str] = set()
    for address, exc in var_errors.items():
        if address in expected:
            seen.add(address)
        else:
            return [exc], "", True
    apply = _keyword(blk.body.attrs.get("command"), "apply") == "apply"
    diags: list[TFError] = []
    text = ""
    missing = [TFError("Missing expected failure", f"The checkable object, {a}, was expected to report an error but did not.", name, line)
               for a, line in expected.items() if a not in seen]
    if var_errors:
        return missing, text, False   # the invalid value stops the run before anything is planned
    options = _plan_options(sess, blk, name)
    work = copy.deepcopy(state)
    planner = _planner(sess, cfg, work, cloud, values, False, options)
    try:
        _walk(planner, planner.root)
        outputs, out_changes = _outputs_plan(sess, planner, work.get("outputs") or {}, options)
        orphans = _orphans(planner, work, options)
        if apply:
            work = copy.deepcopy(state)
            planner = _planner(sess, cfg, work, cloud, values, True, options)
            _walk(planner, planner.root)
            planner.flush_deletes()
            if planner.apply_errors:
                errors = [e for e, _ in planner.apply_errors]
                failed = {_failure_address(e) for e in errors}
                if failed <= set(expected):   # an expected postcondition failure
                    return [m for m in missing if not any(f"object, {a}," in m.detail for a in failed)], text, False
                return errors, text, True
            for ch in _orphans(planner, work, options):
                cloud.delete(ch.rtype, ch.before.get("id"))
                work["resources"].pop(ch.addr, None)
            outputs, _ = _outputs_plan(sess, planner, work.get("outputs") or {}, options)
    except TFError as exc:
        address = _failure_address(exc)
        if address in expected:
            seen.add(address)
            missing = [m for m in missing if f"object, {address}," not in m.detail]
            return missing, text, False
        return [exc], text, True
    except core.SkipBlock:
        return [e for e, _ in planner.apply_errors], text, True
    except Fail as exc:
        return [TFError("Test run failed", exc.text.strip(), name, blk.line)], text, True
    except ValueError as exc:
        return [TFError(str(exc), "", name, blk.line)], text, True
    if verbose:
        text = rnd.render_plan(planner.changes + ([] if apply else orphans), out_changes, [], refresh_only=False, destroy=False)
    plain = {k: (v["value"] if v["value"] is UNKNOWN else core.plain(v["value"])) for k, v in outputs.items()}

    for warning in planner.run_checks(planner.root):
        m = re.search(r'in check "([^"]+)"', warning)
        address = f"check.{m.group(1)}" if m else ""
        if address in expected:
            seen.add(address)
        else:
            diags.append(TFError("Check block assertion failed", warning.replace("Warning: Check block assertion failed\n\n", "").strip(), name, blk.line))

    for sub in blk.body.blocks:
        if sub.type != "assert":
            continue
        cond, msg = sub.body.attrs.get("condition"), sub.body.attrs.get("error_message")
        if cond is None or msg is None:
            return [TFError("Missing required argument", 'An assert block requires "condition" and "error_message".', name, sub.line)], text, True
        c = planner.ctx(planner.root, name, f'run "{run_name}"')
        base = c.resolve_root
        c.resolve_root = lambda cx, rname, line, _b=base: plain if rname == "output" else run_ref if rname == "run" else _b(cx, rname, line)
        try:
            ok = evaluate(cond.expr, c)
            if ok is UNKNOWN or has_unknown(ok):
                diags.append(TFError("Unknown condition value", "Condition expression could not be evaluated at this point. This means you have executed a `run` block with `command = plan` and one of the values your condition depended on is not known until after the plan has been applied.", name, cond.line, 0, f'run "{run_name}"'))
            elif ok is not True:
                reason = str(evaluate(msg.expr, c)) if ok is False else "The condition value must be bool."
                diags.append(TFError("Test assertion failed", reason, name, cond.line, 0, f'run "{run_name}"'))
        except TFError as exc:
            diags.append(exc.anchored(name, cond.line, context=f'run "{run_name}"'))

    missing = [TFError("Missing expected failure", f"The checkable object, {a}, was expected to report an error but did not.", name, line)
               for a, line in expected.items() if a not in seen]
    if apply:
        state.clear()
        state.update(work)
    done[run_name] = plain
    return diags + missing, text, False


def command(sess, flags: dict, pos: list[str], cmd: str) -> int:
    from .terraform_cli import Fail
    if pos:
        raise Fail("Error: Too many command line arguments\n\nExpected no positional arguments.\n")
    if flags.get("json"):
        raise Fail("terraform test -json is not simulated in this lab console.\n")
    folder = str(flags.get("test-directory") or "tests").strip("/")
    names = sorted(n for n in sess.files if n.endswith(".tftest.hcl") and n.rpartition("/")[0] in ("", folder))
    wanted = [w[2:] if w.startswith("./") else w for w in flags.get("filter", [])]
    if wanted:
        names = [n for n in names if n in wanted]
    cfg = sess.load(validate=True)
    sess.require_core_version(cfg)
    sess.require_providers(cfg)
    installed = set(sess.tfw["init"].get("modules") or [])
    for path, mc in cfg.modules.items():
        if any(f"{path}:{call.name}:{call.source}" not in installed for call in mc.modules.values()):
            raise Fail('Error: Module not installed\n\nThis module is not yet installed. Run "terraform init" to install all modules required by this configuration.\n')
    o = sess.out
    passed = failed = skipped = 0
    for name in names:
        shared, runs = _load(sess, name)
        o.w(f"{name}... in progress")
        state = {"resources": {}, "outputs": {}}
        cloud = prov.Cloud(copy.deepcopy(sess.tfw))
        done: dict = {}
        stopped, file_failed = False, False
        for blk in runs:
            run_name = blk.labels[0]
            if stopped:
                skipped += 1
                o.w(f'  run "{run_name}"... skip')
                continue
            diags, text, errored = _execute(sess, cfg, blk, name, state, cloud, flags, shared, done, bool(flags.get("verbose")))
            if diags or errored:
                failed += 1
                file_failed, stopped = True, stopped or errored
                o.w(f'  run "{run_name}"... fail')
                for exc in diags:
                    o.w(sess.diag(exc).rstrip("\n"))
            else:
                passed += 1
                o.w(f'  run "{run_name}"... pass')
            if text:
                o.w("")
                o.w(text)
        o.w(f"{name}... tearing down")
        o.w(f"{name}... {'fail' if file_failed else 'pass'}")
    o.w("")
    counts = f"{passed} passed, {failed} failed" + (f", {skipped} skipped" if skipped else "") + "."
    o.w(f"{'Failure' if failed else 'Success'}! {counts}")
    tfw_audit = sess.tfw["audit"]
    tfw_audit["last_test"] = {"passed": passed, "failed": failed, "files": names}
    return 1 if failed else 0
