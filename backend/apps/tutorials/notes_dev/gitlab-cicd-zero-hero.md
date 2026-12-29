@@ 1 GitLab project structure
== why
GitLab puts repository, merge requests, pipelines, registry and permissions in one project. Groups collect projects and pass settings and variables down.

```mermaid
flowchart TB
  g["group: acme"] --> sg["subgroup: payments"] --> p["project: shop"]
  p --> r["repository"] & mr["merge requests"] & ci["pipelines"] & reg["registry"]
```
== concepts
- **Namespace** — The user or group path that a project lives under, which forms part of its URL.
- **Roles** — Guest, Planner, Reporter, Developer, Maintainer and Owner carry increasing permissions on a group or project.
- **Merge request** — The place where a branch is discussed, tested and approved before it is merged.
- **Visibility levels** — Private, internal and public control who can see a project without being added to it.
== example
```bash
$ git clone git@gitlab.example.com:acme/payments/shop.git
$ glab mr create --fill --target-branch main
$ glab ci status
$ curl -s --header "PRIVATE-TOKEN: $TOKEN" 'https://gitlab.example.com/api/v4/projects/acme%2Fpayments%2Fshop' | python3 -c 'import sys,json; print(json.load(sys.stdin)["default_branch"])'
main
```

`glab` is GitLab's command-line client. A project path in an API URL is URL-encoded.
== fail
**1. `You are not allowed to push code to protected branches`.**

Open a merge request.

**2. API returns 404 for a project that exists.**

The token lacks access; GitLab hides it.

**3. A member sees too much.**

Permissions are inherited from the group.
== real
Give access at group level by role and keep individual grants rare.
== quiz
? Permissions granted on a group apply to?
+ Its subgroups and projects
- Only the group page
- One project
- Nobody
= They are inherited.
? Why might the API return 404 instead of 403?
+ To avoid revealing that a private project exists
- The server is down
- A bug in curl
- The project was renamed always
= Unauthorised users are told nothing.

@@ 2 .gitlab-ci.yml pipelines
== why
The pipeline is described in one file: jobs grouped into stages. Jobs in a stage run in parallel; `needs` lets a job start as soon as its inputs are ready.

```mermaid
flowchart LR
  b["build"] --> t1["unit"] & t2["lint"] --> d["deploy"]
```
== concepts
- **Stages** — Stages run in order, and by default a failure stops the later ones.
- **rules** — Clauses are evaluated in order when the pipeline is created, and the first match decides whether and how the job is added.
- **Hidden jobs and extends** — A job whose name starts with a dot does not run but can be reused through `extends`.
- **Predefined variables** — Values such as `CI_COMMIT_SHA` and `CI_PIPELINE_SOURCE` describe the run and can be used in rules and scripts.
== example
```bash
$ cat .gitlab-ci.yml
stages: [build, test, deploy]
build:
  stage: build
  image: python:3.12
  script: [pip wheel . -w dist]
  artifacts: {paths: [dist/], expire_in: 1 week}
unit:
  stage: test
  image: python:3.12
  needs: [build]
  script: [pip install dist/*.whl pytest, pytest -q]
deploy:
  stage: deploy
  script: [./deploy.sh]
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
      when: manual
```

The CI Lint page or `glab ci lint` checks the file before you push.
== fail
**1. `jobs config should contain at least one visible job`.**

Everything is hidden (names starting with a dot) or filtered.

**2. No pipeline is created.**

`rules` excluded all jobs.

**3. A later job cannot see built files.**

They were not declared as artifacts.
== real
Use `rules` to run expensive jobs only for relevant changes.
== quiz
? What moves files to later jobs?
+ artifacts
- cache only
- stages
- image
= Cache is only an optimisation.
? Jobs in the same stage run?
+ In parallel, given runners
- One after another always
- Randomly never
- Only manually
= Stages are sequential, jobs within are not.

@@ 3 Runners and executor types
== why
A runner picks up jobs. Its executor decides where they run: in a shell on the host, in a Docker container or in a Kubernetes pod.

