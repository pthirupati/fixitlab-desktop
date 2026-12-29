@@ 1 Models, ORM, and migrations
== why
A Django model is a Python class that maps to a database table, and the ORM turns method calls into SQL. Migrations record each model change as a file, so every environment reaches the same schema in the same order. Getting these three right early avoids painful data repairs later. You write Python, yet you still need to know which queries the ORM sends and when.

```mermaid
flowchart LR
  m["models.py"] -- "makemigrations" --> f["migration file"] -- "migrate" --> db["database tables"]
```
== concepts
- **Model** — Each attribute that is a field becomes a column, and Django adds an `id` primary key unless you declare one.
- **Lazy QuerySet** — Building a filter runs no SQL; the query runs when the results are iterated, counted or printed.
- **makemigrations and migrate** — The first writes migration files from model changes, the second applies them.
- **select_related and prefetch_related** — Load related rows up front, by a join or a second query, to avoid one query per object.
== example
A new `Product` model in the `shop` app is turned into a table.

```bash
$ python manage.py makemigrations shop
Migrations for 'shop':
  shop/migrations/0001_initial.py
    + Create model Product
$ python manage.py migrate shop
Operations to perform:
  Apply all migrations: shop
Running migrations:
  Applying shop.0001_initial... OK
```

The first command changed only files; the table exists after the `OK`.
== fail
**1. `It is impossible to add a non-nullable field 'sku' to product without specifying a default.`**

Existing rows would have no value. Give the field a default, or add it as nullable, fill it with a data migration and then make it required.

**2. A list page runs hundreds of queries.**

A loop reads `order.customer.name` for each row. Add `select_related("customer")`, and use `prefetch_related` for many-to-many or reverse relations.

**3. `no such column` or `column does not exist` after a deploy.**

The code arrived but its migration was not applied. Run `python manage.py showmigrations` to find the unchecked entry and apply it as a release step.
== real
Migration files are committed and reviewed with the code that needs them. Engineers run `sqlmigrate` to read the SQL before applying a change to a large table.
== quiz
? Which command creates migration files?
+ makemigrations
- migrate
- sqlflush
= migrate applies files that already exist.
? When does Product.objects.filter(price__gt=5) hit the database?
+ When the results are evaluated
- As soon as the line runs
- At server start
= QuerySets are lazy.
? Which call fetches a foreign key in the same query?
+ select_related
- values_list
- exclude
= It joins the related table.

@@ 2 Views, URLs, and templates
== why
A request is matched against URL patterns, handled by a view and answered with a response, often rendered from a template. Views are where input is checked and data is gathered; templates only present it. Named URLs let you change a path once without hunting through HTML for hard-coded links.
== concepts
- **path() pattern** — Maps a route such as `products/<int:pk>/` to a view and passes `pk` as an argument.
- **Named URL and namespace** — `{% url 'shop:detail' product.pk %}` builds the link from the name.
- **get_object_or_404** — Returns the object or raises a 404 in place of an unhandled `DoesNotExist` error.
- **Autoescaping** — Template variables are HTML-escaped unless marked safe.
== example
A detail page is wired from URL to view to template.

```python
# shop/urls.py
from django.urls import path
from . import views

app_name = "shop"
urlpatterns = [path("products/<int:pk>/", views.detail, name="detail")]

# shop/views.py
from django.shortcuts import get_object_or_404, render
from .models import Product

def detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    return render(request, "shop/detail.html", {"product": product})
```

A request for `products/999/` with no such row returns 404, and `products/abc/` never reaches the view because `int` does not match.
== fail
**1. `NoReverseMatch: Reverse for 'detail' not found.`**

The template used the bare name although the app declares `app_name`. Write `shop:detail` and pass the arguments the pattern requires.

**2. `TemplateDoesNotExist: shop/detail.html`.**

The file is not at `shop/templates/shop/detail.html`, or the app is missing from `INSTALLED_APPS`. Read the loader list on the debug page to see which paths were tried.

