@@ openshift-platform-zero-hero-m01-openshift-architecture
summary: Learn which parts OpenShift adds to Kubernetes, how operators run the cluster itself, and where to look when it degrades.
minutes: 35
== overview
OpenShift Container Platform is Red Hat's Kubernetes distribution. On top of the Kubernetes API it ships an opinionated operating system (Red Hat Enterprise Linux CoreOS), the CRI-O runtime, ingress, an image registry, monitoring, authentication, stricter security defaults and a web console, all upgraded together.

The problem it solves is integration. With plain Kubernetes a platform team chooses, wires and upgrades each of these itself and owns the combinations. OpenShift delivers one tested set, and the cluster manages its own components with operators.

The cost is less freedom: nodes are configured through the cluster, not by SSH and package installs, and some images that run elsewhere are rejected by default. It also carries subscription cost and a larger minimum footprint. For a small experiment or a team already happy with a cloud provider's managed Kubernetes, it may be more platform than needed.
== how
Control plane nodes run etcd, the Kubernetes API server, scheduler and controllers, plus OpenShift's own API servers and OAuth. Workers run kubelet, CRI-O and your pods.

The Cluster Version Operator (CVO) holds the desired release: a payload image listing every component. It applies cluster operators, each responsible for one area such as networking, ingress or the registry. Each publishes `Available`, `Progressing` and `Degraded` conditions.

Nodes are managed by the Machine Config Operator. It renders `MachineConfig` objects into one configuration per `MachineConfigPool` and rolls it out node by node, draining and rebooting where required.

| Area | Object to read |
|---|---|
| cluster release | clusterversion |
| platform components | clusteroperators (co) |
| node configuration | machineconfigpools (mcp) |
| machines on cloud | machines, machinesets |

> [!GOTCHA] Editing a resource that a cluster operator owns (a router Deployment, a monitoring StatefulSet) appears to work and is reverted shortly after. Change the operator's configuration object instead.
== diagram layers | What an OpenShift cluster is made of
Console and oc :: how people and pipelines talk to it
Platform operators :: ingress, registry, monitoring, networking, auth
Kubernetes API and etcd :: the declared state of everything
CRI-O and kubelet :: run pods on each node
RHCOS :: the operating system, updated by the cluster
== walkthrough
These three commands are the health check to run first on any cluster, followed by a way to inspect a node without SSH.
== example Release and operator health
```bash
$ oc get clusterversion
NAME      VERSION   AVAILABLE   PROGRESSING   SINCE   STATUS
version   4.21.3    True        False         12d     Cluster version is 4.21.3
$ oc get co | head -4
NAME             VERSION   AVAILABLE   PROGRESSING   DEGRADED   SINCE   MESSAGE
authentication   4.21.3    True        False         False      12d
console          4.21.3    True        False         False      12d
dns              4.21.3    True        False         False      40d
```
== example Nodes and their configuration pools
```bash
$ oc get nodes
NAME       STATUS   ROLES                  AGE   VERSION
master-0   Ready    control-plane,master   40d   v1.34.2
worker-0   Ready    worker                 40d   v1.34.2
...
$ oc get mcp
NAME     CONFIG               UPDATED   UPDATING   DEGRADED   MACHINECOUNT   ...
master   rendered-master-1a…  True      False      False      3              ...
worker   rendered-worker-9c…  True      False      False      2              ...
```
== example Look at a node through the API
```bash
$ oc debug node/worker-0
Starting pod/worker-0-debug ...
To use host binaries, run `chroot /host`
sh-5.1# chroot /host
sh-5.1# systemctl is-active kubelet crio
active
active
```
== fail A cluster operator shows DEGRADED True
cause: The operator cannot reach its desired state; the condition message names the object or node that blocks it.
fix: Read the message, then look at the pods in that operator's namespaces. Fix the underlying problem and let the operator reconcile.
check: oc get co ingress -o jsonpath='{.status.conditions[?(@.type=="Degraded")].message}'
```output
The "default" ingress controller reports Degraded=True: ... 1/2 of replicas are available ...
```
== fail MachineConfigPool stuck with DEGRADED True
cause: A node could not apply the rendered configuration, for example because a file it manages was changed by hand on that node.
fix: Read the pool and the machine-config-daemon log for that node, then restore the expected content so the daemon can continue.
check: oc get mcp worker -o jsonpath='{.status.conditions[?(@.type=="NodeDegraded")].message}'
```output
Node worker-1 is reporting: "unexpected on-disk state validating against rendered-worker-9c...: content mismatch for file \"/etc/chrony.conf\""
```
== fail oc commands fail with x509: certificate signed by unknown authority
cause: The client does not trust the certificate of the API endpoint in the kubeconfig, often after certificates or the load balancer changed.
fix: Log in again with the correct CA (`--certificate-authority`) rather than skipping verification.
check: oc whoami --show-server
```output
https://api.lab.example.com:6443
```
== practice
On a lab cluster (OpenShift Local works), list every cluster operator, pick `ingress`, and find its operand pods, its configuration object and its conditions. Delete one router pod and watch what restores it. Then try scaling the router Deployment to a different number directly and record what happens. Success is explaining both behaviours in terms of which controller owns what.
== real
Administrators watch cluster operators and machine config pools more than individual pods, and treat any `Degraded` condition as blocking the next upgrade. Node changes go through MachineConfigs kept in Git, applied first to a small custom pool. The common surprise at scale is that a MachineConfig change reboots nodes one after another, so it is scheduled like maintenance and applications need disruption budgets and spare capacity.
== takeaways
- OpenShift is Kubernetes plus a managed OS, runtime and platform services upgraded together.
- The CVO drives cluster operators; operators revert manual edits to what they own.
- Node configuration goes through MachineConfigs and pools.
- clusterversion, co and mcp are the first three things to read.

> [!TIP] `oc adm must-gather` collects the cluster's state into a local directory. Run it while the problem is happening, before restarting anything.
== quiz
? You edit the router Deployment's replica count and it reverts. Why?
+ The ingress operator owns it and reconciles from the IngressController
- The etcd quorum rejects changes made to objects in system namespaces
- The MachineConfig Operator rebooted the node and restored its files
- Deployments in OpenShift are immutable once a cluster is installed
= Change spec.replicas on the IngressController instead.
? Which component decides which versions of platform components run?
+ The Cluster Version Operator
- The Machine Config Daemon
- The Operator Lifecycle Manager
- The image registry operator
= It applies the release payload; OLM handles add-on operators.
? How is a kernel argument added to all worker nodes?
+ With a MachineConfig targeting the worker pool
- By SSH to each node and editing the boot loader
- With a DaemonSet that runs a package manager
- Through the settings of the default project
= Node configuration is declarative and rolled out by pool.
? A node's chrony file was edited by hand and its pool is Degraded. What is happening?
+ The daemon found on-disk content differing from the rendered config
- The API server rejected the node because its certificate changed
- The scheduler cordoned the node for using an unsupported service
- CRI-O refused to start pods until time synchronisation is disabled
= Drift from the rendered configuration is reported and blocks the pool.
? What should you read first when a cluster misbehaves?
+ clusterversion, cluster operators and machine config pools
- The logs of every application pod in every namespace
- The hardware console of each control plane machine
- The list of installed add-on operators and their channels
= These summarise platform health and point to the failing area.

@@ openshift-platform-zero-hero-m02-projects-routes-and-s2i
summary: Create a project, build an application from source with S2I, and expose it through a route with TLS.
minutes: 35
== overview
Three OpenShift conveniences take a developer from a Git repository to a public URL. A project is a namespace with metadata and default permissions, which users can request themselves. Source-to-Image (S2I) builds a container image from source code without a Containerfile. A route publishes a service under a host name through the built-in router.

They remove work that otherwise has to be assembled: registry credentials, a build system and an ingress controller. The route API predates Kubernetes Ingress and remains the native way in; Ingress objects are also accepted and converted into routes.

S2I suits teams that want a standard build with little to maintain. It is the wrong tool when a build needs unusual system packages or a multi-stage layout, where a Containerfile build or an external pipeline gives more control. Routes are for HTTP and TLS traffic with SNI, not arbitrary TCP protocols.
== how
`oc new-project` creates the namespace and binds you as its admin. `oc new-app builder~repository` creates a BuildConfig, an ImageStream, a Deployment and a Service.

A build pod clones the source, runs the builder image's `assemble` script and commits the result; the builder's `run` script becomes the start command. The image is pushed to the internal registry under an ImageStreamTag. Triggers then update the Deployment when that tag changes.

