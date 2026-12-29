@@ 1 Path and query params
== why
FastAPI reads a function signature to decide where each value comes from. A name that appears in the route is a path parameter, and other simple arguments are query parameters. Type hints drive conversion, validation and documentation at once, so a bad value is rejected before your code runs. You write an ordinary Python function, and the framework works out how to read the request that reaches it.
== concepts
- **Path parameter** — Part of the URL such as `/items/{item_id}`, always required.
- **Query parameter** — Comes after `?`; giving it a default makes it optional.
- **Annotated constraints** — `Annotated[int, Query(ge=1, le=100)]` adds bounds to a type.
- **Route order** — Routes are matched in declaration order, so `/users/me` must come before `/users/{user_id}`.
== example
One endpoint takes an integer ID and a bounded page size.

```python
from typing import Annotated
from fastapi import FastAPI, Query

app = FastAPI()

@app.get("/items/{item_id}")
def read_item(item_id: int, limit: Annotated[int, Query(ge=1, le=100)] = 10):
    return {"item_id": item_id, "limit": limit}
```

```bash
$ curl 'http://127.0.0.1:8000/items/5?limit=2'
{"item_id":5,"limit":2}
$ curl http://127.0.0.1:8000/items/abc
{"detail":[{"type":"int_parsing","loc":["path","item_id"],"msg":"Input should be a valid integer, unable to parse string as an integer","input":"abc"}]}
```

The second response has status 422, and `loc` says exactly which value failed.
== fail
**1. `/users/me` returns a 422 about `user_id`.**

The dynamic route `/users/{user_id}` was declared first and captured `me`. Move the fixed route above it.

**2. A search parameter is required although it should be optional.**

It has a type but no default. Write `q: str | None = None`; the union alone does not make it optional.

**3. A client can request a million rows.**

The `limit` argument has no upper bound. Constrain it with `le=` and keep a modest default.
== real
API teams set bounds on every paging value and treat parameter names as a public contract. The generated docs let client developers try each endpoint.
== quiz
? What status does a wrong parameter type return?
+ 422
- 200
- 500
= FastAPI validates before calling the function.
? How is q: str | None = None treated in a plain GET route?
+ As an optional query parameter
- As a required path parameter
- As a request body
= It has a default and is not in the path.
? Why does route order matter?
+ The first matching path wins
- Routes are sorted alphabetically
- Only the last route is registered
= Fixed paths must precede parameterised ones.

@@ 2 Pydantic models
== why
Pydantic models describe the shape of request and response data. FastAPI parses the JSON body into the model, returns detailed errors when it does not fit and filters output to the response model. Separate input and output models stop clients from setting server fields and stop secrets from leaking out.
== concepts
- **BaseModel** — A class whose typed attributes define required and optional fields.
- **Field constraints** — `Field(gt=0)` or `Field(max_length=50)` add rules to a value.
- **Response model** — The declared output type validates and filters what the endpoint returns.
- **Lax mode** — By default compatible input is converted, so the string `"5"` becomes the integer 5.
== example
A user is created with a password that must never be echoed.

```python
from fastapi import FastAPI
from pydantic import BaseModel, Field

class UserIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=8)

class UserOut(BaseModel):
    id: int
    name: str

app = FastAPI()

@app.post("/users", response_model=UserOut, status_code=201)
def create_user(user: UserIn):
    return {"id": 1, "name": user.name, "password": user.password}
```

```bash
$ curl -X POST localhost:8000/users -H 'Content-Type: application/json' \
    -d '{"name":"Asha","password":"s3cretpass"}'
{"id":1,"name":"Asha"}
```

The function returned the password, but `response_model` removed it from the reply.
== fail
**1. A field declared `nickname: str | None` still gives `Field required`.**

In Pydantic v2 the type allows `None` but does not supply a default. Write `nickname: str | None = None`.

**2. Returning a database object raises a validation error on the response.**

