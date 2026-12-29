reading: The FastAPI documentation at fastapi.tiangolo.com and the Pydantic documentation.

@@ 1 Path and query params
== why
An HTTP URL carries two kinds of input. The **path** identifies a resource (`/users/42`), and the **query string** adjusts how you see it (`?limit=10&sort=name`). Both arrive as text. Somebody has to check that `42` is a number, that `limit` is not minus five, and answer politely when it is not.

FastAPI does this from the function signature. You annotate a parameter with a type, and the framework parses, validates, rejects bad input and documents the parameter. The declaration you write for Python's benefit is also the contract your clients read, so the two cannot drift apart.

== inside
When the decorator runs, at import time, FastAPI inspects the signature and classifies every parameter. A name that appears in the path template is a path parameter. A simple type such as `int`, `str` or `bool` that is not in the path is a query parameter. A Pydantic model is read from the request body. This classification happens once, not per request.

For each request, Starlette matches the URL against routes **in the order they were added** and stops at the first match. FastAPI then collects the raw strings, hands them to Pydantic for conversion and, if anything fails, returns 422 with a list of every error before your function is ever called.

`Annotated[int, Query(ge=1, le=100)]` adds constraints and metadata while leaving the type plain for your editor. A parameter with a default is optional; without one it is required, even if its type allows `None`.

| Declaration | Source | Required |
|---|---|---|
| `item_id: int` with `{item_id}` in path | path | yes |
| `q: str` | query | yes |
| `q: str \| None = None` | query | no |
| `tag: Annotated[list[str], Query()] = []` | repeated query key | no |
| `item: Item` | JSON body | yes |

> **Note:** A list parameter needs an explicit `Query()`. Without it FastAPI treats a list type as part of the request body.

== diagram
type: flow
title: Text in a URL to typed arguments
- Route match: paths are compared in declaration order.
- Extraction: raw strings are read from path and query.
- Conversion: Pydantic turns each string into the annotated type.
- Constraints: bounds and patterns are checked and errors collected.
- Call: the function runs only when every parameter is valid.

== examples
### Conversion and the 422 response
Only the parts of each error that matter are printed.

```python
from fastapi import FastAPI
from fastapi.testclient import TestClient

app = FastAPI()

@app.get("/items/{item_id}")
def read_item(item_id: int, verbose: bool = False):
    return {"item_id": item_id, "verbose": verbose}

client = TestClient(app)
print(client.get("/items/7?verbose=yes").json())
r = client.get("/items/seven?verbose=perhaps")
print(r.status_code)
for e in r.json()["detail"]:
    print(e["loc"], e["type"])
```

```output
{'item_id': 7, 'verbose': True}
422
['path', 'item_id'] int_parsing
['query', 'verbose'] bool_parsing
```

### Route order and constraints
A fixed path must be declared before the parameterised one that would swallow it.

```python
from typing import Annotated
from fastapi import FastAPI, Path, Query
from fastapi.testclient import TestClient

app = FastAPI()

@app.get("/users/me")
def me():
    return {"user": "current"}

@app.get("/users/{user_id}")
def user(user_id: Annotated[int, Path(gt=0)]):
    return {"user": user_id}

@app.get("/search")
def search(limit: Annotated[int, Query(ge=1, le=50)] = 10,
           tag: Annotated[list[str], Query()] = []):
    return {"limit": limit, "tag": tag}

client = TestClient(app)
print(client.get("/users/me").json())
print(client.get("/users/0").json()["detail"][0]["msg"])
print(client.get("/search?tag=a&tag=b").json())
print(client.get("/search?limit=500").json()["detail"][0]["msg"])
```

```output
{'user': 'current'}
Input should be greater than 0
{'limit': 10, 'tag': ['a', 'b']}
Input should be less than or equal to 50
```

== fail
**1. A request for /users/me returns 422 saying Input should be a valid integer, unable to parse string as an integer**

Cause: `/users/{user_id}` was declared above `/users/me`, so it matched first and tried to convert `me`.

Fix: Declare static routes before parameterised routes that share a prefix.

**2. AssertionError: Cannot use `Query` for path param 'item_id'**

Cause: A parameter whose name appears in the path template was also annotated with `Query()`.

Fix: Use `Path()` for it, or rename one of the two if you meant a separate query value.

**3. {"type": "missing", "loc": ["query", "q"], "msg": "Field required"}**

Cause: `q: str | None` without `= None` is still required; the type only says `None` is an acceptable value.

Fix: Give it a default: `q: str | None = None`.

**4. A trailing slash produces a redirect that some clients do not follow**

Cause: The route is `/items` and the client calls `/items/`, so Starlette answers 307.

Fix: Call the declared form exactly, and keep one convention across the API.

== practice
Write `GET /books` with `page` (at least 1), `size` (1 to 100), an optional `q` of minimum length 2 and repeatable `genre`. Call it with each limit violated. It is done when every bad request returns 422 naming the right `loc`, a request with no parameters returns page 1, and `/docs` shows the bounds without you writing any documentation.

== real
Public APIs cap page sizes so that one caller cannot ask for the whole table, and they reuse parameter definitions through a shared `Annotated` alias such as `PageSize = Annotated[int, Query(ge=1, le=100)]`. Identifiers in paths are often UUIDs, declared as `uuid.UUID` so malformed ones never reach the database. Some teams replace the default 422 body with their organisation's error format by registering a handler for `RequestValidationError`.

== quiz
? Which declaration makes `q` an optional query parameter?
+ `q: str | None = None`
- `q: str | None`
- `q: Optional[str]` with no default
- `q: str`
= A default value is what makes a parameter optional.

? Two routes are `/reports/{name}` then `/reports/latest`. What does `GET /reports/latest` run?
+ The `{name}` route with `name="latest"`
- The `latest` route because exact paths win
- Both, in order
- Neither, FastAPI reports a conflict
= The first matching route in declaration order is used.

? When does FastAPI decide that a parameter comes from the query string?
+ When the decorator processes the signature at import time
- On each request, based on what the client sent
- Only when `/docs` is opened
- When the function body reads it
= The classification is fixed by names and annotations.

? A client sends two invalid parameters. What comes back?
+ One 422 response listing both errors
- A 400 for the first error only
- The function runs with `None` values
- A 500 with a traceback
= Validation collects all failures before calling the endpoint.

? Why can `tags: list[str] = []` without `Query()` surprise you?
+ FastAPI reads a list from the request body instead
- Lists are converted to a comma string
- The default list is shared across requests and fills up in FastAPI
- It is rejected at startup
= Non-scalar types default to the body.

@@ 2 Pydantic models
== why
Request bodies are nested structures from an untrusted source. Checking them by hand produces long chains of `if "name" not in data`, which miss cases and report one problem at a time. A **Pydantic model** states the shape once: field names, types and limits. Valid input becomes a Python object with real attributes; invalid input produces a structured list of what is wrong and where.

In FastAPI the same class serves a second purpose on the way out. A response model decides which fields leave the server, which is how a password hash stays private even when the database object has one.

== inside
Defining a `BaseModel` subclass compiles a validation schema that runs in `pydantic-core`, written in Rust. Instantiating the class walks the input against that schema.

By default Pydantic is **lax**: the string `"3"` is accepted for an `int`, while `"3.5"` is not. Extra keys are ignored. Both can be changed with `model_config = ConfigDict(strict=True, extra="forbid")`.

A `field_validator` runs for one field, after type conversion unless declared `mode="before"`. A `model_validator(mode="after")` receives the finished object and checks relations between fields. Raising `ValueError` inside either turns into a validation error.

`model_dump()` produces a dictionary. `model_dump(exclude_unset=True)` keeps only fields the client actually sent, which is what a partial update needs: it distinguishes "not mentioned" from "set to null".