**3. A form post returns 403 `CSRF verification failed`.**

The form lacks `{% csrf_token %}`. Add the tag inside the form; do not disable CSRF protection for the view.
== real
Teams keep business rules out of templates so they can be tested in Python. URL names serve as the stable interface between pages.
== quiz
? What does get_object_or_404 raise when nothing matches?
+ Http404
- KeyError
- A 500 error page
= Django turns it into a 404 response.
? What is the benefit of naming a URL pattern?
+ Links are built from the name, not a hard-coded path
- The view runs faster
- The page is cached
= Paths can change without editing templates.
? What does a template do with <script> inside a variable by default?
+ Escapes it so it shows as text
- Executes it
- Removes the whole page
= Autoescaping is on.

@@ 3 Admin and auth
== why
Django ships an authentication system with users, groups and permissions, plus an admin site generated from your models. The admin gives staff a working back office quickly. It is powerful enough to damage data, so who may log in and what they may change deserves as much care as the public pages.
== concepts
- **is_staff and is_superuser** — Staff may sign in to the admin; a superuser has every permission.
- **Model permissions** — Django creates add, change, delete and view permissions for each model.
- **ModelAdmin** — Configures list columns, filters, search and read-only fields for a model.
- **Custom user model** — Set `AUTH_USER_MODEL` at the start of a project, because changing it later is difficult.
== example
Register orders with a useful list page, then create the first administrator.

```python
# shop/admin.py
from django.contrib import admin
from .models import Order

@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("created_at",)
```

```bash
$ python manage.py createsuperuser
Username: admin
Email address: admin@example.com
Password:
Password (again):
Superuser created successfully.
```

The password is not echoed, and the account can now sign in at `/admin/`.
== fail
**1. A user cannot log in to the admin although the password is right.**

The account has `is_staff=False`. Grant staff status and put the user in a group that carries the needed model permissions.

**2. Passwords set from a script never work.**

The code assigned the raw string to `password`, which expects a hash. Use `user.set_password(raw)` and save, or `create_user`.

**3. `InconsistentMigrationHistory` after switching to a custom user model.**

The built-in migrations had already run against the default user. On a new project recreate the database; on a live one plan a careful data migration.
== real
Operations teams use the admin for support tasks with group-based, least-privilege access. Sensitive fields are read-only or excluded, and the admin is restricted by network or single sign-on.
== quiz
? Which flag allows access to the admin site?
+ is_staff
- is_active alone
- is_anonymous
= Superuser status is separate from the staff flag.
? How should a password be set in code?
+ user.set_password("...")
- user.password = "..."
- user.pwd = "..."
= set_password stores a hash.
? When should a custom user model be chosen?
+ Before the first migration of a project
- After launch
- Only when tests fail
= Later changes are hard because many tables reference the user.

@@ 4 REST with DRF
== why
Django REST framework adds what a JSON API needs on top of Django: serializers that validate input and render models, viewsets and routers that provide standard endpoints, and authentication and permission classes. The serializer is the contract with clients, so what it exposes and accepts is a design decision. It also provides a browsable page for trying endpoints during development.
== concepts
- **ModelSerializer** — Builds fields and validators from a model; list the fields explicitly.
- **ViewSet and router** — One class offers list, retrieve, create, update and destroy, and the router generates the URLs.
- **Permission classes** — Decide who may perform the request; set a safe default in `REST_FRAMEWORK`.
- **Pagination** — Limits how many records a list returns.
== example
A product API is exposed for signed-in users.

```python
from rest_framework import serializers, viewsets, routers, permissions
from .models import Product

class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "name", "price"]

class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.order_by("id")
    serializer_class = ProductSerializer
    permission_classes = [permissions.IsAuthenticated]

router = routers.DefaultRouter()
router.register("products", ProductViewSet)
```

