"""Kubernetes: beginner to production (fourteen track tutorials, beyond their lesson walkthroughs)."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-kubernetes-pods-self-healing": Entry(
        explain="""Self-healing is two separate mechanisms, and knowing which one acted tells you where to look. The **kubelet** restarts a container inside the same Pod when the process exits or its liveness probe fails; the Pod keeps its name and IP and the RESTARTS counter rises. A **controller** creates a new Pod when one is deleted, evicted or lost with its node; the name and IP change and the counter starts at zero.

The replacement is driven by a count. The ReplicaSet watches Pods matching its selector and owned by it, and creates or deletes until the number equals `replicas`. If you remove the label that makes a Pod match, the ReplicaSet creates a substitute and leaves the original running unmanaged. That is a useful way to take a sick Pod out of service and keep it for inspection, because it also leaves the Service if the Service uses the same label.

Healing has limits. It replaces instances, not causes: a bad configuration produces bad replacements forever. When a node stops responding, its Pods are not replaced immediately; by default they tolerate the not-ready or unreachable taint for 300 seconds first. A bare Pod with no owner is never recreated. StatefulSet Pods are not replaced while the old one cannot be confirmed gone, to avoid two instances with one identity.""",
        diagram="""container exits / liveness fails -> kubelet restarts container (same Pod, count +1)
Pod deleted / evicted            -> ReplicaSet creates a new Pod (new name and IP)
node unreachable                 -> wait 300s -> Pods marked for deletion -> replaced""",
        example="""**Keep the evidence while restoring health.** One of three web Pods returns errors and you want to study it later without it serving traffic. Change its `app` label.

Illustrative output (not captured from a live system):

```bash
$ kubectl label pod web-5d8c6f-m4k7t app=quarantine --overwrite
pod/web-5d8c6f-m4k7t labeled
$ kubectl get pods -L app
NAME               READY   STATUS    RESTARTS       APP
web-5d8c6f-2xq9p   1/1     Running   0              web
web-5d8c6f-h7n3d   1/1     Running   0              web
web-5d8c6f-m4k7t   1/1     Running   14 (2m ago)    quarantine
web-5d8c6f-t9wzr   1/1     Running   0              web
```

The ReplicaSet made `t9wzr` to restore three. The quarantined Pod has no owner now, so delete it yourself when finished, or it stays until its node goes away.""",
        commands="""kubectl get pod POD -o jsonpath='{.metadata.ownerReferences[0].kind}'   # who will recreate it
