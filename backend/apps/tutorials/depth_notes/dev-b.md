@@ argocd-gitops-zero-hero-m01-gitops-principles
== concepts
### How it works inside: render, compare, apply
One Argo CD comparison is a small pipeline. The repository server clones the repository, checks out the revision and runs whatever tool the path needs, producing plain Kubernetes objects. The application controller keeps a watch-based cache of live objects in each destination cluster, matches them to the rendered ones by group, kind, namespace and name, and diffs them. Argo CD knows which live objects belong to an application from a tracking marker it writes on them (an annotation by default in current versions). That marker is why it can tell "removed from Git" apart from "created by someone else".

Because the two sides are refreshed differently, delays have different causes. Live changes arrive through the watch almost at once. New commits are noticed by polling, roughly every three minutes by default (`timeout.reconciliation` in `argocd-cm`), or immediately when a Git webhook calls the API server.

The design choice worth thinking about is what the tracked revision points at. Tracking a branch means every merge is a deployment, which suits development. Tracking a tag or commit SHA means a deployment needs a second, deliberate change, which suits production where "merged" and "released" should be separate decisions.

A failure that follows from this model: a commit is pushed and nothing happens for several minutes. The cluster and Argo CD are healthy; the webhook is missing or rejected and polling has not come round yet. `argocd app get shop --refresh` forces a new comparison and confirms the diagnosis without syncing anything.

@@ argocd-gitops-zero-hero-m02-applications-and-projects
== concepts
### How it works: two checks before anything is applied
An Application is an ordinary custom resource, so creating one deploys nothing by itself. The application controller notices it, reads `spec.project`, and checks the source repository against the project's `sourceRepos` and the destination against its `destinations`. Only then are manifests rendered, and each rendered object is checked against the project's resource allow and deny lists. Namespaced kinds are permitted unless restricted; cluster-scoped kinds such as `ClusterRole` or `Namespace` must be listed in `clusterResourceWhitelist` for any project other than the permissive default.

A project for one team might read like this:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata: {name: payments, namespace: argocd}
spec:
  sourceRepos: ["https://github.com/acme/deploy.git"]
  destinations:
    - {server: "https://kubernetes.default.svc", namespace: "payments-*"}
  clusterResourceWhitelist: []
```

The `shop` Application in this lesson targets namespace `shop`, which this example would refuse: the pattern only admits names beginning `payments-`. That is the decision to make early, whether namespaces follow a team prefix or are listed one by one. A prefix scales without editing the project; an explicit list is stricter.

One trap concerns the `argocd` namespace. A project that allows deploying there lets its users create more Applications, including ones in the `default` project, which escapes every limit you set. Keep the control plane namespace out of team destinations.

@@ argocd-gitops-zero-hero-m03-sync-policies-and-hooks
== concepts
### How it works: ordering a sync operation
A sync builds one ordered task list from the rendered objects. Phase comes first (`PreSync`, `Sync`, `PostSync`), then wave number, then kind (namespaces before most other things), then name. The controller applies one wave, waits until the resources in it are healthy, and only then starts the next. Health is what gates progress, so a Deployment in wave 0 that never becomes ready stops wave 1 from being applied at all.

Automated sync has two limits that surprise people. It acts once per commit and parameter set: if that sync failed, it is not retried forever unless you configure `retry`. And `selfHeal` is what makes it act again when only the live state changed.

```yaml
syncPolicy:
  automated: {prune: true, selfHeal: true}
  retry:
    limit: 3
    backoff: {duration: 10s, factor: 2, maxDuration: 2m}
```

Choosing between a hook and a wave: a database migration is a hook, because it must run to completion once per sync and is not part of the running system. A ConfigMap that must exist before its Deployment is a wave, because it stays.

For a resource that must survive removal from Git, such as a PersistentVolumeClaim, annotate it with `argocd.argoproj.io/sync-options: Prune=false`. The application then reports OutOfSync, which is intended: a person decides when the data goes.

@@ argocd-gitops-zero-hero-m04-helm-and-kustomize-apps
== concepts
### How it works: the repository server renders, the controller applies
Rendering happens in the repository server, which holds no cluster credentials. For a Helm source it fetches chart dependencies and runs the equivalent of `helm template`; for Kustomize it runs `kustomize build`. The output is cached against the commit and the Application's parameters, so two syncs of the same inputs see the same manifests.

Two consequences follow. Template functions that need a live cluster, above all `lookup`, return empty results during rendering, so a chart that reads an existing Secret to avoid regenerating a password will generate a new one every time. And values have an order: the chart's own `values.yaml`, then `valueFiles` in the order listed, then inline values, then `parameters`, with later sources winning.

```yaml
source:
  repoURL: https://github.com/acme/deploy.git
  path: charts/shop
  targetRevision: main
  helm:
    valueFiles: [values.yaml, values-prod.yaml]
    parameters:
      - {name: image.tag, value: "1.5.0"}
```

Prefer committing the tag in a values file over `parameters` set with `argocd app set`. A parameter set from the CLI lives only on the Application object, so Git no longer describes what runs, and a rebuild from Git silently deploys the old tag.

When the render itself fails, the application shows `ComparisonError`. Run the same `helm template` or `kustomize build` locally to get the line number.

@@ argocd-gitops-zero-hero-m05-multi-cluster-management
== concepts
### How it works: one controller, many API servers
`argocd cluster add` creates a service account in the target cluster, then stores its token and the API address in a Secret in the `argocd` namespace labelled `argocd.argoproj.io/secret-type: cluster`. The application controller keeps a watch cache for every registered cluster, so memory grows with the number of objects watched, not with the number of applications. When one controller is not enough, the controller StatefulSet is scaled and clusters are divided into shards; one cluster is handled by one shard.

The ApplicationSet controller is separate. It only writes Application objects: generators produce parameters, the template is filled, and the normal controller does the deploying. Labels for the cluster generator are read from those cluster Secrets.

A safety setting worth knowing before the first production ApplicationSet:

```yaml
spec:
  syncPolicy:
    preserveResourcesOnDeletion: true
```

With it, deleting a generated Application (because a label was removed or the generator returned nothing) leaves the deployed workloads in place instead of cascading the delete. The trade-off is that real decommissioning then needs a manual clean-up.

A typical failure with many clusters: one region is unreachable and its applications show `Unknown`. Other clusters keep syncing. Check `argocd cluster list` for the connection state; common causes are an expired or rotated credential, a firewall change between the Argo CD cluster and that API server, or a changed API server certificate.

@@ argocd-gitops-zero-hero-m06-sso-and-rbac
== concepts
### How it works: from token to permission
After login, the API server holds a JWT. On every request it takes the subject and the claims named in `scopes` (groups by default), and evaluates the policy in `argocd-rbac-cm`. A request is allowed if some `p` rule reached through those subjects allows it, and an explicit `deny` wins over any allow. `policy.default` is added for everyone who authenticates, so it cannot be taken away by a deny rule on one group. Keep it minimal.

RBAC here protects Argo CD's own API. It does not restrict someone with `kubectl` access to the cluster, and anyone who can edit the Application objects or the `argocd-rbac-cm` ConfigMap directly bypasses it. Kubernetes RBAC on the `argocd` namespace is therefore part of the same design.

Direct OIDC is configured in `argocd-cm`:

```yaml
data:
  url: https://argocd.example.com
  oidc.config: |
    name: Company SSO
    issuer: https://idp.example.com
    clientID: argocd
    clientSecret: $oidc.clientSecret
    requestedScopes: ["openid", "profile", "email", "groups"]
```

The `$oidc.clientSecret` form reads the value from `argocd-secret`, keeping it out of the ConfigMap. The redirect URI registered at the provider is `url` followed by `/auth/callback`; a mismatch there is the usual reason login fails before any RBAC is consulted. You can test a policy file offline with `argocd admin settings rbac can`.

@@ argocd-gitops-zero-hero-m07-progressive-delivery
== concepts
### How it works inside a canary
The Rollouts controller keeps two ReplicaSets, stable and canary, and moves replicas between them as steps advance. Without a traffic router, both sit behind the same Service and the share of traffic follows the share of pods. With a router (an ingress controller, Gateway or mesh), there are two Services and the controller edits the router's weights, so 5% of traffic is possible with any replica count.

An analysis ties the steps to evidence:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata: {name: error-rate}
spec:
  metrics:
    - name: error-rate
      interval: 1m
      count: 5
      failureLimit: 1
      successCondition: result[0] < 0.01
      provider:
        prometheus:
          address: http://prometheus.monitoring:9090
          query: |
            sum(rate(http_requests_total{app="shop",code=~"5.."}[2m]))
            / sum(rate(http_requests_total{app="shop"}[2m]))
```

The query above measures all pods, stable and canary together, so a bad canary at 5% is diluted twentyfold and passes. Add a label that selects only canary pods (Rollouts can pass the pod template hash as an argument). That is the most common reason an analysis "works" and still lets a bad release through.

An abort returns traffic to stable but leaves the Rollout marked Degraded and Git still declaring the bad version. Revert the commit as well, or the next retry rolls out the same image.

@@ argocd-gitops-zero-hero-m08-disaster-recovery
== concepts
### How it works: where Argo CD keeps its state
Argo CD has no database of its own. Applications, ApplicationSets and projects are custom resources; repository and cluster credentials are labelled Secrets; settings are ConfigMaps. All of it lives in the Kubernetes API of the cluster running Argo CD. The bundled Redis is only a cache and can be lost without loss of information, at the cost of a slow period while manifests are rendered again.

That gives two recovery routes. One is restoring those objects from an export or a cluster backup. The other is rebuilding from Git, with one hand-applied root Application:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: root, namespace: argocd}
spec:
  project: default
  source: {repoURL: "https://github.com/acme/deploy.git", path: clusters/prod, targetRevision: main}
  destination: {server: "https://kubernetes.default.svc", namespace: argocd}
  syncPolicy: {automated: {}}
```

The second route is better because it is exercised every day, but it only covers what was committed. Anything created through the UI is missing from it.

A dangerous moment during recovery: two Argo CD instances, old and rebuilt, both managing the same destination cluster with self-heal on. If they track different revisions they overwrite each other continuously. Before starting the new one, scale the old application controller to zero, or be certain the old cluster is really gone.

@@ argocd-gitops-zero-hero-m09-observability-integration
== concepts
### How it works: three sources of signal
Each component reports on its own work. The application controller exposes application state (`argocd_app_info`, `argocd_app_sync_total`) and how long comparisons take (`argocd_app_reconcile`). The repository server reports Git requests, so a slow or failing Git host shows there first. The API server reports request traffic and login activity. A dashboard built only on `argocd_app_info` tells you that something is stale but not why.

Notifications are a separate path inside Argo CD: a trigger evaluates the Application object and a template formats the message. A subscription is one annotation:

```yaml
metadata:
  annotations:
    notifications.argoproj.io/subscribe.on-sync-failed.slack: payments-deploys
```

This needs the trigger, template and Slack service defined in `argocd-notifications-cm`; the annotation alone sends nothing and reports no error on the Application. Read the notifications controller log when a message does not arrive.

Which to use: Prometheus alerts for conditions that persist (out of sync for 15 minutes, degraded for 10) and need on-call routing, notifications for events the deploying team wants to hear about once (this sync failed). Using notifications for persistent conditions gives one message that is easy to miss and never repeats.

A worked check of the alert itself: change a label by hand on a staging Deployment that Git also sets, with self-heal off, and time how long the OutOfSync alert takes to reach the channel. It should be the 15 minute `for` period plus scrape and grouping delays. If nothing arrives, follow the chain: is the metric present in Prometheus, is the rule pending, did Alertmanager receive it?

@@ argocd-gitops-zero-hero-m10-enterprise-gitops-platforms
== concepts
### Anatomy of a shared platform
A shared GitOps platform usually separates three things that change at different speeds. Application repositories hold source code and are owned by developers. A deployment repository holds the environment declarations and is what Argo CD reads. A platform directory or repository holds what every cluster needs (ingress, monitoring, policy, projects) and is owned by the platform team.

Promotion moves an identity, not a rebuild. Pinning the image by digest makes that literal:

```yaml
# apps/shop/overlays/prod/kustomization.yaml
resources: [../../base]
images:
  - name: registry.example.com/shop
    digest: sha256:0000000000000000000000000000000000000000000000000000000000000000
```

(The digest is a placeholder.) A tag can be pushed again with different content; a digest cannot, so what was tested in staging is byte for byte what reaches production.

A decision to make explicitly is where approval lives. Approval on the pull request, enforced by branch protection, is recorded in Git next to the change. A manual sync button adds a second gate but leaves production drifting from the main branch for as long as nobody presses it, and two queued changes then deploy together.

A common failure at scale is slow reconciliation of a single large repository: every commit invalidates cached manifests for all applications in it. The `argocd.argoproj.io/manifest-generate-paths` annotation tells Argo CD which paths affect an application, so unrelated commits are skipped.

@@ devops-engineering-zero-hero-m01-devops-culture-and-dora-metrics
== concepts
### How it works: where the DORA numbers come from
Each measure is computed by joining events that already exist. Change lead time joins a commit's timestamp to the production deployment that first contained it. Deployment frequency counts those deployments. Change fail rate needs a rule for marking a deployment as failed (rolled back, hotfixed or linked to an incident), and recovery time runs from the failed deployment until service is restored. The hard part is not arithmetic but the definitions: if one team counts a configuration change as a deployment and another does not, their numbers cannot be compared.

Write the definitions down before collecting anything. Which pipeline job means "in production"? Does a feature flag flip count? Who marks a failure, and by when? Use the median for durations, because one change that waited three weeks would dominate a mean.

A worked decision: a team sees a lead time of five days. Splitting it into stages shows two hours of build and test, four days waiting for review and one day waiting for a weekly release window. Buying faster build runners would improve almost nothing. Agreeing a same-day review expectation and releasing on every merge attacks most of the five days.

A common failure is a flattering number with no improvement: frequency rises because the pipeline now deploys each microservice separately, while users receive changes no sooner. Check that lead time moved too, and that the unit being counted stayed the same.

@@ devops-engineering-zero-hero-m02-version-control-workflows
== concepts
### How it works: merge bases and why age hurts
A Git branch is only a movable pointer to a commit. When you merge, Git finds the merge base (the most recent common ancestor) and compares each side against it. Where only one side changed a region, that change is taken. Where both changed the same or adjacent lines, you get a conflict. The longer a branch lives, the older the merge base, the more both sides have changed, and the less either author remembers why.

A clean merge is not proof of correctness. If one branch renames a function and another adds a new call to the old name in a different file, Git merges both without complaint and the build breaks on main. The defence is to test the merged result, not the branch: require branches to be up to date before merging, or use a merge queue that builds each change on top of those ahead of it.

Release branches bring a second decision, the direction of fixes:

```bash
$ git switch release/2.x
$ git cherry-pick -x 4f2a9c1
$ git log -1 --format=%B
```

The `-x` option appends "(cherry picked from commit ...)" to the message, so someone can later tell which fixes a release already carries. Use it when the original commit is on a public branch that others can look up. If the cherry-pick conflicts, resolve the files, `git add` them and run `git cherry-pick --continue`, or `--abort` to return to where you started.

@@ devops-engineering-zero-hero-m03-build-pipelines-and-artifact-stores
== concepts
### How it works: identity from commit to registry
A pipeline run starts on an agent with a clean workspace, checks out one commit, resolves dependencies, builds, and uploads the result. A container registry stores an image as a manifest that lists layer blobs, each addressed by the SHA-256 of its content. The manifest's own hash is the image digest. A tag is just a name pointing at a digest, and unless the registry enforces tag immutability it can be moved.

That is why "build once, promote many" matters. If staging and production each run their own build from the same commit, a base image or an unpinned dependency can change between the two runs, and production then receives something never tested.

Deploy by digest to remove the ambiguity:

```bash
$ docker buildx imagetools inspect registry.example.com/shop:7e3b1a2c9f10
$ kubectl set image deploy/shop shop=registry.example.com/shop@sha256:<digest from above>
```

Configuration that differs per environment (URLs, feature flags, credentials) must then be supplied at run time, not baked in at build time. A front-end bundle that compiles the API address into its JavaScript is the usual case that forces a rebuild per environment.

A failure to plan for: the retention job deletes an image that production still runs. Nothing breaks until a node is replaced and tries to pull it, then pods fail with `ImagePullBackOff`. Exclude deployed and recently released digests from clean-up.

@@ devops-engineering-zero-hero-m04-infrastructure-as-code-foundations
== concepts
### How it works inside a plan
Terraform reads the configuration and builds a dependency graph from the references between resources. It loads the state, asks each provider for the current values of the recorded objects (the refresh), then compares three things: configuration, state and reality. The result is a set of create, update, replace and destroy actions, applied in graph order with independent resources in parallel. Resources that exist in the cloud but not in state are invisible to the plan.

Addresses matter because state is keyed by them. Using `count` over a list means removing the first item renumbers the rest, and the plan proposes replacing them. `for_each` over a map or set keys each instance by name instead:

```hcl
resource "local_file" "env" {
  for_each = toset(["dev", "staging", "prod"])
  filename = "${path.module}/${each.key}.txt"
  content  = each.key
}
```

Renaming a resource has the same hazard: without telling Terraform, it destroys the old address and creates the new one. A `moved` block records the rename so the object stays.

```hcl
moved {
  from = local_file.motd
  to   = local_file.message
}
```

To adopt something created by hand, use an `import` block or `terraform import`, then run a plan and edit the configuration until it shows no changes. Only then is the resource truly under management.

@@ devops-engineering-zero-hero-m05-configuration-management
== concepts
### How it works inside an Ansible run
Ansible is agentless. For each task the control node connects to the managed host (SSH by default), copies a small module program, runs it with Python there and reads back a JSON result saying whether anything changed. By default it runs one task across all targeted hosts, up to the fork limit (5 by default), before starting the next. A host that fails drops out of the rest of the play.

Handlers are how a change triggers a restart exactly once. A task with `notify` queues the handler only if it reported a change, and queued handlers run after the tasks of the play:

```yaml
    - ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: '^#?PasswordAuthentication'
        line: PasswordAuthentication no
        validate: /usr/sbin/sshd -t -f %s
      notify: reload ssh
  handlers:
    - name: reload ssh
      ansible.builtin.service: {name: ssh, state: reloaded}
