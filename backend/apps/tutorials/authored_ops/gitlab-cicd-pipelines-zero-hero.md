@@ gitlab-cicd-pipelines-zero-hero-m01-pipeline-architecture
summary: Understand how GitLab turns one YAML file into a pipeline, and choose between stages, needs, parent-child and multi-project designs.
minutes: 30
== overview
A GitLab **pipeline** is the set of jobs created for one event on one commit. The definition is `.gitlab-ci.yml` at the root of the repository, and each job in it is a list of shell commands that a **runner** executes.

Architecture is about how those jobs relate. In the simplest form, jobs are grouped in stages that run one after another. As a project grows, waiting for a whole stage wastes time, and one file holding everything becomes hard to change. GitLab offers three tools for this: `needs` for a dependency graph, parent-child pipelines to split one project's work, and multi-project pipelines to connect repositories.

Pick the simplest shape that meets the need. A ten-job project does not benefit from child pipelines; they add a layer to click through and a second place where rules can exclude a job.
== how
When an event occurs, GitLab expands `include` entries into one configuration, evaluates `workflow:rules` to decide whether any pipeline is created, then evaluates each job's `rules` to decide which jobs it contains. All of this happens on the server **before** any runner starts, so job scripts cannot change which jobs exist in the same pipeline.

Jobs in one stage can run in parallel. A later stage starts when the earlier one succeeds. A job with `needs` starts as soon as the listed jobs finish, regardless of stage. Keys starting with a dot, such as `.base`, are hidden jobs used only as templates for `extends`.

| Design | Use when | Cost |
|---|---|---|
| Stages | Few jobs, clear phases | Slow jobs hold the next stage |
| `needs` graph | Independent chains | Dependencies to maintain |
| Parent-child | Large repository, per-area config | Extra layer in the UI |
| Multi-project | Separate repositories release together | Cross-project permissions |

> [!GOTCHA] If every job is excluded by its `rules`, no pipeline is created at all. That looks like CI being broken although the configuration is valid.
== diagram flow | From push to jobs
Event :: push, merge request, schedule or API call
Configuration :: the file and its includes are merged
workflow rules :: should a pipeline exist
Job rules :: which jobs belong to it
Runners :: jobs are picked up and executed
== walkthrough
The file shows two independent chains joined by `needs`, then a child pipeline for documentation. The API call validates the configuration on the server without running anything.
== example Two chains and a child pipeline
```yaml
stages: [build, test, docs]

workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

build_api:
  stage: build
  script: [make build-api]
build_web:
  stage: build
  script: [make build-web]
test_api:
  stage: test
  needs: [build_api]
  script: [make test-api]
test_web:
  stage: test
  needs: [build_web]
  script: [make test-web]

docs:
  stage: docs
  needs: []
  trigger:
    include: docs/.gitlab-ci.yml
    strategy: mirror
  rules:
    - changes: [docs/**/*]
```
== example Lint the merged configuration on the server
The result shown is for a later commit in which `build_web` was renamed and `test_web` was not updated.
`strategy: mirror` needs GitLab 18.2 or later; older versions use `depend`.
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    "https://gitlab.example.com/api/v4/projects/42/ci/lint" | jq '{valid, errors}'
{
  "valid": false,
  "errors": [
    "test_web job: undefined need: build_web"
  ]
}
```
== example List the jobs a pipeline actually created
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    "https://gitlab.example.com/api/v4/projects/42/pipelines/9001/jobs" \
    | jq -r '.[] | "\(.stage)\t\(.name)\t\(.status)"'
build	build_api	success
build	build_web	success
test	test_api	success
test	test_web	running
```
== fail No pipeline appears after a push to a feature branch
cause: `workflow:rules` allows only merge requests and the default branch, and no merge request is open for this branch.
fix: Open a merge request, or add a rule for the branches that should build.
check: git branch --show-current
```output
feature/export
```
== fail Two pipelines run for one push to a merge request branch
cause: Jobs' rules match both the branch pipeline and the merge request pipeline.
fix: Add `workflow:rules` that skips the branch pipeline when `$CI_OPEN_MERGE_REQUESTS` is set.
check: grep -c 'CI_OPEN_MERGE_REQUESTS' .gitlab-ci.yml
```output
0
```
== fail "needs" refers to a job that is not in the pipeline
cause: The needed job was excluded by its own rules while the dependent job was included.
fix: Give both jobs the same rules, for example through `extends`, or mark the need `optional: true` if the dependent can run without it.
check: grep -n -A3 '^build_web:' .gitlab-ci.yml
```output
12:build_web:
13-  stage: build
14-  script: [make build-web]
15-  rules: [{changes: ["web/**/*"]}]
```
== practice
Build a pipeline with two build jobs and two test jobs linked by `needs`, and make one build sleep for a minute. Verify success: the unrelated test starts before the slow build finishes, and a commit on a branch without a merge request creates no pipeline.
== real
Teams usually begin with stages and add `needs` to the slowest paths. Large repositories split configuration into included files per area and use child pipelines where the areas are really independent. A pipeline that nobody understands is a common result of layering includes, templates and rules; the merged YAML view in the pipeline editor is the place to see what GitLab really evaluated.
== takeaways
- Job membership is decided on the server before anything runs.
- `needs` replaces stage waiting with explicit dependencies.
- `workflow:rules` controls whether a pipeline exists; job rules control its contents.
- Child pipelines help large repositories and add complexity to small ones.

> [!TIP] When rules surprise you, start a pipeline simulation from the pipeline editor's validation tab before pushing more commits to find out.
== quiz
? Why can a job's script not decide to skip another job in the same pipeline?
+ The job list is fixed before any runner starts
- Runners are not allowed to read the YAML file
- Jobs in one stage share a single shell session
- Scripts run after the pipeline has been archived
= Rules are evaluated at creation time on the server.
? A test job with `needs: [build_api]` is in a later stage. When does it start?
+ As soon as build_api succeeds
- When the whole build stage ends
- When the pipeline is retried manually
- At the same moment as build_api
= `needs` ignores stage boundaries for ordering.
? A valid configuration produces no pipeline on a tag. What should you check first?
+ Whether any workflow or job rule matches a tag
- Whether the runner has enough free disk space
- Whether artifacts from the last run have expired
- Whether the tag name contains a version number
= With no matching jobs, nothing is created.
? What does a parent-child design mainly help with?
+ Splitting one project's configuration into separate pipelines
- Running jobs without any runner registered
- Sharing variables with unrelated GitLab instances
- Keeping artifacts after the project is deleted
= Child pipelines organise work within a project.
? What is a key that starts with a dot, such as `.base`?
+ A hidden template that does not run as a job
- A job that runs before every other stage
- A variable file loaded by the runner
- A job that only maintainers can start
= It is reused through `extends` or anchors.

@@ gitlab-cicd-pipelines-zero-hero-m02-stages-jobs-and-artifacts
summary: Pass build output between jobs with artifacts and dotenv reports, publish test results and control what is downloaded and for how long.
minutes: 35
== overview
Each GitLab job starts from a clean checkout. Anything a job produces disappears with it unless declared as an **artifact**, a set of files the runner uploads to GitLab when the job ends.

Artifacts connect the pipeline: the build job's binary is what the test job tests and the deploy job ships. **Reports** are special artifacts GitLab understands, such as JUnit results shown on the merge request.

Artifacts are not a package registry or long-term storage. They expire, they are tied to a pipeline, and large ones slow every job that downloads them. Publish releases to a package or container registry. For downloaded dependencies that only make builds faster, use the cache instead.
== how
`artifacts:paths` lists files relative to the project directory. After the script, the runner archives matches and uploads them to the GitLab server (local disk or object storage). `expire_in` sets their lifetime; instances set a default, commonly 30 days, and by default the latest artifacts of each ref are kept longer.

By default a job downloads artifacts from **all** jobs in earlier stages. `dependencies: []` downloads none, and `needs` downloads only from the jobs it names. `artifacts:when` can be `on_success` (default), `on_failure` or `always`, which matters for test reports and logs.

A `reports: dotenv` file turns `KEY=value` lines into variables for later jobs.

