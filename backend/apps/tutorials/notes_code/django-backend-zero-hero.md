reading: The Django documentation at docs.djangoproject.com, including its deployment checklist.

@@ 1 Models, ORM, and migrations
== why
A web application spends most of its life reading and writing rows. Written by hand, that means SQL strings scattered through the code, result tuples indexed by position, and a schema that drifts apart between your laptop, the test server and production. Django solves the three problems with three connected pieces.

A **model** is a Python class that declares one table: each attribute is a column with a type and constraints. The **ORM** (object-relational mapper) turns method calls on that class into SQL and turns rows back into objects. **Migrations** are numbered Python files that record how the schema changed over time, so every environment can be brought to the same shape by replaying them in order.

The value is not that you avoid SQL. You still need to know what a join and an index are, because the ORM will happily write a slow query for you. The value is that the schema has one definition, changes to it are reviewed in version control, and values are passed to the database as parameters instead of being glued into strings.

== inside
When Python imports a models module, a metaclass reads the class attributes and stores a description of them on `Model._meta`. Everything else is built from that description: the SQL compiler, forms, the admin and the migration autodetector.

`Book.objects` is a **manager**. Calling `filter()` on it does not talk to the database. It returns a new `QuerySet` holding a query description, and each further call copies that description and adds to it. SQL is compiled and sent only when something needs actual rows: iteration, `len()`, `list()`, `bool()`, indexing a single item, or printing the result. After the first evaluation the queryset keeps the rows in an internal cache, so looping over the same object twice costs one query, while calling `Book.objects.filter(...)` twice costs two.

Migrations work on a second, separate picture of your models. `makemigrations` replays all existing migration files in memory to build the "old state", compares it with the models as they are written now, and emits operations such as `AddField` for the differences. It does not look at the database at all. `migrate` then checks the `django_migrations` table to see which files are already applied and runs the rest.

| Call | Hits the database | Returns |
|---|---|---|
| `filter()`, `exclude()`, `order_by()` | no | a new QuerySet |
| `get()` | yes | one object, or raises |
| `count()` | yes, `SELECT COUNT(*)` | an integer |
| `exists()` | yes, a one-row probe | a boolean |
| `update()` | yes, a single `UPDATE` | number of rows matched |

> **Note:** `queryset.update()` writes directly in SQL. It does not call your model's `save()` method and does not send `pre_save` or `post_save` signals, so logic placed there is skipped.

== diagram
type: flow
title: From a model class to rows
- Model class: the metaclass records fields and constraints on `_meta`.
- QuerySet: chained calls build a query description without running it.
- Evaluation: iteration or `len()` asks the SQL compiler for a statement.
- Database driver: the statement and its parameters are sent separately.
- Objects: each row becomes a model instance and is cached on the QuerySet.

== examples
### A queryset runs late
The script builds a filter, counts the queries issued so far, then forces evaluation.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import connection, models
from django.test.utils import CaptureQueriesContext

class Book(models.Model):
    title = models.CharField(max_length=100)
    price = models.IntegerField()
    class Meta:
        app_label = "shop"

with connection.schema_editor() as editor:
    editor.create_model(Book)
Book.objects.create(title="Dune", price=30)
Book.objects.create(title="Emma", price=12)

with CaptureQueriesContext(connection) as ctx:
    qs = Book.objects.filter(price__gt=20)
    print("after filter:", len(ctx.captured_queries))
    print([b.title for b in qs])
    print([b.price for b in qs])
    print("after two loops:", len(ctx.captured_queries))
print(str(qs.query).split(" WHERE ")[1])
```

```output
after filter: 0
['Dune']
[30]
after two loops: 1
"shop_book"."price" > 20
```

### The N+1 query and its fix
Touching a foreign key inside a loop fetches the related row each time. `select_related` joins it into the first query instead.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import connection, models
from django.test.utils import CaptureQueriesContext

class Author(models.Model):
    name = models.CharField(max_length=50)
    class Meta:
        app_label = "shop"

class Book(models.Model):
    title = models.CharField(max_length=100)
    author = models.ForeignKey(Author, on_delete=models.CASCADE)
    class Meta:
        app_label = "shop"

with connection.schema_editor() as editor:
    editor.create_model(Author)
    editor.create_model(Book)
for name, title in [("Herbert", "Dune"), ("Austen", "Emma"), ("Orwell", "1984")]:
    Book.objects.create(title=title, author=Author.objects.create(name=name))

def listing(qs):
    with CaptureQueriesContext(connection) as ctx:
        names = [book.author.name for book in qs.order_by("id")]
    return names, len(ctx.captured_queries)

print(listing(Book.objects.all()))
print(listing(Book.objects.select_related("author")))
```

```output
(['Herbert', 'Austen', 'Orwell'], 4)
(['Herbert', 'Austen', 'Orwell'], 1)
```

### What the autodetector compares
This feeds two in-memory model states to the same comparison that `makemigrations` uses. No database is involved.

```python
import django
from django.conf import settings
settings.configure()
django.setup()
from django.db import models
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.state import ModelState, ProjectState

old = ProjectState()
old.add_model(ModelState("shop", "Book", [
    ("id", models.AutoField(primary_key=True)),
    ("title", models.CharField(max_length=100)),
]))
new = old.clone()
new.models["shop", "book"].fields["pages"] = models.IntegerField(default=0)

changes = MigrationAutodetector(old, new)._detect_changes()
for migration in changes["shop"]:
    for op in migration.operations:
        print(type(op).__name__, op.model_name, op.name)
```

```output
AddField book pages
```

== fail
**1. django.db.utils.OperationalError: no such table: shop_book**

Cause: The model exists in Python but no migration has created the table in this database, either because `makemigrations` was never run for the app or `migrate` was not run after it.

Fix: Make sure the app is in `INSTALLED_APPS`, run `python manage.py makemigrations shop`, then `python manage.py migrate`. `showmigrations shop` marks applied files with `[X]`.

**2. It is impossible to add a non-nullable field 'isbn' to book without specifying a default.**

Cause: Existing rows need a value for the new column and you have given the database none.

Fix: Add a real `default`, or do it in three migrations: add the column with `null=True`, fill it with a `RunPython` data migration, then alter it to `null=False`.

**3. Conflicting migrations detected; multiple leaf nodes in the migration graph**

Cause: Two branches each created a migration on top of the same parent, so after merging there are two ends to the chain.

Fix: Run `python manage.py makemigrations --merge` and commit the generated merge migration. Do not renumber files that other people have already applied.

**4. A page takes seconds although each query is fast**

Cause: A loop or template reads a related object for every row, producing one query per row.

Fix: Use `select_related` for forward foreign keys and one-to-one links, and `prefetch_related` for reverse and many-to-many relations. Confirm with `CaptureQueriesContext` or `assertNumQueries`.

== practice
Start a project with `Author` and `Book` models linked by a foreign key, and generate the initial migration. Run `python manage.py sqlmigrate shop 0001` and read the `CREATE TABLE` statements. Then add a required `isbn` column using the three-migration method. You have succeeded when `migrate` runs cleanly on a database that already contains books, every old row has an `isbn`, and `migrate shop 0001` rolls you back without errors.

== real
Production teams treat migration files as deployment code. A release normally runs `migrate` once, before new application processes start, and because old and new processes overlap during a rolling deploy, schema changes are split into an "expand" step (add the column, nullable) and a later "contract" step (remove the old one). Reviewers look at `sqlmigrate` output for statements that lock large tables; on PostgreSQL, indexes on busy tables are usually built with `AddIndexConcurrently` in a migration marked `atomic = False`. In request handling code, query counts are asserted in tests so that a new template line cannot quietly reintroduce an N+1.

== quiz
? A view does `qs = Book.objects.all()` and then loops over `qs` twice. How many queries run?
+ One, because the queryset caches its rows after the first evaluation
- Two, one for each loop
- Zero until the response is sent
- One per book, plus one for the list
= The first iteration fills the result cache and the second reads from it. A new `Book.objects.all()` call would query again.

? What does `makemigrations` compare your models against?
+ A state built by replaying the existing migration files
- The live tables in the configured database
- The `django_migrations` table
- The compiled `.pyc` files of the previous release
= The autodetector works from migration history, which is why it can run without the tables existing.

? A model overrides `save()` to set a slug. You call `Book.objects.filter(pk=1).update(title="New")`. What happens to the slug?
+ It is left unchanged because `update()` issues SQL directly
- It is recalculated, since `update()` calls `save()` on each match
- The call raises because `save()` is overridden
- It is set to NULL
= Bulk updates bypass instance methods and save signals.

? Which tool removes the extra queries when a template prints `book.author.name` for every book?
+ `select_related("author")`
- `values_list("id", flat=True)`
- `order_by("author")`
- `iterator()`
= A forward foreign key can be fetched with a SQL join in the same statement.

? Why is a large change split into "expand" and "contract" releases?
+ Old and new application processes run at the same time and both must work with the schema
- Django refuses to run more than one operation per migration
- SQLite cannot add columns
- Migrations only apply to empty tables
= During a rolling deploy the previous code is still serving requests against the new schema.

