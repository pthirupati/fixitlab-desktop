@course
title: Service Mesh with Istio: Zero to Hero
topic: Service Mesh
summary: Sidecars, traffic control, mutual TLS and mesh troubleshooting, from the first injected pod to production rollout.
reading: the Istio documentation (istio.io/latest/docs) and the Envoy documentation on response flags.

@@ 1 What a mesh does and when to use one
== why
Once an application is split into many services, every one of them needs timeouts, retries, encryption, access rules and metrics for the calls it makes. Writing that into each program, in each language, does not stay consistent. A service mesh moves it out of the program: a proxy sits next to every workload, all traffic passes through the proxies, and one control plane configures them.

```mermaid
flowchart LR
  cp["istiod (control plane)"]
  subgraph a["Pod: cart"]
    A["cart app"] --> EA["Envoy sidecar"]
  end
  subgraph b["Pod: payments"]
    EB["Envoy sidecar"] --> B["payments app"]
  end
  EA -- "mutual TLS" --> EB
  cp -. "routes, certificates, policy" .-> EA
  cp -. "routes, certificates, policy" .-> EB
```

The control plane never carries application traffic. If `istiod` stops, running proxies keep the last configuration they received; new pods cannot get one.

A mesh costs memory and a little latency per hop, and adds a component to upgrade. With three services, a library or plain Kubernetes objects are usually enough.
== concepts
| Term | Meaning | Where you see it |
|---|---|---|
| Data plane | The proxies that carry traffic | `istio-proxy` container in each pod |
| Control plane | Turns your objects into proxy configuration | `istiod` in `istio-system` |
| Sidecar injection | A webhook adds the proxy when the pod is created | namespace label `istio-injection=enabled` |
| Ambient mode | A per-node proxy plus optional waypoints instead of sidecars | `ztunnel` daemonset |
== example
Put an application into the mesh. Injection happens when a pod is created, so existing pods must be restarted.

```bash
$ kubectl get pods -n shop
NAME                        READY   STATUS    RESTARTS   AGE
cart-6d9c7b8f5-2kqzp        1/1     Running   0          3d
$ kubectl label namespace shop istio-injection=enabled
namespace/shop labeled
$ kubectl rollout restart deployment -n shop
deployment.apps/cart restarted
$ kubectl get pods -n shop
NAME                        READY   STATUS    RESTARTS   AGE
cart-7f8b9d6c4-9xvbn        2/2     Running   0          40s
```

`2/2` is the sign that the proxy is there. Then run `istioctl analyze -n shop`; it reports configuration that will not do what you expect.
== flow
```mermaid
sequenceDiagram
  participant Cart as cart app
  participant EA as cart sidecar
  participant EB as payments sidecar
  participant Pay as payments app
  Cart->>EA: HTTP request (plain, inside the pod)
  EA->>EB: same request over mutual TLS
  EB->>Pay: plain request inside the pod
  Pay-->>Cart: response, back the same way
```
== fail
**1. Pods stay `1/1` after labelling the namespace.**

Injection only happens at pod creation. Restart the deployment, and check the label with `kubectl get ns shop --show-labels`.

**2. The application fails at start-up because its first outbound call is refused.**

The app started before the proxy was ready. Set `holdApplicationUntilProxyStarts: true` in the proxy configuration, or use native sidecar containers on a Kubernetes and Istio version that support them.

**3. A Job never completes.**

The application container exits but the sidecar keeps running. Use native sidecars, or tell the proxy to quit when the job finishes.
== real
Platform teams roll a mesh in namespace by namespace, starting with a service that is easy to roll back. They watch added latency and proxy memory before and after, and agree who owns mesh upgrades before the first production namespace joins.
== quiz
? A pod shows 1/1 after you label its namespace for injection. Why?
+ The label acts only when a pod is created, so the pod must be restarted
- istiod needs about an hour to notice the label
- The sidecar is hidden from the READY column
- Injection only works on namespaces with no running pods, ever
= The mutating webhook changes pod specs at admission time.
? istiod is down. What happens to traffic between pods that are already running?
+ It keeps flowing with the last configuration the proxies received
- It stops at once because istiod relays each request
- It falls back to plain Kubernetes routing without policy
- Only traffic inside one node continues
= The control plane configures proxies; it is not in the request path.

