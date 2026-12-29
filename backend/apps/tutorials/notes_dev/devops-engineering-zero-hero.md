@@ 1 DevOps culture and DORA metrics
== why
DevOps removes the wall between people who write software and people who run it: one team, shared goals, automation in between. DORA research gives five measures of delivery: change lead time, deployment frequency, failed deployment recovery time, change fail rate and deployment rework rate.

```mermaid
flowchart LR
  idea["change"] --> commit --> deploy["production"] --> feedback["metrics and incidents"] --> idea
```
== concepts
- **Throughput measures** — Change lead time, deployment frequency and failed deployment recovery time (formerly time to restore service) describe how quickly changes and fixes reach users.
- **Instability measures** — Change fail rate and deployment rework rate, the share of deployments that are unplanned responses to production incidents, describe how often releases cause trouble.
- **Shared ownership** — The team that builds a service also carries its running costs and alerts, so operational pain feeds back into design.
- **Feedback loop** — Shorter cycles from commit to production signal mean mistakes are found while the change is still fresh in someone's mind.
== example
Lead time and failure rate from a deployment record:

```bash
$ cat deploys.csv
commit_time,deploy_time,failed
2026-03-02T09:00,2026-03-02T11:00,no
2026-03-03T10:00,2026-03-05T10:00,yes
2026-03-04T12:00,2026-03-04T13:00,no
$ python3 -c '
import csv, datetime as d, statistics as s
r=list(csv.DictReader(open("deploys.csv")))
h=[(d.datetime.fromisoformat(x["deploy_time"])-d.datetime.fromisoformat(x["commit_time"])).total_seconds()/3600 for x in r]
print("median lead time h:", s.median(h))
print("change failure rate:", round(sum(x["failed"]=="yes" for x in r)/len(r),2))'
median lead time h: 2.0
change failure rate: 0.33
```
== fail
**1. A "DevOps team" becomes another silo.**

The hand-off just moved. Give product teams ownership, with a platform team providing tools.

**2. Metrics are used to rank individuals.**

They describe a delivery system and get gamed when used on people.

**3. Deployments increase and so do outages.**

Speed without tests and rollback. Watch speed and stability measures together.
== real
A team picks its worst measure, finds the biggest delay or failure cause, and fixes that first.
== quiz
? Which is one of the DORA delivery measures?
+ Change fail rate
- Lines of code
- Number of meetings
- Server count
= The others are change lead time, deployment frequency, failed deployment recovery time and deployment rework rate.
? Why watch the measures together?
+ Speed and stability can otherwise be traded against each other
- Only one is measurable
- They are the same number
- Tools require it
= Faster delivery that breaks more is not an improvement.

@@ 2 Version control workflows
== why
The branching model decides how long changes stay apart, and therefore how painful integration is. Trunk-based development merges small changes daily; longer-lived release branches suit software with several supported versions.

```mermaid
flowchart LR
  subgraph trunk-based
    m1["main"] --> s1["short branch (hours)"] --> m2["main"]
  end
  subgraph release-branches
    d["main"] --> r["release/2.x"] --> h["hotfix, then merge back"]
  end
```
== concepts
- **Trunk-based development** — Everyone integrates into one main branch at least daily, with any side branches lasting hours or a day or two.
- **Release branch** — A branch kept for a shipped version so that it can receive fixes while main moves on.
- **Cherry-pick** — Copies the change from a chosen commit onto another branch as a new commit, the usual way to backport a fix.
- **Feature flag** — A runtime switch that lets unfinished work merge without being visible to users.
== example
```bash
$ git switch -c add-retry main
$ git commit -am "Retry payment once on timeout"
$ git fetch origin && git rebase origin/main
$ git push -u origin add-retry
$ git for-each-ref --sort=committerdate refs/remotes --format='%(committerdate:short) %(refname:short)' | head -3
2025-11-02 origin/big-refactor
2026-02-27 origin/add-retry
```

The last command finds old branches, which are where merge trouble collects.
== fail
**1. Every merge is a day of conflicts.**

Branches live for weeks. Split work and hide unfinished features behind flags.

**2. A hotfix disappears in the next release.**

It was not merged back to main. Fix on main first and cherry-pick to the release branch.

