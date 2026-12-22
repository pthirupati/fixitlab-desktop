"""Service-mesh labs 1-6: mTLS and injection, subsets and routing, authorization precedence."""

from __future__ import annotations

from . import mesh_model as mm
from . import mesh_traffic as mt
from .mesh_labs import (FIXES, LABS, LIMITATIONS, dedent, deploy, effective_modes, make_world, p_all, p_status, probe, sample_share,
                        service, setup)

SHOP_INJ = {"shop": {"istio-injection": "enabled"}}


def note(world: dict) -> str:
    lines = ["ENVIRONMENT (read-only reference)", "", "Namespaces and workloads:"]
    for k, d in world["deploys"].items():
        if k.startswith("istio-system"):
            continue
        lines.append(f"  {k}: replicas {d.get('replicas', 1)}, labels {d['labels']}, serviceAccount {d.get('sa')}")
    lines.append("Services:")
    for k, s in world["services"].items():
        if not k.startswith("istio-system"):
            lines.append(f"  {k}: selector {s['selector']}, ports {[p['port'] for p in s['ports']]}")
    lines += ["", "How you work: edit a manifest, save it, `kubectl apply -f <file>`. Objects are validated like the Istio admission webhook. "
                  "`istioctl analyze -n <ns>` lists configuration problems. Remember: sidecars are injected at pod CREATION, so a label change needs "
                  "`kubectl rollout restart`. Test with `curl` (from the default client pod sleep.shop, or `kubectl exec <pod> -n <ns> -- curl ...`)."]
    return "\n".join(lines) + "\n"


def sub(text: str, old: str, new: str) -> str:
    if old not in text:
        raise KeyError(f"fix anchor not found: {old!r}")
    return text.replace(old, new, 1)


def blocked(src: str, url: str, label: str):
    def pred(state):
        rs, _ = probe(state, src, url)
        bad = [r for r in rs if r["code"] not in (0, 403, 503, 502)]
        ok = all(r["code"] in (0, 403, 503, 502) or r["exit"] for r in rs)
        return ok and not bad, f"{label}: the request succeeded (HTTP {rs[0]['code']}) but this client must be rejected"
    return pred


def analyze_clean(ns: str, codes: tuple):
    def pred(state):
        out = mm.analyze(state, ns)
        hit = [l for l in out if any(f"[{c}]" in l for c in codes)]
        return not hit, "istioctl analyze still reports: " + (hit[0] if hit else "")
    return pred


# ============================================================================================ 1. STRICT breaks a plaintext client

def _setup_strict(state):
    ds = [deploy("orders", "shop", "orders", replicas=2), deploy("payments", "shop", "payments", replicas=2),
          deploy("sleep", "shop", "sleep"), deploy("batch-job", "legacy", "batch-job"), deploy("netcheck", "scratch", "netcheck")]
    sv = [service("orders", "shop", "orders", (8080,)), service("payments", "shop", "payments", (8080,))]
    w = make_world(ds, sv, {"shop": {}, "legacy": {}, "scratch": {}, "istio-system": {}})
    files = {"security.yaml": dedent("""\
        apiVersion: security.istio.io/v1
        kind: PeerAuthentication
        metadata:
          name: default
          namespace: istio-system
        spec:
          mtls:
            mode: STRICT
        """)}
    setup(state, w, files, SHOP_INJ, readonly={"environment.txt": note(w) + "\nCompliance: mTLS is STRICT mesh-wide (PeerAuthentication default in istio-system). It must not be relaxed.\n"})


FIXES["mesh-mtls-strict-breaks-plaintext"] = lambda files: {"files": {}, "commands": [
    "kubectl label namespace legacy istio-injection=enabled", "kubectl rollout restart deployment/batch-job -n legacy"]}


def _modes_strict(state):
    bad = {r: m for r, m in effective_modes(state, ["shop/orders", "shop/payments"]).items() if any(v != "STRICT" for v in m.values())}
    return not bad, f"mTLS is no longer STRICT for {', '.join(bad)}: compliance requires STRICT for every workload in shop"


