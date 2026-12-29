@@ 1 Charts, releases, and repositories
== why
A chart packages Kubernetes manifests with default values; installing it creates a release with a revision history you can roll back.

```mermaid
flowchart LR
  repo["repository / OCI registry"] --> chart["chart"] --> rel["release: web, revision 1, 2, 3"] --> objs["cluster objects"]
  vals["values"] --> rel
```
== concepts
- **Chart layout** — `Chart.yaml` describes the chart, `values.yaml` holds defaults and `templates/` holds the manifests to render.
- **version and appVersion** — `version` numbers the chart itself; `appVersion` describes the application it installs.
- **Release name and namespace** — A release is identified by both, so the same chart can be installed several times side by side.
- **Revisions** — Every install, upgrade and rollback adds a numbered revision; a rollback creates a new one with an earlier configuration.
== example
```bash
$ helm create web
Creating web
$ helm install web ./web -n shop --create-namespace
NAME: web
STATUS: deployed
REVISION: 1
$ helm upgrade web ./web -n shop --set replicaCount=3
$ helm history web -n shop
$ helm rollback web 1 -n shop
Rollback was a success! Happy Helming!
```
== fail
**1. `cannot re-use a name that is still in use`.**

A release with that name exists. Use `helm upgrade --install`.

**2. `helm list` shows nothing.**

Wrong namespace; add `-n` or `-A`.

**3. `another operation is in progress`.**

A release is stuck pending after an interrupted run. Check history and roll back.
== real
Pipelines use `helm upgrade --install --atomic --wait` so a failed upgrade reverts itself. Helm 4 renames `--atomic` to `--rollback-on-failure`.
== quiz
? What is a release?
+ An installed instance of a chart
- A chart file
- A repository
- A container image
= It has revisions.
? Command that installs or upgrades?
+ helm upgrade --install
- helm template
- helm lint
- helm pull
= One command for both.

@@ 2 Templates, values, and helpers
== why
Templates are manifests with placeholders filled from values, so one chart serves many environments. Helpers hold repeated snippets such as names and labels.

```mermaid
flowchart LR
  v["values.yaml + -f + --set"] --> t["templates/*.yaml with _helpers.tpl"] --> y["rendered YAML"] --> api["API server"]
```
== concepts
- **Built-in objects** — `.Values`, `.Release`, `.Chart` and `.Capabilities` give templates their data about configuration, the release and the cluster.
- **Named templates** — A block declared with `define` in `_helpers.tpl` is reused with `include`, whose output can be piped to other functions.
- **Control structures** — `if`, `with` and `range` add conditions and loops; `with` and `range` change what `.` refers to.
- **required function** — `required` stops rendering with your message when a value that has no sensible default is missing.
== example
```bash
$ cat web/templates/cm.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .Release.Name }}-config
  labels:
    {{- include "web.labels" . | nindent 4 }}
data:
  LOG_LEVEL: {{ .Values.logLevel | default "info" | quote }}
$ helm template web ./web --set logLevel=debug -s templates/cm.yaml
$ helm lint ./web
1 chart(s) linted, 0 chart(s) failed
```

Precedence, lowest first: chart `values.yaml`, `-f` files in order, then `--set`.
== fail
**1. `error converting YAML to JSON`.**

Indentation. Render with `helm template --debug` and use `nindent`.

**2. `nil pointer evaluating interface`.**

A nested value is missing. Provide a default for the parent.

**3. A number becomes a different type.**

Quote strings; use `--set-string`.
== real
Keep templates simple; heavy logic in YAML is hard to review.
== quiz
? Which wins?
+ --set
- values.yaml in the chart
- The first -f file
- The template default
= It has the highest precedence.
? Command to see the YAML without installing?
+ helm template
- helm status
- helm rollback
- helm repo add
= It renders locally.

@@ 3 Hooks and lifecycle
== why
Hooks run resources at points in a release, such as a database migration before an upgrade.

