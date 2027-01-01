"""The Terraform CLI surface of the lab: init, validate, plan, apply, destroy, refresh, import, state, workspace, force-unlock,
output, show, taint and a small read-only `aws` CLI, over a session `world` held in the engine state under `tfw`.

Grammar is strict: an unknown flag, subcommand or argument count fails the way the real CLI fails, and a real command the
simulator does not implement says so and exits non-zero. Nothing here clears a fault flag: every effect is an edit to the
files, the state, the backend, the lock table or the (modelled) cloud, so labs can be graded on that state.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
import shlex
from typing import Any

from . import terraform_core as core
from . import terraform_provider as prov
from . import terraform_render as rnd
from . import terraform_test
from .terraform_lang import UNKNOWN, TFError, convert, evaluate, parse_body, parse_expr_src, render_diag, simple_value

TF_VERSION = "1.7.5"
CLOCK_BASE = 1_793_000_000   # 2026-10-26 ~ 07:33 UTC
LOCK_FILE = ".terraform.lock.hcl"
WHO = "learner@fixitlab-ws"
LOCAL_TICK = 20


# ── world ────────────────────────────────────────────────────────────────────

def empty_state(lineage: str = "") -> dict:
    return {"version": 4, "terraform_version": TF_VERSION, "serial": 0,
            "lineage": lineage or hashlib.blake2b(b"fixitlab", digest_size=8).hexdigest(), "resources": {}, "outputs": {}}


def fresh_world() -> dict:
    return {"init": {"done": False, "providers": {"platform": 1, "fs-mirror": 1, "net-mirror": 1}, "backend": None, "modules": []}, "workspace": "default",
            "workspaces": {"default": empty_state()}, "remote": {"buckets": {}, "tables": {}}, "locks": {}, "cloud": {},
            "gen": 0, "clock": 0, "ops": [], "plans": {}, "env": {}, "runbook": "", "ami_registry": None,
            "audit": {"commands": [], "force_unlocks": 0, "live_lock_broken": False, "lock_bypassed_live": False,
                      "applied": 0, "destroyed": [], "unlock_ids": [], "state_mv": 0, "state_rm": 0, "imports": 0,
                      "targeted_apply": False, "flags_used": []},
            "last_plan_ok": False, "history": []}


def clock_str(sec: int) -> str:
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S.000 +0000 UTC", time.gmtime(CLOCK_BASE + sec))


# ── version constraints ──────────────────────────────────────────────────────

def _vt(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) + (0,) * (3 - len(re.findall(r"\d+", v)[:3]))


def satisfies(version: str, constraint: str) -> bool:
    if not constraint.strip():
        return True
    v = _vt(version)
    for part in constraint.split(","):
        part = part.strip()
        m = re.match(r"^(=|!=|>=|<=|>|<|~>)?\s*([0-9][0-9.]*)$", part)
        if not m:
            return False
        op, want = m.group(1) or "=", m.group(2)
        w = _vt(want)
        if op == "=" and v != w:
            return False
        if op == "!=" and v == w:
            return False
        if op == ">" and not v > w:
            return False
        if op == ">=" and not v >= w:
            return False
        if op == "<" and not v < w:
            return False
        if op == "<=" and not v <= w:
            return False
        if op == "~>":
            nparts = len(want.split("."))
            upper = list(w)
            idx = max(nparts - 2, 0)
            upper[idx] += 1
            for j in range(idx + 1, 3):
                upper[j] = 0
            if not (v >= w and v < tuple(upper)):
                return False
    return True


# ── flag parsing ─────────────────────────────────────────────────────────────

class UsageError(Exception):
    pass


GLOBAL_FLAGS = {"no-color": 0, "compact-warnings": 0, "input": 1, "lock": 1, "lock-timeout": 1, "parallelism": 1, "json": 0}
CMD_FLAGS: dict[str, dict[str, int]] = {
    "init": {"upgrade": 0, "reconfigure": 0, "migrate-state": 0, "force-copy": 0, "backend": 1, "get": 1, "input": 1, "no-color": 0,
             "lock": 1, "lock-timeout": 1, "from-module": 1, "backend-config": 1, "plugin-dir": 1, "lockfile": 1, "ignore-remote-version": 0},
    "validate": {"json": 0, "no-color": 0},
    "plan": {"out": 1, "var": 1, "var-file": 1, "target": 1, "replace": 1, "refresh": 1, "refresh-only": 0, "destroy": 0, "lock": 1,
             "lock-timeout": 1, "input": 1, "no-color": 0, "compact-warnings": 0, "detailed-exitcode": 0, "parallelism": 1, "json": 0, "state": 1},
    "apply": {"auto-approve": 0, "var": 1, "var-file": 1, "target": 1, "replace": 1, "refresh": 1, "refresh-only": 0, "destroy": 0, "lock": 1,
              "lock-timeout": 1, "input": 1, "no-color": 0, "compact-warnings": 0, "parallelism": 1, "json": 0, "backup": 1, "state": 1, "state-out": 1},
    "destroy": {"auto-approve": 0, "var": 1, "var-file": 1, "target": 1, "refresh": 1, "lock": 1, "lock-timeout": 1, "input": 1, "no-color": 0,
                "compact-warnings": 0, "parallelism": 1, "json": 0},
    "refresh": {"var": 1, "var-file": 1, "target": 1, "lock": 1, "lock-timeout": 1, "input": 1, "no-color": 0, "compact-warnings": 0},
    "import": {"var": 1, "var-file": 1, "lock": 1, "lock-timeout": 1, "input": 1, "no-color": 0, "config": 1, "allow-missing-config": 0},
    "force-unlock": {"force": 0, "no-color": 0},
    "output": {"json": 0, "raw": 0, "no-color": 0, "state": 1},
    "show": {"json": 0, "no-color": 0},
    "taint": {"lock": 1, "lock-timeout": 1, "allow-missing": 0},
    "untaint": {"lock": 1, "lock-timeout": 1, "allow-missing": 0},
    "state-mv": {"dry-run": 0, "lock": 1, "lock-timeout": 1, "backup": 1, "backup-out": 1, "state": 1, "state-out": 1},
    "state-rm": {"dry-run": 0, "lock": 1, "lock-timeout": 1, "backup": 1, "state": 1},
    "state-list": {"state": 1, "id": 1},
    "state-show": {"state": 1},
    "state-pull": {},
    "state-push": {"force": 0, "lock": 1, "lock-timeout": 1},
    "state-replace-provider": {"auto-approve": 0, "lock": 1, "lock-timeout": 1, "backup": 1, "state": 1},
    "test": {"filter": 1, "test-directory": 1, "var": 1, "var-file": 1, "verbose": 0, "json": 0, "no-color": 0},
    "workspace-select": {"or-create": 0},
    "workspace-new": {"lock": 1, "lock-timeout": 1, "state": 1},
    "workspace-delete": {"force": 0, "lock": 1, "lock-timeout": 1},
    "workspace-list": {}, "workspace-show": {},
    "version": {"json": 0}, "providers": {}, "get": {"update": 0}, "fmt": {"check": 0, "diff": 0, "list": 1, "recursive": 0, "write": 1, "no-color": 0},
}


def parse_flags(cmd: str, args: list[str]) -> tuple[dict, list[str]]:
    spec = CMD_FLAGS[cmd]
    flags: dict[str, Any] = {}
    rest: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            rest += args[i + 1:]
            break
        if a.startswith("-") and len(a) > 1 and not a[1].isdigit():
            body = a.lstrip("-")
            name, eq, val = body.partition("=")
            if name not in spec:
                raise UsageError(f"flag provided but not defined: -{name}")
            arity = spec[name]
            if arity == 0:
                if eq and val.lower() in ("false", "0"):
                    flags[name] = False
                else:
                    flags[name] = True
            else:
                if not eq:
                    if name in ("lock", "refresh", "input", "backend", "get") and (i + 1 >= len(args) or args[i + 1].startswith("-")):
                        raise UsageError(f"flag needs an argument: -{name}")
                    if i + 1 >= len(args):
                        raise UsageError(f"flag needs an argument: -{name}")
                    i += 1
                    val = args[i]
                if name == "lock-timeout":
                    _dur(val)
                if name == "parallelism" and not val.isdigit():
                    raise UsageError(f'invalid value "{val}" for flag -parallelism: parse error')
                if name in ("var", "var-file", "target", "replace", "backend-config", "filter"):
                    flags.setdefault(name, []).append(val)
                else:
                    flags[name] = val
            i += 1
            continue
        rest.append(a)
        i += 1
    return flags, rest


def _dur(val: str) -> int:
    m = re.fullmatch(r"(\d+)(s|m|h)?", val or "0s")
    if not m:
        raise UsageError(f'invalid value "{val}" for flag -lock-timeout: parse error')
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, None: 1}[m.group(2)]


# ── session ──────────────────────────────────────────────────────────────────

class Out:
    def __init__(self):
        self.lines: list[str] = []

    def w(self, text: str = "") -> None:
        self.lines.append(text)

    def text(self) -> str:
        return "\n".join(self.lines).rstrip("\n") + "\n"


class Fail(Exception):
    def __init__(self, text: str, rc: int = 1):
        super().__init__(text)
        self.text, self.rc = text, rc


class Session:
    def __init__(self, state: dict):
        self.state = state
        self.tfw = state.setdefault("tfw", fresh_world())
        self.files = state["files"]
        self.cloud = prov.Cloud(self.tfw)
        self.out = Out()
        self.lock_held: dict | None = None

    # -- helpers ---------------------------------------------------------------
    def diag(self, err: TFError, kind: str = "Error") -> str:
        return render_diag(err, self.files, kind)

    def fail_diags(self, errs: list[TFError]) -> Fail:
        return Fail("\n".join(self.diag(e) for e in errs).rstrip("\n") + "\n")

    # -- backend & state -----------------------------------------------------------
    def backend_cfg(self, cfg: core.Config, extra: dict | None = None) -> dict:
        """The backend in effect: the `backend` block plus the partial configuration given to `init -backend-config`."""
        b = cfg.root.backend
        if not b:
            return {"type": "local"}
        out: dict = {"type": b["type"]}
        for k, a in b["attrs"].items():
            try:
                out[k] = simple_value(a.expr)
            except TFError:
                raise TFError("Variables not allowed", "Variables may not be used here.", b["file"], a.line, 0, f'backend "{b["type"]}"')
        out.update(self.tfw["init"].get("backend_overrides") or {} if extra is None else extra)
        return out

    def parse_backend_config(self, items: list[str]) -> dict:
        """`-backend-config=key=value` or `-backend-config=file.hcl` (a file of `key = value` lines)."""
        ov: dict = {}
        for item in items:
            if "=" in item and item not in self.files and not item.endswith((".hcl", ".tfbackend")):
                k, _, v = item.partition("=")
                ov[k.strip()] = _parse_cli_value(v, None) if v[:1] in "[{" else v
                continue
            if item not in self.files:
                raise Fail(f"Error: Failed to read backend config file\n\nThe given backend configuration file {item!r} does not exist in the working directory.\n")
            try:
                body = parse_body(self.files[item], item)
            except TFError as exc:
                raise self.fail_diags([exc])
            for k, a in body.attrs.items():
                try:
                    ov[k] = simple_value(a.expr)
                except TFError as exc:
                    raise self.fail_diags([exc.anchored(item, a.line)])
        return ov

    def state_ref(self, backend: dict, ws: str) -> tuple:
        if backend["type"] == "s3":
            key = backend.get("key", "terraform.tfstate")
            path = key if ws == "default" else f"env:/{ws}/{key}"
            return ("s3", backend.get("bucket"), path)
        return ("local", ws)

    def read_state(self, backend: dict, ws: str) -> dict:
        ref = self.state_ref(backend, ws)
        if ref[0] == "s3":
            bucket = self.tfw["remote"]["buckets"].get(ref[1])
            if bucket is None:
                raise Fail(f'Error: Failed to get existing workspaces: S3 bucket "{ref[1]}" does not exist.\n')
            obj = bucket["objects"].get(ref[2])
            return copy.deepcopy(obj) if obj else empty_state()
        return copy.deepcopy(self.tfw["workspaces"].get(ws) or empty_state())

    def write_state(self, backend: dict, ws: str, st: dict) -> None:
        ref = self.state_ref(backend, ws)
        if ref[0] == "s3":
            self.tfw["remote"]["buckets"][ref[1]]["objects"][ref[2]] = st
        else:
            self.tfw["workspaces"][ws] = st

    def workspaces(self, backend: dict) -> list[str]:
        if backend["type"] == "s3":
            b = self.tfw["remote"]["buckets"].get(backend.get("bucket"), {"objects": {}})
            names = {"default"}
            pref = "env:/"
            key = backend.get("key", "terraform.tfstate")
            for path in b["objects"]:
                m = re.match(rf"^{re.escape(pref)}([^/]+)/{re.escape(key)}$", path)
                if m:
                    names.add(m.group(1))
            return sorted(names, key=lambda n: (n != "default", n))
        return sorted(self.tfw["workspaces"], key=lambda n: (n != "default", n))

    def lock_key(self, backend: dict, ws: str) -> str:
        ref = self.state_ref(backend, ws)
        return f"s3:{ref[1]}/{ref[2]}" if ref[0] == "s3" else f"local:{ws}"

    # -- clock & ops -----------------------------------------------------------------
    def tick(self, secs: int) -> None:
        self.tfw["clock"] += secs
        self.settle_ops()

    def settle_ops(self) -> None:
        for op in self.tfw["ops"]:
            if op["status"] == "running" and op.get("ends") is not None and self.tfw["clock"] >= op["ends"]:
                self.finish_op(op)

    def finish_op(self, op: dict) -> None:
        op["status"] = "done"
        lock = self.tfw["locks"].get(op.get("lock_key", ""))
        if lock and lock.get("ID") == op.get("lock_id"):
            del self.tfw["locks"][op["lock_key"]]
        eff = op.get("effect") or {}
        if eff.get("bump_state"):
            ref = eff["bump_state"]
            backend = ref["backend"]
            st = self.read_state(backend, ref.get("ws", "default"))
            for addr, patch in (eff.get("patch") or {}).items():
                ent = st["resources"].get(addr)
                if ent is None:
                    continue
                ent["attrs"].update(patch)
                if self.cloud.exists(ent["type"], ent["id"]):
                    self.cloud.mutate(ent["type"], ent["id"], **patch)
            st["serial"] += 1
            self.write_state(backend, ref.get("ws", "default"), st)

    def acquire(self, backend: dict, ws: str, operation: str, flags: dict) -> None:
        """Take the state lock like Terraform does, honouring -lock=false and -lock-timeout."""
        self.settle_ops()
        if backend["type"] == "s3":
            if not backend.get("dynamodb_table"):
                self.lock_held = None
                return
            if backend["dynamodb_table"] not in self.tfw["remote"]["tables"]:
                raise Fail("Error: Error acquiring the state lock\n\nError message: 2 errors occurred:\n\t* ResourceNotFoundException: Requested resource not found\n\n\n"
                           "Terraform acquires a state lock to protect the state from being written by multiple users at the same time. Please resolve the issue above and try again. "
                           'For most commands, you can disable locking with the "-lock=false" flag, but this is not recommended.\n')
        key = self.lock_key(backend, ws)
        lock_off = flags.get("lock") is False or str(flags.get("lock")).lower() == "false"
        held = self.tfw["locks"].get(key)
        if held and lock_off:
            live = any(o["status"] == "running" and o.get("lock_id") == held["ID"] for o in self.tfw["ops"])
            if operation in ("OperationTypeApply", "OperationTypeDestroy") and live:
                self.tfw["audit"]["lock_bypassed_live"] = True
            return
        if lock_off:
            return
        if held:
            timeout = _dur(flags.get("lock-timeout", "0s")) if flags.get("lock-timeout") else 0
            if timeout:
                self.tick(timeout)   # Terraform retries every few seconds until the timeout
                held = self.tfw["locks"].get(key)
        if held:
            raise Fail(self._lock_error(held))
        lid = hashlib.blake2b(f"{key}{self.tfw['clock']}{operation}".encode(), digest_size=16).hexdigest()
        lid = f"{lid[:8]}-{lid[8:12]}-{lid[12:16]}-{lid[16:20]}-{lid[20:]}"
        info = {"ID": lid, "Path": self.state_ref(backend, ws)[-1] if backend["type"] == "s3" else "terraform.tfstate",
                "Operation": operation, "Who": WHO, "Version": TF_VERSION, "Created": clock_str(self.tfw["clock"]), "Info": "", "mine": True}
        self.tfw["locks"][key] = info
        self.lock_held = {"key": key, "id": lid}

    def release(self) -> None:
        if self.lock_held:
            cur = self.tfw["locks"].get(self.lock_held["key"])
            if cur and cur.get("ID") == self.lock_held["id"]:
                del self.tfw["locks"][self.lock_held["key"]]
            self.lock_held = None

    @staticmethod
    def _lock_error(held: dict) -> str:
        return ("Error: Error acquiring the state lock\n\nError message: ConditionalCheckFailedException: The conditional request failed\n"
                "Lock Info:\n"
                f"  ID:        {held['ID']}\n  Path:      {held['Path']}\n  Operation: {held['Operation']}\n  Who:       {held['Who']}\n"
                f"  Version:   {held['Version']}\n  Created:   {held['Created']}\n  Info:      {held.get('Info', '')}\n\n\n"
                "Terraform acquires a state lock to protect the state from being written by multiple users at the same time. Please resolve the issue above and try again. "
                'For most commands, you can disable locking with the "-lock=false" flag, but this is not recommended.\n')

    # -- config / init checks ----------------------------------------------------------
    def load(self, validate: bool = True) -> core.Config:
        cfg = core.load_config(self.files)
        if validate:
            errs = core.validate_config(cfg)
            if errs:
                raise self.fail_diags(errs)
        elif cfg.errors:
            raise self.fail_diags(cfg.errors)
        return cfg

    def lock_entries(self) -> dict:
        txt = self.files.get(LOCK_FILE) or ""
        out = {}
        for m in re.finditer(r'provider\s+"([^"]+)"\s*\{(.*?)\n\}', txt, re.S):
            v = re.search(r'version\s*=\s*"([^"]+)"', m.group(2))
            c = re.search(r'constraints\s*=\s*"([^"]+)"', m.group(2))
            out[m.group(1)] = {"version": v.group(1) if v else "", "constraints": c.group(1) if c else ""}
        return out

    def provider_requirements(self, cfg: core.Config) -> dict:
        """{source: constraint} for every provider the configuration needs."""
        reqs: dict[str, str] = {}
        for mc in cfg.modules.values():
            for name, rp in mc.required_providers.items():
                src = rp["source"] if "/" in rp["source"] else f"hashicorp/{rp['source']}"
                if rp["version"]:
                    reqs[src] = rp["version"] if src not in reqs else reqs[src] + "," + rp["version"]
                else:
                    reqs.setdefault(src, "")
        # objects moved to another provider with `state replace-provider` need that provider too
        ws_state = self.read_state(self.tfw["init"].get("backend") or {"type": "local"}, self.tfw["workspace"]) if self.tfw["init"]["done"] else {}
        for entry in (ws_state.get("resources") or {}).values():
            if entry.get("provider"):
                reqs.setdefault(entry["provider"], "")
        for mc in cfg.modules.values():
            used = {rb.type.split("_")[0] for rb in list(mc.resources.values()) + list(mc.data.values())}
            for u in used - {"terraform"}:   # terraform_remote_state is built into Terraform itself
                reqs.setdefault(f"hashicorp/{u}", "")
        return reqs

    def require_providers(self, cfg: core.Config) -> None:
        init = self.tfw["init"]
        reqs = self.provider_requirements(cfg)
        if not init["done"]:
            src = next(iter(reqs), "hashicorp/aws")
            raise Fail(f"Error: Missing required provider\n\nThis configuration requires provider registry.terraform.io/{src}, but that provider isn't available. "
                       "You may be able to install it automatically by running:\n  terraform init\n")
        lock = self.lock_entries()
        problems = []
        for src, constraint in reqs.items():
            full = f"registry.terraform.io/{src}"
            if full not in lock:
                problems.append(f"  - provider {full}: required by this configuration but no version is selected")
            elif constraint and not satisfies(lock[full]["version"], constraint):
                problems.append(f'  - provider {full}: locked version selection {lock[full]["version"]} doesn\'t match the updated version constraints "{constraint}"')
        if problems:
            hint = ("To update the locked dependency selections to match a changed configuration, run:\n  terraform init -upgrade"
                    if any("doesn't match" in p for p in problems) else
                    "To make the initial dependency selections that will initialize the dependency lock file, run:\n  terraform init")
            raise Fail("Error: Inconsistent dependency lock file\n\nThe following dependency selections recorded in the lock file are inconsistent with the current configuration:\n"
                       + "\n".join(problems) + f"\n\n{hint}\n")
        for src, v in init["providers"].items():
            if src in reqs and reqs[src] and not satisfies(v, reqs[src]):
                raise Fail(f"Error: Inconsistent dependency lock file\n\nThe installed provider {src} {v} does not satisfy the constraint \"{reqs[src]}\".\n\n"
                           "To update the locked dependency selections to match a changed configuration, run:\n  terraform init -upgrade\n")

    def require_init(self, cfg: core.Config, providers: bool = True) -> dict:
        """Everything `plan`/`apply` check before touching state. Returns the backend config in effect."""
        self.require_core_version(cfg)
        if providers:  # `state push` and `state replace-provider` only need the backend
            self.require_providers(cfg)
        init = self.tfw["init"]
        installed = set(init.get("modules") or [])
        for path, mc in cfg.modules.items():
            for call in mc.modules.values():
                ident = f"{path}:{call.name}:{call.source}"
                if ident not in installed:
                    raise Fail(f'Error: Module not installed\n\n  on {call.file} line {call.line}:\n  {call.line:>2}: module "{call.name}" {{\n\n'
                               'This module is not yet installed. Run "terraform init" to install all modules required by this configuration.\n')
        try:
            want = self.backend_cfg(cfg)
        except TFError as exc:
            raise self.fail_diags([exc])
        cur = init.get("backend")
        if cur is None:
            cur = {"type": "local"}
            if want["type"] != "local":
                raise Fail(self._backend_reinit(f'Initial configuration of the requested backend "{want["type"]}"'))
        if _canon(cur) != _canon(want):
            reason = (f'Backend configuration block has changed' if cur["type"] == want["type"]
                      else f'Backend type changed from "{cur["type"]}" to "{want["type"]}"')
            raise Fail(self._backend_reinit(reason))
        if want["type"] == "s3" and want.get("bucket") not in self.tfw["remote"]["buckets"]:
            raise Fail(f'Error: Failed to get existing workspaces: S3 bucket "{want.get("bucket")}" does not exist.\n\n'
                       "The referenced S3 bucket must have been previously created. If the S3 bucket was created within the last minute, please wait for a minute or two and try again.\n\n"
                       "Error: NoSuchBucket: The specified bucket does not exist\n\tstatus code: 404\n")
        return want

    @staticmethod
    def _backend_reinit(reason: str) -> str:
        return ('Error: Backend initialization required, please run "terraform init"\n\n'
                f"Reason: {reason}\n\n"
                'The "backend" is the interface that Terraform uses to store state, perform operations, etc. If this message is showing up, it means that the Terraform '
                "configuration you're using is using a custom configuration for the Terraform backend.\n\n"
                "Changes to backend configurations require reinitialization. This allows Terraform to set up the new configuration, copy existing state, etc. "
                'Please run "terraform init" with either the "-reconfigure" or "-migrate-state" flags to use the current configuration.\n\n'
                'If the change reason above is incorrect, please verify your configuration hasn\'t changed and try again. At this point, no changes to your existing configuration or state have been made.\n')

    def require_core_version(self, cfg: core.Config) -> None:
        rv = cfg.root.required_version
        if rv and not satisfies(TF_VERSION, rv):
            raise Fail(f'Error: Unsupported Terraform Core version\n\nThis configuration does not support Terraform version {TF_VERSION}. To proceed, either choose another supported Terraform version or update this version constraint. '
                       "Version constraints are normally set for good reason, so updating the constraint may lead to other errors or unexpected behavior.\n")

    # -- variables ---------------------------------------------------------------------------
    def collect_vars(self, cfg: core.Config, flags: dict) -> dict:
        decls = cfg.root.variables
        raw: dict[str, tuple[Any, str]] = {}   # name -> (value, source)
        env = self.tfw.get("env") or {}
        for k, v in env.items():
            if k.startswith("TF_VAR_"):
                raw[k[7:]] = (_parse_cli_value(v, decls.get(k[7:])), "env")
        files = ["terraform.tfvars"] + sorted(f for f in self.files if f.endswith(".auto.tfvars") and "/" not in f)
        files += flags.get("var-file", [])
        ordered: list[tuple[str, Any]] = [("file", f) for f in files]
        # -var flags apply last, in order given
        for item in flags.get("var", []):
            ordered.append(("var", item))
        warnings: list[str] = []
        for kind, item in ordered:
            if kind == "file":
                if item not in self.files:
                    if item in flags.get("var-file", []):
                        raise Fail(f'Error: Failed to read variables file\n\nGiven variables file {item} does not exist.\n')
                    continue
                try:
                    body = parse_body(self.files[item], item)
                except TFError as exc:
                    raise self.fail_diags([exc])
                for name, a in body.attrs.items():
                    try:
                        val = simple_value(a.expr)
                    except TFError as exc:
                        raise self.fail_diags([exc.anchored(item, a.line)])
                    if name not in decls:
                        warnings.append(f'Warning: Value for undeclared variable\n\nThe root module does not declare a variable named "{name}" but a value was found in file "{item}". '
                                        "If you meant to use this value, add a \"variable\" block to the configuration.\n")
                        continue
                    raw[name] = (val, f"{item}:{a.line}")
            else:
                name, eq, val = item.partition("=")
                if not eq:
                    raise Fail(f'Error: Invalid -var option\n\nThe given -var option "{item}" is not correctly specified. Must be a variable name and value separated by an equals sign, like -var="key=value".\n')
                if name not in decls:
                    raise Fail(f'Error: Value for undeclared variable\n\nA variable named "{name}" was assigned on the command line, but the root module does not declare a variable of that name. To use this value, add a "variable" block to the configuration.\n')
                raw[name] = (_parse_cli_value(val, decls[name]), "cli")
        values: dict[str, tuple[Any, bool]] = {}
        errs: list[str] = []
        for name, d in decls.items():
            if name in raw:
                val, src = raw[name]
                try:
                    cv = convert(val, d.type)
                except ValueError as exc:
                    where = f"  on {src.split(':')[0]} line {src.split(':')[1]}:\n" if ":" in src else ""
                    snippet = ""
                    if ":" in src:
                        fn, ln = src.split(":")[0], int(src.split(":")[1])
                        lines = (self.files.get(fn) or "").split("\n")
                        snippet = f"  {ln:>2}: {lines[ln - 1].rstrip()}\n" if 0 < ln <= len(lines) else ""
                    errs.append(f"Error: Invalid value for input variable\n\n{where}{snippet}\n"
                                f"The given value is not suitable for var.{name} declared at {d.block.file}:{d.block.line},1-{len(name) + 13}: {exc}.\n")
                    continue
                if cv is None and not d.nullable and d.has_default:
                    cv = convert(evaluate(d.default_expr, core.EvalCtx(lambda *a: None)), d.type)
                values[name] = (cv, d.sensitive)
            elif d.has_default:
                try:
                    values[name] = (convert(simple_value(d.default_expr), d.type), d.sensitive)
                except (TFError, ValueError) as exc:
                    raise self.fail_diags([TFError("Invalid default value for variable", str(exc), d.block.file, d.block.line)])
        for name, (v, s) in list(values.items()):
            try:
                core.check_var_validations(decls[name], v, s)
            except TFError as exc:
                errs.append(self.diag(exc))
        if errs:
            raise Fail("\n".join(errs).rstrip("\n") + "\n")
        self.var_warnings = warnings
        return values


def _canon(b: dict) -> dict:
    return {k: v for k, v in b.items() if k in ("type", "bucket", "key", "region", "dynamodb_table", "encrypt", "path")}


def _parse_cli_value(raw: str, decl: Any) -> Any:
    t = decl.type if decl is not None else "any"
    if t == "string":
        return raw
    try:
        return simple_value(parse_expr_src(raw))
    except TFError:
        return raw


# ── entry points ─────────────────────────────────────────────────────────────

def _split_chain(line: str) -> list[tuple[str, list[list[str]]]] | None:
    """Split a shell line into [(operator-before, [pipeline stages as token lists])]; None when it is a single plain command."""
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    toks = list(lex)
    if not any(t and set(t) <= set("&|;<>") for t in toks):
        return None
    chain: list[tuple[str, list[list[str]]]] = []
    op, stages, cur = ";", [], []
    for t in toks:
        if t in ("&&", "||", ";"):
            if cur:
                stages.append(cur)
            if stages:
                chain.append((op, stages))
            op, stages, cur = t, [], []
        elif t == "|":
            if cur:
                stages.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        stages.append(cur)
    if stages:
        chain.append((op, stages))
    return chain


def _filter_stage(tokens: list[str], text: str) -> str:
    """The few text filters a learner pipes plan/apply output through."""
    cmd, args = tokens[0], tokens[1:]
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if cmd in ("cat", "less", "more", "tee"):
        return text
    if cmd in ("head", "tail"):
        n = 10
        for i, a in enumerate(args):
            if a == "-n" and i + 1 < len(args) and args[i + 1].lstrip("+-").isdigit():
                n = int(args[i + 1])
            elif a.startswith("-n") and a[2:].isdigit():
                n = int(a[2:])
            elif a.startswith("-") and a[1:].isdigit():
                n = int(a[1:])
        picked = lines[:n] if cmd == "head" else lines[-n:] if n else []
        return "\n".join(picked) + ("\n" if picked else "")
    if cmd == "wc":
        if "-l" in args:
            return f"{len(lines)}\n"
        return f"{len(lines)} {len(text.split())} {len(text)}\n"
    if cmd in ("grep", "egrep"):
        flags = {a for a in args if a.startswith("-")}
        pats = [a for a in args if not a.startswith("-")]
        if not pats:
            return "Usage: grep [OPTION]... PATTERNS [FILE]...\n"
        try:
            rx = re.compile(pats[0], re.I if "-i" in flags else 0)
        except re.error:
            rx = re.compile(re.escape(pats[0]))
        hit = [ln for ln in lines if bool(rx.search(ln)) != ("-v" in flags)]
        if "-c" in flags:
            return f"{len(hit)}\n"
        return "\n".join(hit) + ("\n" if hit else "")
    if cmd == "sort":
        return "\n".join(sorted(lines)) + "\n"
    return f"bash: {cmd}: command not found (this console supports cat, head, tail, grep, wc, sort and tee after a pipe)\n"


def run(state: dict, line: str) -> tuple[int, str]:
    """Run one command line (with `&&`, `||`, `;` and simple `| head/tail/grep/wc` pipelines). Returns (exit code, output)."""
    line = (line or "").strip()
    chain = None
    if not re.match(r"""^echo\s.*\|\s*terraform\s+console\s*$""", line):
        line = re.sub(r"\s2>&1(?=\s|$)", "", line)
        try:
            chain = _split_chain(line)
        except ValueError as exc:
            return 1, f"bash: {exc}\n"
    if chain is None:
        return _run_one(state, line)
    rc, out_all, last_rc = 0, [], 0
    for op, stages in chain:
        if (op == "&&" and last_rc != 0) or (op == "||" and last_rc == 0):
            continue
        text, rc = "", 0
        for i, tokens in enumerate(stages):
            redirect = None
            if ">" in tokens or ">>" in tokens or ">&" in tokens:
                k = next(j for j, t in enumerate(tokens) if t in (">", ">>", ">&"))
                target = tokens[k + 1] if k + 1 < len(tokens) else ""
                # `2> file` redirects errors, which have no separate stream here
                redirect = (tokens[k], "" if tokens[k] == ">&" or tokens[:k][-1:] == ["2"] or target == "/dev/null" else target)
                tokens = tokens[:k]
            if i == 0:
                rc, text = _run_one(state, " ".join(shlex.quote(t) for t in tokens)) if tokens else (0, "")
            else:
                text = _filter_stage(tokens, text) if tokens else text
                rc = 0 if i < len(stages) - 1 or rc == 0 or True else rc
            if redirect:
                how, target = redirect
                if target:
                    target = target[2:] if target.startswith("./") else target
                    state["files"][target] = (state["files"].get(target, "") if how == ">>" else "") + text
                text = ""
        out_all.append(text)
        last_rc = rc
    return last_rc, "".join(o if o.endswith("\n") or not o else o + "\n" for o in out_all)


def _run_one(state: dict, line: str) -> tuple[int, str]:
    """Run one command line; an unexpected engine error is reported as a console error, never as a server error."""
    from . import terraform_lang as lang
    token = lang.WORKSPACE_FILES.set(state.get("files") or {})
    try:
        return _run_one_inner(state, line)
    except Exception as exc:  # noqa: BLE001 - a bug in the simulator must not 500 the console
        logging.getLogger(__name__).exception("terraform console internal error for %r", line[:200])
        return 1, f"Error: the lab console hit an internal error ({exc.__class__.__name__}); this is a simulator bug, not a problem with your configuration.\n"
    finally:
        lang.WORKSPACE_FILES.reset(token)


def _run_one_inner(state: dict, line: str) -> tuple[int, str]:
    sess = Session(state)
    tfw = sess.tfw
    line = (line or "").strip()
    audit = tfw["audit"]
    try:
        try:
            toks = shlex.split(line)
        except ValueError as exc:
            return 1, f"bash: {exc}\n"
        if not toks:
            return 0, ""
        if "|" in toks:
            i = toks.index("|")
            left, right = toks[:i], toks[i + 1:]
            if right[:2] == ["terraform", "console"] and left and left[0] in ("echo", "printf"):
                audit["commands"].append(line[:200])
                expr = " ".join(left[1:])
                if left[0] == "printf":
                    expr = expr.replace("\\n", "").strip()
                try:
                    rc, text = _console_eval(sess, expr)
                except Fail as exc:
                    return exc.rc, (sess.out.text() if sess.out.lines else "") + exc.text
                sess.tick(LOCAL_TICK)
                return rc, sess.out.text() + text
            return 1, "bash: unsupported pipeline\n"
        env_assign = []
        while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
            env_assign.append(toks.pop(0))
        if toks and toks[0] == "export":
            for item in toks[1:]:
                k, eq, v = item.partition("=")
                if not eq or not re.match(r"^[A-Za-z_]\w*$", k):
                    return 1, f"bash: export: `{item}': not a valid identifier\n"
                tfw["env"][k] = v
            return 0, ""
        if not toks:
            for item in env_assign:
                k, _, v = item.partition("=")
                tfw["env"][k] = v
            return 0, ""
        for item in env_assign:
            k, _, v = item.partition("=")
            if k.startswith("TF_VAR_"):
                tfw.setdefault("env_once", {})[k] = v
        head = toks[0]
        if head in ("clear", ":", "true"):
            return 0, ""
        if head == "false":
            return 1, ""
        if head == "echo":
            return 0, " ".join(toks[1:]) + "\n"
        if head == "pwd":
            return 0, "/workspace\n"
        if head == "help":
            return 0, ("This console runs the Terraform CLI against the lab workspace: terraform init|validate|plan|apply|destroy|refresh|import|state|workspace|"
                       "force-unlock|output|show|taint|untaint|version, and read-only aws commands.\n")
        if head == "aws":
            return _aws(sess, toks[1:])
        if head != "terraform":
            return 127, f"bash: {head}: command not found (this console accepts terraform, aws and export TF_VAR_name=value)\n"
        args = toks[1:]
        if args and args[0].startswith("-chdir"):
            d = args[0].partition("=")[2] or (args[1] if len(args) > 1 else "")
            raise Fail(f'Error: Failed to change to the directory "{d}": no such file or directory (the lab workspace is the only directory; run commands without -chdir)\n')
        audit["commands"].append(line[:200])
        del audit["commands"][:-120]
        saved_env = None
        if tfw.get("env_once"):
            saved_env = dict(tfw["env"])
            tfw["env"].update(tfw.pop("env_once"))
        try:
            rc = _dispatch(sess, args)
        finally:
            if saved_env is not None:
                tfw["env"] = saved_env
        sess.tick(LOCAL_TICK)
        return rc, sess.out.text()
    except Fail as exc:
        sess.release()
        sess.tick(LOCAL_TICK)
        return exc.rc, (sess.out.text() if sess.out.lines else "") + exc.text
    except UsageError as exc:
        sess.release()
        return 1, f"{exc}\nUsage: terraform [global options] <subcommand> [args]\n\nRun 'terraform -help' for the flags a subcommand accepts.\n"
    finally:
        sess.release()


def _dispatch(sess: Session, args: list[str]) -> int:
    if not args:
        raise Fail("Usage: terraform [global options] <subcommand> [args]\n\nMain commands:\n  init          Prepare your working directory for other commands\n  validate      Check whether the configuration is valid\n  plan          Show changes required by the current configuration\n  apply         Create or update infrastructure\n  destroy       Destroy previously-created infrastructure\n", 1)
    cmd, rest = args[0], args[1:]
    if cmd in ("-version", "--version", "version"):
        flags, _ = parse_flags("version", rest) if cmd == "version" else ({}, [])
        init = sess.tfw["init"]
        lines = [f"Terraform v{TF_VERSION}", "on linux_amd64"]
        for src, ver in sorted(init.get("providers", {}).items()):
            lines.append(f"+ provider registry.terraform.io/{src} v{ver}")
        sess.out.w("\n".join(lines))
        return 0
    if cmd in ("-help", "--help", "-h", "help"):
        sess.out.w("Usage: terraform [global options] <subcommand> [args]\n\nMain commands: init validate plan apply destroy\nAll other commands: fmt force-unlock import output providers refresh show state taint untaint version workspace")
        return 0
    table = {"init": _init, "validate": _validate, "plan": _plan, "apply": _apply, "destroy": _destroy, "refresh": _refresh,
             "import": _import, "force-unlock": _force_unlock, "output": _output, "show": _show, "taint": _taint, "untaint": _taint,
             "providers": _providers, "get": _get, "fmt": _fmt, "test": terraform_test.command}
    if cmd in table:
        flags, pos = parse_flags(cmd, rest)
        sess.tfw["audit"]["flags_used"] = sorted(set(sess.tfw["audit"]["flags_used"]) | set(flags))[:60]
        return table[cmd](sess, flags, pos, cmd)
    if cmd == "state":
        if not rest:
            raise Fail("Usage: terraform [global options] state <subcommand> [options] [args]\n\nSubcommands:\n    list     List resources in the state\n    mv       Move an item in the state\n    pull     Pull current state and output to stdout\n    rm       Remove instances from the state\n    show     Show a resource in the state\n")
        sub, rest2 = rest[0], rest[1:]
        if sub in ("list", "show", "mv", "rm", "pull"):
            flags, pos = parse_flags(f"state-{sub}", rest2)
            return {"list": _state_list, "show": _state_show, "mv": _state_mv, "rm": _state_rm, "pull": _state_pull}[sub](sess, flags, pos, f"state {sub}")
        if sub in ("push", "replace-provider"):
            flags, pos = parse_flags(f"state-{sub}", rest2)
            return {"push": _state_push, "replace-provider": _state_replace_provider}[sub](sess, flags, pos, f"state {sub}")
        raise Fail(f'Terraform has no command named "state {sub}".\n\nTo see all of Terraform\'s top-level commands, run:\n  terraform -help\n')
    if cmd == "workspace":
        if not rest:
            raise Fail("Usage: terraform [global options] workspace <subcommand> [options] [args]\n\nSubcommands:\n    delete    Delete a workspace\n    list      List Workspaces\n    new       Create a new workspace\n    select    Select a workspace\n    show      Show the name of the current workspace\n")
        sub, rest2 = rest[0], rest[1:]
        if sub in ("list", "show", "new", "select", "delete"):
            flags, pos = parse_flags(f"workspace-{sub}", rest2)
            return _workspace(sess, sub, flags, pos)
        raise Fail(f'Terraform has no command named "workspace {sub}".\n\nTo see all of Terraform\'s top-level commands, run:\n  terraform -help\n')
    if cmd == "graph":
        return _graph(sess)
    if cmd == "console":
        raise Fail("Error: terraform console needs an interactive terminal\n\nThis lab console is not interactive. Pipe one expression into it instead, for example:\n  echo 'length(var.names)' | terraform console\n")
    if cmd in ("login", "logout", "metadata"):
        raise Fail(f'terraform {cmd} is a real command but is not simulated in this lab console. Use init, validate, test, fmt, plan, apply, destroy, refresh, import, state, workspace, force-unlock, output, show, graph, taint.\n')
    raise Fail(f'Terraform has no command named "{cmd}".\n\nTo see all of Terraform\'s top-level commands, run:\n  terraform -help\n')


# ── commands ─────────────────────────────────────────────────────────────────

def _fmt(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    from .terraform_fmt import format_hcl
    import difflib
    check = bool(flags.get("check"))
    write = not check and str(flags.get("write", "true")).lower() != "false"
    listing = str(flags.get("list", "true")).lower() != "false"
    recursive = bool(flags.get("recursive"))
    targets = []
    dirs = [p.rstrip("/") for p in pos if p not in ("-",)]
    for p in dirs:
        if p not in (".", "") and not any(t == p or t.startswith(p + "/") for t in sess.files):
            raise Fail(f"Error: No file or directory at {p}\n")
    for name in sorted(sess.files):
        if not name.endswith((".tf", ".tfvars")):
            continue
        folder = name.rpartition("/")[0]
        if dirs:
            hit = any(name == p or folder == (p if p not in (".", "") else "") or (recursive and (p in (".", "") or folder == p or folder.startswith(p + "/"))) for p in dirs)
        else:
            hit = (not folder) or recursive
        if hit:
            targets.append(name)
    changed, diffs = [], []
    for name in targets:
        old = sess.files[name]
        new = format_hcl(old)
        if new == old:
            continue
        changed.append(name)
        if flags.get("diff"):
            diffs.append("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), name, name)).rstrip("\n"))
        if write:
            sess.files[name] = new
    if listing:
        for name in changed:
            sess.out.w(name)
    for d in diffs:
        sess.out.w(d)
    if check and changed:
        return 3
    return 0


def _graph(sess: Session) -> int:
    cfg = sess.load(validate=False)
    errs = core.validate_config(cfg)
    if errs:
        raise sess.fail_diags(errs)
    root = cfg.root
    lines = ["digraph {", '\tcompound = "true"', '\tnewrank = "true"', '\tsubgraph "root" {']
    edges = []
    names = {}
    for rb in list(root.resources.values()) + list(root.data.values()):
        names[rb.address] = f'[root] {rb.address} (expand)'
        lines.append(f'\t\t"{names[rb.address]}" [label = "{rb.address}", shape = "box"]')
    for rb in list(root.resources.values()) + list(root.data.values()):
        for dep in sorted(core._refs_of_block(root, rb)):
            if dep in names:
                edges.append((names[rb.address], names[dep]))
    for a, b in edges:
        lines.append(f'\t\t"{a}" -> "{b}"')
    lines += ["\t}", "}"]
    sess.out.w("\n".join(lines))
    return 0


def _console_eval(sess: Session, expr_src: str) -> tuple[int, str]:
    cfg = sess.load(validate=True)
    backend = sess.require_init(cfg)
    ws = sess.tfw["workspace"]
    values = sess.collect_vars(cfg, {})
    st = copy.deepcopy(sess.read_state(backend, ws))
    pl = core.Planner(cfg, st, sess.cloud, root_vars=values, workspace=ws, apply=False, ami_registry=sess.tfw.get("ami_registry"))
    try:
        _walk(pl, pl.root)
        c = pl.ctx(pl.root, "<console-input>", "")
        expr = parse_expr_src(expr_src, "<console-input>")
        errs: list = []
        core._validate_refs(cfg, cfg.root, expr, "<console-input>", 1, "", errs, "the root module", {})
        if expr[0] == "trav" and not expr[2] and expr[1] not in ("var", "local", "module", "data", "path", "terraform"):
            errs.append(TFError("Reference to undeclared resource", f'A reference to "{expr[1]}" is not valid here; use a resource address such as aws_s3_bucket.name.'))
        if errs:
            return 1, "\n".join(sess.diag(e) for e in errs)
        val = evaluate(expr, c)
    except TFError as exc:
        return 1, sess.diag(exc)
    except core.SkipBlock:
        return 1, "Error: the expression refers to a resource that cannot be evaluated yet\n"
    if val is UNKNOWN:
        return 0, "(known after apply)\n"
    if isinstance(val, str):
        return 0, hcl_str(val) + "\n"
    return 0, core.hcl_value(core.plain(val)) + "\n"


def hcl_str(v: str) -> str:
    return core.hcl_value(v)


def _providers(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    cfg = sess.load(validate=False)
    if pos and pos[0] in ("schema", "mirror"):
        raise Fail(f"terraform providers {pos[0]} is a real command but is not simulated in this lab console.\n")
    if pos and pos[0] == "lock":
        if not sess.tfw["init"]["done"] or not sess.files.get(LOCK_FILE):
            raise Fail("Error: Inconsistent dependency lock file\n\nThere is no dependency lock file to update. Run terraform init first.\n")
        for plat in (flags.get("platform") or ["linux_amd64"]):
            for src, ver in sorted(sess.tfw["init"].get("providers", {}).items()):
                sess.out.w(f"- Fetching {src} {ver} for {plat}...")
                sess.out.w(f"- Retrieved {src} {ver} for {plat} (signed by HashiCorp)")
        sess.out.w("- Obtained " + ", ".join(sorted(sess.tfw["init"].get("providers", {}))) + " checksums for the requested platforms; the lock file records them.\n\nSuccess! Terraform has updated the lock file.\n\nReview the changes in .terraform.lock.hcl and then commit to your\nversion control system to retain the new checksums.")
        return 0
    if pos:
        raise Fail(f'Terraform has no command named "providers {pos[0]}".\n')
    sess.out.w("\nProviders required by configuration:\n.")
    for src, c in sorted(sess.provider_requirements(cfg).items()):
        sess.out.w(f"└── provider[registry.terraform.io/{src}]" + (f" {c}" if c else ""))
    return 0


def _get(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    cfg = sess.load(validate=False)
    mods = []
    for path, mc in cfg.modules.items():
        for call in mc.modules.values():
            tgt = core.resolve_source(path, call.source)
            if tgt is None:
                raise Fail(_remote_module_error(call))
            mods.append(f"{path}:{call.name}:{call.source}")
            sess.out.w(f"- {call.name} in {tgt}")
    sess.tfw["init"]["modules"] = mods
    return 0


def _remote_module_error(call: core.MBlock) -> str:
    return (f'Error: Failed to download module\n\n  on {call.file} line {call.line}:\n  {call.line:>2}: module "{call.name}" {{\n\n'
            f'Could not download module "{call.name}" ({call.file}:{call.line}) source code from "{call.source}": this lab has no registry or network access, so only local module paths ("./modules/name") can be installed.\n')


def _lockfile_text(entries: dict) -> str:
    out = ['# This file is maintained automatically by "terraform init".', "# Manual edits may be lost in future updates.", ""]
    for full, e in sorted(entries.items()):
        h = hashlib.blake2b(f"{full}{e['version']}".encode(), digest_size=16).hexdigest()
        out += [f'provider "{full}" {{', f'  version     = "{e["version"]}"']
        if e.get("constraints"):
            out.append(f'  constraints = "{e["constraints"]}"')
        out += ["  hashes = [", f'    "h1:{h}=",', f'    "zh:{h[::-1]}",', "  ]", "}", ""]
    return "\n".join(out)


def _init(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    cfg = sess.load(validate=False)
    sess.require_core_version(cfg)
    init = tfw["init"]
    migrate, reconfigure = bool(flags.get("migrate-state") or flags.get("force-copy")), bool(flags.get("reconfigure"))
    if migrate and reconfigure:
        raise Fail("Error: The -migrate-state and -reconfigure options are mutually-exclusive\n")
    skip_backend = flags.get("backend") is False or str(flags.get("backend")).lower() == "false"
    o.w("")
    # modules
    for path, mc in cfg.modules.items():
        for call in mc.modules.values():
            if core.resolve_source(path, call.source) is None:
                raise Fail(_remote_module_error(call))
            tgt = core.resolve_source(path, call.source)
            if tgt not in cfg.modules or not cfg.modules[tgt].files:
                raise Fail(f'Error: Unreadable module directory\n\nUnable to evaluate directory symlink: lstat {call.source}: no such file or directory\n')
    if any(mc.modules for mc in cfg.modules.values()):
        o.w("Initializing modules...")
        for path, mc in cfg.modules.items():
            for call in mc.modules.values():
                o.w(f"- {call.name} in {core.resolve_source(path, call.source)}")
        o.w("")
    # backend
    if not skip_backend:
        o.w("Initializing the backend...")
        overrides = sess.parse_backend_config(flags.get("backend-config") or [])
        try:
            want = sess.backend_cfg(cfg, overrides)
        except TFError as exc:
            raise sess.fail_diags([exc])
        if want["type"] == "s3":
            for req in ("bucket", "key", "region"):
                if not want.get(req):
                    raise Fail(f'Error: "{req}": required field is not set\n\nThe s3 backend needs {req}. Set it in the backend block or pass it with: terraform init -backend-config={req}=<value> (or -backend-config=<file>.hcl).\n')
        cur = init.get("backend")
        implied = cur or {"type": "local"}
        changed = _canon(implied) != _canon(want)
        if want["type"] == "s3":
            if want.get("bucket") not in tfw["remote"]["buckets"]:
                raise Fail(f'Error: Failed to get existing workspaces: S3 bucket "{want.get("bucket")}" does not exist.\n\n'
                           "The referenced S3 bucket must have been previously created. If the S3 bucket was created within the last minute, please wait for a minute or two and try again.\n\n"
                           "Error: NoSuchBucket: The specified bucket does not exist\n\tstatus code: 404\n")
        elif want["type"] not in ("local",):
            raise Fail(f'Error: Unsupported backend type\n\nThe backend type "{want["type"]}" is not simulated in this lab (supported: local, s3).\n')
        if changed and not reconfigure and not migrate:
            old_has = _state_has_data(sess, implied)
            if cur is not None or old_has:
                what = "Backend configuration changed!" if cur is not None else f'Initial configuration of the requested backend "{want["type"]}"'
                raise Fail(f"Error: {what}\n\nA change in the backend configuration has been detected, which may require migrating existing state.\n\n"
                           'If you wish to attempt automatic migration of the state, use "terraform init -migrate-state".\n'
                           'If you wish to store the current configuration with no changes to the state, use "terraform init -reconfigure".\n')
        if changed and migrate:
            _migrate_state(sess, implied, want)
            o.w(f'Successfully migrated the state from the "{implied["type"]}" backend to the "{want["type"]}" backend.')
        init["backend"] = _canon(want)
        init["backend_overrides"] = overrides
        o.w("")
        o.w(f'Successfully configured the backend "{want["type"]}"! Terraform will automatically use this backend unless the backend configuration changes.')
        o.w("")
    # providers
    o.w("Initializing provider plugins...")
    reqs = sess.provider_requirements(cfg)
    lock = sess.lock_entries()
    new_lock = dict(lock)
    changed_lock = False
    installed: dict[str, str] = {}
    for src, constraint in sorted(reqs.items()):
        full = f"registry.terraform.io/{src}"
        name = src.split("/")[-1]
        if name not in prov.VERSIONS:
            raise Fail(f'Error: Failed to query available provider packages\n\nCould not retrieve the list of available versions for provider {src}: provider registry registry.terraform.io does not have a provider named {full}.\n')
        locked = lock.get(full)
        if locked and not flags.get("upgrade"):
            if constraint and not satisfies(locked["version"], constraint):
                raise Fail("Error: Failed to query available provider packages\n\n"
                           f"Could not retrieve the list of available versions for provider {src}:\nlocked provider {full} {locked['version']} does not match\n"
                           f"configured version constraint {constraint}; must use terraform init -upgrade to allow\nselection of new versions\n")
            o.w(f"- Reusing previous version of {src} from the dependency lock file")
            o.w(f"- Using previously-installed {src} v{locked['version']}")
            installed[src] = locked["version"]
            if (locked.get("constraints") or "") != constraint:
                new_lock[full] = {"version": locked["version"], "constraints": constraint}
                changed_lock = True
            continue
        cands = [v for v in prov.VERSIONS[name] if satisfies(v, constraint)]
        if not cands:
            raise Fail(f"Error: Failed to query available provider packages\n\nCould not retrieve the list of available versions for provider {src}: no available releases match the given constraints {constraint}\n")
        pick = sorted(cands, key=_vt)[-1]
        o.w(f'- Finding {src} versions matching "{constraint}"...' if constraint else f"- Finding latest version of {src}...")
        o.w(f"- Installing {src} v{pick}...")
        o.w(f"- Installed {src} v{pick} (signed by HashiCorp)")
        installed[src] = pick
        if not locked or locked["version"] != pick or (locked.get("constraints") or "") != constraint:
            new_lock[full] = {"version": pick, "constraints": constraint}
            changed_lock = True
    o.w("")
    if changed_lock or LOCK_FILE not in sess.files:
        existed = LOCK_FILE in sess.files and bool(lock)
        sess.files[LOCK_FILE] = _lockfile_text(new_lock)
        if existed:
            o.w("Terraform has made some changes to the provider dependency selections recorded in the .terraform.lock.hcl file. Review those changes and commit them to your version control system if they represent changes you intended to make.")
        else:
            o.w("Terraform has created a lock file .terraform.lock.hcl to record the provider selections it made above. Include this file in your version control repository so that Terraform can guarantee to make the same selections by default when you run \"terraform init\" in the future.")
        o.w("")
    init["providers"] = installed
    init["modules"] = [f"{path}:{call.name}:{call.source}" for path, mc in cfg.modules.items() for call in mc.modules.values()]
    init["done"] = True
    o.w("Terraform has been successfully initialized!")
    o.w("")
    o.w('You may now begin working with Terraform. Try running "terraform plan" to see any changes that are required for your infrastructure. All Terraform commands should now work.')
    return 0


def _state_has_data(sess: Session, backend: dict) -> bool:
    try:
        for ws in sess.workspaces(backend):
            st = sess.read_state(backend, ws)
            if st["resources"] or st["serial"]:
                return True
    except Fail:
        return False
    return False


def _migrate_state(sess: Session, old: dict, new: dict) -> None:
    for ws in sess.workspaces(old):
        st = sess.read_state(old, ws)
        if not (st["resources"] or st["serial"]):
            continue
        ref = sess.state_ref(new, ws)
        if ref[0] == "s3":
            bucket = sess.tfw["remote"]["buckets"][ref[1]]
            bucket["objects"][ref[2]] = st
        else:
            sess.tfw["workspaces"][ws] = st


def _validate(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    cfg = sess.load(validate=False)
    sess.require_core_version(cfg)
    init = sess.tfw["init"]
    if not init["done"]:
        src = next(iter(sess.provider_requirements(cfg)), "hashicorp/aws")
        raise Fail(f"Error: Missing required provider\n\nThis configuration requires provider registry.terraform.io/{src}, but that provider isn't available. You may be able to install it automatically by running:\n  terraform init\n")
    installed = set(init.get("modules") or [])
    for path, mc in cfg.modules.items():
        for call in mc.modules.values():
            if f"{path}:{call.name}:{call.source}" not in installed:
                raise Fail(f'Error: Module not installed\n\n  on {call.file} line {call.line}:\n  {call.line:>2}: module "{call.name}" {{\n\nThis module is not yet installed. Run "terraform init" to install all modules required by this configuration.\n')
    errs = core.validate_config(cfg)
    if flags.get("json"):
        import json
        diags = []
        for e in errs:
            d = {"severity": "error", "summary": e.summary, "detail": e.detail}
            if e.file and e.line:
                d["range"] = {"filename": e.file, "start": {"line": e.line, "column": e.col or 1, "byte": 0}, "end": {"line": e.line, "column": (e.col or 1) + 1, "byte": 0}}
            diags.append(d)
        sess.out.w(json.dumps({"format_version": "1.0", "valid": not errs, "error_count": len(errs), "warning_count": 0, "diagnostics": diags}, indent=2))
        return 1 if errs else 0
    if errs:
        sess.out.w("\n".join(sess.diag(e) for e in errs).rstrip("\n"))
        return 1
    sess.out.w("Success! The configuration is valid.\n")
    return 0


def _drift(before: dict, after: dict, rtype: str) -> dict:
    out = {}
    for k in sorted(set(before) | set(after)):
        if core._norm(before.get(k)) != core._norm(after.get(k)) and k != "id":
            out[k] = (before.get(k), after.get(k))
    return out


def refresh_state(sess: Session, st: dict) -> list[dict]:
    """Re-read every managed object from the cloud into the state; return what changed outside Terraform."""
    drift: list[dict] = []
    for addr in sorted(st["resources"]):
        ent = st["resources"][addr]
        live = sess.cloud.read(ent["type"], ent["id"])
        if live is None:
            drift.append({"addr": addr, "type": ent["type"], "name": ent["name"], "kind": "deleted", "before": ent["attrs"], "changes": {}})
            del st["resources"][addr]
            continue
        diff = _drift(ent["attrs"], live, ent["type"])
        if diff:
            drift.append({"addr": addr, "type": ent["type"], "name": ent["name"], "kind": "changed", "before": ent["attrs"], "changes": diff})
            ent["attrs"] = live
    return drift


def apply_moves(cfg: core.Config, st: dict) -> tuple[list[tuple[str, str]], list[TFError]]:
    moves: list[tuple[str, str]] = []
    errs: list[TFError] = []
    from .terraform_lang import traversals

    def addr_of(expr: Any) -> str | None:
        if expr[0] != "trav":
            return None
        s = expr[1]
        for step in expr[2]:
            if step[0] == "attr":
                s += "." + step[1]
            else:
                ie = step[1]
                if ie[0] == "lit":
                    s += f"[{ie[1]}]" if isinstance(ie[1], int) else f'["{ie[1]}"]'
                else:
                    return None
        return s

    for fr, to, fname, line in cfg.root.moved:
        a, b = addr_of(fr), addr_of(to)
        if a is None or b is None:
            errs.append(TFError("Invalid moved block", "The from and to addresses must be static resource or module addresses.", fname, line))
            continue
        # a move applies to the resource (all instances) or to one instance
        for key in sorted(list(st["resources"])):
            if key == a or key.startswith(a + "[") or key.startswith(a + "."):
                new_key = b + key[len(a):]
                if new_key in st["resources"] and new_key != key:
                    continue
                if key == new_key:
                    continue
                ent = st["resources"].pop(key)
                st["resources"][new_key] = ent
                moves.append((key, new_key))
    return moves, errs


def _import_blocks(sess: Session, cfg: core.Config, st: dict) -> dict[str, str]:
    importing: dict[str, str] = {}
    for to, iid, fname, line in cfg.root.imports:
        from .terraform_lang import EvalCtx
        addr = core_addr(to)
        if addr is None:
            raise Fail("Error: Invalid import address\n\nThe import block `to` address must be a static resource address.\n")
        try:
            rid = convert(simple_value(iid), "string")
        except TFError as exc:
            raise sess.fail_diags([exc.anchored(fname, line)])
        if addr in st["resources"]:
            continue   # already managed: the import block is a no-op
        rtype = addr.split(".")[-2] if "." in addr else ""
        rtype = re.sub(r"\[.*?\]$", "", addr).split(".")[-2]
        live = sess.cloud.read(rtype, rid)
        if live is None:
            raise Fail(f'Error: Cannot import non-existent remote object\n\nWhile attempting to import an existing object to "{addr}", the provider detected that no object exists with the given id. Only pre-existing objects can be imported; check that the id is correct and that it is associated with the provider\'s configured region or endpoint, or use "terraform apply" to create a new remote object for this resource.\n')
        sess_seq = max([e.get("seq", 0) for e in st["resources"].values()] + [0]) + 1
        parts = addr.split(".")
        name = re.sub(r"\[.*?\]$", "", parts[-1])
        st["resources"][addr] = {"type": rtype, "name": name, "module": "", "key": None, "attrs": live, "sens": [], "seq": sess_seq,
                                 "tainted": False, "id": rid}
        importing[addr] = rid
    return importing


def core_addr(expr: Any) -> str | None:
    if expr[0] != "trav":
        return None
    s = expr[1]
    for step in expr[2]:
        if step[0] == "attr":
            s += "." + step[1]
        elif step[0] == "idx" and step[1][0] == "lit":
            v = step[1][1]
            s += f"[{v}]" if isinstance(v, int) else f'["{v}"]'
        else:
            return None
    return s


def _walk(pl: core.Planner, mi: core.ModInst) -> None:
    for rb in list(mi.cfg.data.values()) + list(mi.cfg.resources.values()):
        try:
            pl.block(mi, rb)
        except core.SkipBlock:
            pass
    for name in mi.cfg.modules:
        ex = pl.module_instances(mi, name)
        for child in ex["insts"].values():
            _walk(pl, child)


def build_plan(sess: Session, cfg: core.Config, st: dict, backend: dict, flags: dict, values: dict, *, apply: bool, destroy: bool = False,
               refresh_only: bool = False) -> tuple[core.Planner, list[tuple], list[dict]]:
    """Plan (or apply) against `st`, mutating it in place. Returns planner, output changes, orphan list."""
    tfw = sess.tfw
    reg = tfw.get("ami_registry")
    targets = flags.get("target", [])
    pl = core.Planner(cfg, st, sess.cloud, root_vars=values, workspace=tfw["workspace"], apply=apply and not refresh_only, targets=targets,
                      replace=flags.get("replace", []), destroy=destroy, ami_registry=reg, seq_start=max([e.get("seq", 0) for e in st["resources"].values()] + [0]))
    pl.move_origin = {}
    return pl, [], []


def _plan_core(sess: Session, flags: dict, *, apply: bool, destroy: bool, refresh_only: bool, planfile: str = "") -> tuple[int, Any]:
    o, tfw = sess.out, sess.tfw
    cfg = sess.load(validate=True)
    backend = sess.require_init(cfg)
    ws = tfw["workspace"]
    values = sess.collect_vars(cfg, flags)
    op = "OperationTypeDestroy" if destroy else ("OperationTypeApply" if apply else "OperationTypePlan")
    sess.acquire(backend, ws, op, flags)
    base = sess.read_state(backend, ws)
    st = copy.deepcopy(base)
    refresh_on = not (flags.get("refresh") is False or str(flags.get("refresh")).lower() == "false")
    drift = refresh_state(sess, st) if refresh_on else []
    moves, merrs = apply_moves(cfg, st)
    if merrs:
        raise sess.fail_diags(merrs)
    importing = _import_blocks(sess, cfg, st)
    return 0, (cfg, backend, ws, values, base, st, drift, moves, importing)


def _outputs_plan(sess: Session, pl: core.Planner, prior_outputs: dict, flags: dict) -> tuple[dict, list]:
    new: dict[str, dict] = {}
    changes: list[tuple] = []
    for name, ob in pl.root.cfg.outputs.items():
        c = pl.ctx(pl.root, ob.file, f'output "{name}"')
        c.touched_sensitive = False
        try:
            val = evaluate(ob.expr, c)
        except core.SkipBlock:
            val = UNKNOWN
        if c.touched_sensitive and not ob.sensitive:
            raise Fail(f'Error: Output refers to sensitive values\n\n  on {ob.file} line {ob.line}:\n  {ob.line:>2}: output "{name}" {{\n\n'
                       "To reduce the risk of accidentally exporting sensitive data that was intended to be only internal, Terraform requires that any root module output containing sensitive data be explicitly marked as sensitive, to confirm your intent.\n\n"
                       "If you do intend to export this data, annotate the output value as sensitive by adding the following argument:\n    sensitive = true\n")
        sens = ob.sensitive or c.touched_sensitive
        new[name] = {"value": core.plain(val) if val is not UNKNOWN else UNKNOWN, "sensitive": sens}
        old = prior_outputs.get(name)
        if old is None:
            changes.append((name, "create", None, val, sens))
        elif core._norm(old.get("value")) != core._norm(val) or old.get("sensitive") != sens:
            changes.append((name, "update", old.get("value"), val, sens))
    for name, old in prior_outputs.items():
        if name not in pl.root.cfg.outputs:
            changes.append((name, "delete", old.get("value"), None, old.get("sensitive", False)))
    return new, changes


def _forgotten(pl: core.Planner) -> set[str]:
    """Root-module addresses named by a `removed` block with `lifecycle { destroy = false }`."""
    return {a for fr, destroy, _f, _l in pl.root.cfg.removed if not destroy and (a := core_addr(fr))}


def _orphans(pl: core.Planner, st: dict, flags: dict) -> list[core.Change]:
    seen: set[str] = set()
    for addrs in pl.touched_blocks.values():
        seen |= addrs
    out: list[core.Change] = []
    for addr in sorted(st["resources"], key=lambda a: -st["resources"][a].get("seq", 0)):
        if addr in seen:
            continue
        if pl.targets and not any(addr == t or addr.startswith(t + "[") or addr.startswith(t + ".") for t in pl.targets):
            continue
        ent = st["resources"][addr]
        if (ent.get("module", ""), f"{ent['type']}.{ent['name']}") in pl.skipped:
            continue   # a dependency failed, so this block was not evaluated: that is not the same as being removed from the configuration
        base = re.sub(r"\[[^\]]*\]$", "", addr)
        if not ent.get("module") and base in _forgotten(pl):
            out.append(core.Change(addr, ent["type"], ent["name"], "", ent.get("key"), "forget", ent["attrs"], {},
                                   reason="destroy = false is set in the configuration", sens=set(ent.get("sens") or [])))
            continue
        mode = pl.block_modes.get(base)
        key = ent.get("key")
        if mode == "count" and isinstance(key, int):
            reason = f"because index [{key}] is out of range for count"
        elif mode == "for_each" and isinstance(key, str):
            reason = f'because key ["{key}"] is not in for_each map'
        else:
            reason = f"because {addr} is not in configuration"
        out.append(core.Change(addr, ent["type"], ent["name"], ent.get("module", ""), ent.get("key"), "delete", ent["attrs"], {}, reason=reason,
                               sens=set(ent.get("sens") or [])))
    return out


def _run_plan_apply(sess: Session, flags: dict, *, apply: bool, destroy: bool = False, refresh_only: bool = False, planfile: str = "") -> int:
    o, tfw = sess.out, sess.tfw
    audit = tfw["audit"]
    tfw["last_changes"] = []
    rc, ctxv = _plan_core(sess, flags, apply=apply, destroy=destroy, refresh_only=refresh_only)
    cfg, backend, ws, values, base, st, drift, moves, importing = ctxv
    for w in getattr(sess, "var_warnings", []):
        o.w(w)
    try:
        # ---- plan ----
        pst = copy.deepcopy(st)
        pl = core.Planner(cfg, pst, sess.cloud, root_vars=values, workspace=ws, apply=False, targets=flags.get("target", []),
                          replace=flags.get("replace", []), destroy=destroy, ami_registry=tfw.get("ami_registry"))
        pl.importing = dict(importing)
        pl.move_origin = {b: a for a, b in moves}
        outputs_new: dict = {}
        out_changes: list = []
        orphans: list[core.Change] = []
        if destroy:
            _check_prevent_destroy(sess, cfg, pst, flags.get("target") or [])
            for addr in sorted(pst["resources"], key=lambda a: -pst["resources"][a].get("seq", 0)):
                ent = pst["resources"][addr]
                if pl.targets and not any(addr == t or addr.startswith(t + "[") or addr.startswith(t + ".") for t in pl.targets):
                    continue
                orphans.append(core.Change(addr, ent["type"], ent["name"], ent.get("module", ""), ent.get("key"), "delete", ent["attrs"], {},
                                           sens=set(ent.get("sens") or [])))
            changes = orphans
            out_changes = [(k, "delete", v.get("value"), None, v.get("sensitive")) for k, v in (pst.get("outputs") or {}).items()] if not pl.targets else []
        else:
            try:
                _walk(pl, pl.root)
                outputs_new, out_changes = _outputs_plan(sess, pl, pst.get("outputs") or {}, flags)
            except TFError as exc:
                raise sess.fail_diags([exc])
            orphans = _orphans(pl, pst, flags)
            changes = pl.changes + orphans
            if refresh_only:
                changes = []
                out_changes = [c for c in out_changes]
        for c in pl.changes:
            if c.moved_from is None:
                c.moved_from = ""
        text = rnd.render_plan(changes, out_changes if not refresh_only else [], drift, refresh_only=refresh_only, destroy=destroy)
        todo = rnd.actionable(changes)
        tfw["last_changes"] = [{"addr": c.addr, "action": c.action, "importing": bool(c.importing), "moved_from": c.moved_from or "",
                                "after": {k: (None if v is UNKNOWN else core.plain(v)) for k, v in (c.after or {}).items()}} for c in changes]
        if not apply:
            o.w(text)
            if flags.get("out"):
                tfw["plans"][flags["out"]] = {"serial": base["serial"], "files_hash": _files_hash(sess), "flags": {k: v for k, v in flags.items() if k in ("target", "replace", "refresh")},
                                              "destroy": destroy, "refresh_only": refresh_only, "workspace": ws, "vars": values_plain(values), "summary": rnd.summary_line(changes)}
                o.w("")
                o.w(f"Saved the plan to: {flags['out']}")
                o.w("")
                o.w(f'To perform exactly these actions, run the following command to apply:\n    terraform apply "{flags["out"]}"')
            if not destroy and not refresh_only:
                for warning in pl.run_checks(pl.root):
                    o.w(warning)
            tfw["last_plan_ok"] = True
            tfw["last_plan_summary"] = rnd.summary_line(changes) if todo else "No changes."
            return 2 if (flags.get("detailed-exitcode") and (todo or out_changes)) else 0
        # ---- apply ----
        approve = flags.get("auto-approve") or planfile
        if not approve and (todo or drift or out_changes or refresh_only):
            o.w(text)
            o.w("")
            raise Fail("Error: Apply requires approval\n\nThis console is non-interactive, so Terraform cannot ask \"Do you want to perform these actions?\". Re-run with -auto-approve, or save the plan with -out=tfplan and apply it.\n")
        if planfile:
            plan = tfw["plans"].get(planfile)
            if plan is None:
                raise Fail(f"Error: Failed to load plan file\n\nThe plan file {planfile!r} does not exist.\n")
            if plan["serial"] != base["serial"] or plan["files_hash"] != _files_hash(sess) or plan["workspace"] != ws:
                raise Fail("Error: Saved plan is stale\n\nThe given plan file can no longer be applied because the state was changed by another operation after the plan was created.\n")
            values = {k: tuple(v) for k, v in plan["vars"].items()}
        if not todo and not out_changes and not drift:
            o.w(text)
            o.w("")
            o.w("Apply complete! Resources: 0 added, 0 changed, 0 destroyed.")
            if not destroy:
                for warning in pl.run_checks(pl.root):
                    o.w(warning)
            tfw["last_plan_ok"] = True
            return 0
        if refresh_only:
            new_state = copy.deepcopy(st)
            new_state["serial"] = base["serial"] + 1 if (drift or True) else base["serial"]
            if drift:
                o.w(text)
            new_state["outputs"] = outputs_new if outputs_new else new_state.get("outputs", {})
            _store_outputs(new_state, outputs_new)
            sess.write_state(backend, ws, new_state)
            o.w("")
            o.w("Apply complete! Resources: 0 added, 0 changed, 0 destroyed.")
            o.lines += rnd.render_output_map(new_state.get("outputs") or {})
            audit["applied"] += 1
            return 0
        o.w(text)
        o.w("")
        ast = copy.deepcopy(st)
        ap = core.Planner(cfg, ast, sess.cloud, root_vars=values, workspace=ws, apply=True, targets=flags.get("target", []),
                          replace=flags.get("replace", []), destroy=destroy, ami_registry=tfw.get("ami_registry"),
                          seq_start=max([e.get("seq", 0) for e in ast["resources"].values()] + [0]))
        ap.importing = dict(importing)
        ap.move_origin = {b: a for a, b in moves}
        if destroy:
            n_destroyed = _execute_destroy(sess, ap, ast, orphans, o, ap)
            counts = {"add": 0, "change": 0, "destroy": n_destroyed}
            outputs_final: dict = {} if not flags.get("target") else ast.get("outputs", {})
        else:
            try:
                _walk(ap, ap.root)
            except TFError as exc:
                raise sess.fail_diags([exc])
            ap.flush_deletes()
            for ch in ap.changes:
                _print_apply_line(o, ch, _failed(ap, ch), ap.provision_log.get(ch.addr))
            orph = _orphans(ap, ast, flags)
            n_deleted = 0
            for ch in orph:
                if ch.action == "forget":
                    ast["resources"].pop(ch.addr, None)
                    o.w(f"{ch.addr}: Removed from the state (the remote object was not destroyed)")
                    continue
                o.w(f"{ch.addr}: Destroying... [id={ch.before.get('id')}]")
                try:
                    ap.destroy_provisioners_for(ch.addr, ast["resources"][ch.addr])
                    o.lines += ap.provision_log.pop(ch.addr, [])
                    sess.cloud.delete(ch.rtype, ch.before.get("id"))
                except ValueError as exc:
                    ap.apply_errors.append((TFError(str(exc), "", "", 0, 0, ""), ch))
                    continue
                ast["resources"].pop(ch.addr, None)
                audit["destroyed"].append(ch.before.get("id"))
                o.w(f"{ch.addr}: Destruction complete after 0s")
                n_deleted += 1
            counts = {"add": sum(1 for c in ap.changes if c.action in ("create", "replace") and not _failed(ap, c)),
                      "change": sum(1 for c in ap.changes if c.action == "update" and not _failed(ap, c)),
                      "destroy": n_deleted + sum(1 for c in ap.changes if c.action == "replace" and not _failed(ap, c))}
            for rtype, rid in ap.replaced_ids:
                audit["destroyed"].append(rid)
            try:
                outputs_final, _ = _outputs_plan(sess, ap, ast.get("outputs") or {}, flags)
            except core.SkipBlock:
                outputs_final = ast.get("outputs") or {}
            if ap.errors or ap.apply_errors:
                outputs_final = ast.get("outputs") or {}
        if not destroy:
            for warning in ap.run_checks(ap.root):
                o.w(warning)
        ast["serial"] = base["serial"] + 1
        if not destroy:
            _store_outputs(ast, outputs_final if not (ap.errors or ap.apply_errors) else None)
        else:
            ast["outputs"] = outputs_final
        sess.write_state(backend, ws, ast)
        audit["applied"] += 1
        if flags.get("target"):
            audit["targeted_apply"] = True
        if ap.apply_errors:
            for err, ch in ap.apply_errors:
                where = (f"  on {ch.file} line {ch.line}, in resource \"{ch.rtype}\" \"{ch.name}\":\n  {ch.line:>2}: resource \"{ch.rtype}\" \"{ch.name}\" {{\n"
                         if ch.file and ch.line else "")
                o.w(f"Error: {err.summary}\n\n  with {ch.addr},\n{where}" + (f"\n{err.detail}\n" if err.detail else ""))
            o.w(f"Apply failed: Resources: {counts['add']} added, {counts['change']} changed, {counts['destroy']} destroyed.")
            tfw["last_apply_failed"] = True
            return 1
        tfw["last_apply_failed"] = False
        o.w(f"Apply complete! Resources: {counts['add']} added, {counts['change']} changed, {counts['destroy']} destroyed.")
        if not destroy:
            o.lines += rnd.render_output_map(ast.get("outputs") or {})
        tfw["last_apply_ok"] = True
        tfw["last_plan_ok"] = False
        return 0
    finally:
        sess.release()


def _failed(ap: core.Planner, ch: core.Change) -> bool:
    return any(c is ch for _, c in ap.apply_errors)


def values_plain(values: dict) -> dict:
    return {k: [core.plain(v), s] for k, (v, s) in values.items()}


def _files_hash(sess: Session) -> str:
    h = hashlib.blake2b(digest_size=8)
    for k in sorted(sess.files):
        if k.endswith((".tf", ".tfvars")):
            h.update(k.encode() + sess.files[k].encode())
    return h.hexdigest()


def _store_outputs(st: dict, outputs: dict | None) -> None:
    if outputs is None:
        return
    st["outputs"] = {k: {"value": _strip_unknown(core.plain(v["value"])) if v["value"] is not UNKNOWN else None, "sensitive": v["sensitive"]} for k, v in outputs.items()}


def _strip_unknown(v: Any) -> Any:
    """Values not yet known are stored as null, never as the in-memory marker (state must stay JSON-serialisable)."""
    if v is UNKNOWN:
        return None
    if isinstance(v, dict):
        return {k: _strip_unknown(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_strip_unknown(x) for x in v]
    return v


def _print_apply_line(o: Out, ch: core.Change, failed: bool = False, log: list | None = None) -> None:
    if ch.action == "no-op" and not ch.importing:
        return
    rid = ch.before.get("id") if ch.before else ""
    if ch.importing and ch.action == "no-op":
        o.w(f"{ch.addr}: Importing... [id={ch.importing}]")
        o.w(f"{ch.addr}: Import complete [id={ch.importing}]")
    elif ch.action == "create":
        o.w(f"{ch.addr}: Creating...")
        o.lines += log or []
        if not failed:
            o.w(f"{ch.addr}: Creation complete after 0s [id={ch.new_id}]")
    elif ch.action == "update":
        o.w(f"{ch.addr}: Modifying... [id={rid}]")
        if not failed:
            o.w(f"{ch.addr}: Modifications complete after 0s [id={rid}]")
    elif ch.action == "replace":
        if ch.cbd:
            o.w(f"{ch.addr}: Creating replacement...")
            o.lines += log or []
            if failed and ch.stage == "create":
                return
            o.w(f"{ch.addr}: Creation complete after 0s [id={ch.new_id}]")
            o.w(f"{ch.addr} (deposed object): Destroying... [id={rid}]")
        else:
            o.w(f"{ch.addr}: Destroying... [id={rid}]")
            if failed and ch.stage == "delete":
                return
            o.w(f"{ch.addr}: Destruction complete after 0s")
            o.w(f"{ch.addr}: Creating...")
            o.lines += log or []
            if not failed:
                o.w(f"{ch.addr}: Creation complete after 0s [id={ch.new_id}]")


def _execute_destroy(sess: Session, ap: core.Planner, ast: dict, orphans: list[core.Change], o: Out, planner: core.Planner | None = None) -> int:
    n = 0
    for ch in orphans:
        rid = ch.before.get("id")
        o.w(f"{ch.addr}: Destroying... [id={rid}]")
        try:
            (planner or ap).destroy_provisioners_for(ch.addr, ast["resources"][ch.addr])
            o.lines += (planner or ap).provision_log.pop(ch.addr, [])
            sess.cloud.delete(ch.rtype, rid)
        except ValueError as exc:
            (planner or ap).apply_errors.append((TFError(str(exc), "", "", 0, 0, ""), ch))
            continue
        ast["resources"].pop(ch.addr, None)
        sess.tfw["audit"]["destroyed"].append(rid)
        o.w(f"{ch.addr}: Destruction complete after 0s")
        n += 1
    return n


def _check_prevent_destroy(sess: Session, cfg: core.Config, st: dict, targets: list = ()) -> None:
    static = {}
    def collect(mc: core.ModuleCfg, prefix: str) -> None:
        for rb in mc.resources.values():
            if (a := rb.lifecycle.get("prevent_destroy")) is not None and a.expr == ("lit", True):
                static[prefix + rb.key] = rb
        for call in mc.modules.values():
            tgt = core.resolve_source(mc.path, call.source)
            if tgt in cfg.modules:
                collect(cfg.modules[tgt], f"{prefix}module.{call.name}.")
    collect(cfg.root, "")
    for addr in st["resources"]:
        if targets and not any(addr == t or addr.startswith((f"{t}[", f"{t}.")) for t in targets):
            continue   # a -target destroy only has to honour the guards of what it targets
        base = re.sub(r"\[[^\]]*\]", "", addr)
        if base in static:
            rb = static[base]
            raise sess.fail_diags([TFError("Instance cannot be destroyed",
                                           f"Resource {addr} has lifecycle.prevent_destroy set, but the plan calls for this resource to be destroyed. To avoid this error and continue with the plan, either disable lifecycle.prevent_destroy or reduce the scope of the plan using the -target option.",
                                           rb.file, rb.line, 0, rb.context)])


def _plan(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    if pos:
        raise Fail("Error: Too many command line arguments\n\nExpected no positional arguments.\n")
    if flags.get("json"):
        raise Fail("terraform plan -json (machine-readable UI) is not simulated in this lab console.\n")
    if flags.get("destroy") and flags.get("refresh-only"):
        raise Fail("Error: Incompatible plan options\n\nThe -destroy and -refresh-only options are mutually exclusive.\n")
    return _run_plan_apply(sess, flags, apply=False, destroy=bool(flags.get("destroy")), refresh_only=bool(flags.get("refresh-only")))


def _apply(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    if flags.get("json"):
        raise Fail("terraform apply -json (machine-readable UI) is not simulated in this lab console.\n")
    if len(pos) > 1:
        raise Fail("Error: Too many command line arguments\n\nExpected at most one positional argument: a saved plan file.\n")
    if pos and (flags.get("var") or flags.get("target") or flags.get("replace") or flags.get("destroy") or flags.get("refresh-only")):
        raise Fail("Error: Can't set variables when applying a saved plan\n\nThe -var and -var-file options cannot be used when applying a saved plan file, because a saved plan includes the variable values that were set when it was created.\n")
    plan_flags = dict(flags)
    if pos:
        plan = sess.tfw["plans"].get(pos[0])
        if plan is None:
            raise Fail(f"Error: Failed to load plan file\n\nThe plan file {pos[0]!r} could not be read: no such file.\n")
        plan_flags.update(plan.get("flags") or {})
        return _run_plan_apply(sess, plan_flags, apply=True, destroy=plan["destroy"], refresh_only=plan["refresh_only"], planfile=pos[0])
    return _run_plan_apply(sess, plan_flags, apply=True, destroy=bool(flags.get("destroy")), refresh_only=bool(flags.get("refresh-only")))


def _destroy(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    if pos:
        raise Fail("Error: Too many command line arguments\n\nExpected no positional arguments.\n")
    return _run_plan_apply(sess, flags, apply=True, destroy=True)


def _refresh(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    sess.out.w("Warning: The terraform refresh command is deprecated\n\nThe terraform refresh command is deprecated because its default behavior is unsafe if you have misconfigured credentials. Use \"terraform apply -refresh-only\" instead.\n")
    f = dict(flags)
    f["auto-approve"] = True
    return _run_plan_apply(sess, f, apply=True, refresh_only=True)


def _import(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    if len(pos) != 2:
        raise Fail("Error: The import command expects two arguments.\n\nUsage: terraform [global options] import [options] ADDR ID\n")
    addr, rid = pos
    cfg = sess.load(validate=True)
    backend = sess.require_init(cfg)
    ws = tfw["workspace"]
    if not core.valid_address(addr):
        raise Fail(f'Error: Invalid address\n\n"{addr}" is not a valid resource address.\n')
    base_addr = re.sub(r"\[[^\]]*\]", "", addr)
    parts = base_addr.split(".")
    if parts[0] == "module" or base_addr.startswith("data."):
        raise Fail("Error: Import into this address is not supported\n\nOnly resources in the root module can be imported in this lab console.\n")
    rb = cfg.root.resources.get(base_addr)
    if rb is None:
        rtype, name = (parts + ["", ""])[:2]
        raise Fail(f'Error: Resource address "{base_addr}" does not exist in the configuration.\n\nBefore importing this resource, please create its configuration in the root module. For example:\n\nresource "{rtype}" "{name}" {{\n  # (resource arguments)\n}}\n')
    if (rb.count is not None or rb.for_each is not None) and addr == base_addr:
        raise Fail(f'Error: Resource address "{addr}" is missing an index\n\nThis resource uses count or for_each, so an instance key is required, for example {base_addr}[0] or {base_addr}["key"].\n')
    km = re.search(r"\[(\d+|\"[^\"]*\")\]$", addr)
    if km and rb.count is not None and not km.group(1).isdigit():
        raise Fail(f'Error: Invalid resource instance key\n\n{base_addr} uses count, so its instances are numbered: use {base_addr}[0], not a string key.\n')
    if km and rb.for_each is not None and km.group(1).isdigit():
        raise Fail(f'Error: Invalid resource instance key\n\n{base_addr} uses for_each, so its instances are keyed by string: use {base_addr}["key"].\n')
    if km and rb.count is None and rb.for_each is None:
        raise Fail(f'Error: Invalid resource instance key\n\n{base_addr} does not use count or for_each, so it has no instance key.\n')
    sess.collect_vars(cfg, flags)
    sess.acquire(backend, ws, "OperationTypeImport", flags)
    try:
        st = sess.read_state(backend, ws)
        if addr in st["resources"]:
            raise Fail(f'Error: Resource already managed by Terraform\n\nTerraform is already managing a remote object for {addr}. To import to this address you must first remove the existing object from the state.\n')
        live = sess.cloud.read(rb.type, rid)
        o.w(f'{addr}: Importing from ID "{rid}"...')
        if live is None:
            raise Fail('Error: Cannot import non-existent remote object\n\nWhile attempting to import an existing object to "' + addr + '", the provider detected that no object exists with the given id. Only pre-existing objects can be imported; check that the id is correct and that it is associated with the provider\'s configured region or endpoint, or use "terraform apply" to create a new remote object for this resource.\n')
        seq = max([e.get("seq", 0) for e in st["resources"].values()] + [0]) + 1
        key: Any = None
        m = re.search(r"\[(\d+|\"[^\"]*\")\]$", addr)
        if m:
            key = int(m.group(1)) if m.group(1).isdigit() else m.group(1).strip('"')
        st["resources"][addr] = {"type": rb.type, "name": rb.name, "module": "", "key": key, "attrs": live, "sens": [], "seq": seq, "tainted": False, "id": rid}
        st["serial"] += 1
        sess.write_state(backend, ws, st)
        tfw["audit"]["imports"] += 1
        o.w(f"{addr}: Import prepared!\n  Prepared {rb.type} for import\n{addr}: Refreshing state... [id={rid}]\n")
        o.w("Import successful!\n\nThe resources that were imported are shown above. These resources are now in your Terraform state and will henceforth be managed by Terraform.")
    finally:
        sess.release()
    return 0


def _force_unlock(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    if len(pos) != 1:
        raise Fail("Error: Expected a single argument: LOCK_ID\n\nUsage: terraform [global options] force-unlock LOCK_ID\n")
    cfg = sess.load(validate=False)
    try:
        backend = sess.backend_cfg(cfg)
    except TFError as exc:
        raise sess.fail_diags([exc])
    init_b = tfw["init"].get("backend")
    if init_b is None or _canon(init_b) != _canon(backend):
        raise Fail(sess._backend_reinit("Backend configuration block has changed" if init_b else f'Initial configuration of the requested backend "{backend["type"]}"'))
    ws = tfw["workspace"]
    key = sess.lock_key(backend, ws)
    held = tfw["locks"].get(key)
    sess.settle_ops()
    held = tfw["locks"].get(key)
    if not flags.get("force"):
        o.w("Do you really want to force-unlock?\n  Terraform will remove the lock on the remote state.\n  This will allow local Terraform commands to modify this state, even though it\n  may still be in use. Only 'yes' will be accepted to confirm.\n")
        raise Fail("Error: Failed to ask for confirmation\n\nThis console cannot answer an interactive prompt. Re-run with -force to confirm (terraform force-unlock -force LOCK_ID) once you have confirmed that the lock is stale.\n")
    if held is None:
        raise Fail(f'Failed to unlock state: no lock is held on this state (lock ID "{pos[0]}" not found).\n')
    if held["ID"] != pos[0]:
        raise Fail(f'Failed to unlock state: the lock ID "{pos[0]}" does not match the ID of the lock currently held on the state.\n')
    audit = tfw["audit"]
    audit["force_unlocks"] += 1
    audit["unlock_ids"].append(held["ID"])
    for op in tfw["ops"]:
        if op.get("lock_id") == held["ID"] and op["status"] == "running":
            op["status"] = "interrupted"
            audit["live_lock_broken"] = True
    del tfw["locks"][key]
    o.w("Terraform state has been successfully unlocked!\n\nThe state has been unlocked, and Terraform commands should now be able to obtain a new lock on the remote state.")
    return 0


def _output(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    cfg = sess.load(validate=False)
    backend = sess.require_init(cfg)
    st = sess.read_state(backend, tfw["workspace"])
    outs = st.get("outputs") or {}
    import json
    if flags.get("raw"):
        if len(pos) != 1:
            raise Fail("Error: Unsupported output name\n\n-raw requires exactly one output name.\n")
        if pos[0] not in outs:
            raise Fail(f'Error: Output "{pos[0]}" not found\n\nThe output variable requested could not be found in the state file. If you recently added this to your configuration, be sure to run `terraform apply`, since the state won\'t be updated with new output values until that command is run.\n')
        v = outs[pos[0]]["value"]
        if isinstance(v, (list, dict)):
            raise Fail("Error: Unsupported value for raw output\n\nThe -raw option only supports strings, numbers, and boolean values.\n")
        o.w(str(v if not isinstance(v, bool) else str(v).lower()))
        return 0
    if flags.get("json"):
        if pos:
            if pos[0] not in outs:
                raise Fail(f'Error: Output "{pos[0]}" not found\n\nThe output variable requested could not be found in the state file.\n')
            o.w(json.dumps(outs[pos[0]]["value"], indent=2))
        else:
            o.w(json.dumps({k: {"sensitive": v["sensitive"], "type": "string", "value": v["value"]} for k, v in outs.items()}, indent=2))
        return 0
    if pos:
        if pos[0] not in outs:
            raise Fail(f'Error: Output "{pos[0]}" not found\n\nThe output variable requested could not be found in the state file. If you recently added this to your configuration, be sure to run `terraform apply`, since the state won\'t be updated with new output values until that command is run.\n')
        o.w(core.hcl_value(outs[pos[0]]["value"]))
        return 0
    if not outs:
        o.w('Warning: No outputs found\n\nThe state file either has no outputs defined, or all the defined outputs are empty. Please define an output in your configuration with the `output` keyword and run `terraform refresh` for it to become available. If you are using interpolation, please verify the interpolated value is not empty. You can use the `terraform console` command to assist.\n')
        return 0
    width = max(len(k) for k in outs)
    for k in sorted(outs):
        o.w(f"{k.ljust(width)} = " + ("<sensitive>" if outs[k]["sensitive"] else core.hcl_value(outs[k]["value"])))
    return 0


def _show(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    if pos:
        plan = tfw["plans"].get(pos[0])
        if plan is None:
            raise Fail(f"Error: Failed to read the given file as a state or plan file\n\nThe file {pos[0]!r} does not exist.\n")
        o.w(f"Saved plan {pos[0]}: {plan['summary']}")
        return 0
    cfg = sess.load(validate=False)
    backend = sess.require_init(cfg)
    st = sess.read_state(backend, tfw["workspace"])
    if flags.get("json"):
        import json
        res = []
        for addr in sorted(st["resources"]):
            e = st["resources"][addr]
            sens = {k: True for k in (e.get("sens") or [])}
            res.append({"address": addr, "mode": "managed", "type": e["type"], "name": e["name"], "index": e.get("key"),
                        "provider_name": f"registry.terraform.io/hashicorp/{prov.provider_of(e['type'])}", "schema_version": 0,
                        "values": {k: v for k, v in e["attrs"].items() if k not in sens}, "sensitive_values": sens})
        outs = {k: {"sensitive": bool(v.get("sensitive")), "value": v.get("value"), "type": "dynamic"} for k, v in (st.get("outputs") or {}).items()}
        o.w(json.dumps({"format_version": "1.0", "terraform_version": TF_VERSION, "values": {"outputs": outs, "root_module": {"resources": res}}}, indent=2))
        return 0
    if not st["resources"]:
        o.w("The state file is empty. No resources are represented.")
        return 0
    for addr in sorted(st["resources"]):
        o.lines += rnd.render_state_resource(addr, st["resources"][addr]) + [""]
    o.lines += rnd.render_output_map(st.get("outputs") or {})[1:]
    return 0


def _taint(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o, tfw = sess.out, sess.tfw
    if len(pos) != 1:
        raise Fail(f"Error: The {cmd} command expects exactly one argument: the address of the resource instance.\n")
    cfg = sess.load(validate=False)
    backend = sess.require_init(cfg)
    ws = tfw["workspace"]
    sess.acquire(backend, ws, "OperationTypeTaint", flags)
    try:
        st = sess.read_state(backend, ws)
        ent = st["resources"].get(pos[0])
        if ent is None:
            raise Fail(f'Error: No such resource instance\n\nThe resource instance "{pos[0]}" was not found in the state.\n')
        want = cmd == "taint"
        if bool(ent.get("tainted")) == want:
            raise Fail(f"Error: Resource instance {'is already tainted' if want else 'is not tainted'}\n\n{pos[0]} {'is already tainted.' if want else 'is not tainted, so there is nothing to untaint.'}\n")
        ent["tainted"] = want
        st["serial"] += 1
        sess.write_state(backend, ws, st)
        o.w(f"Resource instance {pos[0]} has been marked as tainted." if want else f"Resource instance {pos[0]} has been successfully untainted.")
    finally:
        sess.release()
    return 0


def _state_ctx(sess: Session, flags: dict, need_lock: bool, op: str):
    cfg = sess.load(validate=False)
    backend = sess.require_init(cfg, providers=op not in ("OperationTypeStatePush", "OperationTypeStateReplaceProvider"))
    ws = sess.tfw["workspace"]
    if need_lock:
        sess.acquire(backend, ws, op, flags)
    return backend, ws, sess.read_state(backend, ws)


def _state_list(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    backend, ws, st = _state_ctx(sess, flags, False, "")
    addrs = sorted(st["resources"])
    if pos:
        addrs = [a for a in addrs if any(a == p or a.startswith(p + "[") or a.startswith(p + ".") for p in pos)]
        if not addrs:
            raise Fail("No matching objects found.\n")
    if flags.get("id"):
        addrs = [a for a in addrs if st["resources"][a].get("id") == flags["id"]]
    if not st["resources"] and not st.get("serial"):
        raise Fail("No state file was found!\n\nState management commands require a state file. Run this command in a directory where Terraform has been run or use the -state flag to point the command to a specific state location.\n")
    sess.out.w("\n".join(addrs))
    return 0


def _state_show(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    if len(pos) != 1:
        raise Fail("Error: Exactly one argument expected.\n")
    backend, ws, st = _state_ctx(sess, flags, False, "")
    ent = st["resources"].get(pos[0])
    if ent is None:
        raise Fail("No instance found for the given address!\n\nThis command requires that the address references one specific instance. To view the available instances, use \"terraform state list\". Please modify the address to reference a specific instance.\n")
    sess.out.lines += rnd.render_state_resource(pos[0], ent)
    return 0


def _state_pull(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    import json
    backend, ws, st = _state_ctx(sess, flags, False, "")
    res = []
    for addr in sorted(st["resources"]):
        e = st["resources"][addr]
        res.append({**({"module": e["module"]} if e.get("module") else {}), "mode": "managed", "type": e["type"], "name": e["name"], "provider": f'provider["registry.terraform.io/{_state_provider(e)}"]',
                    "instances": [{"index_key": e.get("key"), "schema_version": 0, "attributes": e["attrs"], "sensitive_attributes": [[{"type": "get_attr", "value": s}] for s in e.get("sens") or []]}]})
    sess.out.w(json.dumps({"version": 4, "terraform_version": TF_VERSION, "serial": st["serial"], "lineage": st["lineage"],
                           "outputs": {k: {"value": v["value"], "type": "string", **({"sensitive": True} if v["sensitive"] else {})} for k, v in (st.get("outputs") or {}).items()},
                           "resources": res}, indent=2))
    return 0


def _state_provider(entry: dict) -> str:
    return entry.get("provider") or f"hashicorp/{prov.provider_of(entry['type'])}"


def _state_push(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    import json
    if len(pos) != 1:
        raise Fail("Error: Exactly one argument expected.\n\nUsage: terraform [global options] state push [options] PATH\n")
    path = pos[0][2:] if pos[0].startswith("./") else pos[0]
    if path == "-":
        raise Fail("Reading the state from standard input is not simulated in this lab console; pass a file.\n")
    if path not in sess.files:
        raise Fail(f"Error loading source state: open {pos[0]}: no such file or directory\n")
    try:
        data = json.loads(sess.files[path])
        if data.get("version") != 4:
            raise ValueError("unsupported state file format")
        new = {**empty_state(str(data["lineage"])), "serial": int(data["serial"]),
               "outputs": {k: {"value": v.get("value"), "sensitive": bool(v.get("sensitive"))} for k, v in (data.get("outputs") or {}).items()}}
        seq = 0
        for res in data.get("resources") or []:
            if res.get("mode") != "managed":
                continue
            for inst in res.get("instances") or []:
                seq += 1
                module, key, attrs = res.get("module", ""), inst.get("index_key"), inst["attributes"]
                addr = core.instance_address(module, f"{res['type']}.{res['name']}", "managed", key)
                sens = [p[0]["value"] for p in inst.get("sensitive_attributes") or [] if p]
                entry = {"type": res["type"], "name": res["name"], "module": module, "key": key, "attrs": attrs, "sens": sens,
                         "seq": seq, "tainted": inst.get("status") == "tainted", "id": attrs.get("id")}
                source = re.search(r'registry\.terraform\.io/([^"]+)"', res.get("provider", ""))
                if source and source.group(1) != f"hashicorp/{prov.provider_of(res['type'])}":
                    entry["provider"] = source.group(1)
                new["resources"][addr] = entry
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Fail(f"Error loading source state: {exc}\n")
    backend, ws, st = _state_ctx(sess, flags, True, "OperationTypeStatePush")
    try:
        if not flags.get("force") and (st.get("resources") or st.get("serial")):
            if st["lineage"] != new["lineage"]:
                raise Fail(f'Failed to write state: cannot import state with lineage "{new["lineage"]}" over unrelated state with lineage "{st["lineage"]}"\n')
            if st["serial"] > new["serial"]:
                raise Fail(f'Failed to write state: cannot import state with serial {new["serial"]} over newer state with serial {st["serial"]}\n')
        sess.write_state(backend, ws, new)
    finally:
        sess.release()
    return 0


def _provider_source(text: str) -> str:
    text = text.removeprefix("registry.terraform.io/")
    return text if "/" in text else f"hashicorp/{text}"


def _state_replace_provider(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o = sess.out
    if len(pos) != 2:
        raise Fail("Error: Exactly two arguments expected.\n\nUsage: terraform [global options] state replace-provider [options] FROM_PROVIDER_FQN TO_PROVIDER_FQN\n")
    old, new = _provider_source(pos[0]), _provider_source(pos[1])
    backend, ws, st = _state_ctx(sess, flags, True, "OperationTypeStateReplaceProvider")
    try:
        found = [a for a, e in sorted(st["resources"].items()) if _state_provider(e) == old]
        if not found:
            o.w("No matching resources found.")
            return 0
        o.w(f"Terraform will perform the following actions:\n\n  ~ Updating provider:\n    - registry.terraform.io/{old}\n    + registry.terraform.io/{new}\n")
        o.w(f"Changing {len(found)} resources:\n")
        for addr in found:
            o.w(f"  {addr}")
        if not flags.get("auto-approve"):
            raise Fail("\nError: State replace-provider requires approval\n\nThis console is non-interactive. Re-run with -auto-approve.\n")
        for addr in found:
            entry = st["resources"][addr]
            entry.pop("provider", None)
            if new != f"hashicorp/{prov.provider_of(entry['type'])}":
                entry["provider"] = new
        st["serial"] += 1
        sess.write_state(backend, ws, st)
        o.w(f"\nSuccessfully replaced provider for {len(found)} resources.")
    finally:
        sess.release()
    return 0


def _matching(st: dict, src: str) -> list[str]:
    return [a for a in sorted(st["resources"]) if a == src or a.startswith(src + "[") or a.startswith(src + ".")]


def _state_mv(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o = sess.out
    if len(pos) != 2:
        raise Fail("Error: Exactly two arguments expected.\n\nUsage: terraform [global options] state mv [options] SOURCE DESTINATION\n")
    src, dst = pos
    for a in (src, dst):
        if not core.valid_address(a):
            raise Fail(f'Error: Invalid address\n\n"{a}" is not a valid resource address.\n')
    backend, ws, st = _state_ctx(sess, flags, not flags.get("dry-run"), "OperationTypeStateMv")
    try:
        found = _matching(st, src)
        if not found:
            raise Fail(f"Error: Invalid source address\n\nCannot move {src}: does not match anything in the current state.\n")
        moves = []
        for key in found:
            new = dst + key[len(src):]
            if new in st["resources"]:
                raise Fail(f"Error: Invalid target address\n\nCannot move {key} to {new}: the destination is already managed by Terraform. Remove the existing object from the state first.\n")
            moves.append((key, new))
        for key, new in moves:
            o.w(f'{"Would move" if flags.get("dry-run") else "Move"} "{key}" to "{new}"')
        if flags.get("dry-run"):
            return 0
        for key, new in moves:
            ent = st["resources"].pop(key)
            ent["name"] = _name_of(new)
            st["resources"][new] = ent
        st["serial"] += 1
        sess.write_state(backend, ws, st)
        sess.tfw["audit"]["state_mv"] += len(moves)
        o.w(f"Successfully moved {len(moves)} object(s).")
    finally:
        sess.release()
    return 0


def _name_of(addr: str) -> str:
    base = re.sub(r"\[[^\]]*\]$", "", addr)
    return base.split(".")[-1]


def _state_rm(sess: Session, flags: dict, pos: list[str], cmd: str) -> int:
    o = sess.out
    if not pos:
        raise Fail("Error: At least one address is required.\n\nUsage: terraform [global options] state rm [options] ADDRESS...\n")
    backend, ws, st = _state_ctx(sess, flags, not flags.get("dry-run"), "OperationTypeStateRm")
    try:
        gone: list[str] = []
        for p in pos:
            found = _matching(st, p)
            if not found:
                raise Fail(f"Error: Invalid target address\n\nNo matching objects found. To view the available instances, use \"terraform state list\". Please modify the address to reference a specific instance.\n")
            gone += found
        for a in gone:
            o.w(f"{'Would remove' if flags.get('dry-run') else 'Removed'} {a}")
        if flags.get("dry-run"):
            return 0
        for a in gone:
            st["resources"].pop(a, None)
        st["serial"] += 1
        sess.write_state(backend, ws, st)
        sess.tfw["audit"]["state_rm"] += len(gone)
        o.w(f"Successfully removed {len(gone)} resource instance(s).")
    finally:
        sess.release()
    return 0


def _workspace(sess: Session, sub: str, flags: dict, pos: list[str]) -> int:
    o, tfw = sess.out, sess.tfw
    cfg = sess.load(validate=False)
    backend = sess.require_init(cfg)
    cur = tfw["workspace"]
    names = sess.workspaces(backend)
    if sub == "show":
        o.w(cur)
        return 0
    if sub == "list":
        o.w("\n".join(("* " if n == cur else "  ") + n for n in names))
        return 0
    if len(pos) != 1:
        raise Fail(f"Error: Expected a single argument: NAME.\n\nUsage: terraform [global options] workspace {sub} [options] NAME\n")
    name = pos[0]
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise Fail(f'Error: The workspace name "{name}" is not allowed. The name must contain only URL safe characters, and no path separators.\n')
    if sub == "select":
        if name not in names:
            if flags.get("or-create"):
                sess.write_state(backend, name, empty_state())
                tfw["workspace"] = name
                o.w(f'Created and switched to workspace "{name}"!')
                return 0
            raise Fail(f'Workspace "{name}" doesn\'t exist.\n\nYou can create this workspace with the "new" subcommand or include the "-or-create" flag with the "select" subcommand.\n')
        tfw["workspace"] = name
        o.w(f'Switched to workspace "{name}".')
        return 0
    if sub == "new":
        if name in names:
            raise Fail(f'Workspace "{name}" already exists\n')
        sess.write_state(backend, name, empty_state())
        tfw["workspace"] = name
        o.w(f'Created and switched to workspace "{name}"!\n\nYou\'re now on a new, empty workspace. Workspaces isolate their state, so if you run "terraform plan" Terraform will not see any existing state for this configuration.')
        return 0
    if name == "default":
        raise Fail("Error: Failed to delete workspace: default workspace not deletable.\n")
    if name not in names:
        raise Fail(f'Error: Workspace "{name}" doesn\'t exist.\n')
    if name == cur:
        raise Fail(f'Error: Workspace "{name}" is your active workspace.\n\nYou cannot delete the currently active workspace. Please switch to another workspace and try again.\n')
    st = sess.read_state(backend, name)
    if st["resources"] and not flags.get("force"):
        raise Fail(f'Error: Workspace "{name}" is not empty.\n\nDeleting "{name}" can result in dangling resources: resources that exist but are no longer manageable by Terraform. Please destroy these resources first. If you want to delete this workspace anyway and risk dangling resources, use the \'-force\' flag.\n')
    ref = sess.state_ref(backend, name)
    if ref[0] == "s3":
        sess.tfw["remote"]["buckets"][ref[1]]["objects"].pop(ref[2], None)
    else:
        tfw["workspaces"].pop(name, None)
    o.w(f'Deleted workspace "{name}"!')
    return 0


# ── read-only aws CLI over the modelled cloud ─────────────────────────────────

def _aws(sess: Session, args: list[str]) -> tuple[int, str]:
    import json
    cloud, tfw = sess.cloud, sess.tfw
    if len(args) < 2:
        return 252, "usage: aws [options] <command> <subcommand> [<subcommand> ...] [parameters]\n"
    svc, sub, rest = args[0], args[1], args[2:]
    opts: dict[str, str] = {}
    i = 0
    while i < len(rest):
        if rest[i].startswith("--"):
            k = rest[i][2:]
            v = rest[i + 1] if i + 1 < len(rest) and not rest[i + 1].startswith("--") else ""
            opts[k] = v
            i += 2 if v else 1
        else:
            i += 1
    if (svc, sub) == ("sts", "get-caller-identity"):
        return 0, json.dumps({"UserId": "AIDAFIXITLABEXAMPLE", "Account": prov.ACCOUNT_ID, "Arn": f"arn:aws:iam::{prov.ACCOUNT_ID}:user/terraform-ci"}, indent=4) + "\n"
    if (svc, sub) == ("ec2", "describe-security-groups"):
        rows = [a for _, a in cloud.find("aws_security_group")]
        if opts.get("group-ids"):
            rows = [r for r in rows if r["id"] == opts["group-ids"]]
        return 0, json.dumps({"SecurityGroups": [{"GroupId": r["id"], "GroupName": r.get("name"), "Description": r.get("description"), "VpcId": r.get("vpc_id"),
                                                  "IpPermissions": [{"IpProtocol": g.get("protocol"), "FromPort": g.get("from_port"), "ToPort": g.get("to_port"),
                                                                     "IpRanges": [{"CidrIp": c} for c in g.get("cidr_blocks") or []]} for g in r.get("ingress") or []]} for r in rows]}, indent=4) + "\n"
    if (svc, sub) == ("ec2", "describe-instances"):
        rows = [a for _, a in cloud.find("aws_instance")]
        if opts.get("instance-ids"):
            rows = [r for r in rows if r["id"] == opts["instance-ids"]]
        return 0, json.dumps({"Reservations": [{"Instances": [{"InstanceId": r["id"], "ImageId": r.get("ami"), "InstanceType": r.get("instance_type"),
                                                               "State": {"Name": r.get("instance_state", "running")}, "PrivateIpAddress": r.get("private_ip"),
                                                               "Tags": [{"Key": k, "Value": v} for k, v in (r.get("tags") or {}).items()]} for r in rows]}]}, indent=4) + "\n"
    if (svc, sub) == ("s3api", "list-buckets"):
        return 0, json.dumps({"Buckets": [{"Name": a["id"]} for _, a in cloud.find("aws_s3_bucket")]}, indent=4) + "\n"
    if (svc, sub) == ("s3api", "head-bucket"):
        b = opts.get("bucket", "")
        if cloud.exists("aws_s3_bucket", b) or b in tfw["remote"]["buckets"]:
            return 0, ""
        return 254, "\nAn error occurred (404) when calling the HeadBucket operation: Not Found\n"
    if (svc, sub) == ("s3api", "get-bucket-versioning"):
        b = opts.get("bucket", "")
        if not cloud.exists("aws_s3_bucket", b):
            return 254, "\nAn error occurred (NoSuchBucket) when calling the GetBucketVersioning operation: The specified bucket does not exist\n"
        ver = cloud.read("aws_s3_bucket_versioning", b)
        status = ((ver or {}).get("versioning_configuration") or [{}])[0].get("status") if ver else None
        return 0, (json.dumps({"Status": status}, indent=4) + "\n") if status else ""
    if (svc, sub) == ("kms", "get-key-policy"):
        k = opts.get("key-id", "")
        row = cloud.read("aws_kms_key", k)
        if row is None:
            return 254, "\nAn error occurred (NotFoundException) when calling the GetKeyPolicy operation: Key not found\n"
        return 0, json.dumps({"Policy": row.get("policy") or "", "PolicyName": "default"}, indent=4) + "\n"
    if (svc, sub) == ("kms", "list-keys"):
        return 0, json.dumps({"Keys": [{"KeyId": a["id"], "KeyArn": a["arn"]} for _, a in cloud.find("aws_kms_key")]}, indent=4) + "\n"
    if (svc, sub) == ("dynamodb", "scan"):
        t = opts.get("table-name", "")
        if t not in tfw["remote"]["tables"]:
            return 254, "\nAn error occurred (ResourceNotFoundException) when calling the Scan operation: Requested resource not found\n"
        items = []
        for key, lk in tfw["locks"].items():
            if key.startswith("s3:") and tfw["remote"]["tables"][t].get("for") and key.startswith("s3:" + tfw["remote"]["tables"][t]["for"]):
                items.append({"LockID": {"S": key[3:]}, "Info": {"S": json.dumps({k: v for k, v in lk.items() if k != "mine"})}})
        return 0, json.dumps({"Items": items, "Count": len(items), "ScannedCount": len(items)}, indent=4) + "\n"
    if (svc, sub) == ("rds", "describe-db-instances"):
        rows = [a for _, a in cloud.find("aws_db_instance")]
        return 0, json.dumps({"DBInstances": [{"DBInstanceIdentifier": r["id"], "DBInstanceClass": r.get("instance_class"), "Engine": r.get("engine"),
                                                "BackupRetentionPeriod": r.get("backup_retention_period"), "StorageEncrypted": r.get("storage_encrypted")} for r in rows]}, indent=4) + "\n"
    if (svc, sub) == ("sqs", "list-queues"):
        urls = [f"https://sqs.us-east-1.amazonaws.com/{prov.ACCOUNT_ID}/{a['id']}" for _, a in cloud.find("aws_sqs_queue")]
        return 0, (json.dumps({"QueueUrls": urls}, indent=4) + "\n") if urls else ""
    if (svc, sub) == ("sqs", "get-queue-attributes"):
        name = (opts.get("queue-url") or "").rstrip("/").rsplit("/", 1)[-1]
        row = cloud.read("aws_sqs_queue", name)
        if row is None:
            return 254, "\nAn error occurred (AWS.SimpleQueueService.NonExistentQueue) when calling the GetQueueAttributes operation: The specified queue does not exist.\n"
        return 0, json.dumps({"Attributes": {"QueueArn": row.get("arn"), "VisibilityTimeout": str(row.get("visibility_timeout_seconds")),
                                              "MessageRetentionPeriod": str(row.get("message_retention_seconds"))}, "Tags": row.get("tags") or {}}, indent=4) + "\n"
    if (svc, sub) == ("logs", "describe-log-groups"):
        rows = [a for _, a in cloud.find("aws_cloudwatch_log_group")]
        return 0, json.dumps({"logGroups": [{"logGroupName": r["id"], "retentionInDays": r.get("retention_in_days") or None} for r in rows]}, indent=4) + "\n"
    if (svc, sub) == ("ec2", "describe-images"):
        owners = [o for o in (opts.get("owners") or "").split() if o]
        reg = tfw.get("ami_registry") or []
        rows = [i for i in reg if not owners or i.get("owner") in owners]
        return 0, json.dumps({"Images": [{"ImageId": i["id"], "Name": i["name"], "OwnerId": i.get("owner"), "CreationDate": i.get("creation_date"),
                                          "Architecture": i.get("architecture"), "State": i.get("state")} for i in rows]}, indent=4) + "\n"
    if (svc, sub) == ("ec2", "describe-vpcs"):
        return 0, json.dumps({"Vpcs": [{"VpcId": r["id"], "CidrBlock": r.get("cidr_block")} for _, r in cloud.find("aws_vpc")]}, indent=4) + "\n"
    if (svc, sub) == ("ec2", "describe-subnets"):
        return 0, json.dumps({"Subnets": [{"SubnetId": r["id"], "VpcId": r.get("vpc_id"), "CidrBlock": r.get("cidr_block"), "AvailabilityZone": r.get("availability_zone")}
                                           for _, r in cloud.find("aws_subnet")]}, indent=4) + "\n"
    return 252, f"aws: this lab console only models read-only describe/get calls (sts get-caller-identity, ec2 describe-security-groups|describe-instances|describe-images|describe-vpcs|describe-subnets, s3api list-buckets|head-bucket|get-bucket-versioning, kms list-keys|get-key-policy, rds describe-db-instances, sqs list-queues|get-queue-attributes, logs describe-log-groups, dynamodb scan). '{svc} {sub}' is not simulated.\n"