A signed-in `POST` with `{"name":"Pen","price":"abc"}` returns status 400 and `{"price":["A valid number is required."]}`, assuming a numeric `price` field. Nothing is saved.
== fail
**1. The API returns internal fields such as cost or owner.**

The serializer uses `fields = "__all__"`, so every new column is published. List the fields and mark server-controlled ones read only.

**2. Any signed-in user can edit another user's record by changing the ID.**

`IsAuthenticated` does not check ownership. Filter `get_queryset` to the requester or add an object-level permission.

**3. `401` or `403` with `Authentication credentials were not provided.`**

The client sent no token or session the configured classes understand. Match the `Authorization` header to the authentication class and check the proxy forwards it.
== real
Backend teams review serializer changes as public contract changes. Throttling and pagination are set globally so a single client cannot pull the whole table.
== quiz
? What does a serializer do with invalid input?
+ Reports field errors and saves nothing
- Saves the row with nulls
- Restarts the server
= Validation happens before save.
? Why avoid fields = "__all__"?
+ New model columns would be exposed automatically
- It is slower to type
- It disables validation
= Explicit fields keep the contract deliberate.
? What limits which objects a user can reach in a viewset?
+ get_queryset filtering and object permissions
- The router prefix
- The serializer class name
= Authentication alone does not imply ownership.

@@ 5 Celery and async tasks
== why
Sending email, resizing images or calling a slow partner should not hold a web request open. Celery puts a task message on a broker such as Redis or RabbitMQ, and a separate worker process runs it. The request returns at once, but you now have to handle retries, duplicates and timing.

```mermaid
flowchart LR
  v["view"] -- "delay" --> b["broker"] --> w["worker"] --> e["email / report"]
```
== concepts
- **Task** — A function marked with `@shared_task`, called later with `.delay(...)` or `.apply_async(...)`.
- **Arguments as IDs** — Pass a primary key, not a model object, so the worker reads current data.
- **transaction.on_commit** — Sends the task only after the database transaction has committed.
- **Idempotency** — A task may run more than once, so repeating it must do no harm.
== example
A receipt is queued after an order commits.

```python
from celery import shared_task
from django.db import transaction
from .models import Order

@shared_task(bind=True, autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=5)
def send_receipt(self, order_id):
    order = Order.objects.get(pk=order_id)
    if order.receipt_sent:
        return
    order.email_receipt()
    Order.objects.filter(pk=order_id).update(receipt_sent=True)

def place_order(data):
    with transaction.atomic():
        order = Order.objects.create(**data)
        transaction.on_commit(lambda: send_receipt.delay(order.pk))
```

Network errors are retried with growing delays. The flag stops most repeat sends, though a crash between send and update can still duplicate one.
== fail
**1. The worker raises `Order.DoesNotExist` for an order that exists.**

It ran before the request's transaction committed. Queue the task with `transaction.on_commit`.

**2. `Received unregistered task of type 'shop.tasks.send_receipt'.`**

The worker runs older code or did not discover the module. Check the autodiscovery setup and restart workers on every deploy.

**3. Tasks are queued but nothing happens.**

No worker consumes that queue, or web and worker point at different brokers. Start one with `celery -A config worker -l info` and compare the broker URL and queue name.
== real
Teams monitor queue length and task failures, and give slow jobs their own queue so they cannot delay urgent ones. Time limits stop a stuck task from occupying a worker for ever.
== quiz
? Why pass order.pk rather than the order object?
+ The worker then loads fresh data from the database
- Objects are faster
- Celery requires integers only
= A serialised object can be stale.
? What does transaction.on_commit prevent?
+ A worker acting on data not yet committed
- Duplicate URLs
- Template errors
= The task is sent after a successful commit.
? Why should tasks be idempotent?
+ They can be retried or delivered again
- Celery runs each one exactly twice
- It avoids using a broker
= Repeats must not charge or email twice.