The output model cannot read attributes from it. Set `model_config = ConfigDict(from_attributes=True)` on that model.

**3. A client sets `is_admin` on signup.**

The same model was used for input and storage. Give the input model only the fields a client may choose.
== real
Teams keep create, update and read models separate even when they look alike. Contract changes show up in review as model diffs.
== quiz
? What does response_model do with extra returned fields?
+ Removes them from the response
- Sends them unchanged
- Stores them
= The output is filtered to the declared model.
? What does nickname: str | None without a default mean in Pydantic v2?
+ Required, but may be null
- Optional and omitted
- Always empty
= A default is what makes a field optional.
? What happens to "5" for an int field by default?
+ It is converted to 5
- It is always rejected
- It stays a string
= Lax mode coerces compatible values.

@@ 3 Dependency injection
== why
A dependency is a function FastAPI calls before your endpoint and whose result it passes in. It centralises things many routes need, such as a database session, the current user or paging settings. Because dependencies are declared, not imported inline, tests can replace them without patching. An endpoint then states what it needs and leaves the construction of those objects to the framework, which keeps handlers short.

```mermaid
flowchart LR
  req["request"] --> s["get_session"] --> u["current_user"] --> ep["endpoint"]
```
== concepts
- **Depends** — Written as `Annotated[T, Depends(fn)]`, it asks FastAPI to resolve `fn` for the request.
- **Sub-dependencies** — A dependency may depend on others, forming a tree.
- **Per-request cache** — The same dependency used twice in one request runs once unless `use_cache=False`.
- **yield dependency** — Code after `yield` performs cleanup, such as closing a session.
== example
Paging rules are shared, then overridden in a test.

```python
from typing import Annotated
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

app = FastAPI()

def paging(limit: int = 20, offset: int = 0):
    return {"limit": min(limit, 100), "offset": offset}

@app.get("/orders")
def list_orders(page: Annotated[dict, Depends(paging)]):
    return page

client = TestClient(app)
print(client.get("/orders?limit=500").json())   # {'limit': 100, 'offset': 0}
app.dependency_overrides[paging] = lambda: {"limit": 1, "offset": 0}
print(client.get("/orders?limit=500").json())   # {'limit': 1, 'offset': 0}
app.dependency_overrides.clear()
```

The dependency's parameters became query parameters of the route, and the override replaced it without changing the endpoint.
== fail
**1. The endpoint receives a function or `Depends` object, not the value.**

The code called the dependency itself or used it outside a route. Pass the function uncalled, `Depends(paging)`, and let FastAPI invoke it.

**2. Connections leak when requests fail.**

Cleanup after `yield` was not protected. Put the `yield` inside `try` and close in `finally`, or use a `with` block.

**3. An authentication check runs on some routes but not on a new one.**

It was added route by route. Attach it to the `APIRouter` or application with `dependencies=[Depends(require_user)]`.
== real
Services define their session, settings and user dependencies once. Test suites override them to use a test database or a fake user.
== quiz
? When does code after yield in a dependency run?
+ As cleanup after the endpoint has used the value
- Before the endpoint is chosen
- Only at server shutdown
= It is the teardown half.
? How is a dependency replaced in tests?
+ app.dependency_overrides
- By editing the route table
- With an environment variable only
= The mapping swaps one callable for another.
? How often does a dependency shared by two others run in one request?
+ Once, by default
- Twice
- Never
= Results are cached per request.

@@ 4 Async endpoints
== why
FastAPI runs `async def` endpoints on the event loop and plain `def` endpoints in a thread pool. Async code serves many waiting requests with one thread, but only if every slow operation is awaited. A single blocking call inside `async def` stalls all other requests in that process. Choosing between the two forms is therefore a decision about the libraries each endpoint calls, not a matter of style or fashion.
== concepts
- **await** — Suspends this request so the loop can work on others until the result arrives.
- **def versus async def** — Use `def` for blocking libraries so they run in a worker thread.
- **asyncio.gather** — Waits for several independent operations concurrently.
- **Async clients** — Libraries such as `httpx.AsyncClient` provide awaitable I/O.
== example
Two upstream calls are made at the same time.