@@ 2 Views, URLs, and templates
== why
Every Django request ends in the same contract: a function receives an `HttpRequest` and returns an `HttpResponse`. The **URLconf** decides which function that is, the **view** does the work, and a **template** turns data into HTML. Keeping these apart means an address can change without touching logic, and a designer can change markup without reading Python.

The three layers also carry safety features you would otherwise write yourself. Path converters reject malformed identifiers before your code sees them. Named routes let you generate links instead of typing them. The template engine escapes variables by default, which blocks the most common form of cross-site scripting.

Templates are deliberately weak. They cannot call a method with arguments or run arbitrary Python. If you find yourself wanting to, the calculation belongs in the view or in a method on the model, where it can be tested.

== inside
When a request arrives, the handler first passes it down through the `MIDDLEWARE` list, top to bottom. It then asks the URL resolver to match the path. The resolver walks `urlpatterns` **in order** and stops at the first pattern that matches; `include()` strips a matched prefix and continues matching the remainder against a nested list. A converter such as `<int:pk>` both restricts what matches and converts the text, so the view receives an `int`.

The view's return value travels back up the middleware chain in reverse order. A middleware is therefore a wrapper around everything beneath it: code before `get_response(request)` runs on the way in, code after it on the way out, and returning early means the view never runs.

Rendering compiles template source into a tree of nodes, then renders that tree against a context. A dotted lookup such as `book.author` tries dictionary key, then attribute, then list index, and calls the result if it is callable. A missing name renders as an empty string by default rather than raising, which is convenient and also how typos hide.

| Piece | Receives | Produces |
|---|---|---|
| URL pattern | the path | a view and its keyword arguments |
| Middleware | request and `get_response` | a response |
| View | request plus arguments | a response |
| Context processor | request | extra context variables |
| Template | context | a string |

> **Warning:** The `safe` filter and `mark_safe()` switch escaping off. Applying either to anything a user typed lets that user inject script into other people's pages.

== diagram
type: flow
title: One request through Django
- Middleware in: each layer sees the request, top of the list first.
- URL resolver: patterns are tried in order until one matches.
- View: reads input, queries data and builds a context.
- Template: renders the context to text with escaping on.
- Middleware out: each layer sees the response, in reverse order.

== examples
### Routing, converters and escaping
A named route, a typed parameter and a template held in memory.

```python
import django
from django.conf import settings
settings.configure(
    ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
    TEMPLATES=[{"BACKEND": "django.template.backends.django.DjangoTemplates",
                "OPTIONS": {"loaders": [("django.template.loaders.locmem.Loader",
                            {"book.html": "<h1>{{ title }}</h1>{{ missing }}"})]}}])
django.setup()
from django.shortcuts import render
from django.test import Client
from django.urls import path, reverse

def book(request, pk):
    title = request.GET.get("title", "Book %d" % (pk + 1))
    return render(request, "book.html", {"title": title})

urlpatterns = [path("books/<int:pk>/", book, name="book")]

c = Client()
print(reverse("book", args=[7]))
print(c.get("/books/7/").content.decode())
print(c.get("/books/7/", {"title": "<script>x</script>"}).content.decode())
print(c.get("/books/seven/").status_code)
```

```output
/books/7/
<h1>Book 8</h1>
<h1>&lt;script&gt;x&lt;/script&gt;</h1>
404
```

### Seeing the middleware order
Two middleware functions record when they run. The second one can also answer without reaching the view.

```python
import django
from django.conf import settings
settings.configure(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
                   MIDDLEWARE=["__main__.outer", "__main__.gate"])
django.setup()
from django.http import HttpResponse
from django.test import Client
from django.urls import path

log = []

def outer(get_response):
    def middleware(request):
        log.append("outer in")
        response = get_response(request)
        log.append("outer out")
        return response
    return middleware

def gate(get_response):
    def middleware(request):
        log.append("gate in")
        if request.GET.get("closed"):
            return HttpResponse("closed", status=503)
        return get_response(request)
    return middleware

def home(request):
    log.append("view")
    return HttpResponse("ok")

urlpatterns = [path("", home)]

for query in ("/", "/?closed=1"):
    log.clear()
    print(Client().get(query).status_code, log)
```

```output
200 ['outer in', 'gate in', 'view', 'outer out']
503 ['outer in', 'gate in', 'outer out']
```

== fail
**1. django.urls.exceptions.NoReverseMatch: Reverse for 'book' not found. 'book' is not a valid view function or pattern name.**

Cause: The name is misspelled, or the URLs were included with an `app_name`, so the real name is `shop:book`.

Fix: Use the namespaced form in both `reverse()` and `{% url %}`, and check the `name=` argument on the pattern.

**2. django.template.exceptions.TemplateDoesNotExist: shop/list.html**

Cause: The file sits outside every directory the loaders search. With `APP_DIRS` true, it must be under `<app>/templates/` and the app must be installed.

Fix: Move it to `shop/templates/shop/list.html` or add the folder to `TEMPLATES[0]["DIRS"]`. The debug error page lists each path that was tried.

**3. ValueError: The view shop.views.detail didn't return an HttpResponse object. It returned None instead.**

Cause: A branch of the view, often the `GET` side of an `if request.method == "POST"` block, falls off the end without returning.

Fix: Return a response on every path. Put the final `render()` call outside the conditional.

**4. A variable shows as blank and nothing is logged**

Cause: The template name does not match the context key, and missing variables render as empty text.

Fix: Compare the dictionary passed to `render()` with the names in the template. Temporarily set `string_if_invalid` to a visible marker while debugging, and remove it afterwards.

== practice
Build a list page and a detail page for books using `include()` with `app_name = "shop"`. Link them with `{% url %}` and give the detail view `get_object_or_404`. The task is complete when changing the prefix in the project URLconf from `books/` to `library/` keeps every link working, a non-existent id returns 404 rather than a traceback, and a title containing `<b>` appears on the page as literal text.

== real
Large projects give each app its own `urls.py` with a namespace, keep views thin, and move business rules into model methods or plain service functions so that a management command can reuse them. Generic class-based views such as `ListView` and `DetailView` cover the routine pages; hand-written function views remain common for anything with unusual control flow. Middleware is where teams put cross-cutting behaviour: request identifiers, timing, tenant resolution. Its order is reviewed carefully, since authentication has to run before anything that reads `request.user`, and session middleware before authentication.

== quiz
? Two patterns could match the same path. Which view runs?
+ The one listed first in `urlpatterns`
- The one with the longest literal prefix
- The one registered last
- Django raises an ambiguity error at startup
= Resolution is first match in list order, so specific routes go above general ones.

? A middleware returns a response without calling `get_response`. What is skipped?
+ The layers listed below it and the view
- Only the view, while lower layers still run
- All middleware, including those above it
- Template rendering but not the view
= Everything it wraps never executes; the layers above still process the returned response.

? What does `<int:pk>` do when the URL contains `abc` in that position?
+ The pattern does not match, leading to a 404 if nothing else does
- The view receives the string `abc`
- The view receives `0`
- Django returns 400 before resolving
= Converters are part of matching, not validation performed inside the view.

? A template shows nothing where `{{ autor.name }}` should appear. Why is there no error?
+ Unresolved variables render as an empty string by default
- The template engine caches the last valid value
- Autoescaping removed the text
- Attribute lookups are not allowed in templates
= The typo produces an invalid variable, which is silent unless configured otherwise.

? Where should a price-with-tax calculation used by two pages live?
+ In a model method or a service function that both views call
- In each template using chained filters
- In the URLconf as an extra argument
- In a middleware
= Logic in Python is testable and shared; templates are for presentation.

@@ 3 Admin and auth
== why
Almost every product needs staff to inspect and correct data, and every product with accounts needs to know who is asking and what they may do. Django ships both. The **admin** is a generated web interface over your models. The **auth** app supplies users, groups, permissions, password hashing and login sessions.

Two words are worth keeping apart. **Authentication** answers "who is this?" and results in `request.user`. **Authorization** answers "may they do this?" and is a check you must actually perform. Django fills in the first automatically and gives you tools for the second, but it does not guess which of your views should be restricted.

The admin is meant for trusted operators, not customers. It exposes model structure directly and assumes the person using it understands the data.

== inside
A stored password is a string of the form `algorithm$iterations$salt$hash`. `check_password` reads the first part to pick the hasher, recomputes with the same salt and compares. The original password is never stored and cannot be recovered.

`login()` puts the user's primary key and a hash derived from the password into the session, and the browser receives only a session id cookie. On each later request `AuthenticationMiddleware` attaches a lazy `request.user` that loads the row when first touched. Because the session stores that password-derived hash, changing a password invalidates the other sessions for that account.

Each model gets four permissions, `add`, `change`, `delete` and `view`, created after `migrate`. A permission is named `app_label.codename`. `has_perm` combines the user's own permissions with those of their groups and caches the result on the user object for the rest of that object's life. An active superuser passes every check without any rows being consulted.

The admin asks three questions in turn: is the user active with `is_staff`, do they hold the model permission for this page, and does the `ModelAdmin` allow this object.