| Keyword | Effect |
|---|---|
| `paths` / `exclude` | Which files are uploaded |
| `expire_in` | When they are removed |
| `when` | Upload on success, failure or always |
| `reports:junit` | Test summary on the merge request |
| `reports:dotenv` | Variables for later jobs |

> [!GOTCHA] Without `when: always`, a failing test job uploads nothing, so the report that would explain the failure is missing exactly when you want it.
== diagram flow | Output moving through stages
package job :: builds a wheel and a version file
Artifact store :: GitLab keeps the upload with an expiry
test job :: downloads it and writes a JUnit report
release job :: reads the version from the dotenv report
== walkthrough
The pipeline builds once, records the version for later jobs and keeps test results even on failure. The log lines show what a healthy upload looks like.
== example Build once, report always
```yaml
stages: [package, verify, release]

package:
  stage: package
  image: python:3.13
  script:
    - pip wheel --no-deps -w dist .
    - echo "APP_VERSION=1.6.$CI_PIPELINE_IID" > version.env
  artifacts:
    paths: [dist/]
    expire_in: 1 week
    reports:
      dotenv: version.env

tests:
  stage: verify
  image: python:3.13
  needs: [package]
  script:
    - pip install dist/*.whl pytest
    - pytest --junitxml=report.xml
  artifacts:
    when: always
    reports:
      junit: report.xml

publish:
  stage: release
  needs: [package, tests]
  script:
    - echo "Releasing $APP_VERSION"
```
== example The upload section of a job log
```bash
$ pip wheel --no-deps -w dist .
...
Successfully built shop
Uploading artifacts for successful job
Uploading artifacts...
dist/: found 2 matching artifact files and directories
Uploading artifacts as "archive" to coordinator... 201 Created  id=55012 responseStatus=201 Created
...
Job succeeded
```
== example Download an artifact outside the pipeline
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" -o artifacts.zip \
    "https://gitlab.example.com/api/v4/projects/42/jobs/artifacts/main/download?job=package"
$ unzip -l artifacts.zip
Archive:  artifacts.zip
  Length      Date    Time    Name
---------  ---------- -----   ----
    18422  11-03-2026 09:12   dist/shop-1.6.0-py3-none-any.whl
...
```
== fail "WARNING: dist/: no matching files"
cause: The build wrote elsewhere, or used a path outside the project directory, which cannot be collected.
fix: Write output inside `$CI_PROJECT_DIR` and point `paths` at it; list the directory at the end of the script.
check: ls -d "$CI_PROJECT_DIR"/dist /tmp/dist 2>/dev/null
```output
/tmp/dist
```
== fail A later job cannot find the file although the first job uploaded it
cause: The later job uses `needs` without that job, or sets `dependencies: []`.
fix: Name the producing job in `needs` and check that `artifacts: false` is not set on it.
check: grep -n -A4 '^publish:' .gitlab-ci.yml
```output
31:publish:
32-  stage: release
33-  needs: [tests]
34-  script:
35-    - ls dist
```
== fail A deploy retried weeks later has no files
cause: The artifacts passed their `expire_in` time and were removed.
fix: Rebuild from the commit, and for releases push the output to a registry that keeps it.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" https://gitlab.example.com/api/v4/projects/42/jobs/55012 | jq '{artifacts_expire_at, artifacts: (.artifacts | length)}'
```output
{
  "artifacts_expire_at": "2026-11-10T09:12:41.000Z",
  "artifacts": 0
}
```
== practice
Create a build job that writes a file and a dotenv version, and a second job that prints both. Then add a failing test with a JUnit report. Verify success: the second job shows the version, and the merge request lists the failing test by name.
== real
Teams keep artifacts small and short-lived, because storage grows quietly and counts against quotas. Typical cleanup is a few days for intermediate output and longer only for release jobs. Jobs that need nothing from earlier stages set `needs: []` or `dependencies: []`, which shortens start time noticeably in pipelines with heavy builds. Secrets never go into artifacts, since anyone with access to the job can often download them.
== takeaways
- Files survive a job only as artifacts.
- `needs` and `dependencies` control downloads, not just order.
- Upload reports and logs with `when: always`.
- Dotenv reports pass values to later jobs.

> [!TIP] Put the commit SHA or pipeline IID in the built file's name, so a downloaded artifact can be traced without opening it.
== quiz
? A later job should download nothing from earlier stages. Which setting does that?
+ An empty dependencies list
- An expire_in value of never
- A when value of on_failure
- An exclude pattern of one star
= `dependencies: []` turns off downloads.
? Why is the JUnit report missing when tests fail?
+ Artifacts upload only on success unless set otherwise
- JUnit files are read only from the default branch
- Failed jobs cannot write any files to the workspace
- Reports are generated by GitLab after a green job
= Set `artifacts:when: always`.
? How does the version computed in one job reach a later job?
+ Through a dotenv report written by the first job
- Through an export command in the first script
- Through the cache key of the second job
- Through the name of the first job's stage
= Shell exports end with the job.
? A build writes to `/tmp/out` and the upload warns of no matching files. Why?
+ Only paths inside the project directory are collected
- The /tmp directory is read-only during the script
- Artifacts require the files to be compressed first
- The pattern must include the runner's host name
= Artifact paths are relative to the project directory.
? Which is the right place for a release that must exist in two years?
+ A package or container registry
- A job artifact with a short expiry
- The runner's local build directory
- A cache keyed on the release tag
= Artifacts and caches are temporary by design.

@@ gitlab-cicd-pipelines-zero-hero-m03-runners-and-executors
summary: Choose a runner executor, register a runner, size concurrency and fix jobs that stay stuck or fail before the script.
minutes: 40
== overview
GitLab schedules jobs; **GitLab Runner** executes them. A runner is a separate program that asks the server for work. Its **executor** decides what a job runs in: a shell on the host, a Docker container, a Kubernetes pod or a machine created on demand.

The executor determines isolation, speed and how reproducible builds are. Shell is simple and fast and leaves state behind. Containers give a clean, declared environment. Kubernetes and autoscaling executors add capacity when the queue grows.

GitLab.com offers hosted runners, so running your own is justified by private network access, special hardware, cost at volume or data rules. If none apply, you are taking on patching and capacity planning for nothing.
== how
The runner polls GitLab over outbound HTTPS. A job goes to a runner that is available to the project (instance, group or project runner) and whose **tags** include all the job's tags. A runner can be configured to take untagged jobs or not. A protected runner accepts only jobs from protected branches and tags.

Registration uses a runner authentication token (`glrt-...`) created in the UI or API; the older registration tokens are deprecated. Settings live in `config.toml`: `concurrent` caps jobs across the whole process and `limit` caps one `[[runners]]` entry.

| Executor | Isolation | Typical use |
|---|---|---|
| `shell` | None, host user | Special hardware, simple hosts |
| `docker` | Container per job | General builds |
| `kubernetes` | Pod per job | Elastic cluster capacity |
| `docker-autoscaler` | Containers on on-demand VMs | Replaces Docker Machine |

> [!GOTCHA] A new `config.toml` often has `concurrent = 1`. Registering a second runner on the same host does not add parallelism until that number is raised.
== diagram layers | Path of one job
GitLab server :: holds the queue and matches tags
Runner process :: requests jobs and streams logs
Executor :: prepares the environment
Job environment :: clones, restores cache, runs script
== walkthrough
The commands register a Docker runner and check it. The configuration excerpt shows the two numbers that limit parallel work and the job that targets the runner.
== example Register and verify a Docker runner
```bash
$ sudo gitlab-runner register --non-interactive --url https://gitlab.example.com \
    --token glrt-EXAMPLE0000000000000 --executor docker --docker-image alpine:3.22
...
Verifying runner... is valid
Runner registered successfully. Feel free to start it, but if it's running already the config should be automatically reloaded!
$ sudo gitlab-runner list
Runtime platform  arch=amd64 os=linux ...
build-01  Executor=docker Token=glrt-EXAMPLE... URL=https://gitlab.example.com
```
== example Concurrency and container settings
```toml
concurrent = 4

