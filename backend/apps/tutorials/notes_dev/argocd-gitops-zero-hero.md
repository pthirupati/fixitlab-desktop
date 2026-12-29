@@ 1 GitOps principles
== why
GitOps keeps the desired state of a system in Git and has an agent inside the cluster make reality match it. Git history becomes the record of changes, and the pipeline no longer needs cluster credentials.

```mermaid
flowchart LR
  dev["pull request"] --> git[("Git: desired state")]
  agent["Argo CD in cluster"] -- "pulls and compares" --> git
  agent -- "applies difference" --> k8s["cluster"]
  k8s -- "live state" --> agent
```
== example
```bash
$ git log --oneline -2 -- apps/shop
a1f9c3e shop: image 1.5.0
77be012 shop: replicas 3
$ git revert --no-edit a1f9c3e && git push
$ argocd app sync shop
```

Rolling back is a revert: the previous state is applied again and the history shows why. A revert cannot undo data changes.
== fail
**1. A manual `kubectl edit` disappears.**

That is self-healing doing its job. Change Git.

**2. Secrets committed to the repository.**

Use sealed or externally stored secrets.

**3. CI both pushes images and runs kubectl apply.**

Two writers. Let CI update Git only.
== real
Teams keep application code and deployment configuration in separate repositories, so a config change does not rebuild the code.
== quiz
? Who applies changes in GitOps?
+ An agent that pulls from Git
- Each developer's laptop
- The registry
- DNS
= Pull, not push.
? How do you roll back a bad release?
+ Revert the commit in Git
- Edit the live pod
- Delete the cluster
- Restart Argo CD
= The desired state returns to the previous one.

@@ 2 Applications and projects
== why
An Application says "this path in this repository belongs in that cluster and namespace". A Project limits which repositories, destinations and resource kinds a team's applications may use.

```mermaid
flowchart LR
  proj["AppProject: payments"] --> app["Application: shop"]
  app --> src["source: repo, path, revision"]
  app --> dst["destination: cluster, namespace"]
```
== example
```bash
$ cat shop.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: shop, namespace: argocd}
spec:
  project: payments
  source: {repoURL: "https://github.com/acme/deploy.git", path: apps/shop, targetRevision: main}
  destination: {server: "https://kubernetes.default.svc", namespace: shop}
$ kubectl apply -f shop.yaml
application.argoproj.io/shop created
$ argocd app get shop
```

`app get` shows sync status (does it match Git?) and health (is it working?). They are independent.
== fail
**1. `application destination ... is not permitted in project`.**

The Project does not allow that cluster or namespace.

**2. `ComparisonError: ... repository not found`.**

Wrong URL or missing repository credential.

**3. Synced but Degraded.**

Git was applied, and the pods are failing. Look at the workload.
== real
One project per team, with destinations listed explicitly, stops a mistake from reaching another team's namespace.
== quiz
? What restricts where a team may deploy?
+ AppProject
- Application health
- The registry
- targetRevision
= Projects set the boundaries.
? Synced but Degraded means?
+ The cluster matches Git but the workload is unhealthy
- Git is behind
- Argo CD is down
- Sync never ran
= Sync and health measure different things.

@@ 3 Sync policies and hooks
== why
Sync can be manual or automatic. `prune` deletes what was removed from Git; `selfHeal` reverts manual changes. Hooks run jobs before or after a sync, and waves order resources.

```mermaid
flowchart LR
  pre["PreSync hook: migrate"] --> w0["wave 0: config"] --> w1["wave 1: deployment"] --> post["PostSync hook: smoke test"]
```
== example
```bash
$ cat policy.yaml
syncPolicy:
  automated: {prune: true, selfHeal: true}
  syncOptions: [CreateNamespace=true]
$ cat migrate-job.yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: migrate
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
spec:
  template:
    spec:
      restartPolicy: Never
      containers: [{name: migrate, image: "registry.example.com/shop:1.5.0", command: ["./migrate"]}]
```

The `syncPolicy` block goes under the Application's `spec`.
== fail
**1. Removed resources remain in the cluster.**

Prune is off.

**2. The sync waits forever on a hook.**

The job fails or never completes. Read its pod logs.

**3. A field flips back and forth.**

Another controller (for example an autoscaler on replicas) owns it. Use `ignoreDifferences` or remove the field from Git.
== real
Production often uses automated sync with self-heal but careful pruning, with protected resources annotated to never prune.
== quiz
? What does prune do?
+ Deletes resources removed from Git
- Removes old commits
- Restarts pods
- Compresses manifests
= Without it they stay behind.
? Replicas keep changing between Argo CD and an autoscaler. Fix?
+ Stop declaring replicas or ignore that difference
- Disable the cluster
- Add more waves
- Delete Git history
= Only one owner per field.

@@ 4 Helm and Kustomize apps
== why
Environments differ by a few values. Helm fills templates with values; Kustomize patches plain YAML with overlays. Argo CD renders either and applies the result.

