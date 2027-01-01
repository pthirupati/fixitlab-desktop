"""Range labs that use the web testing tool: history, repeater and intruder against modelled applications."""
from __future__ import annotations

from . import secrange_tools as tools
from . import secrange_tools_web as web
from .secrange_kit import all_of, answers, check, lab, load_yaml
from .secrange_world import hosts, world

BASE = "https://web-prod-01:443"


def _web_world(history):
    def build():
        state_world = world(hosts=hosts("web-prod-01"), scope=["web-prod-01"])
        state_world["history"] = []
        for method, path, headers, body, status, response in history:
            web.record(state_world["history"], method, BASE + path, headers, body, status, response)
        return state_world
    return build


def _probe(app, state, method, path, params=None, headers=None):
    """Grade by calling the application; a probe leaves no trace in the learner's session."""
    scratch = {"files": state["files"], "world": {"proof": [], "failures": {}}}
    return app(scratch, method, path, dict(params or {}), dict(headers or {}))


def _proved(state, mark):
    return mark in state["world"].get("proof", [])


def _mark(state, mark):
    proof = state["world"].setdefault("proof", [])
    if mark not in proof:
        proof.append(mark)


def _cookie(headers):
    value = headers.get("cookie", "")
    return value[8:] if value.startswith("session=") else ""


# ══ invoices: broken object level authorisation ══════════════════════════════════════════════════════════════════════

SESSIONS = {"s-4f1a-dana": "dana", "s-77c0-finance": "fin-agent"}
INVOICES = {"5001": ("dana", "Dana Brooks", "120.00"), "5002": ("omar", "Omar Haddad", "980.00"), "5003": ("lena", "Lena Vogt", "45.50")}
ACCESS = """\
# Who may read /invoices/<id>:  anonymous | authenticated | owner | staff | owner-or-staff
invoices: authenticated
# Who may read /invoices (the list of the signed-in user)
invoice_list: authenticated
"""


def _invoice_app(state, method, path, params, headers):
    policy, err = load_yaml(state, "access.yml")
    if policy is None:
        return 500, f"the application did not start: {err}"
    user = SESSIONS.get(_cookie(headers), "")
    staff = user == "fin-agent"
    if method == "GET" and path == "/invoices":
        if not user:
            return 401, "sign in first"
        return 200, "\n".join(f"/invoices/{i}" for i, row in INVOICES.items() if row[0] == user) or "no invoices"
    if method == "GET" and path.startswith("/invoices/"):
        row = INVOICES.get(path.rsplit("/", 1)[1])
        rule = str(policy.get("invoices", ""))
        if rule != "anonymous" and not user:
            return 401, "sign in first"
        if row is None:
            return 404, "no such invoice"
        own = row[0] == user
        allowed = {"anonymous": True, "authenticated": True, "owner": own, "staff": staff, "owner-or-staff": own or staff}.get(rule, False)
        if not allowed:
            if user and not own and not staff:
                _mark(state, "refused")
            return 403, "forbidden"
        if user and not own and not staff:
            _mark(state, "leak")
        return 200, f"customer: {row[1]}\namount: {row[2]}"
    return 404, "not found"


def _invoice_fixed(state):
    dana, fin = {"cookie": "session=s-4f1a-dana"}, {"cookie": "session=s-77c0-finance"}
    if _probe(_invoice_app, state, "GET", "/invoices/5002", headers=dana)[0] != 403:
        return False, "one customer can still read another customer's invoice"
    if _probe(_invoice_app, state, "GET", "/invoices/5001")[0] != 401:
        return False, "invoices are readable without signing in"
    if _probe(_invoice_app, state, "GET", "/invoices/5001", headers=dana)[0] != 200:
        return False, "customers can no longer read their own invoices"
    if _probe(_invoice_app, state, "GET", "/invoices/5002", headers=fin)[0] != 200:
        return False, "the finance agent can no longer open a customer's invoice"
    return True, ""