@@ 6 Caching and sessions
== why
Caching stores the result of expensive work so later requests can reuse it. Sessions remember a visitor between requests, usually with a cookie that holds only a session key. Both are shared state: a wrong cache key can show one user's page to another, and a per-process cache behaves differently in each worker.
== concepts
- **Cache backend** — The default is local memory, private to each process; Django includes a Redis backend for a shared cache.
- **Low-level API** — `cache.get`, `cache.set`, `cache.get_or_set` and `cache.delete` with a timeout in seconds.
- **cache_page** — A decorator that caches a whole view response by URL.
- **Session engine** — Sessions live in the database by default; `cached_db` adds a cache in front.
== example
A shared Redis cache serves an expensive category count.

```python
# settings.py
CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": "redis://127.0.0.1:6379/1",
}}
SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"

# services.py
from django.core.cache import cache

def category_count(category_id):
    return cache.get_or_set(
        f"category:{category_id}:count",
        lambda: Product.objects.filter(category_id=category_id).count(),
        timeout=60,
    )
```

The first call runs the query; calls in the next 60 seconds return the stored number from any web process.
== fail
**1. Users see someone else's name in a cached page.**

A personalised view was cached by URL only. Cache just the shared fragment, vary on the right header or cookie, or do not cache that view.

**2. A change appears on some requests and not others.**

Each process has its own local-memory cache, so deleting a key clears only one. Switch to a shared backend.

**3. The session table keeps growing.**

Expired rows are not removed automatically. Schedule `python manage.py clearsessions`.
== real
Engineers cache after measuring which query or render is expensive. Each key includes every input that changes the value, and writes delete the keys they affect.
== quiz
? Why is the local-memory cache a problem with several processes?
+ Each process keeps a separate copy
- It only stores strings
- It encrypts values
= Invalidation in one is invisible to the others.
? What does the session cookie hold with the database engine?
+ A session key
- The whole user record
- The password
= The data stays on the server.
? Which command removes expired database sessions?
+ clearsessions
- flush
- collectstatic
= flush would delete all application data.

@@ 7 Testing and fixtures
== why
Django's test runner creates a separate test database, so tests can write freely without touching real data. Each `TestCase` test is wrapped in a transaction that is rolled back afterwards. Tests that cover permissions, form errors and query counts catch the regressions that manual clicking tends to miss. They also let you change models and views later with far less fear of breaking a page nobody opened.
== concepts
- **TestCase** — Gives isolation through transactions and provides `self.client` for requests.
- **setUpTestData** — Creates shared objects once per class, which is faster than repeating them per test.
- **Fixtures** — JSON or YAML files loaded with the `fixtures` attribute; code-built data is easier to keep current.
- **assertNumQueries** — Fails when a block runs a different number of queries than expected.
== example
A test checks that the detail page shows the product and that a missing one is 404.

```python
from django.test import TestCase
from django.urls import reverse
from .models import Product

class DetailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.pen = Product.objects.create(name="Pen", price=2)

    def test_detail(self):
        response = self.client.get(reverse("shop:detail", args=[self.pen.pk]))
        self.assertContains(response, "Pen")
        missing = self.client.get(reverse("shop:detail", args=[9999]))
        self.assertEqual(missing.status_code, 404)
```

```bash
$ python manage.py test shop
Found 1 test(s).
Creating test database for alias 'default'...
System check identified no issues (0 silenced).
.
----------------------------------------------------------------------
Ran 1 test in 0.012s

OK
Destroying test database for alias 'default'...
```

The single dot is the passing test, and the database was thrown away.
== fail
**1. A fixture fails to load after a model change.**

The file still has the old fields. Regenerate it, or replace it with factory functions that use the current model.

**2. A test for an `on_commit` side effect sees nothing happen.**

`TestCase` never commits, so callbacks do not run. Wrap the call in `self.captureOnCommitCallbacks(execute=True)` or use `TransactionTestCase`.

**3. Tests send real emails or call real APIs.**

