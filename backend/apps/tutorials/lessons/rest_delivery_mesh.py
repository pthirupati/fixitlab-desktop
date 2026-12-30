"""Service mesh: eight lessons on routing, resilience and policy between the services of a small shop."""
from __future__ import annotations

from apps.vmware_sim import mesh_labs

from ._kit import write
from .base import task
from .rest_delivery_kit import L, step

_D = "/root/mesh"
_PAY = "http://payments/charge"
_CAT = "http://catalog/items"


def _on(key: str) -> dict:
    return {"consoles": ((key, key),), "cwd": _D}


def _mesh(test, why: str):
    """`test(probe)` holds; `probe(url, ...)` sends requests through what is applied now."""
    def check(env):
        console = next(iter(env.consoles.values()))
        state = console.engine._ensure(console.sid)["state"]  # noqa: SLF001

        def probe(url: str, src: str = "shop/sleep", headers: dict | None = None, n: int = 20):
            return mesh_labs.probe(state, src, url, headers=headers, n=n)
        try:
            return bool(test(probe)), why
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            return False, why
    return check


def _all(responses, code: int = 200, version: str = "") -> bool:
    return all(r["code"] == code and (not version or r["version"] == version) for r in responses)


def _curl(sid, title, say, command, seen, how):
    return step(sid, title, say, command, seen, how=how)


def _cat(name: str, how: str):
    return step("read", "Read the manifest", "See what is written before changing it.", f"cat {name}",
                r"cat\s+" + name.replace(".", r"\."), how=how)


def _apply(sid: str, title: str, say: str, check, name: str, edits: list, hints: list):
    return task(sid, title, say, check, [*edits, f"kubectl apply -f {name}"], hints)


def _add(name: str, lines: tuple) -> list:
    return [f"echo '{line}' >> {name}" for line in lines]


B1 = L(
    "mesh-pin-traffic-to-one-version", "Service mesh", "beginner", "Send everyone to one version",
    "Two versions of a service answer at random: route all traffic to the stable one.",
    simple="A service mesh puts a small proxy beside each service. Rules you write tell those proxies where to send requests.",
    analogy="A receptionist who decides which of two desks each visitor goes to.",
    why="Without a rule, a new version gets real users as soon as it starts.",
    words=["sidecar | the proxy beside each pod", "VirtualService | where requests go", "DestinationRule | names groups of pods",
           "subset | one named group, such as v1"],
    diagram="flowchart LR\n  c[\"caller\"] --> p[\"sidecar\"] --> vs{\"VirtualService\"}\n  vs -->|v1| one[\"catalog v1\"]\n  vs -.->|not used| two[\"catalog v2\"]",
    parts=["DestinationRule | defines v1 and v2 | routes to a subset fail with 503", "VirtualService | chooses | random mix of versions",
           "apply | activates the file | nothing changes"],
    failures=["503 NR after adding a route | is the subset defined | apply the DestinationRule", "Still mixed | was the file applied | kubectl get vs",
              "Wrong version | read the subset name | edit and apply again"],
    real="Define subsets before routing to them, and remove routes before removing subsets.",
    **_on("delivery-mesh-pin"),
    steps=[
        _curl("before", "Ask twenty times", "Which versions answer now?", f"curl --count 20 {_CAT}", r"curl\s+.*--count.*catalog",
              "v1 and v2 are mixed."),
        _cat("routing.yaml", "Subsets v1 and v2, and a route that points at v2."),
        _apply("pin", "Pin to v1", "Point the route at subset v1 and apply the file.",
               _mesh(lambda probe: _all(probe(_CAT)[0], version="v1"), "Some requests are not answered by v1."),
               "routing.yaml", ["sed -i 's/subset: v2/subset: v1/' routing.yaml"], ["Change the subset in the VirtualService only."]),
        _curl("after", "Ask again", "Count the versions.", f"curl --count 20 {_CAT}", r"curl\s+.*--count.*catalog", "All v1."),
    ],
    ask=("Which object gives the names v1 and v2 their meaning?", "DestinationRule", ["VirtualService", "Deployment name", "Gateway"],
         "Subsets are label selections in a DestinationRule."),
)

_TESTERS = ("apiVersion: networking.istio.io/v1", "kind: VirtualService", "metadata:", "  name: catalog", "  namespace: shop", "spec:",
            "  hosts: [catalog]", "  http:", "    - match:", "        - headers:", "            x-tester:", '              exact: "yes"',
            "      route:", "        - destination:", "            host: catalog", "            subset: v2", "    - route:",
            "        - destination:", "            host: catalog", "            subset: v1")