The router is HAProxy, managed by the ingress operator. It reads Route objects and sends traffic directly to pod endpoints of the named service.

| Route TLS type | TLS ends at | Pod receives |
|---|---|---|
| edge | router | HTTP |
| passthrough | pod | the original TLS |
| reencrypt | router, then new TLS to pod | HTTPS |

> [!GOTCHA] A passthrough route cannot use path-based routing or modify HTTP headers, because the router never decrypts the traffic.
== diagram flow | From repository to URL
Git repository :: source code only
Build pod :: the S2I builder assembles an image
ImageStream :: records the new image in the internal registry
Deployment :: rolls out pods with that image
Service and Route :: expose the pods on a host name
== walkthrough
Deploy a sample Python application from source, publish it with an edge route, and trigger a rebuild.
== example Create a project and build from source
```bash
$ oc new-project web-demo
Now using project "web-demo" on server "https://api.lab.example.com:6443".
...
$ oc new-app python:3.12-ubi9~https://github.com/sclorg/django-ex --name=web
...
    buildconfig.build.openshift.io "web" created
    deployment.apps "web" created
    service "web" created
$ oc logs -f bc/web
Cloning "https://github.com/sclorg/django-ex" ...
...
Push successful
```
== example Publish with TLS at the router
```bash
$ oc create route edge web --service=web
route.route.openshift.io/web created
$ oc get route web
NAME   HOST/PORT                             PATH   SERVICES   PORT       TERMINATION   WILDCARD
web    web-web-demo.apps.lab.example.com            web        8080-tcp   edge          None
$ curl -sk -o /dev/null -w '%{http_code}\n' https://web-web-demo.apps.lab.example.com
200
```
== example Rebuild and follow the rollout
```bash
$ oc start-build web
build.build.openshift.io/web-2 started
$ oc get builds
NAME    TYPE     FROM          STATUS     STARTED          DURATION
web-1   Source   Git@3f2a9c1   Complete   20 minutes ago   1m52s
web-2   Source   Git@3f2a9c1   Running    10 seconds ago
$ oc rollout status deployment/web
deployment "web" successfully rolled out
```
== fail Route shows "Application is not available"
cause: The router has no ready endpoints for the service: pods are not Ready, the service selector matches nothing, or the route names the wrong port.
fix: Check the endpoints, then the readiness probe and the service's targetPort.
check: oc get endpoints web
```output
NAME   ENDPOINTS   AGE
web    <none>      5m
```
== fail Build fails while cloning the repository
cause: The repository is private and the BuildConfig has no source secret, or the cluster needs a proxy to reach it.
fix: Create a secret with the deploy key or token and attach it with `oc set build-secret --source bc/web NAME`, or configure the cluster proxy.
check: oc logs bc/web | grep -i -m2 'fatal'
```output
fatal: could not read Username for 'https://git.example.com': No such device or address
```
== fail Deployment does not change after a successful build
cause: The image trigger is missing or paused, so the Deployment keeps the old image reference.
fix: Restore the trigger with `oc set triggers deployment/web --from-image=web:latest -c web`.
check: oc set triggers deployment/web
```output
NAME             TYPE    VALUE    AUTO
deployments/web  config           true
```
== practice
Deploy the sample app, then change the route to redirect plain HTTP with `--insecure-policy=Redirect` and verify the 302 with curl. Add a webhook secret view with `oc describe bc/web` and start a build from a specific commit with `oc start-build web --commit=`. Success is two completed builds and a route that never serves cleartext content.
== real
Many teams use S2I for internal services and move to pipelines (OpenShift Pipelines, based on Tekton) once tests and promotion are required. Project creation is usually customised with a template that adds quotas and network policies, so self-service does not mean unlimited. Production routes get a custom host name and certificate, managed by an operator such as cert-manager instead of being pasted into the Route.
== takeaways
- A project is a namespace with self-service and RBAC around it.
- S2I turns source into an image using a builder's assemble and run scripts.
- Edge, passthrough and re-encrypt differ in where TLS ends.
- "Application is not available" means the router found no ready endpoints.

> [!TIP] `oc status --suggest` in a project summarises builds, deployments and routes and points out missing probes.
== quiz
? A route answers "Application is not available". What should you inspect first?
+ Whether the service has ready endpoints
- Whether the image stream has a latest tag
- Whether the project has a display name
- Whether the build used the newest commit
= The router sends traffic to endpoints; with none it serves that page.
? Which route type leaves TLS termination to the application pod?
+ passthrough
- edge
- reencrypt
- insecure
= Passthrough forwards the encrypted stream chosen by SNI.
? What does S2I need in the repository to build an image?
+ Application source the builder recognises
- A Containerfile with a final stage
- A Helm chart describing the deployment
- A compiled image pushed beforehand
= The builder's assemble script turns source into the image.
? A build succeeded but pods still run the old image. What is the likely cause?
+ The Deployment has no active image trigger
- The route caches the previous pod addresses
- The registry deletes new tags after builds
- The service selects pods by their image name
= Without the trigger nothing updates the pod template.
? Which object stores the history of images produced by a build?
+ ImageStream
- BuildConfig
- ReplicaSet
- Route
= The ImageStream tracks tags and the digests they pointed to.

@@ openshift-platform-zero-hero-m03-operators-and-olm
summary: Install and upgrade add-on operators with OLM and unstick a subscription that never produces a running operator.
minutes: 40
== overview
An operator is a controller that knows how to run a particular piece of software: you declare what you want in a custom resource, and it creates, configures, upgrades and repairs the workload. The Operator Lifecycle Manager (OLM) installs operators and keeps them updated from catalogs.

Without OLM, each operator is a pile of manifests and CRDs you apply and upgrade by hand, and nothing records which version is installed or what it depends on.

This is separate from the cluster operators that make up the platform, which the Cluster Version Operator manages. OLM handles the optional ones.

Do not install an operator for something a plain Deployment does adequately. Every operator adds CRDs and usually broad permissions, and removing it does not remove the data or the CRDs it created. Review what it may do before installing, as you would any privileged software.
== how
A CatalogSource (or, in OLM v1, a ClusterCatalog) serves an index of packages and channels. In the classic OLM model you create a Subscription naming the package, channel and catalog. OLM resolves it to a ClusterServiceVersion (CSV), generates an InstallPlan listing the objects to create, and, once approved, applies them.

An OperatorGroup in the namespace says which namespaces the operator watches. There must be exactly one per namespace.

`installPlanApproval: Manual` holds each upgrade until approved. OLM v1, available in newer releases, replaces Subscriptions with a ClusterExtension object; check which model your cluster's documentation uses.

| Object | Answers |
|---|---|
| Subscription | which package and channel |
| InstallPlan | what will be created or changed |
| ClusterServiceVersion | which version, and did it install |
| OperatorGroup | which namespaces are watched |

