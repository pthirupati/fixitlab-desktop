@@ 1 Python syntax and virtual environments
== why
Python is the usual glue for operations work: readable, with a large library. A virtual environment gives each project its own packages, so upgrading one tool cannot break another or the system's own Python.

```mermaid
flowchart LR
  sys["system python3"] --> v1[".venv for tool A"]
  sys --> v2[".venv for tool B"]
  v1 --> r1["requirements A"]
  v2 --> r2["requirements B"]
```
== concepts
- **Indentation** — Leading whitespace defines blocks, so it is part of the syntax rather than style.
- **Core collections** — Lists keep order, dictionaries map keys to values and sets hold unique items with fast membership tests.
- **Comprehension** — A compact expression that builds a list, set or dictionary by looping and filtering.
- **Interpreter path** — `sys.executable` shows which Python is running, the quickest way to diagnose a wrong environment.
- **Virtual environment layout** — `.venv` has its own `bin` and `site-packages` and points to a base interpreter; recreate it rather than copy it.
== example
```bash
$ python3 -m venv .venv
$ source .venv/bin/activate
$ python -c 'import sys; print(sys.prefix != sys.base_prefix)'
True
$ pip install requests
$ pip freeze > requirements.txt
$ cat hosts.py
hosts = {"web-01": 91, "web-02": 42}
full = [name for name, pct in hosts.items() if pct > 80]
print(f"over 80%: {full}")
$ python hosts.py
over 80%: ['web-01']
```
== fail
**1. `ModuleNotFoundError` although you installed the package.**

It went into a different interpreter. Use `python -m pip install` with the environment active.

**2. `error: externally-managed-environment`.**

The distribution protects its system Python. Create a virtual environment.

**3. `IndentationError` or `TabError`.**

Mixed tabs and spaces. Configure the editor to use four spaces.
== real
Scripts that matter get a repository, a lock or requirements file and a virtual environment, so a colleague can run them the same way.
== quiz
? Why use a virtual environment?
+ To isolate a project's packages
- To make Python faster
- To encrypt code
- To avoid installing Python
= Each project keeps its own versions.
? Which installs into the interpreter you are running?
+ python -m pip install
- sudo pip install on the system
- copying files by hand
- pip freeze
= It ties pip to that Python.

@@ 2 Files, JSON, and subprocess
== why
Operations scripts read configuration, parse tool output and run commands. Using `json`, `pathlib` and `subprocess.run` with a list of arguments avoids fragile text slicing and shell injection.

```mermaid
flowchart LR
  cmd["subprocess.run([...])"] --> out["stdout as JSON"] --> parse["json.loads"] --> act["decide"] --> file["write file atomically"]
```
== concepts
- **pathlib.Path** — An object for file paths with methods for joining, reading, writing and globbing that replaces string concatenation.
- **Context manager** — A `with` block closes files and releases resources even when an exception is raised.
- **json.load and json.loads** — The first reads from a file object and the second from a string; `dump` and `dumps` mirror them.
- **CalledProcessError and TimeoutExpired** — The exceptions `subprocess.run` raises for a checked failure and for exceeding the time limit.
- **Atomic replace** — `Path.replace` renames over the target in one step when both are on the same filesystem.
== example
```bash
$ cat report.py
import json, subprocess
from pathlib import Path

r = subprocess.run(["ip", "-json", "addr"], capture_output=True, text=True, check=True, timeout=10)
names = [i["ifname"] for i in json.loads(r.stdout)]
tmp = Path("ifaces.json.tmp")
tmp.write_text(json.dumps(names))
tmp.replace("ifaces.json")
print(names)
$ python3 report.py
['lo', 'eth0']
```

Writing to a temporary file and renaming means a reader never sees half a file. `ip -json` is Linux (iproute2).
== fail
**1. A failed command goes unnoticed.**

Without `check=True`, a non-zero exit is ignored.

**2. A file name with spaces or `;` does something unexpected.**

`shell=True` with string formatting. Pass a list and no shell.

**3. The script hangs.**

The child waits for input or the network. Set `timeout`.
== real
Prefer a tool's JSON output option over parsing columns meant for people.
== quiz
? Safest way to run a command with a user-supplied file name?
+ subprocess.run with a list of arguments
- os.system with an f-string
- shell=True with quotes added by hand
- eval
= No shell interprets the name.
? What does check=True do?
+ Raises on a non-zero exit status
- Validates the arguments
- Runs the command twice
- Hides errors
= Failure becomes an exception.