```python
import asyncio
import httpx
from fastapi import FastAPI

app = FastAPI()

@app.get("/dashboard")
async def dashboard():
    async with httpx.AsyncClient(timeout=5.0) as client:
        user, orders = await asyncio.gather(
            client.get("https://api.example.com/user"),
            client.get("https://api.example.com/orders"),
        )
    user.raise_for_status()
    orders.raise_for_status()
    return {"user": user.json(), "orders": orders.json()}
```

The hosts are placeholders. If each call took one second, the handler would take about one second rather than two, because both wait together.
== fail
**1. Under load every request, even the health check, becomes slow.**

An `async def` route calls `time.sleep`, `requests.get` or a synchronous database driver. Use the awaitable equivalent, or declare the route with `def`.

**2. `RuntimeWarning: coroutine '...' was never awaited`.**

A coroutine was called without `await`, so its body never ran. Await it or schedule it as a task and keep a reference.

**3. Requests hang when an upstream stops answering.**

The client has no sensible time limit. Set timeouts, handle `httpx.TimeoutException` and return a clear 504.
== real
Engineers choose async for I/O-heavy services that call many APIs. CPU-heavy work goes to separate processes or a job queue, since `await` does not make computation parallel.
== quiz
? Where does a def endpoint run?
+ In a thread pool
- Directly on the event loop
- In the browser
= That keeps blocking code off the loop.
? What is wrong with time.sleep in async def?
+ It blocks the whole event loop
- It is a syntax error
- It only affects that request
= Use await asyncio.sleep instead.
? What does asyncio.gather give you here?
+ Concurrent waiting on several operations
- Automatic retries
- Extra CPU cores
= It suits independent I/O calls.

@@ 5 Authentication and OAuth2
== why
Authentication establishes who is calling; authorisation decides what they may do. FastAPI supplies building blocks such as `OAuth2PasswordBearer` that read the bearer token and describe the scheme in the docs. They do not verify anything by themselves: checking the signature, expiry and permissions is your code's job. It also has to store passwords safely and keep the signing key out of the code.
== concepts
- **Bearer token** — Sent as `Authorization: Bearer <token>`; whoever holds it can use it.
- **JWT** — A signed, not encrypted, set of claims such as `sub` and `exp`.
- **Password hashing** — Store a slow salted hash such as Argon2, never the password.
- **401 versus 403** — 401 means not authenticated; 403 means authenticated but not allowed.
== example
A protected route decodes and verifies a token with PyJWT.

```python
from typing import Annotated
import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import OAuth2PasswordBearer

SECRET_KEY = load_secret()  # your secrets loader
oauth2 = OAuth2PasswordBearer(tokenUrl="token")
app = FastAPI()

def current_user(token: Annotated[str, Depends(oauth2)]) -> str:
    try:
        claims = jwt.decode(token, SECRET_KEY, algorithms=["HS256"],
                            options={"require": ["exp", "sub"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid token", {"WWW-Authenticate": "Bearer"})
    return claims["sub"]

@app.get("/me")
def me(user: Annotated[str, Depends(current_user)]):
    return {"user": user}
```

A call with no header returns 401 `{"detail":"Not authenticated"}` before `current_user` runs; an expired or altered token reaches the `except` branch.
== fail
**1. A forged token is accepted.**

The code decoded without verifying the signature. Always verify with a fixed `algorithms` list and never take the algorithm from the token.

**2. The token endpoint fails at startup asking for `python-multipart`.**

`OAuth2PasswordRequestForm` reads form data, which needs that package. Install it and send the login as a form, not JSON.

**3. Any logged-in user can delete other users' records.**