**3. A secret was committed.**

Removing it in a new commit leaves it in history. Revoke it first, then clean history if needed.
== real
Most web services do well with main plus short branches, protected by required checks.
== quiz
? Why keep branches short-lived?
+ Less divergence means easier integration
- Git limits branch age
- It removes the need for tests
- To avoid commits
= Conflicts grow with time apart.
? A committed password: first action?
+ Revoke and replace it
- Delete the file and commit
- Rename the branch
- Ignore it if private
= History and clones still contain it.

@@ 3 Build pipelines and artifact stores
== why
A pipeline turns source into a versioned artifact the same way every time. The artifact store keeps it, so deployment fetches a finished, identified package instead of building again.

```mermaid
flowchart LR
  src["commit"] --> build --> test --> scan --> push["registry / package repo"] --> deploy
```
== concepts
- **Artifact** — The output of a build, such as a container image or package, identified by version and checksum or digest.
- **Immutability** — A published version is never overwritten; a change produces a new version, so every environment means the same thing by that name.
- **Lock file** — Records the exact resolved versions of direct and indirect dependencies.
- **Retention policy** — Rules for which artifacts are kept, because anything that might need to be rolled back to must still exist.
== example
```bash
$ cat Jenkinsfile
pipeline {
  agent any
  environment { TAG = "registry.example.com/shop:${env.GIT_COMMIT.take(12)}" }
  stages {
    stage('Test')  { steps { sh 'make test' } }
    stage('Build') { steps { sh 'docker build -t $TAG .' } }
    stage('Push') {
      when { branch 'main' }
      steps { sh 'docker push $TAG' }
    }
  }
}
$ docker image ls registry.example.com/shop --format '{{.Tag}} {{.ID}}'
```

Tagging with the commit links every artifact to its source.
== fail
**1. The build fails only on Mondays.**

A dependency was not pinned and changed. Commit a lock file.

**2. The registry is full.**

Nothing expires. Keep released versions, delete old branch builds by policy.

**3. Nobody knows which commit an image came from.**

Tag or label it with the commit hash.
== real
Package mirrors in the artifact store let builds continue when a public registry is unreachable.
== quiz
? Why tag images with the commit hash?
+ To trace an artifact to its source
- To make it smaller
- To speed up pulls
- Registries require it
= It identifies exactly what was built.
? What makes dependency installs repeatable?
+ A lock file
- A bigger runner
- A newer branch
- Skipping tests
= It records exact versions.

@@ 4 Infrastructure as code foundations
== why
Clicking through a console cannot be reviewed or repeated. Infrastructure as code describes the desired resources in files; a tool compares them with what exists and changes only the difference.

```mermaid
flowchart LR
  code["files in Git"] --> plan["plan: desired vs real"] --> review --> apply --> cloud["resources"]
  state[("state file")] <--> plan
```
== concepts
- **Declarative configuration** — You state which resources should exist and the tool works out the order and the API calls from their references.
- **State** — Terraform's record mapping each declared resource to a real object, used to decide what to create, change or destroy.
- **Provider** — A plugin that translates resource declarations into calls to one platform's API. `.terraform.lock.hcl` records the provider versions selected.
- **Module** — A reusable group of resources with input variables and outputs, so environments share one definition.
== example
```bash
$ cat main.tf
resource "local_file" "motd" {
  filename = "${path.module}/motd.txt"
  content  = "managed by terraform\n"
}
$ terraform init && terraform apply -auto-approve
Apply complete! Resources: 1 added, 0 changed, 0 destroyed.
$ echo edited > motd.txt
$ terraform plan
Plan: 1 to add, 0 to change, 0 to destroy.
```

The manual edit is drift: the plan proposes to restore the declared content. This example needs no cloud account. `-auto-approve` is for practice, not production.
== fail
**1. A plan wants to destroy a database.**

A change forces replacement. Read every `-/+` and protect critical resources with `prevent_destroy`.

**2. `Error acquiring the state lock`.**

Another run is active or one died. Confirm before using `force-unlock`.

**3. Secrets appear in the state file.**