> [!GOTCHA] With manual approval, OLM can bundle pending upgrades of several operators in one namespace into a single InstallPlan. Approving it upgrades all of them, so give sensitive operators their own namespace.
== diagram flow | From subscription to running operator
Catalog :: lists packages, channels and versions
Subscription :: your request for one package
InstallPlan :: the objects to apply, awaiting approval
ClusterServiceVersion :: the installed version and its status
Operator pod :: watches custom resources and acts
== walkthrough
Find a package, subscribe with manual approval, approve the plan and confirm success.
== example Find the package and its channels
```bash
$ oc get catalogsource -n openshift-marketplace
NAME                  DISPLAY               TYPE   PUBLISHER   AGE
certified-operators   Certified Operators   grpc   Red Hat     40d
redhat-operators      Red Hat Operators     grpc   Red Hat     40d
$ oc get packagemanifest openshift-cert-manager-operator -n openshift-marketplace -o jsonpath='{.status.defaultChannel}{"\n"}'
stable-v1
```
== example Namespace, OperatorGroup and Subscription
```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: cert-manager-operator
---
apiVersion: operators.coreos.com/v1
kind: OperatorGroup
metadata:
  name: cert-manager-operator
  namespace: cert-manager-operator
spec: {}
---
apiVersion: operators.coreos.com/v1alpha1
kind: Subscription
metadata:
  name: openshift-cert-manager-operator
  namespace: cert-manager-operator
spec:
  name: openshift-cert-manager-operator
  channel: stable-v1
  source: redhat-operators
  sourceNamespace: openshift-marketplace
  installPlanApproval: Manual
```
== example Approve and verify
```bash
$ oc get installplan -n cert-manager-operator
NAME            CSV                             APPROVAL   APPROVED
install-7x2kq   cert-manager-operator.v1.17.0   Manual     false
$ oc patch installplan install-7x2kq -n cert-manager-operator --type merge -p '{"spec":{"approved":true}}'
installplan.operators.coreos.com/install-7x2kq patched
$ oc get csv -n cert-manager-operator
NAME                            DISPLAY                                   VERSION   PHASE
cert-manager-operator.v1.17.0   cert-manager Operator for Red Hat ...     1.17.0    Succeeded
```
== fail Subscription exists but no InstallPlan or CSV appears
cause: OLM cannot resolve it: a wrong package or channel name, an unhealthy catalog, or two OperatorGroups in the namespace.
fix: Read the subscription conditions and correct what they name.
check: oc get sub openshift-cert-manager-operator -n cert-manager-operator -o jsonpath='{.status.conditions[*].message}'
```output
constraints not satisfiable: no operators found in channel stable-v2 of package openshift-cert-manager-operator ...
```
== fail CSV is Failed with reason UnsupportedOperatorGroup
cause: The OperatorGroup's target namespaces do not match an install mode the operator supports.
fix: Change the OperatorGroup to a supported scope, for example all namespaces (empty spec), and let OLM retry.
check: oc get csv -n my-operator -o jsonpath='{.items[0].status.reason}'
```output
UnsupportedOperatorGroup
```
== fail Catalog pod is not running and no packages are listed
cause: The catalog index image cannot be pulled, common on disconnected clusters still pointing at the public catalogs.
fix: Disable the default sources and apply the CatalogSource for your mirrored index.
check: oc get pods -n openshift-marketplace
```output
NAME                     READY   STATUS             RESTARTS   AGE
redhat-operators-x7k2p   0/1     ImagePullBackOff   0          6m
```
== practice
Install an operator with manual approval on a lab cluster, create one of its custom resources, then delete the Subscription and CSV. List which CRDs and workloads remain. Success is a written uninstall procedure that removes the custom resources first, then the operator, and decides explicitly about the CRDs.
== real
Platform teams declare namespaces, OperatorGroups and Subscriptions in Git and use manual approval in production, approving after the same version has run in a test cluster. Operator upgrades are checked against the next OpenShift version before a cluster upgrade, since an incompatible installed operator can block it. Too many operators become a burden of their own: each needs an owner who reads its release notes.
== takeaways
- Operators encode how to run software; OLM manages their installation and upgrades.
- Subscription, InstallPlan and CSV form the chain to follow when debugging.
- One OperatorGroup per namespace defines the watch scope.
- Uninstalling an operator does not remove its CRDs or data.

> [!TIP] When an install stalls, read conditions in chain order: Subscription first, then InstallPlan, then CSV. The first one with a complaint holds the answer.
== quiz
? An operator upgrade is waiting on a production cluster. Which setting causes this by design?
+ installPlanApproval: Manual
- spec.channel: stable
- an empty OperatorGroup spec
- a CatalogSource of type grpc
= Manual approval holds each InstallPlan until approved.
? Which object shows whether the installed version actually started successfully?
+ ClusterServiceVersion
- PackageManifest
- OperatorGroup
- CatalogSource
= The CSV phase reports Succeeded or Failed.
? A new subscription produces nothing. What is the best first step?
+ Read the status conditions of the Subscription
- Delete the catalog source and create it again
- Restart the control plane nodes one at a time
- Grant cluster-admin to the default service account
= Resolution errors are reported there.
? What happens to custom resources when you delete only the Subscription?
+ They remain, and the operator itself keeps running until the CSV is removed
- They are deleted immediately along with the CustomResourceDefinitions
- They are moved to the openshift-marketplace namespace as a backup
- They are converted into Deployments that no longer need an operator
= The Subscription only drives installation and updates.
? Why can approving one InstallPlan upgrade several operators?
+ Pending upgrades in the same namespace can share a plan
- All operators in a cluster follow one global channel
- Approval is stored on the catalog and applies to all
- The OperatorGroup requires identical version numbers
= Separate namespaces keep approvals independent.

@@ openshift-platform-zero-hero-m04-security-context-constraints
summary: Understand why pods run with random UIDs, and fix SCC admission errors without handing out privileged access.
minutes: 40
== overview
Security Context Constraints (SCCs) are OpenShift's admission rules for what a pod may ask of the node: which user to run as, which capabilities, host namespaces, volume types and SELinux context. They are the reason an image that works on other clusters can fail here.

By default, ordinary workloads get `restricted-v2`: a non-root UID chosen from the project's range, no added capabilities apart from NET_BIND_SERVICE on request, no privilege escalation and the runtime's default seccomp profile.

That default blocks a large class of container escapes at no cost for well-built images. The fix for a failing pod is usually in the image, not the permissions. Granting `anyuid` or `privileged` is justified only for infrastructure agents with a real need, and each grant should be narrow, to one service account, and documented.
== how
At pod creation, admission collects the SCCs available to the requesting user and to the pod's service account through RBAC. It orders them by priority, then by how restrictive they are, and the first that accepts the pod wins. The SCC can also fill in values the pod left unset, such as the UID. The chosen name is recorded in the pod's `openshift.io/scc` annotation.

A project carries annotations giving its UID range and SELinux labels. Under restricted-v2 the process runs with a UID from that range and group 0, so files the application writes must be group-writable by root group.

| SCC | Runs as | Use |
|---|---|---|
| restricted-v2 | UID from project range | default for applications |
| nonroot-v2 | any non-zero UID | image needs a fixed user |
| anyuid | any UID including 0 | last resort for legacy images |
| privileged | anything | node agents only |

> [!GOTCHA] Permissions are those of whoever creates the pod plus the service account. A pod you create directly as cluster-admin can be admitted, while the same spec in a Deployment fails, because the controller creates it with only the service account's rights.
== diagram flow | How a pod gets its constraint
Pod request :: securityContext and service account
Candidates :: SCCs that account may use
Ordering :: by priority, then most restrictive
Validation :: first SCC that accepts the pod
Annotation :: openshift.io/scc records the result
== walkthrough
Look at the identity a default pod gets, reproduce a rejection, then fix it in the image and, where unavoidable, with a narrow grant.
== example See the assigned SCC and UID
```bash
$ oc get pod web-7d9f -o jsonpath='{.metadata.annotations.openshift\.io/scc}{"\n"}'
restricted-v2
$ oc exec web-7d9f -- id
uid=1000680000(1000680000) gid=0(root) groups=0(root),1000680000
$ oc get ns web-demo -o jsonpath='{.metadata.annotations.openshift\.io/sa\.scc\.uid-range}{"\n"}'
1000680000/10000
```
== example Make an image work with any UID
Let group 0 own what must be writable, and listen on a high port.
```text
FROM registry.access.redhat.com/ubi9/ubi-minimal
COPY --chown=1001:0 app/ /opt/app/
RUN chmod -R g=u /opt/app
USER 1001
EXPOSE 8080
CMD ["/opt/app/run.sh"]
```
== example Grant one service account, when the image cannot change
```bash
$ oc create serviceaccount legacy -n web-demo
serviceaccount/legacy created
$ oc adm policy add-scc-to-user anyuid -z legacy -n web-demo
clusterrole.rbac.authorization.k8s.io/system:openshift:scc:anyuid added: "legacy"
$ oc set serviceaccount deployment/oldapp legacy -n web-demo
deployment.apps/oldapp serviceaccount updated
```
== fail unable to validate against any security context constraint
cause: The pod asks for something no available SCC allows, such as `runAsUser: 0`.
fix: Remove the requirement from the manifest or image. Read the bracketed list to see which field each SCC rejected.
check: oc get events --field-selector reason=FailedCreate
```output
... pods "oldapp-5c8-" is forbidden: unable to validate against any security context constraint: [provider restricted-v2: .containers[0].runAsUser: Invalid value: 0: must be in the ranges: [1000680000, 1000689999], ...
```
== fail Container crashes with Permission denied writing to its own directory
cause: The image assumes a particular UID; the assigned random UID cannot write files owned by that user.
fix: Make the directory group 0 and group-writable in the image, or mount a volume there.
check: oc logs deploy/oldapp --previous
```output
mkdir: cannot create directory '/opt/app/cache': Permission denied
```
== fail Web server fails to bind port 80
cause: The process is not root and lacks the right to bind a privileged port.
fix: Listen on 8080 and let the Service map port 80 to it.
check: oc logs deploy/oldapp
```output
nginx: [emerg] bind() to 0.0.0.0:80 failed (13: Permission denied)
```
== practice
Deploy `docker.io/library/nginx` unchanged and collect every error. Then deploy an unprivileged nginx image instead and confirm it runs under restricted-v2. Use `oc adm policy scc-subject-review -f pod.yaml` to see which SCC would admit a spec before creating it. Success is a working web server with no SCC grant at all.
== real
Security teams audit who can `use` powerful SCCs and alert on new bindings. Vendors that ask for `privileged` are asked which specific capability they need, often leading to a custom SCC that allows just that. Editing the built-in SCCs is avoided: upgrades expect their defaults, so custom needs get new SCC objects bound through RBAC, and a workload can pin its choice with the `openshift.io/required-scc` annotation.
== takeaways
- restricted-v2 assigns a project-specific UID with group 0.
- Admission considers both the creator's and the service account's SCCs.
- Fix images first; grant per service account only when necessary.
- The pod annotation shows which SCC admitted it.