```

The service is called `ssh` on Debian and Ubuntu and `sshd` on Red Hat family systems. Also check `/etc/ssh/sshd_config.d/`: OpenSSH uses the first value it reads, so an included file can override the line you edited.

A subtle failure: a task fails after another has notified a handler, the play stops for that host and the handler never runs. The next run reports no change, so nothing reloads. `--force-handlers` avoids it.

@@ devops-engineering-zero-hero-m06-containerization-and-orchestration
== concepts
### How it works: from image to running pod
A container is an ordinary Linux process with its view restricted: namespaces give it its own process list, network and mounts, and cgroups limit its CPU and memory. The image supplies the read-only file layers, and a thin writable layer on top disappears with the container. That is why data you care about belongs on a volume.

In Kubernetes, `kubectl create deployment` only writes an object. The Deployment controller creates a ReplicaSet, the ReplicaSet controller creates pods, the scheduler picks a node with enough requested resources, and the kubelet there asks the container runtime to pull and start the image. When something is stuck, the object where the chain stopped tells you which stage to read.

Requests and limits are the first production decision. The request is what the scheduler reserves; the limit is what the kernel enforces.

```yaml
resources:
  requests: {cpu: 200m, memory: 256Mi}
  limits: {memory: 256Mi}
```

Exceeding a memory limit gets the container killed (`OOMKilled`, exit code 137) and restarted. Exceeding a CPU limit only throttles it, which shows up as latency with no error, so many teams set CPU requests but no CPU limit. A pod stuck `Pending` with `Insufficient cpu` in its events means requests add up to more than any node has free, even if actual usage is low.

@@ devops-engineering-zero-hero-m07-observability-driven-operations
== concepts
### How it works: the path of a signal
Metrics are usually counters and histograms kept in the service's memory and scraped periodically, so their cost stays flat as traffic grows. Logs are written per event, so their volume grows with traffic. Traces record spans that share a trace ID passed between services in a request header, and are normally sampled. Together the usual investigation goes from a metric that says something is wrong, to a trace that says where, to logs that say why.

A release check only works if it can separate the new version from the old. Put a version label on metrics and compare like with like:

```bash
$ promtool query instant http://prometheus:9090 'sum by (version) (rate(http_requests_total{job="shop",code=~"5.."}[5m])) / sum by (version) (rate(http_requests_total{job="shop"}[5m]))'
```

Choose the window with care. A 5 minute rate read 30 seconds after deployment still mostly describes the old version, so the check passes before the new code has taken meaningful traffic. Wait at least one full window, and require a minimum number of requests; with 20 requests, one error is already 5%.

One failure that hides well: a service returns HTTP 200 with an error in the body. Error-rate checks stay green while users fail. Count business outcomes, such as completed orders, next to status codes.

@@ devops-engineering-zero-hero-m08-incident-response-and-sre-practices
== concepts
### How it works: burning an error budget
An SLO turns into numbers you can act on. At 99.9% over 30 days the budget is 0.1% of requests. Burn rate is how fast it is being consumed relative to plan: an error ratio of 0.1% is a burn rate of 1 and lasts the whole window; a ratio of 1.44% is a burn rate of 14.4 and would consume 2% of the month's budget in one hour. Alerting on burn rate over both a long and a short window pages quickly for severe problems and stops paging soon after recovery.

The response itself has a fixed order: acknowledge, assess impact, declare severity and assign roles, mitigate, then diagnose. Mitigation comes before root cause. In the timeline above, rolling back at 10:09 did not require knowing which line of 1.4.0 was wrong.

A decision to make in advance is when rollback is not safe. If the release included a database migration that removed or rewrote data, returning to 1.3.2 may make things worse. Releasing schema changes separately, in backward-compatible steps, keeps rollback available.

A frequent failure is several responders changing things at once, so nobody can tell which action helped or hurt. The commander approves each change, one at a time, and it goes in the timeline with its effect.

@@ devops-engineering-zero-hero-m09-platform-engineering-and-idp
== concepts
### Anatomy of an internal platform
Most platforms have the same layers, whatever the products. An interface where developers ask for things (a portal, a CLI or a file in Git). An orchestration layer that turns the request into actions (templates, pipelines, controllers). The capabilities underneath (clusters, databases, secrets, monitoring). And a catalogue that records what was created and who owns it.

The interface should ask for intent, not implementation. `exposure: internal` is a good field because the platform can change how it achieves that (a network policy today, a mesh rule tomorrow) without any team editing its file. A field such as `ingressClassName` leaks the implementation and freezes it.

The main design decision is what happens after creation. A scaffolding template copies files into a new repository once; improvements to the template never reach existing services. A referenced building block (a shared workflow, a versioned module or a library chart) can be upgraded centrally, at the price of needing versions and a migration path. Use copying for code teams will own and change, and references for things the platform must keep patching.

A typical failure is a catalogue that was accurate on launch day. Ownership fields rot after reorganisations and the incident responder pages a team that no longer exists. Keep the owner in a file in the service's own repository, ingest it automatically and fail a check when the named team is not real.

@@ devops-engineering-zero-hero-m10-enterprise-release-governance
== concepts
### How it works: a chain of evidence
Each link records the digest or commit of the one before. Branch protection records who approved which commit. The build records that it produced a given image digest from that commit, ideally as a signed provenance attestation. Test and scan results are attached to the same digest. At deployment, an admission or pipeline gate verifies the signature and required attestations and refuses anything else. The audit record is then a query rather than a reconstruction.

Verifying who signed matters as much as that something is signed. With key-pair signing the question is who can use the private key; if any pipeline job can read it, a signature proves little. Keep it in a KMS, or use identity-based signing where the verifier checks which workflow signed:

```bash
$ cosign verify \
    --certificate-identity-regexp '^https://github.com/acme/shop/' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    registry.example.com/shop@sha256:<digest>
```

A risk-based rule keeps governance from slowing everything: a change that passes all checks and touches only one stateless service deploys on one peer review; a schema migration or a permission change also needs a named second approver.

The classic gap is the side door. The pipeline is well governed, but several engineers still hold production credentials and can apply changes by hand. Remove standing access, make emergency access temporary and logged, and compare what runs against what was released.

@@ fde-zero-hero-m01-discovery-finding-the-real-problem
== concepts
### Anatomy of a discovery finding
A useful finding has four parts that can each be checked: who does the task, how often it happens, what it costs each time, and where the time or error actually arises. "Billing tickets take seven days" covers only the third. Watching someone work a ticket shows the fourth: perhaps five of the seven days are spent waiting for a spreadsheet from another department, and the reply takes ten minutes. A model that drafts replies would then speed up the part that was never slow.

Multiply before choosing. Forty tickets a week at twenty minutes of hands-on work is about thirteen hours a week; that bounds what automating the work can save, whatever the demo looks like. Waiting time is a different prize, measured in customer delay rather than staff hours, so say which one you are targeting.

A worked decision: two candidate slices exist. Automating reply drafting touches every ticket and saves minutes each. Fetching the needed spreadsheet automatically touches only billing tickets and removes days. If the sponsor's outcome is resolution time, take the second, and write down that drafting is excluded for now.

A failure to expect: the sample export was filtered by the person who sent it. It shows only closed tickets from a quiet month, so the baseline looks healthy. Ask how the file was produced, request a full period including open items, and compare its row count with the number the daily users would estimate.

@@ fde-zero-hero-m02-data-contracts
== concepts
### How it works: validation at the boundary
A contract check sits between receiving data and using it, and runs in layers. File level first: did it arrive, is it non-empty, is the encoding right, does the header match. Then row level: required fields, types, formats and allowed values. Then batch level: duplicates, referential links and volume compared with recent history. The layers have different consequences. A bad row can be set aside; a wrong header means every row is suspect.

The decision that needs the customer is what to do with a partly bad batch. Loading the good rows keeps reports current but makes totals incomplete; rejecting the whole batch keeps totals consistent but leaves everything stale. Agree a threshold, for example load if under 1% of rows are rejected and stop otherwise, and record who decides.

Contracts change, so version them. Adding an optional column is compatible. Renaming a column, tightening a type or changing units is breaking, and needs both sides to accept two versions for a while. A unit change is the dangerous one: amounts switching from cents to whole currency still pass every type check, and only a range or volume-of-money check catches it.

A second encoding failure worth knowing: a spreadsheet export starts with a byte order mark, so the first header reads as `\ufeffaccount_id` and every row fails with a missing key. Opening the file with `encoding="utf-8-sig"` strips the mark.

@@ fde-zero-hero-m03-reconciliation-and-safe-loading
== concepts
### How it works inside an upsert
An upsert relies on a unique constraint. The database tries the insert; when it would violate that constraint, it runs the update instead. Without a unique index on the business key there is nothing to conflict with, and every rerun appends. Choosing the key is therefore the design step: it must identify the same real-world thing across systems and never be reassigned. A surrogate ID generated during loading cannot do this, because a rerun generates a new one.

Upsert does not remove rows that disappeared from the source. If the source can delete or cancel records, either receive an explicit deletion marker, or replace a whole period inside one transaction:

```sql
BEGIN;
DELETE FROM payments WHERE paid_on >= '2026-03-01' AND paid_on < '2026-04-01';
INSERT INTO payments SELECT * FROM staging_payments;
COMMIT;
```

(This assumes a `paid_on` column.) Readers see either the old month or the new one, never a half. The danger is an empty staging table, which deletes the month and inserts nothing, so check the staging count before running it.

When counts match and sums do not, narrow by bisection: compare sums per day, then per account within the bad day. When sums match and counts differ, look for zero-value or duplicate-key rows. Run both comparisons against the same point in time, or a live source will always appear to disagree.

@@ fde-zero-hero-m04-integrating-with-fragile-services
== concepts
### How it works: what a failed call tells you
The important distinction is whether the server could have acted. A refused connection means the request never arrived, so retrying is safe. A 429 means it was rejected before processing. A read timeout after sending means unknown: the work may be done, half done or not started. For reads that does not matter; for writes it decides everything.

An idempotency key settles it, if the API supports one. The client generates one identifier per logical operation, sends it with every attempt, and the server returns the first result for repeats. Generate the key before the retry loop; a new key per attempt defeats the purpose.

A circuit breaker is the next layer. After a run of failures it stops calling for a period, then lets a single trial request through, and resumes only if that succeeds. It protects the other system and stops your job spending an hour waiting on timeouts.

Budget retries across layers. If your client tries four times, and the library under it tries three, and the scheduler reruns the job three times, one record can produce 36 requests against a struggling service. Retry in one place and let the others fail fast.

A related failure is pagination during a backfill: offset-based pages shift when records are inserted while you read, so items are skipped or repeated. Prefer cursor pagination, and reconcile counts afterwards.

@@ fde-zero-hero-m05-release-gates-and-evaluation
== concepts
### How it works: from cases to a verdict
An evaluation run has three parts: a fixed set of cases with expected properties, a runner that sends each through the exact build being released, and graders that score the outputs. Graders differ in trustworthiness. Exact match and schema checks are deterministic. A rule such as "cites a document the user may read" is reliable if the data is. A model used as a judge is convenient but has its own error rate, so spot-check it against human labels before letting it block anything.

Small sets give coarse answers. With 100 cases, 90 correct and 87 correct may be the same system on a different day when outputs vary between runs. Run repeatedly, and look at which cases flipped instead of only the total.

Keep the cases used for tuning separate from the cases used for the gate. A prompt adjusted until the gate set passes has learned the gate, and the score stops predicting behaviour on new input.

A worked decision: the new version raises accuracy from 90 to 94 and p95 latency from 2.1 to 3.4 seconds, over a 3 second limit. It does not ship as is. Either make it faster, or renegotiate the limit with the customer owner before the next run, not during the sign-off meeting.

A failure to watch for: the gate passes in the pipeline and fails in production because the pipeline used a test index, a different model version or an administrator account that bypassed access control. Record those inputs in `run.json`.

@@ fde-zero-hero-m06-operating-and-handing-over
== concepts
### Anatomy of a runbook entry
A runbook entry is used by someone tired who has not seen the system before. Give it the alert name, what users are experiencing, the check that confirms the problem, the steps in order with expected results, the point at which to stop and escalate, and how to know it is fixed. Commands should be copyable and say which host or environment they run against.

For the stale data alert above, an entry would run `./health.sh`, inspect the load job's last log, state whether rerunning is safe (it is, because the load upserts on a key), and name the producer contact if no new file arrived.

A scheduled health check closes the gap between a runbook and an alert:

```bash
$ crontab -l | grep health
*/15 * * * * /opt/shop/health.sh >>/var/log/shop-health.log 2>&1 || /opt/shop/notify.sh "health check failed"
```

`notify.sh` stands for whatever paging or mail hook the customer uses. Cron runs with a minimal environment and a different working directory, so a script that works in your shell can fail there; use absolute paths, including for the database file, or it will silently create an empty `wh.db` elsewhere.

One handover decision is easy to postpone: who upgrades dependencies and renews certificates after you leave. Write an owner and a date against each, because nothing fails on the day of handover and everything fails months later.

@@ github-actions-zero-hero-m01-repositories-branches-and-protection-rul
== concepts
### How it works: what is checked at merge and push time
Protection is enforced by GitHub when a ref is about to move, not by your local Git. For a push or merge, GitHub collects every rule that targets that branch, both classic protection and any active rulesets, and all of them must be satisfied. Where two rulesets set the same kind of rule differently, the stricter one applies, so adding a lenient ruleset never weakens an existing requirement.

Status checks are attached to commits, not to pull requests. A new push creates a new head commit with no results yet, which is why the merge button turns grey again. "Require branches to be up to date" goes further and asks that the head commit already contains the current base.

That option has a cost. With ten open pull requests, every merge makes the other nine stale, and each must update and rerun CI. A busy repository trades that for a merge queue, where the combination is tested once, in order. When using a queue, the workflow that provides a required check must also trigger on `merge_group`, or queued entries wait for a result that never arrives.

```yaml
on:
  pull_request:
  merge_group:
```

A second decision is what to require. Requiring every job by name means renaming a job blocks all merges until the rule is edited. A single final job that `needs` the others and runs with `if: always()`, failing when any of them failed or was cancelled, gives one stable name to require.

@@ github-actions-zero-hero-m02-pull-requests-and-code-review
== concepts
### How it works inside a pull request
A pull request is not a branch; it is a request to merge one ref (the head) into another (the base). GitHub shows the difference from their merge base to the head, so commits that reached the base after you branched do not appear as your changes. For `pull_request` workflows GitHub builds a temporary merge commit of head and base, and CI tests that, not your branch tip alone. If the two conflict, the merge commit cannot be created and those workflows do not run at all.

The merge method changes what history keeps. Squash gives one commit that can be reverted in one step, but the branch's commits are not in main, so a second branch built on top of the first will appear to repeat them and often conflicts. After a squash, rebase the stacked branch with `git rebase --onto origin/main old-base-branch`, run while `old-base-branch` still exists locally.
== walkthrough
### Worked example: what will this pull request merge?
Illustrative output (not captured from a live system):

```bash
$ gh pr view 214 --json mergeable,mergeStateStatus,reviewDecision
{"mergeStateStatus":"BLOCKED","mergeable":"MERGEABLE","reviewDecision":"CHANGES_REQUESTED"}
$ git fetch origin && git log --oneline origin/main..HEAD
8c21d07 Add test for negative totals
4be9a10 Round totals to cents
```

`mergeable` answers only whether Git can combine the two without conflict. `mergeStateStatus` is `BLOCKED` because a rule is unmet, here the requested changes. The log lists the commits a merge would bring.
== pitfalls
### Troubleshooting: approved but still not mergeable
Symptom: the pull request has an approval and green checks, yet merging is refused. Common causes are a change request from another reviewer that is still standing, unresolved conversations where the rule requires resolution, an approval from someone without write access, which does not count, or a required code owner who has not approved. Ask the blocking reviewer to re-review rather than dismissing the review, and read the merge box, which names the unmet rule.

@@ github-actions-zero-hero-m03-github-actions-workflow-syntax
== concepts
### How it works inside a workflow run
When an event arrives, GitHub reads the workflow files from the ref associated with that event and creates a run. It evaluates each job's `needs` and `if` before any runner is involved, then queues the job for a runner matching `runs-on`. Expressions written as `${{ }}` are substituted into the text before the step's shell ever starts. That substitution is why an untrusted title placed directly in `run` can become shell code, while the same value passed through `env` stays data:

```yaml
- run: echo "Title is $PR_TITLE"
  env:
    PR_TITLE: ${{ github.event.pull_request.title }}