@@ 2 Routing and canary releases
== why
Kubernetes balances a Service evenly over its pods, so a new version receives traffic in proportion to how many pods it has. A mesh separates the two: you can run one pod of the new version and send it 5% of requests, or only the requests that carry a test header.

```mermaid
flowchart LR
  client["Caller's sidecar"] --> vs["VirtualService: which requests go where"]
  vs --> dr["DestinationRule: what the subsets are"]
  dr -- "95%" --> v1["pods version=v1"]
  dr -- "5%" --> v2["pods version=v2"]
```

The rule is applied by the caller's proxy, not by the service being called. That is why a caller outside the mesh ignores it.
== concepts
| Object | Decides | Common mistake |
|---|---|---|
| VirtualService | Matching, weights, timeouts, retries | host written differently from what callers use |
| DestinationRule | Subsets by pod label, load balancing, connection limits | subset labels that match no pod |
| Gateway | Which ports and hosts the edge proxy accepts | no VirtualService bound to it |
== example
```bash
$ cat canary.yaml
apiVersion: networking.istio.io/v1
kind: DestinationRule
metadata: {name: reviews, namespace: shop}
spec:
  host: reviews
  subsets:
  - {name: v1, labels: {version: v1}}
  - {name: v2, labels: {version: v2}}
---
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata: {name: reviews, namespace: shop}
spec:
  hosts: [reviews]
  http:
  - route:
    - {destination: {host: reviews, subset: v1}, weight: 95}
    - {destination: {host: reviews, subset: v2}, weight: 5}
$ kubectl apply -f canary.yaml
destinationrule.networking.istio.io/reviews created
virtualservice.networking.istio.io/reviews created
```

Apply the DestinationRule before (or with) the VirtualService that names its subsets. Confirm what a caller's proxy actually holds with `istioctl proxy-config routes <pod> -n shop`.
== flow
```mermaid
sequenceDiagram
  participant Op as Operator
  participant API as Kubernetes API
  participant D as istiod
  participant E as caller sidecar
  Op->>API: apply VirtualService with weights
  D->>API: watch sees the change
  D->>E: push new routes
  E->>E: next requests are split 95 / 5
```
== fail
**1. Requests return 503 right after applying the VirtualService.**

The route names a subset that does not exist yet or matches no pods. Check `kubectl get pods --show-labels` against the DestinationRule subsets.

**2. All traffic still goes to both versions evenly.**

The callers are not in the mesh, or the Service port is not recognised as HTTP. Name the port `http` (or set `appProtocol: http`); weighted HTTP routing needs the proxy to know the protocol.

**3. The route works inside the cluster but not from the browser.**

The VirtualService is not attached to the ingress Gateway. Add the gateway under `gateways:` and use the external host name under `hosts:`.
== real
A release pipeline raises the weight in steps (5, 25, 50, 100) and compares error rate and latency of the two versions at each step. Rolling back is one change to the weights, with no pods to rebuild.
== quiz
? Which proxy applies a VirtualService weight?
+ The caller's proxy
- The called service's proxy
- istiod, for every request
- The kubelet on the destination node
= Routing decisions are made on the client side of each hop.
? A canary returns 503 and the subset labels match no pod. What fixes it?
+ Make the pod labels and the DestinationRule subset labels agree
- Raise the VirtualService timeout
- Restart istiod
- Add more replicas to v1
= An empty subset has no endpoints to send to.

@@ 3 Timeouts, retries and circuit breaking
== why
A slow dependency is worse than a dead one: callers wait, their own workers fill up, and the slowness spreads upstream. Timeouts bound the wait, a small number of retries hides brief errors, and connection limits with outlier detection stop one bad pod or a traffic burst from taking the rest down.

```mermaid
flowchart LR
  caller["caller"] --> t{"within timeout?"}
  t -- yes --> ok["response"]
  t -- no --> r{"retry budget left?"}
  r -- yes --> other["try another endpoint"]
  r -- no --> err["504 to the caller"]
  other --> t
```