@@ 3 Requests, APIs, and retries
== why
Most platforms are driven by HTTP APIs. A reliable client sets timeouts, checks the status, follows pagination and retries only what is safe.

```mermaid
flowchart LR
  s["Session + retry adapter"] --> get["GET with timeout"] --> st{"status ok?"}
  st -- yes --> page{"next link?"}
  page -- yes --> get
  st -- no --> err["raise_for_status"]
```
== concepts
- **Session** — Reuses connections and keeps shared headers and authentication across requests.
- **Timeout meaning** — The value limits connecting and each wait for data, not the total duration of a large download.
- **Idempotent methods** — GET, PUT and DELETE are designed to be repeatable; by default urllib3's `Retry` does not replay POST or PATCH after an error status.
- **Backoff** — Increasing delays between attempts give a struggling service room, and `Retry-After` states a wait the server wants.
- **Rate limiting** — APIs cap requests per period and commonly answer 429, or 403 on some services, when the cap is reached.
== example
```bash
$ cat repos.py
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

s = requests.Session()
s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1, status_forcelist=[429, 502, 503, 504])))
url = "https://api.github.com/orgs/python/repos?per_page=100"
count = 0
while url:
    r = s.get(url, timeout=10)
    r.raise_for_status()
    count += len(r.json())
    url = r.links.get("next", {}).get("url")
print(count)
$ python3 repos.py
```

It prints the number of public repositories, which changes over time. Unauthenticated calls are rate limited.
== fail
**1. The script hangs forever.**

`requests` has no default timeout. Always pass one.

**2. Only 30 results appear.**

Pagination was ignored.

**3. `JSONDecodeError`.**

The body is an error page. Call `raise_for_status()` before `.json()`.
== real
Tokens come from the environment or a secret store, never from the source file.
== quiz
? Default timeout of requests.get?
+ None, it can wait indefinitely
- 5 seconds
- 30 seconds
- 1 minute
= Set timeout explicitly.
? How do you get all pages here?
+ Follow the next link until there is none
- Request a bigger timeout
- Call the URL twice
- Use POST
= r.links exposes the Link header.

@@ 4 Boto3 and cloud automation
== why
Boto3 is the AWS SDK for Python. It turns console tasks into code you can review: list, tag, report, clean up. Credentials come from the standard chain (environment, profile, instance role).

```mermaid
flowchart LR
  code["script"] --> sess["Session: profile, region"] --> cli["client('ec2')"] --> pag["paginator"] --> api["AWS API, checked by IAM"]
```
== concepts
- **Client and resource** — A client maps closely to the service's API operations; a resource is a higher-level object interface that AWS no longer extends.
- **Credential chain** — Boto3 searches a fixed order of sources, so an environment variable can override the profile you expected.
- **ClientError** — The exception for errors returned by AWS, with the error code in `e.response["Error"]["Code"]`.
- **Waiter** — A helper that polls until a resource reaches a state, such as an instance running.
- **DryRun** — Many EC2 operations accept it to check permissions without acting, reporting the outcome as an error code.
== example
```bash
$ cat untagged.py
import boto3
ec2 = boto3.Session(region_name="eu-west-1").client("ec2")
for page in ec2.get_paginator("describe_instances").paginate():
    for res in page["Reservations"]:
        for i in res["Instances"]:
            keys = {t["Key"] for t in i.get("Tags", [])}
            if "owner" not in keys:
                print(i["InstanceId"], i["State"]["Name"])
$ python3 untagged.py
i-0a1b2c3d4e5f6a7b8 running
```

The ID shown is an example. The script only reads; add changes behind a `--apply` flag so the default is a dry run.
== fail
**1. `NoCredentialsError`.**

No source in the chain. Configure a profile or role.

**2. `AccessDenied` / `UnauthorizedOperation`.**

The identity lacks that action. Grant only it.

**3. Some instances are missing.**

Wrong region, or pagination skipped.
== real
Scheduled clean-up jobs run with a role limited to the resources carrying a specific tag.
== quiz
? Why use a paginator?
+ Large result sets arrive in several pages
- To encrypt results
- To avoid IAM
- It caches credentials
= One call returns only part of the list.
? Good default for a script that deletes things?
+ Dry run unless told to apply
- Delete immediately
- Run as administrator
- Skip logging
= Mistakes are seen before they happen.