```

Each `run` step is a new shell process, but all steps of one job share a filesystem. Different jobs usually run on different machines, so files must travel as artifacts and small values as job outputs:

```yaml
jobs:
  version:
    runs-on: ubuntu-latest
    outputs:
      tag: ${{ steps.v.outputs.tag }}
    steps:
      - id: v
        run: echo "tag=v1.4.0" >> "$GITHUB_OUTPUT"
  use:
    needs: version
    runs-on: ubuntu-latest
    steps:
      - run: echo "${{ needs.version.outputs.tag }}"
```

A frequent surprise: a job that `needs` a skipped job is skipped too, because the implicit condition is `success()`. Add an explicit `if` with `!cancelled()` and check `needs.<job>.result` when it should run anyway.

To debug an expression, print the context to the log with `toJSON`, passed through `env`, for example `CTX: ${{ toJSON(github.event.pull_request.labels) }}`. Do not dump the whole `secrets` or `github` context into logs.

@@ github-actions-zero-hero-m04-runners-secrets-and-environments
== concepts
### How it works: how a job gets a runner and its secrets
A self-hosted runner is a program that connects out to GitHub and waits for work, so no inbound port is needed. When a job is queued, GitHub offers it to an idle runner carrying all the requested labels. If the job names an environment, its protection rules are evaluated first; only after they pass are that environment's secrets sent to the runner.

Secrets reach a step only when you map them into `env` or `with`. Masking replaces the exact secret string in logs, so a transformed copy (base64, or one field cut out of a JSON secret) prints in the clear. Store each sensitive value as its own secret.

The hosted or self-hosted decision is mostly about what persists. A hosted runner is discarded after the job. A self-hosted one keeps files, container images and whatever a previous job changed, which speeds builds and also lets one job influence the next. Registering with `--ephemeral` makes the runner take exactly one job:

```bash
$ ./config.sh --url https://github.com/acme/shop --token <registration-token> --ephemeral --labels deploy
```

The registration token is short-lived and comes from the repository's runner settings or API. Something must then create a fresh machine or container for the next job; restarting the runner on the same dirty disk gains little.

A job queued on `runs-on: [self-hosted, deploy, gpu]` waits indefinitely from your point of view if no runner has all three labels, even with idle runners holding two of them.

@@ github-actions-zero-hero-m05-reusable-workflows-and-composites
== concepts
### How it works: two different kinds of inclusion
A reusable workflow is expanded into real jobs in the caller's run. Each has its own `runs-on`, its own runner and its own logs, and the caller cannot add steps to them. A composite action is unpacked into the current job: its steps share that job's runner, workspace and environment, and the log shows them nested under one step.

That difference drives the choice. Share a reusable workflow when the organisation wants to control the whole job, for example a deployment that must always name a protected environment. Share a composite action when teams need their own job but the same setup steps.

Contexts do not flow as people expect. A called workflow does not receive the caller's workflow-level `env` variables, and its `GITHUB_TOKEN` permissions can be kept or reduced but never raised above the caller's. So a shared deploy workflow that needs `id-token: write` fails unless the caller grants it:

```yaml
jobs:
  deploy:
    permissions: {id-token: write, contents: read}
    uses: acme/ci/.github/workflows/deploy.yml@v1
    with: {environment: production}
```

(This assumes the called workflow declares an `environment` input.) `secrets: inherit` is convenient but hands every secret the caller can see to the called workflow. Naming the secrets individually keeps the contract visible in review.

A release hazard: moving the `v1` tag changes behaviour for every caller at once. Publish breaking changes as `v2`, and pin a commit SHA where reproducibility matters more than automatic fixes.

@@ github-actions-zero-hero-m06-matrix-builds-and-caching
== concepts
### How it works inside matrix and cache
A matrix is expanded before anything runs: the lists are multiplied, `exclude` removes combinations, then `include` adds values or extra entries. Three operating systems and four versions make twelve jobs, each billed separately, and one matrix can generate at most 256. `max-parallel` limits how many run at once, useful when they share a test database.

```yaml
strategy:
  fail-fast: false
  matrix:
    os: [ubuntu-latest, windows-latest]
    node: [20, 22]
    exclude:
      - {os: windows-latest, node: 20}
```

That yields three jobs. The cache works in two phases: the restore step runs where you place it, and the save happens in a post step after the job, only if the key did not already match exactly and, by default, only when the job succeeded.

The order of steps in the lesson's example matters less than what is cached. `~/.npm` holds downloaded packages, so `npm ci` still installs them but skips the network. Caching `node_modules` skips more work, but `npm ci` deletes that directory first, which throws the restored copy away.

A subtle failure: with `restore-keys`, each partial hit restores the old contents, adds new packages and saves them under the new key, so the cache only grows. When it becomes slower than a clean download, change the prefix (`npm-v2-`) to start again.

@@ github-actions-zero-hero-m07-oidc-to-cloud-deployments
== concepts
### How it works inside the exchange
With `id-token: write`, the runner receives a request URL and a request token. The cloud login action uses them to ask GitHub for a signed JWT, then presents that JWT to the cloud's token service. The cloud fetches the issuer's public keys, verifies the signature and expiry, and compares claims such as `aud` and `sub` with the role's trust policy. Only the trust policy decides who may assume the role; the role's permission policy then decides what it can do.

Before using it on AWS, the account needs an IAM OIDC identity provider for `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com`. Verify the result from inside the job:

Illustrative output (not captured from a live system):

```bash
$ aws sts get-caller-identity --query Arn --output text
arn:aws:sts::123456789012:assumed-role/deploy/GitHubActions
```

Choosing the subject is the real design decision. `...:environment:production` ties deployment rights to the environment, so its reviewers and branch limits protect the cloud role too. `...:ref:refs/heads/main` ties them to a branch and needs no environment. `repo:acme/shop:*` lets any branch and any pull request workflow in that repository that can request a token assume the role.

When the condition does not match, do not guess. Print the claims of a test token in a throwaway workflow (never the token itself), or read the failed `AssumeRoleWithWebIdentity` event in CloudTrail, which records the subject that was presented.

@@ github-actions-zero-hero-m08-security:-dependabot-and-code-scanning
== concepts
### How it works: two different scanners
Dependabot does not read your code. It reads manifests and lock files into the dependency graph and matches package versions against the GitHub Advisory Database. It therefore reports a vulnerable library even if you never call the affected function, and says nothing about a flaw you wrote yourself.

CodeQL does the opposite. It builds a database from your source (compiled languages need the build to be observed or analysed) and runs queries that follow data from a source, such as a request parameter, to a sink, such as a SQL call. A minimal advanced setup is:

```yaml
permissions: {contents: read, security-events: write}
steps:
  - uses: actions/checkout@v4
  - uses: github/codeql-action/init@v3
    with: {languages: python}
  - uses: github/codeql-action/analyze@v3
```

Default setup in the repository settings does this without a workflow file and is the better start unless you need custom queries or build steps.

A worked triage: a critical alert in a test-only package and a medium one in the web framework that parses every request. Severity alone says the first; exposure says the second. Record why the other is deferred.

A failure to watch for: code scanning is green because it analysed nothing useful. A compiled project whose modules were not built, or a language left out of the list, produces no alerts. Check the tool status page for the files and languages actually scanned.

@@ github-actions-zero-hero-m09-monorepo-and-release-automation
== concepts
### How it works: filters and concurrency
Path filters are evaluated by GitHub against the changed files before a run is created. When nothing matches, no run exists at all, which is different from a skipped job: a required check from that workflow stays pending. A skipped job inside a workflow that did start reports success to protection rules. That is the reason for a change-detection job that always runs:

```yaml
jobs:
  changes:
    runs-on: ubuntu-latest
    outputs:
      api: ${{ steps.f.outputs.api }}
    steps:
      - uses: actions/checkout@v4
        with: {fetch-depth: 0}
      - id: f
        env: {BASE: "${{ github.event.pull_request.base.sha }}"}
        run: |
          if git diff --quiet "$BASE"...HEAD -- api shared; then echo api=false; else echo api=true; fi >> "$GITHUB_OUTPUT"
  api:
    needs: changes
    if: needs.changes.outputs.api == 'true'
    runs-on: ubuntu-latest
    steps:
      - run: echo "test api"
```

This version is for `pull_request` events. The full history fetch is needed because a shallow clone has no base commit to compare with.

For releases, add `concurrency: {group: release, cancel-in-progress: false}` so a running release is not cancelled half way. By default only one further run waits in the group, and a newer one replaces that pending run, so tagging three versions quickly can leave the middle one unreleased.

A decision about versions: one tag for the whole repository is simple and forces unrelated projects to release together. Prefixed tags such as `api-v1.4.0` with a filter of `api-v*` let each project release on its own schedule, at the cost of release notes that may mention other projects' pull requests. Choose prefixed tags when teams deploy independently, and keep the filter and the job that publishes side by side.

@@ github-actions-zero-hero-m10-enterprise-org-policies-and-audit
== concepts
### How it works: layers that can only narrow
Settings are resolved from enterprise to organisation to repository to workflow, and each lower level can only choose within what the level above permits. The workflow's `permissions` key then scopes the token for one job. Once any permission is listed, every scope you did not list is set to none, which explains a checkout that stops working after someone adds only `id-token: write`.

A sensible workflow header states the minimum and lets single jobs add to it:

```yaml
permissions:
  contents: read
jobs:
  release:
    permissions: {contents: write}
    runs-on: ubuntu-latest
    steps:
      - run: echo release
```

The allowed-actions list is the supply-chain control. Allowing "actions created by GitHub" plus named publishers is a middle path, but an allowed name still follows whatever its tag points at. Requiring full-length commit SHA pins closes that, and Dependabot's `github-actions` updates keep the pins from going stale.

A rollout decision: switching a large organisation to a read-only default token will break workflows that silently relied on write access. Find them first by looking for jobs that push, comment or publish, add explicit permissions to those, then change the default. Changing it first produces a day of `Resource not accessible by integration` across teams.

@@ helm-charts-zero-hero-m01-charts-releases-and-repositories
== concepts
### How it works inside a release
Helm runs entirely as a client. It renders the templates with your values on the machine where you type the command, sends the resulting objects to the Kubernetes API with your kubeconfig permissions, and records the release as a Secret in the release namespace. There is no server component holding state, so two people with access to the same namespace see the same history.

On upgrade, Helm compares the previous release's manifest, the new manifest and, in Helm's three-way merge, the live object. Fields removed from the chart are removed from the object, while fields added by other controllers are generally left alone. A rollback renders nothing: it takes the manifest stored in the old revision and applies it as a new revision.

`STATUS: deployed` means the API accepted the objects, not that the application works. Without `--wait`, an upgrade to an image that does not exist still reports success.

Illustrative output (not captured from a live system):

```bash
$ helm status web -n shop | grep -E 'STATUS|REVISION'
STATUS: deployed
REVISION: 2
$ kubectl get pods -n shop -l app.kubernetes.io/instance=web
NAME                   READY   STATUS             RESTARTS   AGE
web-6c9d7f8b5d-x2k4p   0/1     ImagePullBackOff   0          2m
```

The fix is to correct the tag and upgrade, or roll back to revision 1. A second decision: when two environments live in one cluster, use a namespace per environment rather than different release names in one namespace, so permissions and quotas separate them too.

@@ helm-charts-zero-hero-m02-templates-values-and-helpers
== concepts
### How it works inside the template engine
Helm templates are Go templates with the Sprig function library added. Rendering produces text first; only afterwards is that text parsed as YAML. The engine therefore knows nothing about indentation, which is why `include` is piped to `nindent` and why a stray space breaks a document far from the real mistake. `{{-` trims whitespace before the tag and `-}}` after it.

Maps in values are merged across sources, but lists are replaced whole. An environment file that sets one extra entry in an `env` list loses all the defaults. If environments need to add entries, model them as a map and loop over it:

```yaml
env:
{{- range $name, $value := .Values.env }}
  - name: {{ $name }}
    value: {{ $value | quote }}
{{- end }}
```

Inside `range` and `with`, `.` is the current item, so `.Release.Name` fails there; use `$.Release.Name`.

Failing early is better than rendering something wrong:

```yaml
image: {{ required "image.repository is required" .Values.image.repository | quote }}
```

One trap with `default`: it treats `false` and `0` as empty, so `.Values.enabled | default true` can never be switched off. Set the default in `values.yaml` instead, or test with `hasKey`.

To see which value produced a surprising line, render one template with the real environment file and compare: `helm template web ./web -f web/env/prod.yaml -s templates/cm.yaml`.

@@ helm-charts-zero-hero-m03-hooks-and-lifecycle
== concepts
### How it works: the order of an upgrade
Helm renders the whole chart, separates the resources carrying `helm.sh/hook` from the rest, then runs the matching hooks in order of weight, then kind and name, waiting for each Job or Pod to finish before the next. Only then are the ordinary resources applied, followed by post hooks. For other kinds of hook object, such as a ConfigMap, being created is enough to count as ready.

On the first install the chart's own ConfigMaps and Secrets do not exist yet when a `pre-install` hook runs. A migration that needs configuration must receive it from something created earlier: a second hook with a lower weight, or an object managed outside the chart. A hook ConfigMap is not removed on uninstall, so give it a delete policy.

Choose the hook or an init container by how often the work should run. A migration hook runs once per upgrade. An init container runs in every pod, including each replica on every restart or scale-up, so ten replicas would race to migrate.

```bash
$ kubectl logs -n shop job/web-migrate
$ kubectl get job web-migrate -n shop -o jsonpath='{.status.failed}'
```

Note that `hook-succeeded` in the delete policy removes a successful job and its logs. A failed one stays, which is what you want when debugging. If an upgrade is interrupted while a hook runs, the release can stay in `pending-upgrade`; check the job first, then roll back to the last deployed revision.

@@ helm-charts-zero-hero-m04-dependencies-and-subcharts
== concepts
### How it works: resolution and value scoping
`helm dependency update` resolves each version range against the repository, writes the exact versions to `Chart.lock` and downloads the archives into `charts/`. At render time, subchart templates are rendered together with the parent's, so named templates share one global namespace. Two charts that both define `labels` will silently override each other; prefix helpers with the chart name.

A subchart sees only its own slice of values plus `global`. It cannot read the parent's other keys, which keeps it usable on its own. The parent configures it like this:

```yaml
redis:
  enabled: true
  architecture: standalone
global:
  imageRegistry: registry.example.com
```

Whether a subchart honours a given global is up to that chart, so check its values documentation.

A lock mismatch is a common pipeline failure: someone edits the version in `Chart.yaml` and commits without updating, and `helm dependency build` reports that `Chart.lock` is out of sync. Run `helm dependency update` and commit both files.

The design decision is coupling. A dependency is installed, upgraded and uninstalled with the parent. For a disposable cache that is convenient. For a database it means `helm uninstall web` targets the data store too, and a routine application upgrade can restart it. PersistentVolumeClaims created by a StatefulSet usually survive uninstall, but do not rely on that as a backup.

@@ helm-charts-zero-hero-m05-testing-with-helm-unittest
== concepts
### How it works: three layers that catch different faults
`helm unittest` renders templates in memory with the values the test sets, then evaluates assertions against the parsed documents. It never contacts a cluster, so it runs in seconds and knows nothing about whether a field exists in the Kubernetes schema. A server dry run asks the API server to validate, including admission policies. `helm test` runs a pod after installation and is the only layer that proves anything connects.

Test the branches, not the obvious lines. Where a value switches behaviour, assert both sides:

```yaml
  - it: omits replicas when autoscaling is on
    set: {autoscaling.enabled: true}
    asserts:
      - notExists: {path: spec.replicas}
  - it: refuses a missing repository
    set: {image.repository: null}
    asserts:
      - failedTemplate: {}
