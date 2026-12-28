"""The workstation terminal of the graded CI/CD and GitOps console.

It is a parser and a driver, not a shell. Every command works on the SAME state the console and the editor show: one working
tree per branch (the editor's "Save" writes to it), local commits until `git push`, and kubectl / helm / argocd / flux against
the lab's cluster and controllers. Anything that changes the system goes through `cicd_graded.handle_action`, so the terminal
obeys the same rules, change control and audit trail as the buttons, and can never do something the console refuses.
"""

from __future__ import annotations

import difflib
import json
import re
import shlex

from . import cicd_graded as cg
from . import cicd_kube as kube
from . import cicd_repo as repo

ROOT = "~/work"
MAX_LINES = 1500
MAX_LOCAL_COMMITS = 20

KUBE_MUTATING = {"apply", "create", "replace", "patch", "set", "scale", "label", "annotate", "delete", "autoscale", "expose", "run", "rollout"}
HELP = [
    "Workstation terminal (training model). The files are the same working copy the editor shows.",
    "  ls  cd  pwd  cat  echo TEXT > FILE  rm  clear      (one pipe to grep is supported; && and ; chain commands)",
    "  git status|diff|add|restore|commit -m MSG|push|pull|log|branch|checkout [-b]|revert SHA",
    "  kubectl get|describe|logs|apply|patch|set|scale|delete|rollout ...   helm list|history|status|template|rollback",
    "  argocd app list|get|diff|sync|history|rollback      flux get|reconcile|suspend|resume",
    "  gh run list|view ID [--log]|rerun ID",
]


class CliError(Exception):
    def __init__(self, lines: list[str] | str, rc: int = 1):
        super().__init__()
        self.lines, self.rc = [lines] if isinstance(lines, str) else lines, rc


# ── the working copy, shared with the editor ─────────────────────────────────────────

def state_of(state: dict) -> dict:
    c = state.setdefault("cli", {})
    c.setdefault("branch", state["repo"]["default_branch"])
    c.setdefault("cwd", "")
    for key in ("worktree", "commits", "staged"):
        c.setdefault(key, {})
    if c["branch"] not in state["repo"]["branches"]:
        c["branch"] = state["repo"]["default_branch"]
    return c


def committed(state: dict, branch: str) -> dict[str, str]:
    """The branch head plus the local commits that were not pushed yet."""
    files = repo.files_at(state["repo"], branch)
    for commit in state_of(state)["commits"].get(branch, []):
        _overlay(files, commit["changes"])
    return files


def tree(state: dict, branch: str) -> dict[str, str]:
    files = committed(state, branch)
    _overlay(files, state_of(state)["worktree"].get(branch, {}))
    return files


def _overlay(files: dict, changes: dict) -> None:
    for path, text in changes.items():
        if text is None:
            files.pop(path, None)
        else:
            files[path] = text


def write(state: dict, branch: str, path: str, text: str | None) -> str:
    """Change one file of the working copy. Returns an error message, or "" on success."""
    if not path or not cg.PATH_RE.match(path) or ".." in path.split("/") or path.startswith("/"):
        return "That file path is not allowed"
    if text is not None and len(text) > cg.MAX_BYTES:
        return "File content is too large"
    base = committed(state, branch)
    work = state_of(state)["worktree"].setdefault(branch, {})
    if text is None and path not in base:
        work.pop(path, None)
    elif base.get(path) == text:
        work.pop(path, None)
    else:
        if path not in base and path not in work and len(set(base) | set(work)) >= cg.MAX_FILES:
            return "Too many files in the repository"
        work[path] = text
    return ""


def forget(state: dict, branch: str, path: str) -> None:
    """The path was committed straight to the remote (console/editor commit): drop the local edit of it."""
    c = state_of(state)
    c["worktree"].get(branch, {}).pop(path, None)
    for commit in c["commits"].get(branch, []):
        commit["changes"].pop(path, None)
    c["commits"][branch] = [x for x in c["commits"].get(branch, []) if x["changes"]]
    staged = c["staged"].get(branch, [])
    if path in staged:
        staged.remove(path)