@@ 5 Fabric / Paramiko for remote ops
== why
Sometimes you need to run a few commands on a few hosts from code. Paramiko implements SSH; Fabric wraps it with a simpler interface. For managing state across many hosts, a configuration tool is usually better.

```mermaid
flowchart LR
  script --> fab["fabric Connection"] --> ssh["SSH with key"] --> host["run command"] --> res["stdout, exit code"]
```
== concepts
- **Connection** — Fabric's object for one host, opening the SSH session when first needed and reading your SSH config.
- **Result** — What `run` returns, holding stdout, stderr and the exit code.
- **Host key policy** — Paramiko's `SSHClient` rejects unknown hosts by default, but a Fabric `Connection` is set to add them automatically unless you change its client's policy.
- **Gateway** — A connection through a bastion host, given in code or taken from `ProxyJump` or `ProxyCommand` in SSH config.
- **Group** — Fabric runs one command on several connections, serially or with threads, and reports failures per host.
== example
```bash
$ pip install fabric
$ cat disk.py
from fabric import Connection
for host in ["web-01", "web-02"]:
    with Connection(host, connect_timeout=5) as c:
        r = c.run("df --output=pcent / | tail -1", hide=True, warn=True)
        print(host, r.stdout.strip() if r.ok else f"failed: {r.exited}")
$ python3 disk.py
web-01 63%
web-02 41%
```

`warn=True` stops a non-zero exit from raising, so one bad host does not end the loop. A connection failure still raises and needs a `try`.
== fail
**1. `AuthenticationException` or "No authentication methods available".**

No usable key. Check the SSH agent or `key_filename`.

**2. Unknown host keys go unnoticed.**

A Fabric `Connection` accepts them by default. Load verified keys and set a rejecting policy on `c.client`; accepting any key allows interception.

**3. A `sudo` command hangs.**

It is waiting for a password. Use `c.sudo` with configuration, or a narrow passwordless rule.
== real
These scripts suit one-off collection during an incident; anything repeated weekly belongs in a playbook or agent.
== quiz
? What does warn=True change?
+ A failing command returns a result instead of raising
- It prints more warnings
- It skips SSH
- It runs as root
= You inspect r.ok yourself.
? Why not auto-accept host keys?
+ An impostor host would be trusted
- It slows the connection
- SSH forbids it entirely
- Keys expire daily
= Host keys prove which machine you reach.

@@ 6 FastAPI microservices
== why
Internal tools often need a small HTTP API. FastAPI validates requests from type hints and generates OpenAPI documentation automatically.

```mermaid
flowchart LR
  req --> route["path operation"] --> val{"types valid?"}
  val -- no --> e422["422 with details"]
  val -- yes --> fn["your function"] --> json["JSON response"]
```
== concepts
- **Path operation** — A function bound to an HTTP method and path by a decorator such as `@app.get`.
- **Pydantic model** — A class whose typed fields define, validate and document a request or response body.
- **Response model** — A declared output type filters and validates what is returned, preventing accidental exposure of internal fields.
- **Dependency injection** — `Depends` supplies shared things such as authentication or a database session to the functions that need them.
- **ASGI server** — FastAPI is the application; a server such as Uvicorn listens on the port and runs it.
== example
```bash
$ cat main.py
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()
hosts: dict[str, int] = {}

class Host(BaseModel):
    name: str
    disk_pct: int

@app.put("/hosts")
def put(h: Host):
    hosts[h.name] = h.disk_pct
    return {"ok": True}

@app.get("/hosts/{name}")
def get(name: str):
    if name not in hosts:
        raise HTTPException(404, "unknown host")
    return {"name": name, "disk_pct": hosts[name]}
$ uvicorn main:app --port 8000
$ curl -s -X PUT localhost:8000/hosts -H 'Content-Type: application/json' -d '{"name":"web-01","disk_pct":63}'
{"ok":true}
$ curl -s localhost:8000/hosts/web-02
{"detail":"unknown host"}
```
== fail
**1. 422 Unprocessable Entity.**

The body does not match the model; the response names the field.

**2. All requests stall together.**

Blocking code inside an `async def`. Use a plain `def` or an async library.

**3. Data disappears on restart.**

It was kept in memory, as here. Use a database.
== real
Add authentication before exposing anything that changes systems, even inside the network.
== quiz
? A string is sent for an int field. Result?
+ 422 with the failing field
- 500 always
- The value is silently 0
- 200
= Validation happens before your code.
? Where are the generated docs by default?
+ /docs
- /admin
- /swagger.yaml only
- There are none
= FastAPI serves interactive documentation.