On a response, FastAPI validates your return value against the response model and then serialises only its fields. A return annotation or `response_model=` supplies the model.

| Need | Feature |
|---|---|
| Numeric or length bounds | `Field(ge=1, max_length=50)` |
| Reject unknown keys | `ConfigDict(extra="forbid")` |
| Read attributes from ORM objects | `ConfigDict(from_attributes=True)` |
| Partial update | `model_dump(exclude_unset=True)` |
| Hide internal fields | a separate output model |

> **Warning:** Use separate models for input and output. One class for both eventually lets a client set `id` or `is_admin`.

== diagram
type: layers
title: Models at both edges of an endpoint
- Raw JSON: bytes from the client, trusted for nothing.
- Input model: converts types and rejects bad values with locations.
- Endpoint logic: works with attributes and no defensive checks.
- Output model: selects and validates what may leave.
- JSON response: contains only declared fields.

== examples
### Validators and error locations
A nested list shows how `loc` points at the exact element.

```python
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

class Line(BaseModel):
    sku: str
    qty: int = Field(ge=1)

class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[Line]
    total_limit: int = 10

    @model_validator(mode="after")
    def within_limit(self):
        if sum(line.qty for line in self.lines) > self.total_limit:
            raise ValueError("too many items")
        return self

def check(data):
    try:
        print(Order(**data).model_dump())
    except ValidationError as exc:
        for e in exc.errors():
            print(e["loc"], e["msg"])

check({"lines": [{"sku": "A", "qty": "2"}]})
check({"lines": [{"sku": "A", "qty": 2}, {"sku": "B", "qty": 0}], "coupon": "x"})
check({"lines": [{"sku": "A", "qty": 11}]})
```

```output
{'lines': [{'sku': 'A', 'qty': 2}], 'total_limit': 10}
('lines', 1, 'qty') Input should be greater than or equal to 1
('coupon',) Extra inputs are not permitted
() Value error, too many items
```

### Filtering output and patching
The stored record holds a hash; the response never shows it.

```python
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

app = FastAPI()
db = {1: {"name": "Ana", "city": "Oslo", "password_hash": "s3cr3t"}}

class UserOut(BaseModel):
    name: str
    city: str | None

class UserPatch(BaseModel):
    name: str | None = None
    city: str | None = None

@app.patch("/users/{user_id}", response_model=UserOut)
def patch(user_id: int, body: UserPatch):
    db[user_id].update(body.model_dump(exclude_unset=True))
    return db[user_id]

client = TestClient(app)
print(client.patch("/users/1", json={"name": "Anne"}).json())
print(client.patch("/users/1", json={"city": None}).json())
```

```output
{'name': 'Anne', 'city': 'Oslo'}
{'name': 'Anne', 'city': None}
```

== fail
**1. fastapi.exceptions.FastAPIError: Invalid args for response field!**

Cause: The return annotation or `response_model` is not something Pydantic can build a schema for, often an ORM class.

Fix: Annotate with a Pydantic model, or pass `response_model=None` when returning a raw `Response`.

**2. fastapi.exceptions.ResponseValidationError on an endpoint that looks correct**

Cause: The returned data lacks a required field or has the wrong type. This is a server bug, so the client gets 500.

Fix: Read the `loc` in the log and make the query or the model match. Set `from_attributes=True` when returning objects.

**3. A PATCH request blanks fields the client did not send**

Cause: `model_dump()` includes every field with its default of `None`.

Fix: Use `model_dump(exclude_unset=True)`.

**4. pydantic.errors.PydanticUserError: `regex` is removed. use `pattern` instead**

Cause: Code written for Pydantic 1 passes `Field(regex=...)`.

Fix: Rename to `pattern=`, and update other version 1 names such as `.dict()` to `.model_dump()`.

== practice
Model a booking with `start`, `end` as dates, a guest count and a list of guest names. Require `end` after `start` and as many names as guests. Forbid unknown keys. You have it right when each broken rule returns a distinct error message and location, and the response omits an internal `notes` field that the stored record contains.

== real
Services usually keep a small family per resource: `Create`, `Update`, `Read` and sometimes an internal form, sharing a base class for common fields. Models also describe messages taken from queues and replies from other services, so bad data is stopped at every edge and not only at HTTP. Settings are loaded the same way with the `pydantic-settings` package, which makes a missing environment variable fail at startup instead of at first use.

== quiz
? What does lax mode do with `{"qty": "4"}` for an `int` field?
+ Converts it to the integer 4
- Rejects it as a string
- Stores the string unchanged
- Converts it to 0
= Unambiguous numeric strings are coerced unless strict mode is on.

? Why use `exclude_unset=True` for partial updates?
+ It separates omitted fields from ones explicitly sent as null
- It removes invalid fields
- It hides password fields
- It makes validation strict
= Only keys present in the request are applied.

? Where should a rule comparing two fields go?
+ A `model_validator` in after mode
- A `field_validator` on the first field
- A path parameter constraint
- The `Field` default
= After mode sees the whole validated object.

? A response model lacks `password_hash` but the returned dict has it. What does the client receive?
+ A response without that key
- A 500 error
- The hash, because dicts bypass the model
- A 422 error
= Serialisation includes only declared fields.

? Returned data fails the response model. Which status does the client see?
+ 500, because the server produced bad data
- 422, as for bad requests
- 200 with nulls
- 404
= Response validation failures are server errors.

@@ 3 Dependency injection
== why
Many endpoints need the same things before their real work starts: a database session, the current user, paging settings, a check that the caller owns the object. Copying that setup into every function invites one of them to forget it.

FastAPI's **dependency injection** lets an endpoint declare what it needs, `user = Depends(current_user)`, and the framework builds it. Dependencies can depend on other dependencies, clean up after themselves and be swapped out in tests. It is the main way FastAPI applications are structured.

== inside
A dependency is any callable. FastAPI reads its signature with the same rules as an endpoint, so it may take query parameters, headers, the request body or further `Depends`. At import time this forms a tree.

Per request, FastAPI resolves the tree from the leaves upward. Each dependency result is **cached for that request**: if two branches need `get_db`, it runs once and both receive the same object. `Depends(f, use_cache=False)` disables that.

A dependency written with `yield` is a context manager. Code before `yield` is setup, the yielded value is injected, and code after runs during teardown, in reverse order of setup. Put the teardown in `finally` so it also happens when the endpoint raises. An exception from the endpoint is re-raised at the `yield`, so you may catch it to roll back, but you must re-raise unless you replace it with an `HTTPException`.

Dependencies that only check something can be listed on the decorator or router as `dependencies=[Depends(...)]`, where their return value is discarded.

`app.dependency_overrides[original] = replacement` changes what is injected, keyed by the original function object.

| Form | Scope |
|---|---|
| parameter `x = Depends(f)` | one endpoint, value used |
| `dependencies=[...]` on a route | one endpoint, side effect only |
| `APIRouter(dependencies=[...])` | every route in the router |
| `FastAPI(dependencies=[...])` | every route |

> **Note:** A plain `def` dependency runs in a worker thread and an `async def` one runs on the event loop, the same rule that applies to endpoints.

== diagram
type: flow
title: Resolving a dependency tree for one request
- Leaves: settings and headers are read first.
- Resource: a database session is opened and yields.
- Derived value: the current user is looked up with that session.
- Endpoint: receives the finished objects as arguments.
- Teardown: code after each yield runs in reverse order.

== examples
### Order, caching and teardown
Two dependencies share one session, which closes after the endpoint.

```python
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

app = FastAPI()
log = []

def get_session():
    log.append("open")
    try:
        yield {"orders": 3}
    finally:
        log.append("close")

def order_count(session=Depends(get_session)):
    log.append("count")
    return session["orders"]

def audit(session=Depends(get_session)):
    log.append("audit")

@app.get("/orders", dependencies=[Depends(audit)])
def orders(total: int = Depends(order_count)):
    log.append("endpoint")
    return {"total": total}

print(TestClient(app).get("/orders").json())
print(log)
```