```mermaid
flowchart LR
  up["helm upgrade"] --> pre["pre-upgrade Job"] --> ok{"succeeded?"}
  ok -- yes --> apply["apply manifests"] --> post["post-upgrade"]
  ok -- no --> fail["upgrade fails"]
```
== concepts
- **Hook events** — `pre-` and `post-` hooks exist for install, upgrade, rollback and delete.
- **Hook weight** — Hooks for the same event run in ascending weight order.
- **Hook resource ownership** — Hook objects are not tracked as part of the release, so uninstall does not remove them; delete policies or a Job TTL do.
- **Waiting for completion** — Helm waits for a hook Job to succeed before continuing, within the `--timeout` limit.
== example
```bash
$ cat web/templates/migrate.yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: {{ .Release.Name }}-migrate
  annotations:
    "helm.sh/hook": pre-upgrade,pre-install
    "helm.sh/hook-weight": "0"
    "helm.sh/hook-delete-policy": before-hook-creation,hook-succeeded
spec:
  backoffLimit: 1
  template:
    spec:
      restartPolicy: Never
      containers: [{name: migrate, image: "{{ .Values.image }}", args: ["migrate"]}]
$ helm get hooks web -n shop
```
== fail
**1. `timed out waiting for the condition`.**

The hook job did not finish; read its pod logs.

**2. The job cannot use a ConfigMap from the chart.**

Hooks run before normal resources on install; make it a hook with a lower weight.

**3. Old hook jobs remain.**

No delete policy.
== real
Migrations must be backward compatible, because rollback does not undo them.
== quiz
? Does helm rollback reverse a database migration?
+ No
- Yes, always
- Only for Jobs
- Only with --wait
= It restores manifests, not data.
? Annotation that marks a hook?
+ helm.sh/hook
- kubectl.kubernetes.io/restartedAt
- app.kubernetes.io/name
- helm.sh/chart
= It says when the resource runs.

@@ 4 Dependencies and subcharts
== why
A chart can depend on other charts, for example a cache. Parent values configure them under the dependency's name.

```mermaid
flowchart LR
  parent["web chart"] --> dep["redis subchart"]
  v["values: redis.enabled, redis.auth..."] --> dep
```
== concepts
- **Condition and tags** — These switch optional dependencies on or off from values.
- **Alias** — Installs the same dependency more than once, or under a different values key.
- **Global values** — Keys under `global` are visible to the parent and every subchart.
- **update and build** — `helm dependency update` resolves versions and rewrites the lock file; `helm dependency build` downloads what the lock file records.
== example
```bash
$ cat web/Chart.yaml
apiVersion: v2
name: web
version: 0.2.0
dependencies:
  - name: redis
    version: 19.x.x
    repository: oci://registry-1.docker.io/bitnamicharts
    condition: redis.enabled
$ helm dependency update ./web
$ ls web/charts
```

The version range is an example; check what the publisher currently offers and its terms.
== fail
**1. `found in Chart.yaml, but missing in charts/ directory`.**

Run `helm dependency build`.

**2. Values for the subchart are ignored.**

Not nested under its name or alias.

**3. Builds change by themselves.**

A wide version range without a committed `Chart.lock`.
== real
For important data stores, many teams install them as separate releases with their own lifecycle.
== quiz
? Which file pins resolved dependency versions?
+ Chart.lock
- values.yaml
- NOTES.txt
- .helmignore
= Commit it.
? Configure a subchart named redis under which key?
+ redis
- subchart
- dependencies
- global only
= Parent values are scoped by name.

@@ 5 Testing with helm unittest
== why
Template logic can break quietly. Unit tests assert on rendered YAML without a cluster; `helm test` checks a running release.

```mermaid
flowchart LR
  lint --> unit["helm unittest"] --> dry["server dry-run"] --> install --> ht["helm test"]
```
== concepts
- **helm lint** — Checks a chart for structural problems and questionable practices before anything is rendered in a cluster.
- **Test suite** — A YAML file under `tests/` that sets values and asserts properties of the rendered documents.
- **Snapshot assertion** — Stores rendered output and fails when it changes, so an intended change must be accepted deliberately.
- **Release test** — A hook resource run by `helm test`; a zero exit status means success.
== example
```bash
$ helm plugin install https://github.com/helm-unittest/helm-unittest.git   # Helm 4: add --verify=false
$ cat web/tests/deploy_test.yaml
suite: deployment
templates: [deployment.yaml]
tests:
  - it: uses the replica count
    set: {replicaCount: 4, autoscaling.enabled: false}
    asserts:
      - equal: {path: spec.replicas, value: 4}
$ helm unittest ./web
$ helm install web ./web --dry-run=server
```

The server dry run sends manifests to the API for validation without creating them.
== fail
**1. Test passes while the chart fails to install.**

Unit tests do not validate against the API schema.

**2. `helm test` finds nothing.**

No pod annotated `helm.sh/hook: test`.

**3. CI differs from local.**