| Flag or object | Effect |
|---|---|
| `is_active=False` | the default backend refuses login |
| `is_staff` | may enter the admin site |
| `is_superuser` | passes every permission check |
| Group | a named bundle of permissions |
| `ModelAdmin` | controls columns, filters and queryset for one model |

> **Warning:** `is_staff` on its own grants no access to any data, but `is_superuser` grants all of it. Create superusers sparingly and give operators groups.

== diagram
type: layers
title: Checks before an admin page is shown
- Session: the cookie id is looked up and yields a user primary key.
- Authentication: the user row is loaded and must still be active.
- Staff gate: the admin site requires `is_staff` or redirects to login.
- Model permission: the page needs `view`, `change`, `add` or `delete`.
- ModelAdmin: queryset and object hooks narrow what is visible.

== examples
### Hashes and the permission cache
The last two lines show why a permission granted a moment ago can look missing.

```python
import django
from django.conf import settings
settings.configure(SECRET_KEY="lesson", DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
                   INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes"])
django.setup()
from django.core.management import call_command
call_command("migrate", verbosity=0)
from django.contrib.auth import authenticate
from django.contrib.auth.models import Permission, User

u = User.objects.create_user("mira", password="correct-horse-9")
print(u.password.split("$")[0])
print(u.check_password("correct-horse-9"), authenticate(username="mira", password="wrong"))

print(u.has_perm("auth.view_user"))
u.user_permissions.add(Permission.objects.get(codename="view_user"))
print(u.has_perm("auth.view_user"))
print(User.objects.get(pk=u.pk).has_perm("auth.view_user"))
```

```output
pbkdf2_sha256
True None
False
False
True
```

### The three admin gates
One visitor is walked from anonymous to a staff member who may view users.

```python
import django
from django.conf import settings
settings.configure(
    SECRET_KEY="lesson", ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"], STATIC_URL="/static/",
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
    INSTALLED_APPS=["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
                    "django.contrib.sessions", "django.contrib.messages"],
    MIDDLEWARE=["django.contrib.sessions.middleware.SessionMiddleware",
                "django.contrib.auth.middleware.AuthenticationMiddleware",
                "django.contrib.messages.middleware.MessageMiddleware"],
    TEMPLATES=[{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
                "OPTIONS": {"context_processors": [
                    "django.template.context_processors.request",
                    "django.contrib.auth.context_processors.auth",
                    "django.contrib.messages.context_processors.messages"]}}])
django.setup()
from django.contrib import admin
from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.test import Client
from django.urls import path
call_command("migrate", verbosity=0)
urlpatterns = [path("admin/", admin.site.urls)]

c = Client()
r = c.get("/admin/")
print(r.status_code, r.headers["Location"])
u = User.objects.create_user("ops", password="x-long-password", is_staff=True)
c.force_login(u)
print(c.get("/admin/").status_code, c.get("/admin/auth/user/").status_code)
u.user_permissions.add(Permission.objects.get(codename="view_user"))
print(c.get("/admin/auth/user/").status_code)
```

```output
302 /admin/login/?next=/admin/
200 403
200
```

== fail
**1. django.contrib.admin.exceptions.AlreadyRegistered: The model Book is already registered with 'shop.BookAdmin'.**

Cause: The model is registered twice, usually with both `@admin.register(Book)` and `admin.site.register(Book)`, or in two modules.

Fix: Keep one registration. To replace the admin of a third-party model, call `admin.site.unregister(Model)` first.

**2. Login fails for a user created with User.objects.create(password="...")**

Cause: `create()` stored the raw text in the password column, and `check_password` cannot read it as a hash.

Fix: Use `create_user()` or call `set_password()` and then `save()`. Reset any rows already stored in plain text.

**3. AttributeError: Manager isn't available; 'auth.User' has been swapped for 'accounts.User'**

Cause: Code imports `django.contrib.auth.models.User` while the project sets `AUTH_USER_MODEL` to a custom class.

Fix: Call `get_user_model()` in Python and reference `settings.AUTH_USER_MODEL` in model fields. Decide on a custom user before the first migration, because switching later is a manual data migration.

**4. A staff member opens the admin and sees "You don't have permission to view or edit anything."**

Cause: `is_staff` let them in, but they hold no model permissions.

Fix: Add them to a group that has the needed `view` and `change` permissions rather than making them a superuser.

== practice
Register a `Book` model with `list_display`, `search_fields` and `list_filter`. Create a group called support with only `view_book`, put a staff user in it and sign in as that user. Success means the changelist and search work, there is no add button, a direct visit to the add URL returns 403, and a superuser still sees every action.

== real
Companies often move the admin off the default path, restrict it to a VPN or identity-aware proxy and add a second factor through a third-party package, since a stolen staff password otherwise opens the whole database. Customer-facing authorization is written in the application itself: querysets are filtered by the current user (`Order.objects.filter(owner=request.user)`) so that guessing another id returns 404. Projects that need per-object rules implement `has_object_permission` hooks or adopt a dedicated library, because the default backend only answers questions about a model as a whole.

== quiz
? A permission was just added to a user object and `has_perm` still returns False. What is the most likely reason?
+ Permissions were cached on that object by an earlier check
- Permissions only take effect after the server restarts
- The user must log out before the database is updated
- `has_perm` only reads group permissions
= Fetching a fresh instance, or a new request, reads the current rows.

? Why can a lost password not be emailed back to the user?
+ Only a salted, one-way hash is stored
- Django encrypts it with a key kept by the browser
- The admin is the only place allowed to decrypt it
- It is removed from the database after first login
= Reset flows issue a new password instead of revealing the old one.

? A user has `is_staff=True` and no permissions. What can they do in the admin?
+ Open the index page but reach no model data
- View every model but change nothing
- Do everything a superuser does except delete users
- Nothing, the login form rejects them
= The staff flag controls entry only.

? How do you stop one customer reading another customer's order by changing the id in the URL?
+ Look the order up in a queryset already filtered by the current user
- Use random looking template names
- Require the visitor to be logged in
- Hide the id in the page with CSS
= Login proves identity; ownership must be enforced by the query itself.

? What happens to a user's other sessions after they change their password?
+ They stop being authenticated because the stored session hash no longer matches
- They continue until the cookie expires
- They are converted into anonymous superuser sessions
- Django deletes the user's row and recreates it
= The session carries a value derived from the password hash, checked on each request.

@@ 4 REST with DRF
== why
A browser page wants HTML, but a mobile app, a single-page frontend or another service wants data. Django REST framework (DRF) adds what is needed to serve JSON safely: converting objects to plain data and back, validating input, choosing a response format, authenticating API clients, checking permissions, paginating and throttling.

You could write these with `JsonResponse` and a pile of `if` statements. The trouble is that each endpoint then invents its own error format, forgets a check the next one remembers, and accepts fields it should not. DRF gives one place for each concern, so the behaviour of the tenth endpoint matches the first.

== inside
A **serializer** works in two directions. Given an instance, `.data` walks its declared fields and builds a dictionary. Given `data=`, calling `is_valid()` runs each field's conversion, then per-field `validate_<name>` methods, then object-level `validate()`. Only then do `validated_data` and `save()` exist; `save()` calls `create()` or `update()` depending on whether an instance was passed.

An `APIView` wraps the Django request in a DRF `Request`, which parses the body lazily according to `Content-Type`. Before your handler runs, `initial()` performs authentication, permission checks and throttling in that order. Exceptions raised anywhere inside are turned into JSON error responses by the exception handler.

A **viewset** groups the actions `list`, `create`, `retrieve`, `update` and `destroy` in one class. A **router** maps URL and method pairs onto those action names, so you do not write the URL patterns yourself.

| Request | Viewset action | Typical status |
|---|---|---|
| GET /books/ | `list` | 200 |
| POST /books/ | `create` | 201 |
| GET /books/1/ | `retrieve` | 200 |
| PATCH /books/1/ | `partial_update` | 200 |
| DELETE /books/1/ | `destroy` | 204 |

> **Warning:** `fields = "__all__"` publishes every column, including ones added next year. List fields by name and mark server-controlled ones in `read_only_fields`.

== diagram
type: flow
title: A write request inside DRF
- Parser: the body is decoded according to its content type.
- Authentication: credentials are turned into `request.user`.
- Permissions: the view's permission classes may reject the call.
- Serializer: fields are converted and validators collect errors.
- Save: `create` or `update` writes through the ORM.
- Renderer: the result is encoded in the negotiated format.

== examples
### Validation on its own
A serializer needs no model or view to show how errors accumulate.

```python
import django
from django.conf import settings
settings.configure(INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes"])
django.setup()
from rest_framework import serializers

class OrderLine(serializers.Serializer):
    sku = serializers.CharField()
    quantity = serializers.IntegerField(min_value=1)

    def validate_sku(self, value):
        return value.upper()

def check(payload):
    s = OrderLine(data=payload)
    if s.is_valid():
        print("ok", dict(s.validated_data))
    else:
        print({name: [str(e) for e in errs] for name, errs in s.errors.items()})

check({"sku": "ab-1", "quantity": "3", "price": 0})
check({"quantity": 0})
check({"sku": "x", "quantity": "many"})
```