```mermaid
flowchart LR
  gl["GitLab"] -- "job" --> r["runner (tags: docker)"] --> ex{"executor"}
  ex --> sh["shell"] & dk["docker"] & k8s["kubernetes"]
```
== concepts
- **Runner scope** — Runners can serve the whole instance, a group or a single project.
- **Tags** — A job's tags must all be present on the runner that takes it.
- **Concurrency** — `concurrent` in `config.toml` limits how many jobs that runner installation processes at once.
- **Protected runner** — Accepts jobs only from protected branches and tags.
== example
```bash
$ sudo gitlab-runner register --url https://gitlab.example.com --token "$RUNNER_TOKEN" --executor docker --docker-image alpine:latest
$ sudo gitlab-runner verify
$ cat job.yml
test:
  tags: [docker]
  script: [make test]
```

The authentication token is created with the runner in the GitLab UI (the older registration tokens are deprecated).
== fail
**1. Job stuck: "no runners online with matching tags".**

Tag mismatch, runner offline or not allowed to run untagged jobs.

**2. Builds affect each other.**

The shell executor shares the host. Use containers.

**3. Docker-in-Docker fails.**

It needs privileged mode, which weakens isolation.
== real
Keep separate runners for protected deployment jobs, so feature branches cannot use them.
== quiz
? Which executor runs directly on the host?
+ shell
- docker
- kubernetes
- virtual only
= It has the least isolation.
? Why restrict deploy runners to protected refs?
+ So unreviewed branches cannot use their access
- To save CPU
- For faster clones
- Required by YAML
= The runner may hold production access.

@@ 4 Environments and deployments
== why
Declaring an environment gives a record of what is deployed where, with history and rollback from the UI, and lets you protect production.

```mermaid
flowchart LR
  main --> stg["environment: staging (auto)"] --> prod["environment: production (manual, protected)"]
```
== concepts
- **Deployment record** — Each successful job with an `environment` records the commit and job, forming that environment's history.
- **Deployment tier** — Marks an environment as production, staging, testing, development or other, independent of its name.
- **Protected environment** — Limits who may deploy and can require approvals; it depends on the paid tiers.
- **Rollback** — Re-running an earlier successful deployment job restores that version of the code, but not data changes.
== example
```bash
$ cat deploy.yml
deploy_prod:
  stage: deploy
  script: [./deploy.sh production]
  environment: {name: production, url: "https://shop.example.com"}
  resource_group: production
  rules:
    - if: $CI_COMMIT_TAG
      when: manual
```

`resource_group` stops two deployments to production running together.
== fail
**1. Two pipelines deploy at once.**

No resource group.

**2. An old pipeline overwrites a newer release.**

Enable prevention of outdated deployment jobs.

**3. Anyone can press deploy.**

Protect the environment.
== real
The environments page answers "which commit is in production?" without asking anyone.
== quiz
? What prevents parallel production deploys?
+ resource_group
- tags
- cache
- needs
= One job in the group runs at a time.
? Where are variables for one environment limited?
+ Scoped to that environment
- In the README
- In the image
- They cannot be
= Variables can have an environment scope.

@@ 5 Container registry integration
== why
Each project has a registry, and jobs receive credentials for it, so build and push need no stored password.

```mermaid
flowchart LR
  job --> build["build image"] --> push["$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA"] --> deploy
```
== concepts
- **Image path** — `$CI_REGISTRY_IMAGE` resolves to the project's own registry repository, so copied jobs keep pushing to the right place.
- **Job token** — `CI_JOB_TOKEN` and the registry credentials are valid only while the job runs.
- **Cleanup policy** — Removes old tags on a schedule according to name patterns, age and how many to keep.
- **Service container** — `services` starts a companion container, such as the Docker daemon or a test database, beside the job.
== example
```bash
$ cat build.yml
build_image:
  image: docker:27
  services: [docker:27-dind]
  script:
    - echo "$CI_REGISTRY_PASSWORD" | docker login -u "$CI_REGISTRY_USER" --password-stdin "$CI_REGISTRY"
    - docker build -t "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA" .
    - docker push "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA"
```

Docker-in-Docker needs a runner configured for it (privileged). Daemonless builders are an alternative.
== fail
**1. `Cannot connect to the Docker daemon`.**

The dind service or privileged setting is missing.

**2. `denied: requested access to the resource is denied`.**

Not logged in, or pushing outside the project's path.

**3. Registry grows without limit.**