> [!TIP] Never grant an SCC to the `default` service account: every pod in the project that names no account would inherit it.
== quiz
? A spec works when you create the pod as admin but fails from a Deployment. Why?
+ The controller's pod is judged by the service account's permissions
- Deployments always run in a different security namespace
- Admins create pods that bypass the API server admission
- Deployments ignore the securityContext of their template
= Your own SCC access applied only to the direct creation.
? Which change makes an image work under a random UID?
+ Give group 0 write access to the needed directories
- Set the file owner to root and mode to read only
- Add a USER root line at the end of the build file
- Declare the port number 80 in the image metadata
= The assigned user belongs to group 0.
? Where do you see which SCC admitted a running pod?
+ In its openshift.io/scc annotation
- In the project's display name
- In the node's machine config
- In the image stream history
= Admission records the chosen SCC on the pod.
? A monitoring agent needs one extra capability. What is the best approach?
+ A custom SCC allowing it, bound to the agent's account
- The privileged SCC for all accounts in the project
- Editing restricted-v2 so that every pod may use it
- Running the agent in the openshift-infra namespace
= Narrow grants leave defaults intact for other workloads.
? Why does binding port 80 fail under restricted-v2?
+ The process is an unprivileged user
- The router reserves port 80 on pods
- Services cannot target ports below 1024
- SCCs block all inbound network traffic
= Use a high container port behind the Service.

@@ openshift-platform-zero-hero-m05-networking-and-sdn
summary: Trace traffic through OVN-Kubernetes and the router, restrict it with NetworkPolicy, and control what leaves the cluster.
minutes: 40
== overview
Every pod needs an address, a way to find services and a path in and out. OpenShift provides this with a network plugin managed by the Cluster Network Operator. The default is OVN-Kubernetes; the older OpenShift SDN plugin was removed in release 4.17, so clusters had to migrate before upgrading to it.

Problems here look like application problems: intermittent timeouts, names that do not resolve, or a route that works while pod-to-pod traffic fails. Knowing the path lets you test one hop at a time.

By default every pod can talk to every other pod. NetworkPolicy narrows that. It is not a substitute for application authentication or TLS, and it filters by pod, namespace and IP rather than by URL or user. For those, a service mesh or gateway is the tool.
== how
OVN-Kubernetes builds a virtual network with Open vSwitch on every node and encapsulates node-to-node pod traffic with Geneve (UDP 6081). Services are implemented in OVN load balancers. CoreDNS, run by the DNS operator, resolves service names.

Inbound HTTP goes through the router pods in `openshift-ingress`, which forward to pod addresses. Outbound traffic leaves with the node's address unless an EgressIP assigns a stable source address to a namespace. EgressFirewall limits which external destinations pods may reach.

| Need | Object |
|---|---|
| expose HTTP outside | Route or Ingress |
| expose TCP outside | Service type LoadBalancer |
| limit pod traffic | NetworkPolicy |
| fixed source address | EgressIP |
| limit external access | EgressFirewall |

> [!GOTCHA] Once any ingress NetworkPolicy selects a pod, everything not explicitly allowed is dropped, including the router and monitoring. A new deny-all policy commonly takes the public route down.
== diagram flow | A request from the internet to a pod
Load balancer :: forwards to nodes running the router
Router pod :: matches host name and ends TLS
OVN network :: Geneve tunnel to the pod's node
NetworkPolicy :: allows or drops at the destination
Application pod :: receives the request
== walkthrough
Confirm which plugin runs, close a namespace down, then open exactly the two paths that are needed.
== example Check the plugin and its operator
```bash
$ oc get network.config cluster -o jsonpath='{.status.networkType}{"\n"}'
OVNKubernetes
$ oc get co network
NAME      VERSION   AVAILABLE   PROGRESSING   DEGRADED   SINCE   MESSAGE
network   4.21.3    True        False         False      40d
```
== example Deny by default, then allow the router and same-namespace pods
```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all
spec:
  podSelector: {}
  policyTypes: ["Ingress"]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-router-and-local
spec:
  podSelector: {}
  policyTypes: ["Ingress"]
  ingress:
    - from:
        - podSelector: {}
        - namespaceSelector:
            matchLabels:
              policy-group.network.openshift.io/ingress: ""
```
== example Test each hop separately
```bash
$ oc exec deploy/client -- getent hosts web.shop.svc.cluster.local
172.30.41.7     web.shop.svc.cluster.local
$ oc exec deploy/client -- curl -s -m 3 -o /dev/null -w '%{http_code}\n' http://web.shop.svc:8080
000
command terminated with exit code 28
```
== fail Route returns 504 or times out after adding policies
cause: A policy blocks traffic from the router namespace to the application pods.
fix: Add an ingress rule allowing namespaces labelled for ingress, as above.
check: oc get networkpolicy -n shop
```output
NAME       POD-SELECTOR   AGE
deny-all   <none>         3m
```
== fail Pods on one node cannot reach pods on another
cause: A firewall between nodes blocks the Geneve port, or the network pods on one node are unhealthy.
fix: Allow UDP 6081 between all cluster nodes and check the ovnkube-node pod on the affected node.
check: oc get pods -n openshift-ovn-kubernetes -o wide
```output
NAME                 READY   STATUS             ...   NODE
ovnkube-node-7kq2m   8/8     Running            ...   worker-0
ovnkube-node-x9d4c   6/8     CrashLoopBackOff   ...   worker-1
```
== fail External database rejects connections from the cluster
cause: The database allows specific source addresses and the pods leave through whichever node they run on.
fix: Assign an EgressIP to the namespace and allow that address on the database side.
check: oc get egressip
```output
No resources found
```
== practice
In a lab project with a client and a web deployment, apply deny-all and prove both the pod-to-service test and the route fail. Add policies one at a time until exactly those two work and a pod from another project still cannot connect. Success is three recorded curl results that match the intended matrix.
== real
Platform teams place default policies in the project template so new namespaces start closed. They reserve EgressIPs for integrations that demand fixed sources and keep a list of which team owns each. Larger clusters may run additional router shards to separate internal and public traffic, and use secondary networks through Multus for workloads that need direct access to a storage or telco network.
== takeaways
- OVN-Kubernetes is the default plugin; Geneve carries traffic between nodes.
- Test DNS, service, pod and route separately.
- A selecting policy makes everything else denied, so allow the router explicitly.
- EgressIP fixes the source address, EgressFirewall limits destinations.

> [!TIP] Label your test client's namespace deliberately and keep one "outsider" project, so every policy change can be verified both for what it allows and what it blocks.
== quiz
? A deny-all policy was applied and the public URL stopped working. Why?
+ Router pods are no longer allowed to reach the application pods
- Routes are removed automatically when policies are created
- DNS records for routes depend on an allow-all network policy
- The load balancer health check needs a NetworkPolicy of its own
= The router is another namespace and must be allowed.
? Which port must node firewalls allow for OVN-Kubernetes tunnels?
+ UDP 6081
- TCP 6443
- UDP 4789
- TCP 2379
= Geneve uses UDP 6081; 6443 is the API and 2379 etcd.
? A partner requires a fixed source IP for one namespace. What do you use?
+ EgressIP
- EgressFirewall
- A passthrough Route
- A headless Service
= EgressIP selects the source address for outbound traffic.
? Name resolution works but curl to the service times out from another project. Likely cause?
+ A NetworkPolicy drops the traffic at the destination
- CoreDNS returned an address from a stale cache entry
- The service has no cluster IP assigned by the operator
- The client image lacks the certificate of the router
= DNS success with a connect timeout points to filtering.
? What happened to OpenShift SDN in recent releases?
+ It was removed; clusters use OVN-Kubernetes
- It became the default for new installations
- It is required for NetworkPolicy support
- It was renamed to the Cluster Network Operator
= Migration was required before 4.17.