_TESTER = {"x-tester": "yes"}

B2 = L(
    "mesh-send-testers-to-the-new-version", "Service mesh", "beginner", "Let testers try the new version first",
    "Route requests carrying a test header to v2 and everyone else to v1.",
    simple="A route can look at the request, such as a header, before choosing where it goes. Rules are tried from the top.",
    analogy="A guest list at the door: names on it go to the preview room.",
    why="You can test in the real system without any ordinary user seeing the new version.",
    words=["header | a named value sent with a request", "match | the condition of a rule", "first match | the earliest matching rule wins",
           "default route | the rule with no condition"],
    diagram="flowchart TD\n  req --> h{\"x-tester: yes?\"}\n  h -->|yes| v2\n  h -->|no| v1",
    parts=["match rule | catches testers | testers get v1", "default rule | everyone else | 404 for normal users", "order | decides | the default swallows all"],
    failures=["Testers still on v1 | rule order | put the match first", "Users get 404 | no default route | add one without match",
              "Header ignored | is it passed between services | forward it in the application"],
    real="A header anyone can set is not access control; use it for testing, not for secrets.",
    **_on("delivery-mesh-testers"),
    steps=[
        _curl("tester", "Ask as a tester", "Today the header changes nothing.", f"curl -H 'x-tester: yes' --count 5 {_CAT}",
              r"curl\s+.*x-tester.*catalog", "v1."),
        _apply("route", "Write the two rules", "Rewrite routing.yaml: x-tester yes goes to v2, everything else to v1. Apply it.",
               _mesh(lambda probe: _all(probe(_CAT, headers=_TESTER)[0], version="v2") and _all(probe(_CAT)[0], version="v1"),
                     "Testers must get v2 and everyone else v1."),
               "routing.yaml", write("routing.yaml", *_TESTERS), ["The match rule goes first, the default after it."]),
        _curl("check", "Check both", "Testers first.", f"curl -H 'x-tester: yes' --count 5 {_CAT}", r"curl\s+.*x-tester.*catalog", "v2."),
        _curl("others", "Then everyone else", "No header.", f"curl --count 5 {_CAT}", r"curl\s+--count\s+5\s+\S*catalog", "v1."),
    ],
    ask=("The default rule is listed first. What happens to testers?", "They get the default route", ["They get v2 anyway", "Requests fail", "Both versions"],
         "The first matching rule wins and a rule without a match matches all."),
)

I1 = L(
    "mesh-stop-waiting-with-a-timeout", "Service mesh", "intermediate", "Stop waiting for a slow service",
    "Put a one second limit on calls to a service that takes five.",
    simple="A timeout is the longest the proxy waits. After that it answers with an error so the caller can move on.",
    analogy="Hanging up after enough rings.",
    why="Callers stuck waiting use up their own capacity, and one slow service stalls the whole chain.",
    words=["timeout | the longest wait", "504 | gateway timeout", "UT | upstream request timeout", "cascade | failure spreading to callers"],
    diagram="sequenceDiagram\n  participant C as caller\n  participant P as proxy\n  participant S as payments\n  C->>P: request\n  P->>S: forward\n  Note over P: 1s passes\n  P-->>C: 504",
    parts=["timeout | caps the wait | callers hang", "error handling | what the caller does next | a fast error is still an error",
           "limit value | chosen from real latency | healthy slow requests are cut"],
    failures=["Requests hang | is a timeout set | add one", "504 on healthy traffic | limit below normal latency | raise it",
              "Timeout ignored | wrong host in the VirtualService | match the service"],
    real="Set each caller's limit a little above the slow end of normal latency, and keep outer limits longer than inner ones.",
    **_on("delivery-mesh-timeout"),
    steps=[
        _curl("slow", "Time a call", "How long does one take?", f"curl -w '%{{http_code}} %{{time_total}}' {_PAY}", r"curl\s+-w.*payments",
              "200 after 5 seconds."),
        _cat("routing.yaml", "One route to payments, without a limit."),
        _apply("limit", "Set the limit", "Add timeout: 1s to the route and apply.",
               _mesh(lambda probe: all(r["code"] == 504 and r["latency"] <= 1000 for r in probe(_PAY, n=3)[0]), "Calls still wait longer than a second."),
               "routing.yaml", _add("routing.yaml", ("      timeout: 1s",)), ["timeout sits beside route, indented six spaces."]),
        _curl("fast", "Time it again", "The error arrives quickly.", f"curl -w '%{{http_code}} %{{time_total}}' {_PAY}", r"curl\s+-w.*payments",
              "504 after 1 second."),
    ],
    ask=("Does a timeout make payments faster?", "No, it only stops the caller waiting", ["Yes", "It adds replicas", "It caches answers"],
         "The slow service still needs fixing."),
)