Plugin versions.
== real
Test the values files you actually deploy, not only defaults.
== quiz
? Does helm unittest need a cluster?
+ No
- Yes
- Only for hooks
- Only with OCI
= It renders and asserts.
? What validates against the real API without creating objects?
+ --dry-run=server
- helm lint
- helm template only
- helm history
= The server checks the schema.

@@ 6 OCI registries and signing
== why
Charts can be stored in the same registries as images, with the same access control, and signed so consumers can verify them.

```mermaid
flowchart LR
  pkg["helm package"] --> push["helm push oci://"] --> reg --> pull["helm install oci://"]
  sign["signature"] --> reg
```
== concepts
- **Chart as OCI artifact** — The chart name and version become the repository and tag in the registry.
- **helm registry login** — Stores credentials used for OCI pushes and pulls.
- **Provenance file** — `helm package --sign` writes a `.prov` file containing a signed checksum, which `--verify` or `helm verify` checks.
- **Package contents** — `helm package` includes the chart directory minus what `.helmignore` excludes.
== example
```bash
$ helm registry login registry.example.com
$ helm package ./web
Successfully packaged chart and saved it to: ./web-0.2.0.tgz
$ helm push web-0.2.0.tgz oci://registry.example.com/charts
Pushed: registry.example.com/charts/web:0.2.0
Digest: sha256:...
$ helm install web oci://registry.example.com/charts/web --version 0.2.0
```

OCI registries are not added with `helm repo add`. Signing is done with `helm package --sign` (GPG provenance) or with cosign on the pushed artifact.
== fail
**1. `unauthorized`.**

Not logged in or no push permission.

**2. Same version pushed with new content.**

Make versions immutable.

**3. Verification is skipped.**

Nothing enforces it at install.
== real
Bump the chart version on every change; CI can reject a change that does not.
== quiz
? How are OCI charts referenced?
+ oci:// URL with --version
- helm repo add then name
- A Git URL only
- docker run
= No index file is used.
? Why immutable versions?
+ The same version always means the same chart
- Registries require it
- To save space
- Helm cannot upgrade otherwise
= Reproducibility.

@@ 7 GitOps with Helm
== why
A GitOps controller renders the chart from values in Git and keeps the cluster matching, so changes are pull requests.

```mermaid
flowchart LR
  git["values-prod.yaml in Git"] --> ctl["Argo CD / Flux"] --> cluster
```
== concepts
- **HelmRelease** — A Flux object describing which chart, version and values should be installed; the helm controller acts on it.
- **Source object** — A HelmRepository, OCIRepository or GitRepository tells Flux where the chart comes from.
- **Remediation** — A HelmRelease can be configured to retry or roll back when an install or upgrade fails.
- **Values from the cluster** — `valuesFrom` reads values from ConfigMaps or Secrets, keeping sensitive data out of the release file.
== example
```bash
$ cat release.yaml
apiVersion: helm.toolkit.fluxcd.io/v2
kind: HelmRelease
metadata: {name: web, namespace: shop}
spec:
  interval: 10m
  chart:
    spec:
      chart: web
      version: 0.2.0
      sourceRef: {kind: HelmRepository, name: acme}
  values: {replicaCount: 3}
$ flux get helmreleases -n shop
```

Flux performs real Helm releases; Argo CD renders with `helm template` and applies.
== fail
**1. Manual `helm upgrade` is reverted.**

The controller owns the release.

**2. A release is stuck failing to reconcile.**

Read the status conditions for the Helm error.

**3. Random template output causes endless diffs.**

Do not generate passwords in templates.
== real
Promotion between environments is a change to the version in the next environment's file.
== quiz
? Who should change a GitOps-managed release?
+ A commit to Git
- A manual helm upgrade
- kubectl edit
- The registry
= Git is the source of truth.
? Argo CD uses which Helm operation?
+ helm template, then applies
- helm install
- helm test
- none
= So helm list stays empty.

@@ 8 Multi-env promotion
== why
One chart, one values file per environment: differences stay visible and small.

```mermaid
flowchart LR
  c["chart 0.3.0"] --> dev["values-dev"] --> stg["values-staging"] --> prod["values-prod"]
```
== concepts
- **Values layering** — Put common settings in chart defaults and only the differences in each environment file.
- **upgrade --install** — One command that works for a first deployment and every later one, which keeps pipelines simple.
- **reset-then-reuse-values** — `--reset-then-reuse-values` starts from the new chart's defaults, reapplies the last release's overrides and then merges new ones.
- **Environment namespaces** — Separate namespaces or clusters keep release names, permissions and quotas apart.
== example
```bash
$ ls web/env
dev.yaml  prod.yaml  staging.yaml
$ helm upgrade --install web ./web -n shop -f web/env/staging.yaml --atomic --wait
$ diff <(helm template web ./web -f web/env/staging.yaml) <(helm template web ./web -f web/env/prod.yaml)
```