The route checks identity but not ownership or role. Compare the resource owner with the token subject and return 403.
== real
Many companies let an identity provider issue tokens and have APIs validate issuer, audience and signature. Keys are rotated and token lifetimes kept short.
== quiz
? Are the contents of a signed JWT secret?
+ No, anyone holding it can read them
- Yes, they are encrypted
- Only the server can decode them
= A signature prevents changes, not reading.
? Which status fits a valid user lacking permission?
+ 403
- 401
- 422
= 401 is for missing or bad credentials.
? What does OAuth2PasswordBearer itself do?
+ Extracts the bearer token from the header
- Verifies the signature
- Stores passwords
= Verification is up to your dependency.

@@ 6 Database integration
== why
FastAPI has no built-in ORM; SQLAlchemy and SQLModel are common choices. The key design point is session lifetime: one session per request, committed or rolled back and then closed. Pool size, driver style and lazy loading decide whether the service stays healthy under load. Most production incidents in this area come from connections that were held too long or never returned.
== concepts
- **Engine** — Owns the connection pool and is created once per process.
- **Session** — A unit of work; do not share one between concurrent requests.
- **Async session** — `AsyncSession` with an async driver such as `asyncpg` for `async def` routes.
- **Migrations** — Alembic versions schema changes and applies them as a release step.
== example
A dependency hands each request its own SQLAlchemy session.

```python
from typing import Annotated
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

engine = create_engine("postgresql+psycopg://app@db/shop", pool_pre_ping=True)
app = FastAPI()

def get_session():
    with Session(engine) as session:
        yield session

@app.get("/products/{product_id}")
def get_product(product_id: int, db: Annotated[Session, Depends(get_session)]):
    product = db.get(Product, product_id)  # Product is your mapped class
    if product is None:
        raise HTTPException(404, "Product not found")
    return {"id": product.id, "name": product.name}
```

The `with` block closes the session and returns its connection to the pool even when the route raises.
== fail
**1. `QueuePool limit of size 5 overflow 10 reached, connection timed out`.**

Sessions are not closed or transactions stay open during slow work. Close sessions reliably first, then size the pool against the database's connection limit.

**2. `MissingGreenlet: greenlet_spawn has not been called`.**

A lazy relationship was loaded implicitly in async code. Load it in the query with `selectinload`.

**3. `DetachedInstanceError` when serialising the response.**

An object's attribute needed loading after its session closed. Load what you need first and convert to a response model while the session is open.
== real
Teams run Alembic in the pipeline, not on every application start. They watch pool usage, since replicas multiplied by pool size can exhaust the database.
== quiz
? What should own the connection pool?
+ One engine per process
- A new engine per request
- Each model class
= Creating engines per request defeats pooling.
? Why give each request its own session?
+ Sessions hold transaction state and are not safe to share
- It disables the pool
- Queries then need no SQL
= Shared state mixes up concurrent work.
? Which tool versions SQLAlchemy schema changes?
+ Alembic
- Uvicorn
- Pydantic
= It records and applies migrations.

@@ 7 Testing with pytest
== why
`TestClient` sends requests to the application in memory, so tests need no running server. Combined with dependency overrides, you can exercise routing, validation, authentication and error handling quickly. Good API tests assert the status code and the body, including the failures clients will actually hit. Because the tests speak HTTP to the app, they keep passing when you reorganise internal functions without changing behaviour.
== concepts
- **TestClient** — A synchronous client, based on HTTPX, that calls the app directly.
- **Fixtures** — pytest functions that set up and clean up resources for tests.
- **Lifespan in tests** — Startup and shutdown run only when the client is used in a `with` block.
- **Override cleanup** — Clear `dependency_overrides` afterwards so tests do not affect each other.
== example
A fixture supplies a client and two tests cover success and rejection.

```python
import pytest
from fastapi.testclient import TestClient
from main import app

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

def test_read_item(client):
    response = client.get("/items/5")
    assert response.status_code == 200
    assert response.json()["item_id"] == 5

def test_bad_id(client):
    assert client.get("/items/abc").status_code == 422
```