```mermaid
flowchart LR
  base["base manifests"] --> o1["overlays/staging"]
  base --> o2["overlays/prod"]
  chart["Helm chart"] --> v["values-prod.yaml"]
```
== example
```bash
$ cat overlays/prod/kustomization.yaml
resources: [../../base]
replicas:
  - {name: shop, count: 4}
images:
  - {name: registry.example.com/shop, newTag: "1.5.0"}
$ kubectl kustomize overlays/prod | grep -E 'replicas|image:'
  replicas: 4
        image: registry.example.com/shop:1.5.0
$ helm template shop charts/shop -f values-prod.yaml
```

Render locally to see what Argo CD will apply. Argo CD uses `helm template`, so `helm list` will not show these releases.
== fail
**1. `helm list` is empty.**

Expected: Argo CD manages the objects, not Helm releases.

**2. A change to values has no effect.**

The Application lists another values file.

**3. Every sync shows differences.**

A template generates random values. Make output deterministic.
== real
Review the rendered diff, not only the values change.
== quiz
? Why is helm list empty for an Argo CD Helm app?
+ Argo CD renders the chart and applies manifests
- Helm is broken
- The chart is private
- Releases expire
= No Helm release record is created.
? What does a Kustomize overlay do?
+ Patches a shared base for one environment
- Builds images
- Stores secrets
- Replaces Git
= The base stays common.

@@ 5 Multi-cluster management
== why
One Argo CD can deploy to many clusters. ApplicationSets generate an Application per cluster or folder, so adding a cluster does not mean copying files.

```mermaid
flowchart LR
  as["ApplicationSet: cluster generator"] --> a["app for cluster eu"]
  as --> b["app for cluster us"]
  as --> c["app for cluster ap"]
```
== example
```bash
$ argocd cluster add prod-eu --label env=prod
$ argocd cluster list
$ cat appset.yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata: {name: shop, namespace: argocd}
spec:
  goTemplate: true
  generators:
    - clusters: {selector: {matchLabels: {env: prod}}}
  template:
    metadata: {name: "shop-{{.name}}"}
    spec:
      project: payments
      source: {repoURL: "https://github.com/acme/deploy.git", path: apps/shop, targetRevision: main}
      destination: {server: "{{.server}}", namespace: shop}
```

`cluster add` takes a kubeconfig context name and creates a service account in that cluster.
== fail
**1. One commit breaks all regions at once.**

Stagger with separate revisions or progressive sync.

**2. Removing a label deletes an application and its resources.**

Understand the ApplicationSet deletion policy before editing generators.

**3. Credentials to every cluster sit in one place.**

Protect the Argo CD cluster as tightly as production.
== real
Some organisations run one Argo CD per environment to limit the blast radius.
== quiz
? What creates an Application per matching cluster?
+ ApplicationSet with a cluster generator
- AppProject
- A sync wave
- A Helm hook
= It templates applications from the cluster list.
? Why protect the Argo CD cluster carefully?
+ It holds access to the clusters it manages
- It stores source code only
- It has no credentials
- It runs no pods
= Compromising it reaches everything.

@@ 6 SSO and RBAC
== why
Shared admin accounts hide who did what. Connect Argo CD to the company identity provider and map groups to roles with only the actions they need.

```mermaid
flowchart LR
  user --> idp["OIDC provider"] --> groups["group claim"] --> rbac["argocd-rbac-cm policy"] --> allow["get, sync on project payments"]
```
== example
```bash
$ cat argocd-rbac-cm.yaml
data:
  policy.default: role:readonly
  policy.csv: |
    p, role:payments-deployer, applications, get,  payments/*, allow
    p, role:payments-deployer, applications, sync, payments/*, allow
    g, acme:payments, role:payments-deployer
$ argocd account can-i sync applications 'payments/shop'
yes
$ argocd account can-i delete applications 'payments/shop'
no
```

`policy.default` applies to every authenticated user; leave it empty if not everyone should read everything.
== fail
**1. A user signs in but sees nothing or too much.**

The group claim is not in the token, or the default role is wrong. Check `argocd account get-user-info`.

**2. The initial admin password still works.**

Disable the local admin after SSO works.

**3. A project role can deploy anywhere.**

The project's destinations are `*`.
== real
Production sync is often limited to a small group or to automation only.
== quiz
? Where are Argo CD RBAC rules defined?
+ argocd-rbac-cm
- argocd-secret
- kube-proxy
- the Git README
= The policy lives in that ConfigMap.
? Why disable the local admin?
+ Shared accounts cannot be attributed to a person
- It cannot log in anyway
- SSO needs it gone technically
- It slows syncing
= Audit needs individual identities.

@@ 7 Progressive delivery
== why
Argo CD applies manifests; it does not shift traffic gradually. Argo Rollouts adds a Rollout resource with canary and blue/green steps and can abort on metrics.

```mermaid
flowchart LR
  s1["10% new"] --> an{"analysis ok?"}
  an -- yes --> s2["50%"] --> s3["100%"]
  an -- no --> abort["back to stable"]
```
== example
```bash
$ cat rollout.yaml
strategy:
  canary:
    steps:
      - setWeight: 10
      - pause: {duration: 5m}
      - setWeight: 50
      - pause: {}
$ kubectl argo rollouts get rollout shop
$ kubectl argo rollouts promote shop
$ kubectl argo rollouts abort shop
```