Set a cleanup policy.
== real
Tag by commit for traceability and add release tags to the same digest.
== quiz
? Which variable names this project's image path?
+ CI_REGISTRY_IMAGE
- CI_JOB_NAME
- CI_PIPELINE_ID
- HOME
= It is predefined.
? Do you need a stored password to push from a job?
+ No, predefined job credentials work
- Yes, the admin password
- Only on Fridays
- Only for public projects
= They expire with the job.

@@ 6 Security scanning and compliance
== why
GitLab ships CI templates for static analysis, secret and dependency scanning. Compliance settings can force them onto projects.

```mermaid
flowchart LR
  pipeline --> sast & secrets & deps --> report["merge request widget / report"] --> approve{"approval rules"}
```
== concepts
- **SAST** — Analyses source code for insecure patterns using analysers chosen for the languages detected.
- **Secret detection** — Searches repository content and commits for credentials.
- **Report artifacts** — Scanners publish structured reports that GitLab reads to show findings.
- **Approval and scan policies** — Higher tiers can require scans to run and require extra approval when new findings appear.
== example
```bash
$ cat .gitlab-ci.yml
include:
  - template: Jobs/SAST.gitlab-ci.yml
  - template: Jobs/Secret-Detection.gitlab-ci.yml
stages: [test]
```

The scan jobs write report artifacts. Some views and policy enforcement depend on the licence tier.
== fail
**1. Scan jobs do not appear.**

No supported files, or rules excluded them.

**2. The pipeline passes despite findings.**

Scanners report; they do not block by default.

**3. A secret is found in history.**

Revoke it.
== real
Put shared jobs in a central template project and include it, so updates reach everyone.
== quiz
? Do the template scans fail the pipeline on findings by default?
+ No, they report
- Yes, always
- Only on main
- Only on Fridays
= Blocking needs a policy or rule.
? How do you reuse jobs across projects?
+ include
- copy and paste only
- tags
- cache
= include pulls configuration from elsewhere.

@@ 7 Merge trains and review apps
== why
A merge train tests each merge request together with those ahead of it, so main stays green. A review app deploys the branch temporarily so people can try it.

```mermaid
flowchart LR
  mr1 --> t1["main + mr1"] --> t2["main + mr1 + mr2"] --> merge
  br["branch"] --> ra["review app"] --> stop["stopped on merge"]
```
== concepts
- **Merged results pipeline** — Tests a temporary merge of the source and target branches, not just the source branch.
- **Merge train queue** — Requests are merged in order, and removing a failed one restarts the pipelines behind it.
- **Dynamic environment** — A name built from a variable such as `review/$CI_COMMIT_REF_SLUG` creates one environment per branch.
- **Stop action** — The job named in `on_stop`, with `action: stop`, tears the environment down.
== example
```bash
$ cat review.yml
review:
  script: [./deploy.sh "review-$CI_COMMIT_REF_SLUG"]
  environment:
    name: review/$CI_COMMIT_REF_SLUG
    url: https://$CI_ENVIRONMENT_SLUG.example.com
    on_stop: stop_review
    auto_stop_in: 2 days
  rules: [{if: $CI_PIPELINE_SOURCE == "merge_request_event"}]
stop_review:
  script: [./destroy.sh "review-$CI_COMMIT_REF_SLUG"]
  environment: {name: "review/$CI_COMMIT_REF_SLUG", action: stop}
  rules: [{if: $CI_PIPELINE_SOURCE == "merge_request_event", when: manual}]
```

Merge trains require the paid tiers.
== fail
**1. Review environments pile up.**

No `auto_stop_in` or stop job.

**2. A train restarts repeatedly.**

A flaky test drops entries.

**3. Duplicate pipelines per push.**

Use `workflow: rules`.
== real
Review apps use masked data and are not reachable publicly.
== quiz
? What does a merge train test?
+ The result of merging with the requests ahead
- Only the branch alone
- Only main
- Documentation
= It tests the future state of main.
? What removes forgotten review apps?
+ auto_stop_in
- resource_group
- cache
- needs
= They stop after that time.

@@ 8 Multi-project pipelines
== why
A change in one project may need another to run, for example rebuilding a service after its library. `trigger` starts it and can wait for the result.