_RETRY = ("      retries:", "        attempts: 3", "        perTryTimeout: 2s", "        retryOn: 5xx")

I2 = L(
    "mesh-retry-a-flaky-call", "Service mesh", "intermediate", "Retry a call that sometimes fails",
    "Hide occasional errors from a service by letting the proxy try again.",
    simple="A retry sends the same request again when it fails in a way that may not repeat.",
    analogy="Ringing the bell a second time.",
    why="Short glitches otherwise reach users as errors.",
    words=["retry | send again", "attempts | how many retries", "perTryTimeout | limit for each try", "idempotent | safe to repeat"],
    diagram="flowchart LR\n  a[\"try 1: 503\"] --> b[\"try 2: 200\"] --> user[\"user sees 200\"]",
    parts=["attempts | how many times | errors still shown", "retryOn | which failures | nothing is retried", "idempotency | safety | a payment taken twice"],
    failures=["Errors unchanged | retryOn does not cover them | add 5xx", "Load grows during an outage | too many retries | keep attempts small",
              "Duplicate orders | non repeatable request | do not retry it"],
    real="Charging money is only safe to retry with an idempotency key the service checks.",
    **_on("delivery-mesh-retries"),
    steps=[
        _curl("errors", "Measure the failures", "Send thirty calls.", f"curl --count 30 {_PAY}", r"curl\s+.*--count.*payments", "A third are 503."),
        _apply("retry", "Add retries", "Add retries to the route: 3 attempts, perTryTimeout 2s, retryOn 5xx. Apply.",
               _mesh(lambda probe: _all(probe(_PAY, n=60)[0]), "Some calls still fail."),
               "routing.yaml", _add("routing.yaml", _RETRY), ["retries sits beside route."]),
        _curl("after", "Measure again", "The same thirty calls.", f"curl --count 30 {_PAY}", r"curl\s+.*--count.*payments", "All 200."),
        step("logs", "Remember they still happen", "The proxy log records each failed try.", "kubectl logs deploy/sleep -n shop -c istio-proxy",
             r"kubectl\s+logs\s+.*istio-proxy", how="503 lines are still there."),
    ],
    ask=("What risk do retries add to a failing service?", "More load at the worst moment", ["Less traffic", "Slower DNS", "None"],
         "Every retry is another request."),
)

_ALLOW = ("apiVersion: security.istio.io/v1", "kind: AuthorizationPolicy", "metadata:", "  name: payments-callers", "  namespace: shop",
          "spec:", "  selector:", "    matchLabels:", "      app: payments", "  action: ALLOW", "  rules:", "    - from:",
          "        - source:", '            principals: ["cluster.local/ns/shop/sa/storefront"]')


def _only_storefront(probe):
    return (_all(probe(_PAY, src="shop/storefront", n=2)[0]) and _all(probe(_PAY, src="shop/reporting", n=2)[0], 403)
            and _all(probe(_PAY, n=2)[0], 403))


A1 = L(
    "mesh-only-the-storefront-may-charge", "Service mesh", "advanced", "Decide who may call a service",
    "Allow only the storefront's identity to reach payments.",
    simple="Every workload has an identity proven by its certificate. A policy lists which identities may call.",
    analogy="A staff badge that opens only certain doors.",
    why="Without a policy, any pod that is broken into can call payments.",
    words=["service account | the workload's identity", "principal | the identity as the mesh sees it", "AuthorizationPolicy | who may do what",
           "implicit deny | once something is allowed, the rest is refused"],
    diagram="flowchart LR\n  sf[\"storefront\"] -->|allowed| pay[\"payments\"]\n  rep[\"reporting\"] -->|403| pay",
    parts=["mTLS identity | proves the caller | anyone can claim a name", "selector | which workload is guarded | wrong service locked",
           "principals | who is allowed | everyone refused or everyone in"],
    failures=["Allowed caller gets 403 | principal string | ns and service account must match", "Others still get in | policy not applied or wrong label | check the selector",
              "Everything refused | an ALLOW with no rules | list the callers"],
    real="Roll out by watching the logs for who calls today, then allow exactly those.",
    **_on("delivery-mesh-callers"),
    steps=[
        step("open", "Try from the reporting job", "Should it be able to charge?", f"kubectl exec deploy/reporting -n shop -- curl -i {_PAY}",
             r"kubectl\s+exec\s+.*reporting.*payments", how="200: it can."),
        _apply("policy", "Write the policy", "In authz.yaml allow only the storefront service account to reach pods with app payments. Apply.",
               _mesh(_only_storefront, "storefront must get 200; reporting and sleep must get 403."), "authz.yaml",
               write("authz.yaml", *_ALLOW), ["principals: cluster.local/ns/shop/sa/storefront"]),
        step("refused", "Try reporting again", "It should be refused.", f"kubectl exec deploy/reporting -n shop -- curl -i {_PAY}",
             r"kubectl\s+exec\s+.*reporting.*payments", how="403 RBAC: access denied."),
        step("allowed", "Try the storefront", "It still works.", f"kubectl exec deploy/storefront -n shop -- curl -i {_PAY}",
             r"kubectl\s+exec\s+.*storefront.*payments", how="200."),
    ],
    ask=("After adding one ALLOW policy, what happens to unlisted callers?", "They are refused", ["They are still allowed", "They are only logged", "They wait"],
         "Any ALLOW policy on a workload makes it deny by default."),
)