State holds resource attributes in plain text. Store it encrypted with restricted access, never in Git.
== real
Changes go through pull requests with the plan attached, and only the pipeline applies.
== quiz
? What is drift?
+ Real resources differing from the code
- Slow networking
- A Git conflict
- A failed test
= Someone changed things outside the tool.
? Where should state live for a team?
+ A shared, locked, encrypted backend
- Each laptop
- In a public repository
- Nowhere
= Everyone must see the same state safely.

@@ 5 Configuration management
== why
Creating a server is half the job; packages, files, users and services on it must also be declared and kept that way. Tools such as Ansible apply that description idempotently.

```mermaid
flowchart LR
  iac["IaC creates the machine"] --> cm["configuration management sets it up"] --> app["application deployment"]
```

Immutable images are the alternative: build a new image and replace servers instead of changing them.
== concepts
- **Desired state** — A declaration such as "this package is present and this service is running", which the tool checks before acting.
- **Inventory** — The list of managed machines and their groups, which decides where each piece of configuration applies.
- **Convergence** — Repeated runs bring every machine back to the declared state, correcting small manual changes to managed items.
- **Validate before replace** — Checking a new configuration file with the service's own tool keeps a typo from taking the service down.
== example
```bash
$ cat base.yml
- hosts: all
  become: true
  tasks:
    - ansible.builtin.package: {name: chrony, state: present}
    - ansible.builtin.lineinfile:
        path: /etc/ssh/sshd_config
        regexp: '^#?PasswordAuthentication'
        line: PasswordAuthentication no
        validate: /usr/sbin/sshd -t -f %s
$ ansible-playbook -i hosts base.yml --check --diff
$ ansible-playbook -i hosts base.yml
```

SSH must then be reloaded to apply the setting, normally with a handler. Confirm you have key access first.
== fail
**1. Servers differ although they use one playbook.**

It is run by hand and not everywhere. Schedule it and report drift.

**2. A reboot loses a fix.**

It was applied at runtime only. Put it in persistent configuration.

**3. You are locked out after an SSH change.**

Nothing validated the file or kept a session open. Use `validate` and test from a second session.
== real
Many teams bake the slow parts into an image and use configuration management for what differs per environment.
== quiz
? What does idempotent mean?
+ Applying again changes nothing if already correct
- Runs only once ever
- Needs no inventory
- Deletes and recreates each time
= That makes repeated runs safe.
? What is immutable infrastructure?
+ Replace servers from a new image instead of editing them
- Servers that cannot be rebooted
- Read-only Git
- A firewall rule
= No in-place changes means no drift.

@@ 6 Containerization and orchestration
== why
A container packages an application with its dependencies so it runs the same everywhere. An orchestrator keeps the wanted number running, replaces failed ones and gives them stable addresses.

```mermaid
flowchart LR
  df["Dockerfile"] --> img["image"] --> reg["registry"] --> k["Kubernetes Deployment"] --> pods["replicated pods behind a Service"]
```
== concepts
- **Image and container** — An image is a read-only package of files and metadata; a container is a running instance of it with its own writable layer.
- **Layers and cache** — Dockerfile instructions that change files create layers, and unchanged earlier steps can be reused from the build cache.
- **Deployment** — A Kubernetes object that keeps a set number of identical pods and replaces them gradually when the template changes.
- **Service** — A stable virtual address and DNS name in front of pods that come and go, selected by labels.
== example
```bash
$ cat Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
USER 10001
CMD ["python", "app.py"]
$ docker build -t shop:dev .
$ docker run --rm -d -p 8080:8080 --name shop shop:dev
$ docker stats --no-stream shop
$ kubectl create deployment shop --image=registry.example.com/shop:1.4.0 --replicas=3
```

Copying requirements before the code lets the dependency layer be reused when only code changes.
== fail
**1. The container exits at once.**

The main process ended. Read `docker logs shop`.

**2. The app is unreachable through the published port.**

It listens on 127.0.0.1 inside the container. Listen on 0.0.0.0.

**3. Pods show `ImagePullBackOff`.**

Wrong name or tag, or no pull credential. `kubectl describe pod` gives the reason.
== real
Teams add resource requests, probes and a non-root user as part of a standard template.
== quiz
? Why copy requirements.txt before the source?
+ To reuse the cached dependency layer
- It is required by Python
- To hide the source
- To run as root
= Layers rebuild from the first changed one.
? What does an orchestrator do when a pod dies?
+ Creates a replacement to match the desired count
- Nothing
- Deletes the deployment
- Restarts the registry
= It reconciles toward the declared state.

