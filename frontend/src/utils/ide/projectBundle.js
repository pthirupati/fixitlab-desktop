// Runs a multi-file Python project from one source string, for the in-browser Run button and visible tests.
// The loader is the same as _PY_PROJECT_LOADER in backend/apps/labs/code_exec.py, which is what Check Solution uses.
const LOADER = `import sys as _sys, types as _types
import importlib.abc as _abc, importlib.util as _util
def _install_project(sources, data):
    modules = {}
    for path, source in sources.items():
        parts = path[:-3].split("/")
        package = parts[-1] == "__init__"
        parts = parts[:-1] if package else parts
        for depth in range(1, len(parts)):
            modules.setdefault(".".join(parts[:depth]), ("", "", True))
        modules[".".join(parts)] = (path, source, package)
    tops = {name.split(".")[0] for name in modules}
    for name in [n for n in _sys.modules if n.split(".")[0] in tops]:
        del _sys.modules[name]

    class _ProjectFinder(_abc.MetaPathFinder, _abc.Loader):
        def find_spec(self, name, path=None, target=None):
            if name in modules:
                return _util.spec_from_loader(name, self, is_package=modules[name][2])
            return None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            path, source, _ = modules[module.__name__]
            exec(compile(source, path or module.__name__, "exec"), module.__dict__)

    _sys.meta_path[:] = [f for f in _sys.meta_path if type(f).__name__ != "_ProjectFinder"]
    _sys.meta_path.insert(0, _ProjectFinder())
    files = _types.ModuleType("projectfiles")
    files.FILES = dict(data)
    files.read = lambda path: files.FILES[path]
    files.paths = lambda prefix="": sorted(p for p in files.FILES if p.startswith(prefix))
    _sys.modules["projectfiles"] = files
`

export function isPythonProject(files) {
  return Object.keys(files || {}).some((path) => path.endsWith('/__init__.py'))
}

export function bundlePythonProject(files, entrypoint) {
  const sources = {}
  const data = {}
  Object.entries(files).forEach(([path, content]) => {
    if (typeof content !== 'string') return
    if (!path.endsWith('.py')) data[path] = content
    else if (path !== entrypoint) sources[path] = content
  })
  // A JSON string literal is also a Python string literal, so json.loads gets the maps back unchanged.
  const literal = (value) => JSON.stringify(JSON.stringify(value))
  return `${LOADER}import json as _json\n_install_project(_json.loads(${literal(sources)}), _json.loads(${literal(data)}))\n\n${files[entrypoint] ?? ''}`
}