def _mirrored(probe):
    responses, net = probe(_CAT)
    return _all(responses, version="v1") and net.mirrored.get("catalog-v2", 0) > 0


A2 = L(
    "mesh-mirror-traffic-to-the-new-version", "Service mesh", "advanced", "Rehearse with a copy of real traffic",
    "Send v2 a copy of each request while users only ever see v1.",
    simple="Mirroring sends a duplicate to another version and throws its answer away.",
    analogy="A trainee listening in on real calls without speaking.",
    why="Real requests find bugs that test data misses, with no effect on users.",
    words=["mirror | copy traffic", "shadow | the copy receiver", "side effect | a change a request causes", "percentage | share that is copied"],
    diagram="flowchart LR\n  req --> v1 --> user[\"answer to user\"]\n  req -.->|copy| v2 --> drop[\"answer discarded\"]",
    parts=["route | what users get | users see v2", "mirror | what is rehearsed | nothing tested", "logs and metrics | how you judge v2 | copies are wasted"],
    failures=["v2 sees nothing | mirror block placement | it belongs to the http route", "Double emails or charges | the copy does real work | do not mirror writes",
              "v2 overloaded | full copy | lower the percentage"],
    real="Never mirror requests that change data unless v2 writes to a throwaway store.",
    **_on("delivery-mesh-mirror"),
    steps=[
        _cat("routing.yaml", "All traffic to v1."),
        _apply("mirror", "Add the mirror", "Add a mirror to catalog subset v2 beside the route. Apply.",
               _mesh(_mirrored, "Users must get v1 while v2 receives copies."), "routing.yaml",
               _add("routing.yaml", ("      mirror:", "        host: catalog", "        subset: v2")), ["mirror has host and subset."]),
        _curl("users", "Check what users see", "Only v1 should answer.", f"curl --count 10 {_CAT}", r"curl\s+.*--count.*catalog", "All v1."),
    ],
    ask=("What happens to the mirrored version's response?", "It is discarded", ["It is merged", "The fastest wins", "It goes to the user"],
         "Mirroring is fire and forget."),
)

_CHAOS = ("apiVersion: networking.istio.io/v1", "kind: VirtualService", "metadata:", "  name: payments", "  namespace: shop", "spec:",
          "  hosts: [payments]", "  http:", "    - match:", "        - headers:", "            x-chaos:", '              exact: "yes"',
          "      fault:", "        abort:", "          httpStatus: 503", "          percentage:", "            value: 100", "      route:",
          "        - destination:", "            host: payments", "    - route:", "        - destination:", "            host: payments")
_CHAOS_HDR = {"x-chaos": "yes"}