```output
{'total': 3}
['open', 'audit', 'count', 'endpoint', 'close']
```

### Guarding a router and overriding in tests
The key check protects every route added to the router.

```python
from typing import Annotated
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

def require_key(x_api_key: Annotated[str | None, Header()] = None):
    if x_api_key != "k-1":
        raise HTTPException(status_code=401, detail="bad key")

router = APIRouter(prefix="/admin", dependencies=[Depends(require_key)])

@router.get("/stats")
def stats():
    return {"users": 2}

app = FastAPI()
app.include_router(router)
client = TestClient(app)

print(client.get("/admin/stats").status_code)
print(client.get("/admin/stats", headers={"X-API-Key": "k-1"}).json())
app.dependency_overrides[require_key] = lambda: None
print(client.get("/admin/stats").status_code)
app.dependency_overrides.clear()
print(client.get("/admin/stats").json())
```

```output
401
{'users': 2}
200
{'detail': 'bad key'}
```

== fail
**1. A dependency override has no effect in a test**

Cause: The key is not the same function object the route uses, for example a wrapper or a factory call that returns a new function each time.

Fix: Override the exact object passed to `Depends`, and store factory results in a module variable so they can be referenced.

**2. 422 with loc ["query", "session"]**

Cause: A parameter meant to be injected lacks `Depends`, so FastAPI treats it as a query parameter.

Fix: Write `session: Annotated[Session, Depends(get_session)]`.

**3. Connections are exhausted after a run of errors**

Cause: Cleanup after `yield` is not inside `finally`, so it is skipped when the endpoint raises.

Fix: Wrap the `yield` in `try`/`finally` or use a `with` block.

**4. Errors disappear and the client gets a generic 500 with nothing useful logged**

Cause: A `yield` dependency catches `Exception` and does not re-raise it.

Fix: Roll back and then `raise`.

== practice
Create `get_settings`, `get_repo(settings)` and `current_user(repo, header)` dependencies, and use them in two endpoints. Record calls in a list. The task succeeds when `get_settings` appears once per request even though several dependencies need it, the repository closes after a 404, and a test replaces the current user without sending any header.

== real
Teams define aliases such as `SessionDep = Annotated[Session, Depends(get_session)]` and use them everywhere. Authorization is expressed as dependency factories, `require_role("admin")`, attached at router level so new routes inherit protection. Expensive shared objects like HTTP clients and connection pools are not created in per-request dependencies; they are built once in the application's `lifespan` function, stored on `app.state` and merely handed out by a dependency.

== quiz
? Two dependencies of one endpoint both require `get_db`. How often does it run per request?
+ Once, and both get the same object
- Twice
- Once per application lifetime
- Only for the first dependency listed, the other gets None
= Results are cached within a request.

? Where should connection cleanup go in a `yield` dependency?
+ In a `finally` block after the `yield`
- Before the `yield`
- In the endpoint's return statement
- In a second dependency
= It must run whether the endpoint succeeds or fails.

? What happens to the return value of a dependency listed in `dependencies=[...]`?
+ It is discarded
- It is passed as the first endpoint argument
- It is added to the response body
- It is stored in the URL
= That form is for checks and side effects.

? Which belongs in `lifespan` rather than a per-request dependency?
+ Creating a connection pool
- Reading the caller's token
- Parsing a page number
- Checking ownership of one record
= Pools are expensive and shared by all requests.

? How is a dependency replaced for testing?
+ By mapping the original callable in `app.dependency_overrides`
- By editing the decorator at runtime
- By setting an HTTP header
- By reloading the module
= The override table is consulted during resolution.

@@ 4 Async endpoints
== why
A web request spends most of its time waiting: for a database, another service, a file. A process that handles one request at a time sits idle during that wait. **Async** code lets one thread start a wait, work on other requests, and come back when the answer arrives.

FastAPI supports both `async def` and plain `def` endpoints. Choosing wrongly is the most damaging mistake in a FastAPI codebase, because one blocking call inside an async endpoint stalls every request the process is serving, including health checks.

== inside
An **event loop** is a single thread running many coroutines. A coroutine runs until it reaches an `await` on something not yet ready, then hands control back. Nothing preempts it. If it calls `time.sleep` or a synchronous database driver, there is no `await`, and the loop is frozen until that call returns.

FastAPI treats the two function styles differently. An `async def` endpoint runs directly on the loop. A `def` endpoint is run in a **threadpool**, so blocking there delays only that thread. The pool has a limit, 40 threads by default in the underlying AnyIO library, so slow synchronous endpoints eventually queue.

To run several waits at once, use `asyncio.gather` or a task group. Awaiting one after another is sequential even though the code is async.

| Work inside the endpoint | Declare as |
|---|---|
| async driver or `httpx.AsyncClient` | `async def` |
| synchronous library that blocks | `def` |
| quick pure computation | either |
| long CPU computation | neither, use a process or job queue |

> **Warning:** `async` adds concurrency for waiting, not extra computing power. A heavy loop blocks the event loop whether or not the function is declared async.

== diagram
type: flow
title: One thread serving two waiting requests
- Request A: starts a query and reaches await.
- Loop: parks A and picks up other ready work.
- Request B: runs until its own await.
- Reply for A: the socket becomes readable and A resumes.
- Response: each request finishes as its data arrives.

== examples
### Sequential awaits against gathered ones
The log shows that gathered coroutines both start before either finishes.

```python
import asyncio

async def fetch(name, delay, log):
    log.append(f"start {name}")
    await asyncio.sleep(delay)
    log.append(f"end {name}")
    return name

async def main():
    log = []
    await fetch("user", 0.02, log)
    await fetch("orders", 0.01, log)
    print(log)

    log = []
    results = await asyncio.gather(fetch("user", 0.02, log), fetch("orders", 0.01, log))
    print(log)
    print(results)

asyncio.run(main())
```

```output
['start user', 'end user', 'start orders', 'end orders']
['start user', 'start orders', 'end orders', 'end user']
['user', 'orders']
```

### Where each style runs
Asking for the running loop reveals whether the code is on it.

```python
import asyncio
import threading
from fastapi import FastAPI
from fastapi.testclient import TestClient

app = FastAPI()

def on_loop():
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False

@app.get("/a")
async def a():
    return {"on_event_loop": on_loop(), "thread": threading.get_ident()}

@app.get("/s")
def s():
    return {"on_event_loop": on_loop(), "thread": threading.get_ident()}

with TestClient(app) as client:
    first, second = client.get("/a").json(), client.get("/s").json()
    print("async def:", first["on_event_loop"])
    print("def:", second["on_event_loop"])
    print("same thread:", first["thread"] == second["thread"])
```

```output
async def: True
def: False
same thread: False
```

== fail
**1. RuntimeWarning: coroutine 'fetch_user' was never awaited**

Cause: A coroutine function was called without `await`, producing a coroutine object that never runs.

Fix: Add `await`, or pass it to `asyncio.gather` or a task group.

**2. RuntimeError: asyncio.run() cannot be called from a running event loop**

Cause: Code inside an async endpoint tries to start a second loop to call async code.

Fix: Await the coroutine directly.

**3. All requests freeze while one is slow**

Cause: A blocking call such as `requests.get` or `time.sleep` sits inside an `async def` endpoint.

Fix: Use an async equivalent, declare the endpoint with `def`, or wrap the call in `await asyncio.to_thread(...)`.

**4. A background task made with asyncio.create_task sometimes never finishes**

Cause: No reference to the task was kept, so it can be garbage collected, or the process exited.

Fix: Keep a reference until it completes, and for work that must survive restarts use a queue.

