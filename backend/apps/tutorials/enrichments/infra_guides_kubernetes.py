"""Kubernetes guides (five short guides)."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "kubernetes-core-concepts": Entry(
        explain="""Kubernetes is easiest to understand as a database of intentions with a set of programs that act on it. You send objects (a Deployment, a Service) to the **API server**. It authenticates you, checks your permissions, validates the object and stores it in **etcd**. Nothing has started yet.

**Controllers** watch the API server and compare what was asked for with what exists. The Deployment controller creates a ReplicaSet; the ReplicaSet controller creates Pod objects. The **scheduler** notices Pods with no node assigned, filters out nodes that cannot take them, scores the rest and records its choice. The **kubelet** on that node sees the assignment, asks the container runtime (containerd or CRI-O, through the CRI interface) to pull the image and start the containers, and reports status back.

Each component only talks to the API server, and each keeps retrying. That is why the system recovers from a lost node or a restarted controller without a script re-running: the desired state is still stored, so the loop simply continues.

The trade-off is that changes are asynchronous. `kubectl apply` returning success means the request was accepted, not that the application works. You confirm with status, events and the application's own health.

Production clusters run three control plane nodes (etcd needs a majority to accept writes), spread worker nodes across failure zones, restrict access with RBAC and keep every manifest in version control.""",
        diagram="""kubectl / CI  --HTTPS-->  API server  <-->  etcd (stored objects)
                              ^   ^   ^
            watch/update      |   |   +---- scheduler: picks a node for a new Pod
                              |   +-------- controllers: Deployment -> ReplicaSet -> Pods
                              |
                 kubelet (each node) --CRI--> containerd --> containers
                 kube-proxy (each node): sends Service traffic to Pod addresses""",
        example="""**Following one command through the cluster.** You run `kubectl apply -f web.yaml` for a Deployment of three replicas. Read the events afterwards and each component signs its own work, which tells you where a stuck request stopped. No ReplicaSet means the controller manager; Pods with no node mean the scheduler; a node assigned but no container means the kubelet or the runtime.

Illustrative output (not captured from a live system):

```bash
$ kubectl get events --sort-by=.lastTimestamp
REASON              OBJECT                    MESSAGE
ScalingReplicaSet   deployment/web            Scaled up replica set web-7d4b9 to 3
SuccessfulCreate    replicaset/web-7d4b9      Created pod: web-7d4b9-kq2mz
Scheduled           pod/web-7d4b9-kq2mz       Successfully assigned default/web-7d4b9-kq2mz to worker-2
Pulled              pod/web-7d4b9-kq2mz       Container image "nginx:1.26" already present on machine
Started             pod/web-7d4b9-kq2mz       Started container web
```

Events are kept for a limited time (one hour by default), so during an incident read them early.""",
        commands="""kubectl config current-context      # which cluster you are about to change