@@ 7 Observability-driven operations
== why
You cannot operate what you cannot see. Ship metrics, structured logs and traces with each service, and define what "healthy" means before release, so a deployment can be judged by data.

```mermaid
flowchart LR
  rel["release"] --> watch["error rate, latency vs previous"] --> ok{"within target?"}
  ok -- yes --> keep
  ok -- no --> rb["roll back"]
```
== concepts
- **Metrics, logs and traces** — Metrics show how much and how often, logs record individual events and traces follow one request across services.
- **Golden signals** — Latency, traffic, errors and saturation are a practical first set to watch for any user-facing service.
- **Readiness probe** — Tells Kubernetes whether a pod should receive traffic, which is a narrower question than whether its answers are correct.
- **Release verification** — A pipeline step that compares error rate and latency after a deployment with agreed limits and rolls back when they are exceeded.
== example
```bash
$ kubectl rollout status deploy/shop --timeout=120s
deployment "shop" successfully rolled out
$ promtool query instant http://prometheus:9090 'sum(rate(http_requests_total{job="shop",code=~"5.."}[5m])) / sum(rate(http_requests_total{job="shop"}[5m]))'
{} => 0.042 @[1760000000]
$ kubectl rollout undo deploy/shop
deployment.apps/shop rolled back
```

The rollout "succeeded" while 4.2% of requests fail: Kubernetes checks that pods are ready, not that answers are correct.
== fail
**1. A bad release is found by customers.**

No automatic check after deploy. Compare error rate and latency as a pipeline step.

**2. Logs cannot be searched.**

Free-form text. Log key-value or JSON with a request ID.

**3. Too many dashboards, no answer.**

Start from the user-facing signals and link down.
== real
Deployment markers on graphs show at a glance whether a change lines up with a problem.
== quiz
? A rollout succeeded but errors rose. Why is that possible?
+ Readiness only shows pods can accept traffic
- Kubernetes validates business logic
- Metrics are always wrong
- Rollouts never fail
= Health of behaviour needs service metrics.
? What helps correlate logs for one request?
+ A request or trace ID
- A larger disk
- Debug level everywhere
- The hostname alone
= It joins lines across services.

@@ 8 Incident response and SRE practices
== why
Site reliability engineering treats operations as a software problem: measure reliability, set an objective, spend the error budget, automate repetitive work (toil), and learn from incidents.

```mermaid
flowchart LR
  slo["SLO"] --> budget["error budget"]
  budget -- remaining --> ship["ship features"]
  budget -- exhausted --> harden["reliability work first"]
```
== concepts
- **SLI and SLO** — An indicator is a measured ratio such as successful requests over all requests; the objective is the target for it over a period.
- **Error budget** — The unreliability the objective still allows: a 99.9% target over 30 days leaves about 43 minutes of full outage.
- **Incident roles** — A commander coordinates, others investigate and someone owns communication, so that these jobs do not compete.
- **Blameless review** — A written account of what happened and why the actions made sense at the time, ending in owned follow-up work.
== example
During an incident, record a timeline as you go:

```bash
$ cat incident-214.md
10:02 alert: checkout 5xx above 1%
10:05 lead: Dana; comms: Lee
10:07 release 1.4.0 at 09:55 identified
10:09 rolled back to 1.3.2
10:14 error ratio 0.02%, monitoring
10:30 resolved
```

From this: time to detect 7 minutes (bad release at 09:55), time to restore 12 minutes from the alert until the signal recovered.
== fail
**1. The same manual fix every week.**

That is toil. Automate it or remove the cause.

**2. Stakeholders interrupt the responders.**

No one owns communication. Assign it and post updates on a schedule.

**3. The review stops at "human error".**

Ask what let the error reach production.
== real
Severity levels defined in advance settle who is woken and how often updates go out.
== quiz
? What is toil?
+ Manual, repetitive work that grows with the service
- Any coding
- Planned design work
- Holidays
= SRE aims to reduce it through automation.
? The error budget is exhausted. A typical response?
+ Prioritise reliability over new releases
- Raise the SLO to 100%
- Turn off monitoring
- Deploy more often
= The budget guides the trade-off.

