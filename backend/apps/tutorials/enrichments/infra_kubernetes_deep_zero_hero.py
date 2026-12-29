"""Kubernetes: beginner to expert (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "kubernetes-deep-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-cluster-architecture-and-kubectl": Entry(
        explain="""A cluster is two groups of machines. The **control plane** decides; **worker nodes** run applications.

The control plane has four main programs. **kube-apiserver** is the only door: every read and write, from people and from other components, goes through it. **etcd** is the key-value store that holds all objects and uses the Raft protocol, so a write succeeds only when a majority of members agree. **kube-scheduler** assigns Pods to nodes. **kube-controller-manager** runs the loops that keep objects consistent. In a cloud, a cloud controller manager also handles load balancers and node records.

Each node runs a **kubelet**, a **container runtime** reached through CRI (containerd or CRI-O; Docker Engine support through dockershim was removed in 1.24) and usually **kube-proxy**. A CNI plugin gives Pods their addresses. On kubeadm clusters the control plane itself runs as **static Pods**: the kubelet reads files in `/etc/kubernetes/manifests` and keeps them running without needing the API.

**kubectl** is an HTTPS client. A kubeconfig file lists clusters, users and contexts, and a context pairs one user with one cluster and namespace. A request passes authentication (certificate, token or OIDC), authorization (RBAC), admission control and validation before it is stored.

For high availability run three or five control plane nodes behind a load balancer. Three etcd members survive one failure, five survive two. A second pair of hands is no help: four members still survive only one.""",
        diagram="""            kubectl --(kubeconfig)--> load balancer :6443
                                          |
          control plane x3:  [apiserver] [scheduler] [controller-manager]
                                 |
                             [etcd x3, Raft quorum 2 of 3]
                                 ^
   worker:  kubelet --CRI--> containerd --> Pods     kube-proxy     CNI""",
        example="""**The API is down but applications still answer.** After a disk problem on a lab control plane node, `kubectl` fails. Running Pods keep serving because the kubelet and the node's network rules do not need the API for existing work. Nothing new can be scheduled or repaired, so it is still urgent. Without the API you inspect the static Pods through the runtime.

Illustrative output (not captured from a live system):

```bash
$ kubectl get nodes
The connection to the server 10.0.0.10:6443 was refused - did you specify the right host or port?
$ sudo crictl ps -a --name kube-apiserver
CONTAINER       STATE     NAME             ATTEMPT
4f1c9a0b2d77e   Exited    kube-apiserver   14
$ sudo crictl logs 4f1c9a0b2d77e 2>&1 | tail -1
"command failed" err="context deadline exceeded"
```

The API server cannot reach etcd, so look at the etcd container next, then disk space and certificate dates. Editing `/etc/kubernetes/manifests` restarts a static Pod, so keep a copy of the file outside that directory before changing it.""",
        commands="""kubectl config get-contexts              # the starred context is where commands go