LABS.register(
    "mesh-mtls-strict-breaks-plaintext",
    title="mTLS STRICT Breaks the Legacy Batch Job",
    ticket=("The nightly batch job in namespace legacy can no longer call orders after the mesh went STRICT: curl says `Connection reset by peer`. "
            "Compliance forbids relaxing mTLS for shop (no PERMISSIVE anywhere). Get the batch job calling orders while orders and payments stay STRICT."),
    setup=_setup_strict,
    tasks=[
        ("reach", "The batch job reaches orders (HTTP 200)", "Use `kubectl exec <pod> -n legacy -- curl http://orders.shop:8080/orders`.",
         p_status("legacy/batch-job", "http://orders.shop.svc.cluster.local:8080/orders", label="batch-job -> orders")),
        ("enrolled", "The batch job runs with a sidecar (it has joined the mesh)", "A client without a sidecar cannot speak mTLS; check READY with `kubectl get pods -n legacy`.",
         lambda st: (mt.Net(st).cl["pods"]["legacy/batch-job"][0]["sidecar"], "the batch-job pod has no Istio sidecar (READY 1/1)")),
        ("strict", "orders and payments are still STRICT on every port", "Look at `kubectl get peerauthentication -A`.", _modes_strict),
        ("all", "Everything holds: batch job and in-mesh clients work, a non-mesh client is still rejected by payments", "Verify with the scratch/netcheck pod.",
         lambda st: p_all(p_status("legacy/batch-job", "http://orders.shop:8080/orders"), p_status("shop/sleep", "http://orders.shop:8080/orders"),
                          p_status("shop/sleep", "http://payments.shop:8080/pay"), _modes_strict,
                          blocked("scratch/netcheck", "http://payments.shop:8080/pay", "scratch/netcheck -> payments"))(st)),
    ],
    constraints=[_modes_strict],
    limitations=LIMITATIONS,
)


# ============================================================================================ 2. PERMISSIVE where STRICT expected

def _setup_perm(state):
    ds = [deploy("payments", "shop", "payments", replicas=2), deploy("sleep", "shop", "sleep"), deploy("netcheck", "scratch", "netcheck")]
    rr_key, rr = deploy("report-runner", "shop", "report-runner")
    rr["sidecar_override"] = False          # created before injection was enabled
    ds.append((rr_key, rr))
    sv = [service("payments", "shop", "payments", (8080, 8443))]
    w = make_world(ds, sv, {"shop": {}, "scratch": {}, "istio-system": {}})
    files = {"security.yaml": dedent("""\
        apiVersion: security.istio.io/v1
        kind: PeerAuthentication
        metadata:
          name: default
          namespace: shop
        spec:
          mtls:
            mode: STRICT
        ---
        apiVersion: security.istio.io/v1
        kind: PeerAuthentication
        metadata:
          name: payments-migration
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: payments
          mtls:
            mode: PERMISSIVE
          portLevelMtls:
            8443:
              mode: PERMISSIVE
        """)}
    setup(state, w, files, SHOP_INJ, readonly={"environment.txt": note(w) + "\nAudit finding: plaintext connections to payments are still accepted although the namespace policy says STRICT.\n"})


FIXES["mesh-peerauth-permissive-expected-strict"] = lambda files: {"files": {}, "commands": [
    "kubectl delete peerauthentication payments-migration -n shop", "kubectl rollout restart deployment/report-runner -n shop"]}