@@ 7 Testing with pytest
== why
Automation that changes systems must be testable without them. pytest runs plain functions with `assert`; fixtures set up state; fakes replace the network.

```mermaid
flowchart LR
  logic["pure logic"] --> unit["fast tests"]
  io["API or shell calls"] --> fake["fake or monkeypatch"] --> unit
```
== concepts
- **Test discovery** — pytest collects files named `test_*.py` or `*_test.py` and the test functions inside them.
- **Fixture** — A function that provides prepared state to any test naming it as a parameter, with cleanup after `yield`.
- **monkeypatch** — Temporarily replaces attributes or environment variables and restores them after the test.
- **parametrize** — Runs one test function over a table of inputs and expected results.
- **pytest.raises** — Asserts that a block raises a given exception, which tests the failure path.
== example
```bash
$ cat clean.py
def stale(files, now, days=7):
    return [n for n, mtime in files if now - mtime > days * 86400]
$ cat test_clean.py
from clean import stale

def test_only_old_files_are_selected():
    assert stale([("old.log", 0), ("new.log", 900000)], now=1000000) == ["old.log"]

def test_boundary_is_kept():
    assert stale([("edge.log", 0)], now=7 * 86400) == []
$ pytest -q
..                                                                       [100%]
2 passed in 0.01s
```

Passing `now` in, not calling the clock inside, is what makes this testable.
== fail
**1. `ModuleNotFoundError` in tests.**

Run from the project root or install the package in editable mode.

**2. A test passes alone and fails in the suite.**

Shared state. Use fixtures such as `tmp_path`.

**3. Tests delete real files.**

Paths were hard-coded. Make them parameters.
== real
The boundary tests (empty list, exactly seven days) are where clean-up scripts go wrong.
== quiz
? Which fixture gives a temporary directory?
+ tmp_path
- capsys
- monkeypatch
- request
= It is unique per test.
? Why pass the current time as an argument?
+ So the test controls it
- Python has no clock
- To speed up the disk
- pytest forbids time
= Results become repeatable.

@@ 8 Packaging and Docker for Python apps
== why
A tool used by others needs a version, declared dependencies and an entry point. A container image additionally fixes the interpreter and system libraries.

```mermaid
flowchart LR
  src --> meta["pyproject.toml"] --> wheel --> img["image: slim base + wheel"] --> run["non-root container"]
```
== concepts
- **pyproject.toml** — The standard file declaring the build backend, project metadata and dependencies.
- **Wheel and sdist** — A wheel is a built package ready to install; a source distribution must be built first.
- **Editable install** — `pip install -e .` makes the environment use your working source, so changes apply without reinstalling.
- **Image layers** — Each instruction can add a cached layer, so copy rarely changing dependency files before application code.
- **Exec form** — A JSON-array `ENTRYPOINT` runs the program directly, so it receives stop signals instead of a shell.
== example
```bash
$ cat pyproject.toml
[project]
name = "opstool"
version = "0.1.0"
dependencies = ["requests>=2.31"]
[project.scripts]
opstool = "opstool.cli:main"
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"
$ pip install build && python -m build
Successfully built opstool-0.1.0.tar.gz and opstool-0.1.0-py3-none-any.whl
$ cat Dockerfile
FROM python:3.12-slim
COPY dist/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl
USER 10001
ENTRYPOINT ["opstool"]
```

This expects the code in an `opstool/` package with a `cli.py` that defines `main`.
== fail
**1. The installed command raises `ModuleNotFoundError`.**

The package was not included. Check the layout.

**2. The image is very large.**

A full base image and build tools. Use slim and multi-stage builds.

**3. Builds differ over time.**

Unpinned dependencies. Lock them for applications.
== real
Publish wheels to an internal index so teams install a named version instead of cloning.
== quiz
? Where is the command-line entry point declared?
+ [project.scripts]
- Dockerfile FROM
- requirements.txt
- setup.log
= pip creates the executable from it.
? Why run the container as a non-root user?
+ To limit damage if it is compromised
- It is faster
- pip needs it
- To open port 80
= Least privilege.

@@ 9 Async IO for high-throughput tools
== why
Checking 500 endpoints one after another is mostly waiting. `asyncio` lets one thread start many network operations and handle each as it finishes. It helps I/O-bound work, not heavy computation.