```mermaid
flowchart LR
  lib["library pipeline"] -- trigger --> svc["service pipeline"] --> status["strategy: depend"]
```
== concepts
- **Upstream and downstream** — The pipeline that triggers is upstream and the one it creates is downstream; each links to the other.
- **Trigger job** — A job with `trigger` runs no script of its own.
- **Parent-child pipeline** — `trigger:include` starts a downstream pipeline inside the same project, a way to split a large configuration.
- **Job token allowlist** — A project lists which other projects' job tokens may access it, limiting cross-project reach.
== example
```bash
$ cat trigger.yml
downstream:
  stage: deploy
  trigger:
    project: acme/payments/shop
    branch: main
    strategy: depend
  variables: {LIB_VERSION: "$CI_COMMIT_TAG"}
```

`strategy: depend` makes the upstream job reflect the downstream result.
== fail
**1. `downstream pipeline can not be created`.**

The user lacks permission in that project.

**2. Upstream is green although downstream failed.**

No `strategy: depend`.

**3. Trigger loops.**

Two projects triggering each other.
== real
Prefer publishing a versioned package and letting consumers update, when coupling allows.
== quiz
? What makes upstream status follow downstream?
+ strategy: depend
- needs
- allow_failure
- interruptible
= Otherwise it only reports that it started.
? How do you pass a version downstream?
+ variables on the trigger job
- echo
- cache
- the README
= They become variables there.

@@ 9 Geo and disaster recovery
== why
Geo keeps a secondary GitLab site in step with the primary for faster access elsewhere and as a failover target. Backups remain necessary.

```mermaid
flowchart LR
  p["primary site"] -- "database and repository replication" --> s["secondary (read only)"] -. promote .-> np["new primary"]
```
== concepts
- **Primary and secondary** — Writes belong to the primary; a secondary serves reads and forwards pushes to the primary.
- **Replication lag** — The amount of data not yet copied, which is what a sudden failover can lose.
- **Promotion** — A deliberate step that turns a secondary into the primary; prevent the old primary from accepting writes.
- **Backup versus replica** — A replica follows changes, including mistakes, while a backup preserves an earlier point in time.
== example
```bash
$ sudo gitlab-backup create
$ sudo ls /var/opt/gitlab/backups | tail -1
$ sudo gitlab-rake gitlab:geo:check
```

The backup does not include `/etc/gitlab/gitlab-secrets.json` and `gitlab.rb`; copy those separately and protect them. Geo needs a paid tier.
== fail
**1. Restored instance cannot decrypt variables.**

The secrets file was not restored.

**2. Restore fails on version.**

The target must run the same GitLab version and edition.

**3. Failover loses recent pushes.**

Replication lag at the time of failure.
== real
Rehearse promotion and state how much data loss is acceptable.
== quiz
? Which file must be backed up besides the backup archive?
+ gitlab-secrets.json
- README.md
- .gitignore
- hosts.allow
= It holds the encryption keys.
? Is Geo a replacement for backups?
+ No
- Yes
- Only for CI
- Only for wikis
= Deletions replicate too.

@@ 10 Enterprise self-managed ops
== why
Running GitLab yourself means upgrades, capacity and health are yours. Upgrades must follow the documented path through required versions.

```mermaid
flowchart LR
  check["health checks, backup"] --> stop["upgrade to required stop"] --> mig["wait for background migrations"] --> next
```
== concepts
- **Puma and Sidekiq** — Puma serves web and API requests; Sidekiq processes background jobs.
- **Gitaly** — The service that performs Git operations and owns repository storage.
- **Required upgrade stop** — A version that must be installed and allowed to finish its migrations before going further.
- **Reference architectures** — GitLab's published sizing guides for a given load, a better starting point than guesswork.
== example
```bash
$ sudo gitlab-ctl status
$ sudo gitlab-rake gitlab:check SANITIZE=true
$ sudo gitlab-rake gitlab:env:info
$ sudo gitlab-ctl tail sidekiq
```
== fail
**1. Upgrade fails after skipping versions.**

Follow the upgrade path tool.

**2. Pipelines delayed.**

Sidekiq queues backed up.

**3. 502 errors.**

Puma not ready or out of memory.
== real
Upgrade a test copy first and keep a tested rollback: the backup of the previous version.
== quiz
? Before the next upgrade step, wait for?
+ Background migrations to finish
- A new licence
- Runners to be deleted
- Nothing
= Unfinished migrations can break the next version.
? Which shows the state of GitLab's services?
+ gitlab-ctl status
- git status
- kubectl get svc
- systemctl status sshd
= It lists each component.