def view(state: dict) -> dict:
    c = state_of(state)
    changes, ahead = {}, {}
    for branch in state["repo"]["branches"]:
        local: dict = {}
        for commit in c["commits"].get(branch, []):
            local.update(commit["changes"])
        local.update(c["worktree"].get(branch, {}))
        if local:
            changes[branch] = local
        if c["commits"].get(branch):
            ahead[branch] = len(c["commits"][branch])
    return {"branch": c["branch"], "changes": changes, "ahead": ahead, "prompt": prompt(state)}


def prompt(state: dict) -> str:
    c = state_of(state)
    cwd = f"{ROOT}/{c['cwd']}" if c["cwd"] else ROOT
    return f"dev@workstation:{cwd} ({c['branch']})$"


# ── the terminal ──────────────────────────────────────────────────────────────

class Terminal:
    def __init__(self, state: dict):
        self.state = state
        self.c = state_of(state)

    @property
    def branch(self) -> str:
        return self.c["branch"]

    def files(self) -> dict[str, str]:
        return tree(self.state, self.branch)

    def path(self, arg: str) -> str:
        if arg in ("", "~", ROOT):
            return ""
        if arg.startswith(ROOT + "/"):
            return repo.norm_path("", arg[len(ROOT) + 1:])
        if arg.startswith("/"):
            return repo.norm_path("", arg)
        return repo.norm_path(self.c["cwd"], arg)

    def run(self, line: str) -> dict:
        line = (line or "").strip()
        out: list[str] = []
        rc = 0
        if len(line) > 2000:
            return self.result(["bash: command too long"], 1)
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars="|&;>")
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError as exc:
            return self.result([f"bash: {exc}"], 2)
        chain, cur, op = [], [], None
        for tok in tokens:
            if tok in ("&&", ";"):
                chain.append((op, cur))
                op, cur = tok, []
            else:
                cur.append(tok)
        chain.append((op, cur))
        for op, argv in chain:
            if not argv or (op == "&&" and rc != 0):
                continue
            try:
                lines, rc = self.command(argv)
            except CliError as exc:
                lines, rc = exc.lines, exc.rc
            out += lines
        return self.result(out, rc)

    def result(self, lines: list[str], rc: int) -> dict:
        if len(lines) > MAX_LINES:
            lines = lines[:MAX_LINES] + [f"... output truncated at {MAX_LINES} lines"]
        return {"ok": True, "lines": lines, "rc": rc, "prompt": prompt(self.state)}

    def command(self, argv: list[str]) -> tuple[list[str], int]:
        redirect = grep = None
        if "|" in argv:
            at = argv.index("|")
            argv, rest = argv[:at], argv[at + 1:]
            if rest[:1] != ["grep"] or "|" in rest or len([a for a in rest[1:] if not a.startswith("-")]) != 1:
                raise CliError("bash: only one pipe to grep PATTERN is supported here", 2)
            grep = ("-i" in rest, next(a for a in rest[1:] if not a.startswith("-")))
        for mode in (">>", ">"):
            if mode in argv:
                at = argv.index(mode)
                if at != len(argv) - 2:
                    raise CliError("bash: syntax error near redirection", 2)
                argv, redirect = argv[:at], (mode, argv[at + 1])
                break
        if not argv:
            raise CliError("bash: syntax error", 2)
        name, args = argv[0], argv[1:]
        handler = getattr(self, "cmd_" + name, None)
        if handler is None:
            raise CliError(f"bash: {name}: command not found", 127)
        lines, rc = handler(args)
        if grep:
            ignore, pattern = grep
            needle = pattern.lower() if ignore else pattern
            lines = [x for x in lines if needle in (x.lower() if ignore else x)]
            rc = 0 if lines else 1
        if redirect:
            if name not in ("echo", "cat", "helm", "kubectl"):
                raise CliError("bash: redirection is only available for echo, cat, helm and kubectl")
            target = self.path(redirect[1])
            prev = self.files().get(target, "") if redirect[0] == ">>" else ""
            err = write(self.state, self.branch, target, prev + "\n".join(lines) + "\n")
            if err:
                raise CliError(f"bash: {redirect[1]}: {err}")
            lines = []
        return lines, rc

    def act(self, action: str, **payload) -> tuple[list[str], int]:
        res = cg.handle_action(self.state, action, payload) or {"ok": False, "error": f"Unknown action: {action}"}
        if res.get("ok"):
            return str(res.get("message") or "").split("\n"), 0
        return str(res.get("error") or "failed").split("\n"), 1

    # ---- files -------------------------------------------------------------
    def cmd_help(self, args):
        return list(HELP), 0

    def cmd_clear(self, args):
        return ["\x1b[2J"], 0

    def cmd_pwd(self, args):
        return [f"/home/dev/work{'/' + self.c['cwd'] if self.c['cwd'] else ''}"], 0

    def cmd_cd(self, args):
        target = self.path(args[0] if args else "")
        if target and not repo.exists_dir(self.files(), target):
            raise CliError(f"bash: cd: {args[0]}: No such file or directory")
        self.c["cwd"] = target
        return [], 0

    def cmd_ls(self, args):
        rest = [a for a in args if not a.startswith("-")]
        hidden = any("a" in a for a in args if a.startswith("-"))
        target = self.path(rest[0]) if rest else self.c["cwd"]
        files = self.files()
        if target in files:
            return [rest[0]], 0
        prefix = target + "/" if target else ""
        names = set()
        for path in files:
            if path.startswith(prefix):
                head, slash, _ = path[len(prefix):].partition("/")
                names.add(head + slash)
        if not names and target:
            raise CliError(f"ls: cannot access '{rest[0] if rest else target}': No such file or directory", 2)
        return [n for n in sorted(names) if hidden or not n.startswith(".")], 0

    def cmd_cat(self, args):
        files, out = self.files(), []
        for arg in args:
            path = self.path(arg)
            if path not in files:
                raise CliError(f"cat: {arg}: No such file or directory")
            out += files[path].rstrip("\n").split("\n")
        return out, 0

    def cmd_echo(self, args):
        return " ".join(a for a in args if a != "-e").split("\n"), 0

    def cmd_rm(self, args):
        targets = [a for a in args if not a.startswith("-")]
        if not targets:
            raise CliError("rm: missing operand")
        for arg in targets:
            path = self.path(arg)
            if path not in self.files():
                raise CliError(f"rm: cannot remove '{arg}': No such file or directory")
            err = write(self.state, self.branch, path, None)
            if err:
                raise CliError(f"rm: {err}")
        return [], 0

    # ---- git ---------------------------------------------------------------
    def cmd_git(self, args):
        sub, rest = (args[0], args[1:]) if args else ("", [])
        branch, r = self.branch, self.state["repo"]
        work = self.c["worktree"].setdefault(branch, {})
        staged = self.c["staged"].setdefault(branch, [])
        local = self.c["commits"].setdefault(branch, [])
        staged[:] = [p for p in staged if p in work]
        base = committed(self.state, branch)

        def kind(path):
            return "deleted" if work[path] is None else "modified" if path in base else "new file"

        if sub == "status":
            out = [f"On branch {branch}"]
            if local:
                out.append(f"Your branch is ahead of 'origin/{branch}' by {len(local)} commit(s).")
            done = [p for p in sorted(work) if p in staged]
            todo = [p for p in sorted(work) if p not in staged]
            if done:
                out += ["Changes to be committed:"] + [f"\t{kind(p)}:   {p}" for p in done]
            if todo:
                out += ["Changes not staged for commit:"] + [f"\t{kind(p)}:   {p}" for p in todo]
            if not work:
                out.append("nothing to commit, working tree clean")
            return out, 0
        if sub == "diff":
            only = [self.path(a) for a in rest if not a.startswith("-")]
            out = []
            for path in sorted(work):
                if only and path not in only:
                    continue
                out += list(difflib.unified_diff((base.get(path) or "").splitlines(), (work[path] or "").splitlines(),
                                                 f"a/{path}", f"b/{path}", lineterm=""))
            return out, 0
        if sub in ("add", "restore"):
            every = not rest or any(a in (".", "-A", "--all") for a in rest)
            paths = sorted(work) if every else [self.path(a) for a in rest if not a.startswith("-")]
            for path in paths:
                if path not in work:
                    if path in base:
                        continue
                    raise CliError(f"fatal: pathspec '{path}' did not match any files", 128)
                if sub == "add":
                    if path not in staged:
                        staged.append(path)
                elif "--staged" in rest:
                    if path in staged:
                        staged.remove(path)
                else:
                    work.pop(path, None)
            return [], 0
        if sub == "commit":
            flags = [a for a in rest if a.startswith("-")]
            at = next((i for i, a in enumerate(rest) if a in ("-m", "-am", "--message")), None)
            message = rest[at + 1].strip()[:200] if at is not None and at + 1 < len(rest) else ""
            if not message:
                raise CliError("Aborting commit due to empty commit message.")
            if "-am" in flags or "-a" in flags:
                staged[:] = [p for p in work if p in base]
            if not staged:
                return ["nothing added to commit (use \"git add\")" if work else "nothing to commit, working tree clean"], 1
            if len(local) >= MAX_LOCAL_COMMITS:
                raise CliError("error: too many unpushed commits; push first")
            changes = {p: work.pop(p) for p in staged}
            staged.clear()
            local.append({"message": message, "changes": changes})
            return [f"[{branch}] {message}", f" {len(changes)} file(s) changed"], 0
        if sub == "push":
            if not local:
                return ["Everything up-to-date"], 0
            refusal = cg.change_refusal(self.state, "save_file", {"branch": branch})
            if refusal:
                raise CliError([f"! [remote rejected] {branch} -> {branch}"] + refusal.split("\n"))
            out = [f"To https://github.com/{r['name']}.git"]
            while local:
                commit = local.pop(0)
                out += cg._commit_and_run(self.state, branch, commit["changes"], commit["message"])["message"].split("\n")
            return out, 0
        if sub in ("pull", "fetch"):
            return ["Already up to date."], 0
        if sub == "log":
            n = next((int(a[1:]) for a in rest if re.fullmatch(r"-\d+", a)), 10)
            rows = [f"{c['sha']} {c['message']}  ({c['author']})" for c in repo.log(r, branch, n)]
            return [f"(local, not pushed) {c['message']}" for c in reversed(local)] + rows, 0
        if sub == "branch":
            return [("* " if b == branch else "  ") + b for b in sorted(r["branches"])], 0
        if sub in ("checkout", "switch"):
            names = [a for a in rest if not a.startswith("-")]
            if not names:
                raise CliError("error: switch what? give a branch name")
            create = any(a in ("-b", "-c") for a in rest)
            if create:
                lines, rc = self.act("create_branch", name=names[0], **{"from": branch})
                if rc:
                    return lines, rc
            elif names[0] not in r["branches"]:
                raise CliError(f"error: pathspec '{names[0]}' did not match any branch known to git")
            self.c["branch"] = names[0]
            return [f"Switched to {'a new ' if create else ''}branch '{names[0]}'"], 0
        if sub == "revert":
            names = [a for a in rest if not a.startswith("-")]
            if not names:
                raise CliError("usage: git revert <commit>")
            return self.act("revert_commit", branch=branch, sha=names[0])
        raise CliError(f"git: '{sub}' is not available here (status, diff, add, restore, commit, push, pull, log, branch, checkout, revert)")

    # ---- cluster -----------------------------------------------------------
    def context(self):
        from . import cicd_actions as actions
        ctx = actions.Ctx(self.state, {}, {}, "", {}, self.files(), self.state["repo"]["branches"][self.branch], self.branch, "push")
        ctx.checked_out = ctx.kube_ctx = True
        ctx.cwd = self.c["cwd"]
        return ctx

    def cmd_kubectl(self, args):
        from . import cicd_kubectl
        words = cicd_kubectl._opts(list(args))[1]        # flag values (`-n web get`) are not the verb
        verb = words[0] if words else ""
        dry = any(a.startswith("--dry-run") for a in args)
        if verb in ("get", "describe") and any("secret" in w.lower() for w in words[1:]) and (verb == "describe" or any(a.startswith(("-o", "--output")) for a in args)):
            raise CliError("Secret values are not shown in this lab.")
        if verb in ("edit", "exec", "port-forward", "cp", "attach", "debug"):
            raise CliError(f"kubectl {verb} is not available in this terminal; edit manifests in the editor, or the live object on the Cluster page.")
        if verb == "rollout" and words[1:2] in (["undo"], ["restart"]):
            target = words[2] if len(words) > 2 else ""
            name = target.split("/", 1)[1] if "/" in target else (words[3] if len(words) > 3 else "")
            ns = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-n", "--namespace")), "default")
            return self.act(f"rollout_{words[1]}", namespace=ns, name=name)
        mutating = verb in KUBE_MUTATING and not dry and not (verb == "rollout" and words[1:2] in (["status"], ["history"]))
        if mutating:
            refusal = cg.change_refusal(self.state, "delete_object" if verb == "delete" else "edit_live", {})
            if refusal:
                raise CliError(refusal.split("\n"))
        before = _snapshot(self.state) if mutating else {}
        ctx = self.context()
        rc, out = cicd_kubectl.kubectl(ctx, list(args), "")
        if mutating:
            _audit_changes(self.state, before)
        return _lines(ctx, out), rc

    def cmd_helm(self, args):
        from . import cicd_kubectl
        words = [a for i, a in enumerate(args) if not a.startswith("-") and not (i and args[i - 1] in ("-n", "--namespace"))]
        verb = words[0] if words else ""
        if verb == "rollback":
            ns = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-n", "--namespace")), "default")
            rest = words[1:]
            if not rest:
                raise CliError('Error: "helm rollback" requires at least 1 argument')
            return self.act("helm_rollback", namespace=ns, name=rest[0], revision=rest[1] if len(rest) > 1 else None)
        if verb not in ("list", "ls", "history", "status", "get", "template", "lint", "version"):
            raise CliError(f"helm {verb}: releases are changed by the pipeline in this lab (list, history, status, get, template, lint, rollback).")
        ctx = self.context()
        rc, out = cicd_kubectl.helm_cmd(ctx, list(args), "")
        return _lines(ctx, out), rc

    # ---- controllers -------------------------------------------------------
    def cmd_argocd(self, args):
        words = [a for a in args if not a.startswith("-")]
        if not self.state.get("argo", {}).get("apps"):
            raise CliError("FATA[0000] Argo CD is not installed in this lab")
        if words[:1] != ["app"] or len(words) < 2:
            raise CliError("usage: argocd app list|get|diff|sync|history|rollback")
        verb, rest = words[1], words[2:]
        from . import cicd_gitops
        apps = {a["name"]: a for a in cicd_gitops.argo_view(self.state)["apps"]}
        if verb == "list":
            return [f"{'NAME':<28}{'SYNC':<12}{'HEALTH':<12}PATH"] + [
                f"{n:<28}{a['sync']:<12}{a['health']:<12}{a['spec'].get('source', {}).get('path', '')}" for n, a in apps.items()], 0
        name = rest[0].split("/")[-1] if rest else ""
        if name not in apps:
            raise CliError(f"FATA[0000] application '{name}' not found")
        app = apps[name]
        if verb == "get":
            out = [f"Name:       {name}", f"Project:    {app['project']}", f"Sync:       {app['sync']} ({app['revision']})", f"Health:     {app['health']}"]
            out += [f"Condition:  {c if isinstance(c, str) else json.dumps(c)}" for c in app["conditions"]]
            out += [f"  {r['kind']:<22}{r['name']:<30}{r['sync']:<12}{r['health']}" for r in app["resources"]]
            return out, 0
        if verb == "diff":
            self.act("argo_diff", name=name)
            out = []
            for res in app["resources"]:
                if res.get("diff"):
                    out += [f"===== {res['kind']} {res['namespace']}/{res['name']} ======"] + res["diff"].split("\n")
            return out, 1 if out else 0
        if verb == "history":
            return [f"{'ID':<5}{'REVISION':<12}PHASE"] + [
                f"{h.get('id', ''):<5}{str(h.get('revision', ''))[:7]:<12}{h.get('phase', '')}" for h in app["history"]], 0
        if verb == "sync":
            return self.act("argo_sync", name=name, prune="--prune" in args)
        if verb == "rollback":
            if len(rest) < 2 or not rest[1].isdigit():
                raise CliError("usage: argocd app rollback NAME ID")
            return self.act("argo_rollback", name=name, id=int(rest[1]), prune="--prune" in args)
        raise CliError(f'FATA[0000] unknown command "{verb}" for "argocd app"')

    def cmd_flux(self, args):
        from . import cicd_gitops
        words = [a for a in args if not a.startswith("-")]
        if not self.state.get("flux"):
            raise CliError("✗ Flux is not installed in this lab")
        objects = cicd_gitops.flux_view(self.state)
        aliases = {"ks": "Kustomization", "kustomization": "Kustomization", "kustomizations": "Kustomization", "helmrelease": "HelmRelease",
                   "helmreleases": "HelmRelease", "hr": "HelmRelease", "git": "GitRepository", "helm": "HelmRepository",
                   "repository": "ImageRepository", "policy": "ImagePolicy", "update": "ImageUpdateAutomation"}
        verb, rest = (words[0], words[1:]) if words else ("", [])
        if rest[:1] in (["source"], ["image"]):
            rest = rest[1:]
        kind = aliases.get(rest[0]) if rest else None
        if verb == "get":
            kinds = [kind] if kind else list(objects)
            out = [f"{k.lower() + '/' + o['name']:<44}{str(bool(o['ready'])):<7}{'suspended ' if o['suspended'] else ''}{o['message']}"
                   for k in kinds for o in objects.get(k, [])]
            return out or ["✗ no objects found"], 0
        if verb in ("reconcile", "suspend", "resume"):
            if not kind or len(rest) < 2:
                raise CliError(f"usage: flux {verb} kustomization|helmrelease|source git|image repository NAME")
            return self.act(f"flux_{verb}", kind=kind.lower(), name=rest[1])
        raise CliError("usage: flux get|reconcile|suspend|resume ...")

    def cmd_gh(self, args):
        words = [a for a in args if not a.startswith("-")]
        if words[:1] != ["run"] or len(words) < 2:
            raise CliError("usage: gh run list|view ID [--log]|rerun ID")
        runs = self.state["runs"]
        if words[1] == "list":
            return [f"{r['id']:<6}{r['conclusion'] or r['status']:<12}{r['workflow']} #{r['number']}  {r['branch']}  {r['message']}" for r in runs[:15]], 0
        run = next((r for r in runs if len(words) > 2 and str(r["id"]) == words[2]), None)
        if run is None:
            raise CliError("could not find any workflow run with that ID")
        if words[1] == "rerun":
            return self.act("rerun", run_id=run["id"])
        if words[1] == "view":
            out = [f"{run['workflow']} #{run['number']} {run['conclusion'] or run['status']}"]
            for job in run["jobs"]:
                out.append(f"  {job['name']}: {job['conclusion'] or job['status']}")
                if "--log" in args:
                    for step in job["steps"]:
                        out += [f"    {step['name']} | {ln}" for ln in step["lines"]]
            return out, 0
        raise CliError("usage: gh run list|view ID [--log]|rerun ID")


def _lines(ctx, out: str) -> list[str]:
    lines = list(ctx.lines)
    if out:
        lines += out.rstrip("\n").split("\n")
    return lines


def _snapshot(state: dict) -> dict:
    return {k: json.dumps(kube.comparable(o), sort_keys=True, default=str) for k, o in state["cluster"]["objects"].items()}


def _audit_changes(state: dict, before: dict) -> None:
    """A change made with kubectl leaves the same audit entries as the console's live edit and delete."""
    after = _snapshot(state)
    for key in sorted(set(before) | set(after)):
        if before.get(key) == after.get(key):
            continue
        ns, kind, name = key.split("/")
        cg.audit(state, "delete_object" if key not in after else "edit_live", namespace="default" if ns == "-" else ns, kind=kind, name=name)
    cg.tick(state)


def run_command(state: dict, line: str) -> dict:
    return Terminal(state).run(line)