[[runners]]
  name = "build-01"
  url = "https://gitlab.example.com"
  executor = "docker"
  limit = 4
  [runners.docker]
    image = "alpine:3.22"
    privileged = false
    pull_policy = ["if-not-present"]
```
== example A job that selects a tagged runner
```yaml
gpu_smoke:
  tags: [linux, gpu]
  script:
    - nvidia-smi --query-gpu=name --format=csv,noheader
  timeout: 20m
```
== fail Job is stuck with a message about no runners matching all of the job's tags
cause: No online runner available to the project carries every tag, or the only match is protected and the branch is not.
fix: Correct the tags, enable the runner for the project, or run from a protected ref if that is intended.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" "https://gitlab.example.com/api/v4/projects/42/runners?status=online" | jq -r '.[] | "\(.id) \(.description)"'
```output
17 build-01
```
== fail "Job failed (system failure)" with "Cannot connect to the Docker daemon"
cause: The Docker executor cannot reach the daemon on the runner host because it is stopped or the runner user lacks access to the socket.
fix: Start Docker on the host and confirm the runner service can use it.
check: sudo systemctl is-active docker
```output
inactive
```
== fail Jobs queue although the host is idle
cause: `concurrent` or the runner's `limit` is lower than the demand.
fix: Raise the numbers in line with CPU and memory, then watch job duration to detect contention.
check: sudo grep -E '^concurrent|limit' /etc/gitlab-runner/config.toml
```output
concurrent = 1
```
== practice
Register a runner on a test machine with a tag, then run a tagged job and one with a wrong tag. Verify success: the first log names your runner near the top, the second stays pending with a tag explanation, and raising `concurrent` lets two tagged jobs run together.
== real
Organisations run fleets per trust level: general runners for merge requests, protected runners with deployment access only for protected refs. Autoscaled or Kubernetes runners absorb morning peaks and scale down overnight. The recurring problems are full disks from images and volumes, image pull rate limits and runners left on old versions, so hosts are rebuilt from code and monitored for queue time.
== takeaways
- The executor defines isolation; choose it deliberately.
- All job tags must be present on the runner.
- `concurrent` and `limit` cap parallel jobs.
- Protect runners that can reach production.

> [!TIP] Read the first lines of a failing job log: they name the runner, its version and executor, which often explains why the same job passes elsewhere.
== quiz
? A job tagged `docker, arm64` stays pending while a runner tagged `docker` is idle. Why?
+ The runner lacks one of the required tags
- Idle runners only take untagged jobs first
- The arm64 tag must be written in capitals
- Two tags require two separate runners
= Every tag on the job must be present.
? Which executor gives each job a fresh filesystem with a declared image?
+ Docker
- Shell
- SSH
- VirtualBox host shell
= A new container is created per job.
? A host has two registered runners and still runs one job at a time. What is the likely cause?
+ The global concurrent value is one
- The two runners share the same name
- Docker allows only a single container
- The jobs belong to different stages only
= `concurrent` caps the whole runner process.
? Why mark a deployment runner as protected?
+ So only jobs from protected refs can use it
- So its token is never written to disk
- So jobs on it cannot be cancelled by anyone
- So it receives jobs before other runners do
= It keeps arbitrary branches away from that host's access.
? What does `privileged = true` mostly give up?
+ Isolation between the job and the host
- The ability to pull images from registries
- The use of cache between pipeline runs
- The option to set tags on the runner
= A privileged container can take control of the host.

@@ gitlab-cicd-pipelines-zero-hero-m04-variables-and-environments
summary: Scope CI/CD variables by environment and branch protection, understand precedence and use ID tokens for cloud access.
minutes: 40
== overview
**Variables** feed configuration and secrets into jobs. **Environments** name the places you deploy to and keep a history of what went where.

Together they let one job definition deploy to staging and production with different values, without credentials in the repository.

A CI variable is convenient, but it is not a full secret manager: project members with enough rights can read or expose it, and rotation is manual, and every job that receives a value can send it anywhere it can reach. For high-value credentials, prefer short-lived tokens through OIDC or an external vault. For ordinary non-secret settings that should be reviewed with the code, put them in the YAML.
== how
Variables come from several places: predefined ones such as `CI_COMMIT_SHA`, the YAML, project, group and instance settings, dotenv reports, and values given when a pipeline is run. When names collide, pipeline variables given at run time beat project variables, which beat group and instance ones, which beat values in the YAML.

A variable can be **protected** (only on protected branches and tags), **masked** (hidden in logs; the value must be a single line of at least 8 characters) and scoped to an **environment**. A job with `environment:` receives variables whose scope matches that name.

With `id_tokens`, the job receives a signed JWT for the audience you choose; a cloud provider verifies it and issues temporary credentials.

| Flag | Protects against | Does not protect against |
|---|---|---|
| Masked | Accidental printing | Encoded or deliberate leaks |
| Protected | Use from unprotected branches | Code merged into protected ones |
| Environment scope | Wrong target's value | A job that names that environment |

> [!GOTCHA] A protected variable is simply absent on a feature branch. The script receives an empty string, not an error, unless you check for it.
== diagram flow | How a value reaches a deploy job
Settings :: variable with environment scope and flags
Pipeline creation :: branch protection is evaluated
Job :: environment name selects the scoped value
Script :: reads it as an environment variable
Deployment record :: GitLab stores commit and environment
== walkthrough
The job deploys to whichever environment the rule selects and fails early when a value is missing. The API commands create a scoped variable and read the deployment history.
== example One template, two environments, an ID token
```yaml
.deploy:
  image:
    name: amazon/aws-cli:2.27.0
    entrypoint: [""]
  id_tokens:
    AWS_ID_TOKEN:
      aud: https://gitlab.example.com
  script:
    - : "${DEPLOY_ROLE_ARN:?not set for this environment or ref}"
    - echo "$AWS_ID_TOKEN" > /tmp/token
    - export AWS_WEB_IDENTITY_TOKEN_FILE=/tmp/token AWS_ROLE_ARN="$DEPLOY_ROLE_ARN"
    - ./scripts/deploy.sh

deploy_staging:
  extends: .deploy
  environment: staging
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

deploy_production:
  extends: .deploy
  environment: production
  rules:
    - if: $CI_COMMIT_TAG
      when: manual
```
== example Create a protected variable for production only
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    --request POST "https://gitlab.example.com/api/v4/projects/42/variables" \
    --form key=DEPLOY_ROLE_ARN --form value=arn:aws:iam::111122223333:role/shop-prod \
    --form protected=true --form environment_scope=production \
    | jq '{key, protected, environment_scope}'
{
  "key": "DEPLOY_ROLE_ARN",
  "protected": true,
  "environment_scope": "production"
}
```
== example What was deployed last
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    "https://gitlab.example.com/api/v4/projects/42/deployments?environment=production&order_by=created_at&sort=desc&per_page=2" \
    | jq -r '.[] | "\(.status) \(.ref) \(.sha[0:8])"'