```bash
$ pytest -q
..                                                                       [100%]
2 passed in 0.21s
```

Each dot is one passing test; the timing will differ on your machine.
== fail
**1. `AttributeError` on `app.state` values that exist in production.**

The test built `TestClient(app)` without `with`, so lifespan never ran. Use the context manager form.

**2. A test passes alone and fails in the suite.**

An override or database row leaked from an earlier test. Clean both in fixtures and roll back or recreate test data.

**3. `RuntimeError` about a different event loop in async database tests.**

A pooled async connection created on one loop was reused on another. Create the engine inside the test's loop, or use `httpx.AsyncClient` with `ASGITransport` and one consistent loop.
== real
Pipelines run the API tests on every pull request against a disposable database. A reported bug gets a failing request test before the fix.
== quiz
? Does TestClient need Uvicorn running?
+ No, it calls the app in memory
- Yes, on port 8000
- Only for POST
= Requests go straight to the ASGI app.
? What runs lifespan events in a test?
+ Using TestClient in a with block
- Importing the app
- Calling pytest twice
= Entering the block triggers startup.
? Why clear dependency_overrides?
+ So one test's fake does not affect another
- To delete routes
- To speed up JSON parsing
= The mapping lives on the shared app object.

@@ 8 OpenAPI and clients
== why
FastAPI generates an OpenAPI document from routes and models and serves interactive docs at `/docs`. Client generators turn that document into typed code. That only works well when names are stable and responses are declared, so the schema deserves the same care as the code that produces it. Partners and frontend teams build against that document, so an accidental change to it can break software you never see.
== concepts
- **/openapi.json** — The machine-readable description of every operation and model.
- **operationId** — Names each operation and often becomes the client's method name.
- **Tags and responses** — Group operations and document error bodies with `responses=`.
- **Deprecation** — `deprecated=True` marks a route that clients should leave.
== example
An operation is given a stable ID and a documented 404.

```python
from fastapi import FastAPI
from pydantic import BaseModel

class Error(BaseModel):
    detail: str

app = FastAPI(title="Shop API", version="1.4.0")

@app.get("/items/{item_id}", operation_id="getItem", tags=["items"],
         responses={404: {"model": Error}})
def read_item(item_id: int):
    return {"item_id": item_id}
```

```bash
$ curl -s localhost:8000/openapi.json | jq '.paths["/items/{item_id}"].get.operationId'
"getItem"
```

Without the argument the ID would be a generated name such as `read_item_items__item_id__get`.
== fail
**1. Regenerating a client renames methods and breaks the build.**

Generated operation IDs changed when a function or path was renamed. Set explicit IDs or a `generate_unique_id_function`.

**2. The client types a response as unknown.**

The route declares no return type or response model. Add one so the schema describes the body.

**3. `/docs` is blank or cannot load the schema behind a proxy.**

The application is served under a path prefix it does not know about. Set `root_path` to the prefix the proxy strips.
== real
CI exports the schema and compares it with the last release to catch breaking changes. Published SDKs are generated from that file, not written by hand.
== quiz
? Where is the schema served by default?
+ /openapi.json
- /schema.xml
- /admin
= The docs pages read it.
? What often names a generated client method?
+ operationId
- The server port
- The HTTP status
= Keeping it stable keeps clients stable.
? Which change breaks existing clients?
+ Removing a response field they read
- Adding a description
- Adding a tag
= Removal changes the contract.

@@ 9 Deployment with Uvicorn
== why
Uvicorn is the ASGI server that accepts connections and runs your application. In production you bind the right address, run enough processes, trust proxy headers only from your proxy and shut down gracefully. Development conveniences such as auto-reload stay off. How many processes you start also determines how many database connections the service can open at once.