P1 = L(
    "mesh-practise-a-failure-safely", "Service mesh", "production", "Practise an outage without causing one",
    "Inject errors for marked requests only, leaving real users untouched.",
    simple="Fault injection makes the proxy return errors or delays on purpose, so you can see how callers cope.",
    analogy="A fire drill announced to one floor.",
    why="Error handling that has never run usually does not work.",
    words=["fault injection | deliberate errors", "abort | answer with an error code", "scope | who is affected", "game day | a planned failure exercise"],
    diagram="flowchart TD\n  r --> h{\"x-chaos: yes?\"}\n  h -->|yes| f[\"503 from proxy\"]\n  h -->|no| ok[\"payments\"]",
    parts=["match | limits the blast radius | everyone gets errors", "fault | creates the failure | nothing is exercised", "removal | ends the drill | the fault is forgotten"],
    failures=["Real users see errors | fault on the default route | move it under the match", "No errors in the test | header not sent | check the name",
              "Drill left running | no clean up step | delete or reapply the normal route"],
    real="Agree the time, the scope and how to stop before injecting anything into production.",
    **_on("delivery-mesh-fault"),
    steps=[
        _apply("fault", "Inject for testers only", "Rewrite routing.yaml: x-chaos yes gets an abort with 503; everyone else goes to payments as before. Apply.",
               _mesh(lambda probe: _all(probe(_PAY, headers=_CHAOS_HDR)[0], 503) and _all(probe(_PAY)[0]),
                     "Marked requests must get 503 and normal ones 200."),
               "routing.yaml", write("routing.yaml", *_CHAOS), ["fault.abort.httpStatus with a percentage, under the match rule."]),
        _curl("marked", "Send a marked request", "See the failure.", f"curl -i -H 'x-chaos: yes' {_PAY}", r"curl\s+.*x-chaos.*payments", "503 fault filter abort."),
        _curl("normal", "Send a normal one", "Users are unaffected.", f"curl -i {_PAY}", r"curl\s+-i\s+\S*payments", "200."),
    ],
    ask=("Where should a drill's fault be placed?", "Under a match that only test requests meet", ["On the default route", "On the gateway for all", "In the application code"],
         "Scope decides who is hurt."),
)

_ENTRY = ("apiVersion: networking.istio.io/v1", "kind: ServiceEntry", "metadata:", "  name: bank-api", "  namespace: shop", "spec:",
          "  hosts: [api.bank.example.com]", "  location: MESH_EXTERNAL", "  resolution: DNS", "  ports:", "    - number: 80",
          "      name: http", "      protocol: HTTP")
_BANK = "http://api.bank.example.com/status"

P2 = L(
    "mesh-register-the-one-external-api", "Service mesh", "production", "Allow one outside address, not all",
    "The mesh blocks unknown destinations: register the bank API and nothing else.",
    simple="With REGISTRY_ONLY, workloads may only call destinations the mesh knows. A ServiceEntry adds one.",
    analogy="A phone that dials only saved contacts.",
    why="Open egress lets a compromised pod send data anywhere.",
    words=["egress | traffic leaving the mesh", "ServiceEntry | adds an outside service to the registry", "REGISTRY_ONLY | block the unknown",
           "BlackHoleCluster | where blocked requests end"],
    diagram="flowchart LR\n  pod --> proxy{\"in registry?\"}\n  proxy -->|yes| bank[\"api.bank.example.com\"]\n  proxy -->|no| hole[\"502 BlackHole\"]",
    parts=["outbound policy | default for unknowns | anything leaves", "ServiceEntry | names what is allowed | the integration fails", "review | keeps the list short | the list grows for ever"],
    failures=["502 to an outside API | is it registered | add a ServiceEntry", "Still blocked | host spelling | match exactly",
              "Everything reachable | policy is ALLOW_ANY | tighten it"],
    real="Sidecar rules can be bypassed by a hostile pod; enforce egress with network policy or an egress gateway too.",
    **_on("delivery-mesh-egress"),
    steps=[
        _curl("blocked", "Call the bank", "What does the mesh answer?", f"curl -i {_BANK}", r"curl\s+.*api\.bank\.example\.com", "502."),
        _apply("register", "Register it", "In egress.yaml add a ServiceEntry for api.bank.example.com, HTTP port 80, MESH_EXTERNAL, DNS. Apply.",
               _mesh(lambda probe: _all(probe(_BANK, n=2)[0]) and _all(probe("http://files.example.net/", n=2)[0], 502),
                     "The bank must answer while other outside hosts stay blocked."),
               "egress.yaml", write("egress.yaml", *_ENTRY), ["hosts, location, resolution and ports."]),
        _curl("allowed", "Call again", "It goes through now.", f"curl -i {_BANK}", r"curl\s+.*api\.bank\.example\.com", "200."),
        _curl("still", "Try another host", "Still blocked.", "curl -i http://files.example.net/", r"curl\s+.*files\.example\.net", "502."),
    ],
    ask=("Why keep REGISTRY_ONLY instead of switching to ALLOW_ANY?", "Only reviewed destinations can be reached",
         ["It is faster", "It encrypts everything", "It adds replicas"], "The registry is an allow list."),
)

LESSONS: tuple = (B1, B2, I1, I2, A1, A2, P1, P2)
ANSWER_ONLY: tuple = ()