@@ openshift-platform-zero-hero-m06-storage-and-csi
summary: Provision volumes through CSI storage classes, expand and snapshot them, and diagnose claims that stay pending.
minutes: 40
== overview
Pods are disposable; data is not. A PersistentVolumeClaim asks for storage, a StorageClass says how to create it, and a CSI (Container Storage Interface) driver talks to the actual storage system. In OpenShift, operators install and manage the drivers for the platform it runs on.

This lets a developer request "20 GiB of fast block storage" without knowing whether it is a cloud disk, Ceph through OpenShift Data Foundation, or an enterprise array.

The important limit is that a claim does not make data safe. Deleting it may delete the disk, a volume usually lives in one zone, and a snapshot on the same storage system is not a backup. Do not put shared-write applications on a block volume expecting several nodes to mount it, and do not use network storage for workloads that replicate data themselves and want local disks.
== how
The CSI external provisioner sees a new claim and asks the driver to create a volume, producing a PersistentVolume bound to the claim. When a pod is scheduled, the volume is attached to that node, staged, and mounted into the pod. A `VolumeAttachment` object records the attach.

`volumeBindingMode: WaitForFirstConsumer` delays creation until a pod is scheduled, so the disk is made in the right zone. `reclaimPolicy: Delete` removes the disk with the claim; `Retain` keeps it for manual recovery.

| Access mode | Meaning | Typical backing |
|---|---|---|
| ReadWriteOnce | one node | block disk |
| ReadWriteOncePod | one pod | block with CSI support |
| ReadWriteMany | many nodes | file storage |
| ReadOnlyMany | many nodes, read only | file or snapshot-based |

> [!GOTCHA] With `WaitForFirstConsumer`, a claim that stays Pending before any pod uses it is normal. Debug it only after a pod that mounts it has been created.
== diagram flow | From claim to mounted filesystem
PVC :: size, access mode and class
Provisioner :: CSI driver creates the volume
PV :: bound one to one with the claim
Attach :: volume is connected to the pod's node
Mount :: filesystem appears in the container
== walkthrough
Inspect the classes available, create a claim, use it, then grow it and take a snapshot.
== example See drivers and classes
```bash
$ oc get csidrivers
NAME              ATTACHREQUIRED   PODINFOONMOUNT   ...
ebs.csi.aws.com   true             false            ...
$ oc get storageclass
NAME                PROVISIONER       RECLAIMPOLICY   VOLUMEBINDINGMODE      ALLOWVOLUMEEXPANSION   AGE
gp3-csi (default)   ebs.csi.aws.com   Delete          WaitForFirstConsumer   true                   40d
```
== example A claim and a workload that uses it
```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: data
spec:
  accessModes: ["ReadWriteOnce"]
  storageClassName: gp3-csi
  resources:
    requests:
      storage: 10Gi
```
```output
$ oc set volume deployment/db --add --name=data -t pvc --claim-name=data --mount-path=/var/lib/data
deployment.apps/db volume updated
$ oc get pvc data
NAME   STATUS   VOLUME          CAPACITY   ACCESS MODES   STORAGECLASS   ...
data   Bound    pvc-5b1e9c0a…   10Gi       RWO            gp3-csi        ...
```
== example Expand online and snapshot
```bash
$ oc patch pvc data -p '{"spec":{"resources":{"requests":{"storage":"20Gi"}}}}'
persistentvolumeclaim/data patched
$ cat <<EOF | oc apply -f -
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshot
metadata: {name: data-before-upgrade}
spec:
  source: {persistentVolumeClaimName: data}
EOF
volumesnapshot.snapshot.storage.k8s.io/data-before-upgrade created
$ oc get volumesnapshot
NAME                  READYTOUSE   SOURCEPVC   ...
data-before-upgrade   true         data        ...
```
== fail PVC stays Pending with "no persistent volumes available for this claim and no storage class is set"
cause: The claim names no class and the cluster has no default, so nothing provisions it.
fix: Set `storageClassName` or mark one class as default with the `storageclass.kubernetes.io/is-default-class` annotation.
check: oc describe pvc data | tail -2
```output
Normal  FailedBinding  ...  persistentvolume-controller  no persistent volumes available for this claim and no storage class is set
```
== fail Multi-Attach error for volume
cause: A ReadWriteOnce volume is still attached to the old node while the new pod starts elsewhere, typical of a RollingUpdate or an unreachable node.
fix: Use the `Recreate` strategy for single-volume deployments. For a dead node, confirm it is really off before forcing detachment.
check: oc get events --field-selector reason=FailedAttachVolume
```output
... Multi-Attach error for volume "pvc-5b1e..." Volume is already used by pod(s) db-6f9-abcde
```
== fail Claim is larger but the filesystem in the pod is not
cause: The class does not allow expansion, or the filesystem resize is still pending on the node.
fix: Check `ALLOWVOLUMEEXPANSION` and the claim's conditions; restart the pod if the driver requires it.
check: oc get pvc data -o jsonpath='{.status.conditions[*].type}'
```output
FileSystemResizePending
```
== practice
Write a known file to a claim, snapshot it, delete the file, and restore by creating a new claim with the snapshot as `dataSource`. Mount the new claim in a second pod and verify the file. Then delete the original claim and explain, from the reclaim policy, what happened to its disk.
== real
Administrators offer a few named classes with different performance and reclaim behaviour, set per-project storage quotas by class, and back up applications with OpenShift API for Data Protection, which stores copies outside the cluster's storage. The incidents that recur are zone pinning after a zone failure, volumes retained and forgotten so costs grow, and databases rolled with the wrong deployment strategy.
== takeaways
- StorageClass plus CSI driver turns a claim into a real volume.
- Binding mode and reclaim policy decide when the disk is made and whether it survives.
- ReadWriteOnce limits a volume to one node.
- Snapshots help recovery but do not replace off-system backups.

> [!TIP] Before deleting any claim you care about, patch its PersistentVolume to `persistentVolumeReclaimPolicy: Retain`; it costs one command and keeps the disk.
== quiz
? A new claim is Pending and no pod uses it yet; the class is WaitForFirstConsumer. What is wrong?
+ Nothing; provisioning waits for a pod
- The CSI driver has stopped responding
- The project quota has been exhausted
- The access mode is not supported here
= Creation is delayed until scheduling determines the zone.
? A rolling update of a database hangs with Multi-Attach error. What is the fix?
+ Use the Recreate strategy for that deployment
- Increase the size requested by the claim
- Change the reclaim policy to Retain
- Add a second replica sharing the claim
= Both old and new pods cannot hold an RWO volume on different nodes.
? Which access mode do several nodes writing the same files require?
+ ReadWriteMany
- ReadWriteOnce
- ReadWriteOncePod
- ReadOnlyMany
= Only RWX permits writers on multiple nodes.
? What does reclaimPolicy Delete mean?
+ The backing volume is removed with the claim
- Snapshots are removed once they are a day old
- Pods are deleted when the volume becomes full
- The class is removed after its last claim goes
= Deleting the claim destroys the data.
? Why is a volume snapshot not sufficient as backup?
+ It typically lives on the same storage system
- It cannot be restored into a new claim
- It captures only the metadata of files
- It expires when the pod is restarted
= Loss of the storage system loses snapshot and source.

@@ openshift-platform-zero-hero-m07-monitoring-stack
summary: Use the built-in Prometheus stack, enable monitoring for your own applications and write alerts that reach someone.
minutes: 40
== overview
OpenShift installs monitoring for itself: Prometheus, Alertmanager, a Thanos Querier for a single query view, and exporters, managed by the Cluster Monitoring Operator. Platform alerts work from the first day.

Your own applications are not scraped until user workload monitoring is enabled. That feature runs a separate Prometheus so developers can add scrape targets and alerts in their projects without touching the platform's stack.

Using it avoids running and upgrading a second monitoring system. Its limits are deliberate: supported configuration is a defined set of options, and it is not a long-term store or a log system. Do not edit its generated objects, and do not deploy a second Prometheus Operator that competes for the same custom resources. For years of history or many clusters, send metrics to external storage with remote write.
== how
Platform components live in `openshift-monitoring` and are configured by the ConfigMap `cluster-monitoring-config` in that namespace. Setting `enableUserWorkload: true` creates the stack in `openshift-user-workload-monitoring`.

In your project, a `ServiceMonitor` selects a Service whose port serves `/metrics`, and a `PrometheusRule` defines alerting expressions. Queries from the console go through Thanos Querier, which reads both Prometheus instances.

Without a configured `volumeClaimTemplate`, metric data is on ephemeral storage and disappears when the pod is replaced.

