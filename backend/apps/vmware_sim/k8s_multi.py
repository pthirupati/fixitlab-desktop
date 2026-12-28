"""Graded labs with more than one cluster: the lab's own cluster plus `state["peers"]`, switched like any kubeconfig
(`kubectl config use-context`, `--context`). All clusters share the project files."""
from __future__ import annotations

import re
from contextlib import contextmanager


def _contexts(state: dict) -> list[dict]:
    names = [state["home_context"], *state["peers"]]
    return [{"name": n, "cluster": n, "server": f"https://10.0.{i}.10:6443",
             "namespace": ((state if n == state["home_context"] else state["peers"][n]).get("context") or {}).get("namespace", "default")}
            for i, n in enumerate(names)]


@contextmanager
def bound(state: dict, name: str | None = None):
    """The state of one of the lab's clusters (the current one by default), with files and contexts attached."""
    if not state.get("peers"):
        yield state
        return
    home = state["home_context"]
    name = name or state.get("active_context") or home
    target = state if name == home else state["peers"][name]
    target["files"] = state.setdefault("files", {})
    target["kube_context"], target["kube_contexts"] = name, _contexts(state)
    try:
        yield target
    finally:
        target.pop("kube_contexts", None)
        if target is not state:
            target.pop("files", None)


def run_line(state: dict, line: str) -> tuple[str, int]:
    from . import k8s_kubectl, k8s_world
    if not state.get("peers"):
        return k8s_kubectl.run_line(state, line)
    named = set(re.findall(r"--context[= ]+([\w@.-]+)", line.split("\n", 1)[0]))
    if len(named) > 1:
        return "error: use one --context per command line in this simulator", 1
    wanted = named.pop() if named else None
    if wanted and wanted not in (state["home_context"], *state["peers"]):
        return f'error: context "{wanted}" does not exist', 1
    with bound(state, wanted) as target:
        text, rc = k8s_kubectl.run_line(target, line)
        switch = target.pop("_switch_context", None)
        if switch:
            state["active_context"] = switch
        k8s_world.project(target)
    return text, rc