kubectl get --raw='/readyz?verbose'      # API server health checks, one line each
kubectl get pods -n kube-system -o wide  # control plane and node agents, and where they run
kubectl get pods -v=6                    # shows the URL and response time behind a command
kubectl auth whoami                      # the user and groups the API server sees (recent versions)
sudo crictl ps                           # containers on a node when the API cannot help
sudo journalctl -u kubelet --since "10 min ago"   # why the kubelet is unhappy""",
        failures=(
            ("x509: certificate has expired or is not yet valid", "kubeadm certs check-expiration and the node clock", "Renew the certificates with kubeadm and restart the control plane components"),
            ("etcdserver: request timed out", "etcd member health and disk write latency", "Move etcd to faster dedicated storage and restore quorum"),
            ("kubectl changes land on the wrong cluster", "kubectl config current-context before the change", "Use separate kubeconfig files and name the context explicitly in scripts"),
            ("kubelet fails to start after swap or runtime changes", "journalctl -u kubelet for the first error line", "Restore the settings the kubelet expects and confirm the runtime socket"),
        ),
        real="""Most companies use a managed control plane (EKS, AKS, GKE), where the provider runs the API server and etcd and you own node pools, add-ons and access. Self-managed clusters are built with kubeadm or Cluster API, with Ansible preparing the operating system. Either way Terraform creates the network and load balancer, and the identity provider handles login, so nobody shares an admin certificate.

Operations watch API server error rate and latency, etcd leader changes and fsync latency, and certificate expiry. At scale the control plane suffers from controllers or scripts that list every object repeatedly, and from very large numbers of Events or custom resources filling etcd. API priority and fairness keeps one noisy client from starving the kubelets.""",
        quiz=(
            ("Which component is the only one that reads and writes etcd directly?", "kube-apiserver", ("kube-scheduler", "kubelet", "kube-controller-manager"), "Everything else goes through the API."),
            ("How many etcd member failures can a five member cluster survive?", "Two", ("One", "Three", "Four"), "Quorum is three of five."),
            ("The API server is down. What happens to Pods already running on healthy nodes?", "They keep running, but cannot be replaced elsewhere", ("They stop immediately", "They are rescheduled by the kubelet to other nodes", "They restart every minute until it returns"), "Existing work does not depend on the API being reachable."),
        ),
    ),
    _P + "02-pods-deployments-and-services": Entry(
        explain="""Underneath, a Pod is a set of Linux namespaces shared by containers. The runtime first creates a **pause** (sandbox) container that holds the network namespace; the application containers join it, which is why they share one IP address and can use localhost. Volumes declared on the Pod can be mounted into several of them.

Containers in a Pod have distinct roles. **Init containers** run one at a time and must succeed before the application starts. A **sidecar** is an init container with `restartPolicy: Always`: it starts first, keeps running and no longer blocks a Job from completing (stable since 1.33).

Ownership is recorded in `ownerReferences`: Deployment owns ReplicaSet, ReplicaSet owns Pods. Selectors decide which Pods a ReplicaSet counts, and the `pod-template-hash` label keeps two revisions apart. Deleting an owner removes its children unless you orphan them.

Choose the controller by behaviour. A Deployment is for interchangeable replicas. A **StatefulSet** gives stable names, ordered rollout and a volume per replica. A **DaemonSet** runs one Pod per matching node. A **Job** or **CronJob** runs to completion.

Requests and limits set the **QoS class**: Guaranteed (requests equal limits for CPU and memory in every container), Burstable, or BestEffort (none). Under node pressure BestEffort and Pods using more than they requested are evicted first. CPU above the limit is throttled; memory above the limit is killed.""",
        diagram="""Deployment --owns--> ReplicaSet --owns--> Pod
                                           |  sandbox (pause): one IP, shared ports
                                           |  init: wait-for-db   (runs, exits)
                                           |  sidecar: log-shipper (starts, stays)
                                           |  app: api            (main process)
Service --selector--> ready Pods (EndpointSlice)""",
        example="""**Migrations before the application.** An API must not start until its schema is current. An init container runs the migration and the app container starts only after it exits 0. With three replicas each new Pod runs it, so the migration tool must take a lock and be safe to run twice; many teams move it to a separate Job in the release pipeline for that reason.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods -l app=api
NAME          READY   STATUS     RESTARTS      AGE
api-59c-7tqz  0/2     Init:0/2   0             20s
api-59c-b8vd  0/2     Init:Error 3 (30s ago)   2m
$ kubectl logs api-59c-b8vd -c migrate
error: connection to db.shop:5432 refused
```

`Init:0/2` counts finished init containers, and `-c` selects which log to read. A READY value of 0/2 counts the sidecar as well as the app. The failing Pod is not an application crash: fix database reachability and the kubelet retries the init container itself.""",
        commands="""kubectl get pod api-59c-7tqz -o jsonpath='{.status.qosClass}'   # Guaranteed, Burstable or BestEffort
kubectl get pod api-59c-7tqz -o yaml                # ownerReferences, resolved defaults, status
kubectl logs api-59c-7tqz -c migrate                # one container of several
kubectl get rs,pods --show-labels                   # pod-template-hash ties Pods to a revision
kubectl explain pod.spec.initContainers.restartPolicy   # is native sidecar support available
kubectl get statefulset,daemonset,job -A            # the other controllers in the cluster""",
        failures=(
            ("Init:CrashLoopBackOff", "kubectl logs with -c and the init container name", "Repair the dependency or command the init container needs"),
            ("A Job never completes because a logging container keeps running", "kubectl get pod shows one container Completed and one Running", "Declare the helper as a native sidecar with restartPolicy Always"),
            ("Pod Evicted during memory pressure", "describe pod message and the QoS class", "Set memory requests that match real usage"),
            ("Latency spikes while average CPU looks low", "Container CPU throttling metrics against the limit", "Raise or remove the CPU limit and keep an accurate request"),
        ),
        real="""Application teams usually write a chart or Kustomize base once, then change only image and resource values per release. Admission policy (built-in ValidatingAdmissionPolicy, Kyverno or Gatekeeper) rejects Pods with no requests or running as root. The registry is scanned, and images are referenced by digest so that what was tested is what runs.

Prometheus collects kubelet and cAdvisor metrics for throttling and memory working set, and those graphs, not guesses, set requests. The Vertical Pod Autoscaler in recommendation mode can suggest values. At scale, over-requesting wastes money on idle nodes while under-requesting causes evictions that look random to the application owner.""",
        quiz=(
            ("What gives all containers in a Pod the same IP address?", "They join the sandbox container's network namespace", ("The Service assigns it to each of them", "The kubelet copies the address into each image", "kube-proxy translates between their addresses"), "The pause container holds the namespace."),
            ("Which Pod gets the Guaranteed QoS class?", "Every container has CPU and memory requests equal to limits", ("Every container has memory requests only", "Limits are higher than requests", "A PodDisruptionBudget covers it"), "Equality for both resources in all containers is required."),
            ("What happens when a container exceeds its CPU limit?", "It is throttled", ("It is OOMKilled", "The Pod is evicted", "The scheduler moves it"), "CPU is compressible; memory is not."),
        ),
    ),
    _P + "03-configmaps-secrets-and-storage": Entry(
        explain="""Storage in Kubernetes separates the request from the supply. A **PersistentVolumeClaim** asks for a size and access mode. A **StorageClass** names a CSI driver that creates a matching **PersistentVolume** on demand. The claim binds to that volume, and the Pod refers only to the claim, so the same manifest works on different storage.

Provisioning then follows the CSI steps: create the volume, attach it to the node, stage and mount it into the Pod. With `volumeBindingMode: WaitForFirstConsumer` creation waits until the Pod is scheduled, so a zonal disk is made in the right zone.

Access modes describe nodes, not Pods: **ReadWriteOnce** can be used by several Pods on one node, **ReadWriteMany** by many nodes (needs a shared filesystem such as NFS or CephFS), and **ReadWriteOncePod** by exactly one Pod. `reclaimPolicy` decides what happens to the data when the claim is deleted; dynamically provisioned volumes default to **Delete**.

A StatefulSet creates one claim per replica from `volumeClaimTemplates`, and by default keeps those claims when scaled down. Volumes can be expanded if the class sets `allowVolumeExpansion`, but not shrunk.

Snapshots (the VolumeSnapshot API) are crash-consistent at best. A database still needs its own backup method and a tested restore. Secrets mounted as volumes are kept in memory-backed tmpfs on the node, but in etcd they are unencrypted unless encryption at rest is configured.""",
        diagram="""Pod -> PVC data-pg-0 (10Gi, RWO) --binds--> PV pvc-3f2a...
              |                                   |
        StorageClass fast  ---- CSI driver ----> disk in zone a
              provision -> attach to node -> mount into container""",
        example="""**A database Pod that will not move.** `pg-0` is rescheduled after its node fails, and the new Pod waits in ContainerCreating. The disk is ReadWriteOnce and the control plane still believes it is attached to the dead node.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod pg-0
  Warning  FailedAttachVolume  Multi-Attach error for volume "pvc-3f2a" Volume is already exclusively attached to one node
$ kubectl get volumeattachment
NAME         ATTACHER          PV         NODE       ATTACHED
csi-9c1e     ebs.csi.aws.com   pvc-3f2a   worker-3   true
```

First establish that worker-3 is really off, using the cloud console or out-of-band management. If it is, mark it with the `node.kubernetes.io/out-of-service` taint so Kubernetes can delete its Pods and detach volumes. Forcing this while the node is alive risks two writers and a corrupted database, which is why it is never automated casually.""",
        commands="""kubectl get storageclass                      # default class, provisioner, reclaim policy, binding mode
kubectl get pvc,pv -A                         # Bound, Pending or Released
kubectl describe pvc data-pg-0                # events explain why a claim is Pending
kubectl get volumeattachment                  # which node each volume is attached to
kubectl patch pvc data-pg-0 -p '{"spec":{"resources":{"requests":{"storage":"20Gi"}}}}'   # expand
kubectl exec pg-0 -- df -h /var/lib/postgresql/data   # space the application really has""",
        failures=(
            ("PVC Pending with storageclass not found", "kubectl get storageclass and compare the name", "Recreate the claim with a class that exists"),
            ("Multi-Attach error for volume", "kubectl get volumeattachment and the old node's state", "Confirm the old node is off before releasing the volume"),
            ("Data gone after deleting a claim", "The reclaim policy on the class and volume", "Restore from backup and set Retain on volumes that matter"),
            ("Permission denied writing to a mounted volume", "id in the container against file ownership on the volume", "Set fsGroup or runAsUser so the process owns the data"),
        ),
        real="""The storage team chooses CSI drivers and publishes a few classes (fast, standard, shared) with documented performance and backup behaviour; applications pick by name. Terraform installs the driver and its cloud permissions, Velero or the storage array takes snapshots, and database operators handle replication above the volume layer.

Alerts fire on volume usage from kubelet metrics, well before full, and on claims stuck Pending. At scale the surprises are per-node attach limits that leave Pods Pending on an apparently empty node, volumes pinned to one zone while capacity exists in another, and orphaned Released volumes that are still billed.""",
        quiz=(
            ("What does ReadWriteOnce restrict?", "Mounting read-write to a single node", ("Mounting by a single Pod only", "Writing to the volume one time", "Access by a single user account"), "ReadWriteOncePod is the single Pod mode."),
            ("Why use volumeBindingMode WaitForFirstConsumer?", "The volume is created where the Pod can run", ("The claim binds faster", "It encrypts the volume", "It allows ReadWriteMany on block disks"), "Zonal disks must match the Pod's zone."),
            ("Why is a volume snapshot alone not a database backup strategy?", "It may capture an inconsistent state and needs a tested restore", ("Snapshots cannot be restored in Kubernetes", "Snapshots delete the source volume", "Databases cannot use PersistentVolumes"), "Application-consistent backups need the database's help."),
        ),
    ),
    _P + "04-ingress-tls-and-networking": Entry(
        explain="""The Kubernetes network model has three rules: every Pod has its own IP, Pods reach each other across nodes without NAT, and node agents can reach Pods on their node. A **CNI plugin** implements this, either with an overlay (VXLAN or Geneve, which wraps packets and reduces the usable MTU) or with native routing (BGP or cloud route tables).

A request from outside crosses several translations. DNS resolves to a load balancer, which sends to a node port or directly to Pod addresses. kube-proxy or an eBPF datapath picks a backend for Service addresses. The **ingress controller** terminates TLS, reads the Host header and path, and opens its own connection to a Pod taken from the Service's EndpointSlices.

TLS needs a certificate and key in a Secret of type `kubernetes.io/tls`, in the same namespace as the Ingress. **SNI** lets one address serve many certificates: the client names the host during the handshake. Decide where encryption ends: at the load balancer, at the ingress, or all the way to the Pod (re-encryption or passthrough). Passthrough hides HTTP from the proxy, so path routing is lost.

Inside the cluster, CoreDNS answers Service names. Pods get search domains and `ndots:5`, so a name with few dots is tried with several suffixes before being looked up as written. The **Gateway API** is where new routing work happens: GatewayClass, Gateway and HTTPRoute split roles that Ingress mixes into one object plus vendor annotations.""",
        diagram="""client --TLS--> LB:443 --> ingress Pod  (certificate chosen by SNI)
                             |  Host: api.example.com  path /v1
                             v
                  EndpointSlice of Service api --> Pod 10.244.3.7:8080
Pod to Pod across nodes:  veth -> node routing or overlay tunnel -> veth""",
        example="""**The browser warns about the certificate.** `api.example.com` shows the controller's built-in fake certificate. That means the controller found no usable certificate for that name. Check from the outside first, then what the Ingress references.

Illustrative output (not captured from a live system):

```bash
$ openssl s_client -connect api.example.com:443 -servername api.example.com </dev/null 2>/dev/null | openssl x509 -noout -subject
subject=O = Acme Co, CN = Kubernetes Ingress Controller Fake Certificate
$ kubectl get ingress api -o jsonpath='{.spec.tls}'
[{"hosts":["api.example.com"],"secretName":"api-tls"}]
$ kubectl get secret api-tls
Error from server (NotFound): secrets "api-tls" not found
```

The Secret is missing in this namespace. Create the certificate here (normally through cert-manager), not by copying one from another namespace by hand, or renewal will leave the copy behind.""",
        commands="""kubectl get svc,endpointslices -n shop                   # every hop needs an address
kubectl describe ingress api -n shop                     # backends, TLS hosts and controller events
kubectl get secret api-tls -o jsonpath='{.data.tls\\.crt}' | base64 -d | openssl x509 -noout -dates -ext subjectAltName
kubectl logs -n ingress-nginx deploy/ingress-nginx-controller --tail=50   # status code and chosen upstream
kubectl exec deploy/web -- cat /etc/resolv.conf          # search domains and ndots
kubectl get pods -n kube-system -l k8s-app=kube-dns      # CoreDNS is running
kubectl get gatewayclass,gateway,httproute -A            # Gateway API objects, if installed""",
        failures=(
            ("Browser shows the controller's fake or default certificate", "The secretName, its namespace and the hosts list", "Provide a TLS secret in the Ingress namespace that covers the hostname"),
            ("Small requests work but large transfers hang across nodes", "Compare interface MTUs; test with large non-fragmenting pings", "Set the CNI MTU to leave room for the overlay header"),
            ("Intermittent DNS timeouts inside Pods", "CoreDNS metrics, logs and query volume", "Scale CoreDNS or add NodeLocal DNSCache and reduce search-domain lookups"),
            ("404 from the controller for a valid service", "Host header and pathType in the rule", "Match the rule host and path type to what clients actually send"),
        ),
        real="""A network team allocates the Pod and Service ranges, which must not overlap the corporate network and are painful to change later. The platform team owns CNI, DNS and the ingress or gateway layer; certificates come from cert-manager using a public ACME issuer or an internal CA, and a WAF or CDN often sits in front.

Monitoring covers ingress status codes and latency, CoreDNS error rate and days until certificate expiry. Changes to the controller are rolled out to a canary first because one bad annotation or configuration reload can affect every hostname it serves. Snippet annotations that inject raw proxy configuration are a known security risk in multi-tenant clusters and are best disabled.""",
        quiz=(
            ("How does one ingress address serve different certificates for different hosts?", "The client sends the hostname with SNI during the handshake", ("The controller reads the HTTP path first", "DNS returns a different port per host", "Each host needs its own load balancer"), "The certificate is chosen before HTTP is visible."),
            ("Why can an overlay network cause large transfers to hang?", "Encapsulation reduces the usable MTU", ("Overlays limit connection duration", "TLS cannot cross a tunnel", "kube-proxy drops large packets"), "The extra header must fit inside the physical MTU."),
            ("What is lost with TLS passthrough to the Pod?", "Path-based routing at the proxy", ("Encryption between client and server", "The ability to use DNS names", "Load balancing across Pods"), "The proxy cannot read encrypted HTTP."),
        ),
    ),
    _P + "05-rbac-psa-and-network-policies": Entry(
        explain="""Three independent controls answer three questions: who may call the API, what a Pod may ask of the node, and which packets a Pod may exchange.

**RBAC** is additive. There are no deny rules, so the permissions of a subject are the union of every binding. A Role is namespaced; a ClusterRole is cluster wide, but binding it with a RoleBinding grants it in one namespace only. Watch for indirect power: creating Pods in a namespace lets you use its service accounts and read its Secrets, and the verbs `escalate`, `bind` and `impersonate` can raise privileges.

**Pod Security Admission** replaced PodSecurityPolicy, which was removed in 1.25. It applies the Pod Security Standards (**privileged**, **baseline**, **restricted**) to a namespace through labels, in `enforce`, `audit` or `warn` mode. It validates only and never edits a Pod.

**NetworkPolicy** selects Pods. Once any policy selects a Pod for a direction, only traffic allowed by some policy passes; unselected Pods accept everything. Policies are allow lists, combine by union, and are enforced by the CNI: on a plugin without support they are accepted and silently ignored. A connection needs the sender's egress and the receiver's ingress to permit it.

Start from default deny in each namespace, then allow the flows you can name, including DNS. Test with a real connection attempt, not by reading YAML.""",
        diagram="""request: user/SA --> authn --> RBAC allow? --> admission (PSA) --> stored
packet:  frontend --egress policy?--> ... --ingress policy?--> api:8080
         default-deny + allow frontend->api + allow all->CoreDNS :53""",
        example="""**Locking down a namespace in the right order.** Label `shop` with `warn=restricted` first and redeploy: warnings list every violation while nothing breaks. After fixing the manifests, add `enforce=restricted`. Note that enforce rejects Pods, not Deployments, so a bad Deployment is accepted and its ReplicaSet records the failure.

Illustrative output (not captured from a live system):

```bash
$ kubectl label ns shop pod-security.kubernetes.io/enforce=restricted
Warning: existing pods in namespace "shop" violate the new PodSecurity enforce level "restricted:latest"
namespace/shop labeled
$ kubectl describe rs -n shop web-6d4f
  Warning  FailedCreate  pods "web-6d4f-abc12" is forbidden: violates PodSecurity "restricted:latest": allowPrivilegeEscalation != false, runAsNonRoot != true
```

Existing Pods keep running until they are replaced, which may be during an unrelated node upgrade. Restricted needs non-root, no privilege escalation, all capabilities dropped and a seccomp profile.""",
        commands="""kubectl auth can-i --list --as=system:serviceaccount:shop:web -n shop    # effective permissions
kubectl get rolebindings,clusterrolebindings -A -o wide          # who is bound to what
kubectl label --dry-run=server --overwrite ns --all pod-security.kubernetes.io/enforce=baseline   # preview violations
kubectl get networkpolicy -n shop                                # which Pods are selected
kubectl describe networkpolicy default-deny -n shop              # what the policy actually allows
kubectl exec -n shop deploy/web -- nc -z -w 3 api 8080           # prove a flow is open or blocked""",
        failures=(
            ("Forbidden: User system:serviceaccount cannot list resource", "kubectl auth can-i with --as for that account", "Bind a Role with exactly the missing verb, resource and apiGroup"),
            ("Everything stops resolving after a default deny egress policy", "nslookup from an affected Pod", "Add an egress rule allowing UDP and TCP 53 to cluster DNS"),
            ("Policy applied but traffic still flows", "Whether the CNI plugin implements NetworkPolicy", "Use a network plugin that enforces NetworkPolicy"),
            ("Deployment created but zero Pods with violates PodSecurity", "Events on the ReplicaSet", "Change the Pod securityContext to satisfy the namespace level"),
        ),
        real="""Access is granted to identity provider groups, not individuals, and the bindings live in Git so an auditor can see who approved them. CI uses short-lived tokens from workload federation instead of stored service account keys. Namespaces are created by a pipeline that adds the Pod Security labels, a default deny policy and quotas together.

API audit logs go to the security team's SIEM, with alerts on new cluster-admin bindings and on exec into production Pods. Policy engines such as Kyverno or Gatekeeper add rules PSA cannot express, for example allowed registries. The usual failure at scale is exception creep: privileged namespaces and wildcard roles granted during an incident and never removed.""",
        quiz=(
            ("How do you deny one permission that another RoleBinding grants?", "You cannot; remove the grant, because RBAC only allows", ("Add a Role with a deny verb", "Bind an empty ClusterRole", "Add a NetworkPolicy to the API server"), "Permissions are the union of all bindings."),
            ("A namespace enforces restricted. A root Deployment is applied. What happens?", "The Deployment is stored but its Pods are rejected", ("The apply is refused", "The Pods run and are logged", "The securityContext is rewritten"), "Pod Security Admission enforces on Pods and does not mutate."),
            ("A Pod is selected by no NetworkPolicy. What traffic may reach it?", "All traffic", ("None", "Only traffic from its namespace", "Only DNS"), "Isolation begins when a policy selects the Pod."),
        ),
    ),
    _P + "06-helm-operators-and-crds": Entry(
        explain="""A **CustomResourceDefinition** adds a new object type to the API. After it is created, `kubectl get backups` works, objects are validated against an OpenAPI schema, stored in etcd and protected by RBAC. A CRD alone stores data; it does nothing.

An **operator** is a controller that gives that data meaning. It watches its custom resources, compares them with reality and acts: create a StatefulSet, take a backup, promote a replica. It reports progress in `status`. Reconciliation must be idempotent, because it runs repeatedly and after crashes. A **finalizer** makes deletion wait until the operator has cleaned up external things; if the operator is gone, the object stays in Terminating.

**Helm** solves a different problem: packaging. A chart is a set of templates plus default values; installing renders them into a **release** with numbered revisions, stored by default as Secrets in the release namespace. Helm acts when you run it and then stops; it does not watch for drift. Files in a chart's `crds/` directory are installed once and are not upgraded or deleted by Helm, so CRD upgrades need their own step.

Use a chart to install software, and an operator when running it requires ongoing decisions. An operator is privileged code, often with cluster-wide rights, so review its RBAC, maturity and upgrade notes. Deleting a CRD deletes every object of that type.""",
        diagram="""helm install  -> render templates + values -> API objects (release revision 1)

you create  Database cr
      |
      v   watch
  operator -> StatefulSet, Service, backup CronJob, Secret
      ^                  |
      +---- observe -----+   then write .status (Ready, last backup)""",
        example="""**A namespace stuck in Terminating.** A team removed a database operator, then deleted its namespace. The custom resources still carry a finalizer that nobody will process.

Illustrative output (not captured from a live system):

```bash
$ kubectl get namespace data -o jsonpath='{.status.conditions[?(@.type=="NamespaceFinalizersRemaining")].message}'
Some content in the namespace has finalizers remaining: db.example.com/cleanup in 1 resource instances
$ kubectl get databases.db.example.com -n data
NAME     PHASE   AGE
orders   Ready   90d
```

The right repair is to reinstall the operator and let it finish the cleanup, which might delete a cloud disk or take a last backup. Removing the finalizer by patch ends the wait but leaves whatever it was protecting, so do it only after listing those external resources and accepting that you will remove them by hand. Uninstall order is: custom resources, then operator, then CRDs.""",
        commands="""helm list -A                              # releases, chart versions and status
helm template web ./chart -f values-prod.yaml   # render locally and read before applying
helm upgrade --install web ./chart -n shop -f values-prod.yaml --wait   # fails if Pods never become ready
helm history web -n shop                  # revisions you can roll back to
kubectl get crds                          # custom types installed in the cluster
kubectl explain database.spec             # schema published by a CRD
kubectl get database orders -o yaml       # status conditions written by the operator""",
        failures=(
            ("no matches for kind in version when applying a custom resource", "kubectl get crds for the group and version", "Install the CRD and wait for it to be established before applying resources"),
            ("Custom resource stuck in Terminating", "metadata.finalizers and whether the operator is running", "Restore the operator so it can complete its cleanup"),
            ("New chart version uses fields the CRD rejects", "Compare the installed CRD with the one in the chart", "Upgrade the CRDs as a separate step from the release notes"),
            ("Operator creates nothing for a valid resource", "Operator logs for RBAC Forbidden or watch namespace settings", "Give the operator permission and have it watch that namespace"),
        ),
        real="""Platform teams install cert-manager, the Prometheus Operator, External Secrets and database operators, then offer their custom resources to application teams as a self-service interface. Versions are pinned and upgraded from Git by Argo CD or Flux, with CRDs applied first. Charts are mirrored into an internal OCI registry so a public outage or changed chart cannot affect a release.

Operators are monitored like any service: reconcile errors, queue depth and resource conditions. The serious risks are an operator upgrade that rolls every database at once, two tools managing the same object and overwriting each other, and a removed CRD taking all its data objects with it.""",
        quiz=(
            ("What happens when you create a CRD with no controller?", "Objects can be stored, but nothing acts on them", ("Kubernetes generates a controller", "Objects are rejected until one exists", "Helm manages them automatically"), "The schema and storage are separate from behaviour."),
            ("What is a finalizer for?", "Holding deletion until cleanup is done", ("Restarting a failed operator", "Making an object read-only", "Recording the final release revision"), "The object remains until the finalizer is removed."),
            ("Does helm upgrade update CRDs in a chart's crds directory?", "No, they must be upgraded separately", ("Yes, always", "Only with --wait", "Only for the first upgrade"), "Helm installs them if absent and then leaves them alone."),
        ),
    ),
    _P + "07-cluster-upgrades-and-ha": Entry(
        explain="""Kubernetes releases about three minor versions a year and supports each for a limited time, so upgrading is routine work. The order is fixed: etcd and control plane first, then nodes, then add-ons checked for compatibility. Move the control plane one minor version at a time. A kubelet may be older than the API server (up to three minor versions since 1.28) but never newer.

Before anything, read the release notes for **removed APIs**. Manifests using a removed group or version stop applying, even though the stored objects still exist. Take an etcd snapshot, check that add-ons (CNI, CSI, ingress, operators) support the target, and try the upgrade on a non-production cluster.

With kubeadm: upgrade the `kubeadm` package on the first control plane node, run `kubeadm upgrade plan` and `kubeadm upgrade apply`; on the other control plane nodes and workers run `kubeadm upgrade node`; then drain, upgrade kubelet and kubectl, restart and uncordon. The package repository at pkgs.k8s.io is per minor version, so change it first.

High availability makes this possible without downtime: three control plane nodes behind a load balancer, replicas spread across nodes, PodDisruptionBudgets, and spare capacity to hold drained Pods. Managed services upgrade the control plane for you, but node pools, add-ons and API removals remain yours. Control plane downgrades are not supported, so the rollback plan is the backup or a second cluster.""",
        diagram="""snapshot etcd -> check removed APIs -> upgrade cp1 (apply) -> cp2, cp3 (node)
      -> for each worker:  drain -> upgrade kubeadm/kubelet -> restart -> uncordon
      -> upgrade add-ons -> verify workloads and SLOs""",
        example="""**One worker, done carefully.** Eight workers run at about 60 percent of requested capacity, so one can be empty but two cannot. Do them one at a time and check health between nodes.

Illustrative output (not captured from a live system):

```bash
$ kubectl drain worker-1 --ignore-daemonsets --delete-emptydir-data
node/worker-1 cordoned
evicting pod shop/api-7f9c-2xk
error when evicting pods/"redis-0" -n "shop": Cannot evict pod as it would violate the pod's disruption budget.
pod/redis-0 evicted
node/worker-1 drained
$ kubectl get nodes
NAME       STATUS                     ROLES    VERSION
worker-1   Ready,SchedulingDisabled   <none>   v1.34.2
worker-2   Ready                      <none>   v1.33.6
```

The budget error is retried and clears once a replacement is ready. If it never clears, find out why the other replicas are unhealthy instead of deleting the budget. Then `kubectl uncordon worker-1`.""",
        commands="""kubectl get nodes                        # current kubelet versions; spot the laggards
kubeadm upgrade plan                     # available targets and component changes
kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis   # deprecated APIs still being called
kubectl get pdb -A                       # ALLOWED DISRUPTIONS of 0 will block a drain
sudo kubeadm upgrade apply v1.34.2       # first control plane node only
sudo kubeadm upgrade node                # other control plane nodes and workers
sudo systemctl daemon-reload && sudo systemctl restart kubelet   # after the package upgrade""",
        failures=(
            ("no matches for kind after the upgrade", "The API version in the manifest against the release's removal list", "Update manifests to the served API version before upgrading"),
            ("Drain waits forever on a disruption budget", "kubectl get pdb and health of the other replicas", "Restore healthy replicas or add one so an eviction is allowed"),
            ("Node NotReady after the kubelet upgrade", "journalctl -u kubelet for removed flags or settings", "Fix the kubelet configuration and restart the service"),
            ("Admission webhook timeouts block all new Pods", "Events naming the webhook and its Pods", "Restore the webhook service or narrow its scope so it cannot block the system"),
        ),
        real="""Upgrades follow change management: a calendar, a staging cluster that mirrors production, a written rollback position and a named owner. Terraform or Cluster API replaces node images instead of patching in place, which gives identical nodes and an easy return to the old image. Ansible handles the package steps on self-managed hardware.

Monitoring during the window watches API errors, unschedulable Pods and application error rates, and the upgrade pauses on any of them. Teams that skip releases end up forced to upgrade several versions in sequence under deadline, often discovering unmaintained add-ons on the way.""",
        quiz=(
            ("Which version relationship is allowed?", "A kubelet older than the API server within the skew limit", ("A kubelet newer than the API server", "Control plane jumping two minor versions at once", "Workers upgraded before the control plane"), "The API server must be the newest component."),
            ("Why check for removed APIs before upgrading?", "Old manifests and clients will stop working afterwards", ("etcd deletes objects using them", "Nodes will refuse to join", "kubectl will not start"), "Removed versions are no longer served."),
            ("What does drain do before evicting Pods?", "Cordons the node so nothing new is scheduled there", ("Deletes the node object", "Stops the kubelet", "Takes an etcd snapshot"), "Otherwise evicted Pods could land back on it."),
        ),
    ),
    _P + "08-multi-cluster-and-gitops": Entry(
        explain="""Companies run several clusters to limit the blast radius, to separate environments, to meet data residency rules, to sit close to users, or because one upgrade or bad controller should not take everything down. The price is repetition: every add-on, policy and access rule now exists many times and drifts.

**GitOps** removes the repetition and the drift. Git holds the desired state; a controller in or near each cluster pulls it, compares it with the live objects and applies the difference. Nobody needs production credentials to deploy, the change history is the Git history, and a new cluster is brought up by pointing it at the repository.

Structure matters more than tool choice. A common layout is a base per application plus an overlay per environment or cluster (Kustomize or Helm values), with platform add-ons in a separate tree. **Argo CD** can generate one Application per cluster from an ApplicationSet. **Flux** runs inside each cluster with GitRepository and Kustomization objects. A central (hub) controller is easy to view but holds credentials for every cluster; per-cluster pull keeps credentials local.

GitOps does not connect clusters. Cross-cluster traffic and failover need global DNS or load balancing, or a multi-cluster mesh, and stateful data needs its own replication. Promote a change by moving the same artifact through environments, not by rebuilding it.""",
        diagram="""CI: build image -> push registry -> pull request bumps digest in config repo
                                             |
                    +------------------------+------------------------+
                    v pull                   v pull                   v pull
             cluster dev              cluster staging          cluster prod-eu
             (controller)             (controller)             (controller)""",
        example="""**A hotfix applied by hand disappears.** During an incident someone raises replicas in production with kubectl. Minutes later it is back to three: the controller is doing its job. The permanent change belongs in the prod overlay.

Illustrative output (not captured from a live system):

```bash
$ argocd app get shop-prod
Sync Status:    OutOfSync from main (9c1e7ab)
Health Status:  Healthy
$ argocd app diff shop-prod
===== apps/Deployment shop/api ======
<   replicas: 8
---
>   replicas: 3
```

The diff shows live on one side and Git on the other. Commit `replicas: 8`, merge with an expedited review, and sync. If an autoscaler owns the replica count, remove `replicas` from Git altogether or the two will fight. Agree an emergency procedure in advance, such as pausing automated sync for one application, with a ticket to turn it back on.""",
        commands="""kubectl config get-contexts                       # one context per cluster
kubectl --context prod-eu get deploy -n shop     # name the cluster in the command itself
argocd app list                                   # sync and health across applications
argocd app diff shop-prod                         # what differs between Git and the cluster
kustomize build overlays/prod | kubectl diff -f - # preview an overlay against a cluster
flux get kustomizations -A                        # Flux equivalent: ready state and revision applied""",
        failures=(
            ("Application stays OutOfSync immediately after syncing", "The diff for fields set by a controller or webhook", "Stop declaring fields another controller owns, or ignore those differences"),
            ("A merged change never reaches a cluster", "Which branch and path the application tracks, and its last fetched revision", "Point the application at the correct path and fix repository access"),
            ("Removed manifests keep running in the cluster", "Whether pruning is enabled for that application", "Enable pruning after reviewing what it would delete"),
            ("One bad commit breaks every cluster at once", "The history of the shared base directory", "Promote changes environment by environment instead of editing a shared base directly"),
        ),
        real="""Terraform creates each cluster and installs the GitOps controller; everything after that arrives from Git, including policies, monitoring agents and RBAC. Branch protection and code owners are now the production access control, so they are reviewed with the same care as IAM. Secrets are referenced from a secret manager and never committed.

Metrics from all clusters go to a central Prometheus-compatible store (Thanos, Mimir or a managed service) with a cluster label, so one dashboard compares regions. At scale the problems are very large repositories that slow reconciliation, forgotten clusters that stop syncing without an alert, and environment overlays that diverge until staging proves nothing.""",
        quiz=(
            ("Who applies changes in a GitOps model?", "A controller that pulls from Git and reconciles the cluster", ("Each developer with kubectl", "The container registry", "The scheduler"), "Deployment credentials stay with the controller."),
            ("What does self-heal do to a manual edit?", "Reverts the live object to what Git declares", ("Commits the edit to Git", "Deletes the object", "Locks the namespace"), "Git remains the source of truth."),
            ("What does GitOps not provide between clusters?", "Traffic failover and data replication", ("Consistent configuration", "A change history", "Repeatable cluster setup"), "Those need DNS, load balancing or storage replication."),
        ),
    ),
    _P + "09-gpu-scheduling-and-ai-workloads": Entry(
        explain="""Kubernetes knows nothing about GPUs by itself. A **device plugin** on each GPU node reports devices to the kubelet, which advertises an extended resource such as `nvidia.com/gpu`. A Pod asks for it under `limits`; the scheduler treats it as a whole-number counter. On NVIDIA systems the **GPU Operator** installs the driver, container toolkit, device plugin, feature discovery and DCGM exporter.

A whole GPU per Pod wastes capacity for small jobs. **MIG** (on supported data centre GPUs) partitions a card into isolated instances with their own memory. **Time-slicing** lets several Pods share a card with no memory isolation, so one can exhaust memory for the others. **Dynamic Resource Allocation** (stable since 1.34) is the newer, more expressive way to describe and claim devices.

AI work adds scheduling problems. Distributed training needs all its workers at once; placing half of them holds GPUs and makes no progress. Queueing and gang scheduling tools such as **Kueue** or Volcano admit a job only when all of it fits, and share capacity between teams with quotas. Topology matters too: GPUs joined by NVLink or on the same high speed network train much faster.

Keep GPU nodes for GPU work with taints and tolerations, cache large images and model weights near the nodes, and checkpoint long jobs so a failed node costs minutes, not days.""",
        diagram="""GPU node:  driver -> container toolkit -> device plugin -> kubelet
                                                   advertises nvidia.com/gpu: 8
job -> queue (quota, all-or-nothing) -> scheduler -> node with free GPUs + toleration
DCGM exporter -> Prometheus -> utilisation and error alerts""",
        example="""**A deadlock that is not a crash.** Two training jobs each need 8 GPUs; the cluster has 12 free. Without gang scheduling each gets some workers, both wait for the rest, and 12 GPUs sit allocated doing nothing.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods -l team=research
NAME          READY   STATUS    AGE
train-a-0     1/1     Running   40m
train-a-1     0/1     Pending   40m
train-b-0     1/1     Running   40m
train-b-1     0/1     Pending   40m
$ kubectl describe pod train-a-1
  Warning  FailedScheduling  0/6 nodes are available: 6 Insufficient nvidia.com/gpu.
```

Delete one job so the other can finish, then put both behind a queue that admits whole jobs: one runs and the other waits without holding any GPU. Watching allocation alone would show 100 percent; DCGM utilisation shows the truth.""",
        commands="""kubectl get nodes -L nvidia.com/gpu.product        # GPU model label from feature discovery
kubectl describe node gpu-01                       # Capacity, Allocatable and Allocated nvidia.com/gpu
kubectl get pods -n gpu-operator                   # driver, toolkit and device plugin Pods healthy
kubectl logs -n gpu-operator ds/nvidia-device-plugin-daemonset   # why devices are not advertised
kubectl exec train-a-0 -- nvidia-smi -L            # which devices the container received
kubectl get pods -A --field-selector=status.phase=Pending   # who is waiting for capacity""",
        failures=(
            ("Insufficient nvidia.com/gpu although the nodes physically have free GPUs", "Allocatable on the node and device plugin logs", "Repair the driver or device plugin so the node advertises its GPUs"),
            ("Non-GPU Pods fill the GPU nodes", "kubectl describe node lists ordinary workloads", "Taint GPU nodes and tolerate the taint only in GPU workloads"),
            ("Distributed job hangs with some workers Pending", "Pod list for the job and free GPU count", "Admit jobs through a gang-aware queue such as Kueue or Volcano"),
            ("CUDA out of memory on a time-sliced GPU", "nvidia-smi on the node to see all processes", "Use MIG or a dedicated GPU where memory isolation is required"),
        ),
        real="""GPU hours are expensive, so the platform team is judged on utilisation. Terraform builds separate node pools per GPU type, the GPU Operator is version-pinned and upgraded one pool at a time, and Kueue gives each team a guaranteed share with borrowing. Training data and checkpoints live on object storage or a parallel filesystem, and images are built in CI on CUDA bases the fleet's driver supports.

Prometheus collects DCGM metrics; alerts cover Xid errors, uncorrectable ECC and GPUs allocated but idle for hours. Common waste is notebooks holding a GPU overnight, solved with idle culling, and jobs that lose everything on a node failure because nobody checkpointed.""",
        quiz=(
            ("Which component makes a node advertise nvidia.com/gpu?", "The device plugin", ("The scheduler", "kube-proxy", "The CSI driver"), "It reports devices to the kubelet."),
            ("What is the main risk of GPU time-slicing?", "No memory isolation between Pods", ("Pods cannot start on the same node", "The driver must be removed", "Only one namespace may use it"), "One workload can exhaust memory for all."),
            ("Why do distributed training jobs need gang scheduling?", "Partially placed jobs hold resources without progressing", ("The scheduler cannot count GPUs", "Workers must share one Pod", "Checkpoints require it"), "All workers must run together."),
        ),
    ),
    _P + "10-production-troubleshooting-and-dr": Entry(
        explain="""Production troubleshooting starts by sizing the problem: one Pod, one workload, one node, one zone or the whole cluster. That choice decides where to look. Then ask what changed, and restore service before explaining it. A rollback, a traffic shift or removing a bad node is often available long before the root cause.

Work down the layers with evidence: application errors and latency, Pod state and events, node conditions, then control plane health. Collect logs, events and object YAML early, because restarts and event expiry destroy them.

**Disaster recovery** is a different activity, defined by two numbers: **RPO**, how much data you may lose, and **RTO**, how long you may be down. A cluster has three things to recover. Cluster objects can come from Git or an etcd snapshot. Volume data needs snapshots or application backups. External dependencies (registry, secret store, DNS, identity) must exist where you recover to.

An **etcd snapshot** restores the whole cluster state to one moment and is restored with `etcdutl snapshot restore` into new data directories on every member. **Velero** backs up selected objects and volumes and can restore them into another cluster. Keep copies outside the cluster and its cloud account, encrypted, because they contain every Secret.

A backup that has never been restored is a hypothesis. Schedule restore tests and time them against the RTO.""",
        diagram="""incident:  scope -> what changed? -> mitigate (rollback/drain/failover) -> root cause
recovery:  Git (manifests)  + etcd snapshot / Velero (objects) + DB backups (data)
                    \\_______________ rebuild cluster, restore, verify ______________/""",
        example="""**A namespace deleted by mistake.** Restoring etcd would rewind every team, so restore only the namespace from the latest Velero backup, taken at 02:00. With deletion at 11:00, up to nine hours of object changes are missing from the backup; reapply from Git and recover database data from its own point-in-time backup.

Illustrative output (not captured from a live system):

```bash
$ velero backup get
NAME                   STATUS      ERRORS   WARNINGS   CREATED
nightly-202612290200   Completed   0        0          2026-12-29 02:00
$ velero restore create --from-backup nightly-202612290200 --include-namespaces shop
Restore request "nightly-202612290200-20261229111500" submitted successfully.
$ kubectl get pods,pvc -n shop
```

Then check claims are Bound, Pods are Ready and the application answers a real request. If nine hours of loss is unacceptable, the lesson is a shorter backup interval, not a faster restore.""",
        commands="""kubectl get events -A --sort-by=.lastTimestamp        # capture early, events expire
kubectl get nodes; kubectl get pods -A -o wide       # size the problem
kubectl cluster-info dump --output-directory=./dump   # logs and objects for later analysis
velero backup create pre-change --include-namespaces shop   # targeted backup before risky work
velero backup describe pre-change --details           # what was and was not captured
etcdutl snapshot status snapshot.db -w table          # is the snapshot readable
velero schedule get                                   # are backups actually scheduled""",
        failures=(
            ("Velero backup shows PartiallyFailed", "velero backup describe and logs for the failed items", "Fix the failing volume snapshot or permission and run a new backup"),
            ("Restored Pods stay Pending on volumes", "Whether volume data or snapshots exist in the recovery location", "Include volume data in backups that can be restored in the target region"),
            ("etcd reports mvcc database space exceeded", "etcd endpoint status for database size and alarms", "Compact, defragment and disarm the alarm, then find what is filling etcd"),
            ("Restore works but applications cannot start", "Image pull and secret errors in the new cluster", "Replicate the registry, secret store and DNS dependencies to the recovery site"),
        ),
        real="""Incidents run with named roles: one person commands, one investigates, one communicates. Every action is written in the channel so the post-incident review has a timeline. The review asks which guard was missing, such as deletion protection on namespaces, narrower RBAC or a canary step, and tracks the fix like any other work.

For recovery, companies keep Terraform and GitOps able to build an empty cluster in another region, ship backups to a separate account with object lock, and rehearse at least a few times a year. The rehearsal usually finds the real gaps: a hard-coded region, a certificate only one person can issue, or a registry that lived in the failed site.""",
        quiz=(
            ("What does RPO define?", "The amount of data loss that is acceptable", ("The time allowed to restore service", "The number of replicas needed", "The retention period of logs"), "RTO is the time to recover."),
            ("Why not restore an etcd snapshot to recover one deleted namespace?", "It rewinds the whole cluster to that moment", ("etcd snapshots omit namespaces", "It deletes persistent volumes first", "It only works on managed clusters"), "Selective restore needs a tool such as Velero or Git."),
            ("What should you do first in a production incident after sizing it?", "Mitigate to restore service", ("Write the root cause analysis", "Upgrade the cluster", "Delete all failing Pods"), "Restore first, keeping evidence for later."),
        ),
    ),
}