The diff shows exactly how production will differ.
== fail
**1. A setting exists in staging only.**

It was forgotten in prod. Put shared values in the chart defaults.

**2. `--reuse-values` keeps stale settings.**

Pass the full values files each time.

**3. Secrets in values files.**

Use an external secret store or encrypted values.
== real
Promote the same chart version and image digest; change only configuration.
== quiz
? Risk of --reuse-values?
+ New chart defaults are not applied
- Faster upgrades
- Secrets are removed
- History is lost
= It carries forward old values.
? What differs between environments ideally?
+ Only configuration
- The image build
- The chart source
- The templates
= Same artifact, different values.

@@ 9 Performance at scale
== why
Helm stores each revision as a Secret in the namespace. Very large charts and long histories slow operations and can hit object size limits.

```mermaid
flowchart LR
  up["upgrades"] --> hist["secrets sh.helm.release.v1.web.vN"] --> limit["1 MiB object limit"]
```
== concepts
- **Release record** — The chart, values and rendered manifest are compressed and stored together for each revision.
- **Storage driver** — `HELM_DRIVER` selects where records live; Secrets are the default and ConfigMaps and SQL are alternatives.
- **History limit** — `helm upgrade` keeps 10 revisions by default, and `--history-max 0` removes the limit.
- **Wait and timeout** — `--wait` holds until resources are ready, and `--timeout`, five minutes by default, bounds each Kubernetes operation.
== example
```bash
$ kubectl get secrets -n shop -l owner=helm
NAME                        TYPE                 DATA   AGE
sh.helm.release.v1.web.v1   helm.sh/release.v1   1      3d
sh.helm.release.v1.web.v2   helm.sh/release.v1   1      2d
$ helm upgrade web ./web -n shop --history-max 10
```
== fail
**1. `Too long: must have at most 1048576 bytes`.**

The release record is too big: split the chart or add files to `.helmignore`.

**2. Hundreds of old secrets.**

The history limit was removed (`--history-max 0`). Set a positive value; `helm upgrade` defaults to 10.

**3. Upgrades time out.**

`--wait` with slow rollouts; raise `--timeout` or fix readiness.
== real
Several small releases are easier to upgrade and roll back than one umbrella chart for everything.
== quiz
? Where is release history stored by default?
+ Secrets in the release namespace
- On your laptop
- In etcd snapshots only
- In the registry
= One Secret per revision.
? What bounds history growth?
+ --history-max
- --wait
- --atomic
- --debug
= It prunes old revisions.

@@ 10 Enterprise chart governance
== why
Shared charts affect many teams. Governance means owners, versioning rules, review and policy checks on rendered output.

```mermaid
flowchart LR
  pr --> lint --> unit --> pol["policy check on rendered YAML"] --> pub["publish signed version"] --> consumers
```
== concepts
- **Semantic chart versions** — Incompatible changes raise the major number, new options the minor and fixes the patch.
- **Library chart** — A chart of type `library` that offers named templates to others and installs nothing itself.
- **Deprecation** — `deprecated: true` in `Chart.yaml` tells users to move away before the chart stops being maintained.
- **Rendered-output policy** — Checking the final YAML catches unsafe settings regardless of which value or template produced them.
== example
```bash
$ helm template web ./web -f web/env/prod.yaml | conftest test -
$ cat web/values.schema.json
{"$schema":"https://json-schema.org/draft-07/schema#","type":"object","required":["replicaCount"],
 "properties":{"replicaCount":{"type":"integer","minimum":1}}}
$ helm template web ./web --set replicaCount=0
Error: values don't meet the specifications of the schema(s) in the following chart(s):
```

The schema rejects bad input before anything is applied.
== fail
**1. A minor version breaks consumers.**

Follow semantic versioning and document value changes.

**2. Teams fork the shared chart.**

It is too rigid or unowned; accept contributions.

**3. Privileged settings slip through.**

Enforce policy at admission as well as in CI.
== real
A library chart provides standard labels, probes and security settings that service charts include.
== quiz
? What validates values before rendering?
+ values.schema.json
- NOTES.txt
- Chart.lock
- .helmignore
= It is a JSON Schema.
? A breaking change to values needs?
+ A major version bump
- A patch bump
- No bump
- A new cluster
= Consumers rely on the signal.