```mermaid
flowchart LR
  c["client"] --> lb["TLS proxy"] --> u["uvicorn workers"] --> app["FastAPI app"]
```
== concepts
- **Import string** — `main:app` means the object `app` in module `main`.
- **Workers** — `--workers` starts several processes, each with its own memory and pool.
- **Proxy headers** — `--forwarded-allow-ips` controls which proxy may set the client address and scheme.
- **Lifespan** — A context manager on the app opens resources at startup and closes them at shutdown.
== example
Start four workers that listen for a proxy on the private network.

```bash
$ uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4 \
    --proxy-headers --forwarded-allow-ips 10.0.0.5
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
INFO:     Started parent process [812]
...
INFO:     Application startup complete.

$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/openapi.json
200
```

The log is shortened. Each worker reports its own startup, and the 200 confirms requests are being served.
== fail
**1. The container runs but nothing outside can connect.**

Uvicorn bound the default `127.0.0.1`. Pass `--host 0.0.0.0` and limit exposure with the network and proxy.

**2. `Error loading ASGI app. Could not import module "main".`**

The working directory or module path is wrong. Use the dotted path such as `app.main:app`, or `--app-dir`.

**3. An in-memory counter or cache gives different answers per request.**

Each worker process has separate memory. Move shared state to Redis or the database.
== real
In orchestrated platforms teams often run one process per container and scale replicas. Readiness checks hold traffic until startup finishes.
== quiz
? What does main:app refer to?
+ The app object in the main module
- A port mapping
- A user and password
= The server imports it by that string.
? Why does host 127.0.0.1 fail in a container?
+ Only connections from inside its network namespace reach it
- It is an invalid address
- It disables HTTP
= Published traffic arrives on another interface.
? Do workers share Python variables?
+ No, each process has its own memory
- Yes, always
- Only dictionaries
= Shared state needs an external store.

@@ 10 Enterprise API platforms
== why
When many teams publish APIs, consistency matters as much as any single service. A platform sets shared rules for versioning, errors, authentication, request tracing and limits, usually enforced by a gateway and a service template. Callers can then use a new API without relearning the basics. Those rules matter most when something fails and an engineer has to follow one call across several services owned by different people.
== concepts
- **APIRouter** — Groups routes by area or version with a shared prefix and dependencies.
- **Middleware** — Code around every request, used for request IDs, timing and logging.
- **Uniform errors** — Exception handlers return one error shape across services.
- **Health endpoints** — Liveness says the process runs; readiness says it can serve.
== example
A versioned router and a middleware that tags every response with a request ID.

```python
import uuid
from fastapi import APIRouter, FastAPI, Request

app = FastAPI()
v1 = APIRouter(prefix="/v1", tags=["v1"])

@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id") or str(uuid.uuid4())
    response = await call_next(request)
    response.headers["x-request-id"] = rid
    return response

@v1.get("/status")
def status():
    return {"status": "ok"}

app.include_router(v1)
```

```bash
$ curl -si localhost:8000/v1/status -H 'x-request-id: abc123' | grep -i x-request-id
x-request-id: abc123
```

The caller's ID came back, so one value can be searched in logs across services that forward it.
== fail
**1. A release breaks a partner's integration.**

A field was renamed within the same version. Make additive changes in place and put breaking ones in `/v2`, with a dated retirement for the old one.

**2. A retried request creates two payments.**

The create endpoint is not idempotent. Accept an idempotency key, store it with a unique constraint and return the first result on a repeat.

**3. A failing database causes every replica to be restarted in a loop.**

The liveness check queried dependencies. Keep liveness local and test dependencies in readiness.
== real
Platform teams ship a template with logging, auth and error handling already wired. The gateway applies rate limits and records usage per consumer.
== quiz
? Which change needs a new API version?
+ Renaming a response field
- Adding an optional field
- Fixing a typo in a description
= Existing clients would stop working.
? What is a request ID for?
+ Following one request through logs
- Authenticating the user
- Caching the response
= It correlates records across services.
? What should a liveness check avoid?
+ Depending on external systems
- Returning quickly
- Using HTTP
= An outage elsewhere should not restart healthy processes.