kubectl cluster-info                # API server address you are talking to
kubectl get nodes -o wide           # STATUS, kubelet version and container runtime per node
kubectl get pods -n kube-system     # the cluster's own components; all should be Running
kubectl api-resources               # every object type, its short name and whether it is namespaced
kubectl explain deployment.spec     # field documentation for your cluster's version
kubectl diff -f web.yaml            # what apply would change, before changing it""",
        failures=(
            ("The connection to the server localhost:8080 was refused", "kubectl config view; check KUBECONFIG and ~/.kube/config", "Point KUBECONFIG at the correct kubeconfig file for the cluster"),
            ("Apply succeeds but no Pods appear", "kubectl describe replicaset and read the events", "Fix the admission or quota rejection reported on the ReplicaSet"),
            ("Pods stay Pending on a healthy-looking cluster", "kubectl describe pod and read the FailedScheduling event", "Lower the requests or add capacity that satisfies the scheduling constraint"),
            ("A manual edit to a live object disappears later", "Compare the object with the manifest in Git and check which tool owns it", "Change the manifest in version control and let it be applied again"),
        ),
        real="""A platform team usually builds clusters with Terraform, either a managed service (EKS, AKS, GKE) or virtual machines bootstrapped with kubeadm. People sign in through the company identity provider with OIDC, and RBAC maps their groups to namespaces. A CI pipeline builds an image and pushes it to a registry; a GitOps tool or deploy job applies the manifests. Prometheus scrapes the control plane, nodes and applications, and logs are shipped to a central store because Pod logs vanish with the Pod.

At scale the common problems are not exotic: missing resource requests that overload nodes, many teams sharing one namespace, and clusters left so many versions behind that an upgrade becomes a project.""",
        quiz=(
            ("What does a successful kubectl apply guarantee?", "The API server accepted and stored the object", ("The containers are running and healthy", "A node has been chosen for every Pod", "The image was pulled on all nodes"), "Everything after storage happens asynchronously."),
            ("Which component decides the node for a new Pod?", "The scheduler", ("The kubelet", "The controller manager", "kube-proxy"), "The kubelet only runs Pods already assigned to its node."),
            ("Why can the cluster recover after a controller restarts?", "Desired state is stored and compared again with reality", ("Controllers keep a local log of commands", "The kubelet replays the last kubectl command", "etcd restarts the containers directly"), "Reconciliation works from current state, not from a history of actions."),
        ),
    ),
    "kubernetes-pods-and-deployments": Entry(
        explain="""This part goes into what governs a rollout in production. A Deployment never changes running Pods. Editing its Pod template (image, environment, resources, labels) creates a new ReplicaSet, identified by a hash of the template, and the Deployment moves replicas from the old one to the new one. Changing only `replicas` scales the current ReplicaSet and creates no new revision.

Two settings control the pace. **maxSurge** is how many Pods may exist above the desired count during an update, and **maxUnavailable** is how many may be missing. Both default to 25 percent. With `maxUnavailable: 0` capacity is never reduced, but the cluster needs room for the surge Pods.

The rollout trusts **readiness**. Without a readiness probe, a container counts as ready as soon as it starts, so a broken release can replace every good Pod. `minReadySeconds` adds a soak time, and `progressDeadlineSeconds` (default 600) marks the rollout failed if it stops advancing. Kubernetes reports the failure; it does not roll back by itself.

Shutdown matters as much as startup. A deleted Pod is removed from Service endpoints and sent SIGTERM at roughly the same time, so requests can still arrive for a moment. A short `preStop` delay and an application that finishes in-flight work within `terminationGracePeriodSeconds` (default 30) avoid errors during deploys.

Spread replicas with topology spread constraints and protect them with a PodDisruptionBudget, or three copies may all sit on one node.""",
        diagram="""Deployment web (replicas 4, maxSurge 1, maxUnavailable 0)
   |-- ReplicaSet web-6c9f (v1)   4 -> 3 -> 2 -> 1 -> 0
   |-- ReplicaSet web-85d7 (v2)   0 -> 1 -> 2 -> 3 -> 4
each step: create v2 Pod -> readiness passes -> remove one v1 Pod
removal:   leave endpoints + preStop/SIGTERM -> wait grace period -> SIGKILL""",
        example="""**A release that must not lose capacity.** Four replicas each handle a quarter of peak traffic, so none may be missing: `maxSurge: 1` and `maxUnavailable: 0`, plus a readiness probe on `/ready` and `minReadySeconds: 10`. The new image has a bad database URL, so the first new Pod never becomes ready. The rollout stops there with all four old Pods still serving.

Illustrative output (not captured from a live system):

```bash
$ kubectl rollout status deployment/web --timeout=60s
Waiting for deployment "web" rollout to finish: 1 out of 4 new replicas have been updated...
error: timed out waiting for the condition
$ kubectl get replicasets -l app=web
NAME       DESIRED   CURRENT   READY   AGE
web-6c9f   4         4         4       6d
web-85d7   1         1         0       2m
$ kubectl rollout undo deployment/web
deployment.apps/web rolled back
```

`undo` restores service. Then revert the image or configuration change in Git, or the next pipeline run ships it again. A pipeline should run `rollout status` and fail the job when it times out.""",
        commands="""kubectl rollout status deployment/web         # exits non-zero if the progress deadline is exceeded
kubectl rollout history deployment/web        # revisions you can return to
kubectl get rs -l app=web                     # old ReplicaSets kept at 0 are the rollback points
kubectl describe deployment web               # strategy, conditions and recent scaling events
kubectl rollout restart deployment/web        # new Pods with the same template, e.g. after a Secret change
kubectl get pods -l app=web -o wide           # are replicas spread across nodes?
kubectl get pdb                               # how many may be evicted during maintenance""",
        failures=(
            ("ProgressDeadlineExceeded in the Deployment conditions", "kubectl describe deployment and the events of the newest Pod", "Roll back, then correct whatever stops the new Pods becoming ready"),
            ("Brief 502 or connection reset errors on every deploy", "Compare error timestamps with Pod termination events", "Add a preStop delay and handle SIGTERM by finishing open requests"),
            ("Selector does not match template labels on apply", "Read the validation error and compare selector with template labels", "Make the template labels satisfy the selector before creating the Deployment"),
            ("All replicas lost together when one node failed", "kubectl get pods -o wide shows them on the same node", "Add topology spread constraints across nodes or zones"),
        ),
        real="""Delivery is normally automated: CI builds an image tagged with the commit, records its digest in the manifest and a GitOps controller such as Argo CD applies it. Humans approve the change in a pull request rather than running kubectl against production. Prometheus, with kube-state-metrics, alerts when available replicas stay below desired or a rollout stops progressing, and the application's error rate decides whether a release was good.

Teams that outgrow plain rolling updates use canary tools (Argo Rollouts, Flagger) with a service mesh or ingress to shift a small share of traffic first. At scale the recurring problems are mutable tags such as latest, database migrations that old and new Pods cannot both tolerate, and a surge that cannot be scheduled because the cluster is full.""",
        quiz=(
            ("Which change creates a new ReplicaSet?", "Editing the image in the Pod template", ("Scaling replicas from 3 to 5", "Adding an annotation on the Deployment itself", "Deleting one of the Pods"), "Only Pod template changes start a rollout."),
            ("With maxUnavailable 0 and maxSurge 1, what happens if the new Pod never becomes ready?", "The old Pods keep serving and the rollout stalls", ("The old Pods are removed anyway", "Kubernetes rolls back automatically", "The Deployment is deleted after the deadline"), "Old Pods are only removed as new ones become ready."),
            ("Why can requests fail while a Pod terminates?", "Endpoint removal and SIGTERM happen in parallel", ("SIGKILL is always sent first", "The Service keeps the Pod until it restarts", "The scheduler moves the Pod while serving"), "Load balancers need a moment to stop sending traffic."),
        ),
    ),
    "kubernetes-services-and-ingress": Entry(
        explain="""A Service's ClusterIP is not attached to any network card. It is a rule. The control plane watches for Pods that match the selector and writes their addresses into **EndpointSlice** objects, listing only ready Pods for normal traffic. **kube-proxy** on every node turns those slices into packet rules (iptables or nftables, IPVS on some older setups), and some CNI plugins such as Cilium replace kube-proxy with eBPF. A connection to the ClusterIP is rewritten to one backend address. Balancing is per connection, not per request, so long-lived gRPC or HTTP/2 connections can pile up on one Pod.

**CoreDNS** gives each Service the name `service.namespace.svc.cluster.local`. A headless Service (`clusterIP: None`) returns the Pod addresses themselves, which StatefulSets use.

**Ingress** is only configuration. An ingress controller, which you install, reads the objects and configures a proxy that terminates TLS and routes by host and path. An Ingress with no controller does nothing. The Ingress API is frozen: new routing features go into the **Gateway API**, which separates the infrastructure team's Gateway from application teams' HTTPRoutes. The community ingress-nginx controller was retired in 2026, so check which controller a cluster runs before planning on it.

For external traffic, `type: LoadBalancer` asks the cloud (or MetalLB on bare metal) for an address. `externalTrafficPolicy: Local` preserves the client source address but only sends traffic to nodes that host a ready Pod.""",
        diagram="""client -> DNS shop.example.com -> cloud load balancer
                                        |
                                 ingress controller Pods  (TLS ends here)
                                   /api |            | /
                              Service api        Service web
                              (ClusterIP)        (ClusterIP)
                                   |                  |
                        EndpointSlice: ready Pod IPs, programmed into every node""",
        example="""**Tracing a 503.** `https://shop.example.com/api` returns 503 while the Pods show Running. Work inward one hop at a time: the Ingress names a Service, the Service needs endpoints, the endpoints need ready Pods.

Illustrative output (not captured from a live system):

```bash
$ kubectl get ingress shop
NAME   CLASS   HOSTS              ADDRESS       PORTS     AGE
shop   nginx   shop.example.com   203.0.113.20  80, 443   30d
$ kubectl get endpointslices -l kubernetes.io/service-name=api
NAME        ADDRESSTYPE   PORTS     ENDPOINTS   AGE
api-x7k2p   IPv4          <unset>   <unset>     30d
$ kubectl get pods -l app=api
NAME          READY   STATUS    RESTARTS   AGE
api-5f7-9qk   0/1     Running   0          12m
```

The Pod is Running but not Ready, so it is not an endpoint and the controller has nowhere to send the request. The fault is the readiness check or what it depends on, not the Ingress. Had the Pods been Ready with empty endpoints, the selector would be the suspect.""",
        commands="""kubectl get svc -o wide                                        # type, ports and selector of each Service
kubectl get endpointslices -l kubernetes.io/service-name=api   # the addresses actually receiving traffic
kubectl run tmp --rm -it --image=busybox:1.36 --restart=Never -- nslookup api.shop   # in-cluster DNS
kubectl describe ingress shop                                  # rules, backends and controller events
kubectl get ingressclass                                       # which controllers are installed
kubectl port-forward svc/api 8080:80                           # test the Service path without DNS or Ingress
curl -v --resolve shop.example.com:443:203.0.113.20 https://shop.example.com/api   # test before changing DNS""",
        failures=(
            ("Service has no endpoints and clients time out or are refused", "Compare the Service selector with Pod labels and check Pod readiness", "Make the selector match the labels and get the Pods Ready"),
            ("Connection refused although endpoints are listed", "Compare targetPort with the port the process listens on", "Set targetPort to the container's real listening port"),
            ("Ingress has no address and nothing answers", "kubectl get ingressclass and the controller Pods", "Install a controller and set the matching ingressClassName"),
            ("504 Gateway Timeout from the ingress", "Controller logs and NetworkPolicies in the backend namespace", "Allow traffic from the ingress controller and fix the slow backend"),
        ),
        real="""A company typically splits ownership: the platform team runs the load balancer, the ingress or gateway controller and cluster DNS; application teams own their Services and routes. external-dns creates the public records from those routes, cert-manager obtains and renews certificates, and Terraform manages the DNS zone, firewall rules and any WAF in front.

Monitoring watches request rate, error codes and latency at the ingress, because that is what users feel, plus certificate expiry and CoreDNS errors. Common trouble at scale: a client resolving short external names tries every cluster search domain first and floods CoreDNS; one shared ingress controller reload affects everyone; and a team exposes dozens of LoadBalancer Services, each billed separately.""",
        quiz=(
            ("Which object holds the Pod addresses currently behind a Service?", "EndpointSlice", ("Ingress", "ConfigMap", "ReplicaSet"), "The control plane maintains slices from the selector and readiness."),
            ("What does an Ingress object do on a cluster with no ingress controller?", "Nothing, because nothing acts on it", ("Opens port 80 on every node", "Creates a cloud load balancer itself", "Falls back to routing through kube-proxy"), "The controller is what implements the rules."),
            ("Why can one Pod receive most gRPC traffic behind a ClusterIP?", "Balancing happens per connection, and the connections are long-lived", ("kube-proxy always picks the first Pod", "DNS caches a single Pod address forever", "gRPC bypasses Service rules"), "Request-level balancing needs a mesh or client-side balancing."),
        ),
    ),
    "kubernetes-configmaps-secrets-and-probes": Entry(
        explain="""How configuration reaches a process decides whether a change takes effect. Environment variables are read once, when the container starts; editing the ConfigMap changes nothing until the Pod is replaced. A mounted ConfigMap or Secret is refreshed by the kubelet after a delay, but the application must reread the file, and a `subPath` mount never updates. Teams avoid the ambiguity by giving each configuration version a new name (Kustomize generators add a hash) or a checksum annotation, so a config change is an ordinary rollout with an ordinary rollback.

Secret values are base64 encoded, which is not encryption. Protect them with RBAC (anyone who can create Pods in a namespace can read its Secrets by mounting them), encryption at rest for etcd, and an external store (Vault, a cloud secret manager) synced in by External Secrets Operator or a CSI driver.

The three probes answer different questions. **Startup** holds the others back until a slow application is up. **Readiness** controls whether the Pod receives Service traffic. **Liveness** restarts a container that is stuck. Defaults are a 10 second period, 1 second timeout and 3 failures.

The most damaging mistake is a liveness probe that checks a dependency. If the database slows down, every Pod is restarted at once and a partial problem becomes an outage. Liveness should test only the process itself; readiness may include what is needed to serve.""",
        diagram="""ConfigMap / Secret --env (read at start)------------> process
                  \\-volume (refreshed later)---------> /etc/app/*
kubelet probes each container:
  startupProbe  fail -> restart           (others wait until it succeeds)
  readinessProbe fail -> removed from EndpointSlice, keeps running
  livenessProbe  fail -> container restarted""",
        example="""**A slow Java service that keeps restarting.** It needs about 90 seconds to start, but the liveness probe allows 3 failures at 10 second intervals, so it is killed after roughly 30 seconds, every time. Raising `initialDelaySeconds` would work, but also delays detecting a later hang. A startup probe with `periodSeconds: 5` and `failureThreshold: 36` allows 180 seconds to start, after which the strict liveness probe takes over.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod billing-6b8f-2pxl7
Events:
  Warning  Unhealthy  Liveness probe failed: Get "http://10.244.2.9:8080/healthz": connect: connection refused
  Normal   Killing    Container billing failed liveness probe, will be restarted
$ kubectl get pod billing-6b8f-2pxl7
NAME                 READY   STATUS    RESTARTS      AGE
billing-6b8f-2pxl7   0/1     Running   6 (20s ago)   5m
```

The exit code alone would suggest a crash; the events show the kubelet did it.""",
        commands="""kubectl create configmap app-config --from-file=app.properties --dry-run=client -o yaml   # generate, review, commit
kubectl get configmap app-config -o yaml             # the values the cluster really has
kubectl describe secret db-creds                     # key names and sizes without printing values
kubectl exec deploy/billing -- ls -l /etc/app        # what the container actually sees
kubectl get events --field-selector reason=Unhealthy # probe failures across the namespace
kubectl rollout restart deployment/billing           # pick up changed environment variables
kubectl auth can-i get secrets -n shop               # check who can read Secrets""",
        failures=(
            ("CreateContainerConfigError: secret or configmap not found", "kubectl describe pod names the missing object or key", "Create the object or key in the same namespace as the Pod"),
            ("Changed a ConfigMap but the application shows the old value", "Check whether it is an env variable, a subPath mount or a cached file", "Roll the Deployment so new containers read the new configuration"),
            ("Restart loop during startup with Liveness probe failed", "Compare the real startup time with period times failure threshold", "Add a startup probe that allows the application enough time"),
            ("All replicas restart together when the database is slow", "See what the liveness endpoint checks", "Remove external dependencies from the liveness check"),
        ),
        real="""Configuration usually lives in Git beside the manifests, with one overlay per environment in Kustomize or one values file in Helm. Secrets do not: Terraform creates the database and stores its password in a secret manager, External Secrets Operator copies it into a Kubernetes Secret, and a workload identity lets the operator authenticate without a static key. Rotation is then a change in one place followed by a rolling restart.

Prometheus alerts on rising restart counts and on Pods that stay not ready. Review asks two questions of every new service: what happens to each probe when a dependency is down, and can this secret be rotated without an outage.""",
        quiz=(
            ("Which probe removes a Pod from Service traffic without restarting it?", "Readiness", ("Liveness", "Startup", "None of the three"), "Failed readiness only changes endpoint membership."),
            ("A ConfigMap mounted with subPath is edited. What does the running container see?", "The old content until the Pod is replaced", ("The new content at once", "The new content after the kubelet sync delay", "An empty file"), "subPath mounts do not receive updates."),
            ("What does base64 in a Secret provide?", "Safe encoding of bytes, with no confidentiality", ("Encryption with the cluster key", "Protection from users who can read the object", "A one-way hash"), "Anyone who can read it can decode it."),
        ),
    ),
    "kubernetes-troubleshooting-crashloopbackoff-and-pending": Entry(
        explain="""A Pod's state tells you which component to question. Work along its life: **scheduling** (Pending, the scheduler), **setup** (ContainerCreating, the kubelet, CNI and volumes), **image** (ErrImagePull, the registry), **configuration** (CreateContainerConfigError), **runtime** (CrashLoopBackOff, the application), **health** (Running but not Ready, the probes), **traffic** (Services and policy).

CrashLoopBackOff is a waiting state, not a cause. The kubelet delays each restart, starting at 10 seconds and doubling up to 5 minutes, and resets after the container runs cleanly for a while. The cause is in the previous attempt: `kubectl logs --previous` and the `Last State` block. Exit code 1 is the application reporting failure; 126 and 127 mean the command could not be executed or was not found; 137 is SIGKILL, often the OOM killer; 143 is SIGTERM; 0 means the process finished, which for a long-running service usually means the wrong command.

Pending reads differently. The `FailedScheduling` message counts how many nodes were rejected by each filter, so read the whole sentence: insufficient CPU or memory (compared with requests, not actual use), untolerated taint, node selector or affinity mismatch, or an unbound volume.

When a container exits too fast to inspect, use `kubectl debug` to add an ephemeral container or to copy the Pod with a different command. Change one thing at a time and record what you saw before fixing it.""",
        diagram="""Pending ------------> describe pod: FailedScheduling
ContainerCreating --> describe pod: FailedMount, CNI errors
ImagePullBackOff ---> describe pod: name, tag, credentials, network
CrashLoopBackOff ---> logs --previous, Last State, exit code
Running 0/1 --------> describe pod: Readiness probe failed
Running 1/1, no reply -> endpointslices, targetPort, NetworkPolicy""",
        example="""**A crash with an empty log.** A worker restarts repeatedly and `logs --previous` prints nothing, so the process never got far enough to write. The exit code narrows it down.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod worker-7c4d-lm2qz
    State:          Waiting
      Reason:       CrashLoopBackOff
    Last State:     Terminated
      Reason:       StartError
      Exit Code:    128
      Message:      exec: "/app/worker": permission denied
$ kubectl debug worker-7c4d-lm2qz -it --copy-to=worker-debug --container=worker -- sh
$ ls -l /app/worker
-rw-r--r--    1 root     root      12582912 worker
```

The file lost its execute bit in the image build. Fix the Dockerfile and ship a new tag; a change made inside the copied Pod disappears with it. Delete the debug Pod afterwards. If the image has no shell, attach a debug image instead with `kubectl debug -it POD --image=busybox:1.36 --target=worker`.""",
        commands="""kubectl get pods -A --field-selector=status.phase!=Running   # everything not Running, all namespaces
kubectl describe pod worker-7c4d-lm2qz                  # Last State, exit code and Events
kubectl logs worker-7c4d-lm2qz --previous               # output of the attempt that died
kubectl get events --sort-by=.lastTimestamp             # order of what happened in the namespace
kubectl debug -it worker-7c4d-lm2qz --image=busybox:1.36 --target=worker   # ephemeral container beside it
kubectl describe node worker-2                          # conditions, taints and Allocated resources
kubectl top pod --containers                            # current use (needs metrics-server)""",
        failures=(
            ("0/3 nodes are available: 3 Insufficient memory", "Compare the Pod request with Allocated resources in describe node", "Set a realistic request or add node capacity"),
            ("node(s) had untolerated taint", "kubectl describe node shows Taints", "Add a matching toleration only if the Pod belongs on those nodes"),
            ("ImagePullBackOff with unauthorized or denied", "describe pod events; check imagePullSecrets on the Pod or ServiceAccount", "Supply valid registry credentials in the Pod's namespace"),
            ("Exit code 137 and Reason OOMKilled", "Last State in describe pod and memory graphs over time", "Raise the memory limit or reduce what the application holds"),
        ),
        real="""An on-call engineer rarely starts from kubectl. An alert from Prometheus (crash looping, Pod not ready, deployment short of replicas) links to a runbook and a dashboard, and logs come from a central store such as Loki or Elasticsearch because the failed container may be gone. The first question is what changed: the GitOps history, a node upgrade or a rotated secret explains most incidents.

Good teams fix forward through the same pipeline and add the missing guard, such as a smoke test that runs the image before release, or a policy requiring resource requests. Ephemeral debug containers are controlled by RBAC, since they can read a running application's memory and environment.""",
        quiz=(
            ("Which command shows the output of the container attempt that already crashed?", "kubectl logs POD --previous", ("kubectl logs POD --follow", "kubectl describe pod POD", "kubectl get pod POD -o yaml"), "The current container may not have logged anything yet."),
            ("What does the scheduler compare when it reports Insufficient cpu?", "The Pod's request against unreserved capacity on each node", ("Current CPU usage against the limit", "The namespace quota against usage", "The node's load average"), "Requests are reservations, whatever actual use is."),
            ("A service container exits with code 0 again and again. What is the likely reason?", "Its command finishes instead of staying in the foreground", ("The kernel killed it for memory", "The image could not be pulled", "The node ran out of disk"), "Exit 0 is success, but a Deployment expects the process to keep running."),
        ),
    ),
}