@@ 9 Platform engineering and IDP
== why
Asking every team to assemble pipelines, clusters and monitoring from scratch wastes effort. A platform team offers a paved road, an internal developer platform, as a product: self-service, documented and optional enough to stay useful.

```mermaid
flowchart LR
  dev["developer"] --> portal["template or portal"] --> repo["repo + pipeline + deploy + dashboards"]
  plat["platform team"] --> portal
```
== concepts
- **Golden path** — A supported, documented route for a common task, such as creating a service, that already includes pipeline, monitoring and security defaults.
- **Internal developer portal** — A front end, such as one built with Backstage, for the catalogue of services, templates and documentation. It is one part of a platform, not the whole.
- **Software catalogue** — A record of each service, its owner and its dependencies, which answers who to call.
- **Cognitive load** — The amount a team must understand to ship; a platform earns its place by reducing it.
== example
A service template turns a request into a working repository. The platform's contract can be a small file:

```bash
$ cat service.yaml
name: shop-notify
team: payments
runtime: python3.12
exposure: internal
slo: {availability: 99.5}
$ ./platformctl create -f service.yaml
created repository, pipeline, namespace and dashboard for shop-notify
```

`platformctl` stands for whatever tool your platform provides; it is not a public program.
== fail
**1. Teams bypass the platform.**

It solves the platform team's problems, not theirs. Interview users and measure adoption.

**2. The platform is a ticket queue.**

No self-service. Automate the common request.

**3. Every exception becomes a feature.**

Keep the paved road narrow and allow teams to leave it at their own cost.
== real
Success is measured by how quickly a new service reaches production safely.
== quiz
? What makes a platform self-service?
+ Teams get what they need without a ticket to another team
- It has no documentation
- Only admins can use it
- It replaces developers
= Waiting on people is what it removes.
? Who are a platform team's users?
+ Developers in the company
- End customers only
- Auditors only
- Nobody
= Treat the platform as a product for them.

@@ 10 Enterprise release governance
== why
Regulated organisations must show who changed what, that it was tested and who approved it. Good governance gets that evidence from the pipeline instead of from forms and weekly meetings.

```mermaid
flowchart LR
  pr["reviewed PR"] --> ci["tests and scans"] --> art["signed artifact"] --> gate{"approval for high risk"} --> prod["deploy"] --> rec[("audit record")]
```
== concepts
- **Change types** — ITIL distinguishes standard (pre-authorised), normal (assessed and approved) and emergency changes, each with its own path.
- **Separation of duties** — The person who writes a change cannot be the only one who approves it for production.
- **Attestation** — A signed statement about an artifact, such as how it was built or which tests passed, that a deployment gate can verify.
- **Traceability** — From a running version you can follow links back to the artifact, commit, review and request that produced it.
== example
```bash
$ git log -1 --pretty='%h %an %s'
7e3b1a2 Dana Round order total to cents
$ gh pr view 214 --json reviews,statusCheckRollup --jq '{approvals:[.reviews[]|select(.state=="APPROVED")|.author.login]}'
{"approvals":["lee"]}
$ cosign verify --key cosign.pub registry.example.com/shop@sha256:8f1c...
```

The record links commit, review, test results and signature to the running artifact. `cosign` prints the verified signature payload when it succeeds and exits non-zero when it does not.
== fail
**1. Auditors ask for evidence and people take screenshots.**

The pipeline keeps no record. Store results with each release.

**2. Every change waits for a weekly board.**

Large batches, more risk. Pre-approve standard low-risk changes.

**3. Emergency fixes skip everything.**

Define an emergency path with review afterwards.
== real
Separation of duties is met by requiring a second person's approval, enforced by branch and environment protection.
== quiz
? What is a standard change?
+ A pre-approved, low-risk, repeatable change
- Any emergency
- An unreviewed edit
- A yearly upgrade
= It can proceed without a separate meeting.
? Best source of audit evidence?
+ The pipeline's own records
- Memory of the team
- Screenshots afterwards
- Email threads
= Automatic records are complete and consistent.