kubectl get pods -w                      # watch the replacement appear
kubectl logs POD --previous              # output from before the last restart
kubectl label pod POD app=quarantine --overwrite   # take out of the set without deleting
kubectl get rs                           # desired, current and ready counts
kubectl get pod POD -o jsonpath='{.spec.tolerations}'   # how long it waits on a lost node""",
        machine="kubernetes-pods-self-healing",
        run=("kubectl get deployments", "kubectl get pods -o wide"),
        failures=(
            ("A deleted Pod does not come back", "Check ownerReferences; it may be a bare Pod", "Run the workload through a Deployment or other controller"),
            ("Replacement Pods fail the same way every time", "Compare events and previous logs of two generations", "Correct the shared cause in the template or its configuration"),
            ("StatefulSet Pod stuck Terminating after a node failure", "kubectl get nodes and confirm whether the machine is really off", "Recover or confirm the node is down before forcing the Pod's removal"),
            ("Pods are replaced only several minutes after a node dies", "Default tolerations with tolerationSeconds 300", "Lower the toleration seconds for services that need faster failover"),
        ),
        real="""Self-healing hides problems as well as fixing them. Teams therefore alert on restart rate and on replicas below desired, using kube-state-metrics in Prometheus, so a service that restarts every ten minutes is noticed although it looks up. Central logging keeps the output of Pods that no longer exist.

During an incident, record the Pod's YAML, events and logs before deleting it. In a GitOps environment, a label change on a live Pod is safe because controllers manage templates, not individual Pods, but note it in the incident record and clean it up. A PodDisruptionBudget does not stop crashes; it only limits voluntary evictions.""",
        quiz=(
            ("A Pod's RESTARTS count rises but its name stays the same. What is acting?", "The kubelet restarting a container", ("The ReplicaSet creating Pods", "The scheduler moving the Pod", "The Deployment rolling out"), "Container restarts happen inside the existing Pod."),
            ("What happens if you change a Pod's label so it no longer matches the selector?", "A new Pod is created and the old one keeps running unmanaged", ("The Pod is deleted at once", "The ReplicaSet changes its selector", "Nothing changes"), "The controller counts only matching Pods."),
            ("Why is a StatefulSet Pod not replaced while its node is unreachable?", "Two instances with the same identity could run", ("StatefulSets never replace Pods", "The scheduler ignores StatefulSets", "Its volume is deleted first"), "Safety is preferred over availability."),
        ),
    ),
    "track-kubernetes-configmaps-and-secrets": Entry(
        explain="""The kubelet resolves configuration references while preparing each container, after the Pod is scheduled. A missing object or key stops it there with `CreateContainerConfigError`, and the kubelet keeps retrying, so creating the object is often enough for the Pod to start without being recreated. A wrong value is different: the container starts, the application fails and you get CrashLoopBackOff.

A reference can be marked `optional: true`, in which case a missing key leaves the variable unset. Use that only when the application truly has a default, because it turns a clear platform error into a quiet misbehaviour. `envFrom` imports every key of an object; keys that are not valid variable names are skipped, and later sources override earlier ones, which can surprise you.

In production the lasting fix is to make missing configuration impossible to deploy. Keep the ConfigMap in the same chart or overlay as the Deployment, create Secrets from a secret store through an operator, and order them ahead of the workload. Give configuration a versioned or hashed name so that each release refers to exactly the settings it was tested with, and rolling back the Deployment also rolls back the settings. With a fixed name, a rollback restores the old image but keeps the new, possibly broken, configuration.""",
        diagram="""scheduled -> kubelet reads ConfigMap/Secret refs
                 | object or key missing -> CreateContainerConfigError (retried)
                 v found
             container starts -> app reads env
                 | value wrong -> exit -> CrashLoopBackOff""",
        example="""**A missing key, not a missing object.** The Secret exists, but the Deployment asks for `password` and the team stored `db_password`. Compare the names without printing the values.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods -n shop
NAME                  READY   STATUS                       RESTARTS
orders-6c8d9-4kpl2    0/1     CreateContainerConfigError   0
$ kubectl describe secret orders-db -n shop
Data
====
db_password:  13 bytes
$ kubectl get deploy orders -n shop -o jsonpath='{.spec.template.spec.containers[0].env[0].valueFrom.secretKeyRef}'
{"key":"password","name":"orders-db"}
```

Fix the side that is wrong. If other services already read `db_password`, change the Deployment's key; renaming the Secret key would break them.""",
        commands="""kubectl get events -n shop --field-selector reason=Failed   # which reference cannot be resolved
kubectl describe secret orders-db -n shop       # key names and sizes, no values
kubectl get configmap orders-config -n shop -o yaml   # values as the cluster has them
kubectl exec -n shop deploy/orders -- printenv DB_HOST   # what the process really received
kubectl rollout restart deployment/orders -n shop       # re-read env after a change
kubectl diff -k overlays/prod                   # preview configuration changes before applying""",
        machine="kubernetes-configmaps-and-secrets",
        run=("kubectl get pods -n shop", "kubectl describe pod -n shop -l app=orders"),
        failures=(
            ("couldn't find key password in Secret shop/orders-db", "kubectl describe secret and compare key names", "Point the reference at the key that exists, or add the missing key"),
            ("Variable is empty and no error is shown", "Look for optional true on the reference", "Make the reference required so a missing value stops the Pod"),
            ("Rollback restores the image but the failure remains", "Whether the ConfigMap was edited in place", "Version configuration objects so a rollback restores them too"),
            ("Some envFrom keys never appear in the container", "Events for invalid variable names and duplicate keys", "Rename keys to valid variable names and remove overlaps"),
        ),
        real="""Most outages of this kind come from releasing code and configuration separately: the new version needs a key that was added by hand in staging and never in production. Pipelines prevent it by rendering each environment's overlay, validating that every referenced key exists and applying both together through Argo CD or Flux.

Secrets come from Vault or a cloud secret manager through External Secrets Operator, so creating one by hand, as in a lab, is a temporary emergency step that should be replaced by a declared resource. Alert on Pods waiting on configuration errors for more than a few minutes, and never paste Secret values into tickets or chat.""",
        quiz=(
            ("A missing Secret is created while the Pod shows CreateContainerConfigError. What usually happens?", "The kubelet retries and the container starts", ("The Pod must always be deleted", "The Deployment is rolled back", "The Secret is ignored until reboot"), "The kubelet keeps trying to prepare the container."),
            ("What is the risk of marking a key reference optional?", "A missing value goes unnoticed", ("The Pod cannot be scheduled", "The value is printed in logs", "The Secret is deleted"), "The variable is simply unset."),
            ("Why give each ConfigMap version a new name?", "Rollbacks return to the matching settings", ("ConfigMaps cannot be edited", "It encrypts the values", "It avoids RBAC checks"), "The Deployment revision then refers to its own configuration."),
        ),
    ),
    "track-kubernetes-service-endpoints": Entry(
        explain="""Endpoints are computed, never typed. The control plane takes a Service's selector, finds matching Pods in the same namespace and writes their addresses and resolved ports into EndpointSlice objects, with a ready condition for each. The older Endpoints object still appears in many commands but is deprecated in recent releases, so read EndpointSlices.

An empty result has only a few causes. The selector matches no labels (every label in the selector must match). The Pods are in another namespace. The Pods match but none is ready. Or the Pods have just been created. Check them in that order.

A named `targetPort` such as `http` is looked up in each Pod's container port names. It lets different versions listen on different numbers during a migration, but a Pod that does not declare the name is left out. A numeric `targetPort` is trusted as written: endpoints appear even if nothing listens there, and the failure is a refused connection.

Services without a selector are a separate tool: you manage EndpointSlices yourself to point a cluster name at an external database. `publishNotReadyAddresses` lists unready Pods too, which clustered databases use to find each other during bootstrap. Using it on an ordinary web Service sends traffic to Pods that cannot serve.""",
        diagram="""Service selector app=tracking ----match----> Pods in the same namespace
                                                 ready?   named port found?
                                                   v            v
                        EndpointSlice: 10.244.1.31:8086 ready=true
client -> ClusterIP:80 -> one ready endpoint:8086""",
        example="""**Endpoints exist, yet one request in three fails.** A selector of `app: tracking` also matches an old debugging Pod carrying the same label, which listens on a different port.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods -n shipping -l app=tracking --show-labels
NAME                READY   STATUS    LABELS
tracking-7d9-aa1   1/1     Running   app=tracking,pod-template-hash=7d9
tracking-7d9-bb2   1/1     Running   app=tracking,pod-template-hash=7d9
tracking-debug     1/1     Running   app=tracking
$ kubectl get endpointslices -n shipping -l kubernetes.io/service-name=tracking -o yaml | grep -c 'addresses:'
3
```

Three endpoints, two real replicas. Delete or relabel the stray Pod, and make selectors specific enough (name plus component) that ad hoc Pods cannot join by accident.""",
        commands="""kubectl get endpointslices -n shipping -l kubernetes.io/service-name=tracking   # addresses and ports
kubectl get svc tracking -n shipping -o jsonpath='{.spec.selector}'   # the labels required
kubectl get pods -n shipping -l app=tracking -o wide    # does the selector return the Pods you expect
kubectl get pods -n shipping -o jsonpath='{.items[*].spec.containers[*].ports}'   # declared port names
kubectl exec -n shipping deploy/toolbox -- curl -s -m 3 http://tracking.shipping/parcels   # test through the Service
kubectl exec -n shipping deploy/toolbox -- nslookup tracking.shipping   # name resolves to the ClusterIP""",
        machine="kubernetes-service-endpoints",
        run=("kubectl describe service tracking -n shipping", "kubectl get pods -n shipping --show-labels"),
        failures=(
            ("Endpoints are empty but labels match", "READY column of the matching Pods", "Fix the readiness failure so the Pods are listed as ready"),
            ("Endpoints listed but connection refused", "Numeric targetPort against the listening port", "Set targetPort to the port the container listens on"),
            ("Intermittent wrong responses", "List every Pod the selector returns", "Tighten the selector or relabel the unexpected Pod"),
            ("Name does not resolve from another namespace", "The name used by the client", "Call the Service as name.namespace or its full cluster name"),
        ),
        real="""This fault usually arrives with a refactor: a chart update renames labels on the Deployment but not on the Service. CI can catch it by checking that every Service selector matches some Pod template in the rendered manifests.

Monitoring should alert when a Service has zero ready endpoints, which kube-state-metrics exposes, because that is a full outage even while every Pod shows Running. Ingress controllers and meshes read the same slices, so an empty slice appears to users as 503 at the edge. Start an outage investigation there: it splits networking from application quickly.""",
        quiz=(
            ("Which object should you read for current Service backends on recent versions?", "EndpointSlice", ("Ingress", "Deployment", "LimitRange"), "Endpoints is deprecated in favour of EndpointSlices."),
            ("A named targetPort has no matching container port name. What happens?", "That Pod is not listed with the port", ("Port 80 is used instead", "The Service is rejected", "kube-proxy guesses the port"), "The name must be declared on the Pod."),
            ("Can a Service selector match Pods in another namespace?", "No, only its own namespace", ("Yes, always", "Only with a ClusterIP", "Only for headless Services"), "Selectors are namespaced."),
        ),
    ),
    "track-kubernetes-services": Entry(
        explain="""`kubectl expose` copies the Deployment's selector into a new Service and allocates a virtual address. It is fine for learning; in production the Service is a manifest in Git, so ports and names are reviewed and recreated reliably.

The types build on each other. **ClusterIP** is internal. **NodePort** also opens a port from 30000 to 32767 (by default) on every node. **LoadBalancer** additionally asks the environment for an external load balancer. **ExternalName** is only a DNS alias with no proxying, and a **headless** Service returns Pod addresses directly.

The ClusterIP stays for the life of the Service, but deleting and recreating the Service can change it, so clients should use the DNS name. Old style environment variables such as `WEB_SERVICE_HOST` are only set for Services that existed before the Pod started; do not rely on them.

Distribution is per connection and close to random, not load aware. `sessionAffinity: ClientIP` pins a client to a Pod, which unbalances load behind a shared proxy. Topology preferences (`trafficDistribution`) can keep traffic in the client's zone to save latency and cross-zone cost, at the risk of overloading a small zone.

When replicas change, endpoints follow within moments, but clients holding open connections to a removed Pod see them drop, so clients need timeouts and retries.""",
        diagram="""LoadBalancer:  external LB -> node:31080 -> ClusterIP rules -> ready Pod:80
NodePort:                      node:31080 -> ClusterIP rules -> ready Pod:80
ClusterIP:     in-cluster client -> web.default:80 -> ready Pod:80
headless:      DNS web-headless -> Pod IPs, client chooses""",
        example="""**From a quick expose to a reviewed manifest.** Generate the YAML instead of creating the object, then name the port so that monitoring and meshes can refer to it.

Illustrative output (not captured from a live system):

```bash
$ kubectl expose deployment web --port=80 --target-port=80 --dry-run=client -o yaml
apiVersion: v1
kind: Service
metadata:
  labels:
    app: web
  name: web
spec:
  ports:
  - port: 80
    protocol: TCP
    targetPort: 80
  selector:
    app: web
```

Add `name: http` to the port and commit the file. A second port later requires every port to be named, so doing it now avoids a disruptive edit.""",
        commands="""kubectl get svc web -o wide                     # type, cluster IP, port and selector
kubectl get endpointslices -l kubernetes.io/service-name=web   # backends follow the Pods
kubectl run tmp --rm -it --image=busybox:1.36 --restart=Never -- wget -qO- http://web   # call by name
kubectl port-forward svc/web 8080:80            # reach it from your workstation for a test
kubectl patch svc web -p '{"spec":{"type":"NodePort"}}'   # expose on nodes, review security first
kubectl describe svc web                        # events, e.g. load balancer provisioning errors""",
        machine="kubernetes-services",
        run=("kubectl get pods -o wide", "kubectl get svc"),
        failures=(
            ("LoadBalancer EXTERNAL-IP stays pending", "kubectl describe svc events and whether any load balancer provider exists", "Install a load balancer implementation or fix its cloud permissions"),
            ("provided port is already allocated", "kubectl get svc -A for the requested nodePort", "Let Kubernetes choose the node port or pick a free one"),
            ("NodePort unreachable from outside", "Node firewall or cloud security group rules", "Allow the node port from the intended source range"),
            ("One Pod takes most of the load", "sessionAffinity and long lived client connections", "Remove affinity or balance requests with a proxy that understands the protocol"),
        ),
        real="""Internal services are ClusterIP and discovered by DNS name; public traffic normally arrives through one ingress or gateway rather than many LoadBalancer Services, which each cost money and need their own firewall rules. Terraform manages those firewall rules and the DNS zone, and external-dns can create records for services that need them.

Prometheus usually discovers scrape targets through Services and their named ports. Admission policy often forbids NodePort and restricts who can create LoadBalancers, so a developer cannot accidentally publish an internal database to the internet.""",
        quiz=(
            ("Which Service type gives a DNS alias to an external host without proxying?", "ExternalName", ("ClusterIP", "NodePort", "Headless with a selector"), "It returns a CNAME record."),
            ("Why should clients use the Service name and not its ClusterIP?", "Recreating the Service can change the address", ("The IP changes whenever Pods restart", "The IP only works from nodes", "DNS performs the load balancing"), "The name is the stable contract."),
            ("What does a headless Service return in DNS?", "The addresses of the Pods", ("The ClusterIP", "The node addresses", "The load balancer address"), "There is no virtual IP."),
        ),
    ),
    "track-kubernetes-resources-and-quota": Entry(
        explain="""Memory limits are enforced by the kernel through cgroups. When a container's cgroup reaches its limit and nothing can be reclaimed, the kernel kills a process in it; Kubernetes reports `OOMKilled` and exit code 137. That is different from **eviction**, where the kubelet removes Pods because the whole node is short of memory, and from a node level OOM kill when the kubelet is too slow.

What counts is not only the heap: thread stacks, native libraries, page cache that cannot be reclaimed and files written to a memory backed `emptyDir` all count. Runtimes need to be told their budget. A JVM sizes its heap from the container limit (by default only a fraction of it), and Go programs can be given `GOMEMLIMIT`.

A **ResourceQuota** is checked when an object is created, never afterwards. So quota failures show up as Pods that do not exist, with the message on the ReplicaSet, and a rolling update can stall because the surge Pod does not fit even though the steady state does. Budget for replicas plus surge.

In-place resize of Pod resources (stable in 1.35) can change some values without recreating the Pod, but a Deployment template change still performs a rollout. A memory limit that keeps needing to rise is a leak until proven otherwise; watch the working set over days.""",
        diagram="""namespace quota: limits.memory 2Gi
  [pod limit 512Mi] [pod limit 512Mi] [pod limit 512Mi] [surge 512Mi]  = 2Gi
container usage -> reaches its limit -> kernel OOM kill -> exit 137 -> restart""",
        example="""**Will the update fit?** Three replicas with a 512Mi limit use 1536Mi. A rolling update with surge 1 needs 2048Mi while both exist. A quota of 2Gi just fits; 1800Mi would leave the rollout stuck although the running state is fine.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe quota media-budget -n media
Name:            compute
Resource         Used    Hard
--------         ----    ----
limits.memory    1536Mi  1800Mi
requests.memory  768Mi   1Gi
$ kubectl describe rs transcoder-6b9 -n media
  Warning  FailedCreate  pods "transcoder-6b9-x2" is forbidden: exceeded quota: compute, requested: limits.memory=512Mi, used: limits.memory=1536Mi, limited: limits.memory=1800Mi
```

Either raise the quota with its owner or use `maxSurge: 0` and `maxUnavailable: 1`, accepting two thirds capacity during updates.""",
        commands="""kubectl top pod -n media --containers      # current working set, compare with the limit
kubectl get pod POD -n media -o jsonpath='{.status.containerStatuses[0].lastState.terminated.reason}'
kubectl describe quota -n media            # headroom left for surge Pods
kubectl get events -n media --field-selector reason=FailedCreate   # quota rejections
kubectl get limitrange -n media -o yaml    # injected defaults that count against the quota
kubectl describe node worker-1            # distinguish node pressure from a container limit""",
        machine="kubernetes-resources-and-quota",
        run=("kubectl describe pod -n media -l app=transcoder", "kubectl describe quota media-budget -n media"),
        failures=(
            ("OOMKilled soon after start on a JVM service", "Heap settings against the container limit", "Size the heap to leave room for non-heap memory within the limit"),
            ("Memory climbs steadily until killed every few hours", "Working set graph over several days", "Profile and fix the leak rather than only raising the limit"),
            ("Rolling update stalls with exceeded quota", "ReplicaSet events and quota used against hard", "Leave quota headroom for surge Pods or set maxSurge to 0"),
            ("Pod Evicted with The node was low on resource memory", "Node conditions and Pods using more than requested", "Set requests close to real usage so the node is not overcommitted"),
        ),
        real="""Requests and limits are set from measurement: Prometheus records the working set, and the value is a high percentile plus headroom, revisited after major releases. The alert worth having is memory near the limit and any OOM kill, since the restart often hides it.

Quotas are owned by the platform team and changed through pull requests, which creates a record and a cost conversation. LimitRange defaults catch teams who set nothing. In GitOps, fix resources in the repository; `kubectl set resources` during an incident is reverted at the next sync if self-heal is on.""",
        quiz=(
            ("Where do you see that a quota stopped a Deployment's Pods?", "In events on its ReplicaSet", ("In the container logs", "In node conditions", "In the Service endpoints"), "The Pods were never created."),
            ("What is the difference between OOMKilled and eviction?", "One is the container's limit, the other is node pressure", ("They are the same event", "Eviction is caused by CPU limits", "OOMKilled removes the Pod object"), "The kernel enforces limits; the kubelet evicts."),
            ("Three replicas with surge 1 need quota for how many Pods during an update?", "Four", ("Three", "Six", "Two"), "Old and new Pods exist at the same time."),
        ),
    ),
    "track-kubernetes-rollout-recovery": Entry(
        explain="""A stalled rollout is the safety mechanism working, but it still needs a decision: go back or go forward. Go back when users are affected or the cause is unclear. Go forward when the fix is small, understood and quicker than a rollback, or when going back is unsafe, for instance after a one way database migration.

The Deployment's conditions tell the story. `Progressing` turns False with reason `ProgressDeadlineExceeded` once no progress is made for `progressDeadlineSeconds`. `Available` can stay True at the same time, which is why availability alerts alone miss stuck releases.

`rollout undo` copies an earlier ReplicaSet's template back into the Deployment. It creates a new revision number rather than rewinding, and it restores only the Pod template: replica count, Services, ConfigMaps and database schema are untouched. Old ReplicaSets are kept up to `revisionHistoryLimit` (default 10).

`rollout pause` lets you make several template edits and release them once; a paused Deployment cannot be rolled back until resumed. Releases stay reversible when database changes follow expand then contract: add new structures first, deploy code that handles both, and remove the old ones in a later release.""",
        diagram="""revision 4 (good) ---rollout---> revision 5 (stuck: new Pods not ready)
                                     |
             undo: template of rev 4 becomes revision 6  (old ReplicaSet scales up)
             ConfigMaps, schema and Service stay as they are""",
        example="""**Choosing a target.** The last two revisions are both suspect. Inspect the history before undoing, and pick a revision by number.

Illustrative output (not captured from a live system):

```bash
$ kubectl rollout history deployment/search-api -n search
REVISION  CHANGE-CAUSE
3         release 2.6.0
4         release 2.7.0
5         release 2.8.0
$ kubectl rollout history deployment/search-api -n search --revision=3
  Containers:
   search-api:
    Image:  registry.example.com/search-api:2.6.0
$ kubectl rollout undo deployment/search-api -n search --to-revision=3
deployment.apps/search-api rolled back
```

CHANGE-CAUSE comes from the `kubernetes.io/change-cause` annotation, so pipelines should set it; without it the column shows `<none>` and you must open each revision.""",
        commands="""kubectl rollout status deployment/search-api -n search --timeout=120s   # non-zero exit on failure
kubectl get deploy search-api -n search -o jsonpath='{.status.conditions}'   # Progressing and Available
kubectl get rs -n search                       # which ReplicaSet holds the ready Pods
kubectl describe pod -n search -l app=search-api # why the new Pod is not ready
kubectl rollout history deployment/search-api -n search      # revisions available
kubectl annotate deploy/search-api -n search kubernetes.io/change-cause="release 2.8.1" --overwrite""",
        machine="kubernetes-rollout-recovery",
        run=("kubectl get rs -n search", "kubectl rollout history deployment/search-api -n search"),
        failures=(
            ("error: unable to find specified revision", "kubectl rollout history for the kept revisions", "Redeploy the wanted version from Git when its revision was pruned"),
            ("Undo succeeds but the application still fails", "ConfigMap, Secret and schema changes made with the release", "Revert the related configuration or schema change as well"),
            ("The bad version returns shortly after undo", "Whether a GitOps controller or pipeline reapplied it", "Revert the commit in the source repository"),
            ("you cannot rollback a paused deployment", "spec.paused on the Deployment", "Resume the rollout first and then undo it"),
        ),
        real="""Mature pipelines watch `rollout status` and error rates, and roll back without waiting for a person. Progressive delivery with Argo Rollouts or Flagger goes further, sending a small share of traffic to the new version and aborting on bad metrics.

Alert on the ProgressDeadlineExceeded condition, not only on availability, or a stuck release sits unnoticed and blocks the next urgent fix. After any manual undo, open the matching revert in Git immediately. Database teams review migrations for reversibility, because that, not Kubernetes, is what usually makes rollback impossible.""",
        quiz=(
            ("What does rollout undo restore?", "The Pod template of an earlier revision", ("The whole namespace", "The database schema", "Previous ConfigMap contents"), "Only the Deployment's template is revisioned."),
            ("Why might an availability alert miss a stuck rollout?", "Old Pods keep the Deployment available", ("Conditions are not recorded", "Readiness is ignored during rollouts", "The new Pods answer requests"), "Progressing and Available are separate conditions."),
            ("What makes schema changes safe to roll back?", "Expand first and remove old structures later", ("Running migrations in liveness probes", "Dropping columns before deploying", "Using a higher maxSurge"), "Old and new code must both work with the schema."),
        ),
    ),
    "track-kubernetes-persistent-storage": Entry(
        explain="""A Pending claim is normal for a moment and a problem when it stays. Its events give one of a few answers: the class does not exist, the provisioner failed (permissions, quota, unsupported size or access mode), no static volume matches, or `waiting for first consumer`, which is expected with WaitForFirstConsumer until a Pod uses the claim.

A claim with no `storageClassName` gets the default class if one is marked. An empty string means "no dynamic provisioning", a subtle difference that leaves claims waiting for a hand made volume.

Most claim fields are immutable after creation, so correcting a mistake means delete and recreate. That is harmless while the claim is Pending and holds nothing, and dangerous once Bound: check the reclaim policy first.

A volume with **Retain** survives its claim and shows `Released`. It is not reused automatically, to protect the old data. To reattach it, an administrator clears the old `claimRef` or creates a new PersistentVolume pointing at the same disk, then binds a new claim to it by name. Cloning and snapshots offer safer ways to experiment with a copy than touching the original.""",
        diagram="""PVC Pending -> class exists? -> provisioner succeeds? -> PV created -> Bound
                   no: not found        no: ProvisioningFailed
delete Bound PVC:  reclaim Delete -> disk destroyed
                   reclaim Retain -> PV Released (data kept, needs manual rebinding)""",
        example="""**Recovering a retained volume.** A claim was deleted by mistake, but the class uses Retain. The volume is Released and the data is still there.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pv
NAME      CAPACITY   ACCESS MODES   RECLAIM POLICY   STATUS     CLAIM
pv-9a1c   20Gi       RWO            Retain           Released   shop/wiki-pages
$ kubectl patch pv pv-9a1c --type=json -p '[{"op":"remove","path":"/spec/claimRef"}]'
persistentvolume/pv-9a1c patched
$ kubectl get pv pv-9a1c
NAME      CAPACITY   ACCESS MODES   RECLAIM POLICY   STATUS      CLAIM
pv-9a1c   20Gi       RWO            Retain           Available
```

Now apply a claim with `volumeName: pv-9a1c`, the matching class, size and access mode. Without `volumeName` another claim could take the volume first.""",
        commands="""kubectl get pvc -n wiki                   # STATUS, bound volume and class
kubectl describe pvc wiki-pages -n wiki  # the provisioning event that explains Pending
kubectl get storageclass                  # which class is default, its binding mode
kubectl get pv -o custom-columns=NAME:.metadata.name,RECLAIM:.spec.persistentVolumeReclaimPolicy,STATUS:.status.phase
kubectl patch pv pv-9a1c -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'   # protect data before risky work
kubectl get pods -n kube-system           # is the CSI controller running""",
        machine="kubernetes-persistent-storage",
        run=("kubectl describe pvc wiki-pages -n wiki", "kubectl get storageclass", "kubectl get pv"),
        failures=(
            ("waiting for first consumer to be created before binding", "Whether any Pod references the claim and can be scheduled", "Create or unblock the Pod that uses the claim"),
            ("ProvisioningFailed with access denied or quota exceeded", "Claim events and CSI controller logs", "Grant the driver permission or raise the storage quota"),
            ("Claim with empty storageClassName stays Pending", "storageClassName is set to an empty string", "Name a class or create a matching volume by hand"),
            ("Released volume is not reused by a new claim", "The PV still holds the old claimRef", "Clear the claimRef deliberately and bind the new claim by volume name"),
        ),
        real="""Storage classes are defined by the platform team in Terraform or Git, with Retain for databases and a documented backup for each. Admission policy can stop claims on unapproved classes, and ResourceQuota limits total storage per namespace so one team cannot consume the array.

Alerts cover claims Pending beyond a few minutes and volumes above a usage threshold. Velero or array snapshots protect volumes, and restores are rehearsed. Finance notices orphaned Released volumes, so there is a review process that verifies ownership before anything is deleted: deleting the wrong one is unrecoverable.""",
        quiz=(
            ("A claim shows waiting for first consumer. Is this an error?", "Not necessarily; binding waits for a Pod", ("Yes, the class is missing", "Yes, the driver crashed", "Yes, the quota is full"), "That is the WaitForFirstConsumer binding mode."),
            ("What state is a retained volume in after its claim is deleted?", "Released", ("Available", "Bound", "Failed"), "It keeps the old claim reference."),
            ("When is deleting and recreating a claim safe?", "When it is Pending and holds no data", ("Whenever the Pod is stopped", "When the policy is Delete", "After a node reboot"), "A bound claim may destroy data when removed."),
        ),
    ),
    "track-kubernetes-rbac-least-privilege": Entry(
        explain="""Building a least privilege role is easiest from evidence. Run the pipeline's commands, note every verb and resource, and remember what tools do behind the scenes: `kubectl apply` needs get and patch (and create for new objects), `rollout status` needs to get, list and watch Deployments, and `logs` needs get on the `pods/log` subresource. `exec` needs `pods/exec`. API audit logs show exactly what was called and refused.

Rules match an API group, a resource and a verb. The core group is the empty string; Deployments are in `apps`. A wrong group looks correct in review and grants nothing. `resourceNames` narrows a rule to particular objects, but cannot restrict `create`, and list requests must name the object with a field selector.

Identity matters as much as permission. Since 1.24 Kubernetes no longer creates a long lived token Secret for each service account. Pods receive short lived projected tokens, `kubectl create token` issues one on demand, and external CI should use OIDC federation or short lived tokens so nothing permanent can leak. Set `automountServiceAccountToken: false` on workloads that never call the API.

Note what a permission implies: patching a Deployment means choosing its image and service account, so it can reach whatever that namespace's Pods can reach, including Secrets.""",
        diagram="""CI job -> short-lived token -> API server
                                 | authn: system:serviceaccount:shop:ci-deployer
                                 | RoleBinding -> Role: apps/deployments get,list,patch,update
                                 v
                        allowed, or 403 with verb, resource and group named""",
        example="""**Reading a refusal.** The pipeline applies successfully and then fails at `rollout status`. The error names exactly what is missing.

Illustrative output (not captured from a live system):

```bash
$ kubectl rollout status deployment/web -n shop --as=system:serviceaccount:shop:ci-deployer
Error from server (Forbidden): deployments.apps "web" is forbidden: User "system:serviceaccount:shop:ci-deployer" cannot watch resource "deployments" in API group "apps" in the namespace "shop"
$ kubectl auth can-i watch deployments.apps -n shop --as=system:serviceaccount:shop:ci-deployer
no
```

Add `watch` to the Deployments rule only. Do not switch to the `edit` ClusterRole to save time: it would add Secret reading and Pod creation that the pipeline never uses.""",
        commands="""kubectl auth can-i --list --as=system:serviceaccount:shop:ci-deployer -n shop   # full effective list
kubectl get rolebinding ci-deployer -n shop -o yaml      # subject kind, name and namespace
kubectl get role deployer -n shop -o yaml                # apiGroups, resources, verbs
kubectl create token ci-deployer -n shop --duration=15m  # short lived token for a test
kubectl get clusterrolebindings -o wide | grep shop      # cluster-wide grants to this team
kubectl api-resources --api-group=apps -o wide           # group and supported verbs""",
        machine="kubernetes-rbac-least-privilege",
        run=("kubectl auth can-i --list --as=system:serviceaccount:shop:ci-deployer -n shop",),
        failures=(
            ("Forbidden although the Role lists the resource", "apiGroups in the rule against the resource's real group", "Put the rule under the correct API group"),
            ("cannot get resource pods/log", "Whether the subresource is listed separately", "Add the pods/log subresource with the get verb"),
            ("error: You must be logged in to the server (Unauthorized)", "Token expiry and audience used by the pipeline", "Issue a fresh short lived token through federation or the TokenRequest API"),
            ("RoleBinding rejected: cannot change roleRef", "The binding already references another role", "Delete the binding and recreate it with the intended role"),
        ),
        real="""RBAC manifests sit in Git with the platform team as code owners, so a widened permission is a visible diff. CI authenticates with OIDC federation from the pipeline system, which removes stored kubeconfigs. Audit logs are kept and alert on Forbidden bursts from service accounts, which usually mean either a broken release or someone probing.

With GitOps the pipeline often needs no cluster access at all: it only writes to Git, and the in-cluster controller applies. That is the strongest least privilege available, and the controller's own permissions then become the thing to review.""",
        quiz=(
            ("Which API group are Deployments in?", "apps", ("The core group", "extensions only", "rbac.authorization.k8s.io"), "A rule under the wrong group grants nothing."),
            ("What does permission to view Pod logs require?", "get on pods/log", ("get on deployments", "watch on events", "list on secrets"), "Logs are a subresource."),
            ("Why prefer short lived tokens for CI?", "A leaked token stops working soon", ("They skip RBAC", "They grant cluster-admin safely", "They never need a binding"), "Exposure is limited in time."),
        ),
    ),
    "track-kubernetes-autoscaling": Entry(
        explain="""The controller's arithmetic is `desired = ceil(current replicas x current value / target value)`, with a tolerance band (10 percent by default) in which nothing happens. Four Pods at 90 percent against a 60 percent target give six. With several metrics it takes the largest answer.

Utilisation is measured against **requests**, so the request value changes scaling behaviour: an inflated request makes a busy service look idle. A sidecar without a request also breaks the calculation for the whole Pod, which the `ContainerResource` metric type avoids by targeting one container.

`behavior` shapes the speed. By default scale up is fast and scale down waits out a 300 second stabilisation window, so brief dips do not remove capacity you need again. New Pods take time to become ready, so a target of 90 percent leaves no room while they start; 50 to 70 percent is a common starting range to tune from.

CPU is often the wrong signal. Queue consumers and IO bound services can be overloaded with idle CPUs. Use custom or external metrics through a metrics adapter, or **KEDA**, which can also scale to zero. Remove the fixed `replicas` from manifests managed by GitOps, or the two will keep overwriting each other.""",
        diagram="""kubelet -> metrics-server -> HPA controller (periodic)
                              desired = ceil(4 x 90 / 60) = 6
                              within min/max, after behavior rules
                                   -> Deployment replicas""",
        example="""**Unknown, then oscillating.** After adding requests the target shows a number, but replicas swing between 4 and 9 under steady load because each Pod spends its first minute warming a cache at full CPU.

Illustrative output (not captured from a live system):

```bash
$ kubectl get hpa ticketing -n events
NAME   REFERENCE        TARGETS        MINPODS   MAXPODS   REPLICAS
web    Deployment/web   cpu: 88%/60%   2         10        9
$ kubectl describe hpa ticketing -n events
Events:
  Normal  SuccessfulRescale  New size: 9; reason: cpu resource utilization above target
  Normal  SuccessfulRescale  New size: 4; reason: All metrics below target
```

A readiness probe that passes only after warm up helps, and a scale up policy limiting Pods per minute stops the controller reacting to its own start up load. Measure before and after; do not guess the window.""",
        commands="""kubectl get hpa -n events                     # current against target and replica bounds
kubectl describe hpa ticketing -n events            # conditions AbleToScale, ScalingActive, ScalingLimited
kubectl top pods -n events                    # are metrics available at all
kubectl get apiservices v1beta1.metrics.k8s.io   # metrics API registered and Available
kubectl -n kube-system get deploy metrics-server   # the usage data source
kubectl get hpa ticketing -n events -o yaml         # behavior policies and stabilisation window""",
        machine="kubernetes-autoscaling",
        run=("kubectl get hpa -n events", "kubectl describe hpa ticketing -n events"),
        failures=(
            ("unable to get metrics for resource cpu", "kubectl get apiservices and the metrics-server logs", "Restore metrics-server so the metrics API is Available"),
            ("Replicas oscillate under steady load", "Rescale events against Pod start up time", "Tune the stabilisation window and delay readiness until warm up is done"),
            ("Deployment jumps back to the manifest replica count on every sync", "A replicas field in Git alongside an HPA", "Remove the replicas field from the managed manifest"),
            ("Queue grows while CPU stays low and nothing scales", "What actually limits the worker", "Scale on queue depth with an external metric or KEDA"),
        ),
        real="""Autoscaling is tested with load tools before events such as a sale, watching how long from load to ready Pods and whether nodes must be added as well. The Cluster Autoscaler or Karpenter supplies machines, and quotas and maxReplicas cap the bill.

Prometheus alerts when an HPA sits at maximum or reports it cannot compute a metric, since both fail silently otherwise. Downstream capacity matters: scaling web Pods multiplies database connections, so pool sizes are planned for the maximum replica count, not the usual one.""",
        quiz=(
            ("4 replicas at 90% with a 60% target gives how many replicas?", "6", ("5", "8", "4"), "ceil(4 x 90 / 60) is 6."),
            ("Why does scale down wait by default?", "To avoid removing Pods during a brief dip", ("Pods cannot be deleted quickly", "Metrics are collected daily", "To let the image be removed"), "The stabilisation window damps flapping."),
            ("Which tool can scale a consumer to zero based on queue length?", "KEDA", ("metrics-server", "kube-proxy", "LimitRange"), "It scales on event sources."),
        ),
    ),
    "track-kubernetes-node-not-ready": Entry(
        explain="""A node's health is a heartbeat. The kubelet renews a Lease object and updates node conditions. If the control plane hears nothing for the grace period (tens of seconds), the node's Ready condition becomes **Unknown** and it is tainted unreachable. If the kubelet is alive but reports a problem, Ready is **False**. That distinction is your first clue: Unknown means investigate the machine, network or kubelet process; False means read what the kubelet is complaining about.

Work from outside in. Can you ping or SSH to it? Is the kubelet running, and what does its journal say? Is the runtime answering (`crictl info`)? Are disk, memory and PIDs exhausted? Is the clock correct and the kubelet's certificate valid? Is the CNI initialised?

Pods on an unreachable node keep their objects: after the default 300 second toleration they are marked for deletion, and stay Terminating until the kubelet confirms or an administrator declares the node gone. Force deleting removes the record, not necessarily the process.

If many nodes go NotReady at once, suspect something shared: the API endpoint or its load balancer, network, DNS, an expired certificate authority or a bad configuration rollout.""",
        diagram="""kubelet --lease heartbeat--> API server
   silent  -> Ready=Unknown -> taint unreachable -> (300s) pods marked for deletion
   unhappy -> Ready=False   -> reason in the condition (runtime, CNI, disk...)""",
        example="""**NotReady with a running kubelet.** SSH works and the kubelet is active, so read the condition message instead of restarting services at random.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe node worker-3
Conditions:
  Type    Status  Reason           Message
  Ready   False   KubeletNotReady  container runtime network not ready: NetworkReady=false reason:NetworkPluginNotReady message:Network plugin returns error: cni plugin not initialized
$ kubectl get pods -n kube-system -o wide --field-selector spec.nodeName=worker-3
NAME                 READY   STATUS             RESTARTS
calico-node-8xq2v    0/1     CrashLoopBackOff   12
kube-proxy-lm4rz     1/1     Running            0
```

The network agent is the fault, so its previous logs are the next step. Rebooting would hide the message and probably reproduce it.""",
        commands="""kubectl get nodes -o wide                       # version, runtime and address
kubectl describe node worker-3                   # conditions, reasons, taints, last heartbeat
kubectl get lease -n kube-node-lease             # when each kubelet last renewed
ssh worker-3 sudo journalctl -u kubelet -n 50    # the kubelet's own explanation
ssh worker-3 sudo crictl info                    # runtime responding and network ready
ssh worker-3 df -h                               # full disks break both runtime and kubelet
kubectl cordon worker-3                          # stop new Pods while you work""",
        machine="kubernetes-node-not-ready",
        run=("kubectl get nodes", "kubectl describe node worker-3"),
        failures=(
            ("Kubelet stopped posting node status", "Reach the machine and check the kubelet service", "Restore the machine or kubelet service after fixing why it stopped"),
            ("cni plugin not initialized", "Network agent Pod on that node and /etc/cni/net.d", "Repair the CNI agent so it writes its configuration"),
            ("x509 certificate errors in the kubelet log", "Certificate dates and the node clock", "Correct the time or renew the kubelet certificate"),
            ("Many nodes NotReady at the same moment", "API endpoint and load balancer health from a node", "Fix the shared path to the control plane before touching individual nodes"),
        ),
        real="""node-exporter and kube-state-metrics feed Prometheus, which pages when a node is NotReady beyond a few minutes and earlier for disk or memory trends. Cloud node pools can auto repair by replacing the machine; on your own hardware, out-of-band management (iDRAC, iLO) restarts it and Ansible rebuilds it.

Replacing is usually better than hand repairing, but collect the journal and runtime logs first or the cause returns unexplained. Capacity planning must assume at least one node can be lost, with replicas spread so no service depends on it. Recurring NotReady across one image version points at the image, so roll it back in Terraform or Cluster API.""",
        quiz=(
            ("What does Ready status Unknown indicate?", "The control plane has stopped hearing from the kubelet", ("The node is cordoned", "The kubelet reports low disk", "No Pods are scheduled there"), "False means the kubelet reports a problem; Unknown means silence."),
            ("Why can force deleting a Pod on an unreachable node be dangerous?", "The process may still be running there", ("The node is deleted too", "The Deployment is removed", "The image is erased"), "Only the API record is removed."),
            ("Several nodes go NotReady together. What should you suspect first?", "A shared dependency such as the API endpoint or network", ("A memory leak in one Pod", "A wrong image tag", "A missing ConfigMap"), "Simultaneous failures rarely have independent causes."),
        ),
    ),
    "track-kubernetes-node-disk-pressure": Entry(
        explain="""The kubelet watches two filesystems: **nodefs** (its own data, logs and emptyDir) and **imagefs** (images and container layers, often the same disk). It watches free space and free inodes. Default hard eviction thresholds on Linux include less than 10 percent nodefs available, less than 15 percent imagefs available and less than 5 percent nodefs inodes free.

Before evicting it tries to reclaim: image garbage collection removes unused images (by default starting above 85 percent usage and aiming for 80) and dead containers are cleaned up. If that is not enough it evicts Pods, choosing first those whose disk usage exceeds their requests, then by priority. Soft thresholds add a grace period; hard ones act immediately.

Evicted Pods remain as Failed records until deleted or collected, which is why listings fill with them.

The usual consumers are application logs written to stdout without rotation limits, files written inside the container layer, `emptyDir` growth, piled up images and the system journal. Kubelet log rotation (`containerLogMaxSize`, default 10Mi, and `containerLogMaxFiles`, default 5) covers container stdout, not files an application writes elsewhere. Prevent recurrence with `ephemeral-storage` requests and limits and `emptyDir.sizeLimit`, so the offending Pod is evicted rather than its neighbours.""",
        diagram="""disk fills -> reclaim: dead containers, unused images
              still below threshold? -> DiskPressure=True, NoSchedule taint
                                     -> evict Pods (usage over request first)
space freed -> condition clears after a transition period -> scheduling resumes""",
        example="""**Find the consumer before deleting anything.**

Illustrative output (not captured from a live system):

```bash
$ ssh worker-2 df -h /var
Filesystem      Size  Used Avail Use% Mounted on
/dev/sda3       100G   94G  6.0G  94% /var
$ ssh worker-2 sudo du -xh --max-depth=2 /var | sort -h | tail -3
11G   /var/lib/containerd
9.0G  /var/log/journal
68G   /var/lib/kubelet/pods
$ kubectl get pods -A --field-selector spec.nodeName=worker-2
```

Most space is under kubelet Pod directories, so it is an emptyDir, not images. Drill into the largest UID, match it to a Pod with `kubectl get pod -o jsonpath` on `metadata.uid`, and fix that application. Pruning images alone would free little and the pressure would return within hours.""",
        commands="""kubectl describe node worker-2                  # DiskPressure condition, taint and eviction events
kubectl get pods -A --field-selector=status.phase=Failed   # evicted records
ssh worker-2 df -h; ssh worker-2 df -i           # space and inodes
ssh worker-2 sudo crictl images                  # images held on the node
ssh worker-2 sudo crictl stats                   # per container usage
ssh worker-2 sudo journalctl --disk-usage        # size of the system journal
kubectl get --raw /api/v1/nodes/worker-2/proxy/stats/summary   # kubelet's view per Pod""",
        machine="kubernetes-node-disk-pressure",
        run=("kubectl describe node worker-2", "kubectl get pods -n shop"),
        failures=(
            ("The node was low on resource: ephemeral-storage", "Eviction message and which Pod used most", "Set ephemeral storage limits and fix the application writing the data"),
            ("No space left on device while df shows free space", "df -i for exhausted inodes", "Remove the source of the many small files and clean them up"),
            ("Disk stays full after deleting a large log file", "lsof for deleted files still held open", "Restart or signal the process that holds the file"),
            ("Pressure returns a few hours after cleanup", "Growth rate of the largest directories", "Add rotation or size limits to whatever is growing"),
        ),
        real="""Prometheus with node-exporter alerts on free space and on the predicted time until full, long before the kubelet acts. Nodes are built by Terraform or an image pipeline with a separate volume for container data so it cannot starve the operating system, and logs are shipped off the node by an agent with its own buffer limits.

Cleanup is automated carefully: unused images and old journals are safe; anything under a running Pod's directory belongs to the application team. After an incident, the offending service gets a limit and a log rotation change in Git rather than a bigger disk alone.""",
        quiz=(
            ("What does the kubelet try before evicting Pods for disk pressure?", "Removing unused images and dead containers", ("Deleting persistent volumes", "Restarting the node", "Scaling down Deployments"), "Reclaim comes first."),
            ("df shows space free but writes fail with No space left. What should you check?", "Inode usage", ("CPU throttling", "Memory limits", "DNS resolution"), "Many small files can exhaust inodes."),
            ("What makes the offending Pod be evicted instead of its neighbours?", "Ephemeral storage requests and limits", ("A higher replica count", "A readiness probe", "A NodePort Service"), "A limit ties usage to the Pod that causes it."),
        ),
    ),
    "track-kubernetes-drain-with-disruption-budget": Entry(
        explain="""Draining uses the **Eviction API**, not plain deletion. The API server checks every PodDisruptionBudget that selects the Pod and refuses with HTTP 429 if the eviction would break it; kubectl retries until its timeout. `kubectl delete pod` skips the check, which is why it feels like a shortcut and is really removing the protection.

A budget limits only **voluntary** disruption. A crashed node or an OOM kill ignores it, although Pods lost that way still count against what remains, so a budget can block a drain because something else is already unhealthy.

Choose `minAvailable` or `maxUnavailable`; the latter adapts better when replica counts change. A budget equal to the replica count, or `maxUnavailable: 0`, blocks all drains. A single replica with `minAvailable: 1` cannot be drained without downtime: add a replica or agree an outage window. Setting `unhealthyPodEvictionPolicy: AlwaysAllow` lets already broken Pods be evicted so they do not hold maintenance hostage.

Also plan where evicted Pods go. Spare capacity, anti-affinity rules and zonal volumes can leave replacements Pending, and then the budget correctly refuses the next eviction. Drain one node at a time and wait for the workload to be healthy again.""",
        diagram="""kubectl drain -> cordon -> for each Pod: POST eviction
                                  |  budget allows?  yes -> graceful termination
                                  |                  no  -> 429, retry
replacement scheduled elsewhere -> Ready -> budget has room for the next one""",
        example="""**The budget is not the problem.** Three cache replicas and `minAvailable: 2` should allow one eviction, but the drain waits.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pdb -n shop
NAME    MIN AVAILABLE   MAX UNAVAILABLE   ALLOWED DISRUPTIONS
cache   2               N/A               0
$ kubectl get pods -n shop -l app=cache -o wide
NAME      READY   STATUS    NODE
cache-0   1/1     Running   worker-2
cache-1   1/1     Running   worker-1
cache-2   0/1     Pending   <none>
```

Only two are healthy, so none can be spared. `cache-2` is Pending: describe it, and you might find required anti-affinity and only two schedulable nodes once worker-2 is cordoned. Add a node or use preferred affinity; do not delete the budget.""",
        commands="""kubectl get pdb -A                                  # ALLOWED DISRUPTIONS before you start
kubectl get pods -A -o wide --field-selector spec.nodeName=worker-2   # what will move
kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data --dry-run=client   # preview
kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data --timeout=10m
kubectl get pods -A --field-selector=status.phase=Pending   # replacements that found no home
kubectl uncordon worker-2                           # return the node to scheduling""",
        machine="kubernetes-drain-with-disruption-budget",
        run=("kubectl get pdb -n shop", "kubectl get pods -n shop -o wide"),
        failures=(
            ("Cannot evict pod as it would violate the pod's disruption budget", "kubectl get pdb and the health of the other replicas", "Add or repair replicas so the budget allows one eviction"),
            ("cannot delete Pods that declare no controller", "Which Pods have no owner", "Move the Pod under a controller, or use force only after accepting its loss"),
            ("Drain hangs on a Terminating Pod", "Finalizers, preStop hook and grace period", "Fix the shutdown hook or finalizer that never completes"),
            ("Replacements stay Pending after the eviction", "FailedScheduling events while the node is cordoned", "Add temporary capacity or relax a required anti-affinity rule"),
        ),
        real="""Node patching is usually automated (managed node pool upgrades, Cluster API or Ansible looping over nodes with `serial: 1`), and it respects budgets through the same API, so a bad budget stalls the whole fleet. Some managed services eventually force the upgrade after a timeout, which makes a blocked budget a scheduled outage.

Platform policy therefore rejects budgets that allow no disruption, and Prometheus alerts when ALLOWED DISRUPTIONS stays at zero. The change ticket names the nodes, the order, the health check between nodes and the stop condition.""",
        quiz=(
            ("Which action ignores a PodDisruptionBudget?", "Deleting the Pod directly", ("Draining the node", "Calling the Eviction API", "Autoscaler eviction of a node"), "Budgets are checked by eviction requests."),
            ("A budget allows 0 disruptions although minAvailable is below replicas. Why?", "Some replicas are already unhealthy", ("The node is cordoned", "Budgets reset hourly", "DaemonSets count against it"), "Only healthy Pods count."),
            ("Why is a budget of minAvailable 1 on one replica a problem?", "The node can never be drained cleanly", ("The Pod cannot restart", "It doubles memory use", "The Service loses its IP"), "No eviction is permitted."),
        ),
    ),
    "track-kubernetes-etcd-snapshot": Entry(
        explain="""`etcdctl snapshot save` asks one live member for a consistent copy of its database. Use a single endpoint. The API version variable is only needed on old etcd 3.3 tooling; 3.4 and later default to the v3 API. On etcd 3.6, `snapshot status` and `snapshot restore` belong to `etcdutl`.

Restore is not the reverse of save on a running cluster. You stop the API servers, run `etcdutl snapshot restore` into a **new** data directory on every member (with its name, peer URLs and initial cluster), point the etcd static Pod manifests at those directories and start again. The restore creates a new cluster identity, so members cannot mix old and new data.

Everything since the snapshot is lost: objects created afterwards vanish from the API while their containers may still run until kubelets reconcile. Controllers may also act on a rewound state, so a restore is a serious incident step, not an undo button. For one deleted namespace, reapplying from Git or a Velero restore is usually far better.

Snapshots contain every Secret. Encrypt them, restrict access and copy them off the node; a file on the control plane disk is lost with that disk. Also keep the PKI files and any encryption-at-rest configuration, or a restored database cannot be used.""",
        diagram="""save:     etcdctl -> one member (TLS client cert) -> pre-cleanup.db -> copy off node
restore:  stop apiservers -> etcdutl restore into new data dir on every member
          -> update etcd manifests -> start etcd -> start apiservers -> verify""",
        example="""**Check the file and get it off the machine.** A backup that exists only next to the database is not a backup.

Illustrative output (not captured from a live system):

```bash
$ ssh cp-1 sudo etcdutl snapshot status /var/backups/etcd/pre-cleanup.db -w table
+----------+----------+------------+------------+
|   HASH   | REVISION | TOTAL KEYS | TOTAL SIZE |
+----------+----------+------------+------------+
| 7c2a91f4 |   481223 |       2914 |      28 MB |
+----------+----------+------------+------------+
$ ssh cp-1 sudo sha256sum /var/backups/etcd/pre-cleanup.db
```

Compare the key count and size with recent backups: a file far smaller than usual suggests the wrong endpoint or an empty member. Record the checksum, copy the file to encrypted object storage, and only then delete the retired namespace.""",
        commands="""sudo grep -E 'data-dir|listen-client|cert-file|trusted-ca' /etc/kubernetes/manifests/etcd.yaml   # paths to use
sudo etcdctl --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key endpoint status -w table   # leader and DB size
sudo etcdutl snapshot status /var/backups/etcd/pre-cleanup.db -w table   # readable, sensible key count
sudo etcdutl snapshot restore /var/backups/etcd/pre-cleanup.db --data-dir /var/lib/etcd-restore   # single member form
kubectl get namespaces   # confirm the state before and after""",
        machine="kubernetes-etcd-snapshot",
        run=("kubectl get namespaces", "kubectl get all -n legacy"),
        failures=(
            ("Snapshot save fails with context deadline exceeded", "Endpoint URL and the certificate paths used", "Connect to the local client endpoint with the etcd CA, certificate and key"),
            ("Restore complains the data directory is not empty", "The path given to --data-dir", "Restore into a new empty directory and point etcd at it"),
            ("Secrets unreadable after restoring", "Whether the API server encryption configuration matches", "Back up and restore the encryption configuration and keys with the snapshot"),
            ("Members do not form a cluster after restore", "Member names, peer URLs and initial cluster values used", "Restore every member from the same snapshot with consistent cluster settings"),
        ),
        real="""Scheduled snapshots run from a systemd timer or CronJob on the control plane, are copied to encrypted, versioned object storage in another account and are alerted on when missing or unusually small. Managed services run etcd for you and usually do not give you snapshot access, so teams rely on Git and Velero there.

Before any destructive change, the ticket records the snapshot name, checksum and restore procedure. Restores are rehearsed on a throwaway cluster, because the first attempt at the flags should not happen during an outage.""",
        quiz=(
            ("How is a restore performed?", "Into a new data directory on every member with the API stopped", ("By streaming into the running leader", "With kubectl apply of the file", "On one member while others keep old data"), "Restore creates a new cluster state."),
            ("Why must snapshots be protected like credentials?", "They contain every Secret", ("They can restart nodes", "They include SSH keys of users", "They disable RBAC"), "The whole API database is in the file."),
            ("What happens to objects created after the snapshot when you restore it?", "They are gone from the cluster state", ("They are merged in", "They are kept read only", "They are replayed from logs"), "The state rewinds."),
        ),
    ),
    "track-kubernetes-helm-rollback": Entry(
        explain="""Helm keeps each revision's rendered manifest and values, by default in a Secret per revision in the release namespace. `helm rollback` takes the manifest of the chosen revision, computes a patch against the current release and live objects, applies it and records a **new** revision. History is never rewritten, and the number of kept revisions is limited (`--history-max`).

Rollback restores what Helm manages, nothing else. CRDs from the chart's `crds/` directory are not reverted. Data written by a migration hook stays migrated; rollback runs its own hooks, not a reverse migration. PersistentVolume contents are untouched.

Without `--wait`, success means the objects were accepted, not that the application is healthy, so verify Pods and a real request. Helm 3's `--atomic` (in Helm 4 `--rollback-on-failure`) reverses a failed upgrade automatically.

A release left in `pending-upgrade` happens when the client is killed mid operation. Make sure no job is still running, then roll back to the last revision marked deployed or superseded. Deleting the release Secret by hand should be a last resort.

If Argo CD renders the chart, Helm has no release history to roll back: revert the commit instead.""",
        diagram="""rev 1 deployed -> rev 2 upgrade (bad) -> rollback 1
                                           -> rev 3 = manifest of rev 1
stored per revision: chart, values, rendered manifest, status
not reverted: CRDs, database changes, volume data""",
        example="""**Confirm what changed before rolling back.** Compare the values of the two revisions so the next upgrade does not reintroduce the fault.

Illustrative output (not captured from a live system):

```bash
$ helm get values storefront -n retail --revision 1
USER-SUPPLIED VALUES:
image:
  tag: "1.26"
$ helm get values storefront -n retail --revision 2
USER-SUPPLIED VALUES:
image:
  tag: 1.27-missing
$ helm rollback storefront 1 -n retail --wait --timeout 3m
Rollback was a success! Happy Helming!
```

The tag is the whole difference. Correct the values file in Git now; the pipeline still holds the bad tag and its next run would upgrade the release to it again.""",
        commands="""helm history storefront -n retail                 # revision numbers and STATUS
helm status storefront -n retail                  # current state of the release
helm get values storefront -n retail --revision 2 # what was supplied at that revision
helm get manifest storefront -n retail --revision 1   # objects you are returning to
helm rollback storefront 1 -n retail --wait --timeout 3m
kubectl rollout status deployment/web -n retail   # the workload really is healthy""",
        machine="kubernetes-helm-rollback",
        run=("helm history storefront -n retail", "kubectl get pods -n retail"),
        failures=(
            ("Error: release: not found", "The namespace used; helm list -A", "Run the command in the namespace where the release is installed"),
            ("Release stuck in pending-upgrade", "helm history and whether a pipeline is still running", "Stop the other operation and roll back to the last good revision"),
            ("Rollback succeeds but Pods stay unhealthy", "Migrations, CRDs or external changes made with the upgrade", "Reverse the changes Helm does not manage using their own procedure"),
            ("A hand edited object keeps its edit after rollback", "helm get manifest against the live object", "Apply the intended state through the chart so the release matches"),
        ),
        real="""Pipelines run `helm upgrade --install` with `--wait`, a timeout and automatic rollback, then smoke test. The chart and values live in Git, so the permanent fix is a revert and the release history is a convenience for the incident, not the source of truth.

Prometheus and kube-state-metrics show the failing Pods; a deployment marker on dashboards ties an error spike to a revision. Restrict who may run Helm against production, since release Secrets contain all supplied values. Database migrations ship as separate, backward compatible steps so application rollback stays possible.""",
        quiz=(
            ("After helm rollback storefront 1 from revision 2, what is the current revision?", "3", ("1", "2", "0"), "Rollback adds a revision."),
            ("Which of these does helm rollback not revert?", "Data changed by a migration", ("The Deployment image", "A Service port from the chart", "A ConfigMap from the chart"), "Helm manages objects, not application data."),
            ("Without --wait, what does a successful rollback message mean?", "The objects were accepted by the API", ("All Pods are ready", "Users can reach the service", "The database is consistent"), "Check readiness separately."),
        ),
    ),
}