== practice
Write two endpoints that each wait 1 second, one with `async def` and `time.sleep`, one with `asyncio.sleep`. Run them under Uvicorn and send ten concurrent requests to each with `httpx.AsyncClient`. You have shown the point when the first batch takes about ten seconds and the second about one, and you can explain what the loop was doing in each.

== real
Production services give every outbound call a timeout, because an await without one can hold a request for ever. Shared clients are created once at startup so connections are reused. Concurrency against a fragile dependency is bounded with `asyncio.Semaphore` to avoid overwhelming it with hundreds of parallel calls. Teams detect accidental blocking by watching event loop lag or running with asyncio debug mode, which logs callbacks that take too long.

== quiz
? What happens when `time.sleep(5)` runs inside an `async def` endpoint?
+ The event loop stops serving every request for five seconds
- Only that request waits
- FastAPI moves it to a thread automatically
- It raises an error
= Nothing yields control back to the loop.

? How does FastAPI run a plain `def` endpoint?
+ In a worker thread from a pool
- Directly on the event loop
- In a new process
- After all async endpoints finish
= That keeps blocking code away from the loop.

? Which starts two awaits concurrently?
+ `await asyncio.gather(a(), b())`
- `await a()` followed by `await b()`
- `a(); b()`
- `await [a(), b()]`
= Gather schedules both before waiting.

? When does async not help?
+ When the time is spent computing rather than waiting
- When calling a remote API
- When many clients connect
- When a query is slow
= A single loop thread cannot compute two things at once.

? Why give outbound calls a timeout?
+ So a silent dependency cannot hold requests indefinitely
- Because await requires one syntactically
- To force synchronous execution
- To avoid using the loop
= Waiting requests accumulate and consume resources.

@@ 5 Authentication and OAuth2
== why
HTTP requests are independent, so each one must prove who sent it. An API usually does this with a **token**: the client logs in once, receives a signed string, and sends it in `Authorization: Bearer <token>` afterwards.

OAuth2 is the standard vocabulary for issuing such tokens. FastAPI provides helpers for its flows and documents them in the interactive docs. The helpers only extract credentials from the request. Verifying them, storing passwords safely and deciding what a user may do remain your code.

== inside
`OAuth2PasswordBearer(tokenUrl="token")` is a dependency. It reads the `Authorization` header, checks the `Bearer` scheme and returns the token string. With no header it raises 401 with a `WWW-Authenticate: Bearer` header. It does not decode or check anything.

`OAuth2PasswordRequestForm` reads `username`, `password` and `scope` from **form data**, not JSON, as the specification requires, which needs the `python-multipart` package.

A JSON Web Token is three base64url parts: header, payload, signature. The server signs the first two with a key. Anyone can read the payload; only the key holder can produce a matching signature. Verification must pin the algorithm list and check expiry, issuer and audience.

The password grant shown in tutorials suits a first-party client at most. For third-party login or single sign-on, use the authorization code flow with PKCE against an identity provider and have your API verify the provider's tokens.

| Status | Meaning |
|---|---|
| 401 | no valid credentials were presented |
| 403 | identity is known but not permitted |
| 400 | the login request itself was wrong, per OAuth2 errors |

> **Warning:** Store passwords with a slow, salted algorithm such as Argon2 or bcrypt through a maintained library. A plain SHA-256 of a password is quick to guess offline.

== diagram
type: flow
title: Password login and a protected call
- Login: the client posts a form to the token endpoint.
- Verify: the server checks the password hash.
- Issue: a short-lived signed token is returned.
- Present: the client sends it as a bearer header.
- Check: signature and claims are verified on every request.
- Authorize: the endpoint checks roles or ownership.

== examples
### Token verification and its rejections
The key is long enough for HS256 and the expiry is set far in the past or future to stay deterministic.

```python
import jwt

KEY = "lesson-signing-key-0123456789abcdef"

def verify(token):
    try:
        claims = jwt.decode(token, KEY, algorithms=["HS256"], audience="orders",
                            options={"require": ["exp", "sub"]})
        return claims["sub"]
    except jwt.PyJWTError as exc:
        return type(exc).__name__

def make(key=KEY, **claims):
    return jwt.encode({"sub": "ana", "aud": "orders", "exp": 4102444800, **claims}, key, algorithm="HS256")

print(verify(make()))
print(verify(make(exp=946684800)))
print(verify(make(aud="billing")))
print(verify(make(key="another-key-0123456789abcdef-xyz")))
print(verify(jwt.encode({"sub": "root"}, None, algorithm="none")))
```

```output
ana
ExpiredSignatureError
InvalidAudienceError
InvalidSignatureError
InvalidAlgorithmError
```

### A protected route with a role check
The token step is done with a dictionary so the focus stays on the 401 and 403 split.

```python
from typing import Annotated
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import OAuth2PasswordBearer
from fastapi.testclient import TestClient

app = FastAPI()
scheme = OAuth2PasswordBearer(tokenUrl="token")
SESSIONS = {"t-ana": {"name": "ana", "role": "admin"}, "t-ben": {"name": "ben", "role": "viewer"}}

def current_user(token: Annotated[str, Depends(scheme)]):
    if token not in SESSIONS:
        raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
    return SESSIONS[token]

def admin(user: Annotated[dict, Depends(current_user)]):
    if user["role"] != "admin":
        raise HTTPException(403, "admin only")
    return user

@app.delete("/reports/{rid}")
def delete(rid: int, user: Annotated[dict, Depends(admin)]):
    return {"deleted": rid, "by": user["name"]}

client = TestClient(app)
for header in ({}, {"Authorization": "Bearer nope"},
               {"Authorization": "Bearer t-ben"}, {"Authorization": "Bearer t-ana"}):
    r = client.delete("/reports/5", headers=header)
    print(r.status_code, r.json())
```

```output
401 {'detail': 'Not authenticated'}
401 {'detail': 'invalid token'}
403 {'detail': 'admin only'}
200 {'deleted': 5, 'by': 'ana'}
```

== fail
**1. Form data requires "python-multipart" to be installed.**

Cause: An endpoint uses `OAuth2PasswordRequestForm` or `Form` and the parser package is missing.

Fix: `pip install python-multipart`.

**2. The token endpoint answers 422 with loc ["body", "username"]**

Cause: The client sent JSON to an endpoint that expects form encoding.

Fix: Send `application/x-www-form-urlencoded`, for example `data=` rather than `json=` in httpx.

**3. jwt.exceptions.ExpiredSignatureError: Signature has expired**

Cause: The token's `exp` has passed, or the clocks of issuer and verifier differ noticeably.

Fix: Return 401 so the client refreshes, synchronise clocks and allow a small `leeway`.

**4. Any user can read any other user's record**

Cause: The endpoint checks that a token is valid but never compares the record's owner with the caller.

Fix: Filter the query by the current user's id, and return 404 for records that are not theirs.

== practice
Build `/token`, `/me` and `/notes/{id}` with hashed passwords and signed tokens lasting fifteen minutes. Write requests for a missing token, an altered payload, an expired token and another user's note. Done means these return 401, 401, 401 and 404 respectively, and `/docs` shows an Authorize button that works.

== real
Most organisations do not issue tokens from each API. An identity provider signs them with a private key, and services verify with the public keys published at a JWKS address, so a compromised service cannot mint tokens. Access tokens live minutes; refresh tokens are stored server side and rotated. Login endpoints are rate limited, failures are logged without the submitted password, and browser applications prefer `HttpOnly` cookies with CSRF protection over keeping tokens where script can read them.

== quiz
? What does `OAuth2PasswordBearer` verify?
+ Only that a bearer token is present in the header
- The token signature and expiry
- The user's password
- The user's role
= Validation of the token is left to your dependency.