Retries multiply load. Three layers that each retry three times can turn one request into many at the bottom, so retry in one place and only for requests that are safe to repeat.
== concepts
| Setting | Object | Effect |
|---|---|---|
| `timeout` | VirtualService | whole request, including retries |
| `retries.attempts`, `perTryTimeout`, `retryOn` | VirtualService | how often and on what |
| `connectionPool` | DestinationRule | caps connections and pending requests |
| `outlierDetection` | DestinationRule | ejects an endpoint that keeps failing |
== example
```bash
$ cat ratings.yaml
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata: {name: ratings, namespace: shop}
spec:
  hosts: [ratings]
  http:
  - route: [{destination: {host: ratings}}]
    timeout: 2s
    retries: {attempts: 2, perTryTimeout: 800ms, retryOn: "5xx,connect-failure,reset"}
---
apiVersion: networking.istio.io/v1
kind: DestinationRule
metadata: {name: ratings, namespace: shop}
spec:
  host: ratings
  trafficPolicy:
    outlierDetection: {consecutive5xxErrors: 5, interval: 30s, baseEjectionTime: 30s, maxEjectionPercent: 50}
$ kubectl apply -f ratings.yaml
virtualservice.networking.istio.io/ratings created
destinationrule.networking.istio.io/ratings created
```
== flow
```mermaid
sequenceDiagram
  participant E as caller sidecar
  participant P1 as ratings pod 1
  participant P2 as ratings pod 2
  E->>P1: request
  P1-->>E: 503
  E->>P2: retry
  P2-->>E: 200
  Note over E,P1: after 5 errors in a row pod 1 is ejected for 30s
```
== fail
**1. Callers get `upstream request timeout` with status 504.**

The route timeout is shorter than the service needs. Measure the real latency percentile first; raising the timeout without that only hides the problem.

**2. A payment is charged twice.**

A non-repeatable request was retried. Turn retries off for that route (`attempts: 0`) or make the operation idempotent with a request key.

**3. Response flag `UO` appears in the access log.**

The connection pool limit was reached and the proxy refused the request. Either the limit is too low or the service is not keeping up.
== real
Teams set timeouts from measured p99 latency plus headroom, and review them when a dependency changes. After an incident, the access-log response flag is often the quickest way to tell a mesh limit from an application error.
== quiz
? Three services in a chain each retry 3 times. What is the risk?
+ One failing request can multiply into many calls to the last service
- The mesh rejects the configuration
- Only the first retry is ever sent
- Retries cancel each other and nothing is retried
= Retries at every layer multiply the load exactly when the dependency is weakest.
? What does outlier detection do?
+ Temporarily removes an endpoint that keeps returning errors
- Deletes the failing pod
- Retries forever on the same pod
- Lowers the request timeout
= Ejection is local to the caller's proxy and ends after the ejection time.

@@ 4 Mutual TLS and authorisation
== why
Inside a cluster, traffic is often plain text and any pod can call any other. The mesh gives each workload a certificate tied to its service account, encrypts traffic between proxies, and lets you say which identities may call what.

```mermaid
flowchart LR
  sa1["cart: serviceaccount cart"] -- "certificate spiffe://cluster.local/ns/shop/sa/cart" --> p["payments sidecar"]
  p --> a{"AuthorizationPolicy allows this identity?"}
  a -- yes --> app["payments app"]
  a -- no --> deny["403 RBAC: access denied"]
```

`PERMISSIVE` mode accepts both plain and mutual TLS, which is how you migrate. `STRICT` refuses plain text.
== concepts
| Object | Answers | Scope rule |
|---|---|---|
| PeerAuthentication | Is plain text accepted? | mesh, namespace or workload |
| AuthorizationPolicy | Who may do what? | once an ALLOW policy selects a workload, everything not allowed is denied |
| RequestAuthentication | Is this end-user token valid? | needs an AuthorizationPolicy to require a token |
== example
```bash
$ cat payments-security.yaml
apiVersion: security.istio.io/v1
kind: PeerAuthentication
metadata: {name: default, namespace: shop}
spec:
  mtls: {mode: STRICT}
---
apiVersion: security.istio.io/v1
kind: AuthorizationPolicy
metadata: {name: payments-from-cart, namespace: shop}
spec:
  selector: {matchLabels: {app: payments}}
  action: ALLOW
  rules:
  - from: [{source: {principals: ["cluster.local/ns/shop/sa/cart"]}}]
    to: [{operation: {methods: ["POST"], paths: ["/charge"]}}]
$ kubectl apply -f payments-security.yaml
peerauthentication.security.istio.io/default created
authorizationpolicy.security.istio.io/payments-from-cart created
$ kubectl exec -n shop deploy/frontend -c frontend -- curl -s -X POST http://payments/charge
RBAC: access denied
```
== flow
```mermaid
sequenceDiagram
  participant F as frontend sidecar
  participant P as payments sidecar
  F->>P: TLS handshake with frontend's certificate
  P->>P: identity is sa/frontend
  P->>P: no ALLOW rule matches
  P-->>F: 403 RBAC: access denied
```
== fail
**1. After switching to `STRICT`, a monitoring scraper or legacy job gets connection resets.**