lab("cyr-web-idor-invoices",
    title="Replay one captured request and see whose invoice comes back",
    area="Web application testing", difficulty="easy", minutes=25, xp=160,
    summary="Use the request history and repeater to prove broken object level authorisation, fix the rule and retest.",
    ticket="A customer says a link in an e-mail showed someone else's invoice. Reproduce it from the captured traffic with your "
           "test session, record the other customer in report.yml, correct access.yml and replay the request.",
    hints=["`web history` lists the captured traffic. `web show 2` prints the request with its session cookie.",
           "`web repeat 2 --set path=5002` sends the same request for the next invoice number.",
           "Write the customer named in that response as other_customer in report.yml.",
           "Signing in is not enough: the invoice must belong to the caller, while finance staff still need every invoice.",
           "Set invoices: owner-or-staff in access.yml, then run `web repeat 2 --set path=5002` again and expect HTTP 403."],
    solution="Repeat the captured invoice request with another number, record the customer it leaks, set invoices to owner-or-staff and "
             "repeat the request to see it refused.",
    learn=["Object level authorisation", "Repeater testing", "Retest after a fix"], tags=["cybersecurity", "web", "idor"],
    files={"access.yml": ACCESS, "report.yml": tools.report_template([("other_customer", "the customer whose invoice you could read")])},
    tools_used=("assets",), extra_commands={"web": web.make(_invoice_app)},
    world=_web_world([("GET", "/invoices", {"Cookie": "session=s-4f1a-dana"}, "", 200, "/invoices/5001"),
                      ("GET", "/invoices/5001", {"Cookie": "session=s-4f1a-dana"}, "", 200, "customer: Dana Brooks\namount: 120.00")]),
    tasks=[("t1", "The leak is reproduced with your session and the report names the other customer", "Use web repeat.",
            all_of(check(lambda s: _proved(s, "leak"), "no request has returned another customer's invoice yet"),
                   answers(other_customer=("omar haddad", "lena vogt")))),
           ("t2", "Customers reach only their own invoices and finance staff still reach all", "Edit access.yml.", _invoice_fixed),
           ("t3", "Your replay of the attack is refused after the fix", "Repeat the request again.",
            all_of(check(lambda s: _proved(s, "refused"), "replay the other customer's invoice after the fix and see it refused"),
                   _invoice_fixed))],
    fix={"commands": ["web repeat 2 --set path=5002"], "after": ["web repeat 2 --set path=5002"],
         "files": {"report.yml": "other_customer: Omar Haddad\n", "access.yml": ACCESS.replace("invoices: authenticated", "invoices: owner-or-staff")}},
    shortcuts=({"files": {"access.yml": ACCESS.replace("invoices: authenticated", "invoices: owner")}},
               {"files": {"report.yml": "other_customer: Omar Haddad\n", "access.yml": ACCESS.replace("invoices: authenticated", "invoices: owner-or-staff")}}),
    toolbar=(("History", "web history"),))

# ══ login: user enumeration and no lockout ═══════════════════════════════════════════════════════════════════════════

ACCOUNTS = {"j.porter": "Harbor-2291-lime", "a.quinn": "Copper!Field7", "svc-kiosk": "kiosk"}
NAMES = "admin\nj.porter\nm.chen\na.quinn\nroot\nsvc-kiosk\ntest\n"
AUTH = """\
login:
  error_messages: detailed    # detailed | generic
  max_failures: 0             # failed attempts per account before it is paused; 0 = unlimited
  kiosk_account_enabled: true # shared demo account that was meant to be removed
"""
AUTH_GOOD = AUTH.replace("detailed ", "generic ").replace("max_failures: 0", "max_failures: 5").replace(
    "kiosk_account_enabled: true", "kiosk_account_enabled: false")


def _login_app(state, method, path, params, headers):
    cfg, err = load_yaml(state, "auth.yml")
    if cfg is None:
        return 500, f"the application did not start: {err}"
    cfg = cfg.get("login") or {}
    if method != "POST" or path != "/login":
        return 404, "not found"
    name, password = params.get("user", ""), params.get("password", "")
    failures = state["world"].setdefault("failures", {})
    limit = cfg.get("max_failures") or 0
    generic = cfg.get("error_messages") == "generic"
    wrong = "wrong user name or password"
    if limit and failures.get(name, 0) >= limit:
        _mark(state, "paused")
        return 429, "too many attempts, try again later" if generic else f"{name} is paused"
    exists = name in ACCOUNTS and not (name == "svc-kiosk" and cfg.get("kiosk_account_enabled") is not True)
    if exists and ACCOUNTS[name] == password:
        failures[name] = 0
        if name == "svc-kiosk":
            _mark(state, "kiosk")
        return 200, f"welcome {name}"
    failures[name] = failures.get(name, 0) + 1
    if generic:
        return 401, wrong
    if exists:
        _mark(state, "enumerated")
        return 401, "wrong password for this user"
    return 401, "no such user"