? Who can read the payload of a signed JWT?
+ Anyone holding the token
- Only the holder of the signing key
- Only the issuer's database
- Nobody after it is signed
= Signing gives integrity, not secrecy.

? A known viewer calls an admin route. Which status is right?
+ 403
- 401
- 404 always
- 200 with an empty body
= Identity is established; permission is missing.

? Why pass `algorithms=["HS256"]` when decoding?
+ So the token header cannot choose how it is verified
- To compress the token
- To set the expiry
- Because the key is stored in the list
= Trusting the header's algorithm has led to forgeries.

? Why should access tokens be short lived?
+ A stolen one stops working soon even without a revocation list
- Long tokens cannot be signed
- Browsers delete long tokens
- It removes the need for HTTPS
= Expiry bounds the damage of a leak.

@@ 6 Database integration
== why
FastAPI has no database layer of its own, which is deliberate: you pick the library. The common choice is **SQLAlchemy**, with Pydantic models at the API edge and ORM classes for storage.

Integration questions are mostly about lifetimes. How long does a connection live? When is a transaction committed? What happens to an object after its session closes? Getting these wrong produces errors that appear only under load.

== inside
The **engine** owns a connection pool and is created once per process. A **session** is a short-lived workspace: it borrows a connection when it first needs one, tracks the objects you load or add, and writes changes on **flush**. `commit()` flushes and ends the transaction; `rollback()` discards it. Closing the session returns the connection to the pool.

One session per request, provided by a `yield` dependency, is the usual rule. A session is not safe to share between threads or concurrent tasks.

The session keeps an **identity map**: within it, one row is one Python object. After `commit`, loaded attributes are expired by default, so the next access reloads them, which fails once the session is closed.

Relationships load lazily by default, issuing a query at first access. `selectinload` fetches them up front in one extra query. With the async API, lazy loading on attribute access is not possible and raises, so eager loading is required.

| Call | What it does |
|---|---|
| `add(obj)` | marks for insertion, no SQL yet |
| `flush()` | sends pending SQL, transaction stays open |
| `commit()` | flushes and makes it permanent |
| `rollback()` | discards the transaction |
| `refresh(obj)` | reloads the row |

> **Note:** Use an `async def` endpoint only with an async engine and `AsyncSession`. With the ordinary synchronous session, write `def` endpoints.

== diagram
type: layers
title: Lifetimes from process to row
- Engine: one per process, holds the pool.
- Connection: borrowed for the duration of a transaction.
- Session: one per request, tracks objects.
- Transaction: commits or rolls back as a unit.
- Objects: mirror rows while their session is open.

== examples
### Flush, commit and rollback
Watching the row count makes the three states visible.

```python
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

class Base(DeclarativeBase):
    pass

class Note(Base):
    __tablename__ = "note"
    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]

engine = create_engine("sqlite://")
Base.metadata.create_all(engine)

def count(session):
    return session.scalar(select(func.count()).select_from(Note))

with Session(engine) as s:
    note = Note(text="draft")
    s.add(note)
    print("after add, id:", note.id)
    s.flush()
    print("after flush, id:", note.id, "rows:", count(s))
    s.rollback()
    print("after rollback, rows:", count(s))
    s.add(Note(text="final"))
    s.commit()

with Session(engine) as s:
    print(s.scalars(select(Note.text)).all())
```

```output
after add, id: None
after flush, id: 1 rows: 1
after rollback, rows: 0
['final']
```

### One session per request
`StaticPool` keeps the single in-memory database alive across the threads used by the test client.

```python
from typing import Annotated
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)

def get_session():
    with Session(engine) as session:
        yield session

class UserIn(BaseModel):
    email: str

class UserOut(UserIn):
    model_config = ConfigDict(from_attributes=True)
    id: int

app = FastAPI()

@app.post("/users", status_code=201, response_model=UserOut)
def create(body: UserIn, session: Annotated[Session, Depends(get_session)]):
    user = User(email=body.email)
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "email taken")
    return user

client = TestClient(app)
for _ in range(2):
    r = client.post("/users", json={"email": "a@x.io"})
    print(r.status_code, r.json())
```

```output
201 {'email': 'a@x.io', 'id': 1}
409 {'detail': 'email taken'}
```

== fail
**1. sqlalchemy.orm.exc.DetachedInstanceError: Instance <User> is not bound to a Session; attribute refresh operation cannot proceed**

Cause: An attribute that was expired or never loaded is read after the session closed.

Fix: Read or serialise while the session is open, call `refresh` after commit, or create the session with `expire_on_commit=False` when that suits.

**2. sqlite3.ProgrammingError: SQLite objects created in a thread can only be used in that same thread.**

Cause: A synchronous dependency and endpoint ran on different pool threads with SQLite's default check.

Fix: Pass `connect_args={"check_same_thread": False}` and still use one session per request.

**3. sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00**

Cause: Sessions are not being closed, or requests hold connections during slow outbound calls.

Fix: Close through a context manager, finish the transaction before calling other services, then size the pool.

**4. sqlalchemy.exc.PendingRollbackError: This Session's transaction has been rolled back due to a previous exception during flush.**

Cause: A failed flush was caught and the same session used again without `rollback()`.

Fix: Call `session.rollback()` in the `except` block.

== practice
Add `Author` and `Book` with a relationship and an endpoint listing authors with their titles. Turn on `echo=True` and count the statements. You are finished when the lazy version shows one query per author, `selectinload` reduces it to two, and creating a book for a missing author returns a clear 4xx instead of a traceback.

== real
Schema changes are managed with Alembic, whose autogenerated scripts are reviewed by hand since they can miss renames. Pool size is chosen from the database's connection limit divided across all processes, and `pool_pre_ping=True` avoids using connections the server has dropped. Uniqueness is enforced by constraints and handled as `IntegrityError`, because checking first with a `SELECT` leaves a race between two requests.

== quiz
? What has happened after `flush()` but before `commit()`?
+ SQL has been sent inside an open transaction that can still be undone
- The data is permanent
- Nothing has been sent
- The session is closed
= Flush synchronises, commit finalises.

? Why not share one global session across requests?
+ It is not safe for concurrent use and mixes transactions
- SQLAlchemy permits only one object per process
- It disables the pool permanently
- Pydantic cannot read from it
= Each request needs its own unit of work.

? Why handle `IntegrityError` rather than only checking for an existing email first?
+ Two concurrent requests can both pass the check
- SELECT statements cannot filter strings
- The check is slower than the insert always
- Constraints only work in production
= Only the database constraint is atomic.

? Accessing `user.orders` in a loop over 50 users issues how many queries with default lazy loading, counting the first?
+ 51
- 1
- 2
- 50
= One for the users and one per relationship access.

? Which endpoint style suits a synchronous `Session`?
+ `def`, so blocking calls run in the threadpool
- `async def`, for speed
- Either, with no difference
- A generator endpoint
= Blocking database calls must stay off the event loop.

@@ 7 Testing with pytest
== why
An API has a wide surface: each route has a success path, validation failures, permission failures and missing-record cases. Checking them by hand after every change is slow and gets skipped.

FastAPI applications are easy to test because the app is an ordinary Python object. A test client calls it in process, with no server or port, and dependency overrides replace the database or identity provider. **pytest** supplies the runner and fixtures that keep that setup short.

== inside
`TestClient` is built on HTTPX and speaks ASGI to the application directly. It runs the async application from synchronous test code. Used as `with TestClient(app) as client:`, it also runs the `lifespan` startup and shutdown; without the `with` block, those never execute, and state they create is missing.

pytest collects files named `test_*.py` and functions named `test_*`. A **fixture** is a function whose return or yielded value is injected into any test that names it as a parameter. Fixtures have a scope: `function` (default, fresh each test), `module` or `session`. Code after `yield` is cleanup.