| Object | Where | Purpose |
|---|---|---|
| cluster-monitoring-config | openshift-monitoring | platform settings |
| ServiceMonitor | your project | what to scrape |
| PrometheusRule | your project | when to alert |
| AlertmanagerConfig | your project, if enabled | where to send |

> [!GOTCHA] A ServiceMonitor selects Services by label and refers to a port by its name. An unnamed port or a label mismatch gives no error anywhere; the target simply never appears.
== diagram flow | Application metric to notification
Application :: serves /metrics on a named port
ServiceMonitor :: tells Prometheus which Service to scrape
Prometheus :: stores samples and evaluates rules
Alertmanager :: groups, silences and routes
Receiver :: the person or system that acts
== walkthrough
Enable user workload monitoring, scrape an application and alert when it disappears.
== example Enable monitoring for user projects
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: cluster-monitoring-config
  namespace: openshift-monitoring
data:
  config.yaml: |
    enableUserWorkload: true
```
```output
$ oc -n openshift-user-workload-monitoring get pods
NAME                                   READY   STATUS    ...
prometheus-operator-7c9…               2/2     Running   ...
prometheus-user-workload-0             6/6     Running   ...
thanos-ruler-user-workload-0           4/4     Running   ...
```
== example Scrape and alert
```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata: {name: api, namespace: shop}
spec:
  selector:
    matchLabels: {app: api}
  endpoints:
    - port: http
      interval: 30s
---
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata: {name: api, namespace: shop}
spec:
  groups:
    - name: api
      rules:
        - alert: ApiDown
          expr: absent(up{job="api"} == 1)
          for: 5m
          labels: {severity: critical}
          annotations: {summary: "No healthy api target"}
```
== example Query from the command line
```bash
$ HOST=$(oc -n openshift-monitoring get route thanos-querier -o jsonpath='{.spec.host}')
$ curl -sk -H "Authorization: Bearer $(oc whoami -t)" "https://$HOST/api/v1/query" --data-urlencode 'query=up{namespace="shop"}'
{"status":"success","data":{"resultType":"vector","result":[{"metric":{"job":"api",...},"value":[1767000000,"1"]}]}}
```
== fail Application metrics never appear
cause: User workload monitoring is off, or the ServiceMonitor's selector or port name does not match the Service.
fix: Enable the feature, then compare the Service labels and port names with the ServiceMonitor.
check: oc get svc api -n shop -o jsonpath='{.metadata.labels}{" "}{.spec.ports[*].name}{"\n"}'
```output
{"app":"shop-api"} 8080-tcp
```
== fail Metrics history is empty after a node reboot
cause: Prometheus had no persistent volume and lost its data with the pod.
fix: Add `prometheusK8s.volumeClaimTemplate` and a `retention` value to the monitoring ConfigMap.
check: oc -n openshift-monitoring get pvc
```output
No resources found in openshift-monitoring namespace.
```
== fail Monitoring operator Degraded after editing the ConfigMap
cause: The YAML inside `config.yaml` is invalid or uses an unsupported field.
fix: Correct the block; watch the indentation inside the multi-line string.
check: oc get co monitoring -o jsonpath='{.status.conditions[?(@.type=="Degraded")].message}'
== practice
Deploy an application that exposes metrics, scrape it, and write one alert on error ratio rather than a single count. Break the application and confirm the alert goes pending and then firing in the console, then silence it with an expiry. Success is seeing all three states and an annotation that tells a responder what to check first.
== real
Teams give developers the `monitoring-edit` role in their projects so alerts live next to the application in Git. Platform owners size persistent volumes from measured series counts, cap scrape samples for user projects so one bad label cannot exhaust memory, and forward alerts to their paging system. The Watchdog alert, which always fires, is wired to an external check to detect a silent alerting pipeline.
== takeaways
- Platform monitoring is built in; user workload monitoring is opt-in.
- ServiceMonitor picks targets, PrometheusRule defines alerts.
- Configure persistent storage or accept losing history.
- Label and port-name mismatches fail silently.

> [!TIP] Check the console's target list for your project first when data is missing: an absent target and a failing scrape have different causes.
== quiz
? A ServiceMonitor was created but no target appears. Which cause is most likely?
+ Its selector or port name does not match the Service
- The application has not yet raised any alert rule
- Alertmanager has no receiver configured for the team
- Retention is shorter than the scrape interval in use
= Matching is by labels and port name and fails quietly.
? What must be set before user application metrics are collected?
+ enableUserWorkload in cluster-monitoring-config
- A second Grafana installation in the project
- A remote write endpoint outside the cluster
- The privileged SCC for the application pods
= The feature is off until enabled.
? History vanishes whenever the Prometheus pod moves. Why?
+ No persistent volume was configured for it
- Thanos Querier deletes data after each restart
- The service monitor interval is set too long
- Alert rules remove samples once they resolve
= Ephemeral storage goes with the pod.
? Why alert with absent() for a service that may vanish entirely?
+ An expression on up returns nothing when no target exists
- absent() increases how often the target is scraped
- Alerts on up cannot be routed by the Alertmanager
- The console only shows alerts that use absent()
= A comparison over no series produces no result and never fires.
? What purpose does the always-firing Watchdog alert serve?
+ Showing that the alerting path still works end to end
- Restarting Prometheus if it uses too much memory
- Blocking upgrades while the cluster is degraded
- Testing whether user rules contain syntax errors
= If it stops arriving, the pipeline is broken.

@@ openshift-platform-zero-hero-m08-upgrades-and-disconnected
summary: Plan and run cluster upgrades, and keep a disconnected cluster supplied by mirroring releases with oc-mirror.
minutes: 45
== overview
An OpenShift upgrade moves the operating system, Kubernetes and all platform operators together to a tested combination. You choose a channel; the update service offers paths that are known to work; the cluster does the rest, node by node.

A disconnected cluster cannot reach Red Hat's registries or update service. Everything it needs must be mirrored into a registry inside the network: release images, operator catalogs and any extra images.

Skipping upgrades is not an option for long, because releases leave support and large jumps are not allowed: you move through minor versions in order (Extended Update Support channels reduce worker reboots between even releases). Do not start an upgrade with a degraded operator, a paused pool you forgot, or no recent etcd backup. A cluster cannot be rolled back to an earlier version.
== how
The Cluster Version Operator applies the new release payload: first the control plane operators, then the Machine Config Operator updates the operating system and reboots nodes pool by pool. Deprecated API removals can require an administrator acknowledgement before a minor upgrade is allowed.

For disconnected sites, the `oc mirror` plugin (v2) reads an `ImageSetConfiguration` and copies content either directly to the mirror, or to disk and later from disk to the mirror. It writes cluster resources such as `ImageDigestMirrorSet`, `ImageTagMirrorSet` and catalog sources, which you apply so nodes pull from the mirror.

| Channel | Meaning |
|---|---|
| candidate-4.y | pre-release testing |
| fast-4.y | released, available early |
| stable-4.y | released after further field data |
| eus-4.y | extended support path for even minors |

> [!GOTCHA] `ImageDigestMirrorSet` redirects only pulls made by digest. An image referenced by tag needs an `ImageTagMirrorSet`, otherwise it is still requested from the unreachable source.
== diagram flow | Upgrading a disconnected cluster
Prechecks :: healthy operators, backup, API acknowledgements
Mirror :: oc mirror copies the target release and operators
Apply resources :: mirror sets and catalogs into the cluster
Start update :: the CVO applies the payload
Node rollout :: pools drain and reboot one by one
== walkthrough
Check what is available, mirror a release for an isolated network, then watch progress.
== example Check readiness and available updates
```bash
$ oc adm upgrade
Cluster version is 4.21.3

Upstream is unset, so the cluster will use an appropriate default.
Channel: stable-4.21

Recommended updates:

  VERSION     IMAGE
  4.21.5      quay.io/openshift-release-dev/ocp-release@sha256:...
$ oc get co | awk '$3!="True" || $5!="False"'
NAME   VERSION   AVAILABLE   PROGRESSING   DEGRADED   SINCE   MESSAGE
```
== example Describe what to mirror
```yaml
apiVersion: mirror.openshift.io/v2alpha1
kind: ImageSetConfiguration
mirror:
  platform:
    channels:
      - name: stable-4.21
        minVersion: 4.21.3
        maxVersion: 4.21.5
  operators:
    - catalog: registry.redhat.io/redhat/redhat-operator-index:v4.21
      packages:
        - name: openshift-cert-manager-operator