External calls were not replaced. Django already redirects mail to `mail.outbox`; mock the other clients and assert on the calls.
== real
CI runs the tests against the same database engine as production. Bug fixes arrive with a test that failed before the change.
== quiz
? Where do TestCase writes go?
+ A separate test database, rolled back per test
- The production database
- A CSV file
= Isolation keeps tests independent.
? What does assertNumQueries help detect?
+ Extra queries such as an N+1 regression
- Template spelling errors
- Memory leaks
= It pins the query count.
? Where do emails go during Django tests?
+ django.core.mail.outbox
- The real SMTP server
- The server log only
= The test runner swaps in an in-memory backend.

@@ 8 Security hardening
== why
Django protects against common web attacks by default: escaping in templates, CSRF tokens and parameterised ORM queries. Those defaults can be switched off by one careless line, and production settings are not secure until you set them. `check --deploy` reports many of the gaps before attackers find them. Hardening is mostly a matter of keeping those protections switched on and reviewing the few places where code bypasses them.
== concepts
- **DEBUG=False** — A debug page reveals source, settings and environment details.
- **SECRET_KEY** — Signs sessions and tokens; load it from the environment and never commit it.
- **HTTPS settings** — `SECURE_SSL_REDIRECT`, secure cookie flags and HSTS keep traffic and cookies on TLS.
- **Raw SQL parameters** — Pass values as the `params` argument of `raw()` or `cursor.execute()`.
== example
Run the deployment checklist against the production settings.

```bash
$ python manage.py check --deploy --settings=config.settings.prod
System check identified some issues:

WARNINGS:
?: (security.W012) SESSION_COOKIE_SECURE is not set to True. ...
?: (security.W018) You should not have DEBUG set to True in deployment.
```

The messages are shortened here. Each has a stable ID, so fix the settings and rerun until only deliberately accepted warnings remain.

```python
DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
```
== fail
**1. A search field allows SQL injection.**

The query was built with an f-string inside `raw()`. Use the ORM, or pass `%s` placeholders with a parameter list and no quotes around them.

**2. Stored comments run JavaScript in other browsers.**

A template applied `|safe` or `mark_safe` to user content. Remove it, or sanitise with an allow-list library before marking safe.

**3. Endless redirect loop after enabling HTTPS redirect.**

A proxy terminates TLS, so Django believes requests are HTTP. Set `SECURE_PROXY_SSL_HEADER`, only if the proxy strips that header from clients.
== real
Pipelines run `check --deploy` and dependency audits on every release. Secrets come from a secrets manager and are rotated when exposed.
== quiz
? Why must DEBUG be False in production?
+ Error pages would disclose internals
- Migrations would not run
- Static files would be encrypted
= The debug page shows traceback and settings.
? Which is safe for raw SQL?
+ raw("... WHERE name = %s", [name])
- raw(f"... WHERE name = '{name}'")
- raw("... WHERE name = '" + name + "'")
= The driver binds the parameter.
? What does the |safe filter do?
+ Turns off escaping for that value
- Validates it
- Encrypts it
= Using it on user input opens cross-site scripting.

@@ 9 Deployment and scaling
== why
`runserver` is for development only. In production an application server such as Gunicorn or Uvicorn runs Django, usually behind a reverse proxy, with static files collected and served separately. Scaling means adding processes or hosts, which works only if local memory and local disk hold nothing important. The deployment also decides how code, settings and database changes reach users without downtime.

```mermaid
flowchart LR
  c["client"] --> p["reverse proxy"] --> g["gunicorn workers"] --> db["database / cache"]
```
== concepts
- **WSGI and ASGI** — The synchronous and asynchronous interfaces between server and Django.
- **collectstatic** — Copies static files from apps into `STATIC_ROOT` for the web server or CDN.
- **ALLOWED_HOSTS** — The host names Django will answer for.
- **Stateless processes** — Sessions, cache and uploads live in shared services so any instance can serve any request.
== example
A release collects static files and starts three workers.