Override cleanup matters because `dependency_overrides` lives on the app object, which all tests in the process share.

A typical file, shown without output since pytest is not available in this course's checker, is:

```python
import pytest
from fastapi.testclient import TestClient
from myapp import app, get_repo

@pytest.fixture
def client():
    app.dependency_overrides[get_repo] = lambda: {1: "Dune"}
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

@pytest.mark.parametrize("book_id,status", [(1, 200), (2, 404), ("x", 422)])
def test_read_book(client, book_id, status):
    assert client.get(f"/books/{book_id}").status_code == status
```

| Tool | Use |
|---|---|
| fixture | shared setup and teardown |
| `parametrize` | one test over many inputs |
| `dependency_overrides` | swap database, user or client |
| `pytest -k name` | run a subset |
| `conftest.py` | fixtures shared by a directory |

> **Note:** By default the test client re-raises server exceptions in the test. Pass `raise_server_exceptions=False` when you want to assert on the 500 response itself.

== diagram
type: flow
title: What happens for one API test
- Fixture setup: installs overrides and starts the app's lifespan.
- Request: the client calls the app in process.
- Application: routing, validation and endpoint run as usual.
- Assertion: status and body are compared with expectations.
- Teardown: overrides are cleared and resources closed.

== examples
### The mechanism a parametrised test automates
A table of cases run by hand shows what pytest does with far better reporting. The last expectation is wrong on purpose, to show a failing case.

```python
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

app = FastAPI()

def get_repo():
    raise RuntimeError("real database not available in tests")

@app.get("/books/{book_id}")
def read(book_id: int, repo: dict = Depends(get_repo)):
    if book_id not in repo:
        raise HTTPException(404, "no such book")
    return {"title": repo[book_id]}

app.dependency_overrides[get_repo] = lambda: {1: "Dune"}
client = TestClient(app)
for path, expected in [("/books/1", 200), ("/books/2", 404), ("/books/x", 422), ("/books/1", 201)]:
    got = client.get(path).status_code
    print("PASS" if got == expected else "FAIL", path, "expected", expected, "got", got)
```

```output
PASS /books/1 expected 200 got 200
PASS /books/2 expected 404 got 404
PASS /books/x expected 422 got 422
FAIL /books/1 expected 201 got 200
```

### Lifespan and the with block
State created at startup is absent when the client is not used as a context manager.

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

@asynccontextmanager
async def lifespan(app):
    print("startup")
    app.state.rates = {"NOK": 11}
    yield
    print("shutdown")

app = FastAPI(lifespan=lifespan)

@app.get("/ready")
def ready(request: Request):
    return {"ready": hasattr(request.app.state, "rates")}

print(TestClient(app).get("/ready").json())
with TestClient(app) as client:
    print(client.get("/ready").json())
```

```output
{'ready': False}
startup
{'ready': True}
shutdown
```

== fail
**1. fixture 'client' not found**

Cause: The fixture is defined in another test file rather than in a `conftest.py` that covers this one.

Fix: Move shared fixtures into `conftest.py`; do not import them by hand.

**2. async def functions are not natively supported.**

Cause: A test is declared `async def` with no async plugin installed.

Fix: Use the synchronous `TestClient`, or install a plugin such as pytest-asyncio or use AnyIO's marker with `httpx.AsyncClient` and `ASGITransport`.

**3. AttributeError: 'State' object has no attribute 'rates'**

Cause: Startup code did not run because the client was created outside a `with` block.

Fix: Yield the client from inside `with TestClient(app)`.

**4. Tests pass alone and fail together**

Cause: Overrides or database rows leak from one test into the next.

Fix: Clear overrides in fixture teardown and give each test its own transaction or database.

== practice
Test a todo API: create, read, validation error, missing id and a forbidden delete. Use a fixture that provides a fresh in-memory store and an override for the current user. The work is complete when `pytest -q` passes, running any single test with `-k` also passes, and removing the permission check makes exactly the forbidden test fail.

== real
Pipelines run the tests against a real database of the production engine, usually in a container, wrapping each test in a transaction that is rolled back. Outbound HTTP is faked with HTTPX's `MockTransport` so no test depends on a partner being up. A schema check compares the generated OpenAPI document with a committed copy to catch accidental breaking changes, and coverage reports are read for untested branches more than for a target percentage.

== quiz
? Why does a test client need no running server?
+ It calls the ASGI application directly in the same process
- pytest starts Uvicorn automatically
- FastAPI caches responses from development
- It reads the OpenAPI file instead
= Requests are turned into ASGI calls without sockets.

? What runs only when `TestClient` is used in a `with` block?
+ The lifespan startup and shutdown
- Validation
- Middleware
- Exception handlers
= Entering the context starts the application's lifespan.

? Where should a fixture shared by several test files live?
+ In `conftest.py`
- In `__init__.py` of the application
- In each test file, copied
- In `pytest.ini` as Python code
= pytest discovers it there without imports.

? Why clear `dependency_overrides` after a test?
+ The app object is shared and the replacement would affect later tests
- Overrides expire after one request anyway
- It deletes the database
- Otherwise the client cannot close
= Leftover state causes order-dependent results.

? What does a default test client do when an endpoint raises an unexpected error?
+ Re-raises it inside the test
- Returns 200
- Skips the test
- Returns an empty 422
= This surfaces the traceback; a flag changes it to a 500 response.

@@ 8 OpenAPI and clients
== why
An API is used by people who cannot read your code. **OpenAPI** is a machine-readable description of every path, parameter, body, response and security scheme. FastAPI generates it from your declarations and serves it at `/openapi.json`, with interactive pages at `/docs` and `/redoc`.

The document is more than documentation. Tools generate typed client libraries from it, gateways validate traffic with it and a pipeline can compare two versions to detect a breaking change. Its quality is therefore part of your API's quality.

== inside
The first request for the schema calls `app.openapi()`, which walks the registered routes, reads their parameters and models and builds a dictionary that is then cached on the app. Pydantic models appear under `components.schemas` and are referenced by `$ref`, so a type used in ten places is described once.

Each operation has an **operationId**. Client generators use it to name methods. FastAPI derives a long one from function name, path and method; you can pass `operation_id=` or supply `generate_unique_id_function` on the app.

FastAPI documents the success response and the 422. It cannot see a `raise HTTPException(404)` in your code, so you declare extra statuses with `responses={404: {"model": Error}}`.

`summary`, the docstring, `tags` and field descriptions become the human text. `include_in_schema=False` hides an internal route from the document, though not from callers.

| Declaration | Appears as |
|---|---|
| return type model | response schema for the success status |
| `status_code=201` | the documented success code |
| `responses={...}` | additional responses |
| `tags=["orders"]` | grouping, often one client class per tag |
| `deprecated=True` | struck-through operation |

> **Warning:** Hiding a route or disabling `/docs` does not protect it. Authentication does.

== diagram
type: flow
title: From type hints to a generated client
- Routes: decorators record paths, methods and models.
- Schema build: models become named components.
- Document: served as JSON at a fixed path.
- Generator: a tool reads operations and types.
- Client: callers get methods that match the server.

== examples
### Reading the generated document
Custom operation ids and a declared 404 show up exactly as written.

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

class Order(BaseModel):
    id: int
    note: str | None = None

class Problem(BaseModel):
    detail: str

app = FastAPI(title="Orders", version="2.1.0")

@app.get("/orders/{order_id}", operation_id="getOrder", tags=["orders"],
         responses={404: {"model": Problem}})
def get_order(order_id: int) -> Order:
    raise HTTPException(404, "missing")

doc = app.openapi()
op = doc["paths"]["/orders/{order_id}"]["get"]
print(doc["info"])
print(op["operationId"], op["tags"])
print(sorted(op["responses"]))
print(op["responses"]["200"]["content"]["application/json"]["schema"])
print(doc["components"]["schemas"]["Order"]["required"])
```