It has no sidecar and sends plain text. Bring it into the mesh, or allow that one port with `portLevelMtls`.

**2. Everything to a service returns `RBAC: access denied`.**

An ALLOW policy selects the workload and no rule matches. Check the principal string (namespace and service account) and the path.

**3. A rule on HTTP paths has no effect on a TCP service.**

HTTP fields cannot be matched on plain TCP. Name the port protocol correctly, or restrict by identity and port.
== real
A common path: turn on the mesh in `PERMISSIVE`, use telemetry to list callers that still send plain text, fix them, then move to `STRICT`. Authorisation is added service by service, starting with the ones that handle money or personal data.
== quiz
? A workload has one ALLOW AuthorizationPolicy. A request matches none of its rules. Result?
+ It is denied
- It is allowed, ALLOW rules only add access
- It is logged and allowed
- It is sent to another replica
= The presence of an ALLOW policy makes everything unmatched denied for the selected workload.
? Which mode accepts both plain text and mutual TLS?
+ PERMISSIVE
- STRICT
- DISABLE
- ISOLATED
= PERMISSIVE exists so workloads can be migrated without an outage.

@@ 5 Observability and debugging
== why
Because every request passes through a proxy, the mesh can report request rate, errors and latency for each pair of services without code changes, write access logs, and start trace spans. When something fails, the proxy's view tells you whether the request left the caller, reached the destination, and who refused it.

```mermaid
flowchart LR
  e["Envoy proxies"] --> m["Metrics (istio_requests_total) to Prometheus"]
  e --> l["Access logs with response flags"]
  e --> t["Trace spans to a tracing backend"]
  m --> g["Dashboards and alerts"]
```

One limit matters: the proxy can create spans, but your application must copy the trace headers from the incoming request to its outgoing calls, or each hop appears as a separate trace.
== concepts
| Command | Shows | Use when |
|---|---|---|
| `istioctl proxy-status` | whether each proxy is in sync with istiod | a change seems to be ignored |
| `istioctl proxy-config routes/clusters/endpoints <pod>` | what that proxy really holds | routing surprises |
| `istioctl analyze` | configuration problems | before and after applying |
| `kubectl logs <pod> -c istio-proxy` | access log and proxy errors | 4xx/5xx investigation |

Response flags to know: `NR` no route configured, `UH` no healthy upstream, `UF` upstream connection failure, `UO` overflow (circuit breaking), `URX` retry limit exceeded.
== example
Access logging must be enabled (the demo profile does this, or use a Telemetry resource).

```bash
$ istioctl proxy-status
NAME                          CDS      LDS      EDS      RDS
cart-7f8b9d6c4-9xvbn.shop     SYNCED   SYNCED   SYNCED   SYNCED
$ kubectl logs -n shop deploy/cart -c istio-proxy --tail=1
"GET /price HTTP/1.1" 503 UH no_healthy_upstream ... "pricing:8080"
$ istioctl proxy-config endpoints deploy/cart -n shop | grep pricing
10.244.1.14:8080   UNHEALTHY   OK   outbound|8080||pricing.shop.svc.cluster.local
```

`UH` with an unhealthy endpoint says the route is fine and the pods behind it are the problem.
== flow
```mermaid
sequenceDiagram
  participant You
  participant Log as caller proxy log
  participant Cfg as proxy-config
  participant Pod as destination pod
  You->>Log: read status and response flag
  You->>Cfg: check routes and endpoints
  You->>Pod: check readiness and app logs
  You->>You: change one thing and repeat the request
```
== fail
**1. Traces show one span per service and never join up.**