success v2.4.0 4be09d1c
success v2.3.1 9c1e7ab3
```
== fail The variable is empty in a tag pipeline
cause: It is protected and the tag pattern is not a protected tag.
fix: Protect the release tag pattern, for example `v*`, instead of removing protection from the variable.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" https://gitlab.example.com/api/v4/projects/42/protected_tags | jq -r '.[].name'
```output
release-*
```
== fail A variable set in the YAML is ignored
cause: A project or group variable, or one typed when running the pipeline, has the same name and higher precedence.
fix: Remove or rename the setting, using a distinct prefix for pipeline-owned names.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" https://gitlab.example.com/api/v4/projects/42/variables | jq -r '.[].key'
```output
DEPLOY_ROLE_ARN
LOG_LEVEL
```
== fail The cloud refuses the ID token
cause: The `aud` in the job does not match the provider's configured audience, or the role condition on `sub` names a different project or ref.
fix: Align the audience and condition with the claims; GitLab's subject has the form `project_path:group/project:ref_type:tag:ref:v2.4.0`.
check: echo "$AWS_ID_TOKEN" | cut -d. -f2 | tr '_-' '/+' | base64 -d 2>/dev/null | jq -r '.aud, .sub'
```output
https://gitlab.example.com
project_path:acme/shop:ref_type:tag:ref:v2.4.0
```
== practice
Create the same variable name with two environment scopes and two jobs that print it. Verify success: each job shows its own value, and marking the production one protected makes it empty on a feature branch.
== real
Teams keep credentials at group level only when every project in the group should truly share them. Production variables are scoped and protected, and many are replaced over time by ID tokens so nothing needs rotating. Scripts guard required variables at the top, turning a confusing failure deep in a tool into a clear first line.
== takeaways
- Run-time variables override stored ones, which override the YAML.
- Protected variables exist only on protected refs.
- Environment scope follows the job's `environment` name.
- ID tokens replace stored cloud keys.

> [!TIP] Use `${NAME:?message}` for every variable a deploy cannot work without, so a scoping mistake stops the job before it touches anything.
== quiz
? A job on a feature branch gets an empty `API_KEY` that works on main. Why?
+ The variable is protected
- The variable is masked
- The job lacks a stage
- The runner cached it
= Protected variables are only passed to protected refs.
? Which value wins: a project variable or the same name in the YAML?
+ The project variable
- The YAML value
- Whichever is longer
- Neither, the job fails
= Settings override the configuration file.
? Why does masking not stop a determined leak?
+ A transformed value no longer matches the masked string
- Masked values are stored in the repository history
- Masking applies only to the first line of a log
- Masked variables are visible to every visitor
= Only literal occurrences are hidden.
? What selects a variable scoped to `production`?
+ The job's environment keyword
- The job's stage name
- The runner's tag list
- The commit message text
= Scope matching uses the environment name.
? What does `id_tokens` avoid?
+ Keeping a long-lived cloud key in settings
- Writing any script for the deploy step
- Needing a runner for the deploy job
- Protecting the branch that deploys
= The cloud issues temporary credentials from the signed token.

@@ gitlab-cicd-pipelines-zero-hero-m05-container-registry-in-ci
summary: Build images in CI without a privileged daemon, tag and promote them by digest and keep the registry from growing without bound.
minutes: 40
== overview
GitLab includes a **container registry** per project. A CI job can build an image, push it there with credentials GitLab provides, and later jobs or clusters pull it.

The image becomes the unit that moves through environments: build once, test that image, promote the same bytes.

The hard part is building an image inside CI, which itself runs in a container. Docker-in-Docker works and needs a privileged runner. **BuildKit** in rootless mode and Buildah avoid the daemon on the host; the once popular Kaniko is no longer maintained. Do not build images at all for a project that ships a library or static files that have a better registry or host.
== how
Jobs receive `CI_REGISTRY`, `CI_REGISTRY_IMAGE`, `CI_REGISTRY_USER` and `CI_REGISTRY_PASSWORD`. The password is tied to the job and stops working when it ends, so it must not be copied into a cluster; use a deploy token for long-lived pulls.

Besides images, the registry can hold that build cache under its own name. Pushes are authorised by the role of the user who triggered the pipeline.

A **tag** is a movable label. A **digest** (`sha256:...`) identifies the manifest content and cannot be repointed. Each CI job starts with an empty builder, so layer reuse requires importing and exporting a build cache from the registry.

| Builder | Needs privileged runner | Notes |
|---|---|---|
| Docker-in-Docker | Yes | Familiar `docker` commands |
| BuildKit rootless | No, but needs relaxed seccomp/AppArmor | `buildctl-daemonless.sh` |
| Buildah | Depends on isolation and storage setup | No daemon |

> [!GOTCHA] Deleting tags does not immediately free storage. The layers are removed by registry garbage collection, and layers still referenced by another tag stay.
== diagram flow | Build once and promote
Source commit :: triggers the build job
Builder :: produces layers and a manifest
Registry :: stores the image under the commit tag
Scan and test :: run against that digest
Release tag :: added to the same digest
== walkthrough
The first job builds with rootless BuildKit and a registry cache. The second gives the tested image a release name without rebuilding, and the commands read the digest and the stored tags.
== example Build and push with rootless BuildKit
```yaml
build_image:
  stage: build
  image:
    name: moby/buildkit:rootless
    entrypoint: [""]
  variables:
    BUILDKITD_FLAGS: --oci-worker-no-process-sandbox
  script:
    - mkdir -p ~/.docker
    - |
      echo "{\"auths\":{\"$CI_REGISTRY\":{\"auth\":\"$(printf '%s:%s' "$CI_REGISTRY_USER" "$CI_REGISTRY_PASSWORD" | base64 | tr -d '\n')\"}}}" > ~/.docker/config.json
    - |
      buildctl-daemonless.sh build --frontend dockerfile.v0 \
        --local context=. --local dockerfile=. \
        --import-cache type=registry,ref=$CI_REGISTRY_IMAGE/cache \
        --export-cache type=registry,ref=$CI_REGISTRY_IMAGE/cache,mode=max \
        --output type=image,name=$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA,push=true
```
== example Promote the tested image under a release tag
```yaml
release_image:
  stage: release
  image:
    name: gcr.io/go-containerregistry/crane:debug
    entrypoint: [""]
  script:
    - crane auth login "$CI_REGISTRY" -u "$CI_REGISTRY_USER" -p "$CI_REGISTRY_PASSWORD"
    - crane tag "$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA" "$CI_COMMIT_TAG"
  rules:
    - if: $CI_COMMIT_TAG