```
== example Mirror and apply the generated resources
```bash
$ oc mirror -c imageset.yaml --workspace file:///srv/mirror docker://registry.example.com:8443 --v2
...
$ ls /srv/mirror/working-dir/cluster-resources/
cc-redhat-operator-index-v4-21.yaml  cs-redhat-operator-index-v4-21.yaml  idms-oc-mirror.yaml  itms-oc-mirror.yaml  signature-configmap.json  ...
$ oc apply -f /srv/mirror/working-dir/cluster-resources/
imagedigestmirrorset.config.openshift.io/idms-release-0 created
...
```
== fail Upgrade is blocked with Upgradeable=False
cause: An operator or a required admin acknowledgement says the next minor version is not yet safe, for example workloads using APIs being removed.
fix: Read the message, fix the named items and give the documented acknowledgement only after doing so.
check: oc get clusterversion version -o jsonpath='{.status.conditions[?(@.type=="Upgradeable")].message}'
== fail Node stays SchedulingDisabled during the rollout
cause: The drain cannot evict a pod, usually because a PodDisruptionBudget allows no disruption.
fix: Restore healthy replicas or correct the budget so that one pod may be evicted.
check: oc -n openshift-machine-config-operator logs ds/machine-config-daemon -c machine-config-daemon | grep -m1 'disruption budget'
```output
... error when evicting pods/"cart-0" -n "shop" (will retry after 5s): Cannot evict pod as it would violate the pod's disruption budget.
```
== fail Pods cannot pull images after mirroring
cause: The mirror sets were not applied, the image is referenced by tag without a tag mirror, or the cluster does not trust the mirror's CA.
fix: Apply the generated resources and add the CA to the cluster image configuration and pull secret.
check: oc get imagedigestmirrorset,imagetagmirrorset
```output
No resources found
```
== practice
Write an ImageSetConfiguration for one release and one operator, run `oc mirror` in mirror-to-disk mode to a lab directory, and inspect the archive size. On a connected lab cluster, list the deprecated API requests with `oc get apirequestcounts` and identify any client that would break on the next minor version. Success is a written precheck list with a result for each item.
== real
Organisations upgrade a test cluster first with the same operators, then production in waves, using paused worker pools only for short, planned windows since paused pools also miss certificate and security updates. Disconnected sites treat mirroring as a repeatable pipeline with the configuration in Git, verify the media transfer by checksum, and prune the mirror carefully so that running versions are not removed.
== takeaways
- Channels select which tested update paths are offered; there is no rollback.
- Check operators, pools, API removals and backup before starting.
- oc mirror v2 produces both the content and the cluster resources to use it.
- Digest mirrors and tag mirrors are separate objects.

> [!TIP] During a rollout, `oc get mcp -w` shows the node phase, which is usually the long part; a "stuck" upgrade is most often one drain waiting.
== quiz
? Why does an image referenced by tag still fail to pull after applying an ImageDigestMirrorSet?
+ Digest mirror rules do not apply to tag references
- Mirror sets take effect only after the next release
- Tags are removed from images copied to a mirror
- The kubelet refuses tags on disconnected clusters
= Tag pulls need an ImageTagMirrorSet.
? What should happen if an upgrade must be undone?
+ Fix forward or recover; version rollback is not supported
- Select the previous version in the upgrade channel
- Delete the new machine configs from the worker pool
- Restore only the worker nodes from their old images
= OpenShift does not support rolling back an update.
? A node is stuck cordoned mid-upgrade. What is the most common reason?
+ A disruption budget prevents eviction
- The mirror registry has no free port
- The channel was set to candidate
- The node has no default storage class
= The drain retries until the budget allows eviction.
? How does a fully isolated site receive release content?
+ Mirror to disk, transfer it, then push to the local registry
- The cluster requests content through the public update service
- Nodes copy images from each other with no registry at all
- The console uploads release files into the etcd database
= oc mirror supports a disk-based transfer in two stages.
? What does a failing Upgradeable condition call for?
+ Reading the named reason and resolving it first
- Forcing the update with the latest release image
- Restarting the cluster version operator repeatedly
- Deleting the operator that reports the condition
= It flags a known risk for the next minor version.

@@ openshift-platform-zero-hero-m09-multi-cluster-management
summary: Manage many clusters from one hub with Red Hat Advanced Cluster Management, placements and policies.
minutes: 45
== overview
Organisations end up with several clusters: per environment, region, site or regulatory boundary. Managing each by hand means configuration drift, uneven security and no answer to "which clusters are still on the old release?"

Red Hat Advanced Cluster Management (RHACM), built on the Open Cluster Management project, designates one hub cluster that registers the others. From it you see inventory and health, select groups of clusters by label, enforce policies and deliver applications.

A hub is not needed for two clusters whose configuration already comes from the same Git repository; a GitOps tool alone covers that. The hub adds value when clusters are many, change often, or must prove compliance. It also becomes a highly privileged system: whoever controls it can change every cluster it manages, so protect it accordingly.
== how
Each managed cluster runs an agent (the klusterlet) that connects to the hub and pulls work, so the hub needs no inbound route into spoke clusters. On the hub, each cluster is a `ManagedCluster` object with labels.

A `ManagedClusterSet` groups clusters; binding it into a namespace permits that namespace to target them. A `Placement` selects clusters by label. A `Policy` wraps configuration checks, and with `remediationAction` set to `inform` it only reports, while `enforce` creates or corrects objects.

| Object | Role |
|---|---|
| ManagedCluster | one registered cluster |
| ManagedClusterSetBinding | allow a namespace to use a set |
| Placement | choose clusters |
| Policy and PlacementBinding | what to check, and where |

> [!GOTCHA] A Placement in a namespace with no ManagedClusterSetBinding selects nothing. It is not an error in the policy; the namespace simply has no clusters available to it.
== diagram map | A hub and what it does | Hub cluster
Inventory :: every ManagedCluster with labels and status
Placement :: selects targets by label
Policy :: checks or enforces configuration
Application delivery :: Argo CD or subscriptions push workloads
Klusterlet :: agent on each cluster that pulls work
== walkthrough
Look at the inventory, label a cluster, and apply a policy that requires a namespace on all production clusters.
== example Inventory and labels on the hub
```bash
$ oc get managedclusters
NAME            HUB ACCEPTED   MANAGED CLUSTER URLS                JOINED   AVAILABLE   AGE
local-cluster   true           https://api.hub.example.com:6443    True     True        90d
prod-eu         true           https://api.eu.example.com:6443     True     True        60d
$ oc label managedcluster prod-eu environment=production
managedcluster.cluster.open-cluster-management.io/prod-eu labeled
```
== example Select production clusters
```yaml
apiVersion: cluster.open-cluster-management.io/v1beta1
kind: Placement
metadata: {name: production, namespace: policies}
spec:
  predicates:
    - requiredClusterSelector:
        labelSelector:
          matchLabels: {environment: production}
```
== example Require a namespace, reporting only
A `PlacementBinding` then links this policy to the placement.
```yaml
apiVersion: policy.open-cluster-management.io/v1
kind: Policy
metadata: {name: require-audit-ns, namespace: policies}
spec:
  remediationAction: inform
  disabled: false
  policy-templates:
    - objectDefinition:
        apiVersion: policy.open-cluster-management.io/v1
        kind: ConfigurationPolicy
        metadata: {name: audit-ns}
        spec:
          severity: medium
          object-templates:
            - complianceType: musthave
              objectDefinition:
                apiVersion: v1
                kind: Namespace
                metadata: {name: audit}