```

The second test only passes if the template actually guards the value with `required` or `fail`.

A release test hook for this chart might be:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: "{{ .Release.Name }}-test"
  annotations: {"helm.sh/hook": test}
spec:
  restartPolicy: Never
  containers:
    - {name: probe, image: busybox, command: ["wget", "-qO-", "http://{{ .Release.Name }}-web"]}
```

It assumes a Service with that name. When it fails, `helm test web --logs` shows the pod's output.

A decision about snapshots: they catch every change, including ones you intended, so a chart with many snapshots produces large diffs that reviewers approve without reading. Use explicit assertions for behaviour that matters (replicas, security context, selectors) and keep snapshots for small, stable templates. When a snapshot fails, read the difference before updating it with `helm unittest -u ./web`; updating first turns the test into a record of whatever the chart happens to produce.

@@ helm-charts-zero-hero-m06-oci-registries-and-signing
== concepts
### How it works inside a push and a verified pull
`helm push` uploads the packaged `.tgz` as a layer in an OCI artifact, with the chart metadata as its configuration object. The registry addresses everything by digest; the tag is taken from the chart version, so you do not choose it. If a `.prov` file sits next to the package, it is pushed along with it.

Provenance signing uses OpenPGP keys and, by default, reads the older keyring format, so GnuPG 2 users export one first:

```bash
$ gpg --export-secret-keys > ~/.gnupg/secring.gpg
$ helm package --sign --key 'release@example.com' --keyring ~/.gnupg/secring.gpg ./web
$ helm verify web-0.2.0.tgz --keyring pubring.gpg
```

Here `pubring.gpg` holds the exported public key that consumers trust. Distributing that key by a channel separate from the registry is what gives verification meaning.
== pitfalls
### Troubleshooting: the pull succeeds in one place and fails in another
Symptom: `helm install oci://...` works on a laptop but fails in CI with an authorisation or not-found error. Causes worth checking in order: the pipeline never ran `helm registry login`; the `--version` given does not match the chart version exactly; or the URL is wrong in shape. On push you give the parent path (`oci://registry.example.com/charts`), while install needs the chart name appended (`.../charts/web`). Confirm what exists with `helm show chart oci://registry.example.com/charts/web --version 0.2.0`.

Signature checking also needs an owner: decide whether the pipeline that installs runs `helm verify` itself or an admission or GitOps controller enforces it.

@@ helm-charts-zero-hero-m07-gitops-with-helm
== concepts
### How it works: who performs the release
With Flux, the source controller fetches the chart and the helm controller runs real install and upgrade actions, so release Secrets and `helm list` exist. With Argo CD, Helm is only a renderer and Argo CD applies and tracks the objects itself. This changes chart behaviour: under Argo CD, Helm hooks are translated into Argo CD hooks and there is no Helm revision to roll back to.

Failure handling in Flux is declared on the object:

```yaml
spec:
  install:
    remediation: {retries: 3}
  upgrade:
    remediation: {retries: 3, remediateLastFailure: true}
```

Without it, a failed upgrade stays failed until something changes. To investigate:

```bash
$ kubectl describe helmrelease web -n shop
$ flux reconcile helmrelease web -n shop --with-source
```

`--with-source` refreshes the chart source first, which matters right after publishing a new version. To stop the controller while repairing something by hand, `flux suspend helmrelease web -n shop`, and remember to resume; a forgotten suspension looks like Git changes being ignored.

A decision to make: pin an exact chart `version` or a range. A range such as `0.x` upgrades production when someone publishes, with no commit in your repository. Pin exactly, and let an update tool raise a pull request.

Secrets need the same care here as in any Git repository: reference them with `valuesFrom` or an external secret operator rather than writing them under `values`.

@@ helm-charts-zero-hero-m08-multi-env-promotion
== concepts
### How it works: what an upgrade starts from
Each `helm upgrade` computes values afresh from the chart's defaults plus what you pass now. If you pass nothing at all, the previous release's overrides are reused; if you pass any `-f` or `--set`, earlier overrides are not carried over. That rule explains the classic surprise where `helm upgrade web ./web --set image.tag=1.5.0` also reverts the replica count to the chart default, because the environment file was left off.

So the pipeline should always pass the complete environment file, with the version as the only addition:

```bash
$ helm upgrade --install web ./web -n shop -f web/env/prod.yaml --set image.tag=1.5.0 --atomic --wait
$ helm get values web -n shop
```

`helm get values` shows the overrides stored with the current release, which can be compared with the file in Git to detect a manual change.

Promotion also needs an identity for the chart. Package it once, publish `web` 0.3.0 and install that same version everywhere, rather than installing from a directory on whatever branch the job checked out. Which version each environment runs then becomes a one-line fact in Git.

A failure: staging passes and production fails with an immutable field error, for instance a changed StatefulSet or Deployment selector. Staging was installed fresh while production was upgraded. Test upgrades from the version production currently runs, not only clean installs.

@@ helm-charts-zero-hero-m09-performance-at-scale
== concepts
### How it works: where the time and size go
A release record is the chart (including its non-ignored files and subcharts), the supplied values and the rendered manifest, compressed and encoded into one Secret. Large dashboards bundled as files, unused subcharts and generated CRDs are what push it towards the size limit. CRDs placed in the chart's `crds/` directory are installed on first install only and are never upgraded or deleted by Helm, so their lifecycle needs its own plan.

Measure before changing anything:

Illustrative output (not captured from a live system):

```bash
$ helm template web ./web | wc -c
  482113
$ helm package ./web && ls -l web-0.2.0.tgz | awk '{print $5}'
Successfully packaged chart and saved it to: /home/dev/web-0.2.0.tgz
  61844
```

A surprisingly large package often means test data, build output or a `.git` directory got in; add them to `.helmignore`.

Upgrade time is usually not Helm. With `--wait`, it is the slowest rollout: a Deployment of fifty replicas replacing a quarter at a time, each waiting for readiness. Set `--timeout` above a measured worst case. Too short a timeout with `--atomic` triggers a rollback of a release that was about to succeed, which costs a second full rollout.

An umbrella chart also multiplies the cost of a single change: fixing one environment variable renders and compares every subchart, and a rollback reverts them all together. Split releases along team and change-frequency lines.

@@ helm-charts-zero-hero-m10-enterprise-chart-governance
== concepts
### How it works: a library chart and a schema as the contract
A library chart declares `type: library`, contains only named templates and cannot be installed. A service chart adds it under `dependencies` and then calls its templates:

```yaml
{{- include "platform.deployment" . }}
```

(`platform.deployment` stands for a template your library defines.) The benefit is one place to fix a security setting. The catch is that services pick up the fix only when they raise the dependency version and publish again, so track which versions are still in use.

`values.schema.json` is validated on install, upgrade, lint and template. Setting `"additionalProperties": false` turns a misspelled key such as `replicaCont` into an error instead of a silently ignored line. Apply it carefully on charts with subcharts, where the parent's values also carry their keys and `global`.

Policy belongs on rendered output because templates can hide anything. A rule for this pipeline:

```rego
package main

deny contains msg if {
  input.kind == "Deployment"
  c := input.spec.template.spec.containers[_]
  c.securityContext.privileged
  msg := sprintf("%s runs privileged", [c.name])
}
```

A governance failure to expect: CI checks only the default values, while a consuming team sets `privileged: true` in their own values file. Run the same policy against each environment's real render, and again at admission in the cluster.

Publish the policy alongside the chart, so consuming teams can run the same check before opening a pull request instead of learning about a rule when admission rejects them.

@@ monitoring-observability-zero-hero-m01-metrics-logs-and-traces-overview
== concepts
### How it works: what each signal costs to keep
The three signals differ in what determines their volume. A metric stores one number per series per sampling interval, so a million requests cost the same as ten; cost grows with the number of label combinations. A log stores one record per event, so cost grows with traffic and with verbosity. A trace stores one record per operation per request, the most detailed and the reason traces are usually sampled.

That gives a rule for where to put a piece of information. Something with few possible values that you want to alert on (status class, region) is a metric label. Something unique per request (user ID, order number) belongs in a log field or span attribute.

A worked decision: "which customers see slow checkouts?" Adding `customer_id` as a metric label would create a series per customer per endpoint per histogram bucket. Put it on the span and the log line, keep the metric by plan tier, and query traces or logs when you need names.

A failure that follows from sampling: you go looking for the trace of one failed request and it is not there. Head sampling decided to drop it before anyone knew it would fail. Keep error logs complete with the trace ID, or use tail sampling that keeps traces containing errors.

@@ monitoring-observability-zero-hero-m02-prometheus-scrape-and-promql
== concepts
### How it works inside the server
On each scrape Prometheus reads the whole metrics page and appends one sample per series, adding `job` and `instance` labels plus the synthetic `up`. New samples go to an in-memory head block protected by a write-ahead log, and are periodically written to immutable blocks on disk. Each active series costs memory whether or not anyone queries it.

`rate` takes all samples in the range, corrects for counter resets and extrapolates to the window edges, which is why `increase` can return a fraction for a counter of whole events. Order matters when combining: take `rate` first and `sum` second. Summing raw counters first hides an individual restart, and the reset handling then produces a false spike.

For a latency percentile, keep the `le` label through the aggregation:

```bash
$ promtool query instant http://localhost:9090 'histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket{job="web"}[5m])))'
```

(This assumes the service exports that histogram.) Dropping `le` leaves nothing to compute a quantile from, and the result is empty.

A failure that looks like data loss: a stopped target's series disappear from instant queries almost at once, because Prometheus marks them stale. The history is still there; query a range.

@@ monitoring-observability-zero-hero-m03-grafana-dashboards-and-variables
== concepts
### How it works: from variable to query
Grafana stores a dashboard as a JSON document and holds no metric data itself. When the page loads, variable queries run first, then each panel's query has the selected values substituted as text and is sent to the data source. A multi-value selection for Prometheus becomes a group such as `(web-01:9100|web-02:9100)`, which only a regex matcher understands. Variables can depend on each other, so choosing a namespace can narrow the list of instances.

Provisioning a data source is a small file:

```yaml
apiVersion: 1
datasources:
  - name: Prometheus
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
```

Placed under `provisioning/datasources/`, it is applied at startup. With `access: proxy` the Grafana server makes the request, so the URL must resolve from the server, not from your browser. `localhost` inside a container means the Grafana container itself, a very common cause of "connection refused".

A dashboard with too many panels fails in another way: every panel queries on every refresh for every viewer. A wall screen refreshing 40 panels every 5 seconds can load Prometheus more than all its alert rules. Lengthen the refresh and precompute heavy expressions with recording rules.

@@ monitoring-observability-zero-hero-m04-alertmanager-routing-and-silences
== concepts
### How it works: the life of one notification
Prometheus evaluates the rule on each evaluation interval. Once the expression has held for `for`, it sends the alert to Alertmanager and keeps re-sending while it stays active. Alertmanager deduplicates identical label sets, places the alert in a group chosen by `group_by`, checks silences and inhibition, and waits `group_wait` before the first notification. When the alert stops, a resolved notification follows if the receiver is configured to send one.

An inhibition rule for the dead node case:

```yaml
inhibit_rules:
  - source_matchers: ['alertname="NodeDown"']
    target_matchers: ['severity="ticket"']
    equal: [instance]
```

`equal` is essential. Without it, one dead node would mute ticket alerts everywhere.

Test routing before an incident does it for you:

```bash
$ amtool config routes test --config.file=alertmanager.yml severity=page service=checkout
pager
```

A failure the tree design invites: a new alert has a label spelled `severity: critical` while the route matches `page`. It falls through to the default receiver and lands in chat, where nobody is watching at night. Agree a fixed set of severity values and check rules for it in CI.

@@ monitoring-observability-zero-hero-m05-slos-error-budgets-and-burn-rates
== concepts
### How it works: the burn-rate arithmetic
Burn rate times the fraction of the window that has passed gives the share of budget spent. One hour is 1/720 of 30 days, so 14.4 for one hour spends 14.4/720, which is 2%. The common pairs built this way are 14.4 over 1 hour and 6 over 6 hours for paging (2% and 5% of budget), and 1 over 3 days for a ticket (10%), each with a short window about one twelfth as long.

For a slow leak the second rule looks like this: the same ratio over `[6h]` and `[30m]`, compared with `6 * 0.001`.

A worked decision on the target. Measured over the last quarter, checkout succeeded 99.95% of the time and users did not complain. Setting 99.99% would allow 4.3 minutes a month, less than one rollback takes, and would page constantly. Setting 99.9% leaves room for releases while still catching real harm.

Low traffic breaks the method. At 100 requests an hour, two failures are a 2% error ratio and a page. Require a minimum request rate in the expression, lengthen the window, or add synthetic requests, and remember that synthetics only cover the paths they exercise.

@@ monitoring-observability-zero-hero-m06-loki-log-aggregation
== concepts
### How it works inside write and read
An incoming batch reaches a distributor, which validates it and passes each stream to ingesters. Ingesters build compressed chunks in memory and flush them to object storage, alongside a small index from labels to chunks. A query first uses the index to find chunks for the selected streams and time range, then decompresses them and scans every line. So query cost is roughly the amount of data the labels select, not the number of matching lines.

An Alloy configuration that reads a file and ships it:

```alloy
local.file_match "nginx" {
  path_targets = [{"__path__" = "/var/log/nginx/*.log", "job" = "nginx"}]
}
loki.source.file "nginx" {
  targets    = local.file_match.nginx.targets
  forward_to = [loki.write.default.receiver]
}
loki.write "default" {
  endpoint { url = "http://loki:3100/loki/api/v1/push" }
}
```

To check that logs arrive, ask which values a label has:

Illustrative output (not captured from a live system):

```bash
$ logcli labels job
nginx
```

If nothing is listed, check that the agent's user can read the files; `/var/log/nginx` is often restricted to a specific group.

@@ monitoring-observability-zero-hero-m07-opentelemetry-instrumentation
== concepts
### How it works inside the SDK and Collector
In the application, a tracer creates spans and a processor queues finished ones and exports them in batches from a background thread, so a slow backend does not slow requests. If the queue fills, spans are dropped. A Collector receives OTLP and runs each signal through its own chain:

```yaml
receivers:
  otlp:
    protocols:
      grpc: {endpoint: 0.0.0.0:4317}
      http: {endpoint: 0.0.0.0:4318}
processors:
  memory_limiter: {check_interval: 1s, limit_mib: 400}
  batch: {}
exporters:
  debug: {}
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [memory_limiter, batch]
      exporters: [debug]
```

A component that is defined but not listed in a pipeline does nothing. To test reachability, post an empty request to the HTTP port:

Illustrative output (not captured from a live system):

```bash
$ curl -s -X POST http://otel-collector:4318/v1/traces -H 'Content-Type: application/json' -d '{}'
{"partialSuccess":{}}
```

Recent Collector versions bind receivers to localhost by default, so the explicit `0.0.0.0` above matters in containers; expose it only on trusted networks.

A decision about where to sample: sampling in the SDK is cheapest because unwanted spans are never sent, but it cannot know how a request will end. Tail sampling in the Collector can keep every error and slow trace, at the price of holding spans in memory until a trace completes and of sending all spans of one trace to the same Collector instance. Start with everything on a low-traffic service and reduce once you know the volume.

@@ monitoring-observability-zero-hero-m08-on-call-runbooks-and-incident-response
== concepts
### How it works: from alert to the right page
The pieces connect through labels and annotations. The alert rule carries `severity` for routing and annotations carrying a summary and a runbook link, so the responder opens the correct entry without searching:

```yaml
    labels: {severity: page}
    annotations:
      summary: "checkout is burning its error budget"
      runbook_url: https://example.com/runbooks/checkout-5xx
```

The pager then applies the schedule: notify the primary, and escalate if the page is not acknowledged within the agreed minutes.

A worked decision during the incident in the lesson's entry: the error ratio rose after a release, so rollback comes first. If `rollout history` shows no recent change, undoing would return to an older version for no reason; look instead at dependencies, traffic and expiry dates such as certificates.

A failure worth rehearsing: the monitoring that should page you runs on the thing that failed. If Prometheus or Alertmanager is down, silence looks like health. Run an always-firing "watchdog" alert to an external service that pages when the heartbeat stops.

Review on-call load too. Count pages per shift and how many needed action; an alert that was acknowledged and ignored three weeks running should be changed or removed.

@@ monitoring-observability-zero-hero-m09-capacity-planning-from-metrics
== concepts
### How it works: from a trend to a date
`predict_linear` fits a least-squares line to the samples in the range and extends it. The result depends heavily on the range: six hours that include a nightly backup predict disaster, while thirty days smooth over a change in behaviour last week. Compare two windows and investigate when they disagree.

A worked calculation. A 500 GB volume holds 380 GB and grows 2 GB a day. Alert at 85% full (425 GB), not at 100%: that is about 22 days away. If expanding storage takes two days of approvals, this is a ticket; if new hardware takes six weeks to arrive, it is already late.