```bash
$ python manage.py collectstatic --noinput
128 static files copied to '/srv/shop/static'.
$ gunicorn config.wsgi:application --workers 3 --bind 127.0.0.1:8000
[INFO] Starting gunicorn
[INFO] Listening at: http://127.0.0.1:8000
[INFO] Booting worker with pid: 4121
```

Log prefixes are trimmed. The server listens only on localhost, so the proxy is the public entry point.
== fail
**1. Every request returns 400 and the log says `Invalid HTTP_HOST header`.**

The public name is not in `ALLOWED_HOSTS`, or the proxy does not forward `Host`. Add the exact name and fix the proxy header.

**2. The site loads with no styling.**

`DEBUG=False` stops the development static handling. Run `collectstatic` and configure the proxy, CDN or WhiteNoise to serve `STATIC_ROOT`.

**3. Uploaded files vanish or appear on only one instance.**

They are written to local disk. Configure object storage or a shared volume for media.
== real
Releases run migrations once, then roll instances behind a load balancer with a health check. Worker counts are tuned against database connection limits.
== quiz
? Which server is unsuitable for production?
+ manage.py runserver
- Gunicorn
- Uvicorn
= It is built for development.
? What does collectstatic do?
+ Gathers static files into STATIC_ROOT
- Compiles models
- Clears the cache
= A web server or CDN then serves that directory.
? What must be true to add more web instances safely?
+ State lives in shared services
- Each has its own SQLite file
- DEBUG is on
= Any instance may receive the next request.

@@ 10 Enterprise Django ops
== why
Large Django estates have many instances, big tables and several teams releasing often. The risks move to the joins between releases: old and new code running together, migrations that lock tables and failures nobody can trace. Disciplined migrations, per-environment settings and good logs keep frequent releases routine. Operations work also covers who can run a management command against production and how that action is recorded.
== concepts
- **Backward-compatible migration** — The schema must work with both the running and the incoming code.
- **Concurrent indexes** — `AddIndexConcurrently` for PostgreSQL builds without blocking writes, in a non-atomic migration.
- **Database router** — Code that chooses which configured database serves a read, write or migration.
- **Structured logging** — The `LOGGING` setting sends records with a request ID to a central system.
== example
An index is added to a busy table without blocking it.

```python
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models

class Migration(migrations.Migration):
    atomic = False
    dependencies = [("shop", "0007_order_status")]
    operations = [AddIndexConcurrently(
        "order", models.Index(fields=["status"], name="order_status_idx"))]
```

```bash
$ python manage.py sqlmigrate shop 0008
CREATE INDEX CONCURRENTLY "order_status_idx" ON "shop_order" ("status");
```

SQL comment lines are omitted. Reviewing this output confirms the word `CONCURRENTLY` before the change reaches production.
== fail
**1. Old instances error during a rolling deploy after a column was renamed.**

The running code still used the old name. Add the new column, write to both, backfill, switch readers and drop the old one in a later release.

**2. Two branches each added migration `0008` and `migrate` reports conflicting migrations.**

The history has two leaf nodes. Run `makemigrations --merge`, review the result and test it on a copy.

**3. A data migration times out on millions of rows.**

It updates everything in one transaction. Process in batches from a restartable management command.
== real
Platform teams provide shared settings, health checks and dashboards so each service starts the same way. Release checklists name the migration plan and the rollback step.
== quiz
? Why must migrations be backward compatible during rolling deploys?
+ Old and new code run at the same time
- Django caches migrations for a day
- SQL cannot be reversed
= Both versions query the same database.
? Which command shows a migration's SQL?
+ sqlmigrate
- showmigrations
- dbshell
= It prints SQL without applying it.
? Why set atomic = False for a concurrent index?
+ PostgreSQL cannot build it inside a transaction
- To skip recording the migration
- To lock the table
= CREATE INDEX CONCURRENTLY must run on its own.
