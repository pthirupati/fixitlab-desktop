"""Kubernetes Platform Engineering: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "kubernetes-platform-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-pods-deployments-and-services": Entry(
        explain="""A platform team does not deploy one application; it decides how every application is deployed. Pods, Deployments and Services are the raw parts, and the platform's job is to turn them into a **paved road**: a template that is correct by default, so a developer supplies a name, an image and a port and gets something production ready.

That template should settle the questions each team would otherwise answer differently. At least two replicas, spread across zones with topology spread constraints. A PodDisruptionBudget so node maintenance cannot take all of them. Readiness and liveness probes on agreed paths. Resource requests (required) and a memory limit. A non-root security context. A `preStop` delay and graceful shutdown. Standard labels (`app.kubernetes.io/name` and friends) so cost, metrics and ownership can be grouped.

The guardrails are enforced, not merely documented. **LimitRange** fills in default requests in a namespace, and admission policy rejects what is missing.

**PriorityClass** decides who yields when the cluster is full: a high priority Pod can preempt lower priority ones. Reserve high values for the few services that justify it, or priority stops meaning anything.

The trade-off is flexibility. Offer a documented way to deviate, with review, or teams will bypass the platform altogether.""",
        diagram="""developer: name, image, port, size
        |
        v
platform template --> Deployment (2+ replicas, probes, requests, securityContext)
                  --> Service      --> PodDisruptionBudget   --> ServiceMonitor
        |
   admission policy rejects anything missing --> cluster""",
        example="""**A new service in a shared cluster.** A team wants to run `quotes`. Peak is 120 requests per second and one Pod handles about 60 in load tests, so two Pods carry the peak with nothing to spare. Choose three, so the loss of one still leaves enough, and a budget of `minAvailable: 2`.

Illustrative output (not captured from a live system):

```bash
$ kubectl get deploy,svc,pdb -n quotes
NAME                     READY   UP-TO-DATE   AVAILABLE
deployment.apps/quotes   3/3     3            3
NAME             TYPE        CLUSTER-IP      PORT(S)
service/quotes   ClusterIP   10.96.40.12     80/TCP
NAME                                MIN AVAILABLE   ALLOWED DISRUPTIONS
poddisruptionbudget.policy/quotes   2               1
```

One allowed disruption means a node can be drained. Had the team asked for `minAvailable: 3` with three replicas, ALLOWED DISRUPTIONS would be 0 and every node upgrade would stall, so the platform policy should reject that combination.""",
        commands="""kubectl get deploy -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,REPLICAS:.spec.replicas   # single replica apps