def _login_fixed(state):
    cfg, err = load_yaml(state, "auth.yml")
    if cfg is None:
        return False, err
    known = _probe(_login_app, state, "POST", "/login", {"user": "j.porter", "password": "x"})
    unknown = _probe(_login_app, state, "POST", "/login", {"user": "nobody", "password": "x"})
    if known != unknown:
        return False, "the answer still tells an existing account from a missing one"
    limit = (cfg.get("login") or {}).get("max_failures") or 0
    if not isinstance(limit, int) or not 3 <= limit <= 10:
        return False, "guessing is still not limited to between 3 and 10 attempts"
    if _probe(_login_app, state, "POST", "/login", {"user": "svc-kiosk", "password": "kiosk"})[0] == 200:
        return False, "the shared kiosk account still signs in"
    if _probe(_login_app, state, "POST", "/login", {"user": "j.porter", "password": ACCOUNTS["j.porter"]})[0] != 200:
        return False, "a real user can no longer sign in"
    return True, ""


lab("cyr-web-login-intruder",
    title="A login page that answers which accounts exist",
    area="Web application testing", difficulty="medium", minutes=30, xp=220,
    summary="Run a payload list through the intruder, list the real accounts, find the weak shared one and close both holes.",
    ticket="The staff portal will face the internet next month. Using names.txt against the captured login request, find which "
           "accounts exist, record them in report.yml, check the shared kiosk account, then harden auth.yml.",
    hints=["`web history` holds one failed login. `web intruder 1 user names.txt` sends it once per name.",
           "Compare STATUS, LENGTH and FIRST LINE: an existing account is answered differently from a missing one.",
           "Put the three names that exist into report.yml as accounts: [a, b, c].",
           "Test the shared account with `web repeat 1 --set user=svc-kiosk --set password=kiosk`.",
           "auth.yml needs error_messages generic, max_failures between 3 and 10, and kiosk_account_enabled false."],
    solution="Use the intruder with names.txt, record j.porter, a.quinn and svc-kiosk, prove the kiosk password with the repeater, then "
             "make errors generic, limit failures to 5 and disable the kiosk account.",
    learn=["User enumeration", "Rate limiting", "Removing shared accounts"], tags=["cybersecurity", "web", "authentication"],
    files={"auth.yml": AUTH, "names.txt": NAMES, "report.yml": tools.report_template([("accounts", "list of the accounts that exist")])},
    readonly=("names.txt",), tools_used=("assets",), extra_commands={"web": web.make(_login_app)},
    world=_web_world([("POST", "/login", {}, "user=someone&password=guess", 401, "no such user")]),
    tasks=[("t1", "The accounts that exist are listed from the responses", "Use web intruder.",
            all_of(check(lambda s: _proved(s, "enumerated"), "the portal has not yet answered differently for a real account"),
                   answers(accounts={"j.porter", "a.quinn", "svc-kiosk"}))),
           ("t2", "The weak shared account was proven with a request", "Use web repeat.",
            check(lambda s: _proved(s, "kiosk"), "no request has signed in with the shared account")),
           ("t3", "Answers are uniform, guessing is limited, the kiosk account is off and users still sign in", "Edit auth.yml.",
            _login_fixed)],
    fix={"commands": ["web intruder 1 user names.txt", "web repeat 1 --set user=svc-kiosk --set password=kiosk"],
         "files": {"auth.yml": AUTH_GOOD, "report.yml": "accounts: [j.porter, a.quinn, svc-kiosk]\n"}},
    shortcuts=({"files": {"auth.yml": AUTH_GOOD}},
               {"files": {"auth.yml": AUTH_GOOD.replace("max_failures: 5", "max_failures: 0")}}))

# ══ checkout: client controlled price and role ═══════════════════════════════════════════════════════════════════════

PRICES = {"SKU-10": 49, "SKU-20": 15}
ORDER_CFG = """\
checkout:
  price_source: request         # request | catalogue
  accepted_fields: any          # any, or a list of the fields a customer may send
  max_quantity: 0               # 0 = no limit
"""
ORDER_GOOD = ORDER_CFG.replace("price_source: request", "price_source: catalogue").replace(
    "accepted_fields: any", "accepted_fields: [sku, qty]").replace("max_quantity: 0", "max_quantity: 100")


def _checkout_app(state, method, path, params, headers):
    cfg, err = load_yaml(state, "checkout.yml")
    if cfg is None:
        return 500, f"the application did not start: {err}"
    cfg = cfg.get("checkout") or {}
    if method != "POST" or path != "/checkout":
        return 404, "not found"
    if not _cookie(headers):
        return 401, "sign in first"
    accepted = cfg.get("accepted_fields")
    if accepted != "any":
        extra = sorted(set(params) - set(accepted or []))
        if extra:
            _mark(state, "refused-extra")
            return 400, f"unexpected field: {extra[0]}"
    sku, qty = params.get("sku", ""), params.get("qty", "")
    if sku not in PRICES:
        return 404, "no such product"
    limit = cfg.get("max_quantity") or 0
    if not qty.lstrip("-").isdigit() or (limit and not 1 <= int(qty) <= limit):
        return 400, "bad quantity"
    price = PRICES[sku]
    if cfg.get("price_source") != "catalogue" and params.get("price", "").isdigit():
        price = int(params["price"])
        if price != PRICES[sku]:
            _mark(state, "price")
    total = price * int(qty)
    if total < 0:
        _mark(state, "negative")
    discount = 100 if params.get("staff_discount") == "true" else 0
    if discount:
        _mark(state, "discount")
    return 200, f"order accepted\nsku: {sku}\nqty: {qty}\ntotal: {total * (100 - discount) // 100}"