```
== example Confirm both names point at one digest
```bash
$ crane digest registry.example.com/acme/shop:v2.4.0
sha256:7e1f3c...b90a
$ crane digest registry.example.com/acme/shop:4be09d1c6c3e1a7b2f9d8e5a0c4b3a2f1e0d9c8b
sha256:7e1f3c...b90a
```
== fail Docker-in-Docker job says "Cannot connect to the Docker daemon at tcp://docker:2375"
cause: The `dind` service is missing or did not start because the runner is not privileged, or client and daemon disagree on TLS.
fix: Add the `docker:dind` service, use a privileged runner dedicated to builds, and set `DOCKER_TLS_CERTDIR: "/certs"` with TLS client settings.
check: sudo grep -n 'privileged' /etc/gitlab-runner/config.toml
```output
14:    privileged = false
```
== fail Push is refused with "denied: requested access to the resource is denied"
cause: The image name does not start with this project's registry path, or the login used another project's credentials.
fix: Tag images under `$CI_REGISTRY_IMAGE`; to push elsewhere use a token with write access there.
check: echo "$CI_REGISTRY_IMAGE"
```output
registry.example.com/acme/shop
```
== fail The cluster cannot pull an image that CI pushed earlier
cause: The pull secret holds the job password, which expired with the job.
fix: Create a deploy token with `read_registry` and use it in the cluster's pull secret.
check: kubectl get events --field-selector reason=Failed -o jsonpath='{.items[0].message}'
```output
Failed to pull image "registry.example.com/acme/shop:v2.4.0": ... unauthorized ...
```
== practice
Add a build job and a release job on a test project. Push a tag. Verify success: `crane digest` returns the same value for the commit tag and the release tag, and a second build with no source change reports cached steps.
== real
Teams tag every build with the commit SHA and add human version tags only on release; deployments refer to digests. Registry cleanup policies remove old commit tags on a schedule while protecting release patterns, otherwise storage grows without limit. Build runners are separated from deploy runners, because anything that can build arbitrary Dockerfiles with elevated rights should not also hold production access.
== takeaways
- Promote one image by adding tags; do not rebuild per environment.
- Job registry passwords expire with the job.
- Rootless builders avoid privileged runners at the cost of some setup.
- Plan tag cleanup from the first week.

> [!TIP] Write the pushed digest to a dotenv report in the build job, so later jobs deploy exactly that manifest even if a tag moves.
== quiz
? Why deploy by digest instead of tag?
+ A digest cannot later point to different content
- A digest is shorter and faster to download
- Tags cannot be pulled by Kubernetes clusters
- Digests are kept even after repository deletion
= Tags can be overwritten.
? A cluster pull worked during the pipeline and fails the next day with unauthorized. What is wrong?
+ It was given the job's temporary registry password
- The image was rebuilt with a different base layer
- The registry deletes every image after one day
- The digest changes each time the cluster restarts
= The job credential ends with the job.
? What does a Docker-in-Docker build require of the runner?
+ Privileged mode
- A shell executor
- A protected tag
- A GPU device
= The inner daemon needs elevated rights.
? How does a fresh job reuse layers from the previous pipeline?
+ By importing a build cache from the registry
- By reading the previous job's shell history
- By keeping the builder daemon running for days
- By listing the image tags before each build
= The builder starts empty, so cache must be fetched.
? Storage did not shrink after deleting many tags. Why?
+ Layers remain until garbage collection and while referenced
- Deleted tags are renamed and kept in the project
- The registry compresses images only once a year
- Tags are stored separately from any image layers
= Space is reclaimed by collecting unreferenced blobs.

@@ gitlab-cicd-pipelines-zero-hero-m06-security-and-compliance-jobs
summary: Add GitLab's scanning templates, read and gate on their reports and enforce scans that project owners cannot simply remove.
minutes: 40
== overview
GitLab ships CI templates for static analysis, secret detection, container scanning and more. Including one adds a job that writes a standard report.

**Security jobs** find problems in the change; **compliance controls** make sure those jobs actually run, on every project that must have them, and that someone approves exceptions.

Availability depends on the license tier: several scanners run on the free tier, while dashboards, merge request approval based on findings and enforced policies need higher tiers. Scanning also adds pipeline time and triage work that someone has to own. A green security job therefore does not mean "no findings": by default many of these jobs succeed even when they report vulnerabilities.
== how
An included template defines jobs such as `semgrep-sast` or `secret_detection`. Each runs an analyzer image and saves a JSON report as `artifacts:reports`. The job's exit status reflects whether the scanner **ran**, and templates commonly set `allow_failure: true`.

To block on findings without policy features, add a later job that reads the report and exits non-zero. With the higher tiers, **merge request approval policies** require approval when findings match, and **pipeline execution policies** inject jobs from a separate policy project into other projects' pipelines, where they cannot be edited away. These replace the older compliance pipelines, which are deprecated.

| Scan | Template | Looks at |
|---|---|---|
| SAST | `Jobs/SAST.gitlab-ci.yml` | Source code |
| Secret detection | `Jobs/Secret-Detection.gitlab-ci.yml` | Commits |
| Container scanning | `Jobs/Container-Scanning.gitlab-ci.yml` | A built image |

> [!GOTCHA] A project that restricts jobs with `workflow:rules` or uses its own `stages` can prevent a template's job from appearing. Check the pipeline for the job, not just the file for the include.
== diagram flow | From finding to decision
Template include :: adds the scanner job
Scanner :: writes a JSON report artifact
Gate :: policy or script evaluates severities
Approval :: a named group accepts an exception
Merge :: proceeds only when the gate passes
== walkthrough
The pipeline includes three scans, points container scanning at the image built earlier and adds a simple severity gate that works on any tier.
== example Include scanners and gate on critical findings
```yaml
include:
  - template: Jobs/SAST.gitlab-ci.yml
  - template: Jobs/Secret-Detection.gitlab-ci.yml
  - template: Jobs/Container-Scanning.gitlab-ci.yml

stages: [build, test, gate]

variables:
  SAST_EXCLUDED_PATHS: "tests, docs"

container_scanning:
  variables:
    CS_IMAGE: $CI_REGISTRY_IMAGE:$CI_COMMIT_SHA

secret_detection:
  artifacts:
    paths: [gl-secret-detection-report.json]

secret_gate:
  stage: gate
  image: alpine:3.22
  needs:
    - job: secret_detection
      artifacts: true
  before_script: [apk add --no-cache jq]
  script:
    - n=$(jq '.vulnerabilities | length' gl-secret-detection-report.json)
    - echo "secrets found=$n"
    - test "$n" -eq 0
```
== example Summarise a report on your machine
```bash
$ jq -r '.vulnerabilities[] | "\(.severity)\t\(.location.file):\(.location.start_line)\t\(.name)"' gl-sast-report.json
High	app/db.py:42	Improper neutralization of special elements used in an SQL Command ('SQL Injection')
Medium	app/auth.py:17	Use of a broken or risky cryptographic algorithm
```
== example Scan history, not only the new commits
Set the variable for a one-off run when introducing detection to an old repository.
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" --header "Content-Type: application/json" \
    --request POST "https://gitlab.example.com/api/v4/projects/42/pipeline" \
    --data '{"ref":"main","variables":[{"key":"SECRET_DETECTION_HISTORIC_SCAN","value":"true"}]}' \
    | jq '{id, status}'
{
  "id": 9044,
  "status": "created"
}
```
== fail The scan job is green but the report contains critical findings
cause: The analyzer exits successfully after writing its report; nothing evaluates the content.
fix: Add an approval policy or a gate job that reads the report.
check: jq '[.vulnerabilities[] | select(.severity=="Critical")] | length' gl-sast-report.json
```output
3
```
== fail The scanner job does not appear in merge request pipelines
cause: The template's jobs run in branch pipelines while `workflow:rules` creates only merge request pipelines for this branch.
fix: Use the template's documented setting or latest variant for merge request pipelines, or add rules to the scanner jobs.
check: grep -n -A4 '^workflow:' .gitlab-ci.yml
```output
1:workflow:
2-  rules:
3-    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```
== fail Container scanning cannot find the image
cause: It ran before the image was pushed, or `CS_IMAGE` names a tag that the build job does not produce.
fix: Make the scan need the build job and use the same tag expression in both.
check: crane ls registry.example.com/acme/shop | tail -n 3
```output
9c1e7ab34f0d
latest
v2.3.1
```
== practice
Add secret detection to a test project, commit a fake token in a recognised format and add the gate job. Verify success: the report lists the file, the gate fails the pipeline, and removing the value from the branch history makes it pass. Never test with a real credential.
== real
Security teams define a small set of enforced scans centrally and let projects add more. Findings are triaged with a dismissal reason, so the same false positive is not argued every week. Rolling out to old repositories starts in reporting mode, then blocks new critical findings. Analyzer images are mirrored into an internal registry where runners have no internet access.
== takeaways
- A successful scan job means the scanner ran, not that the code is clean.
- Gating needs a policy or an explicit check of the report.
- Rules and workflow settings can silently drop scanner jobs.
- Enforcement belongs outside the project being checked.

> [!TIP] After adding a template, open one pipeline and download the report to confirm it analysed your language; an empty report can mean nothing was scanned.
== quiz
? A SAST job passes although its report lists a critical issue. Why?
+ The job status reflects execution, not the findings
- Critical issues are removed from reports by default
- SAST results apply only to the previous commit
- The report is written after the status is final
= Gating must be configured separately.
? Which control stops a project owner from deleting a required scan?
+ A pipeline execution policy from a separate project
- An include line at the top of the project's file
- A stage named security placed before the others
- A project variable that turns the scanner on
= The job is injected from outside the project.
? Why might a scanner job be absent from a pipeline that includes its template?
+ Rules did not match this pipeline type
- Templates are applied only on weekends
- Scanner jobs require a manual first run
- The include must be the last line in the file
= Template jobs have their own rules.
? What should you do with a real secret found by detection?
+ Revoke it and issue a new one
- Delete the report that lists it
- Rename the variable that holds it
- Exclude the file from scanning
= The value is exposed once committed.
? Container scanning needs which thing to exist first?
+ A pushed image to analyse
- A released version tag
- A protected environment
- A completed deployment
= It inspects image layers from the registry.

@@ gitlab-cicd-pipelines-zero-hero-m07-multi-project-pipelines
summary: Trigger pipelines across repositories, pass values, wait for results and grant job token access without over-sharing.
minutes: 40
== overview
A release often spans repositories: a shared library, the services that use it, a deployment repository. **Multi-project pipelines** let a job in one project start a pipeline in another and, if wanted, wait for its result.

This makes a cross-repository dependency visible and testable: the library can learn that it breaks a consumer before the consumer upgrades.