Headroom for failure is separate from growth. With three zones carrying equal load, losing one raises each survivor by half, so a service running at 60% would need 90%. Keep the peak below roughly 66% of usable capacity if it must survive a zone loss.

Disk can also run out without filling: a filesystem with many small files exhausts inodes while free bytes look healthy. Watch `node_filesystem_files_free` alongside available bytes, and read "No space left on device" errors with both in mind.

@@ monitoring-observability-zero-hero-m10-observability-in-kubernetes
== concepts
### Anatomy of discovery through the Operator
With the Prometheus Operator, you do not edit scrape configuration. The Operator watches ServiceMonitor objects, generates the configuration and reloads Prometheus. A working one for checkout:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: checkout
  namespace: shop
  labels: {release: monitoring}
spec:
  selector: {matchLabels: {app: checkout}}
  endpoints:
    - {port: http, interval: 30s}
```

Three links must match: the Prometheus object must select this ServiceMonitor (here by the `release` label, whose value depends on your installation), the ServiceMonitor's selector must match the Service's labels, and `port` must be the port's name in the Service, not its number. A mistake in any of them produces no target and no error. Check the targets page to see which link broke.

Container memory deserves care. Graph `container_memory_working_set_bytes`, which is close to what the kubelet uses for eviction; total usage includes reclaimable page cache and overstates pressure.

@@ nginx-loadbalancing-zero-hero-m01-nginx-architecture-and-events-model
== concepts
### How it works inside a worker
The master binds the listening sockets and forks the workers, which drop to an unprivileged user. Each worker asks the kernel (with `epoll` on Linux) which of its thousands of sockets are ready, does the small amount of work each needs, and goes back to waiting. A connection is a small structure in memory and two entries in a file descriptor table, not a thread.

Capacity follows from that. The theoretical ceiling is `worker_processes` times `worker_connections`, but a proxied request uses two connections, one to the client and one upstream, so four workers with 4096 each serve at most about 8000 proxied clients. Each connection also needs a file descriptor:

```nginx
worker_processes auto;
worker_rlimit_nofile 20000;
events { worker_connections 8192; }
```

The loop's weakness is blocking work. Reading a large uncached file from a slow disk holds up every connection on that worker. `sendfile on;` avoids copying through user space, and `aio threads;` can move file reads to a thread pool where disk latency is the problem.

A failure to recognise during reloads: repeated reloads while long downloads or WebSockets are open leave several generations of workers, shown by `ps` as "worker process is shutting down", each still holding memory. Set `worker_shutdown_timeout` to bound how long old workers may linger, accepting that remaining connections are then closed.

@@ nginx-loadbalancing-zero-hero-m02-virtual-hosts-and-reverse-proxy
== concepts
### How it works: choosing a server, then a location
Nginx first narrows `server` blocks by the address and port the connection arrived on, then matches the `Host` header against `server_name`: exact names, then leading wildcards, then trailing wildcards, then regular expressions. Only then is a `location` chosen inside that server.

Given these blocks, predict the winner:

```nginx
location = /health      { return 200 "ok\n"; }
location ^~ /static/    { root /srv/shop; }
location ~ \.png$       { root /srv/images; }
location /              { try_files $uri /index.html; }
```

`/health` takes the exact match. `/static/logo.png` takes `^~`, so the regular expression is never tried. `/img/logo.png` matches the `.png` expression, which beats the plain `/` prefix.

When unsure which file Nginx is reading, print the configuration it actually loads:

```bash
$ sudo nginx -T | grep -nE 'server_name|listen|location'
```

A trap with headers: `proxy_set_header` directives are inherited from the outer level only if the inner level declares none. Adding one header inside a `location` silently drops `Host` and `X-Forwarded-For` set in `server`, and the application starts seeing the upstream address as its host name. Keep the set together in an included snippet.

@@ nginx-loadbalancing-zero-hero-m03-tls-termination-and-http-2
== concepts
### How it works inside the handshake
The client sends its supported versions, ciphers, the server name (SNI) and protocols (ALPN). Nginx picks the matching server block, returns the certificate chain and proves it holds the private key; both sides derive session keys. TLS 1.3 needs one round trip for this. The certificate is chosen before any HTTP exists, so the `Host` header plays no part.

Inspect what is really served, from outside:

```bash
$ openssl s_client -connect shop.example:443 -servername shop.example </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate
```

Leaving out `-servername` can show the default server's certificate and send you looking for the wrong problem.

A complete deployment usually redirects plain HTTP:

```nginx
server {
  listen 80;
  server_name shop.example;
  return 301 https://$host$request_uri;
}
```

If you use an HTTP-01 certificate challenge, keep `/.well-known/acme-challenge/` reachable according to your client's instructions.

Add HSTS only once HTTPS works everywhere for that name, starting with a short `max-age`: browsers remember it and will not fall back, so a certificate mistake cannot be bypassed by users.

A renewal failure worth knowing: the file on disk is new but the old certificate is still served, because Nginx reads certificates at load time. The renewal job must reload Nginx.

@@ nginx-loadbalancing-zero-hero-m04-upstream-pools-and-health-checks
== concepts
### How it works: passive checking
Nginx learns that a server is bad only by sending real requests to it. A failure as defined by `proxy_next_upstream` counts against that server; after `max_fails` within `fail_timeout` it is skipped for `fail_timeout`, then tried again with live traffic. Without a shared memory `zone`, each worker keeps its own counts, so four workers can each send failures to a dead server before all agree:

```nginx
upstream app {
  zone app 64k;
  server 10.0.0.11:8000 max_fails=3 fail_timeout=30s;
  server 10.0.0.12:8000 max_fails=3 fail_timeout=30s;
  keepalive 32;
}
location / {
  proxy_pass http://app;
  proxy_http_version 1.1;
  proxy_set_header Connection "";
  proxy_connect_timeout 2s;
}
```

The last two header and version lines let idle upstream connections be reused. The short connect timeout matters for failover: the default is 60 seconds, so a server that silently drops packets makes users wait a minute before the next one is tried.

A decision: retrying on `timeout` helps when one server is stuck, but when all are slow because the database is, every request is tried on each server and the load multiplies. Bound it with `proxy_next_upstream_tries 2`.

The error log names the failing address; `upstream timed out` points at slowness, `connection refused` at a stopped process.

@@ nginx-loadbalancing-zero-hero-m05-rate-limiting-and-connection-limits
== concepts
### How it works inside the leaky bucket
For each key the zone stores the excess: how far that client is ahead of the allowed rate. Each request adds one, and time drains it at the configured rate. A request is rejected when the excess would exceed `burst`. With `rate=10r/s burst=20` and no `nodelay`, 25 simultaneous requests give one served at once, 20 queued and released every 100 ms, and 4 rejected; the last queued one waits 2 seconds. With `nodelay` the same 21 are served immediately and 4 rejected, but the queue slots still refill at only 10 per second.

A worked choice for a login form: a person submits perhaps once every few seconds, so `rate=1r/s burst=5 nodelay` never bothers them and slows password guessing to a crawl from one address. It does little against guessing spread across thousands of addresses; that needs limits per account in the application.

Identify clients correctly behind a load balancer:

```nginx
set_real_ip_from 10.0.0.0/24;
real_ip_header X-Forwarded-For;
real_ip_recursive on;
```

List only your own proxies. Trusting `0.0.0.0/0` lets any client send a different header value on each request and escape every limit.

Test with a burst from a shell loop and count status codes, then read the error log, which names the zone and the excess value.

@@ nginx-loadbalancing-zero-hero-m06-caching-and-compression
== concepts
### How it works inside the cache
The key is hashed, and the response is stored in a file named after the hash, in subdirectories set by `levels`. `keys_zone` is only the shared-memory index; `max_size` bounds the files on disk, and a cache manager process removes the least recently used ones. Freshness comes first from the upstream: `X-Accel-Expires`, `Cache-Control` and `Expires` take priority over `proxy_cache_valid`.

A sturdier version of the catalogue location:

```nginx
proxy_cache app;
proxy_cache_valid 200 1m;
proxy_cache_lock on;
proxy_cache_use_stale error timeout updating http_500 http_502 http_503;
proxy_cache_background_update on;
proxy_cache_bypass $cookie_session;
proxy_no_cache $cookie_session;
```

(`session` stands for your application's cookie name.) Both of the last two are needed: bypass stops a logged-in user receiving a stored page, and no-cache stops their page being stored.

`$upstream_cache_status` also reports `EXPIRED`, `STALE`, `UPDATING` and `BYPASS`, which explain far more than HIT and MISS alone.

Compression has its own limit: do not compress tiny responses (`gzip_min_length 1024;` is a reasonable floor), and be wary of compressing responses that mix secrets with text an attacker controls, the basis of the BREACH attack.

Cache misses after a deployment are a load event of their own: clearing the directory sends every request to the application at once. Versioned asset URLs and `proxy_cache_lock` soften that.

@@ nginx-loadbalancing-zero-hero-m07-websocket-and-sticky-sessions
== concepts
### How it works: after the 101
Once the backend answers `101 Switching Protocols`, Nginx stops interpreting the traffic and copies bytes in both directions until one side closes or a timeout expires. Balancing happens only at the handshake, so an existing socket never moves. After restarting one of two chat servers, all clients reconnect to the survivor and stay there, leaving the restarted one nearly empty until connections are recycled.

Check a handshake by hand:

Illustrative output (not captured from a live system):

```bash
$ curl -si --http1.1 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' http://localhost/ws/ | head -3
HTTP/1.1 101 Switching Protocols
Server: nginx
Connection: upgrade
```

`curl` then waits on the open connection, so stop it with Ctrl+C.

For stickiness when `ip_hash` distributes badly, `hash` on a cookie the application sets gives finer control:

```nginx
hash $cookie_sessionid consistent;
```

`consistent` limits how many clients move when a server is added or removed. Clients without the cookie yet all produce the same empty key, so set it before the socket is opened. The real fix for shared state remains a broker or shared store, such as publishing messages through Redis so any server can deliver them.

@@ nginx-loadbalancing-zero-hero-m08-modsecurity-and-waf-basics
== concepts
### How it works inside a CRS decision
The connector passes each request to the libmodsecurity engine, which runs the rules phase by phase. Detection rules in the Core Rule Set do not block by themselves: each match adds points by severity, and a later rule (949110 for inbound requests) blocks if the total reaches the threshold, 5 by default. One critical match is therefore enough, while a single minor oddity is not.

That is why the audit log shows two entries for one blocked request. The interesting one is the detection rule (for example 942100 for SQL injection), not 949110. Exclude the former, narrowly:

```apache
SecRuleUpdateTargetById 942100 "!ARGS:comment"
```

Place it after the CRS rules are included, since it modifies a rule that must already exist. This keeps rule 942100 active for every other parameter. Disabling the rule outright, or removing 949110, throws protection away.

Request bodies need attention: with `SecRequestBodyAccess Off` the engine never sees POST data, so an injection in a form field passes unnoticed. Body size limits can also reject legitimate uploads with 413, so check them for upload paths.

A decision for rollout: detection only for a representative period, including month-end or campaign traffic, then blocking with a high threshold that you lower step by step as false positives are excluded. A WAF buys time against known attack shapes; it cannot detect a user reading another user's order.

@@ nginx-loadbalancing-zero-hero-m09-observability-and-access-log-analytics
== concepts
### How it works: when the line is written
Nginx writes the access log entry after the response has been sent, so `$request_time` covers everything from the first byte received from the client. Comparing the three timings locates delay: a high `$upstream_connect_time` means network or a full accept queue; high `$upstream_header_time` means the application was thinking; a large gap between upstream and request time means transfer to the client.

Structured output is easier to parse than positions:

```nginx
log_format json escape=json '{"time":"$time_iso8601","status":$status,'
  '"uri":"$uri","rt":$request_time,"urt":"$upstream_response_time",'
  '"ua":"$upstream_addr","rid":"$request_id"}';