```output
ok {'sku': 'AB-1', 'quantity': 3}
{'sku': ['This field is required.'], 'quantity': ['Ensure this value is greater than or equal to 1.']}
{'quantity': ['A valid integer is required.']}
```

### A viewset behind a router
Reading is open and writing requires a signed-in user.

```python
import django
from django.conf import settings
settings.configure(SECRET_KEY="lesson", ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
    INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes"])
django.setup()
from django.db import connection, models
from rest_framework import permissions, routers, serializers, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.test import APIClient

class Book(models.Model):
    title = models.CharField(max_length=100)
    pages = models.IntegerField()
    class Meta:
        app_label = "shop"

with connection.schema_editor() as editor:
    editor.create_model(Book)

class BookSerializer(serializers.ModelSerializer):
    class Meta:
        model = Book
        fields = ["id", "title", "pages"]

class BookViewSet(viewsets.ModelViewSet):
    queryset = Book.objects.order_by("id")
    serializer_class = BookSerializer
    authentication_classes = [SessionAuthentication]
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

router = routers.SimpleRouter()
router.register("books", BookViewSet)
urlpatterns = router.urls

class Member:
    is_authenticated = True

client = APIClient()
r = client.post("/books/", {"title": "Dune", "pages": 412}, format="json")
print(r.status_code, r.json()["detail"])
client.force_authenticate(user=Member())
r = client.post("/books/", {"title": "Dune", "pages": 412}, format="json")
print(r.status_code, r.json())
print(APIClient().get("/books/").json())
```

```output
403 Authentication credentials were not provided.
201 {'id': 1, 'title': 'Dune', 'pages': 412}
[{'id': 1, 'title': 'Dune', 'pages': 412}]
```

== fail
**1. AssertionError: You cannot call `.save()` on a serializer with invalid data.**

Cause: `save()` was called although `is_valid()` returned False and the result was ignored.

Fix: Write `serializer.is_valid(raise_exception=True)` so invalid input produces a 400 response and execution stops.

**2. AssertionError: `basename` argument not specified, and could not automatically determine the name from the viewset, as it does not have a `.queryset` attribute.**

Cause: The viewset only defines `get_queryset()`, so the router cannot derive route names.

Fix: Pass `router.register("books", BookViewSet, basename="book")`.

**3. TypeError: Object of type Book is not JSON serializable**

Cause: A model instance was placed directly into a `Response`.

Fix: Return `BookSerializer(book).data`, or `BookSerializer(books, many=True).data` for several.

**4. A list endpoint gets slower as data grows**

Cause: No pagination, and a nested serializer reads a relation for each row.

Fix: Configure `DEFAULT_PAGINATION_CLASS` with a `PAGE_SIZE`, and add `select_related` or `prefetch_related` in `get_queryset()`.

== practice
Build an orders API where `owner` is read-only and set in `perform_create` from `request.user`, and `get_queryset` returns only the caller's orders. Write requests as two users. It works when a client that sends `"owner": 2` in the body still creates an order owned by itself, and fetching the other user's order id returns 404.

== real
API teams set project-wide defaults in `REST_FRAMEWORK` (authentication, `IsAuthenticated`, pagination, throttle rates) and loosen them per view, so a forgotten setting fails closed. Serializers are often split into read and write versions once nesting appears. Versioning is handled with a URL prefix or header, and a schema package such as drf-spectacular publishes an OpenAPI document from the same classes. Object-level rules go in `has_object_permission`, which DRF calls from `get_object()` and not for list queries, which is why list filtering still belongs in the queryset.

== quiz
? When is `serializer.validated_data` available?
+ After `is_valid()` has run successfully
- As soon as `data=` is passed to the constructor
- Only after `save()`
- Whenever an instance is passed
= Validation produces it; before that there is nothing checked to read.

? A client adds `"is_admin": true` to a payload, and the serializer does not declare that field. What happens?
+ It is ignored and never reaches `validated_data`
- It is saved onto the model
- The request is rejected with 400 by default
- DRF raises a server error
= Only declared fields are read from the input.

? Why is filtering in `get_queryset` needed even with `has_object_permission`?
+ Object permission checks are not applied to every row of a list response
- `has_object_permission` runs only for POST
- Querysets are evaluated before authentication
- Routers bypass permission classes
= The hook runs when a single object is fetched through `get_object()`.

? Which status fits a successful `create` action?
+ 201
- 200 with no body
- 204
- 302
= A new resource was created and its representation is returned.

? Where should "end date must be after start date" be validated?
+ In the serializer's `validate()` method, which sees all fields
- In `validate_start_date` alone
- In the URL pattern
- In the renderer
= Rules that span fields belong in object-level validation.

@@ 5 Celery and async tasks
== why
A request should answer quickly. Sending mail, building a PDF, resizing images or calling a slow partner API can take seconds and can fail for reasons unrelated to the user. If that work happens inside the view, the user waits, a worker process is tied up, and a timeout loses the work entirely.

A task queue separates **asking** for work from **doing** it. The web process writes a small message describing the job and returns. Separate worker processes read messages and run them, with retries when something temporary goes wrong. **Celery** is the queue system most Django projects use; it needs a message **broker** such as RabbitMQ or Redis to hold the messages.

== inside
`resize.delay(42)` does not run `resize`. It serialises the task's registered name and arguments, JSON by default, and publishes that message to a queue on the broker. A worker that imported the same code looks up the name in its task registry and calls the function with the decoded arguments.

The broker removes a message once it is **acknowledged**. By default Celery acknowledges just before running the task, so a worker killed halfway loses it. Setting `acks_late=True` acknowledges afterwards, which means a crash causes redelivery. Either way you choose between "maybe not at all" and "maybe more than once". Nobody gives you exactly once for free, so tasks that matter must be **idempotent**: running them twice has the same effect as running them once.

Timing is the other trap. If a view creates a row and queues a task inside a database transaction, a fast worker can receive the message before the commit and find nothing. `transaction.on_commit` delays the publish until the data is visible.

A basic setup, which needs Celery and a broker and therefore is shown without output, looks like this:

```python
from celery import shared_task

@shared_task(bind=True, autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=5)
def send_receipt(self, order_id):
    order = Order.objects.get(pk=order_id)
    mailer.send(order.email, order.total)
```

| Setting or call | Meaning |
|---|---|
| `delay(a, b)` | publish with these arguments |
| `apply_async(countdown=60)` | publish, to run no earlier than in 60 seconds |
| `acks_late=True` | acknowledge after success or failure |
| `retry_backoff=True` | wait exponentially longer between retries |
| `celery beat` | a scheduler process that publishes periodic tasks |

> **Note:** A result backend is separate from the broker. Without one you cannot read return values, and most fire-and-forget tasks do not need it.

== diagram
type: flow
title: Life of a background job
- View: commits the order and registers a publish for after commit.
- Broker: holds a JSON message with task name and arguments.
- Worker: receives the message and finds the function by name.
- Task: reloads fresh data by id and does the slow work.
- Outcome: acknowledge on success, or republish with a delay on failure.

== examples
### Publishing only after commit
This is plain Django and shows the order of events that protects the worker.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import transaction

published = []

def place_order(order_id, fail):
    with transaction.atomic():
        transaction.on_commit(lambda: published.append(order_id))
        print("inside:", published)
        if fail:
            raise RuntimeError("payment declined")

place_order(1, fail=False)
print("after commit:", published)
try:
    place_order(2, fail=True)
except RuntimeError as exc:
    print("rolled back:", exc)
print("queue:", published)
```

```output
inside: []
after commit: [1]
inside: [1]
rolled back: payment declined
queue: [1]
```

### Retries and idempotency by hand
A Redis list stands in for the broker. The job fails once, is requeued, and a duplicate delivery is ignored.

```python
import json
import redis

r = redis.Redis(decode_responses=True)
r.flushdb()
attempts = {}

def send_receipt(order_id):
    attempts[order_id] = attempts.get(order_id, 0) + 1
    if attempts[order_id] == 1:
        raise ConnectionError("mail server busy")
    if not r.set(f"sent:{order_id}", 1, nx=True):
        return "duplicate skipped"
    return "sent"

for message in ({"id": 7}, {"id": 7}):
    r.rpush("jobs", json.dumps(message))

while (raw := r.lpop("jobs")) is not None:
    order_id = json.loads(raw)["id"]
    try:
        print(order_id, send_receipt(order_id))
    except ConnectionError as exc:
        print(order_id, "retry:", exc)
        r.rpush("jobs", raw)