Chaining repositories also couples them. If project A cannot release until B, C and D are green, you have rebuilt a monolith with worse tooling. Prefer publishing versioned artifacts that consumers adopt at their own pace, and reserve triggers for cases where the order truly matters.
== how
A job with `trigger:project` creates a downstream pipeline on the chosen branch, on behalf of the user who started the upstream one, who therefore needs permission to run pipelines there. The trigger job has no script and uses no runner.

By default it succeeds as soon as the downstream pipeline is created. `strategy: mirror` (GitLab 18.2+, preferred over `depend`) makes it show the downstream result. Variables defined on the trigger job are passed down.

Jobs that call another project's API or clone it can use `CI_JOB_TOKEN`, but the target project must add the calling project to its **job token allowlist**. External systems use a pipeline trigger token.

| Method | Starts from | Credential |
|---|---|---|
| `trigger:` job | A GitLab pipeline | User permissions |
| Trigger API | Any system | Trigger token |
| `CI_JOB_TOKEN` call | A running job | Job token plus allowlist |

> [!GOTCHA] Without a strategy, the upstream pipeline turns green while the downstream one is still running or already failed.
== diagram map | A library and its consumers | shared library
service billing :: triggered to test the new commit
service ledger :: triggered to test the new commit
deploy repository :: receives the version to release
external system :: uses a trigger token over the API
== walkthrough
The library triggers a consumer and waits. The consumer accepts the value and clones the library with its job token. The last command starts a pipeline from outside GitLab.
== example Upstream: trigger a consumer and mirror it
```yaml
check_billing:
  stage: verify
  variables:
    LIB_REF: $CI_COMMIT_SHA
  trigger:
    project: acme/billing
    branch: main
    strategy: mirror
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```
== example Downstream: react to the variable
```yaml
test_with_lib:
  image: python:3.13
  script:
    - git clone "https://gitlab-ci-token:${CI_JOB_TOKEN}@${CI_SERVER_HOST}/acme/money.git"
    - git -C money checkout "$LIB_REF"
    - pip install ./money -r requirements.txt
    - pytest -q
  rules:
    - if: $LIB_REF && ($CI_PIPELINE_SOURCE == "pipeline" || $CI_PIPELINE_SOURCE == "trigger")
```
== example Start a pipeline with a trigger token
```bash
$ curl -s --request POST --form token="$TRIGGER_TOKEN" --form ref=main \
    --form "variables[LIB_REF]=4be09d1c" \
    "https://gitlab.example.com/api/v4/projects/57/trigger/pipeline" | jq '{id, status, source}'
{
  "id": 9102,
  "status": "created",
  "source": "trigger"
}
```
== fail The trigger job fails and no downstream pipeline exists
cause: The user running the upstream pipeline cannot run pipelines on the target branch, or no downstream job's rules match the source `pipeline`.
fix: Grant the needed role on the target or add a rule for `$CI_PIPELINE_SOURCE == "pipeline"`.
check: grep -c '"pipeline"' .gitlab-ci.yml
```output
0
```
== fail Clone with the job token is refused
cause: The target project's job token allowlist does not include the calling project.
fix: In the target project's CI/CD settings add the calling project or group to the allowlist.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" https://gitlab.example.com/api/v4/projects/61/job_token_scope/allowlist | jq -r '.[].path_with_namespace'
```output
acme/money
```
== fail Upstream is green while the consumer's tests failed
cause: The trigger job has no `strategy`, so it only reports that the pipeline was created.
fix: Add `strategy: mirror`, or `depend` on versions before 18.2.
check: grep -A6 '^check_billing:' .gitlab-ci.yml
```output
check_billing:
  stage: verify
  trigger:
    project: acme/billing
    branch: main
```
== practice
Make two test projects where the first triggers the second and passes its commit SHA. Verify success: the second project's log prints the SHA, and making its test fail turns the first project's trigger job red.
== real
Platform teams use triggers for a deployment repository that receives a version and applies it, which keeps production credentials in one project. Library owners run consumer tests on merge requests for a few key consumers only; testing all of them does not scale. Allowlists are reviewed periodically, since each entry lets another project's jobs act against this one.
== takeaways
- Trigger jobs need a strategy to carry the downstream result.
- Job token access is granted by the target, not taken by the caller.
- Downstream rules must accept the pipeline source.
- Couple repositories only where ordering matters.

> [!TIP] Pass the upstream commit SHA rather than a branch name, so a rerun tests the same code even after the branch has moved.
== quiz
? Which setting makes the upstream job reflect the downstream outcome?
+ strategy mirror
- allow_failure true
- needs optional
- resource_group
= It copies the downstream status.
? A job's `CI_JOB_TOKEN` cannot read project B. Who must change something?
+ A maintainer of project B, by adding A to the allowlist
- A maintainer of project A, by protecting its branches
- The runner administrator, by adding a new tag
- The job author, by printing the token before use
= The allowlist lives on the accessed project.
? What should an external build system use to start a pipeline?
+ A pipeline trigger token
- A runner authentication token
- A registry deploy token
- A personal SSH key
= Trigger tokens exist for this.
? Every job in the downstream project has rules that match only merge request pipelines. What happens on trigger?
+ The downstream pipeline cannot be created with no jobs
- The upstream runner executes the downstream scripts
- Variables are delivered to the wrong project
- The trigger token is revoked after one attempt
= If no job matches, there is no pipeline to create.
? When is publishing a versioned package better than triggering consumers?
+ When consumers can upgrade on their own schedule
- When both repositories must deploy in one order
- When the consumer has no pipeline of any kind
- When the library must block the consumer's release
= It decouples the release cycles.

@@ gitlab-cicd-pipelines-zero-hero-m08-review-apps-and-merge-trains
summary: Give each merge request a temporary running copy and use merge trains so the main branch is tested as it will be after merging.
minutes: 40
== overview
A **review app** is a temporary deployment of a merge request's code at its own URL, so reviewers and testers use the change instead of imagining it. A **merge train** queues merge requests and tests each one together with those ahead of it.

They solve different problems. Review apps catch "it does not behave as expected". Merge trains catch "each change passed alone and the combination is broken".

Review apps cost infrastructure and need test data without real customer records. Merge trains require a paid tier and pay off only when merges are frequent; a team merging twice a day can simply require an up to date branch.
== how
A review app is an ordinary deploy job whose environment has a dynamic name such as `review/$CI_COMMIT_REF_SLUG`, a `url`, an `on_stop` job and optionally `auto_stop_in`. The stop job runs when the branch is deleted, the merge request closes or the timer expires.

A **merged results** pipeline runs on a temporary merge of source and target. A merge train extends this: the second request is tested with the first already applied, and so on, in parallel. If one fails it leaves the train and the pipelines behind it restart without it. Trains require pipelines that run for merge request events.

| Pipeline type | Code tested |
|---|---|
| Branch | The branch alone |
| Merge request | The branch, in merge request context |
| Merged results | Branch merged with target |
| Merge train | Target plus earlier queued requests plus this one |

> [!GOTCHA] If the pipeline has no job for `merge_request_event`, a merge request cannot join a train, and enabling the setting appears to do nothing.
== diagram flow | A train of three merge requests
Target branch :: current tip
Car one :: tip plus request A
Car two :: tip plus A and B
Car three :: tip plus A, B and C
Failure in B :: B leaves and C is rebuilt on A
== walkthrough
The pipeline deploys a review app and can tear it down without checking out the branch. The commands find old review environments and look at the current train.
== example Deploy and stop without the source branch
`GIT_STRATEGY: none` lets the stop job run after the branch is gone, so it relies on tools in the image only.
```yaml
review:
  stage: deploy
  image: alpine/helm:3.19.0
  script:
    - helm upgrade --install "rv-$CI_MERGE_REQUEST_IID" ./chart --set image.tag="$CI_COMMIT_SHA"
  environment:
    name: review/$CI_COMMIT_REF_SLUG
    url: https://rv-$CI_MERGE_REQUEST_IID.review.example.com
    on_stop: review_stop
    auto_stop_in: 3 days
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"

review_stop:
  stage: deploy
  image: alpine/helm:3.19.0
  variables:
    GIT_STRATEGY: none
  script:
    - helm uninstall "rv-$CI_MERGE_REQUEST_IID" --ignore-not-found
  environment:
    name: review/$CI_COMMIT_REF_SLUG
    action: stop
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
      when: manual
      allow_failure: true
```
== example Find review releases still running
```bash
$ helm list --filter '^rv-' --short
rv-311
rv-318
rv-322
```
== example Inspect the merge train
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    "https://gitlab.example.com/api/v4/projects/42/merge_trains?scope=active&sort=asc" \
    | jq -r '.[] | "!\(.merge_request.iid) \(.target_branch) \(.status)"'