access_log /var/log/nginx/access.json json buffer=32k flush=5s;
```

The upstream fields are quoted because they can hold `-` or a list. Pass `proxy_set_header X-Request-ID $request_id;` so the application logs the same identifier.

To find which backend is failing:

```bash
$ jq -r 'select(.status>=500) | .ua' /var/log/nginx/access.json | sort | uniq -c
```

A failure in analysis: excluding health checks and static files changes the error ratio enormously. Decide which requests count before alerting, because thousands of successful probes can hide that half of real checkouts fail.

Rotated logs need Nginx to reopen its files (`nginx -s reopen`), or it keeps writing to the renamed one and the new file stays empty.

@@ nginx-loadbalancing-zero-hero-m10-high-availability-pairs-and-failover
== concepts
### How it works inside VRRP
The master sends an advertisement every `advert_int` (one second by default). The backup waits a little over three intervals without hearing one before declaring the master gone, then adds the virtual IP to its interface and sends gratuitous ARP so switches and neighbours update their tables. Failover takes a few seconds, and established TCP connections are lost, because the new node has no record of them. Clients must reconnect.

The tracked script's arithmetic deserves a check: the master at 110 minus 30 gives 80, below the backup's 100, so it gives up the address. With `weight -5` it would stay at 105 and keep serving errors. Also check the backup: if its Nginx is dead too it drops to 70, and the address stays on the broken master, so alert on both.

`pgrep nginx` only shows that a process exists. A request is a better check:

```text
script "/usr/bin/curl -fsS --max-time 1 http://127.0.0.1/health"
```

Add `fall 3` and `rise 2` so that one slow answer does not move the address back and forth.

Split brain is diagnosed by looking at both nodes for the address, then checking that VRRP (IP protocol 112) passes the firewall between them:

```bash
$ sudo tcpdump -ni eth0 'ip proto 112'
```

The backup should see the master's advertisements; if it does not, it is right, from its view, to take over.

@@ peoplesoft-zero-hero-m01-architecture-and-app-server-tiers
== concepts
### How it works inside one page request
The browser sends an HTTPS request to a servlet on the web server. The servlet looks up the session, packages the request and sends it over Jolt to a listener on the application server. Tuxedo places it on a queue for a suitable server process, which reads the page definition from its cache (or the database), runs the PeopleCode, issues SQL and returns the result for the servlet to render. Each step has its own log, so the last one to record the request is where to look.

The web server finds the application server through its site configuration, not through discovery.

Illustrative output (not captured from a live system):

```bash
$ grep '^psserver=' configuration.properties
psserver=apphost.example.com:9000
```

The file sits under the web domain's `psftdocs/<site>` directory, and the port must match the domain's Jolt listener. Several `host:port` entries can be listed to spread load across application server domains.

A decision when sizing: add processes to one domain, or add a second domain on another host. More processes help while the host has spare CPU and memory; a second host also survives the loss of the first. A failure after cloning follows from the same file: a test web server still lists the production application server, so users of "test" are changing real data.

@@ peoplesoft-zero-hero-m02-web-app-and-process-scheduler
== concepts
### How it works inside the queue
Tuxedo keeps request queues in memory and each server process takes one request at a time, running it to completion. Capacity is therefore the number of processes divided by how long a request takes: ten PSAPPSRV processes with requests averaging half a second can sustain about twenty a second. One transaction that takes two minutes removes a process for two minutes, which is why a few bad queries can stall everyone.

The scheduler works differently. It polls the request table, claims queued rows assigned to its server name, checks its concurrency limits and starts an operating system process for each.

To confirm that the listener the web tier needs is actually open on the application server host:

Illustrative output (not captured from a live system):

```bash
$ ss -ltn | grep ':9000'
LISTEN 0      128          0.0.0.0:9000       0.0.0.0:*
```

(9000 is a common Jolt port; use your domain's.) A listening port shows the listener booted, not that server processes behind it are free. Read it together with `qstatus`.

A decision: a nightly job that competes with daytime users can be restricted by lowering its maximum concurrent instances or moved to a second scheduler on a separate host. A failure to expect after a database bounce: the scheduler is up as a process but lost its connection, so requests stay Queued until it is restarted.

@@ peoplesoft-zero-hero-m03-domain-configuration
== concepts
### How it works: two files and a load step
psadmin keeps the settings you edit in `psappsrv.cfg`. Configuring a domain generates the Tuxedo configuration from it and from templates, then compiles that into a binary file that Tuxedo reads at start. This explains why editing the text file alone changes nothing, and why a mistake can surface at configure time or only at boot. Passwords in the file are stored encrypted when entered through psadmin.

A reading of the excerpt above: two PSAPPSRV processes start at boot, and Tuxedo may start up to three more when requests queue. Spawned processes take time to initialise and fill their caches, so set the minimum near normal daytime load and the maximum for peaks, within what the host's memory can hold. Each process also holds database sessions, so the database's session limit is part of the same calculation.

To see exactly what a change did before restarting:

```bash
$ diff HRDEV/psappsrv.cfg.before HRDEV/psappsrv.cfg
```

Change one thing at a time. If configure succeeds but boot fails, restore the saved copy and configure again; restoring the text file without reconfiguring leaves the broken binary configuration in place.

A common cross-environment failure: two domains on one host, created from the same template, use the same listener ports. The second fails to boot while the first works, so the error looks random depending on which started first.

@@ peoplesoft-zero-hero-m04-integration-broker-basics
== concepts
### How it works inside an asynchronous message
PeopleCode publishes a message, which is written to database tables as part of the same transaction. Dispatcher processes in the application server notice it and hand it to broker and publication or subscription handlers, which apply routings and transformations and call the gateway to deliver. Because the message is stored first, a gateway outage delays delivery but does not lose it. Each message moves through statuses such as New, Started, Working, Done, Error and Timeout, and where it stops identifies the component to check.

A quick reachability test of the gateway's listening connector:

Illustrative output (not captured from a live system):

```bash
$ curl -s -o /dev/null -w '%{http_code}\n' https://gw.example.com/PSIGW/PeopleSoftListeningConnector
200
```

A 200 shows that the web application is deployed and reachable. It does not show that the node password, routing or handler is right; use the node ping and then the asynchronous monitor for those.

A decision when designing: synchronous when the user cannot continue without the answer (validating an address), asynchronous when the other system may be slow or down (sending a new hire to payroll). A synchronous call ties up an application server process for as long as the partner takes, so a slow partner can exhaust the pool and stall unrelated users.

@@ peoplesoft-zero-hero-m05-security-roles-and-sign-on
== concepts
### How it works: what is evaluated at sign-in
At sign-on the application server verifies the password (or an external authentication, through Signon PeopleCode), checks that the account is not locked, and assembles the menus from all permission lists on all the user's roles. Grants add up: there is no "deny", so one broad role overrides the care taken in a narrow one. Permission lists also carry allowed sign-on times.

Row-level security is applied separately, mostly by search records that join the data to security views keyed by the signed-on user. In HCM, those views rely on security join tables filled by scheduled processes, so a new transfer or a new permission list may not be visible until the refresh runs. Reports and queries need their own check: query security controls which records a user can query.

A worked design: a regional HR user needs to view job data for one country. Give a role with the component in display-only mode, and set row security to that country's department tree branch. Copying a colleague's roles is quicker and also copies whatever that colleague collected over five years.

A failure with single sign-on: moving between two PeopleSoft applications prompts for the password again. Check that both sites share the same cookie domain, that each node trusts the other and that the node passwords match.

@@ peoplesoft-zero-hero-m06-batch-jobs-and-process-monitor
== concepts
### How it works: restart and recovery in Application Engine
An Application Engine program with restart enabled commits in stages and records its position and state values in a restart table, keyed by process instance. When it fails, the data committed so far stays committed. Restarting the same instance from Process Monitor resumes after the last checkpoint. Submitting a new request instead starts from the beginning, and if the program is not written to tolerate that, rows already processed are processed again.

So the first question with a failed payroll interface is not "can we run it again?" but "restart or new run?". Read the message log, fix the cause, and restart the instance. Cancel the instance only when you have deliberately decided to discard its saved state.

A check for jobs running longer than usual, on Oracle:

```sql
SELECT PRCSINSTANCE, PRCSNAME, BEGINDTTM
FROM PSPRCSRQST
WHERE RUNSTATUS = '7' AND BEGINDTTM < SYSTIMESTAMP - INTERVAL '2' HOUR;
```

Processing does not mean progressing. Before cancelling, look at the database session: it may be waiting on a lock held by a user's open transaction or by a second run of the same job, and waiting or clearing the blocker is safer than killing hours of work.

@@ peoplesoft-zero-hero-m07-troubleshooting-app-server-logs
== concepts
### How it works: matching a symptom to a process
Each application server log line carries a timestamp, the server process and its ID, and for user requests the operator ID, so filtering on the user and minute narrows thousands of lines to a handful. TUXLOG records what happened to processes: boots, shutdowns and restarts after a crash. A crash therefore appears in TUXLOG even when the APPSRV log ends abruptly.

A quick triage across both, after `cd` into the domain's LOGS directory:

Illustrative output (not captured from a live system):

```bash
$ grep -c 'ORA-' APPSRV_0302.LOG TUXLOG.030226
APPSRV_0302.LOG:14
TUXLOG.030226:0
```

Fourteen database errors and nothing in the Tuxedo log points away from process failure and toward SQL or the database. Read the first of the fourteen:

```bash
$ grep -m1 -B3 'ORA-' APPSRV_0302.LOG
```

The lines before it usually name the user and the service that was running.

For a problem you can reproduce, trace only that session rather than the whole domain, by a sign-in trace option where your security allows it. Domain-wide SQL trace on a busy system slows every user and can fill the disk, turning one complaint into an outage. Note the time you enabled tracing and turn it off as soon as the problem has been captured.

@@ peoplesoft-zero-hero-m08-performance-and-caching
== concepts
### How it works inside the cache
When a server process needs a definition, it looks in its file cache under the domain's CACHE directory and compares versions with the database. A missing or outdated object is read from the definition tables and written to cache. Object version numbers let a change in Application Designer invalidate just that item, so routine purging is unnecessary. A full purge forces every definition to be rebuilt, and the first users pay for it. The delivered `LOADCACHE` Application Engine program can prebuild a cache to copy into domains.

Reading the plan from the lesson's query: a full table scan on `PS_PERSONAL_DATA` for a selective last name suggests a missing or unusable index, while an index range scan that still takes long suggests the joined security view. Test the statement as the application runs it, with the security join, because the simple query can be fast while the real one is not.

Batch temporary tables have their own trap. Each concurrent run of an Application Engine program needs a free temporary table instance. When none is left, the program either falls back to the shared base table and serialises with others or stops, depending on its setting. Month-end, with many parallel runs, is when this appears as "the same job is suddenly ten times slower". Increase the instance count and build the tables.

@@ peoplesoft-zero-hero-m09-migration-and-cloning
== concepts
### How it works inside a project copy
A copy moves definitions (rows in PeopleTools tables), not application data and not physical tables. The compare step reports whether each object is new, changed or absent on each side, and whether it was customised. Read it before copying: a target object marked changed means someone's work there is about to be overwritten. After the copy, building records generates SQL. Altering a large table can take a long time and needs space, so review the script before running it.

Confirm which database a session is in before any post-clone step:

Illustrative output (not captured from a live system):

```bash
$ sqlplus -s readonly@HRTST @dbname.sql
DBNAME
--------
HRTST
```

Here `dbname.sql` holds the query from the lesson and an `exit`, and SQL*Plus prompts for the password first. Make the post-clone script itself check this value and stop if it reads the production name, because a scrub script run on production disables live interfaces and masks real data.

A decision about rollback: there is no undo for a project copy. Take a project from the target containing the same objects beforehand, and a database backup or restore point before alters. Rolling back a dropped column needs the backup; the project alone restores definitions, not values.

@@ peoplesoft-zero-hero-m10-production-operations-runbook
== concepts
### Anatomy of a safe restart
A restart procedure states preconditions, order, verification and abort criteria. Before stopping: check for processes in status Processing, warn users, and confirm no payroll or interface window is running. Stop entry points first (web), then the application server and the Process Scheduler, so nothing new arrives while running work finishes. Start in the order database, application server, scheduler, web.

Verification should be a list with expected results: the server processes appear in `sstatus`, the scheduler shows active in Process Monitor, a test sign-in succeeds, a small test process reaches Success, and the gateway ping answers. Write the expected process count next to the command, because a domain missing half its processes still looks "up".

A failure to plan for is a stop that hangs on a long-running request. The forced shutdown kills in-flight work, so the runbook should say who may decide that and after how many minutes. Then confirm that no leftover processes hold the ports:

```bash
$ ps -ef | grep -E 'PSAPPSRV|BBL|JSL' | grep HRPRD
```

Do not clear Tuxedo's shared memory or semaphores by hand unless the documented procedure for your release says to, since another domain on the host may own them.

Record each restart with time, reason and result; three "quick restarts" in a month are a problem ticket, not a routine.

@@ prompt-engineering-zero-hero-m01-llm-fundamentals-and-tokens
== concepts
### How it works inside one generation step
For each new token the model reads all the tokens so far and produces a score for every token in its vocabulary. The scores are turned into probabilities, one token is chosen, it is appended, and the whole thing repeats until a stop token or the output limit. A 500 token answer is 500 such steps, which is why long outputs take proportionally longer and why the model cannot revise text it has already emitted.

Temperature divides the scores before they become probabilities. Low values sharpen the distribution towards the likeliest token; high values flatten it. Low temperature reduces variation but does not make a wrong answer right, and many services do not guarantee identical output even at zero.
== walkthrough
### Worked example: what temperature does to three candidates
Illustrative output (not captured from a live system):

```bash
$ python3 -c '
import math
for t in (0.5, 1.0, 2.0):
    e = [math.exp(s / t) for s in (2.0, 1.0, 0.0)]
    print(t, [round(x / sum(e), 2) for x in e])'