```

```output
7 retry: mail server busy
7 sent
7 duplicate skipped
```

The marker is set before a real send would happen, so a crash between the two loses that mail; where that matters, pass an idempotency key to the provider instead.

== fail
**1. Received unregistered task of type 'shop.tasks.send_receipt'.**

Cause: The worker has not imported the module that defines the task, or it is running older code than the web process.

Fix: Enable `app.autodiscover_tasks()`, check the app is installed, and restart workers on every deploy.

**2. kombu.exceptions.EncodeError: Object of type Order is not JSON serializable**

Cause: A model instance was passed as a task argument.

Fix: Pass `order.pk` and load the row inside the task, which also gives the task current data.

**3. Order.DoesNotExist raised in the worker, although the row is there afterwards**

Cause: The task was published before the surrounding transaction committed.

Fix: Wrap the publish as `transaction.on_commit(lambda: send_receipt.delay(order.pk))`.

**4. Customers receive the same email twice**

Cause: The task was redelivered after a worker died, or with a Redis broker it ran longer than the visibility timeout and was handed to another worker.

Fix: Record completion with a unique key or database constraint, and set the visibility timeout above your longest task.

== practice
Add a Celery task that marks an order as receipted, using a `receipt_sent_at` column updated with `filter(pk=..., receipt_sent_at__isnull=True).update(...)`. Call the task twice for one order. You are done when the second call updates zero rows and sends nothing, and killing the worker during a `time.sleep` with `acks_late` on leads to the task running again after restart.

== real
Teams run several queues so that a flood of slow reports cannot delay password reset mail, and give each queue its own workers and concurrency. They set `task_time_limit` to stop hung calls, log the task id with every line, and watch queue length and oldest message age, which reveal trouble earlier than error counts. Tasks that exhaust their retries are recorded somewhere a person will look. Exactly one `beat` process runs; two would publish every scheduled job twice.

== quiz
? What does `delay()` do in the web process?
+ Serialises the call and publishes it to the broker
- Runs the function in a background thread
- Runs the function after the response is returned
- Writes the function's source code to a queue
= Execution happens in a separate worker process that already has the code.

? Why pass a primary key instead of the object?
+ The message must be serialisable and the worker should read current data
- Workers cannot import Django models
- Brokers only accept integers
- It makes the task run synchronously
= An object snapshot could be stale by the time it is processed.

? With `acks_late=True`, a worker is killed mid-task. What follows?
+ The message can be delivered again, so the task must tolerate a repeat
- The message is gone for good
- The half-done database work is always rolled back by Celery
- The broker runs the task itself
= Late acknowledgement trades possible loss for possible duplication.

? A task sometimes cannot find a row the view just created. What is the fix?
+ Publish the task from `transaction.on_commit`
- Add `time.sleep(1)` at the top of the task
- Disable the database transaction log
- Use a larger broker
= The worker must not see the message before the data is committed.

? Which signal best shows workers are falling behind?
+ The age of the oldest waiting message keeps rising
- The web server returns 201
- The number of registered task names
- The size of the Django settings module
= A growing wait means arrivals exceed processing capacity.

@@ 6 Caching and sessions
== why
Some work is repeated far more often than its answer changes: a homepage query, a permission lookup, a rendered fragment. A **cache** keeps the result in fast storage so the next request can skip the work. A **session** solves a different problem that uses similar storage: HTTP has no memory, so the server needs somewhere to keep per-visitor data between requests.

Both can go wrong quietly. A cache can serve old or, worse, another user's data. A session store can grow without limit or lose everyone's login on restart. Knowing what is stored where prevents both.

== inside
Django's cache API is a small key-value interface (`get`, `set`, `add`, `incr`, `delete`) with interchangeable backends: local memory, database, files, Memcached and Redis. The key you write is not the key stored. By default Django builds `prefix:version:key`, which lets two projects share a server and lets you invalidate a whole family of entries by bumping the version. Values are pickled, so an entry written by old code may fail to load after a class changes.

Every entry has a timeout; the default is 300 seconds, `None` means never expire and `0` expires immediately. `add` writes only if the key is absent, which makes it usable as a simple lock against many requests recomputing the same value at once.

For sessions, the browser holds a cookie named `sessionid`. With the default database backend it contains only a random key and the data lives in `django_session`. `request.session` is loaded on first access and saved at the end of the response **only if marked modified**. Assigning a key marks it; mutating a nested list does not.

| Session backend | Where the data lives | Trade-off |
|---|---|---|
| `db` | a database table | durable, one query per request |
| `cache` | the cache server | fast, lost if evicted |
| `cached_db` | cache with database behind it | fast reads and durable |
| `signed_cookies` | the browser | no server store, readable by the user |

> **Warning:** The local-memory cache is private to each process. With four workers you have four caches, and deleting a key in one leaves stale copies in the other three.

== diagram
type: flow
title: Cache-aside read and write
- Request: asks for the data under a key that includes its owner.
- Cache get: a hit returns immediately.
- Database: a miss runs the real query.
- Cache set: the result is stored with a timeout.
- Write path: changing the data deletes or re-versions the key.

== examples
### Keys, misses and counters
The loader function runs only on a miss, and deleting the key forces it again.

```python
import django
from django.conf import settings
settings.configure(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                       "KEY_PREFIX": "shop"}})
django.setup()
from django.core.cache import cache

def load_stats():
    print("running query")
    return {"books": 3}

for _ in range(2):
    print(cache.get_or_set("stats", load_stats, 60))
cache.delete("stats")
print(cache.get_or_set("stats", load_stats, 60))

print(cache.make_key("stats"))
print(cache.add("lock", 1), cache.add("lock", 1))
cache.set("views", 0)
cache.incr("views", 5)
print(cache.get("views"), cache.get("nothing", "default"))
```

```output
running query
{'books': 3}
{'books': 3}
running query
{'books': 3}
shop:1:stats
True False
5 default
```

### The session that does not save
Appending to a list inside the session is invisible to Django until you say so.

```python
import django
from django.conf import settings
settings.configure(SECRET_KEY="lesson", ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
    SESSION_ENGINE="django.contrib.sessions.backends.cache",
    MIDDLEWARE=["django.contrib.sessions.middleware.SessionMiddleware"])
django.setup()
from django.http import JsonResponse
from django.test import Client
from django.urls import path

def add(request, item):
    cart = request.session.setdefault("cart", [])
    cart.append(item)
    if request.GET.get("mark"):
        request.session.modified = True
    return JsonResponse({"cart": cart})

urlpatterns = [path("add/<str:item>/", add)]

for mark in ("", "?mark=1"):
    client = Client()
    for item in ("pen", "ink", "pad"):
        r = client.get(f"/add/{item}/{mark}")
    print(r.json())
```

```output
{'cart': ['pen', 'pad']}
{'cart': ['pen', 'ink', 'pad']}
```

In the first run, `setdefault` saved the list when the key was new, and the second append was never written.

== fail
**1. A visitor sees another user's name or basket**

Cause: A per-user page or fragment was cached under a key that does not identify the user.

Fix: Include the user id in the key, or do not cache that view. For `cache_page`, add `vary_on_cookie` and keep private responses marked `private`.

**2. TypeError: Object of type datetime is not JSON serializable**

Cause: The default session serializer is JSON and a `datetime` was stored in `request.session`.

Fix: Store `value.isoformat()` and parse it when reading.

**3. Updates appear on some refreshes and not others**

Cause: Each process has its own local-memory cache and only one of them was invalidated.

Fix: Use a shared backend such as `django.core.cache.backends.redis.RedisCache` in production.

**4. The django_session table grows without limit**

Cause: Expired rows are not removed automatically by the database backend.

Fix: Schedule `python manage.py clearsessions` daily.

== practice
Cache the result of an expensive book-count query for each author under `author:<id>:count`, and delete that key in a `post_save` and `post_delete` handler. Measure with `CaptureQueriesContext`. It is correct when a second read issues no query, adding a book makes the next read show the new number, and another author's key is untouched.

== real
Sites layer their caching: a CDN for public pages, a shared Redis for computed data, and per-request memoisation for repeated lookups. Invalidation is chosen on purpose, either short timeouts where slight staleness is acceptable or version keys bumped on write where it is not. To avoid a stampede when a popular key expires, one request takes a lock with `add` and recomputes while others serve the previous copy. Session cookies are set with `SESSION_COOKIE_SECURE` and `HttpOnly`, and `login()` rotates the session key to block fixation.

== quiz
? Why can `cache.get` in one worker miss a value another worker just set with `LocMemCache`?
+ Each process keeps its own separate memory
- The key prefix changes on every request
- Values expire when read by another thread
- Local memory only stores strings
= Nothing is shared between processes with that backend.

? You append to a list already stored in the session and the change vanishes. Why?
+ The session was not marked modified, so it was not saved
- Lists cannot be stored in sessions
- The cookie is too small
- Sessions are read-only after login
= Django detects assignment to session keys, not mutation of nested objects.

? What does the database session cookie contain?
+ A random session key that points at a server-side row
- The serialised session data
- The user's password hash
- The CSRF token only
= Data stays on the server with that backend.

? Which call writes only when the key does not already exist?
+ `cache.add`
- `cache.set`
- `cache.touch`
- `cache.incr`
= That property makes it a basic lock.

? What is wrong with caching an account page under the key `"account"`?
+ Every user would share one entry and see whoever was cached first
- Keys must contain a timeout in their name
- Django rejects keys shorter than ten characters
- Nothing, the session separates cache entries automatically
= The cache knows nothing about users unless the key says so.

@@ 7 Testing and fixtures
== why
A Django change can break a page you did not open: a renamed field, a new required column, a permission rule. Automated tests run those paths for you in seconds. They also let you refactor, because the test states what behaviour must survive.

Useful tests need data, and the data must be **isolated**: one test must not depend on rows left behind by another. Django's test framework handles that, along with a fake HTTP client, a throwaway database and tools for replacing settings and external services.

== inside
`manage.py test` creates a new database (named with a `test_` prefix on servers, in memory for SQLite), applies migrations, runs tests and destroys it.

`TestCase` wraps the whole class in one transaction and each test method in a savepoint inside it. `setUpTestData` inserts rows once at class level; after every test the savepoint is rolled back, so changes disappear while the shared rows remain. Because nothing is ever committed, `on_commit` callbacks do not fire unless you use `captureOnCommitCallbacks`. `TransactionTestCase` really commits and empties the tables afterwards, which is slower and needed only for transaction behaviour. `SimpleTestCase` forbids database access altogether.

The test `Client` calls the Django request handler directly in the same process. No socket is opened, middleware and URL routing run normally, and CSRF checks are off by default. `RequestFactory` is lower level: it builds a request object you pass to a view yourself, skipping routing and middleware.

A **fixture** in Django's sense is a data file (JSON or YAML) loaded by `loaddata` or the `fixtures` class attribute. Factory functions are usually easier to maintain, since a file must be edited whenever the schema changes.

| Class | Database | Isolation method |
|---|---|---|
| `SimpleTestCase` | not allowed | none needed |
| `TestCase` | yes | rollback after each test |
| `TransactionTestCase` | yes | tables truncated afterwards |
| `LiveServerTestCase` | yes | real server thread for browser tests |

> **Note:** Patch a name where it is **used**, not where it is defined. If `views.py` did `from billing import charge`, patch `shop.views.charge`.

== diagram
type: layers
title: Isolation inside a TestCase
- Test database: created from migrations for the whole run.
- Class transaction: opened before `setUpTestData`.
- Shared rows: inserted once and visible to each method.
- Method savepoint: wraps a single test.
- Rollback: the savepoint is undone before the next method.

== examples
### Rollback between tests
Both tests add a row, yet each starts from the single shared one.

```python
import io
import unittest
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import connection, models
from django.test import TestCase