!311 main fresh
!318 main fresh
```
== fail Review environments pile up after branches are merged
cause: The stop job is in a different stage or has rules that exclude it, so GitLab cannot run it, or it needs the deleted branch.
fix: Keep deploy and stop jobs with matching rules and stage, set `GIT_STRATEGY: none` and add `auto_stop_in` as a backstop.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" "https://gitlab.example.com/api/v4/projects/42/environments?states=available&search=review" | jq length
```output
47
```
== fail A merge request keeps being dropped from the train
cause: Its train pipeline fails because it conflicts in behaviour with a request ahead of it, or because a test is flaky.
fix: Read the train pipeline's log, not the earlier branch pipeline; fix the interaction, or quarantine the flaky test.
check: git log --oneline origin/main -3
```output
4be09d1 Rename Money.cents to Money.minor
9c1e7ab Add ledger export
7d1f0c2 Bump base image
```
== fail The stop job fails with a missing chart or script
cause: It runs with `GIT_STRATEGY: none`, so no repository files exist.
fix: Use only commands present in the image, or fetch what is needed from a registry.
check: ls ./chart
```output
ls: ./chart: No such file or directory
```
== practice
Add a review job that publishes a static page per merge request and a matching stop job. Verify success: the merge request shows a link to the environment, closing it removes the page, and no release with that number remains.
== real
Teams cap review apps with short `auto_stop_in`, resource quotas in the namespace and seeded synthetic data. A wildcard DNS record and certificate serve every environment. With merge trains, pipeline speed and test stability matter more than before, because one flaky job restarts everything behind it; teams often fix flakiness first and enable trains second.
== takeaways
- Every review deployment needs a stop path and a time limit.
- Stop jobs must work without the source branch.
- Merge trains test the future state of the target branch.
- Flaky tests are multiplied by a train.

> [!TIP] Include the merge request IID, not the branch name, in resource names; it is short, unique and safe in DNS labels.
== quiz
? What problem does a merge train address?
+ Changes that pass alone but break when combined
- Changes that are too large for a reviewer
- Jobs that wait because no runner is online
- Images that grow with each new release
= Each request is tested with those ahead of it.
? The second of three train cars fails. What happens to the third?
+ Its pipeline restarts without the failed change
- It merges immediately ahead of the first car
- It is closed and must be opened again by hand
- It keeps its pipeline and merges with the failure
= The train is rebuilt behind the removed car.
? Why set `GIT_STRATEGY: none` on the stop job?
+ The source branch may already be deleted
- Cloning is forbidden in protected projects
- The stop job must not use a runner at all
- Helm cannot run inside a repository folder
= Checkout would fail after deletion.
? What is a sensible backstop if nobody clicks stop?
+ auto_stop_in on the environment
- allow_failure on the deploy job
- interruptible on the build job
- expire_in on the job artifacts
= The environment is stopped when the time passes.
? A project enables merge trains but requests never join. What is a likely cause?
+ No job runs for merge request events
- The target branch has too many commits
- The runner uses the Docker executor
- Artifacts are set to expire too soon
= Trains need merge request pipelines.

@@ gitlab-cicd-pipelines-zero-hero-m09-performance-and-caching
summary: Measure where pipeline time goes and cut it with correct caching, parallel tests, early cancellation and shared cache storage.
minutes: 40
== overview
Slow pipelines delay review, encourage large batches and cost compute. Speeding them up starts with measuring: queue time waiting for a runner, preparation (image pull, clone, cache) and the script itself need different remedies.

**Cache** keeps downloadable or recomputable files between pipelines. **Parallelism** splits work across jobs. **Cancellation** stops work nobody needs any more. Each one trades something: stale state, extra runner slots or a lost result.

Do not optimise by removing checks that catch real defects, and do not add a cache that takes longer to restore than to rebuild. The longest chain of dependent jobs sets the pipeline's duration; shortening anything outside it changes the bill and not the wait.
== how
A cache is restored before the script and saved after it. `key:files` derives the key from up to two files, so it changes with the lock file. `policy: pull` only restores; `pull-push` also saves. `fallback_keys` gives a second choice. A cache is a best-effort optimisation and can be missing at any time.

By default a cache lives on the runner that created it. With several runners, configure distributed cache in object storage, or jobs will miss at random depending on where they land.

`parallel: N` creates N copies with `CI_NODE_INDEX` (starting at 1) and `CI_NODE_TOTAL`. Jobs marked `interruptible: true` can be cancelled when a newer pipeline starts on the same ref.

| | Cache | Artifacts |
|---|---|---|
| Purpose | Speed | Pass results |
| Stored | Runner or object storage | GitLab server |
| Guaranteed | No | Yes, until expiry |

> [!GOTCHA] Every job that lists a cache uploads it at the end by default. Many parallel jobs saving the same key spend minutes overwriting each other.
== diagram flow | Where a job's time goes
Queued :: waiting for a free runner
Prepare :: image pull and environment start
Fetch :: clone, cache restore, artifact download
Script :: the real work
Upload :: cache and artifacts saved
== walkthrough
One job fills the cache, test jobs only read it and split the suite. The commands show what the runner reports about the cache and rank jobs by duration.
== example Write the cache once, read it in parallel
```yaml
default:
  interruptible: true

workflow:
  auto_cancel:
    on_new_commit: interruptible

.pip_cache:
  variables:
    PIP_CACHE_DIR: $CI_PROJECT_DIR/.cache/pip
  cache:
    key:
      files: [requirements.lock]
    paths: [.cache/pip]

deps:
  extends: .pip_cache
  stage: build
  script: [pip install -r requirements.lock]

tests:
  extends: .pip_cache
  stage: test
  parallel: 4
  cache:
    policy: pull
  script:
    - pip install -r requirements.lock
    - ./scripts/split_tests.sh "$CI_NODE_INDEX" "$CI_NODE_TOTAL" | xargs pytest
```
== example A cache restore in the job log
```bash
$ pip install -r requirements.lock
Restoring cache
Checking cache for 5f9c1e...-non_protected...
No URL provided, cache will not be downloaded from shared cache server. Instead a local version of cache will be extracted.
Successfully extracted cache
...
```
== example Find the slowest jobs of a pipeline
```bash
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" \
    "https://gitlab.example.com/api/v4/projects/42/pipelines/9001/jobs?per_page=100" \
    | jq -r 'sort_by(-.duration)[:3][] | "\(.duration|floor)s queued=\(.queued_duration|floor)s \(.name)"'