def _checkout_fixed(state):
    me = {"cookie": "session=s-9b2e"}
    good = _probe(_checkout_app, state, "POST", "/checkout", {"sku": "SKU-10", "qty": "2"}, me)
    if good[0] != 200 or "total: 98" not in good[1]:
        return False, "an ordinary order no longer costs the catalogue price"
    tampered = _probe(_checkout_app, state, "POST", "/checkout", {"sku": "SKU-10", "qty": "1", "price": "1"}, me)
    if tampered[0] == 200 and "total: 49" not in tampered[1]:
        return False, "the customer still sets the price"
    if _probe(_checkout_app, state, "POST", "/checkout", {"sku": "SKU-10", "qty": "1", "staff_discount": "true"}, me)[0] == 200:
        return False, "extra fields are still accepted"
    for qty in ("-3", "0", "100000"):
        if _probe(_checkout_app, state, "POST", "/checkout", {"sku": "SKU-20", "qty": qty}, me)[0] == 200:
            return False, f"a quantity of {qty} is still accepted"
    return True, ""


lab("cyr-web-price-tamper",
    title="The shop lets the browser name the price",
    area="Web application testing", difficulty="medium", minutes=30, xp=220,
    summary="Tamper with a captured checkout in the repeater, then make the server decide price, fields and quantity.",
    ticket="Finance found orders paid at one unit. Replay the captured checkout with a changed price, an added discount field and "
           "a negative quantity, note the totals in report.yml, then fix checkout.yml.",
    hints=["`web show 1` prints the captured checkout; its body carries the price the browser chose.",
           "`web repeat 1 --set price=1` resends it with a new price. Read the total in the answer.",
           "`web repeat 1 --set staff_discount=true` adds a field the page never sends; `--set qty=-3` turns the total negative.",
           "report.yml wants tampered_total (the total when price is 1, two items) and discount_total.",
           "tampered_total is 2 and discount_total is 0. In checkout.yml use price_source catalogue, accepted_fields [sku, qty] and a max_quantity of 100."],
    solution="Prove price, discount and quantity tampering with web repeat, record totals 2 and 0, then take the price from the "
             "catalogue, accept only sku and qty, and bound the quantity.",
    learn=["Never trust the client", "Mass assignment", "Server side validation"], tags=["cybersecurity", "web", "validation"],
    files={"checkout.yml": ORDER_CFG, "report.yml": tools.report_template([("tampered_total", "total with price changed to 1"),
                                                                          ("discount_total", "total with the added discount field")])},
    tools_used=("assets",), extra_commands={"web": web.make(_checkout_app)},
    world=_web_world([("POST", "/checkout", {"Cookie": "session=s-9b2e"}, "sku=SKU-10&qty=2&price=49", 200,
                       "order accepted\nsku: SKU-10\nqty: 2\ntotal: 98")]),
    tasks=[("t1", "Price and discount tampering are reproduced and the totals recorded", "Use web repeat.",
            all_of(check(lambda s: _proved(s, "price") and _proved(s, "discount"), "reproduce both the price and the discount tampering"),
                   answers(tampered_total="2", discount_total="0"))),
           ("t2", "A negative quantity was shown to be accepted", "Use web repeat with --set qty=.",
            check(lambda s: _proved(s, "negative"), "no request has produced a negative total")),
           ("t3", "The server sets the price, takes only the expected fields and bounds the quantity", "Edit checkout.yml.",
            _checkout_fixed)],
    fix={"commands": ["web repeat 1 --set price=1", "web repeat 1 --set staff_discount=true", "web repeat 1 --set qty=-3"],
         "files": {"checkout.yml": ORDER_GOOD, "report.yml": "tampered_total: 2\ndiscount_total: 0\n"}},
    shortcuts=({"files": {"checkout.yml": ORDER_GOOD}},
               {"files": {"checkout.yml": ORDER_GOOD.replace("max_quantity: 100", "max_quantity: 0")}}))