class Book(models.Model):
    title = models.CharField(max_length=100)
    class Meta:
        app_label = "shop"

with connection.schema_editor() as editor:
    editor.create_model(Book)

class BookTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Book.objects.create(title="shared")

    def test_a(self):
        Book.objects.create(title="from a")
        self.assertEqual(Book.objects.count(), 2)

    def test_b(self):
        self.assertEqual(Book.objects.count(), 1)
        with self.assertNumQueries(1):
            list(Book.objects.all())

suite = unittest.defaultTestLoader.loadTestsFromTestCase(BookTests)
result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
print(result.testsRun, "tests,", len(result.failures), "failures,", len(result.errors), "errors")
print("rows left:", Book.objects.count())
```

```output
2 tests, 0 failures, 0 errors
rows left: 0
```

### Faking an external charge
A view is called with `RequestFactory` while the payment function is replaced.

```python
from unittest import mock
import django
from django.conf import settings
settings.configure(PAYMENTS_ENABLED=True)
django.setup()
from django.http import HttpResponse
from django.test import RequestFactory, override_settings

def charge(amount):
    raise RuntimeError("real network call")

def pay(request):
    if not settings.PAYMENTS_ENABLED:
        return HttpResponse("disabled", status=503)
    return HttpResponse(charge(int(request.POST["amount"])))

request = RequestFactory().post("/pay/", {"amount": "25"})
with mock.patch(f"{__name__}.charge", return_value="paid") as fake:
    response = pay(request)
    print(response.status_code, response.content.decode())
    print(fake.call_args)
with override_settings(PAYMENTS_ENABLED=False):
    print(pay(request).status_code)
print(settings.PAYMENTS_ENABLED)
```

```output
200 paid
call(25)
503
True
```

== fail
**1. django.test.testcases.DatabaseOperationForbidden: Database queries to 'default' are not allowed in SimpleTestCase subclasses.**

Cause: A test that was assumed to be pure logic touches the ORM.

Fix: Change the base class to `TestCase`, or remove the database dependency from the code under test.

**2. RuntimeError: Database access not allowed, use the "django_db" mark, or the "db" or "transactional_db" fixtures to enable it.**

Cause: The test runs under pytest-django, which blocks database access unless requested.

Fix: Decorate with `@pytest.mark.django_db` or take the `db` fixture.

**3. A task or email queued with on_commit never happens in a test**

Cause: `TestCase` never commits, so the callback stays pending.

Fix: Use `with self.captureOnCommitCallbacks(execute=True):` around the action.

**4. A mock is installed but the real function still runs**

Cause: The patch targets the module that defines the function, while the caller holds its own imported reference.

Fix: Patch the name in the calling module.

== practice
Write tests for a book detail view: 200 with the title, 404 for a missing id, and a query budget with `assertNumQueries`. Then deliberately add a per-row relation lookup to the template. The exercise is complete when the budget test fails and names both query counts, and passes again after you add `select_related`.

== real
Continuous integration runs the suite against the same database engine as production, because SQLite accepts things PostgreSQL rejects, such as over-long strings. `--parallel` spreads test classes across processes. Network calls are blocked or faked so a partner outage cannot fail the build. Teams keep most tests at the level of requests against the client, which survive refactoring better than tests of private helpers, and add a `makemigrations --check --dry-run` step that fails when someone changed a model without committing a migration.

== quiz
? How does `TestCase` remove the rows one test created?
+ It rolls back a savepoint around the test
- It deletes every table and migrates again
- It deletes rows by their primary keys
- It restarts the Python process
= Rollback is far cheaper than recreating or truncating.

? Why might an `on_commit` callback not run in a normal test?
+ The test's transaction is never committed
- Callbacks are disabled when DEBUG is off
- The test client runs in another thread
- `on_commit` requires Celery
= Use the capture helper to execute them.

? What does `RequestFactory` skip that the test client includes?
+ URL routing and middleware
- The view function itself
- Form parsing
- Response objects
= You call the view directly with a constructed request.

? Which command catches a model change with no migration file?
+ `makemigrations --check --dry-run`
- `migrate --fake`
- `test --keepdb`
- `showmigrations`
= It exits with a non-zero status when changes are detected.

? `views.py` contains `from billing import charge`. What should be patched when testing a view?
+ `shop.views.charge`
- `billing.charge`
- `django.views.charge`
- `builtins.charge`
= The view looks the name up in its own module.

@@ 8 Security hardening
== why
A web application accepts input from anyone on the internet, and some of them are probing it. The classic attacks are well understood: **SQL injection** (input becomes part of a query), **cross-site scripting** (input becomes script in another user's page), **cross-site request forgery** (another site makes your user's browser submit a request) and **clickjacking** (your page is hidden inside a frame).

Django defends against each by default. Hardening is mostly about not switching those defences off, and turning on the production settings that cannot be defaults because they would break local development.

== inside
The ORM sends SQL text and values separately, so a value can never change the structure of the statement. That protection ends where you build SQL text yourself with f-strings in `raw()`, `extra()` or a cursor.

CSRF protection relies on something a foreign site cannot do: read your cookies or pages. Django sets a `csrftoken` cookie holding a secret. Forms include a masked copy of it, or JavaScript sends it in the `X-CSRFToken` header. For unsafe methods the middleware requires the submitted token to match the cookie's secret, and on HTTPS also checks the `Origin` or `Referer`. An attacker's page can cause the browser to send the cookie, but cannot learn what to put in the form.

`SECRET_KEY` signs sessions, password reset links and other tokens. Anyone who holds it can forge them. `SECRET_KEY_FALLBACKS` lets you rotate it without invalidating everything at once.

`python manage.py check --deploy` inspects settings and lists what is still unsafe.

| Setting | Protects against |
|---|---|
| `DEBUG = False` | tracebacks and settings shown to visitors |
| `ALLOWED_HOSTS` | forged Host headers in generated links |
| `SECURE_SSL_REDIRECT` | plain-text connections |
| `SECURE_HSTS_SECONDS` | downgrade on later visits |
| `SESSION_COOKIE_SECURE` | cookie sent over HTTP |
| `X_FRAME_OPTIONS` | framing by other sites |

> **Warning:** HSTS is remembered by browsers for the whole duration you send. Start with a small value and raise it once every subdomain involved serves HTTPS correctly.

== diagram
type: map
title: Attacks and the Django defence for each
center: Django request handling
- SQL injection: parameters travel apart from the SQL text.
- Script injection: templates escape variables by default.
- Request forgery: unsafe methods need a token matching the cookie.
- Clickjacking: a frame-options header forbids embedding.
- Transport: redirects, HSTS and secure cookies keep traffic on HTTPS.

== examples
### Injection through a hand-built query
The same hostile input is passed both ways.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.db import connection

with connection.cursor() as cur:
    cur.execute("CREATE TABLE account (name text)")
    cur.execute("INSERT INTO account VALUES ('ana'), ('ben')")
    hostile = "x' OR '1'='1"
    cur.execute(f"SELECT name FROM account WHERE name = '{hostile}' ORDER BY name")
    print("glued:", cur.fetchall())
    cur.execute("SELECT name FROM account WHERE name = %s ORDER BY name", [hostile])
    print("parameter:", cur.fetchall())
```