```mermaid
flowchart LR
  loop["event loop"] --> t1["check A (waiting)"]
  loop --> t2["check B (waiting)"]
  loop --> t3["check C (done, handle)"]
  sem["semaphore limits concurrency"] --> loop
```
== concepts
- **Coroutine** — The object returned by calling an `async def` function; it runs only when awaited or scheduled as a task.
- **Event loop** — The scheduler that resumes each task when its I/O is ready, one at a time on a single thread.
- **TaskGroup** — From Python 3.11, it runs related tasks and cancels the rest if one fails.
- **gather** — Returns results in argument order, and `return_exceptions=True` collects failures instead of raising the first.
- **to_thread** — Runs a blocking function in a worker thread so the loop stays responsive.
== example
```bash
$ cat ports.py
import asyncio

async def check(sem, host, port):
    async with sem:
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(host, port), 2)
            w.close()
            return host, port, "open"
        except (OSError, TimeoutError):
            return host, port, "closed"

async def main():
    sem = asyncio.Semaphore(100)
    for r in await asyncio.gather(*(check(sem, "127.0.0.1", p) for p in (22, 80, 5432))):
        print(*r)

asyncio.run(main())
$ python3 ports.py
127.0.0.1 22 open
127.0.0.1 80 closed
127.0.0.1 5432 closed
```

Needs Python 3.11 or later for `TimeoutError` to catch `wait_for`. Results depend on your machine; scan only hosts you are allowed to.
== fail
**1. `RuntimeWarning: coroutine was never awaited`.**

A coroutine was called without `await`.

**2. No speed-up.**

A blocking call (`time.sleep`, `requests`) inside async code. Use async equivalents or `asyncio.to_thread`.

**3. `Too many open files`.**

Unlimited concurrency. Use a semaphore.
== real
Set the limit with the target's capacity in mind; a health checker should not become a load test.
== quiz
? Which work benefits from asyncio?
+ Many network waits
- One large matrix multiply
- A single file rename
- Compiling code
= It overlaps waiting, not computation.
? What limits concurrent operations here?
+ The semaphore
- wait_for
- gather
- print
= Only that many run inside it.

@@ 10 Building internal platform CLIs
== why
A good command-line tool makes the safe way the easy way: clear help, a dry run, meaningful exit codes and machine-readable output, so both people and pipelines can use it.

```mermaid
flowchart LR
  args["arguments and config"] --> plan["compute changes"] --> dry{"--apply?"}
  dry -- no --> show["print plan, exit 0"]
  dry -- yes --> do["change, report, exit code"]
```
== concepts
- **argparse** — The standard library parser that produces help text, type conversion and usage errors from declarations.
- **Subcommands** — `add_subparsers` groups actions such as `list` and `prune` under one tool with their own options.
- **Exit codes** — Zero means success and non-zero failure, which is how shells and pipelines decide what happens next.
- **Idempotence** — Running the tool again after success should change nothing, which makes retries safe.
- **Configuration precedence** — A documented order, commonly flags over environment variables over a file, avoids surprising behaviour.
== example
```bash
$ cat prune.py
import argparse, sys, json
p = argparse.ArgumentParser(description="Remove stale releases")
p.add_argument("--keep", type=int, default=3)
p.add_argument("--apply", action="store_true")
a = p.parse_args()
if a.keep < 1:
    p.error("--keep must be at least 1")
releases = ["1.1", "1.2", "1.3", "1.4", "1.5"]
doomed = releases[:-a.keep]
print(json.dumps({"delete": doomed, "applied": a.apply}))
$ python3 prune.py
{"delete": ["1.1", "1.2"], "applied": false}
$ python3 prune.py --keep 0; echo $?
usage: prune.py [-h] [--keep KEEP] [--apply]
prune.py: error: --keep must be at least 1
2
```

The guard matters: `releases[:-0]` would be empty here, but other slicing mistakes with zero can select everything.
== fail
**1. A pipeline treats failure as success.**

The tool printed an error and exited 0.

**2. Nobody knows the options.**

No help text or examples.

**3. Logs break the JSON consumer.**

Send logs to stderr and data to stdout.
== real
Version the tool and print the version in bug reports.
== quiz
? Where should diagnostic messages go?
+ stderr
- stdout with the data
- a random file
- nowhere
= stdout stays parseable.
? Exit status argparse uses for bad arguments?
+ 2
- 0
- 1 always
- 255
= p.error exits with status 2.