kubectl get pods -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,QOS:.status.qosClass      # BestEffort means no requests
kubectl get pdb -A                       # any budget allowing 0 disruptions will block maintenance
kubectl get limitrange -n quotes -o yaml # defaults injected into Pods
kubectl get priorityclass                # which priorities exist and which is the default
kubectl get pods -n quotes -o wide       # replicas on different nodes""",
        failures=(
            ("Node upgrades stall on one team's service", "kubectl get pdb shows ALLOWED DISRUPTIONS 0", "Keep the budget below the replica count so one Pod can be evicted"),
            ("Important service loses Pods when the cluster fills", "Events mentioning Preempted and the Pods' PriorityClass", "Assign priority classes deliberately and keep spare capacity"),
            ("Replicas all placed in one zone", "Node zone labels of each Pod", "Add a topology spread constraint on the zone label to the template"),
            ("Pods rejected with must specify memory", "kubectl describe quota and limitrange in the namespace", "Set requests and limits or provide LimitRange defaults"),
        ),
        real="""The paved road usually lives as a Helm library chart or Kustomize component, surfaced through a developer portal such as Backstage that creates the repository, pipeline and namespace together. CI renders and validates manifests before merge; Argo CD or Flux applies them; admission policy is the last line.

Platform teams measure adoption and reliability: time from new repository to first production deploy, share of workloads with requests and probes, and pages caused by platform faults. Template changes are versioned and rolled out gradually, because one bad default reaches hundreds of services at once. Ownership labels route alerts and cloud costs to the right team.""",
        quiz=(
            ("Which setting lets a namespace give Pods default resource requests?", "LimitRange", ("ResourceQuota", "PriorityClass", "PodDisruptionBudget"), "A quota caps totals; a LimitRange sets per-object defaults and bounds."),
            ("Three replicas and minAvailable 3. What happens during a node drain?", "Eviction is refused", ("One Pod is evicted", "The budget scales the Deployment up", "All three move together"), "No disruption is allowed."),
            ("Why should a platform change its shared template gradually?", "A faulty default affects many services at once", ("Templates cannot be versioned", "Deployments reject repeated updates", "The API server limits template size"), "The blast radius of a platform change is large."),
        ),
    ),
    _P + "02-configmaps-secrets-and-volumes": Entry(
        explain="""For a platform, the question is not how to mount a ConfigMap but where each value comes from and who may see it. Sort configuration into three kinds: settings that belong in Git, secrets that must never be in Git, and data that belongs on a volume or in a database.

Secrets usually come from a system of record: Vault or a cloud secret manager. Two common bridges exist. **External Secrets Operator** reads the store and writes a Kubernetes Secret on a schedule; applications need no change, but a copy lives in etcd. The **Secrets Store CSI Driver** mounts values into the Pod at start; it can avoid creating a Secret, but environment variables then need an optional sync. **Sealed Secrets** or SOPS keep encrypted values in Git for teams without a central store.

The operator or driver should authenticate with the Pod's own **workload identity** (a projected service account token exchanged with the cloud or Vault), not a long lived key stored in another Secret.

A **projected volume** combines Secret, ConfigMap, downward API and token sources in one directory. `immutable: true` protects a ConfigMap or Secret from edits and reduces API server watch load. Each is limited to 1 MiB.

For scratch space use `emptyDir` with a `sizeLimit`, and set ephemeral storage requests, otherwise one noisy Pod can fill a node's disk. `hostPath` ties a Pod to a node and exposes the host; block it outside system namespaces.""",
        diagram="""Vault / cloud secret manager  (system of record, audit, rotation)
        ^  workload identity
External Secrets Operator ---writes---> Secret ---volume/env---> Pod
Git ----ConfigMap (non-secret)----------------------------------^""",
        example="""**Rotating a database password without an outage.** Create a second database user rather than changing the password in place, so old and new Pods both work during the rollout. Update the value in the store, let the operator sync, restart the Deployment, then remove the old user.

Illustrative output (not captured from a live system):

```bash
$ kubectl get externalsecret -n shop
NAME       STORE    REFRESH INTERVAL   STATUS         READY
db-creds   vault    1h                 SecretSynced   True
$ kubectl annotate externalsecret db-creds -n shop force-sync=$(date +%s) --overwrite
externalsecret.external-secrets.io/db-creds annotated
$ kubectl rollout restart deployment/api -n shop
deployment.apps/api restarted
```

Waiting for the refresh interval would also work, but the annotation makes the change happen inside the change window. The restart is required because the application reads the value from an environment variable.""",
        commands="""kubectl get externalsecret,secretstore -A        # sync status of every external secret
kubectl describe externalsecret db-creds -n shop  # the provider error when a sync fails
kubectl get secret db-creds -n shop -o jsonpath='{.metadata.creationTimestamp}'   # age of the object
kubectl get pod api-0 -o jsonpath='{.spec.volumes}'   # where each mounted file comes from
kubectl auth can-i get secrets -n shop --as=jane@example.com   # who can read them
kubectl exec deploy/api -- ls -l /etc/creds      # files the application actually sees""",
        failures=(
            ("ExternalSecret status SecretSyncedError", "describe the ExternalSecret for the provider message", "Correct the store path or the permission of the workload identity"),
            ("Application still uses the old password after rotation", "Whether it reads an env variable or rereads a file", "Restart the workload after the Secret changes"),
            ("MountVolume.SetUp failed: secret not found", "describe pod and get secret in the same namespace", "Create the Secret in the Pod's namespace before the Pod starts"),
            ("Node disk fills and Pods are evicted for ephemeral storage", "describe pod eviction message naming ephemeral storage", "Set emptyDir size limits and ephemeral storage requests"),
        ),
        real="""Terraform creates the secret store, its policies and the identity bindings; application teams only declare which keys they need. The store's audit log shows which workload read which secret, and rotation is scheduled with an owner. CI scans repositories for committed credentials, and anything that was ever committed is treated as leaked and rotated, because removing it from history is not enough.

Monitoring alerts on failed syncs and on certificates or credentials near expiry. At scale the trouble is refresh intervals that hit provider rate limits, one SecretStore with access to everything so that any namespace can request any secret, and nobody knowing which services still use an old credential.""",
        quiz=(
            ("What is the advantage of workload identity for reading a secret store?", "No long lived credential has to be stored in the cluster", ("Secrets no longer need RBAC", "Values are never held in memory", "The store needs no policy"), "The Pod proves who it is with a short lived token."),
            ("Why create a second database user during rotation?", "Old and new Pods can both connect during the rollout", ("Kubernetes cannot update Secrets", "It encrypts the connection", "The operator requires two users"), "Changing one password in place breaks running Pods."),
            ("What limits the size of a ConfigMap or Secret?", "1 MiB per object", ("The node's memory", "64 KiB per namespace", "No limit applies"), "Larger data belongs on a volume or in object storage."),
        ),
    ),
    _P + "03-ingress-tls-and-external-dns": Entry(
        explain="""A platform should let a team publish an HTTPS hostname by committing a manifest. Three controllers cooperate to do that. The **ingress or gateway controller** routes traffic. **external-dns** watches Ingresses, Services or Gateway routes and creates matching records at the DNS provider. **cert-manager** obtains certificates and renews them before expiry.

external-dns keeps track of what it owns with extra TXT records tagged by an owner ID, so it does not overwrite records created by others. With `--policy=sync` it also deletes records; `upsert-only` never deletes. Restrict it to specific zones.

cert-manager uses an **Issuer** (namespaced) or **ClusterIssuer**. For a public ACME authority such as Let's Encrypt, a **Certificate** creates an Order and then Challenges that prove you control the name. **HTTP-01** serves a token at a URL, so the name must already resolve to you and port 80 must be reachable. **DNS-01** writes a TXT record, works for internal names and is the only option for wildcards, but needs write access to the zone.

Public authorities enforce rate limits, so test with the staging endpoint. Private services normally use an internal CA.

Multi-tenancy is the hard part: without a policy one team can claim another's hostname. The Gateway API helps, since the platform owns the Gateway and states which namespaces may attach routes.""",
        diagram="""team commits Ingress/HTTPRoute  host: pay.example.com
      |                 |                        |
external-dns       cert-manager            ingress/gateway controller
  creates A/CNAME    ACME order + challenge   routes host -> Service
  and owner TXT      stores TLS Secret -----> serves certificate""",
        example="""**A certificate that never becomes Ready.** A new internal host `tools.corp.example.com` uses an HTTP-01 issuer. The authority on the internet cannot reach a private address, so the challenge stays pending. Follow the chain of objects downward until one explains itself.

Illustrative output (not captured from a live system):

```bash
$ kubectl get certificate -n tools
NAME       READY   SECRET     AGE
tools-tls  False   tools-tls  20m
$ kubectl get challenge -n tools
NAME                    STATE     DOMAIN                   AGE
tools-tls-1-2873-9901   pending   tools.corp.example.com   20m
$ kubectl describe challenge -n tools
  Reason: Waiting for HTTP-01 challenge propagation: failed to perform self check GET request
```

Switch this name to a DNS-01 issuer for the public zone, or to the internal CA issuer. Do not delete and recreate repeatedly against the production endpoint: that spends the rate limit.""",
        commands="""kubectl get certificate -A                 # READY False or close to expiry
kubectl get certificaterequest,order,challenge -n tools   # follow the chain to the failing step
kubectl describe clusterissuer letsencrypt # account registration and readiness
kubectl logs -n external-dns deploy/external-dns --tail=30   # records created, skipped or denied
dig +short tools.corp.example.com          # what resolvers return now
dig +short TXT _acme-challenge.tools.corp.example.com   # DNS-01 record visible publicly
echo | openssl s_client -connect pay.example.com:443 -servername pay.example.com 2>/dev/null | openssl x509 -noout -enddate""",
        failures=(
            ("Challenge stays pending on self check", "Resolve the name and reach the challenge URL from outside", "Use DNS-01 or make port 80 reachable for the hostname"),
            ("external-dns does not create the record", "Its logs, domain filter and owner TXT records", "Allow the zone and remove the conflicting record it does not own"),
            ("429 rate limited from the ACME server", "Order status message and recent issuance attempts", "Test against the staging issuer and wait before retrying production"),
            ("Certificate expired although renewal is automatic", "Certificate conditions and cert-manager logs", "Fix the failing challenge or permission and alert well before expiry"),
        ),
        real="""Terraform creates zones, delegates a subdomain per cluster or environment and grants cert-manager and external-dns access to only that subdomain through workload identity. Admission policy restricts which hostnames each namespace may use.

Monitoring probes the public URL from outside (blackbox exporter or a synthetic check) for status and certificate expiry, because a controller can report success while users see an error. At scale, watch the authority's limits, keep certificate lifetimes in mind as public maximums are shrinking, and make sure a deleted preview environment also removes its DNS records, or a dangling name can be taken over.""",
        quiz=(
            ("Which ACME challenge can issue a wildcard certificate?", "DNS-01", ("HTTP-01", "TLS-ALPN-01", "Any of them"), "Wildcards require proof of control over DNS."),
            ("How does external-dns avoid overwriting records it did not create?", "It keeps ownership TXT records with an owner ID", ("It reads the zone file's comments", "It only creates wildcard records", "It asks cert-manager"), "Records without its ownership marker are left alone."),
            ("A Certificate is not Ready. Where is the detailed reason usually found?", "In the Order and Challenge objects it created", ("In the Service endpoints", "In kube-proxy logs", "In the node conditions"), "Follow the object chain downward."),
        ),
    ),
    _P + "04-rbac-psp-psa-and-network-policies": Entry(
        explain="""The platform view is tenancy: many teams share a cluster and each must be unable to harm the others. The **namespace** is the unit, and a namespace is only a boundary once you put controls on it: RBAC bindings, Pod Security labels, NetworkPolicies, quotas and limits, all created together.

**PodSecurityPolicy no longer exists.** It was deprecated in 1.21 and removed in 1.25. It was hard to reason about because which policy applied depended on who created the Pod, and it could change Pods. Migrate to **Pod Security Admission** (namespace labels, three fixed levels, no mutation) and add Kyverno, Gatekeeper or ValidatingAdmissionPolicy where you need custom rules, defaults or exceptions.

The built-in ClusterRoles `view`, `edit` and `admin` are good starting points when bound per namespace. `edit` can read Secrets and create Pods, so it is more powerful than the name suggests. Bind groups from the identity provider rather than people.

Network policy should begin with default deny, then allow DNS, ingress from the ingress controller, and declared dependencies. Standard policies cannot filter by DNS name or HTTP path; some CNIs add that, and egress gateways give external traffic a fixed address.

Namespaces do not isolate the kernel or the API server. For untrusted tenants use separate node pools, sandboxed runtimes, virtual clusters or separate clusters.""",
        diagram="""onboarding request (team, environment)
   -> Namespace + PSA labels
   -> RoleBinding  group:team-payments -> ClusterRole edit
   -> NetworkPolicy default-deny + allow DNS + allow ingress controller
   -> ResourceQuota + LimitRange""",
        example="""**Moving a cluster off PodSecurityPolicy.** Find out what would break before enforcing anything. A server side dry run labels nothing and reports which running Pods violate the level.

Illustrative output (not captured from a live system):

```bash
$ kubectl label --dry-run=server --overwrite ns --all pod-security.kubernetes.io/enforce=baseline
namespace/shop labeled (server dry run)
Warning: existing pods in namespace "monitoring" violate the new PodSecurity enforce level "baseline:latest"
Warning: node-exporter-7xq (and 5 other pods): host namespaces, hostPath volumes, hostPort
namespace/monitoring labeled (server dry run)
```

`monitoring` runs a node agent that needs host access: give that namespace `enforce=privileged` and restrict who can deploy into it. Enforce `baseline` elsewhere, with `warn=restricted` so teams see the next step. Note that dry run checks Pods that exist now, not jobs that run monthly.""",
        commands="""kubectl get ns -L pod-security.kubernetes.io/enforce   # namespaces with no level are unprotected
kubectl get networkpolicy -A                           # namespaces missing default deny
kubectl get clusterrolebindings -o wide | grep cluster-admin   # who holds full control
kubectl auth can-i create pods -n payments --as=bob@example.com --as-group=team-shop   # cross-team test
kubectl get rolebindings -n payments -o yaml           # subjects and referenced roles
kubectl describe quota -n payments                     # tenant capacity limits""",
        failures=(
            ("Manifests containing PodSecurityPolicy fail with no matches for kind", "The cluster version and the manifest kind", "Remove the PSP objects and use Pod Security Admission labels"),
            ("A team can read another team's Secrets", "ClusterRoleBindings naming that team's group", "Replace the cluster-wide binding with a RoleBinding in their namespace"),
            ("Application unreachable after default deny ingress", "Which namespace and labels the ingress controller Pods have", "Add an ingress rule allowing the controller namespace to reach the app port"),
            ("Monitoring agents rejected after enforcing baseline", "Events listing host namespaces or hostPath", "Keep node agents in a dedicated privileged namespace with tight RBAC"),
        ),
        real="""Onboarding is automated: a pull request adds a team, and GitOps creates the namespace with every control. The identity provider (Microsoft Entra ID, Okta) supplies groups through OIDC, so removing someone there removes cluster access. Terraform maps cloud identities to cluster roles on managed services.

Audit logs feed the SIEM, and periodic access reviews export bindings for sign-off. Break-glass cluster-admin exists but is time limited and alerts when used. The hard problems at scale are exceptions with no expiry date, shared namespaces that blur ownership, and policies added in enforce mode on a Friday that block an urgent release.""",
        quiz=(
            ("What replaced PodSecurityPolicy as the built-in mechanism?", "Pod Security Admission", ("NetworkPolicy", "RBAC aggregation", "PodDisruptionBudget"), "PSP was removed in 1.25."),
            ("Why is binding ClusterRole edit with a RoleBinding safe to reuse per team?", "The grant applies only inside that namespace", ("edit cannot read anything", "RoleBindings expire daily", "ClusterRoles are read only"), "The binding sets the scope."),
            ("Which isolation do namespaces alone not give?", "Separate kernels for untrusted workloads", ("Separate object names", "Separate RoleBindings", "Separate quotas"), "Pods of different namespaces can share a node and kernel."),
        ),
    ),
    _P + "05-helm-charts-and-releases": Entry(
        explain="""A chart is a directory: `Chart.yaml` (name, chart version, appVersion and dependencies), `values.yaml` (defaults), `templates/` (Go templates) and optionally `values.schema.json`. `helm install` merges your values over the defaults, renders the templates and sends the result to the API as one **release**.

Value precedence is simple and worth remembering: chart defaults, then each `-f` file in order, then `--set`, with later sources winning. Maps merge, lists are replaced whole.

`helm upgrade` compares the previous manifest, the live object and the new manifest (a three-way merge), so some manual changes survive and others do not. Each upgrade or rollback adds a revision. **Hooks** run Jobs at points such as pre-upgrade; a failing hook fails the release. `--wait` holds until resources are ready, and rolling back automatically on failure is `--atomic` in Helm 3, renamed `--rollback-on-failure` in Helm 4.

For a platform, the valuable form is a small number of well maintained charts: versioned with semantic versioning, published to an OCI registry, validated by a schema so a typo in values fails early, and tested by rendering in CI. Avoid charts with a switch for everything; they become a second programming language that nobody can review.

Remember the difference between chart version (the packaging) and appVersion (the software inside).""",
        diagram="""chart (templates + values.yaml)  +  values-prod.yaml  +  --set
                     |  render
                     v
              manifests --> API server --> release "shop" revision 7
                                             (record kept in a Secret)""",
        example="""**A value that was silently ignored.** A team set `replicas: 6` but the template reads `replicaCount`. Helm renders happily with the default of 2, and peak traffic finds out. Render and diff before upgrading, and add a schema that rejects unknown keys.

Illustrative output (not captured from a live system):

```bash
$ helm template shop ./shop -f values-prod.yaml | grep -m1 'replicas:'
  replicas: 2
$ helm get values shop -n shop
USER-SUPPLIED VALUES:
replicas: 6
$ helm lint ./shop -f values-prod.yaml --strict
==> Linting ./shop
Error: values don't meet the specifications of the schema(s)
```

The lint failure appears once `values.schema.json` sets `additionalProperties: false`. CI runs this on every pull request, so the mistake is caught by a machine instead of an incident.""",
        commands="""helm lint ./shop -f values-prod.yaml              # template and schema errors
helm template shop ./shop -f values-prod.yaml     # exactly what would be applied
helm upgrade shop ./shop -n shop -f values-prod.yaml --dry-run=server   # ask the API server too
helm get values shop -n shop --all                # computed values in the running release
helm get manifest shop -n shop                    # what Helm believes it installed
helm history shop -n shop                         # revisions and their status
helm package ./shop && helm push shop-1.4.0.tgz oci://registry.example.com/charts   # publish""",
        failures=(
            ("another operation (install/upgrade/rollback) is in progress", "helm history shows a pending status", "Roll back to the last deployed revision once no other job is running"),
            ("cannot re-use a name that is still in use", "helm list -a in the namespace", "Use helm upgrade --install so reruns are safe"),
            ("Upgrade fails with field is immutable", "Which object and field the error names, often a selector", "Replace that object deliberately in a planned step or keep the field unchanged"),
            ("A setting in the values file has no effect", "helm template output and the template's key names", "Use the key the template reads and enforce it with a values schema"),
        ),
        real="""Chart sources live in Git, CI lints, renders and scans them, and publishes signed versions to an internal registry. Environments differ only in values files. In GitOps setups Argo CD renders the chart itself, so `helm list` shows nothing for those applications and rollback is a Git revert; know which model a cluster uses before acting.

Third party charts are pinned, reviewed on upgrade and mirrored internally, with attention to their RBAC and default passwords. At scale the problems are dozens of forked copies of one chart, CRDs that Helm will not upgrade, and release Secrets exposing values to anyone who can read Secrets in that namespace.""",
        quiz=(
            ("Which wins: values.yaml, a -f file or --set?", "--set", ("values.yaml", "The -f file", "Whichever is alphabetically last"), "Later and more specific sources override earlier ones."),
            ("Where does Helm keep release history by default?", "In Secrets in the release namespace", ("In a local file on the laptop only", "In the chart repository", "In a ConfigMap in kube-system"), "That is why it works from any machine with access."),
            ("What does a values.schema.json file give you?", "Validation of supplied values before rendering", ("Automatic rollback", "Encryption of secrets", "CRD upgrades"), "Bad input fails early."),
        ),
    ),
    _P + "06-observability:-metrics-logs-traces": Entry(
        explain="""Observability answers questions about a running system from the outside. **Metrics** are numbers over time: cheap, good for alerting and trends. **Logs** are detailed events. **Traces** follow one request across services and show where the time went.

Metrics: **Prometheus** discovers targets through the Kubernetes API and pulls (scrapes) an HTTP endpoint from each. With the Prometheus Operator a team adds a ServiceMonitor to be scraped. Useful sources are your application, kubelet and cAdvisor (container use), **node-exporter** (machines) and **kube-state-metrics** (object state). metrics-server is a different thing: it feeds `kubectl top` and autoscalers and keeps no history.

Logs: containers write to stdout and stderr, the runtime writes files on the node, and an agent (Fluent Bit, Vector, the OpenTelemetry Collector) ships them to Loki or Elasticsearch. Node files are rotated and disappear with the Pod.

Traces: applications use **OpenTelemetry** to create spans and pass the trace context in request headers; a collector sends them to Tempo or Jaeger. Sampling keeps cost manageable. A trace breaks wherever a service fails to forward the context.

Alert on what users feel (error rate, latency, availability against a service level objective), and keep cause-level metrics for diagnosis. The main cost and stability risk is **cardinality**: a label such as user ID creates a new series for every value and can exhaust Prometheus memory.""",
        diagram="""app /metrics   <--scrape--  Prometheus -> Alertmanager -> pager
app stdout     -> node log file -> agent DaemonSet -> Loki/Elasticsearch
app OTLP spans -> OpenTelemetry Collector -> Tempo/Jaeger
                            Grafana queries all three""",
        example="""**Alert to cause.** Checkout latency breaches its objective. The metric says which route; a slow trace shows 2 seconds spent in one call to `inventory`; inventory logs for that trace ID show connection pool waits. Three tools, one shared identifier, which is why logs should include the trace ID.

Illustrative output (not captured from a live system):

```bash
$ kubectl top pods -n shop
NAME                  CPU(cores)   MEMORY(bytes)
checkout-6f9-2ks      210m         312Mi
inventory-7bd-x4p     95m          188Mi
$ kubectl logs -n shop deploy/inventory --since=5m | grep 4bf92f35
level=warn msg="waited for db connection" wait=1.9s trace_id=4bf92f35
```

CPU is low, so scaling on CPU would not have helped. The query for the latency alert is `histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))`.""",
        commands="""kubectl get servicemonitor -A                  # what the Prometheus Operator will scrape
kubectl port-forward -n monitoring svc/prometheus-operated 9090   # then open /targets to find DOWN scrapes
kubectl top nodes                              # current use; needs metrics-server
kubectl logs deploy/inventory --since=10m      # recent logs from one Pod of the Deployment
kubectl logs -n logging ds/fluent-bit --tail=20   # is the shipper dropping or failing
kubectl get --raw /api/v1/nodes/worker-1/proxy/metrics/cadvisor | head   # raw container metrics""",
        failures=(
            ("Target missing from Prometheus", "ServiceMonitor selector, Service port name and the operator's namespace selectors", "Make the ServiceMonitor labels and port name match the Service"),
            ("Prometheus OOMKilled after a release", "TSDB status page for the metrics with the most series", "Remove the unbounded label from the instrumentation or drop it at scrape time"),
            ("Logs missing for a crashed Pod", "Whether the agent runs on that node and its errors", "Ship logs off the node with a DaemonSet agent and check its buffer limits"),
            ("Traces are broken into separate pieces", "Request headers between the two services", "Propagate the trace context on outgoing calls"),
        ),
        real="""The platform team runs the stack (often the kube-prometheus-stack chart, installed by GitOps) and offers defaults: standard dashboards, alerts for every service and a logging format. Long term and multi-cluster metrics go to Thanos, Mimir or a managed service. Alertmanager routes by team label to the on-call tool.

Cost is managed actively: retention per signal, trace sampling and log levels. Access to logs is controlled because they often contain personal data. The failure that hurts most is a monitoring stack sharing fate with what it monitors, so critical alerting includes an external check and an always-firing watchdog alert that pages if it stops.""",
        quiz=(
            ("Which component exposes the desired and available replica counts as metrics?", "kube-state-metrics", ("metrics-server", "node-exporter", "cAdvisor"), "It turns API object state into metrics."),
            ("Why is a user ID a bad metric label?", "Each value creates a new time series", ("Labels cannot contain numbers", "It disables alerting", "Prometheus cannot scrape it"), "Cardinality drives memory use."),
            ("What is needed for one trace to span several services?", "Each service forwards the trace context", ("All services share one Pod", "The same log level everywhere", "A single replica per service"), "Context propagation links the spans."),
        ),
    ),
    _P + "07-cluster-autoscaling-and-quotas": Entry(
        explain="""Autoscaling works at two levels. The **Horizontal Pod Autoscaler** adds Pods from metrics. A **node autoscaler** adds machines when Pods cannot be scheduled. The **Vertical Pod Autoscaler** adjusts requests and should not act on the same CPU or memory signal as an HPA.

The **Cluster Autoscaler** looks for unschedulable Pods, simulates whether a node from a configured group would fit them and grows that group. It removes nodes whose requests are low (below half by default) for a while (10 minutes by default) if their Pods can move elsewhere. **Karpenter** instead chooses instance types directly from the pending Pods' requirements and consolidates nodes.

Both work from **requests**, not actual use. Requests that are too high buy idle machines; too low overload nodes without triggering a scale up. Scale down is blocked by restrictive disruption budgets, Pods with no controller, local storage, or the annotation `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`.

New nodes take minutes. For faster response keep headroom with low priority placeholder Pods that are preempted when real work arrives.

Autoscaling without limits turns a bug into a large bill. **ResourceQuota** caps requests, limits and object counts per namespace; once a quota covers CPU or memory, every Pod must declare them, so pair it with a **LimitRange**. Node group maximums cap the cluster.""",
        diagram="""load up -> HPA raises replicas -> new Pods Pending (no room)
                                     -> node autoscaler adds a node -> Pods scheduled
load down -> HPA lowers replicas -> node underused -> drained and removed
ResourceQuota: refuses Pods beyond the namespace total (before any of this)""",
        example="""**Scaling that stops short.** Traffic grows, the HPA asks for 20 replicas and only 12 exist. There is no Pending Pod, so the node autoscaler sees nothing to do. The quota refused the rest at creation time, and the message is on the ReplicaSet.

Illustrative output (not captured from a live system):

```bash
$ kubectl get hpa -n shop
NAME   REFERENCE        TARGETS         MINPODS   MAXPODS   REPLICAS
web    Deployment/web   cpu: 92%/60%    3         30        20
$ kubectl describe rs -n shop web-5c7d
  Warning  FailedCreate  pods "web-5c7d-q9w" is forbidden: exceeded quota: compute, requested: requests.cpu=500m, used: requests.cpu=6, limited: requests.cpu=6
```

Twelve Pods at 500m fill the 6 CPU quota. Raise the quota through the normal change process after checking the cost, or lower the request if measurements show it is inflated. Raising `maxReplicas` alone changes nothing.""",
        commands="""kubectl get hpa -A                                # targets and current replicas
kubectl describe quota -n shop                     # used against hard limit
kubectl get pods -A --field-selector=status.phase=Pending   # what the node autoscaler reacts to
kubectl get events -A --field-selector reason=TriggeredScaleUp   # Cluster Autoscaler decisions
kubectl -n kube-system logs deploy/cluster-autoscaler --tail=50  # why a node was not added or removed
kubectl describe node worker-4                     # requests as a share of allocatable""",
        failures=(
            ("Pods Pending and no node is added", "Autoscaler events saying no node group would fit or max size reached", "Raise the group maximum or add a node type that satisfies the Pod"),
            ("Replicas stop below the HPA target with exceeded quota", "describe the ReplicaSet and the ResourceQuota", "Increase the namespace quota through review or reduce requests"),
            ("Underused nodes are never removed", "Autoscaler logs for the Pod blocking eviction", "Allow that Pod to be evicted by fixing its budget or annotation"),
            ("failed quota must specify requests.cpu", "Whether a LimitRange provides defaults", "Add a LimitRange with default requests and limits"),
        ),
        real="""Terraform defines node groups or Karpenter NodePools with minimum and maximum sizes, instance families and spot or on-demand mix. Cloud service quotas are a hidden ceiling: a scale up fails when the account cannot create more instances, so they are checked before big events.

Finance and platform teams review namespace requests against actual use monthly. Prometheus alerts on Pending Pods older than a few minutes, HPAs sitting at maximum and quotas nearly full. Before a launch, teams load test and pre-scale, because reacting in minutes is too slow for a spike that arrives in seconds. Spot interruptions must be tolerated by replicas and budgets.""",
        quiz=(
            ("What causes a node autoscaler to add a node?", "Pods that cannot be scheduled", ("High CPU use on existing nodes", "An HPA at its maximum", "A nearly full quota"), "It reacts to unschedulable Pods, based on requests."),
            ("A quota rejects Pods. Will the node autoscaler help?", "No, the Pods are never created", ("Yes, after ten minutes", "Yes, if the HPA is at maximum", "Only with Karpenter"), "Quota is enforced at admission."),
            ("How can you keep spare capacity ready for sudden load?", "Run low priority placeholder Pods that real work preempts", ("Set every limit to zero", "Disable scale down and quotas", "Use larger requests on all Pods"), "Preemption frees room at once while new nodes start."),
        ),
    ),
    _P + "08-gitops-with-argo-cd---flux": Entry(
        explain="""Both tools run the same loop: fetch a source, render it, compare with the live objects, apply the difference, report health.

**Argo CD** centres on the **Application**: a source (repository, revision, path), a destination (cluster, namespace) and a sync policy. `automated` syncs on change, `prune` deletes objects removed from Git and `selfHeal` reverts live drift. **AppProjects** limit which repositories, clusters and kinds a team may use. ApplicationSets generate many Applications, and sync waves order resources. It has a web UI that developers like.

**Flux** is a set of smaller controllers. A source object (GitRepository, OCIRepository, HelmRepository) fetches; a **Kustomization** or **HelmRelease** applies. `dependsOn` orders them, `prune` removes deleted objects, and image automation can write new tags back to Git. It is driven entirely by Kubernetes objects.

Choose by operating style; both are CNCF graduated projects.

Design points that matter more: separate application code from environment configuration, so a release is a visible pull request; promote immutable digests; keep secrets out of Git using an operator or encryption; and give the controller only the permissions it needs, since by default it is very powerful. Repository write access is now production access.

Controllers poll on an interval, and a webhook from the Git server makes changes apply promptly.""",
        diagram="""config repo (PR review, CODEOWNERS)
      |  poll or webhook
      v
source-controller / repo-server -> render (Kustomize, Helm)
      v
diff with live -> apply / prune -> health -> notification to chat""",
        example="""**A sync that fails on ordering.** A new repository path contains a CRD and an instance of it. Applying both at once can fail because the type is not registered yet. In Flux, put the operator and CRDs in one Kustomization and the instances in another with `dependsOn`.

Illustrative output (not captured from a live system):

```bash
$ flux get kustomizations
NAME      REVISION        READY   MESSAGE
platform  main@sha1:9c1e  True    Applied revision: main@sha1:9c1e
apps      main@sha1:9c1e  False   Certificate/shop/web dry-run failed: no matches for kind "Certificate"
$ flux reconcile kustomization apps --with-source
```

After adding `dependsOn: [{name: platform}]` with `wait: true` on platform, apps applies only once the CRDs exist. In Argo CD the equivalent is a lower sync wave for the CRDs, or the `SkipDryRunOnMissingResource` sync option.""",
        commands="""argocd app list                              # SYNC STATUS and HEALTH STATUS of every app
argocd app get shop --refresh                # re-read Git now and show resource states
argocd app history shop                      # previous syncs
flux check                                   # controllers and versions are healthy
flux get sources git -A                      # can the repository be fetched
flux logs --level=error --since=30m          # reconcile errors across controllers
kubectl get applications -n argocd           # Argo CD applications as objects""",
        failures=(
            ("ComparisonError: failed to generate manifest", "argocd app get and render the same path locally", "Fix the template or values so the path renders"),
            ("Flux GitRepository shows authentication required", "flux get sources git and the referenced secret", "Replace the deploy key or token used to read the repository"),
            ("Pruning removed resources that were still needed", "The commit that removed or moved them", "Revert the commit and protect critical objects from pruning"),
            ("Replica count flips between two values", "An HPA targeting a Deployment that declares replicas in Git", "Remove the replicas field from Git when an autoscaler owns it"),
        ),
        real="""A typical flow: CI tests and builds, pushes an image, opens a pull request that updates the digest for staging; after checks, a second pull request promotes the same digest to production with a required approval. The controller's notifications post sync failures to the owning team.

Terraform bootstraps the controller and repository access; identity provider groups map to Argo CD roles. Prometheus scrapes controller metrics, and applications out of sync or degraded for more than a short time raise alerts. At scale, teams shard the controllers, split repositories, and guard against the one commit that changes every environment.""",
        quiz=(
            ("What does prune do?", "Deletes cluster objects that were removed from Git", ("Removes old Git branches", "Deletes unused container images", "Removes failed Pods"), "Without it, removed manifests leave objects behind."),
            ("How do you roll back in a GitOps setup?", "Revert the commit and let the controller apply it", ("Run kubectl rollout undo only", "Delete the controller", "Restore etcd"), "Otherwise the controller reapplies the bad version."),
            ("Why is write access to the config repository sensitive?", "A merged change is deployed to production", ("It grants SSH to nodes", "It disables RBAC", "It exposes etcd directly"), "Repository permissions are deployment permissions."),
        ),
    ),
    _P + "09-service-mesh-fundamentals": Entry(
        explain="""A service mesh moves network concerns out of application code into infrastructure: mutual TLS between services, retries and timeouts, traffic splitting, authorization by service identity and uniform request metrics.

It has a **data plane** of proxies that carry traffic and a **control plane** that configures them and issues certificates. In the **sidecar** model each Pod gets a proxy (Envoy in Istio, a small Rust proxy in Linkerd), injected at Pod creation, and traffic is redirected through it. Istio also offers **ambient** mode: a per-node component (ztunnel) provides mTLS and identity, and optional waypoint proxies add HTTP features, with no sidecar to inject.

Identity comes from the Kubernetes service account, so policy can say that `checkout` may call `payments`, independent of IP addresses.

The costs are real: extra latency per hop, proxy memory and CPU, another certificate authority to protect, upgrades that may require restarting workloads and a second place to debug. Retries are a particular trap: retrying at several layers multiplies load on a struggling service, and retrying non-idempotent requests can duplicate work.

Adopt a mesh for a specific need, usually encryption and identity, one namespace at a time, starting in permissive mTLS mode and moving to strict only once nothing sends plain text. NetworkPolicy remains useful underneath.""",
        diagram="""              control plane: config + certificates
                 /                          \\
  Pod checkout: app -> proxy ==== mTLS ====> proxy -> app :Pod payments
                        |                      |
                   request metrics        authorization by identity""",
        example="""**Turning on strict mTLS.** A namespace is meshed in permissive mode, which accepts both encrypted and plain traffic. Before switching to strict, find callers outside the mesh: a legacy CronJob with no sidecar would start failing.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods -n shop
NAME                  READY   STATUS
checkout-7c9-2lx      2/2     Running
payments-5d8-kq1      2/2     Running
report-29384-abc      1/1     Running
$ istioctl proxy-status
NAME                        CDS      LDS      EDS      RDS
checkout-7c9-2lx.shop       SYNCED   SYNCED   SYNCED   SYNCED
```

`1/1` shows the report job has no proxy. Label the namespace, or the job's template, for injection and let it run once before applying a `PeerAuthentication` with mode STRICT. Watch the connection security label on request metrics for remaining plain text.""",
        commands="""kubectl get ns -L istio-injection               # which namespaces inject sidecars
istioctl analyze -n shop                        # configuration mistakes before they bite
istioctl proxy-status                           # are all proxies in sync with the control plane
istioctl proxy-config endpoints checkout-7c9-2lx.shop   # where this proxy will send traffic
kubectl logs checkout-7c9-2lx -c istio-proxy    # response flags such as UH or UF explain 503s
kubectl get peerauthentication,authorizationpolicy -A   # mTLS mode and access rules
linkerd check                                   # health check on a Linkerd installation""",
        failures=(
            ("Pods show 1/1 instead of 2/2 and have no mesh features", "Namespace injection label and when the Pod was created", "Enable injection and restart the workload so new Pods get the proxy"),
            ("503 errors right after enabling strict mTLS", "Proxy logs and which clients have no proxy", "Return to permissive mode until every caller is in the mesh"),
            ("RBAC: access denied returned with status 403", "AuthorizationPolicy objects that select the destination", "Add an allow rule for the calling service account"),
            ("A slow backend gets several times the normal traffic", "Retry settings in the mesh and in the client", "Limit retries to one layer and add timeouts and circuit breaking"),
        ),
        real="""The platform team owns the mesh control plane and its certificate root, often chained to the corporate CA, and upgrades it with revisions or canaries because a fault affects every service. Application teams declare routes, timeouts and access policy in their repositories.

Mesh metrics give every service the same golden signals in Prometheus, and tracing still needs applications to forward context headers. Many companies start a mesh to satisfy an encryption requirement. Common problems are sidecars with no resource requests, application startup racing the proxy, Jobs that never finish with old style sidecars, and engineers who do not know the proxy is where their 503 came from.""",
        quiz=(
            ("What identity does a mesh normally use to authorise service calls?", "The workload's service account, proven by its certificate", ("The Pod IP address", "The node name", "The HTTP user agent"), "IP addresses change; identity does not."),
            ("What does permissive mTLS mode allow?", "Both mutual TLS and plain text", ("Only plain text", "Only mutual TLS", "No traffic until approved"), "It is the migration state."),
            ("Why are retries at several layers dangerous?", "Attempts multiply and overload a struggling service", ("They disable TLS", "The proxy cannot count them", "Kubernetes deletes the Pods"), "Three layers of three attempts can become many times the load."),
        ),
    ),
    _P + "10-multi-cluster-and-disaster-recovery": Entry(
        explain="""Multi-cluster design starts from the failure you want to survive. Several zones in one cluster already cover a data centre failure. A second cluster in another region covers a regional outage or a broken cluster upgrade.

The standby patterns trade cost against recovery time. **Backup and restore** builds a cluster after the disaster: cheapest, slowest. **Pilot light** keeps data replicated and a minimal platform running. **Warm standby** runs a scaled down copy. **Active-active** serves from both, which is fastest and hardest, because data must be written in two places or one region owns each record.

Stateless services are easy: GitOps deploys them anywhere. State decides the real RPO and RTO. Asynchronous database replication can lose recent writes; synchronous replication across distance adds latency to every write. Do not stretch one etcd cluster across distant regions.

Failover needs a traffic lever (global load balancer or DNS with low TTL, remembering that clients may cache), a decision owner, and a way to prevent **split brain**, where both sides accept writes. Automatic failover of stateless traffic is reasonable; automatic database promotion needs great care.

Plan failback too, since returning is often harder than leaving. Everything the recovery region needs (images, secrets, DNS control, identity, quotas) must be available while the primary region is gone.""",
        diagram="""                 global load balancer (health checks)
                   /                           \\
     region A: cluster (active)        region B: cluster (warm standby)
       apps  <- GitOps -----------------> apps (scaled down)
       database primary ---async replication---> replica""",
        example="""**Sizing a warm standby.** The business accepts 5 minutes of data loss and 30 minutes of downtime. Nightly backups cannot meet that; database replication with lag alerting can meet the 5 minutes. For the 30, the standby cluster already exists with the platform installed and services at minimum replicas, and the runbook is: confirm the outage, stop writes to the old primary, promote the replica, scale up, shift traffic, verify.

Illustrative output (not captured from a live system):

```bash
$ kubectl --context dr get nodes --no-headers | wc -l
3
$ kubectl --context dr scale deploy/api -n shop --replicas=12
deployment.apps/api scaled
$ kubectl --context dr get pods -n shop --field-selector=status.phase=Pending --no-headers | wc -l
7
```

Seven Pending Pods in a drill show the standby's capacity plan was wrong: nodes must be added first, and cloud instance quota in that region must allow it.""",
        commands="""kubectl --context dr get deploy -A              # is the standby at the expected versions
velero backup-location get                       # backup storage reachable and Available
velero backup get                                # recent successful backups
velero restore create drill --from-backup BACKUP_NAME --namespace-mappings shop:shop-drill   # test restore
dig +noall +answer api.example.com               # current target and remaining TTL
kubectl --context dr get externalsecret -A       # secrets available in the recovery region""",
        failures=(
            ("Standby cannot pull images during the drill", "Whether the registry is replicated to the standby region", "Replicate images to a registry available in the recovery region"),
            ("Both regions accept writes after failover", "Which database instances are writable", "Fence the old primary before promoting the replica"),
            ("Traffic still reaches the failed region after the DNS change", "Record TTL and client caching", "Use a health checked global load balancer or lower TTL ahead of time"),
            ("Failover scale up leaves Pods Pending", "Node limits and regional cloud quotas", "Reserve capacity and raise quotas in the standby region in advance"),
        ),
        real="""Terraform builds both regions from the same modules with different variables, GitOps keeps the applications identical, and replication lag is a paged alert because it is the live RPO. A service catalogue records each system's tier so only what needs a warm standby pays for one.

Game days fail over for real on a schedule, with the runbook followed by someone who did not write it. Typical findings are a shared identity or monitoring service in the primary region, a hard coded endpoint, expired credentials in the standby and no written rule for who may declare a disaster.""",
        quiz=(
            ("Which number states how long a service may be unavailable?", "RTO", ("RPO", "TTL", "SLI"), "RPO is about lost data."),
            ("Why is split brain harmful?", "Two sides accept conflicting writes", ("DNS stops resolving", "Both clusters shut down", "Backups are deleted"), "Reconciling diverged data is hard or impossible."),
            ("Which part of a failover is usually hardest to automate safely?", "Promoting the database", ("Deploying stateless Pods", "Pulling images", "Creating namespaces"), "A wrong promotion causes data loss or divergence."),
        ),
    ),
}