```output
glued: [('ana',), ('ben',)]
parameter: []
```

### CSRF rejection and acceptance
The client is told to enforce the check, then supplies the token the way a frontend would.

```python
import django
from django.conf import settings
settings.configure(SECRET_KEY="lesson-only-secret", ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
    MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware",
                "django.middleware.clickjacking.XFrameOptionsMiddleware"])
django.setup()
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.test import Client
from django.urls import path

def token(request):
    return HttpResponse(get_token(request))

def transfer(request):
    return HttpResponse("moved")

urlpatterns = [path("token/", token), path("transfer/", transfer)]

client = Client(enforce_csrf_checks=True)
print("no token:", client.post("/transfer/").status_code)
value = client.get("/token/").content.decode()
r = client.post("/transfer/", HTTP_X_CSRFTOKEN=value)
print("with token:", r.status_code, r.content.decode())
print(r.headers["X-Frame-Options"])
```

```output
no token: 403
with token: 200 moved
DENY
```

== fail
**1. Forbidden (403) CSRF verification failed. Request aborted.**

Cause: A POST form lacks `{% csrf_token %}`, or a fetch call does not send the header. Behind a proxy it can also be an origin that does not match.

Fix: Add the tag or header. For a legitimate cross-origin frontend, list it in `CSRF_TRUSTED_ORIGINS` with its scheme. Do not reach for `@csrf_exempt`.

**2. Invalid HTTP_HOST header: 'shop.example.com'. You may need to add 'shop.example.com' to ALLOWED_HOSTS.**

Cause: The domain serving the request is not listed.

Fix: Add the exact host names you serve. Avoid `"*"` unless something in front already validates the header.

**3. ERR_TOO_MANY_REDIRECTS after enabling SECURE_SSL_REDIRECT**

Cause: TLS ends at a proxy that talks plain HTTP to Django, so every request looks insecure and is redirected again.

Fix: Set `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`, only if the proxy overwrites that header on every request.

**4. The secret key is found in the Git history**

Cause: It was written into `settings.py`.

Fix: Read it from the environment or a secret manager, rotate it, and keep the old one in `SECRET_KEY_FALLBACKS` only if it was not exposed.

== practice
Take a project and run `python manage.py check --deploy` with production settings. Resolve each warning or write one line explaining why it does not apply. Then add a search view and try `' OR 1=1 --` as input. Success is a clean check, an empty search result for that string and a `curl -I` response showing the security headers.

== real
Hardening is layered. A proxy or load balancer terminates TLS and limits request size, the application enforces permissions, and dependency scanning watches for published vulnerabilities in Django and its packages, which receive regular security releases worth applying promptly. A Content Security Policy limits what injected script could do even if escaping were missed. Login and password reset endpoints are rate limited, user uploads are stored and served from a separate domain, and logs are checked to ensure tokens and passwords are not written into them.

== quiz
? Why can another website not forge a valid POST despite the browser sending your cookies?
+ It cannot read the token value it would need to submit
- Browsers never send cookies across sites
- Django rejects all POSTs from browsers
- The cookie is encrypted with the password
= The check needs a matching value in the request itself.

? Which code is open to SQL injection?
+ `cursor.execute(f"SELECT * FROM t WHERE n = '{name}'")`
- `Book.objects.filter(title=name)`
- `cursor.execute("SELECT * FROM t WHERE n = %s", [name])`
- `Book.objects.get(pk=pk)`
= Only the f-string makes input part of the statement.

? What is the risk of leaking `SECRET_KEY`?
+ Signed data such as reset tokens could be forged
- The database password becomes public
- Templates stop escaping
- Migrations can be replayed by anyone
= Signatures prove origin only while the key is private.

? Why is HSTS rolled out with a short duration first?
+ Browsers enforce it until it expires, even if HTTPS breaks
- Django ignores large values
- It disables cookies immediately
- Proxies cache it for ever
= A mistake cannot be withdrawn from browsers that already stored it.

? When is setting `SECURE_PROXY_SSL_HEADER` safe?
+ When a trusted proxy always sets or strips that header itself
- Whenever the site uses HTTP
- When `DEBUG` is True
- Only when no proxy exists
= Otherwise a client could claim its plain request was secure.

@@ 9 Deployment and scaling
== why
`runserver` is built for development: it reloads on file changes, shows tracebacks and has had no security or performance hardening. Production needs a server that runs several workers, restarts them when they fail, and sits behind something that handles TLS, slow clients and static files.

Scaling then means adding capacity without rewriting. That is possible only if the application processes keep no state of their own, so that any one of them can serve any request.

== inside
Django exposes a single callable for servers. Under **WSGI** it is a function taking an environment dictionary and returning the response body; Gunicorn or uWSGI call it, one request per worker or thread at a time. Under **ASGI** it is an async callable that Uvicorn or Daphne drive, which lets long waits share one process, provided the code on the path is actually async.

A typical chain is: load balancer, then reverse proxy, then the application server, then database and cache. `collectstatic` copies every static file into `STATIC_ROOT` so that the proxy, a CDN or WhiteNoise can serve them without running Django code.

Capacity has a simple ceiling. With synchronous workers, requests in progress at once equal processes multiplied by threads. Each of those may hold a database connection. `CONN_MAX_AGE` keeps connections open between requests; without care, many instances exhaust the database's connection limit, which is why PostgreSQL deployments often add a pooler such as PgBouncer.

A common start command, not runnable here because it needs Gunicorn, is:

```bash
gunicorn mysite.wsgi:application --workers 4 --threads 2 --timeout 30 --bind 0.0.0.0:8000
```

| Bottleneck | Symptom | Usual remedy |
|---|---|---|
| Workers busy | requests queue at the proxy | more instances or async for I/O |
| Database CPU | slow queries under load | indexes, caching, read replica |
| Connections | connection refused errors | pooler, shorter max age |
| Memory | workers killed by the system | find leaks, recycle with `--max-requests` |

> **Note:** Files saved to local disk exist on one instance only. Put uploads in object storage before adding a second server.

== diagram
type: flow
title: Production request path
- Load balancer: terminates TLS and picks a healthy instance.
- Reverse proxy: serves static files and buffers slow clients.
- Application server: hands the request to a free worker.
- Django: runs middleware and the view.
- Data stores: database, cache and object storage hold all state.

== examples
### Calling the WSGI entry point
This is what an application server does, and it shows `ALLOWED_HOSTS` rejecting an unknown host. The check happens when something reads the host, here `CommonMiddleware`.

```python
from wsgiref.util import setup_testing_defaults
import django
from django.conf import settings
settings.configure(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"], DEBUG=False,
                   MIDDLEWARE=["django.middleware.common.CommonMiddleware"])
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
from django.http import HttpResponse
from django.urls import path

urlpatterns = [path("healthz", lambda request: HttpResponse("ok"))]

def call(host):
    environ = {"PATH_INFO": "/healthz"}
    setup_testing_defaults(environ)
    environ["HTTP_HOST"] = host
    seen = []
    body = b"".join(application(environ, lambda status, headers: seen.append(status)))
    return seen[0], body[:2]

print(call("testserver"))
print(call("evil.example")[0])
```

```output
('200 OK', b'ok')
400 Bad Request
```

### Asking Django what is not production ready
The deployment checks can be run from code; only three of the identifiers are picked out here.

```python
import django
from django.conf import settings
settings.configure(DEBUG=True, ROOT_URLCONF=__name__,
                   MIDDLEWARE=["django.middleware.security.SecurityMiddleware"])
django.setup()
from django.core.checks import run_checks

urlpatterns = []
found = {message.id for message in run_checks(include_deployment_checks=True)}
for check_id, meaning in [("security.W004", "HSTS not set"),
                          ("security.W008", "no HTTPS redirect"),
                          ("security.W018", "DEBUG is on")]:
    print(check_id, check_id in found, meaning)
```

```output
security.W004 True HSTS not set
security.W008 True no HTTPS redirect
security.W018 True DEBUG is on
```

== fail
**1. CommandError: You must set settings.ALLOWED_HOSTS if DEBUG is False.**

Cause: Debug was turned off without listing the served domains.

Fix: Set `ALLOWED_HOSTS` from the environment for each deployment.

**2. The site works but has no CSS in production**

Cause: With `DEBUG=False`, Django no longer serves static files.

Fix: Run `collectstatic` during the build and serve `STATIC_ROOT` through the proxy, a CDN or WhiteNoise.

**3. [CRITICAL] WORKER TIMEOUT**

Cause: A Gunicorn worker did not respond within `--timeout`, usually blocked on a slow query or an outbound call with no timeout.

Fix: Give outbound calls their own timeouts, move long work to a queue and fix the query. Raising the limit only hides it.

**4. django.db.utils.OperationalError: FATAL: sorry, too many clients already**

Cause: Instances times workers times threads exceeds what PostgreSQL allows.