```output
{'title': 'Orders', 'version': '2.1.0'}
getOrder ['orders']
['200', '404', '422']
{'$ref': '#/components/schemas/Order'}
['id']
```

### A small compatibility check
Comparing two documents catches a removed path or a newly required request field.

```python
from fastapi import FastAPI
from pydantic import BaseModel

def build(version):
    app = FastAPI()
    if version == 1:
        class Item(BaseModel):
            name: str

        @app.get("/legacy")
        def legacy():
            return {}
    else:
        class Item(BaseModel):
            name: str
            sku: str

    @app.post("/items")
    def create(item: Item):
        return item

    return app.openapi()

old, new = build(1), build(2)
for path in sorted(set(old["paths"]) - set(new["paths"])):
    print("removed path:", path)
before = set(old["components"]["schemas"]["Item"]["required"])
after = set(new["components"]["schemas"]["Item"]["required"])
for name in sorted(after - before):
    print("new required field:", name)
```

```output
removed path: /legacy
new required field: sku
```

== fail
**1. UserWarning: Duplicate Operation ID**

Cause: Two routes resolve to the same operationId, commonly because one function is registered under two methods or a custom id is repeated.

Fix: Give each operation a unique `operation_id`, or use `add_api_route` separately per method.

**2. /docs shows a blank page in an isolated network**

Cause: The documentation page loads its JavaScript and CSS from a public CDN.

Fix: Serve those assets yourself and override the docs route, or use the JSON with a local viewer.

**3. Behind a path prefix, /docs cannot load openapi.json**

Cause: A proxy strips `/api` before forwarding and the app does not know the external prefix.

Fix: Set `root_path="/api"` or configure the server's `--root-path` to match the proxy.

**4. The generated client has methods such as read_item_items__item_id__get**

Cause: Default ids encode path and method.

Fix: Supply `generate_unique_id_function` built from tag and function name, then regenerate.

== practice
Give a three-route API explicit operation ids, tags, a 404 model and field examples. Export `app.openapi()` to a file, generate a client with a generator of your choice and call the API through it. You are done when method names read naturally, the client has a type for the error body and renaming a server field causes the client's type check to fail.

== real
Teams commit the exported document and review its diff in pull requests, so a contract change is visible even when the code change looks harmless. A tool in the pipeline fails the build on breaking changes, and client packages are generated and published from the same pipeline. Public APIs often disable the interactive pages in production or put them behind login while still publishing the schema to partners through a developer portal.

== quiz
? What does a client generator usually use to name a method?
+ The operationId
- The HTTP status code
- The Pydantic module path
- The server's port
= That is why readable unique ids matter.

? Why is a 404 raised in code absent from the schema by default?
+ FastAPI does not inspect function bodies for raised exceptions
- 404 is not allowed in OpenAPI
- Only 500 errors are listed
- The schema omits all errors, including 422
= Extra statuses are declared with `responses`.

? Which change breaks existing callers?
+ Making a new request field required
- Adding an optional response field
- Adding a new path
- Improving a description
= Old requests would now fail validation.

? What does `include_in_schema=False` do?
+ Omits the route from the document while leaving it callable
- Disables the route
- Requires authentication for it
- Removes it from logs
= It affects description only.

? When is the OpenAPI dictionary built?
+ On first demand, then cached on the app
- On every request to any route
- At package installation
- Only when tests run
= Later calls return the stored result.

@@ 9 Deployment with Uvicorn
== why
A FastAPI object cannot listen on a port by itself. It implements **ASGI**, an interface that a server drives. **Uvicorn** is the usual server: it accepts connections, parses HTTP and calls your application.

Running it well means deciding how many processes to start, what sits in front of it, how it learns the real client address and how it shuts down without dropping requests in flight.

== inside
An ASGI application is an async callable taking `scope` (a dictionary describing the connection), `receive` and `send`. For HTTP, the app reads body chunks with `receive` and replies with a `http.response.start` message followed by `http.response.body`. A separate `lifespan` scope carries startup and shutdown events.

Uvicorn runs one event loop per process. One process uses at most about one CPU core for Python code, so servers run several: `--workers 4`, or one process per container with more containers. Workers are separate processes with separate memory, so an in-memory counter or cache differs between them, and each builds its own connection pool.

`--reload` watches files for development and cannot be combined with multiple workers. Behind a proxy, `--proxy-headers` with `--forwarded-allow-ips` tells Uvicorn which senders' `X-Forwarded-For` and `X-Forwarded-Proto` to believe.

Commands, not run here as Uvicorn is not part of the checker:

```bash
uvicorn app.main:app --reload
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers
```

| Option | Purpose |
|---|---|
| `--host 0.0.0.0` | accept connections from outside the container |
| `--workers` | number of processes |
| `--root-path` | external prefix added by a proxy |
| `--timeout-graceful-shutdown` | limit for finishing in-flight requests |

> **Note:** The default host is 127.0.0.1. Inside a container that makes the service unreachable from outside it.

== diagram
type: layers
title: Layers between the network and your code
- Load balancer: TLS and distribution across instances.
- Uvicorn process: sockets, HTTP parsing and the event loop.
- ASGI interface: scope, receive and send messages.
- Middleware: logging, CORS and error handling.
- Your endpoints: routing and business logic.

== examples
### Speaking ASGI without a server
This plays Uvicorn's role for one request.

```python
import asyncio

async def app(scope, receive, send):
    message = await receive()
    name = message["body"].decode() or "nobody"
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": f"{scope['method']} {scope['path']} {name}".encode()})

async def main():
    async def receive():
        return {"type": "http.request", "body": b"ana", "more_body": False}

    async def send(message):
        print(message["type"], message.get("status", message.get("body")))

    await app({"type": "http", "method": "POST", "path": "/hello"}, receive, send)

asyncio.run(main())
```

```output
http.response.start 200
http.response.body b'POST /hello ana'
```

### Startup, readiness and shutdown
The lifespan function is where a server's start and stop signals reach your code.

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

state = {"ready": False}

@asynccontextmanager
async def lifespan(app):
    state["ready"] = True
    print("pool opened")
    try:
        yield
    finally:
        state["ready"] = False
        print("pool closed")

app = FastAPI(lifespan=lifespan)

@app.get("/live")
def live():
    return {"status": "alive"}

@app.get("/ready")
def ready(response: Response):
    if not state["ready"]:
        response.status_code = 503
    return {"ready": state["ready"]}

with TestClient(app) as client:
    print(client.get("/ready").status_code)