412s queued=3s tests 2/4
188s queued=2s tests 1/4
95s queued=141s build_image
```
== fail Cache hits on some runs and misses on others
cause: Jobs land on different runners and each keeps its own local cache.
fix: Configure `[runners.cache]` with shared object storage, or pin the cache-heavy jobs to one runner by tag.
check: grep -c 'runners.cache' /etc/gitlab-runner/config.toml
```output
0
```
== fail The cache is restored but dependencies download again
cause: The tool writes outside the project directory, and only paths inside it can be cached.
fix: Point the tool's cache directory into `$CI_PROJECT_DIR`, for example with `PIP_CACHE_DIR`.
check: pip cache dir
```output
/root/.cache/pip
```
== fail One parallel job takes far longer than the others
cause: Tests are split by file count while their durations differ greatly.
fix: Split using recorded timings and break up very large test files.
check: curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" "https://gitlab.example.com/api/v4/projects/42/pipelines/9001/jobs?per_page=100" | jq -c '[.[] | select(.name|startswith("tests")) | .duration|floor]'
```output
[188,412,97,104]
```
== practice
Record the duration of a pipeline, add a lock-file cache and split tests in two or more. Verify success: the second run's log reports the cache extracted, the longest chain is shorter, and pushing twice quickly cancels the first pipeline.
== real
Teams watch median and slow-percentile pipeline duration and queue time as they would a service metric. Queue time is solved with runner capacity, preparation time with smaller images near the runner, script time with splitting. Deploy jobs are left non-interruptible, since cancelling halfway can leave a target half updated. Shallow clones via `GIT_DEPTH` help big histories.
== takeaways
- Measure queue, preparation and script time separately.
- A cache may always be absent, so scripts must work without it.
- Use `policy: pull` in jobs that only consume.
- Only the critical path shortens the wait.

> [!TIP] Change one thing per merge request when tuning and compare several runs; a single timing is mostly noise.
== quiz
? Jobs have 3 seconds of script and 4 minutes queued. What helps?
+ More runner capacity
- A larger cache key
- More test splitting
- Shorter artifacts expiry
= The time is spent waiting for a runner.
? Why give parallel test jobs `policy: pull`?
+ They only need to read, and uploading would waste time
- Pull policy is required for jobs in a parallel group
- Push policy deletes the artifacts of the earlier stage
- It makes each job use a different runner machine
= Saving the same cache four times is redundant.
? Which job should not be interruptible?
+ A production deployment
- A lint check
- A unit test run
- A documentation build
= Cancelling mid-change is risky.
? What must a script assume about the cache?
+ It might be missing
- It is always complete
- It matches the lock file exactly
- It is shared by all projects
= Caching is best effort.
? Which change shortens total pipeline duration?
+ Speeding up a job on the longest dependency chain
- Speeding up a job that runs beside a longer one
- Adding more cache paths to every job in the file
- Raising artifact expiry on the final stage jobs
= Parallel work off the critical path does not set the end time.

@@ gitlab-cicd-pipelines-zero-hero-m10-enterprise-gitlab-ci-ops
summary: Standardise pipelines with versioned CI/CD components, operate a runner fleet and monitor the things that break at scale.
minutes: 40
== overview
With hundreds of projects, CI becomes a service that a platform team operates. The problems change: copied YAML drifts, one bad template change breaks everyone, runners saturate on Monday morning and nobody knows who owns a failing shared job.

The tools are **versioned shared configuration** (CI/CD components and project includes), a **managed runner fleet** and **measurement** of queue time, failure causes and usage.

Standardisation has a limit. A central template that tries to serve every stack collects switches until no team understands it. Offer good defaults that teams can adopt and replace in parts, and enforce only what the organisation is accountable for.
== how
A **component** project holds `templates/<name>.yml`. Each file declares typed `spec:inputs`, then a `---` separator, then jobs. Consumers use `include:component` with a version, and inputs are filled in when the configuration is assembled. Releases of the component project can be listed in the CI/CD Catalog. `include:project` with a `ref` is the simpler alternative.

Runners publish Prometheus metrics when `listen_address` is set in `config.toml`. GitLab's API lists runners and lets an administrator pause one before maintenance, so it takes no new jobs while running ones finish.

| Reference | Changes when | Use |
|---|---|---|
| Commit SHA | Never | Strictest pipelines |
| Full version `1.4.2` | Never, by convention | Normal production |
| Partial version `1` | New releases arrive | Low-risk projects |
| `~latest` | Any release | Trials |

> [!GOTCHA] Includes are resolved when a pipeline is created. A template merged on an unpinned branch affects the very next pipeline of every consumer, including hotfix releases.
== diagram layers | A CI platform
Component projects :: versioned building blocks
Policies :: mandatory jobs injected centrally
Project pipelines :: teams compose and extend
Runner fleet :: capacity split by trust and size
Observability :: queue time, failures and usage
== walkthrough
The component defines one input-driven job and a project uses it at a fixed version. The commands read runner metrics and drain a runner for maintenance.
== example A component with inputs
```yaml
spec:
  inputs:
    stage:
      default: test
    python_version:
      default: "3.13"
      options: ["3.12", "3.13"]
---
python_tests:
  stage: $[[ inputs.stage ]]
  image: python:$[[ inputs.python_version ]]
  script:
    - pip install -r requirements.txt
    - pytest -q
```
== example Consume it at a pinned version
```yaml
include:
  - component: $CI_SERVER_FQDN/platform/ci-components/python-test@1.4.2
    inputs:
      python_version: "3.12"

stages: [test]
```
== example Watch and drain a runner
Set `listen_address = ":9252"` at the top of `config.toml` first.
```bash
$ curl -s http://build-01.example.com:9252/metrics | grep -E '^gitlab_runner_(concurrent|jobs)\b'
gitlab_runner_concurrent 4
gitlab_runner_jobs{...,state="running"} 4
$ curl -s --header "PRIVATE-TOKEN: $GL_TOKEN" --request PUT \
    "https://gitlab.example.com/api/v4/runners/17" --form paused=true | jq '{id, paused}'
{
  "id": 17,
  "paused": true
}
```
== fail Many projects fail to create pipelines at the same moment
cause: A shared include changed incompatibly, such as a renamed input or job, and consumers follow a moving reference.
fix: Revert or release a fixed version, then move consumers to pinned versions and test the component in its own pipeline before release.
check: grep -n -A1 'include:' .gitlab-ci.yml
```output
1:include:
2-  - component: $CI_SERVER_FQDN/platform/ci-components/python-test@~latest
```
== fail An include fails saying the file or component cannot be found
cause: The version does not exist, or the user creating the pipeline has no access to the component project.
fix: Use a released version and give consumers read access to the component project.
check: git ls-remote --tags https://gitlab.example.com/platform/ci-components.git
```output
9c1e7ab34f0d...	refs/tags/1.4.1
```
== fail Queue time climbs while runner hosts look busy
cause: Demand exceeds `concurrent` capacity, or heavy jobs share a pool with many small ones.
fix: Add capacity or autoscaling, and give heavy jobs a separate tagged pool.
check: curl -s http://build-01.example.com:9252/metrics | grep -E '^gitlab_runner_concurrent'
```output
gitlab_runner_concurrent 4
```
== practice
Publish a component with one input from a test project, tag it `1.0.0` and include it from a second project. Then release a breaking change as `2.0.0`. Verify success: the consumer keeps passing until you change its version, and an input value outside `options` is rejected at pipeline creation.
== real
Platform teams treat templates like a product: changelog, semantic versions, a sample project that tests each release and a channel for requests. A dependency bot opens version updates in consumers. Runner fleets are built from code, upgraded in waves after the server, and watched for queue time, system failures and disk. Cost reports per group make unbounded parallelism visible before the bill does.
== takeaways
- Share configuration as versioned components with typed inputs.
- Pin references and test shared changes before release.
- Pause runners to drain them before maintenance.
- Queue time and system failure rate show platform health.

> [!TIP] Tag each shared job's log with the component version in its first script line, so support requests arrive with the information you need.
== quiz
? Why can one template merge break hundreds of pipelines at once?
+ Consumers include a moving reference read at creation
- Runners cache old templates for a whole week
- Templates are copied into each repository nightly
- GitLab restarts every running job after a merge
= The next pipeline assembles the new content.
? What does `spec:inputs` give a component?
+ A typed interface checked when the pipeline is created
- A way to store secrets inside the component file
- Extra runners reserved for the component's jobs
- A cache shared between all consuming projects
= Invalid values are rejected early.
? How do you take a runner out of service without killing jobs?
+ Pause it and wait for running jobs to finish
- Delete its token while jobs are running
- Stop the host immediately with a hard reset
- Remove all tags from every job definition
= A paused runner accepts no new jobs.
? Which metric view suggests runner capacity is the limit?
+ Running jobs equal to the concurrent setting with a queue
- Running jobs far below the concurrent setting
- Cache size growing on an otherwise idle host
- Artifacts expiring earlier than configured
= The process is saturated while work waits.
? Which reference suits a production release pipeline?
+ A full pinned version or commit SHA
- The latest release marker
- The component's default branch
- A partial major version only
= It changes only when you change it.