Fix: Do that multiplication before scaling out, lower concurrency or add PgBouncer.

== practice
Run a project under Gunicorn with `DEBUG=False` behind Nginx. Add `/healthz` that checks the database with `SELECT 1`. It is finished when static files load through Nginx, stopping the database turns the health check into a 503, and restarting one application container while a loop of requests runs produces no failed responses with two instances behind the proxy.

== real
Releases build one image, run `check --deploy` and `collectstatic` in the pipeline, apply migrations as a separate one-off job and then roll instances gradually, sending traffic only to those whose readiness probe passes. On shutdown a process receives `SIGTERM` and finishes in-flight requests before exiting. Autoscaling keys on request latency or queue depth more often than CPU, since I/O-bound Django workers can be fully occupied while the processor is idle.

== quiz
? Why must application instances be stateless to scale horizontally?
+ Any instance may receive the next request from the same user
- WSGI forbids global variables
- Load balancers only forward GET requests
- Stateful code cannot be containerised at all
= Data held in one process is invisible to the others.

? What is the role of `collectstatic`?
+ Gather static files into one directory for a server or CDN
- Compile templates to Python
- Upload user media
- Apply database migrations
= Serving them then does not involve views.

? Three instances each run 4 processes with 5 threads and persistent connections. How many database connections may be needed?
+ 60
- 12
- 20
- 3
= Instances times processes times threads gives the concurrent holders.

? CPU is low while requests queue. What is likely?
+ Workers are all blocked waiting on I/O
- The CPU is too slow
- Static files are too large
- DEBUG must be enabled
= A blocked synchronous worker cannot take another request.

? Why run migrations as a separate step and not in every instance's startup?
+ Several instances would attempt the same schema change at once
- Migrations cannot run in containers
- Django deletes them after one use
- It makes static files unavailable
= One controlled run avoids races and gives a clear failure point.

@@ 10 Enterprise Django ops
== why
Once a Django service matters to a business, the hard problems are operational. Someone needs to find why one customer's request failed, fix a million rows without taking the site down, run a one-off repair safely, and prove which version was live at a given moment.

The tools for this are ordinary: structured logs with a request identifier, management commands, batched data changes, health endpoints and feature flags. What makes them "enterprise" is consistency. Every service does them the same way, so that a person woken at night does not have to learn a new convention first.

== inside
Django logging is standard Python `logging` configured from the `LOGGING` dictionary. A logger passes a record to handlers; a **filter** can add fields to the record on the way. To attach a request id to every line, middleware stores it in a `contextvars.ContextVar` and a filter copies it onto each record. A context variable is isolated per thread and per async task, so concurrent requests do not overwrite each other, which a plain global would.

A **management command** is a module under `<app>/management/commands/` with a `Command` class. `call_command` and `manage.py` both use it, which gives operational scripts argument parsing, settings and tests for free.

Large data changes are done in **batches** walking the primary key: select the next few hundred ids greater than the last one handled, update them, commit, repeat. Each transaction is short, so locks are held briefly, and the job can resume after an interruption. Updating with `OFFSET` while changing the filtered column silently skips rows.

| Need | Django tool |
|---|---|
| Find one request's logs | middleware plus logging filter |
| Repeatable repair | management command with `--dry-run` |
| Change millions of rows | keyset batches, short transactions |
| Turn a feature off quickly | a flag read at request time |
| Know whether to send traffic | readiness endpoint |

> **Warning:** A command that changes data should default to reporting what it would do, and require an explicit switch to write. Running it in the wrong environment then costs nothing.

== diagram
type: layers
title: What an operable Django service provides
- Identity: every request and log line carries one correlation id.
- Visibility: errors are grouped and latency is measured per route.
- Control: flags and settings change behaviour without a new build.
- Repair: tested commands fix data in small, resumable steps.
- Audit: deployments and administrative actions are recorded.

== examples
### A request id on every log line
The view logs without knowing the id exists.

```python
import contextvars
import logging
import sys
import django
from django.conf import settings

request_id = contextvars.ContextVar("request_id", default="-")

class AddRequestId(logging.Filter):
    def filter(self, record):
        record.request_id = request_id.get()
        return True

def tag(get_response):
    def middleware(request):
        token = request_id.set(request.headers.get("X-Request-ID", "none"))
        try:
            response = get_response(request)
            response["X-Request-ID"] = request_id.get()
            return response
        finally:
            request_id.reset(token)
    return middleware

settings.configure(ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"], MIDDLEWARE=["__main__.tag"])
django.setup()
from django.http import HttpResponse
from django.test import Client
from django.urls import path

handler = logging.StreamHandler(sys.stdout)
handler.addFilter(AddRequestId())
handler.setFormatter(logging.Formatter("%(levelname)s rid=%(request_id)s %(message)s"))
log = logging.getLogger("shop")
log.addHandler(handler)
log.setLevel(logging.INFO)

def checkout(request):
    log.info("checkout started")
    return HttpResponse("ok")

urlpatterns = [path("checkout", checkout)]
r = Client().get("/checkout", headers={"X-Request-ID": "abc123"})
log.info("outside request")
print(r.headers["X-Request-ID"])
```

```output
INFO rid=abc123 checkout started
INFO rid=- outside request
abc123
```

### A resumable backfill command with a dry run
Rows are walked by primary key in groups of two.

```python
import django
from django.conf import settings
settings.configure(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
django.setup()
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection, models

class User(models.Model):
    email = models.CharField(max_length=100)
    class Meta:
        app_label = "accounts"

with connection.schema_editor() as editor:
    editor.create_model(User)
for e in ["A@X.IO", "b@x.io", "C@X.IO", "D@X.IO", "e@x.io"]:
    User.objects.create(email=e)

class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--write", action="store_true")

    def handle(self, *args, write, **options):
        last, changed = 0, 0
        while batch := list(User.objects.filter(pk__gt=last).order_by("pk")[:2]):
            last = batch[-1].pk
            dirty = [u for u in batch if u.email != u.email.lower()]
            for u in dirty:
                u.email = u.email.lower()
            if write:
                User.objects.bulk_update(dirty, ["email"])
            changed += len(dirty)
            self.stdout.write(f"up to id {last}: {len(dirty)}")
        self.stdout.write(f"{'changed' if write else 'would change'} {changed}")

call_command(Command())
call_command(Command(), "--write")
call_command(Command())
```

```output
up to id 2: 1
up to id 4: 2
up to id 5: 0
would change 3
up to id 2: 1
up to id 4: 2
up to id 5: 0
changed 3
up to id 2: 0
up to id 4: 0
up to id 5: 0
would change 0
```

== fail
**1. Unknown command: 'normalise_emails'**

Cause: The file is not in `management/commands/` of an installed app.

Fix: Check the folder names and `INSTALLED_APPS`, and confirm with `python manage.py help`.

**2. A data migration locks the table and the site stalls**

Cause: One transaction updates every row and holds its locks until the end.

Fix: Move the backfill into a batched command, or mark the migration `atomic = False` and commit per batch.

**3. Log lines carry another customer's request id**

Cause: The id was kept in a module-level variable shared by threads.

Fix: Use `ContextVar` and reset it in a `finally` block.

**4. Every log message appears twice**

Cause: A handler is attached to a logger and also to an ancestor that the record propagates to.

Fix: Attach handlers at one level, or set `"propagate": False` for that logger.

== practice
Turn one manual database fix from your project into a command with `--write`, `--batch-size` and progress output, with a test calling it through `call_command`. It passes when the dry run changes nothing, interrupting a write run and starting it again completes the remainder, and a third run reports zero.

== real
Services emit JSON logs to a central store, send exceptions to an error tracker tagged with the release version, and export latency and error rates per route. Liveness and readiness are separate endpoints so that a slow database does not cause healthy processes to be restarted in a loop. Operational commands run as audited one-off jobs from the same image as the web processes, never typed into a long-lived server, and administrative actions in the admin are retained through its log entries or a dedicated audit table.

== quiz
? Why use a `ContextVar` for the request id rather than a global?
+ Concurrent requests each see their own value
- Globals cannot hold strings
- ContextVar survives process restarts
- Logging ignores globals
= It is isolated per thread and async task.

? Why walk the primary key rather than use OFFSET in a backfill that changes the filtered rows?
+ The result set shrinks and offsets would skip rows
- OFFSET is not supported by Django
- Primary keys are never indexed
- It avoids all database locks
= Remembering the last id is stable regardless of how rows change.

? What should a data-repair command do when run with no flags?
+ Report what it would change without writing
- Apply changes immediately
- Delete the affected rows first
- Ask the web server to restart
= A safe default limits the damage of a mistake.

? Why are short transactions preferred for large updates?
+ Locks are released quickly so other requests proceed
- They use no disk
- They remove the need for backups
- Django cannot commit long ones
= Long transactions block writers touching the same rows.

? A liveness probe fails whenever the database is slow, and all instances restart. What was wrong?
+ Liveness depended on an external system
- The probe ran too rarely
- Readiness should never check anything
- Restarting repairs the database
= Liveness asks whether the process is stuck; dependency health belongs in readiness.