```
```output
$ oc get policy -n policies
NAME               REMEDIATION ACTION   COMPLIANCE STATE   AGE
require-audit-ns   inform               NonCompliant       1m
```
== fail Policy shows no compliance state at all
cause: It targets no clusters: the PlacementBinding is missing, labels do not match, or the namespace has no cluster set binding.
fix: Check the placement's selected count and bind the cluster set into the policy namespace.
check: oc get placement production -n policies -o jsonpath='{.status.numberOfSelectedClusters}{"\n"}'
```output
0
```
== fail Managed cluster shows AVAILABLE Unknown
cause: The hub has not received a heartbeat: the klusterlet is down, or the cluster cannot reach the hub's API.
fix: On the managed cluster check the agent pods and outbound connectivity to the hub.
check: oc get pods -n open-cluster-management-agent
```output
NAME                                 READY   STATUS             RESTARTS   AGE
klusterlet-registration-agent-6c…    0/1     CrashLoopBackOff   41         3h
```
== fail A manual change on a managed cluster keeps being reverted
cause: A policy with `enforce` owns that object.
fix: Change the policy at its source, or scope the placement so the cluster is excluded deliberately.
check: oc get policy -A
== practice
With a hub and one managed cluster, create the set binding, placement, policy and binding, in `inform` mode. Observe NonCompliant, create the namespace by hand and watch it become Compliant. Then switch to `enforce`, delete the namespace and verify it returns. Success is being able to say which object decided each step.
== real
Policies are kept in Git and delivered to the hub by GitOps, introduced in `inform` first and enforced once the report is clean. Cluster labels become an interface that many things depend on, so their meaning is documented. Hubs are sized and backed up as critical systems; if the hub is down, managed clusters keep running their workloads, but no new policy or placement decisions are made.
== takeaways
- The hub holds intent; agents on managed clusters pull and apply it.
- Placement by label, limited by cluster set bindings, decides targets.
- inform reports, enforce changes.
- The hub is a high-value target and needs matching protection.

> [!TIP] Label clusters by properties (environment, region, compliance tier) instead of naming them in placements, so a new cluster inherits the right policies when it is labelled.
== quiz
? A Placement selects zero clusters although matching labels exist. What is likely missing?
+ A ManagedClusterSetBinding in that namespace
- An enforce remediation action on the policy
- A Route from the hub into each spoke cluster
- A second hub cluster acting as a standby
= The namespace must be bound to a cluster set.
? Why does the hub need no inbound connection to a managed cluster?
+ The agent on the cluster connects out and pulls work
- Policies travel through the image registry mirror
- The hub reads each cluster's etcd through a backup
- Administrators copy manifests to nodes manually
= The klusterlet initiates communication.
? What is the safe way to introduce a new policy?
+ Start with inform, review results, then enforce
- Enforce on all clusters and fix what breaks
- Disable it and apply the objects by hand first
- Apply it to the hub cluster's own etcd only
= inform shows impact without changing anything.
? The hub is offline. What happens to applications on managed clusters?
+ They keep running
- They scale to zero
- They move to the hub
- They are deleted
= The hub distributes intent; it does not run the spoke workloads.
? A manual fix on a spoke cluster disappears minutes later. Why?
+ An enforcing policy restores the declared object
- The klusterlet reboots the node every few minutes
- etcd on the hub replicates over the spoke's data
- The placement removes all objects it did not create
= enforce reconciles toward the policy definition.

@@ openshift-platform-zero-hero-m10-enterprise-openshift-ops
summary: Run a production cluster with real identity, guarded self-service, etcd backups and useful diagnostics.
minutes: 45
== overview
A freshly installed cluster works, but it has a single temporary administrator, lets any logged-in user create projects without limits and has no backup. Enterprise operations closes those gaps and makes them repeatable.

The work falls into four habits: connect the cluster to the organisation's identity system and grant roles to groups; give teams self-service with quotas and network defaults; protect the state (etcd and application data) and rehearse recovery; and collect evidence well enough that support and auditors can be answered.

Do not try to lock everything down by hand on each cluster. Manual settings cannot be reviewed or reproduced. And do not remove the emergency access you have until another administrator login is proven to work.
== how
Authentication is configured in the `OAuth` object named `cluster`, which supports providers such as LDAP, OpenID Connect and htpasswd. Authorization is ordinary RBAC; bind roles to groups synchronised from the directory. The installer's `kubeadmin` user is a bootstrap account meant to be removed.

Project requests use a template that can be replaced to add `ResourceQuota`, `LimitRange` and `NetworkPolicy` objects.

etcd holds the cluster's state. The supported backup script on a control plane node writes a database snapshot and the static pod resources; it does not contain application volume data.

| Protect | With |
|---|---|
| cluster state | etcd backup script |
| application data | OADP or database tools |
| who did what | API audit logs |
| support evidence | oc adm must-gather |

> [!GOTCHA] Deleting the `kubeadmin` secret is irreversible. If no identity provider user has cluster-admin at that moment, and you have lost the installation kubeconfig, you cannot regain administrative access.
== diagram flow | Onboarding a team
Directory group :: membership is managed centrally
Role binding :: the group gets edit on its projects
Project template :: quota, limits and policies applied
GitOps repository :: manifests reviewed and synced
Monitoring :: alerts routed to that team
== walkthrough
Give a group administrative rights before retiring the bootstrap user, constrain new projects and take a control plane backup.
== example Prove another admin works, then remove kubeadmin
```bash
$ oc adm policy add-cluster-role-to-group cluster-admin platform-admins
clusterrole.rbac.authorization.k8s.io/cluster-admin added: "platform-admins"
$ oc auth can-i '*' '*' --as=alice --as-group=platform-admins
yes
$ oc delete secret kubeadmin -n kube-system
secret "kubeadmin" deleted
```
== example Quota and default limits for a project
Put these in the project request template.
```yaml
apiVersion: v1
kind: ResourceQuota
metadata: {name: compute}
spec:
  hard:
    requests.cpu: "4"
    requests.memory: 8Gi
    limits.memory: 16Gi
    persistentvolumeclaims: "5"
---
apiVersion: v1
kind: LimitRange
metadata: {name: defaults}
spec:
  limits:
    - type: Container
      defaultRequest: {cpu: 100m, memory: 128Mi}
      default: {memory: 512Mi}
```
== example Back up etcd from one control plane node
```bash
$ oc debug --as-root node/master-0
...
sh-5.1# chroot /host
sh-5.1# /usr/local/bin/cluster-backup.sh /home/core/assets/backup
...
sh-5.1# ls /home/core/assets/backup
snapshot_2026-12-29_020000.db  static_kuberesources_2026-12-29_020000.tar.gz
```
== fail Pods are rejected with "exceeded quota"
cause: The new pod's requests or limits would push the project over its ResourceQuota.
fix: Right-size requests, remove unused workloads, or raise the quota through the team's change process.
check: oc describe quota compute -n shop
```output
Name:            compute
Resource         Used  Hard
--------         ----  ----
requests.cpu     4     4
requests.memory  6Gi   8Gi
```
== fail Users authenticate but see no projects
cause: The identity provider works, but no role is bound to the user or their groups, or group sync never ran so the group is empty.
fix: Synchronise groups and bind roles to them.
check: oc get group platform-admins
```output
NAME              USERS
platform-admins
```
== fail Authentication operator Degraded after changing OAuth
cause: The provider configuration references a missing secret or CA ConfigMap in `openshift-config`, or the identity server is unreachable.
fix: Create the referenced objects or correct the URL; use the installation kubeconfig while login is broken.
check: oc get co authentication -o jsonpath='{.status.conditions[?(@.type=="Degraded")].message}'
== practice
On a lab cluster, configure an htpasswd identity provider with two users, put one in an admin group, and replace the project template with one adding a quota and a deny-by-default policy. Log in as the other user, create a project and confirm both objects exist. Take an etcd backup and copy it off the node. Success is all four verified by command output.
== real
Production teams manage cluster configuration through GitOps, schedule etcd backups and ship the files off the cluster encrypted, since they contain Secrets. Restores are rehearsed on a disposable cluster, because an untested restore procedure tends to fail under pressure. Audit logs are forwarded to a central system with OpenShift Logging, and break-glass credentials are stored sealed with their use alerted.
== takeaways
- Use an identity provider and group bindings; remove kubeadmin only after verifying.
- Project templates make limits the default.
- etcd backup covers cluster state, not application volumes.
- must-gather and audit logs are your evidence.

> [!TIP] Store the installation kubeconfig offline and test once a quarter that it still reaches the API; it is the access path when authentication itself is broken.
== quiz
? What must be true before deleting the kubeadmin secret?
+ Another identity has verified cluster-admin access
- All projects already have a resource quota applied
- The etcd backup has been restored at least once
- The console route uses a custom certificate
= The deletion cannot be undone.
? What does the etcd backup script not include?
+ Data stored on application persistent volumes
- Secrets defined in application namespaces
- Deployment objects of user applications
- Role bindings granted to directory groups
= It captures API state, not volume contents.
? How do you give every new project the same quota?
+ Add it to the project request template
- Create it in the default namespace once
- Set it in the image registry configuration
- Attach it to the platform-admins group
= Objects in the template are created with each project.
? A user logs in successfully but cannot see anything. What is the likely cause?
+ No role is bound to the user or their groups
- The identity provider rejected the password
- The user's kubeconfig points to another etcd
- The console lacks a storage class for users
= Authentication and authorization are separate steps.
? Why must etcd backups be protected like production secrets?
+ They contain the cluster's Secret objects
- They include the private keys of all users
- They can be used to log into the registry mirror
- They are needed by every node at each boot
= Anyone holding the snapshot can read stored Secrets.