The `strategy` block belongs in a Rollout's `spec`. Without a traffic router, weight is approximated by the number of pods. An empty `pause` waits for `promote`.
== fail
**1. 10% weight with 3 replicas is really one pod of three or four.**

Use a traffic router or more replicas for fine weights.

**2. The rollout is stuck paused.**

It is waiting for promotion.

**3. Analysis always passes.**

The query returns no data. Test it against a known failure.
== real
Automate abort on error rate and latency; let people decide only the unclear cases.
== quiz
? What does pause: {} do?
+ Waits until someone promotes
- Skips the step
- Pauses for one second
- Aborts
= No duration means indefinite.
? Which component does the traffic steps?
+ Argo Rollouts
- Argo CD alone
- kubelet
- Git
= It is a separate controller.

@@ 8 Disaster recovery
== why
Because applications are in Git, much of a cluster can be rebuilt. What is not in Git (secrets, cluster registrations, data volumes) needs its own backup.

```mermaid
flowchart LR
  new["new cluster"] --> install["install Argo CD"] --> restore["restore repo and cluster secrets"] --> root["apply root app"] --> sync["apps sync from Git"]
  backup["volume and database backups"] --> data["restore data"]
```
== example
```bash
$ argocd admin export -n argocd > argocd-backup.yaml
$ grep -c '^kind: Application$' argocd-backup.yaml
24
$ argocd admin import - -n argocd < argocd-backup.yaml
```

The export contains credentials; store it encrypted. It does not contain application data.
== fail
**1. Rebuild stops at missing secrets.**

They were created by hand. Manage them through a secret store.

**2. Apps come back and the database is empty.**

GitOps restores configuration, not data.

**3. Order problems: CRDs missing.**

Use sync waves or separate platform apps.
== real
Rehearse a rebuild into an empty cluster; the gaps found are the real recovery plan.
== quiz
? What does GitOps not restore?
+ Data in volumes and databases
- Deployments
- Services
- ConfigMaps in Git
= Data needs its own backups.
? Why encrypt the Argo CD export?
+ It includes credentials
- It is very large
- Argo CD requires it
- It contains logs
= Treat it like a secret.

@@ 9 Observability integration
== why
You need to know when an application drifts or fails to sync. Argo CD exposes Prometheus metrics and can send notifications on state changes.

```mermaid
flowchart LR
  argo["Argo CD metrics"] --> prom["Prometheus"] --> alert["alert: OutOfSync too long"]
  argo --> notif["notifications: chat on failed sync"]
```
== example
```bash
$ argocd app list -o wide
$ cat argo-rules.yml
groups:
- name: argocd
  rules:
  - alert: AppOutOfSync
    expr: argocd_app_info{sync_status="OutOfSync"} == 1
    for: 15m
  - alert: AppDegraded
    expr: argocd_app_info{health_status="Degraded"} == 1
    for: 10m
$ promtool check rules argo-rules.yml
  SUCCESS: 2 rules found
```
== fail
**1. No metrics scraped.**

No scrape configuration for the metrics services.

**2. Constant OutOfSync alerts.**

Fields changed by controllers. Configure ignoreDifferences.

**3. Deployments are not visible on dashboards.**

Add annotations from sync events.
== real
Alerting on "out of sync for 15 minutes" catches both failed syncs and manual changes.
== quiz
? Which metric carries sync and health status?
+ argocd_app_info
- up only
- node_load1
- kube_pod_info
= Its labels hold both states.
? Why use a for duration?
+ Short transitions should not page
- Prometheus requires it
- To sync faster
- To disable alerts
= Syncs pass through temporary states.

@@ 10 Enterprise GitOps platforms
== why
At scale the questions are structure and control: how repositories are laid out, how a change is promoted between environments, and who can approve production.

```mermaid
flowchart LR
  ci["CI builds image"] --> dev["PR: dev overlay"] --> stg["PR: staging"] --> prod["PR: prod, required approval"]
```
== example
```bash
$ tree -L 3 deploy
deploy
├── apps
│   └── shop
│       ├── base
│       └── overlays
└── clusters
    ├── prod
    └── staging
$ cat CODEOWNERS
/apps/*/overlays/prod/  @acme/release-approvers
```

Promotion is a pull request that changes a tag in the next overlay. The team name is an example.
== fail
**1. Environment branches drift apart.**

Prefer folders per environment on one branch.

**2. One huge repository slows every refresh.**

Split by team or environment.

**3. Anyone can edit the production path.**

Require code owner review on it.
== real
A "root" application that creates the others (app of apps) or ApplicationSets bootstraps a new cluster from one manifest.
== quiz
? How is a release promoted?
+ A reviewed change to the next environment's configuration
- Copying pods between clusters
- Editing live objects
- Rebuilding the image
= The same artifact, a new declaration.
? What enforces approval for production changes?
+ Code owner review and branch protection
- A naming convention only
- Sync waves
- Helm
= The Git host enforces it.