LABS.register(
    "mesh-peerauth-permissive-expected-strict",
    title="Audit: payments Still Accepts Plaintext Although the Namespace Is STRICT",
    ticket=("An audit shows a non-mesh pod can call payments in clear text on 8080 and 8443. Namespace shop has a STRICT PeerAuthentication. Find out why it "
            "does not apply and make payments strict on every port, without breaking the in-mesh callers (sleep and the report-runner job)."),
    setup=_setup_perm,
    tasks=[
        ("plain_rejected", "A non-mesh pod is rejected on both payments ports (8080 and 8443)", "Precedence: workload-selector policies beat namespace-wide ones; port-level beats both.",
         lambda st: p_all(blocked("scratch/netcheck", "http://payments.shop:8080/pay", "plaintext to 8080"),
                          blocked("scratch/netcheck", "http://payments.shop:8443/pay", "plaintext to 8443"))(st)),
        ("runner_ok", "The report-runner job still reaches payments", "Once payments is STRICT a pod without a sidecar cannot call it; `kubectl get pods -n shop` shows READY.",
         lambda st: p_status("shop/report-runner", "http://payments.shop:8080/pay", label="report-runner -> payments")(st)),
        ("mesh_ok", "Mesh clients reach payments on both ports", "Do not break the callers that already work.",
         lambda st: p_all(p_status("shop/sleep", "http://payments.shop:8080/pay"), p_status("shop/sleep", "http://payments.shop:8443/pay"))(st)),
        ("all", "payments is STRICT everywhere and every caller works",
         "Check `istioctl analyze -n shop` and curl each port.",
         lambda st: p_all(blocked("scratch/netcheck", "http://payments.shop:8080/pay", "8080"), blocked("scratch/netcheck", "http://payments.shop:8443/pay", "8443"),
                          p_status("shop/report-runner", "http://payments.shop:8080/pay"), p_status("shop/sleep", "http://payments.shop:8443/pay"))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 3. sidecar not injected

def _setup_inject(state):
    ds = [deploy("productpage", "shop", "productpage", calls=[{"host": "reviews", "port": 9080, "path": "/reviews/1"}]),
          deploy("reviews", "shop", "reviews", calls=[{"host": "ratings", "port": 9080, "path": "/ratings/1"}]),
          deploy("ratings", "shop", "ratings"), deploy("sleep", "shop", "sleep")]
    sv = [service("productpage", "shop", "productpage", (9080,)), service("reviews", "shop", "reviews", (9080,)), service("ratings", "shop", "ratings", (9080,))]
    w = make_world(ds, sv, {"shop": {}, "istio-system": {}})
    files = {"security.yaml": dedent("""\
        apiVersion: security.istio.io/v1
        kind: AuthorizationPolicy
        metadata:
          name: ratings-from-reviews
          namespace: shop
        spec:
          selector:
            matchLabels:
              app: ratings
          action: ALLOW
          rules:
          - from:
            - source:
                principals: ["cluster.local/ns/shop/sa/reviews"]
        """)}
    setup(state, w, files, {"shop": {"istio-injection": "enable"}}, readonly={"environment.txt": note(w) + "\nThe ratings service must only accept calls from the reviews service account (AuthorizationPolicy ratings-from-reviews).\n"})


FIXES["mesh-sidecar-not-injected"] = lambda files: {"files": {}, "commands": [
    "kubectl label namespace shop istio-injection=enabled --overwrite", "kubectl rollout restart deployment -n shop"]}


def _all_shop_sidecars(state):
    miss = [p["name"] for p in (pp for pl in state["cluster"]["pods"].values() for pp in pl) if p["ns"] == "shop" and not p["sidecar"]]
    return not miss, f"pods without a sidecar: {', '.join(miss[:4])}"


LABS.register(
    "mesh-sidecar-not-injected",
    title="Pods in shop Have No Sidecar, So the Policy Is Not Enforced",
    ticket=("Security says ratings accepts calls from anybody although AuthorizationPolicy ratings-from-reviews limits it to the reviews service account. "
            "`kubectl get pods -n shop` shows READY 1/1. Get every workload in shop into the mesh so that the policy is enforced and the page "
            "(sleep -> productpage -> reviews -> ratings) keeps working."),
    setup=_setup_inject,
    tasks=[
        ("label", "Namespace shop is enabled for sidecar injection", "`istioctl analyze -n shop` explains what is wrong with the namespace label.",
         lambda st: (st["cluster"]["ns_labels"]["shop"].get("istio-injection") == "enabled", "namespace shop does not carry istio-injection=enabled")),
        ("sidecars", "Every pod in shop runs with a sidecar", "Injection happens when a pod is created.", _all_shop_sidecars),
        ("enforced", "ratings rejects callers other than reviews (HTTP 403), and the page still works",
         "Test with `curl http://ratings.shop:9080/ratings/1` from sleep and from the page flow.",
         lambda st: p_all(p_status("shop/sleep", "http://ratings.shop:9080/ratings/1", want=403, label="sleep -> ratings"),
                          p_status("shop/sleep", "http://productpage.shop:9080/productpage", label="page flow"))(st)),
        ("clean", "istioctl analyze reports no injection problem in shop", "Run `istioctl analyze -n shop`.",
         lambda st: p_all(_all_shop_sidecars, analyze_clean("shop", ("IST0102", "IST0103")),
                          p_status("shop/sleep", "http://ratings.shop:9080/ratings/1", want=403),
                          p_status("shop/sleep", "http://productpage.shop:9080/productpage"))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 4. subset undefined / label mismatch

def _reviews_world():
    ds = [deploy("productpage", "shop", "productpage", calls=[{"host": "reviews", "port": 9080, "path": "/reviews/1"}]),
          deploy("reviews-v1", "shop", "reviews", "v1", 2), deploy("reviews-v2", "shop", "reviews", "v2", 2), deploy("sleep", "shop", "sleep")]
    sv = [service("productpage", "shop", "productpage", (9080,)), service("reviews", "shop", "reviews", (9080,))]
    return make_world(ds, sv, {"shop": {}, "istio-system": {}})


VS_CANARY = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: reviews
      namespace: shop
    spec:
      hosts:
      - reviews
      http:
      - match:
        - headers:
            end-user:
              exact: jason
        route:
        - destination:
            host: reviews
            subset: v2
      - route:
        - destination:
            host: reviews
            subset: v1
          weight: 90
        - destination:
            host: reviews
            subset: canary
          weight: 10
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: reviews
      namespace: shop
    spec:
      host: reviews
      subsets:
      - name: v1
        labels:
          version: v1
      - name: v2
        labels:
          version: v-2
    """)


def _setup_subset(state):
    w = _reviews_world()
    setup(state, w, {"routing.yaml": VS_CANARY}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nIntent: 90% of traffic to v1, 10% canary to v2; user jason always sees v2.\n"})


def _fix_subset(files):
    t = sub(files["routing.yaml"], "version: v-2", "version: v2")
    t = sub(t, "subset: canary", "subset: v2")
    return {"files": {"routing.yaml": t}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-destinationrule-subset-undefined"] = _fix_subset

LABS.register(
    "mesh-destinationrule-subset-undefined",
    title="Canary Release Returns 503: Subset Undefined and Labels Do Not Match",
    ticket=("The reviews canary went live: some users get `503 NR`, and jason (who must always see v2) gets `503 UH`. The intent is 90% v1, 10% v2 for everyone "
            "else. Fix routing.yaml so that nobody gets an error and the split is what the ticket says."),
    setup=_setup_subset,
    tasks=[
        ("no_errors", "100 default requests all succeed", "NR means no route/cluster, UH means a cluster without healthy endpoints: they are different faults.",
         lambda st: p_all(sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 0, 100, label="v2"))(st)),
        ("split", "v2 answers 5-15% of default traffic", "Weights belong on the route that matches everybody else.",
         lambda st: sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 5, 15, label="the v2 canary")(st)),
        ("jason", "jason's requests (header end-user: jason) always reach v2 with HTTP 200", "`istioctl proxy-config endpoint` and `analyze` show which subset selects no pod.",
         lambda st: (lambda rs: (all(r["code"] == 200 and r["version"] == "v2" for r in rs), "requests with end-user: jason do not all reach v2 successfully"))(
             probe(st, "shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"end-user": "jason"}, n=20)[0])),
        ("clean", "Everything holds and istioctl analyze has no IST0101/IST0173 for shop", "Run `istioctl analyze -n shop`.",
         lambda st: p_all(sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 5, 15), analyze_clean("shop", ("IST0101", "IST0173")),
                          p_status("shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"end-user": "jason"}, n=10))(st)),
    ],
    constraints=[lambda st: sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v1", 80, 95, label="v1")(st)],
    limitations=LIMITATIONS,
)


# ============================================================================================ 5. route order / weights

VS_ORDER = dedent("""\
    apiVersion: networking.istio.io/v1
    kind: VirtualService
    metadata:
      name: reviews
      namespace: shop
    spec:
      hosts:
      - reviews
      http:
      - route:
        - destination:
            host: reviews
            subset: v1
      - match:
        - headers:
            x-canary:
              exact: "true"
        route:
        - destination:
            host: reviews
            subset: v2
    ---
    apiVersion: networking.istio.io/v1
    kind: DestinationRule
    metadata:
      name: reviews
      namespace: shop
    spec:
      host: reviews
      subsets:
      - name: v1
        labels:
          version: v1
      - name: v2
        labels:
          version: v2
    """)


def _setup_order(state):
    w = _reviews_world()
    setup(state, w, {"routing.yaml": VS_ORDER}, SHOP_INJ, readonly={"environment.txt": note(w) + "\nIntent: requests with header x-canary: true go to v2; of everything else 90% v1 and 10% v2.\n"})


def _fix_order(files):
    t = VS_ORDER.split("---")[0]
    new = dedent("""\
        apiVersion: networking.istio.io/v1
        kind: VirtualService
        metadata:
          name: reviews
          namespace: shop
        spec:
          hosts:
          - reviews
          http:
          - match:
            - headers:
                x-canary:
                  exact: "true"
            route:
            - destination:
                host: reviews
                subset: v2
          - route:
            - destination:
                host: reviews
                subset: v1
              weight: 90
            - destination:
                host: reviews
                subset: v2
              weight: 10
        """)
    return {"files": {"routing.yaml": new + "---" + VS_ORDER.split("---", 1)[1]}, "commands": ["kubectl apply -f routing.yaml"]}


FIXES["mesh-virtualservice-misroute"] = _fix_order

LABS.register(
    "mesh-virtualservice-misroute",
    title="The Canary Rule Never Matches: Route Order and Weights",
    ticket=("QA sends `x-canary: true` but always lands on v1, and nobody gets the planned 10% canary. Fix the VirtualService: canary header to v2, everything "
            "else 90/10. (Istio rejects weights that do not add up to 100.)"),
    setup=_setup_order,
    tasks=[
        ("header", "Requests with x-canary: true reach v2", "HTTP rules are evaluated top to bottom and the first match wins.",
         lambda st: (lambda rs: (all(r["code"] == 200 and r["version"] == "v2" for r in rs), "x-canary: true requests do not all reach v2"))(
             probe(st, "shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"x-canary": "true"}, n=20)[0])),
        ("split", "Other traffic: v2 answers 5-15% of 100 requests", "A route with several destinations needs weights that sum to 100.",
         lambda st: sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 5, 15, label="the canary")(st)),
        ("analyze", "istioctl analyze reports no unreachable rule", "Run `istioctl analyze -n shop` (IST0130).", analyze_clean("shop", ("IST0130",))),
        ("all", "Header rule, 90/10 split and a clean analysis all hold", "Re-test all three after your change.",
         lambda st: p_all(sample_share("shop/sleep", "http://reviews.shop:9080/reviews/1", "v2", 5, 15), analyze_clean("shop", ("IST0130",)),
                          p_status("shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"x-canary": "true"}, n=5),
                          lambda s2: (all(r["version"] == "v2" for r in probe(s2, "shop/sleep", "http://reviews.shop:9080/reviews/1", headers={"x-canary": "true"}, n=10)[0]),
                                      "canary header traffic is not all on v2"))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 6. authorization precedence

AUTHZ = dedent("""\
    apiVersion: security.istio.io/v1
    kind: AuthorizationPolicy
    metadata:
      name: payments-allow-orders
      namespace: shop
    spec:
      selector:
        matchLabels:
          app: payments
      action: ALLOW
      rules:
      - from:
        - source:
            principals: ["cluster.local/ns/shop/sa/orders"]
        to:
        - operation:
            methods: ["POST"]
            paths: ["/charge"]
    ---
    apiVersion: security.istio.io/v1
    kind: AuthorizationPolicy
    metadata:
      name: deny-outside-shop
      namespace: shop
    spec:
      action: DENY
      rules:
      - from:
        - source:
            notNamespaces: ["shopp"]
    """)


def _setup_authz(state):
    ds = [deploy("payments", "shop", "payments", replicas=2), deploy("orders", "shop", "orders"), deploy("sleep", "shop", "sleep"),
          deploy("vendor", "partners", "vendor")]
    sv = [service("payments", "shop", "payments", (8080,))]
    w = make_world(ds, sv, {"shop": {}, "partners": {}, "istio-system": {}})
    setup(state, w, {"authz.yaml": AUTHZ}, {"shop": {"istio-injection": "enabled"}, "partners": {"istio-injection": "enabled"}},
          readonly={"environment.txt": note(w) + "\nIntent: only the orders service account may POST /charge on payments; callers from other namespaces are blocked outright; everything else denied.\n"})


FIXES["mesh-authz-deny-shadow-allow"] = lambda files: {"files": {"authz.yaml": sub(files["authz.yaml"], 'notNamespaces: ["shopp"]', 'notNamespaces: ["shop"]')},
                                                       "commands": ["kubectl apply -f authz.yaml"]}


def _charge(src, want, method="POST", label=""):
    return p_status(src, "http://payments.shop:8080/charge", want=want, method=method, label=label or f"{src} {method} /charge")


LABS.register(
    "mesh-authz-deny-shadow-allow",
    title="orders Is Denied by payments Although an ALLOW Policy Names It",
    ticket=("orders gets `RBAC: access denied` from payments even though payments-allow-orders explicitly allows it. The team added a DENY policy "
            "to keep other namespaces out. Fix it without opening payments to anyone else: only orders may POST /charge."),
    setup=_setup_authz,
    tasks=[
        ("orders_ok", "orders can POST /charge (HTTP 200)", "DENY policies are evaluated before ALLOW policies; read the rbac detail in `kubectl logs <payments pod> -c istio-proxy`.",
         _charge("shop/orders", 200)),
        ("vendor_denied", "A caller from another namespace (partners/vendor) is still denied", "Do not delete the guard, correct it.", _charge("partners/vendor", 403)),
        ("others_denied", "Other service accounts and other methods are still denied", "Allow-all (`rules: [{}]`) is not a fix.",
         lambda st: p_all(_charge("shop/sleep", 403), _charge("shop/orders", 403, method="GET", label="orders GET /charge"))(st)),
        ("all", "orders works and everyone else stays out", "Re-run all the probes.",
         lambda st: p_all(_charge("shop/orders", 200), _charge("partners/vendor", 403), _charge("shop/sleep", 403), _charge("shop/orders", 403, "GET"))(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)