print(TestClient(app).get("/ready").status_code, TestClient(app).get("/live").status_code)
```

```output
pool opened
200
pool closed
503 200
```

== fail
**1. Error loading ASGI app. Could not import module "main".**

Cause: The command was run from a different directory or the module path is wrong.

Fix: Use the dotted path from the working directory, such as `app.main:app`, or pass `--app-dir`.

**2. Error loading ASGI app. Attribute "app" not found in module "main".**

Cause: The variable is named something else or is created inside a function.

Fix: Match the name after the colon, or use `--factory` with a function that returns the app.

**3. [Errno 98] error while attempting to bind on address ('127.0.0.1', 8000): address already in use**

Cause: Another process, often an earlier server, holds the port.

Fix: Stop that process or choose another `--port`.

**4. WARNING: You must pass the application as an import string to enable 'reload' or 'workers'.**

Cause: `uvicorn.run(app, workers=4)` was given an object, which new processes cannot import.

Fix: Call `uvicorn.run("app.main:app", workers=4)`.

== practice
Containerise a small app with a `/ready` endpoint that pings its database. Run two replicas behind a proxy. Send requests in a loop while restarting one replica. The deployment is sound when no request fails, access logs show real client addresses, and stopping the database turns readiness to 503 while liveness stays 200.

== real
On Kubernetes the common pattern is one Uvicorn process per container, letting the orchestrator scale replicas and restart failures. On a virtual machine, `--workers` or a process manager covers that role under systemd. Termination sends `SIGTERM`; the server stops accepting, finishes open requests and runs lifespan shutdown, and the platform's grace period must be longer than the slowest request. Proxies enforce body size and read timeouts before traffic reaches Python.

== quiz
? Why run several worker processes on a four-core machine?
+ One event loop executes Python on roughly one core
- ASGI allows only one request per process
- Uvicorn cannot keep connections open otherwise
- To share memory between requests
= More processes use more cores.

? A counter stored in a module variable shows different values per request with `--workers 3`. Why?
+ Each process has its own copy
- Uvicorn resets variables every request
- ASGI forbids globals
- The proxy rewrites responses
= Shared state needs an external store.

? Which flag set is meant only for development?
+ `--reload`
- `--proxy-headers`
- `--workers`
- `--host`
= It restarts on file changes and watches the filesystem.

? Why restrict `--forwarded-allow-ips`?
+ Otherwise any client could claim another address through headers
- It limits request size
- It enables HTTP/2
- It sets the number of workers
= Forwarded headers are only trustworthy from known proxies.

? What should a readiness check report when the database is down?
+ Not ready, so traffic is withheld
- Ready, so the process restarts
- Ready with an empty body
- Nothing, it should crash the server
= Readiness controls routing; liveness controls restarts.

@@ 10 Enterprise API platforms
== why
One FastAPI service is easy to reason about. Thirty of them, written by different teams, become a problem if each has its own error format, logging style, authentication code and timeout habits. Callers must relearn every one, and an incident crossing several is very hard to follow.

A **platform** approach puts the common behaviour in a shared package: an application factory, standard middleware, one error shape, health endpoints and settings. Teams write business routes; the cross-cutting behaviour arrives already correct.

== inside
The building blocks are ordinary FastAPI features combined consistently.

An **application factory**, `create_app(settings)`, builds the app, adds middleware and registers handlers, so tests can create isolated instances with different settings.

**Middleware** wraps every request. Each `add_middleware` call places the new layer outside those added before, so the last added runs first on the way in.

**Exception handlers** translate errors into one format. Registering one for Starlette's `HTTPException` also covers the 404 and 405 raised by routing itself, and one for `RequestValidationError` covers bad input.

**Routers** split a service by domain, each with its own prefix, tags and dependencies. A version prefix such as `/v1` can be applied where the router is included.

| Concern | Where it lives in the platform package |
|---|---|
| Request id and access log | middleware |
| Error body | exception handlers |
| Identity and scopes | dependencies |
| Configuration | a validated settings model |
| Health and readiness | a standard router |

> **Note:** A widely used error shape is the problem details format of RFC 9457, with `type`, `title`, `status` and `detail` served as `application/problem+json`. Following a published standard spares every client a custom parser.

== diagram
type: map
title: What the shared platform gives every service
center: create_app factory
- Settings: validated at startup from the environment.
- Middleware: request ids, timing and access logs.
- Errors: one problem format for every failure.
- Security: token verification and scope checks as dependencies.
- Health: identical liveness and readiness routes.
- Domain routers: the only part each team writes.

== examples
### One error shape for every failure
Routing errors, validation errors and business errors come out alike.

```python
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

def problem(status, detail):
    return JSONResponse({"status": status, "detail": detail}, status,
                        media_type="application/problem+json")

def create_app():
    app = FastAPI()

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc):
        return problem(exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, exc):
        fields = ",".join(str(e["loc"][-1]) for e in exc.errors())
        return problem(422, f"invalid: {fields}")

    return app

app = create_app()

@app.get("/v1/accounts/{account_id}")
def account(account_id: int):
    raise HTTPException(409, "account frozen")

client = TestClient(app)
for path in ("/nowhere", "/v1/accounts/x", "/v1/accounts/1"):
    print(client.get(path).json())
print(client.get("/nowhere").headers["content-type"])
```

```output
{'status': 404, 'detail': 'Not Found'}
{'status': 422, 'detail': 'invalid: account_id'}
{'status': 409, 'detail': 'account frozen'}
application/problem+json
```

### Middleware order and request ids
The layer added last sees the request first.

```python
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

app = FastAPI()
trace = []

@app.middleware("http")
async def access_log(request: Request, call_next):
    trace.append("log in")
    response = await call_next(request)
    trace.append(f"log out {response.status_code} rid={request.state.rid}")
    return response

@app.middleware("http")
async def request_id(request: Request, call_next):
    trace.append("rid in")
    request.state.rid = request.headers.get("x-request-id", "generated")
    response = await call_next(request)
    response.headers["x-request-id"] = request.state.rid
    return response

@app.get("/ping")
def ping():
    trace.append("endpoint")
    return "pong"

r = TestClient(app).get("/ping", headers={"x-request-id": "r-9"})
print(r.headers["x-request-id"])
print(trace)
```

```output
r-9
['rid in', 'log in', 'endpoint', 'log out 200 rid=r-9']
```

== fail
**1. Unknown paths still return the default {"detail": "Not Found"}**

Cause: The handler was registered for `fastapi.HTTPException`, which does not match the Starlette class that routing raises.

Fix: Register it for `starlette.exceptions.HTTPException`.

**2. RuntimeError: Cannot add middleware after an application has started**

Cause: Middleware is added lazily, for example inside a startup hook or after the first request in a test.

Fix: Add all middleware in the factory before returning the app.

**3. Browser calls fail with "No 'Access-Control-Allow-Origin' header is present" only when the server errors**

Cause: An unhandled 500 is produced outside the CORS middleware, so it lacks the headers and the browser hides the real status.

Fix: Look up the server error in logs, and handle expected exceptions so they become responses inside the middleware stack.

**4. Upgrading the shared package breaks several services at once**

Cause: Services track the latest version and the package changed behaviour without a version signal.

Fix: Pin versions, follow semantic versioning and run a sample service's tests against each release.

== practice
Extract a `create_app` package providing request ids, a problem-format error handler and health routes, then build two tiny services on it. It succeeds when a 404, a 422 and a custom error look identical across both, one `x-request-id` passed from service A to B appears in both logs, and neither service contains error-formatting code.

== real
Platform teams publish the package with a project template, so a new service starts compliant. An API gateway handles coarse concerns such as TLS, rate limits and key management, while services still verify identity themselves. A catalogue collects each service's OpenAPI document and owner, deprecations are announced with headers and dates, and lint rules in the pipeline check naming, pagination and error conventions so review time goes to design.

== quiz
? Middleware A is added, then B. Which sees a request first?
+ B, because each addition wraps the earlier ones
- A, in order of addition
- Both at once
- It depends on the route
= The newest layer is outermost.

? Why register the error handler for Starlette's `HTTPException`?
+ It also catches routing errors such as 404 and 405
- FastAPI's class is deprecated
- It converts 500 errors into 200
- It disables validation
= FastAPI's exception subclasses Starlette's.

? What is the main benefit of an application factory?
+ Separate instances can be built with chosen settings
- It makes endpoints async
- It removes the need for routers
- It generates the database
= Tests and environments configure their own app.

? Why keep cross-cutting behaviour in one package?
+ Every service behaves the same and fixes are made once
- It prevents teams from writing routes
- It removes network calls
- It replaces the need for versioning
= Consistency helps callers and incident responders.

? A service sits behind a gateway that checks API keys. Should it still verify identity?
+ Yes, so that a bypassed or misconfigured gateway does not expose it
- No, the gateway makes services trusted
- Only on GET requests
- Only in development
= Defence in depth does not rely on one layer.
