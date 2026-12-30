"""React and Node coding labs: the JavaScript program that loads the learner's module and runs the lab's tests.

``build_harness`` returns one self-contained program for the same sandboxed JavaScript runtime that grades every other
JavaScript lab (Node, or QuickJS under WebAssembly). The pieces are plain files beside this one:

  react.bundle.js    real React, react-test-renderer and the Sucrase JSX compiler (built by tools/js_vendor)
  sucrase.bundle.js  Sucrase alone, for Node labs that use ``import``
  node_api.js        in-memory ``fs``, ``path``, ``events``, ``stream``, ``http``, ``util``, ``crypto``
  react_env.js       render / query / fire-event helpers for React tests
  runner.js          loads the learner's module fresh for each test and prints the verdict
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

_HERE = Path(__file__).resolve().parent

# QuickJS has no MessageChannel, which React uses to queue work; Node has its own.
_PRELUDE = """if (typeof MessageChannel === 'undefined') {
  globalThis.MessageChannel = function () {
    var port1 = { onmessage: null };
    this.port1 = port1;
    this.port2 = { postMessage: function (data) {
      setTimeout(function () { if (port1.onmessage) port1.onmessage({ data: data }); }, 0);
    } };
  };
}"""

# coding_spec.runtime values handled here.
FRAMEWORKS = ("react", "node-api")


@functools.lru_cache(maxsize=None)
def _source(name: str) -> str:
    return (_HERE / name).read_text(encoding="utf-8")


def build_harness(framework: str, user_code: str, tests: list[dict], result_prefix: str) -> str:
    if framework not in FRAMEWORKS:
        raise ValueError(f"unknown framework {framework!r}")
    payload = [{"name": t.get("name", f"test_{i}"), "code": t.get("code", ""), "hidden": bool(t.get("hidden"))}
               for i, t in enumerate(tests)]
    react = framework == "react"
    parts = [
        _PRELUDE if react else "",
        _source("react.bundle.js" if react else "sucrase.bundle.js"),
        _source("node_api.js"),
        _source("react_env.js") if react else "",
        f"var __FIXIT_JOB = {json.dumps({'framework': framework, 'source': user_code, 'tests': payload, 'prefix': result_prefix})};",
        _source("runner.js"),
    ]
    return "\n;\n".join(p for p in parts if p)