0.5 [0.87, 0.12, 0.02]
1.0 [0.67, 0.24, 0.09]
2.0 [0.51, 0.31, 0.19]
```

The scores 2, 1 and 0 are invented. At 0.5 the top choice wins almost always; at 2.0 the weakest is picked about one time in five.

@@ prompt-engineering-zero-hero-m02-zero-shot-and-few-shot-prompting
== concepts
### How it works: examples are part of the input
Few-shot prompting does not train the model or change its weights. The examples are simply more text that the next prediction is conditioned on, so their effect lasts for that request only and they are paid for on every call. The model picks up whatever the examples have in common, intended or not: their length, their order, the share of each label. If three of four examples say `disk`, doubtful tickets drift towards `disk`.

Choose by need. Start zero-shot with a clear definition of each label. Add examples only for the confusions you measure, such as "cannot reach the database" being labelled `access` when it should be `network`.
== walkthrough
### Worked example: measuring whether an example helped
Keep the true label beside each held-out ticket and compare the two prompt versions.

Illustrative output (not captured from a live system):

```bash
$ cat results.csv
want,zero_shot,few_shot
network,access,network
disk,disk,disk
other,access,other
access,access,access
$ awk -F, 'NR>1{n++; z+=($1==$2); f+=($1==$3)} END{print z"/"n, f"/"n}' results.csv
2/4 4/4
```

Four cases only show direction; use dozens before deciding. A failure to check for: the improvement comes from an example that is nearly identical to a test case, which proves copying rather than understanding.

@@ prompt-engineering-zero-hero-m03-chain-of-thought-and-reasoning
== concepts
### How it works: writing the steps buys computation
A model produces one token at a time, and each token can depend on those written before it. When it writes intermediate results, later steps build on them instead of having to reach the answer in one leap. The same mechanism explains the main weakness: an early wrong step is also built upon, confidently.

Order matters for that reason. Asking for the verdict first and the explanation afterwards gets a justification of a guess. Ask for the working first and the verdict last.
== walkthrough
### Worked example: verifying the reasoning in code
The backup question has an answer you can compute, so do not take the model's word for it:

Illustrative output (not captured from a live system):

```bash
$ python3 -c '
gb, gbit, eff = 900, 1, 0.8
secs = gb * 1000 / (gbit * 1000 / 8 * eff)
print(round(secs), "s", round(secs / 3600, 2), "h", "yes" if secs <= 7200 else "no")'
9000 s 2.5 h no
```

A common slip to look for in model working is mixing gigabytes and gigabits, which is wrong by a factor of eight and still reads smoothly. Another is using 1 GB = 1024 MB in one step and 1000 in the next. State the units in the question, and where the result drives an action, have the model call a tool that runs a calculation like this one.

@@ prompt-engineering-zero-hero-m04-system-prompts-and-guardrails
== concepts
### How it works: everything becomes one input
The system prompt, the conversation, retrieved articles and tool results are all assembled into one token sequence. Roles and tags mark which part is which, and models are trained to give the system prompt more weight, but nothing in the mechanism makes text in an article incapable of being followed. That is why guardrails are layered around the model, not only written inside it.

Each layer catches different things: an input check rejects oversized or clearly abusive requests, permissions limit what data and actions are reachable, and an output check looks at what is about to be shown or executed.
== walkthrough
### Worked example: an output check the model cannot talk its way past
Illustrative output (not captured from a live system):

```bash
$ cat guard.py
import re, sys
reply = sys.stdin.read()
blocked = re.search(r"(?i)(send|tell|enter).{0,20}password", reply)
print("BLOCK" if blocked else "PASS")
$ echo "Please send me your password so I can check." | python3 guard.py
BLOCK
$ echo "I will never ask for your password." | python3 guard.py
PASS
```

A pattern like this is easy to evade and can misfire, so treat it as one layer and keep test cases for both directions. A failure to plan for is the check itself erroring: decide in advance that the reply is withheld when the guard cannot run.

@@ prompt-engineering-zero-hero-m05-structured-output-and-json-mode
== concepts
### How it works: constraining each token
When a provider enforces a schema, it restricts which tokens may be chosen at each step: after `{"severity": "` only the start of an allowed value can follow. The output is therefore well formed by construction, provided generation finishes. A plain "reply in JSON" instruction, or a JSON mode without a schema, gives weaker promises: possibly valid JSON with the wrong fields.

A schema for the triage example:

```json
{"type": "object",
 "properties": {
   "severity": {"type": "string", "enum": ["low", "medium", "high"]},
   "host": {"type": ["string", "null"]}},
 "required": ["severity", "host"],
 "additionalProperties": false}
```

Making `host` required but nullable asks the model to state that none was given instead of inventing one. Which schema keywords are supported differs between providers, so check the documentation and keep your own validator as the final word.

A subtle failure: the enum forces a choice when the right answer is "this is not a ticket". Constrained output cannot refuse politely inside a closed set, so include an `unknown` value and route it to a person. Also check the stop reason before parsing, since a truncated reply is not valid JSON however it was constrained.

@@ prompt-engineering-zero-hero-m06-rag-and-context-windows
== concepts
### How it works inside retrieval
At indexing time each chunk is converted to a vector by an embedding model and stored with its text, source and permissions. At question time the question is embedded with the same model and the nearest vectors are returned, usually by cosine similarity. Changing the embedding model means re-embedding every chunk, because vectors from different models are not comparable.

Chunk size is the first design choice. A 2000 token chunk keeps a procedure together but buries one relevant sentence among many, and only a few chunks fit. A 200 token chunk matches precisely but may separate "run this command" from the warning above it. Splitting on headings, with a little overlap and the document title repeated in each chunk, is a sensible start.

Budget the window: instructions, history, retrieved passages and the reply share it. Five passages of 400 tokens are 2000 tokens on every call.

Test retrieval alone with questions whose correct document you know, and record how often it appears in the top five. In the lesson's tiny retriever, "VPN is broken" shares only one word with `kb1`, and a question using different words entirely would score zero everywhere and still return the first document. A real system needs a minimum score, and an answer of "not found".

@@ prompt-engineering-zero-hero-m07-tool-use-and-function-calling
== concepts
### How it works inside the loop
Tool definitions are placed in the model's input. When the model decides to use one, the response contains a structured request (tool name, arguments and a call identifier) and a stop reason saying it is waiting. Your program validates, executes and sends back a result carrying the same identifier, together with the earlier messages, because the API remembers nothing by itself. Exact field names differ by provider.
== walkthrough
### Worked example: validating a call before running it
Illustrative output (not captured from a live system):

```bash
$ cat dispatch.py
import json, sys
HOSTS = {"db-01", "web-01"}
def run(call):
    a = call["arguments"]
    if call["name"] != "disk_usage": return "error: unknown tool"
    if a.get("host") not in HOSTS: return f"error: unknown host {a.get('host')}"
    return "91%"
print(run(json.loads(sys.argv[1])))
$ python3 dispatch.py '{"name": "disk_usage", "arguments": {"host": "db-9"}}'
error: unknown host db-9
```

The fixed "91%" stands in for the real check. Validate types too: a path argument passed to a shell is an injection route, so call programs with an argument list, never a built command string. Cap the loop, for instance at eight calls, and return a clear message when the cap is hit.

@@ prompt-engineering-zero-hero-m08-evaluation-and-regression-testing
== concepts
### How it works: comparing two versions fairly
An evaluation run fixes everything except the thing being tested. Same cases, same model version, same parameters, same grader; then differences come from the prompt. Store per-case outputs with each run, because two versions with the same 90% can fail on entirely different inputs, and a new failure on a critical case matters more than the total.

Sample size limits what you can conclude. With 20 cases, one case is 5%, so a change from 85% to 90% is a single ticket and may be noise. Run each case several times and look for cases that flip between runs; those show where the prompt is ambiguous.

Order graders from cheap and certain to expensive and fuzzy: parse the output, check the label or schema, check forbidden content, and only then ask a model to judge tone or completeness. To validate a model grader, label thirty outputs yourself and see how often it agrees, separately for passes and fails.

A rubric a grader can apply is concrete: "passes if it names the failing filesystem and proposes no destructive command", not "is the answer good?".

A failure to expect: the expected answers are wrong. When a version "regresses", read the case before reading the prompt. Fix bad labels in a separate commit, then rerun the baseline so both versions are scored against the same truth.

@@ prompt-engineering-zero-hero-m09-cost-latency-and-safety
== concepts
### How it works: where time and money go
A request is processed in two phases. First the whole input is read, which largely determines the time to the first token; then output is generated token by token, which determines the rest. Long documents therefore delay the start, and long answers delay the finish. Prompt caching helps the first phase and only for an identical prefix: a timestamp placed at the top of the system prompt defeats it, so put changing values last.

Routing needs a test. A router that sends a hard question to the small model saves money and returns a wrong answer. Run the evaluation set through both models, find which kinds of input the small one passes, and route only those.

Worked through with the example prices above: moving 70% of the 10,000 daily calls to a model at one fifth of the price takes 150.0 a day to 45.0 plus 0.7 × 150 / 5 = 21.0, so 66.0, before the cost of routing itself.

A failure that multiplies cost quietly: retries. A validator that rejects every reply, with three retries, turns one call into four, and in an agent loop each step resends the growing history. Limit steps and retries, and alert on tokens per completed task, not only per call.

@@ prompt-engineering-zero-hero-m10-production-prompt-operations
== concepts
### How it works: resolving a release at run time
The application should load one release bundle by identifier and use it for the whole request: the prompt template at a given commit, the model ID, parameters and tool definitions. Changing what is live then means changing which bundle is selected, which is also the rollback. Assign users or conversations to canary or stable consistently, so one conversation does not switch prompts half way.

Render the template separately from calling the model, and fail on a missing variable. An empty `{customer_name}` or an empty document section produces a fluent answer built on nothing, with no error anywhere.

A useful log record:

```json
{"release": "triage-4c1d2e0", "model": "your-pinned-model-id",
 "input_tokens": 812, "output_tokens": 41, "latency_ms": 930,
 "stop_reason": "end", "valid": true}
```

(Values are illustrative; field names are your own.) Watch rates by release: invalid outputs, refusals, truncations and user corrections.

Plan for model retirement. Pinned versions are eventually withdrawn by providers, so track the announced dates and re-run the evaluation on the successor while the old one still works for comparison. A migration done on the last day has no baseline and no way back.

@@ soc-operations-zero-hero-m01-soc-tiers-and-workflows
== concepts
### How it works inside the alert pipeline
Sources send logs to a collector, which parses them into common field names and timestamps. Detection rules run against that stream or on a schedule over stored data. A match becomes an alert carrying the entities involved (user, host, address); related alerts are grouped into a case, and the case is what people own. Delay can enter at every stage, so an alert's event time and creation time should both be visible: a rule that runs hourly over logs that arrive late can report something ninety minutes old as new.

A worked escalation decision on the `jsmith` ticket. The analyst could spend an hour reading mail logs first, but the session is live. The criterion "successful login after many failures from an unknown source" is already met, so escalate immediately with what is known and let containment start while enrichment continues. A case with one failed login and no success would stay at tier 1.

A workflow failure to watch for is the case with no owner: tier 1 marks it escalated, tier 2 has not accepted it, and each believes the other has it. Require an explicit acceptance, and have the queue raise anything escalated but unacknowledged after a set number of minutes.

@@ soc-operations-zero-hero-m02-alert-triage-and-prioritization
== concepts
### How it works: from severity to priority
A common method is a small grid: rule severity on one side, asset and account importance on the other, and the cell gives the priority and response time. It only works if the inventory says which hosts matter, so enrichment is a lookup into data someone has to maintain.

A worked comparison: the same "malware detected" alert on a developer's test virtual machine and on the host holding the payroll database. The rule severity is identical; the second is first in the queue. Then check whether the tool blocked the file or merely observed it, which can move either one.

Triage in a fixed order: what exactly fired, is the entity known and important, has this happened before and how was it closed, what happened just before and after. For the address in the example, the last question found the successful login:

```bash
$ grep -E '203\.0\.113\.40|for deploy ' auth.log | tail -20
```

Then ask whether `deploy` should ever log in with a password. If it is an automation account that uses keys, a password success is itself a finding, and password authentication should be disabled for it.

A dangerous habit is closing as "previously seen false positive" by title alone. The attacker who triggers a familiar rule inherits its reputation. Compare the source, account and command with the earlier case, not just the rule name.

@@ soc-operations-zero-hero-m03-playbooks-and-runbooks
== concepts
### Anatomy of a playbook decision
A good decision point names the question, the evidence that answers it, who may answer and what happens when nobody can. "Did the user perform this login?" is answered by contacting the user through a channel the attacker does not control, such as a phone number from the directory taken before the incident. Email to the suspect mailbox is the wrong channel. If the user cannot be reached within the agreed time, the default should be written down, usually to contain, because revoking a session is reversible and data theft is not.

Order containment by what keeps access alive. A password change does not necessarily end sessions, API tokens, application consents or SSH keys. For a Linux account, check for keys added by the attacker:

```bash
$ sudo cat /home/jsmith/.ssh/authorized_keys
$ sudo crontab -l -u jsmith
```

Scheduled jobs survive a locked password too, and on many systems an expired account stops cron from running them, but verify rather than assume.

A playbook also fails when it is only ever read. Run it as a timed walk-through, with the real tools and the on-call person, and record every step where someone lacked a permission, a link or a name. Those are the edits.

@@ soc-operations-zero-hero-m04-threat-intelligence-feeds
== concepts
### How it works inside indicator matching
A feed delivers indicators with a type, first and last seen dates and often a confidence score. The platform normalises them, drops entries that would be harmful to match (your own addresses, private ranges, major shared services), and compares new events against the active set. Matching only new events misses the past, so when a fresh indicator arrives for a serious threat, search stored logs backwards too.

A worked decision on the proxy hit: `10.0.4.22` made a `CONNECT` to `198.51.100.7` and received 200, so the tunnel was established. Next find which process on that host opened it, whether other hosts did, and how much data moved. If the indicator is a month old and the address now hosts unrelated sites, record it and lower the feed's confidence.

A short exclusion step prevents self-inflicted outages:

```bash
$ grep -v -E '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' bad_ips.txt > bad_ips.clean
```

A failure to watch for is a feed that stops updating while matching carries on quietly. No new matches looks like safety. Monitor the age of the newest indicator per source and alert when it exceeds that feed's usual interval.

@@ soc-operations-zero-hero-m05-edr-and-network-detection
== concepts
### How it works inside the sensors
An endpoint agent hooks operating system events (process creation, file writes, network connections, module loads) through kernel facilities and streams them to a central service where behaviour rules run. Because it records continuously, you can ask what a process did before it was suspicious. A network sensor receives a copy of traffic from a tap or mirror port and produces connection, DNS and TLS records. If the mirror port is oversubscribed it drops packets without telling you, so check the sensor's drop counters.

Capture volatile evidence before acting, because `/proc` entries vanish with the process:

```bash
$ sudo ls -l /proc/4125/exe /proc/4125/cwd
$ sudo cat /proc/4125/cmdline | tr '\0' ' '
```

A link ending in "(deleted)" means the program removed its own file; a copy can still be read from `/proc/4125/exe` while it runs.

The response decision on the web server: isolating it stops the attacker and also takes the site down. Get the business owner's answer in advance for important hosts. Killing only `curl` leaves the vulnerable application in place, and the next request starts another shell, so isolate or block at the edge, then fix the entry point.

@@ soc-operations-zero-hero-m06-phishing-analysis
== concepts
### How it works: what each check actually compares
SPF checks the sending server's address against the record of the envelope (bounce) domain, which the reader never sees. DKIM verifies a signature for the domain named in the signature's `d=` value. DMARC asks whether at least one of those passed and matches the visible From domain. That is why a message can pass SPF for the sender's own domain while displaying yours in From, and why DMARC exists. Forwarding and mailing lists often break SPF, and sometimes DKIM, so a failure alone is not proof of an attack.

Read `Received` headers from the bottom up, trusting only those added by your own servers; anything below them can be forged.

Extract links without clicking. Mail bodies are often encoded, so decode first:

```bash
$ python3 -c 'import email,re; m=email.message_from_binary_file(open("report.eml","rb")); [print(u.replace("http","hxxp")) for p in m.walk() if p.get_content_maintype()=="text" for u in re.findall(r"https?://[^\s\"<>]+", p.get_payload(decode=True).decode(errors="replace"))]'
```

Compare the address in the `href` with the text shown to the user; a mismatch is a strong signal. Scoping is the step most often cut short: search by sender, subject and URL, since a campaign may vary one of them per recipient.

@@ soc-operations-zero-hero-m07-escalation-and-comms
== concepts
### How it works: severity drives the clock
A severity definition earns its place when it fixes actions, not adjectives. An example scheme: SEV1 means active compromise of critical systems or confirmed loss of sensitive data, page the lead and executive now, update every 30 minutes; SEV2 means a contained or single-account compromise, page the lead, update hourly; SEV3 is handled in working hours. Choose the higher level when in doubt and downgrade later, since a late upgrade loses hours.

A handover to an incident lead should fit in a few lines: what happened, what is affected, what has been done, what is needed from them and by when. "Possible issue with a user, looking into it" asks nothing and gets no action.

A decision worth rehearsing for the `jsmith` case: if the mailbox held customer personal data, involve privacy at once, while the question of access is still open. The regulatory clock runs from awareness, and they can only advise if they know.

A failure that damages the investigation is forwarding the suspicious email or password to a wide distribution list "for awareness". It spreads the malicious link and tells an insider or a watching attacker what you know. Share indicators defanged, with the sharing label, to named people.

@@ soc-operations-zero-hero-m08-metrics:-mttd-mttr
== concepts
### How it works: where the timestamps come from
Each metric is a subtraction between two recorded moments, so its quality depends on who records them. Detection and acknowledgement come from tools automatically. Start of activity is established during the investigation and often revised later, so the case needs a field for it that can be updated. Containment time is the weakest: unless someone marks it, the case closure time gets used, which may be days after the threat was stopped.

Split the response interval to find the constraint. If alerts wait 45 minutes to be acknowledged and containment takes 10 minutes after that, automation of containment is the wrong investment; coverage and alert volume are the problem.

A worked reading of the three cases above: the median of 2 hours describes the usual case; the 480 hour one is the finding. Ask which log source would have shown it on day one, and report that action next to the number.

A failure these metrics invite is improvement through omission. Undetected attacks contribute nothing to MTTD, so it can fall while you see less. Read it with coverage measures: exercise results, share of hosts reporting, and how many incidents were reported by outsiders, not by your own detections.

@@ soc-operations-zero-hero-m09-purple-team-exercises
== concepts
### How it works: following one event through the chain
A technique is only detected if every link holds: the host records it, the log is forwarded, the SIEM parses the fields the rule uses, the rule logic matches, the alert reaches a queue and someone acts. Test each link in order and record where it broke, because the fixes differ. In the SSH test the host link passed; search the SIEM for `nosuchuser` next.

Six failures may be below the rule's threshold, which is a useful result, not a bad test:

```yaml
detection:
  selection:
    message|contains: 'Invalid user'
  condition: selection
```

This is the selection part of a Sigma-style rule; counting by source address over a window is a correlation that depends on your platform. Decide the threshold from real data: too low and every internet scanner alerts, too high and a slow guess of one password across many accounts (password spraying) never trips it. Test that variation too, with one attempt against each of several test accounts.

Clean up afterwards: remove test accounts and files, and record the exercise window so that anyone reviewing logs later does not treat your six attempts as a real intrusion.

@@ soc-operations-zero-hero-m10-enterprise-soc-design
== concepts
### Anatomy of a SOC platform
The design has layers that can be sized separately: collection (agents, syslog receivers, cloud connectors), a buffering queue, parsing and normalisation, hot searchable storage, cheaper archive, the detection engine, and case management with automation. The queue matters because sources keep sending while the indexer is down or slow.

Size from measured volume. At 200 GB a day, 90 days searchable is about 18 TB of raw data before indexing overhead, compression and replicas, each of which changes the figure considerably by product, so measure with a week of your own data.

A worked decision on the two sources above: the firewall debug stream is 120 GB a day with no detections. Do not simply drop it. Check whether investigators have needed it; if so, send it to cheap archive and stop indexing it. The identity provider's 3 GB supports fourteen detections and deserves the higher availability.

A failure of design appears after growth: a mass event (a scan or an outage) multiplies log volume, ingestion falls behind and detection runs on data that is an hour old while dashboards look normal. Alert on ingestion lag, the difference between event time and index time, and decide which sources are prioritised when capacity runs short.

@@ security-engineering-zero-hero-m01-threat-modeling-and-attack-surfaces
== concepts
### Anatomy of a threat model session
Work element by element over the data flow diagram, asking the questions that fit each type. A process can be affected by all six STRIDE categories; a data flow mainly by tampering, disclosure and denial of service; a data store adds repudiation when it holds logs. This stops the session drifting to whatever attack was in the news.

A worked threat for the diagram: the payment provider sends a callback saying an order is paid. Who can send that request? Anyone who knows the URL, unless it is verified. The control is to check the provider's signature over the raw body, reject old timestamps, look the amount up server side and make processing idempotent so a replayed callback does not ship twice. That one arrow produced spoofing, tampering and replay.

Rate with words you can act on. Likely and severe: fix before release. Unlikely and severe: fix or add detection, with a date. Likely and minor: backlog. Record accepted risks with the person who accepted them and a date to look again.

A common failure is modelling the intended design while the running system differs: a debug port left open, an old API version still routed, a database reachable from the office network. Compare the diagram with what is actually listening and routed, and treat each difference as a finding in itself.

@@ security-engineering-zero-hero-m02-identity-mfa-and-sso-patterns
== concepts
### How it works inside token validation
An ID or access token in JWT form has three parts: a header naming the signing key, a set of claims and a signature. The relying party fetches the provider's public keys from the JWKS URI listed in the discovery document, picks the key matching the header's `kid`, verifies the signature with an algorithm it has chosen in advance, then checks `iss`, `aud` and `exp`. An API must never let the token itself decide the algorithm, and must reject unsigned tokens.

The three random values protect different things: `state` ties the response to the browser session that started it, `nonce` ties the ID token to that request, and the PKCE verifier ties the code to the client that asked for it.

A design decision is session lifetime. Self-contained access tokens cannot easily be withdrawn once issued, so keep them short (minutes) and revoke at the refresh token. Disabling an account then takes effect at the next refresh, and applications that keep their own long session cookie ignore it entirely until that cookie expires.

A failure after provider key rotation: every login breaks at once because an application stored one key in its configuration. Cache the JWKS and fetch again when an unknown `kid` appears.

@@ security-engineering-zero-hero-m03-secrets-management-and-vault
== concepts
### How it works inside Vault
Vault encrypts everything before writing it to storage. The key that does this is itself protected, and unsealing reconstructs what is needed to decrypt, either from several key shares held by different people or through a cloud or hardware key service. Each request carries a token; Vault finds the policies attached to it, matches the request path and required capability, performs the operation and writes the audit entry. If no enabled audit device can record it, Vault refuses the request.

An application identity in Kubernetes is configured as a role binding a service account to a policy:

```bash
$ vault auth enable kubernetes
$ vault write auth/kubernetes/config kubernetes_host=https://kubernetes.default.svc
$ vault write auth/kubernetes/role/shop bound_service_account_names=shop bound_service_account_namespaces=shop policies=shop ttl=1h
```

The config line shown suits Vault running inside the same cluster.

A decision: the application reads secrets itself, or an agent writes them to a file. The agent keeps Vault code out of the application and renews leases, but the application must then notice the file changing. A database password that rotates while the connection pool keeps the old one produces errors exactly one lease period after deployment.

Test revocation too: `vault lease revoke -prefix database/creds/shop` should stop those credentials working.

@@ security-engineering-zero-hero-m04-tls-certificates-and-mtls
== concepts
### How it works inside chain validation
The client builds a path from the leaf to a root it already trusts. For each step it verifies the signature with the issuer's public key, checks the validity dates and that the issuer is allowed to sign certificates, and for the leaf that the requested name is in the SAN list and the key usage fits. Separately, the handshake proves the server holds the private key by signing data from this connection, so a copied certificate alone is useless.

A small private CA shows mTLS end to end:

```bash
$ openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=demo-ca' -keyout ca.key -out ca.pem
$ openssl req -newkey rsa:2048 -nodes -subj '/CN=client1' -keyout c.key -out c.csr
$ printf 'extendedKeyUsage=clientAuth\n' > ext.cnf
$ openssl x509 -req -in c.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 7 -extfile ext.cnf -out c.pem
$ curl --cert c.pem --key c.key https://api.example.com/
```

The server must be configured to require certificates from `demo-ca`. Authentication is then settled, but authorisation is not: the server still has to decide what `client1` may do, and a CA that signs anything for anyone makes the check meaningless.

The decision that hurts later is rotation of the CA itself. Distribute the new root to every trust store first, then issue from it, then remove the old one. In the other order, services stop trusting each other all at once.

@@ security-engineering-zero-hero-m05-container-and-supply-chain-security
== concepts
### How it works inside the restrictions
Each flag in the example closes a different route. `--user` means a flaw in the program does not start with root. `--cap-drop ALL` removes powers such as changing file ownership or raw sockets. `no-new-privileges` stops a setuid binary regaining them. `--read-only` prevents dropping a tool into the image's filesystem. A default seccomp profile separately blocks a set of system calls; `--privileged` switches most of this off at once.

The same intent in a Kubernetes pod:

```yaml
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: ["ALL"]}
  seccompProfile: {type: RuntimeDefault}
```

This goes on a container. A common first failure is that a server cannot bind port 80 as an ordinary user; listen on 8080 and map the Service port, rather than adding privileges back.

A decision on scanning: blocking every finding stops all releases, because base images nearly always carry some. Block critical and high findings that have a fix available, record exceptions with an expiry date, and rebuild images regularly, since an image that passed last month gains new known vulnerabilities without changing.

@@ security-engineering-zero-hero-m06-siem-detection-and-incident-response
== concepts
### How it works inside a detection
An agent reads the log and forwards each line. The pipeline parses it into fields (time, host, user, source address), and rules evaluate fields, not text. When parsing fails, the event is usually still stored but no field-based rule matches it, which is a silent gap. Watch parse failure counts and test rules with real sample lines.

A threshold version of the SSH rule, expressed as a query over stored events: group failed logins by source address in a ten minute window and alert above a count. The same grouping can be tried on a file:

```bash
$ grep 'Failed password' /var/log/auth.log | grep -oE 'from [0-9a-fA-F.:]+' | sort | uniq -c | sort -rn | head -3
```

Then pick the number from your own data. A useful second rule is rarer and far more serious: many failures followed by a success from the same address.

The containment decision depends on what you still need to learn. Powering off a host loses memory and running connections; isolating it at the network keeps both. Prefer isolation, collect evidence, hash what you collect, and only then rebuild.

A failure in eradication is cleaning the host but not the credential. If a key or password was read from it, rebuilding the machine leaves the attacker able to walk back in elsewhere.

@@ security-engineering-zero-hero-m07-waf-ddos-and-edge-protection
== concepts
### How it works: filtering in layers
Traffic reaches the nearest edge location because many sites announce the same address. Floods of packets are dropped there by protocol checks before any connection reaches you. For HTTP, the edge terminates TLS, so it can read the request, apply WAF and rate rules and answer from cache. The origin should accept connections only from the edge, by address allow list, a private tunnel or a client certificate the edge presents.

Reading the rate example: `rate=5r/m` refills one token every 12 seconds. With `burst=3 nodelay`, four requests pass immediately, so a person mistyping a password is fine, while a script gets about five a minute per address. A botnet with 10,000 addresses still gets about 50,000 attempts a minute, so login also needs limits per account and MFA.

The harder attack looks legitimate: repeated expensive requests, such as searches with no results to cache. Volume is modest and signatures match nothing. Defences are cost-based limits on those endpoints, caching where possible and shedding work early.

A check worth running before you need it:

```bash
$ curl -s -o /dev/null -m 5 -w '%{http_code}\n' --resolve shop.example.com:443:203.0.113.10 https://shop.example.com/
```

Run it from outside, with your origin's address in place of the example. Any HTTP response means attackers can bypass the edge; you want a timeout or refusal.

@@ security-engineering-zero-hero-m08-compliance-frameworks-soc2-iso
== concepts
### How it works inside an audit
For an operating-effectiveness test the auditor takes the whole population for the period (every merged change, every leaver), selects a sample and asks for evidence on each. Two things therefore matter: that you can produce a complete population from a system, and that each item left a record when it happened. A screenshot taken today cannot prove that an approval happened in March.

A worked response to pull request 208 in the example. Do not add a retrospective approval and present it as timely. Record the exception: who merged, why the rule allowed it, a review done now and labelled as late, and the fix, such as branch protection that applies to administrators too. An exception that was found and handled shows the control environment working.

Automate the population check so the gap is found in days:

```bash
$ gh api repos/{owner}/{repo}/branches/main/protection --jq '{reviews: .required_pull_request_reviews.required_approving_review_count, admins: .enforce_admins.enabled}'
```

(Repositories using rulesets expose this through the rules API instead.)

A common failure concerns leavers: the identity provider account is disabled on the day, but a database user, an SSH key and a personal access token remain. The control as written said "access removed", so the inventory of systems it covers is part of the control.

@@ security-engineering-zero-hero-m09-purple-team-exercises
== concepts
### How it works: from action to record
Detection of the crontab change depends on which layer can see it. The cron daemon and the `crontab` tool may log the replacement to syslog or the journal, but a file dropped straight into `/etc/cron.d/` leaves no such message. File auditing covers that case:

```bash
$ sudo auditctl -w /etc/cron.d/ -p wa -k cron_persist
$ sudo auditctl -w /var/spool/cron/ -p wa -k cron_persist
$ sudo ausearch -k cron_persist -i | tail
```

These watches need `auditd` running and last until reboot unless added to the rules files. The spool path differs in layout between distributions, which is why the parent directory is watched.

On a system using the journal, search it as well as the text files:

```bash
$ journalctl --since '10 min ago' | grep -i cron
```

A decision: a rule on every crontab edit is noisy on hosts where deployment tools write cron entries. Scope by account and process, for example alerting when a web service user or a shell launched by a web server makes the change.

A failure of exercises is testing only what is already covered. Choose some techniques you expect to miss; a run where everything is detected has taught little and may mean the tests are too familiar.

@@ security-engineering-zero-hero-m10-security-automation-in-ci-cd
== concepts
### How it works: what a gate really is
A check blocks a merge only when three things line up: the tool exits non-zero on a finding, the job propagates that exit status, and branch protection requires that job. Break any one and the pipeline shows results that stop nothing. Test the gate once by opening a pull request containing a deliberate, harmless finding and confirming that merging is refused.

Trust level matters as well. A `pull_request` run from a fork gets a read-only token and no secrets, which is safe for scanning untrusted code. `pull_request_target` runs with the base repository's permissions; checking out and executing the fork's code there hands those permissions to a stranger.

A worked exception: `pip-audit` reports a flaw with no fixed release. Removing the step loses all future coverage. Ignore that one identifier, with the reason and a review date in the file:

```yaml
      # no fix yet; parser not reachable with user input; review 2027-03-01
      - run: pip-audit -r requirements.txt --ignore-vuln GHSA-xxxx-xxxx-xxxx
```

(The identifier is a placeholder.) Secret scanning needs history: a default checkout fetches one commit, so a credential added and deleted within the branch is missed unless the scanner is given `fetch-depth: 0`, and even then rotation is the only real fix.

@@ ansible-playbooks-and-tasks
== concepts
### How it works: from playbook to changed host
```mermaid
flowchart TD
  pb["playbook: plays and tasks"] --> facts["gather facts from each host"]
  inv["inventory: which hosts"] --> facts
  facts --> task["next task: run module on every targeted host"]
  task --> st{"already in desired state?"}
  st -- "yes" --> ok["report ok"]
  st -- "no" --> ch["make the change, report changed, queue any handler"]
  ok --> more{"more tasks?"}
  ch --> more
  more -- "yes" --> task
  more -- "no" --> h["run notified handlers, then PLAY RECAP"]
```

Each task finishes across the targeted hosts (in batches set by the fork limit) before the next begins, so a later step can rely on an earlier one. The check before the change is why a second run is safe, and why `command` and `shell` tasks, which cannot know the desired state, report changed every time unless you guard them with `creates` or `changed_when`.

@@ linux-hardening-ssh-security
== concepts
### How it works: the layers a login attempt passes
```mermaid
flowchart LR
  a["connection from internet"] --> fw{"firewall allows port?"}
  fw -- "no" --> drop["dropped"]
  fw -- "yes" --> sshd{"sshd: key valid and user allowed?"}
  sshd -- "no" --> fail["logged failure, possible ban"]
  sshd -- "yes" --> user["ordinary user"] --> sudo["sudo for single commands, logged"]
```

Each layer is there for the day another one is misconfigured. Verify what `sshd` actually applies with `sudo sshd -T`: it uses the first value it reads for most settings, so an earlier file in `sshd_config.d` (some cloud images ship one) can override your `90-hardening.conf`.

@@ nmap-network-reconnaissance-intro
== concepts
### How it works: what a SYN scan concludes
```mermaid
sequenceDiagram
  participant N as nmap
  participant T as target port
  N->>T: SYN
  alt port open
    T-->>N: SYN/ACK
    N->>T: RST (handshake not completed)
  else port closed
    T-->>N: RST
  else filtered
    Note over N,T: no reply, or ICMP unreachable, even after retries
  end
```

A port state is an inference from replies as seen from where you scan, not a property of the host alone. That is why the same server can show `open` from its own subnet and `filtered` from outside, and why a scan record should note the source.

@@ sql-for-analytics-group-by-window-functions
== concepts
### How it works: the logical order of a query
```mermaid
flowchart LR
  f["FROM and JOIN"] --> w["WHERE: filter rows"] --> g["GROUP BY: form groups"] --> h["HAVING: filter groups"] --> win["window functions"] --> s["SELECT list and DISTINCT"] --> o["ORDER BY"] --> l["LIMIT"]
```

This order explains the rules that otherwise look arbitrary. `WHERE` cannot test `SUM(amount)` because no groups exist yet, and it cannot test `rnk` because window functions run later, which is why ranking is filtered in an outer query. The database may execute the steps differently, but the result must be as if it followed this order.

@@ cicd-first-github-actions-pipeline
== concepts
### How it works: from push to result
```mermaid
flowchart LR
  ev["push or pull request"] --> wf["workflow file in .github/workflows"] --> test["job build-and-test on a fresh runner"]
  test -- "fails" --> stop["red check, delivery skipped"]
  test -- "passes and ref is main" --> del["job deliver on another fresh runner"]
  test -- "passes on a pull request" --> green["green check for reviewers"]
```

Each job starts on a clean machine, so `deliver` has to check out the code and install anything it needs again. In particular, add setup and `npm ci` steps to the delivery job before `npm run build`, or pass the built files as an artifact, because nothing installed by the test job is there.

@@ observability-fundamentals-metrics-logs-alerts
== concepts
### How it works: from a request to a page
```mermaid
flowchart LR
  req["request"] --> svc["instrumented service"]
  svc --> m["metrics: counters and histograms"] --> rule["SLO alert rule"] --> page["page on-call"]
  svc --> t["traces: spans with trace ID"]
  svc --> lg["structured logs with trace ID"]
  page --> m
  m --> t --> lg
```

Metrics drive the alert because they are cheap enough to evaluate continuously for every request. The shared trace ID is what makes the last two steps a lookup instead of a search by timestamp and guesswork, so it is worth adding before you need it.

@@ git-rebase-and-resolving-merge-conflicts
== concepts
### How it works: commits before and after a rebase
```mermaid
flowchart LR
  A["A"] --> B["B: main was here"] --> C["C: new on main"]
  B --> D["D: feature"] --> E["E: feature"]
  C --> D2["D': replayed"] --> E2["E': replayed"]
```

`D'` and `E'` carry the same changes as `D` and `E` but have a different parent, so they get new hashes. The originals remain reachable through `git reflog` for a while, which is how you recover from a rebase you regret: `git reset --hard` to the earlier entry, after checking you have no uncommitted work.

@@ mysql-getting-started-databases-tables-crud
== concepts
### How it works: what happens to a statement
```mermaid
flowchart LR
  c["client or application"] -- "SQL over socket or TCP" --> srv["mysqld: authenticate and check privileges"] --> opt["parse and choose a plan"] --> inno["InnoDB: buffer pool, redo log"] --> disk[("data files")]
```

The server, not the client, checks permissions and protects the data, which is why many applications can share one database safely. By default each statement commits on its own, so a mistaken `DELETE` is permanent; run `START TRANSACTION` first when you want the chance to `ROLLBACK`.

@@ nodejs-fundamentals-runtime-modules-npm
== concepts
### How it works: one thread and an event loop
```mermaid
flowchart LR
  code["your JavaScript on the main thread (V8)"] -- "starts I/O" --> libuv["libuv: operating system and thread pool"]
  libuv -- "completion" --> q["callback queue"] --> loop["event loop"] --> code
```

Node does not wait for a file or socket; it starts the operation and runs the callback or resumes the `await` when it finishes. That is why one process can serve many slow connections, and also why a long calculation or a synchronous call such as `readFileSync` inside a request handler stalls everyone else.

@@ postgresql-sql-basics
== concepts
### How it works: how a query shapes rows
```mermaid
flowchart LR
  emp[("employees")] --> join["JOIN on matching ids"]
  inc[("incidents")] --> join
  join --> where["WHERE keeps rows"] --> grp["GROUP BY summarises"] --> ord["ORDER BY sorts"] --> lim["LIMIT trims"]
```

You state which result you want and the database decides how to fetch it. Keeping these logical steps in mind tells you where a condition belongs. Note that `resolved = 0` in this guide's examples assumes an integer column; PostgreSQL will not compare a `boolean` column with 0, so there you write `WHERE NOT resolved`.

@@ postgresql-getting-started-psql-and-tables
== concepts
### How it works: server, databases and schemas
```mermaid
flowchart TD
  psql["psql client"] -- "connects to one database" --> srv["PostgreSQL server"]
  srv --> shop[("database shop")]
  srv --> pg[("database postgres")]
  shop --> pub["schema public"] --> t["table products"]
```

A connection belongs to a single database, which is why `\c` opens a new connection and a query cannot simply join tables across two databases. Schemas divide one database into namespaces that can be joined, so prefer them when the data belongs together.

@@ postgresql-indexes-and-explain-faster-queries
== concepts
### How it works: how the planner picks a path
```mermaid
flowchart TD
  q["query"] --> stats["table statistics from ANALYZE"] --> est{"how many rows match?"}
  est -- "few" --> idx["index scan: walk B-tree, fetch those rows"]
  est -- "moderate" --> bm["bitmap scan: collect locations, read pages in order"]
  est -- "most of the table" --> seq["sequential scan"]
```

The planner compares estimated costs, so an index is only an option it may decline. That is why stale statistics lead to poor plans, and why every index must earn its keep: it is also updated by writes to the table and takes disk space.

@@ python-fundamentals-for-beginners
== concepts
### How it works and why it matters: from source file to result
```mermaid
flowchart LR
  src["your file.py"] --> comp["interpreter compiles it to bytecode"] --> vm["interpreter runs the bytecode, line order as written"] --> out["output"]
  comp -- "syntax error" --> e1["nothing runs"]
  vm -- "runtime error" --> e2["traceback: earlier lines already ran"]
```

When you run `python3 file.py`, the whole file is first checked and compiled, then executed from the top. This explains two kinds of failure that look alike to a beginner: a missing colon or bad indentation stops the program before any line runs, while a misspelled variable name fails only when that line is reached. Read a traceback from the bottom, where the error type and message are, then look at the line number above it.

@@ python-functions-and-comprehensions
== concepts
### How it works: what happens during a call
```mermaid
flowchart LR
  def["def runs: function object and defaults are created once"] --> call["each call: new local names"]
  call --> bind["bind positional, keyword, *args and **kwargs"] --> body["run the body"] --> ret["return a value, or None"]
```

Because default values are evaluated when `def` runs rather than at each call, a list or dictionary used as a default is shared between calls. Use `None` as the default and create the object inside the body, and each caller gets a fresh one.

@@ react-fundamentals-components-jsx-props-state
== concepts
### How it works: the render cycle
```mermaid
flowchart LR
  ev["user event"] --> set["call state setter"] --> render["React calls the component again"] --> diff["compare new description with previous"] --> dom["update only changed DOM nodes"] --> ev
  parent["parent renders"] -- "new props" --> render
```

The setter does not change the variable you are holding; it asks for a new render, in which `useState` returns the new value. That is why logging `count` straight after `setCount` shows the old number, and why mutating an array or object in place may not re-render at all: pass a new one.

@@ sqlite-getting-started-zero-config-database
== concepts
### How it works: a library and a file
```mermaid
flowchart LR
  app["application process with SQLite library"] --> pager["pager: page cache and transactions"] --> file[("shop.db")]
  pager --> jrnl["rollback journal or write-ahead log"]
  other["another process"] --> file
```

There is no server to arbitrate, so processes coordinate through file locks: many can read, but only one can write at a time. The journal or log is what lets a transaction survive a crash, so never delete those side files or copy only the main database while it is in use; use `.backup` instead.