The application does not forward trace headers. Copy `traceparent` (or the B3 headers your setup uses) onto outgoing requests.

**2. A proxy shows `STALE` in `istioctl proxy-status`.**

It has not acknowledged the latest push. Look at istiod logs and the pod's network path to istiod.

**3. Metrics for a service are missing.**

The pod has no sidecar, or traffic to that port is excluded from interception. Check `2/2` readiness and the traffic annotations.
== real
On call, the order is: dashboard for which edge is failing, proxy log for the response flag, then `proxy-config` if the configuration looks wrong. It avoids restarting healthy services while the real fault is one hop away.
== quiz
? The access log shows response flag NR. What does it mean?
+ The proxy has no route configured for the request
- The upstream refused the TLS handshake
- The request was rate limited
- The response was served from cache
= NR points at routing configuration, not at the destination pods.
? Why can traces be broken even with sidecars everywhere?
+ The application does not forward the trace headers to its outgoing calls
- Envoy cannot create spans
- Tracing requires STRICT mutual TLS
- Traces only work between two services
= Only the application knows which incoming request caused an outgoing one.

@@ 6 Upgrades and production rollout
== why
The mesh sits in every request path, so upgrading it is a change to all services at once unless you stage it. Revision-based (canary) upgrades run a second control plane beside the old one, and namespaces move across one at a time.

```mermaid
flowchart TB
  old["istiod (old revision)"] --> n1["namespace payments"]
  old --> n2["namespace search"]
  new["istiod (new revision)"] --> n3["namespace test: moved first"]
  n3 --> check{"errors and latency unchanged?"}
  check -- yes --> move["move next namespace and restart its pods"]
  check -- no --> back["relabel to the old revision and restart"]
```

Proxies change only when pods restart, so plan restarts, and keep PodDisruptionBudgets in place.
== concepts
| Step | What to verify | Rollback |
|---|---|---|
| Pre-check | `istioctl x precheck` passes | do not start |
| Install new revision | new istiod is Ready | uninstall the revision |
| Move one namespace | `proxy-status` shows the new version, errors flat | relabel, restart |
| Remove old control plane | no proxy still points at it | reinstall from saved config |
== example
```bash
$ istioctl x precheck
✔ No issues found when checking the cluster. Istio is safe to install or upgrade!
$ istioctl install --revision=canary -y
✔ Installation complete
$ kubectl label namespace test istio-injection- istio.io/rev=canary --overwrite
namespace/test labeled
$ kubectl rollout restart deployment -n test
deployment.apps/web restarted
$ istioctl proxy-status | grep .test
```

The last command shows which control plane each proxy in `test` is connected to and its version; check it before moving on.
== flow
```mermaid
sequenceDiagram
  participant Op as Operator
  participant New as istiod canary
  participant NS as namespace test
  Op->>New: install second revision
  Op->>NS: relabel and restart pods
  NS->>New: new sidecars connect
  Op->>Op: compare error rate and latency
  Op->>NS: proceed or relabel back
```
== fail
**1. Pods have no sidecar after changing labels.**

`istio-injection=enabled` takes precedence over `istio.io/rev`. Remove the old label when you add the revision label.

**2. An upgrade skips several minor versions and configuration stops being accepted.**

Upgrade one minor version at a time unless the release notes say a larger skip is supported, and read the upgrade notes for removed settings.

**3. Memory use grows with the number of services.**

By default every proxy receives configuration for every service. Limit what each namespace sees with a `Sidecar` resource.
== real
A production change ticket lists the namespaces in order, the dashboards to watch, the person who can roll back, and a pause between steps long enough to see a full traffic cycle for the critical ones.
== quiz
? When do workloads actually start using a new proxy version?
+ When their pods are restarted and injected again
- As soon as the new istiod is installed
- After one day
- Never, the proxy version is fixed per cluster
= The sidecar image is chosen at pod creation.
? What limits the configuration each proxy receives?
+ A Sidecar resource
- A VirtualService weight
- A PeerAuthentication
- A PodDisruptionBudget
= Scoping egress hosts reduces proxy memory and push size.
