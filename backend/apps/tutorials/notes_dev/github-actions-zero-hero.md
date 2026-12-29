@@ 1 Repositories, branches, and protection rules
== why
Protection rules make the important branch safe by default: changes arrive by pull request, checks must pass and history cannot be rewritten.

```mermaid
flowchart LR
  f["feature branch"] --> pr["pull request"] --> r{"review + required checks"} --> main["protected main"]
  direct["direct or force push"] -. rejected .-> main
```
== concepts
- **Default branch** — The branch that new clones check out and that pull requests target unless told otherwise.
- **Required status checks** — Named checks that must succeed on a pull request's latest commit before it can merge.
- **Rulesets** — Named rule collections that can target several branches or tags, stack with each other and be switched between active and disabled.
- **Bypass permission** — Listed people, teams or apps may be allowed past a rule, so keep that list short and reviewed.
== example
```bash
$ git push origin main
remote: error: GH006: Protected branch update failed for refs/heads/main.
remote: error: Changes must be made through a pull request.
$ gh api repos/{owner}/{repo}/branches/main/protection --jq '{checks: .required_status_checks.contexts, admins: .enforce_admins.enabled}'
{"admins":true,"checks":["test"]}
```

The exact rejection text varies; repositories may use rulesets instead of classic branch protection, which have their own API.
== fail
**1. A required check stays "Expected" forever.**

The job name changed or the workflow is skipped by a path filter. Match the check name and make sure it always reports.

**2. Administrators push straight to main.**

Rules do not apply to them unless configured.

**3. A merged PR breaks main.**

The branch was behind. Require up to date or use a merge queue.
== real
Organisation rulesets apply the same protection to many repositories at once.
== quiz
? Why can a required check never report?
+ The workflow was skipped or the job renamed
- GitHub is free tier
- The branch is too new
- Reviews are missing
= The rule waits for that exact name.
? What should be blocked on main?
+ Force pushes
- Pull requests
- Status checks
- Tags
= They rewrite shared history.

@@ 2 Pull requests and code review
== why
A pull request is where a change is explained, tested and approved. Small ones get real review.

```mermaid
flowchart LR
  open --> checks --> review --> changes{"changes requested?"}
  changes -- yes --> push["new commits"] --> checks
  changes -- no --> merge
```
== concepts
- **Linked issues** — A keyword such as `Fixes #12` in the description closes the issue when the pull request merges into the default branch.
- **Review states** — A reviewer can comment, approve or request changes; only the last two affect whether required reviews are met.
- **Merge methods** — A merge commit keeps the branch history, squash condenses it into one commit and rebase replays the commits without a merge commit.
- **Merge queue** — Tests each queued pull request against the base branch plus those ahead of it before merging.
== example
```bash
$ gh pr create --title "Round totals to cents" --body "Fixes rounding. Tested with unit tests. Revert to roll back."
$ gh pr status
$ gh pr review 214 --request-changes --body "Please add a test for negative totals"
$ gh pr merge 214 --squash --delete-branch
```

Squash gives one commit per change on main.
== fail
**1. Old approval covers new code.**

Dismiss stale approvals on push.

**2. Nobody is assigned.**

Use CODEOWNERS.

**3. Merge conflict.**

Update your branch from main and resolve locally.
== real
Draft pull requests are useful for early design feedback before asking for approval.
== quiz
? What does squash merge produce?
+ One commit on the target branch
- A merge commit with all history
- No commit
- A tag
= The branch's commits are combined.
? Who is asked to review with CODEOWNERS?
+ Owners of the changed paths
- Everyone
- Only bots
- The author
= Path based.

@@ 3 GitHub Actions workflow syntax
== why
A workflow is YAML: events that trigger it, jobs that run on runners, and steps that are shell commands or actions. Jobs run in parallel unless `needs` orders them.

```mermaid
flowchart LR
  on["on: push, pull_request"] --> lint & test
  lint --> build
  test --> build["build (needs: lint, test)"]
```
== concepts
- **Events and filters** — `on` names the events, and filters such as `branches` and `paths` narrow when they apply.
- **Expressions and contexts** — `${{ }}` reads data from contexts such as `github`, `matrix`, `steps` and `needs`.
- **Job outputs** — A job declares `outputs` so that jobs listing it in `needs` can read them; step outputs alone do not cross jobs.
- **uses and run** — `uses` calls a packaged action at a given ref, while `run` executes shell commands on the runner.
== example
```bash
$ cat .github/workflows/ci.yml
name: ci
on:
  pull_request:
  push: {branches: [main]}
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make lint
  build:
    needs: lint
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: echo "version=$(git rev-parse --short HEAD)" >> "$GITHUB_OUTPUT"
        id: v
      - run: echo "Building ${{ steps.v.outputs.version }}"
$ gh workflow list
$ gh run watch
```
== fail
**1. `Invalid workflow file`.**

Indentation or an unknown key; the Actions tab gives the line.

**2. A variable set in one step is empty in the next.**

`export` does not persist. Write to `$GITHUB_ENV` or `$GITHUB_OUTPUT`.

**3. Command injection through a PR title.**

Do not put `${{ github.event... }}` inside `run`; pass it through `env`.
== real
Set top-level `permissions` to the minimum and `concurrency` to cancel superseded runs.
== quiz
? How do you pass a value to later steps?
+ Write to GITHUB_OUTPUT or GITHUB_ENV
- export in the shell
- echo only
- A local file in another job
= Each run step is a new shell.
? Jobs without needs run?
+ In parallel
- In file order
- Alphabetically
- Never
= Order must be declared.

@@ 4 Runners, secrets, and environments
== why
Runners execute jobs: GitHub-hosted ones are fresh machines; self-hosted ones are yours to patch and secure. Environments group secrets and protection rules such as required reviewers.

```mermaid
flowchart LR
  job["job: environment production"] --> gate{"reviewer approves"} --> sec["environment secrets released"] --> run["runner executes"]
```
== concepts
- **Runner labels** — `runs-on` selects a runner by label; a self-hosted job needs a runner that has every label listed.
- **Secret scopes** — Secrets can be defined for an organisation, repository or environment, and the environment value wins when names collide.
- **Variables** — The `vars` context holds non-secret settings, which are not masked and so are unsuitable for credentials.
- **Deployment protection rules** — An environment can require reviewers, add a wait timer or limit which branches and tags may deploy, subject to plan availability.
== example
```bash
$ gh secret set DEPLOY_TOKEN --env production < token.txt
$ cat deploy.yml
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - run: ./deploy.sh
        env:
          DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}
```
== fail
**1. A secret is empty.**

It belongs to an environment the job does not name, or the run is from a fork.

**2. A job waits "for a runner".**

No self-hosted runner with all the labels is online.

**3. Leftovers from earlier builds on a self-hosted runner.**

Use ephemeral runners, and never attach them to public repositories that accept forks.
== real
Production deploys require a second person through environment reviewers.
== quiz
? What can an environment require before a job runs?
+ Reviewer approval
- A bigger repository
- A tag only
- Nothing
= Protection rules gate it.
? Main risk of self-hosted runners on public repos?
+ Fork code can run on your machine
- They are slow
- No logs
- Secrets become public automatically
= Anyone can propose a workflow change.

@@ 5 Reusable workflows and composites
== why
Repeated YAML drifts. A reusable workflow shares whole jobs; a composite action shares steps inside a job.

```mermaid
flowchart LR
  caller["repo A workflow"] -- "uses: org/ci/.github/workflows/test.yml@v1" --> shared["reusable workflow"]
  job["a job"] -- "uses: ./.github/actions/setup" --> comp["composite steps"]
```
== concepts
- **Inputs and secrets** — `workflow_call` declares typed inputs and named secrets, which callers supply with `with` and `secrets`.
- **Reusable workflow outputs** — The called workflow maps job outputs to workflow outputs, which the caller reads through `needs`.
- **Composite action metadata** — An `action.yml` with `runs.using: composite` lists steps that execute in the caller's job and workspace.
- **Pinning a ref** — A full commit SHA is the immutable way to reference shared code; tags and branches can be moved.
== example
```bash
$ cat .github/workflows/test.yml
on:
  workflow_call:
    inputs: {python: {type: string, default: "3.12"}}
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "${{ inputs.python }}"}
      - run: pytest -q
$ cat caller.yml
jobs:
  call:
    uses: acme/ci/.github/workflows/test.yml@v1
    secrets: inherit
```
== fail
**1. `workflow was not found`.**

Wrong path or ref, or the repository does not share workflows with yours.

**2. Secrets are empty in the called workflow.**

They are not passed automatically.

**3. Composite step fails to parse.**

Each `run` step in a composite action needs `shell:`.
== real
Version shared workflows with tags and publish a changelog.
== quiz
? A reusable workflow is triggered by?
+ workflow_call
- workflow_run only
- push only
- schedule
= It declares it can be called.
? Required on run steps in a composite action?
+ shell
- runs-on
- needs
- on
= The shell is not inherited.

@@ 6 Matrix builds and caching
== why
A matrix tests several combinations; a cache avoids downloading the same dependencies every run.

```mermaid
flowchart LR
  m["node 20, 22"] --> j20 & j22
  c["cache keyed by lock file hash"] -.-> j20 & j22
```
== concepts
- **Matrix context** — Each generated job reads its own values from `matrix`, for example in the runner label or a tool version.
- **Cache immutability** — An existing cache entry is not overwritten, so new content needs a new key.
- **Cache scope** — A run can restore caches from its own branch and the default branch, and a pull request also from its base branch.
- **Cache eviction** — Entries not accessed for more than seven days are removed, and older ones go when the repository exceeds its size limit.
== example
```bash
$ cat ci.yml
strategy:
  matrix: {node: [20, 22]}
steps:
  - uses: actions/checkout@v4
  - uses: actions/cache@v4
    with:
      path: ~/.npm
      key: npm-${{ runner.os }}-${{ hashFiles('package-lock.json') }}
      restore-keys: npm-${{ runner.os }}-
  - uses: actions/setup-node@v4
    with: {node-version: "${{ matrix.node }}"}
  - run: npm ci
```

`restore-keys` allows a partial hit when the lock file changed.
== fail
**1. Cache never hits.**

The key includes something that changes each run.

**2. Broken dependencies persist.**

A bad cache entry; change the key prefix.

**3. One failure cancels the others.**

`fail-fast` is on by default.
== real
Measure restore time: a huge cache can be slower than a fresh install.
== quiz
? What should the cache key contain?
+ A hash of the lock file
- The run ID
- The time
- The commit message
= It changes when dependencies change.
? Default of fail-fast?
+ true
- false
- unset means never cancel
- it does not exist
= Set it to false to see every result.

@@ 7 OIDC to cloud deployments
== why
The job can exchange a GitHub-signed token for short-lived cloud credentials, so no cloud key is stored in the repository.

```mermaid
sequenceDiagram
  participant J as job
  participant G as GitHub OIDC
  participant C as cloud
  J->>G: request token
  G-->>J: claims: repo, ref, environment
  J->>C: exchange
  C-->>J: temporary credentials if trust matches
```
== concepts
- **Issuer** — Tokens for GitHub.com are issued by `https://token.actions.githubusercontent.com`, which the cloud account must be configured to trust.
- **Audience** — The `aud` claim states who the token is for, and the trust condition should check it.
- **Subject claim** — Identifies the workflow's origin; repositories created after 15 July 2026 use a format that also embeds owner and repository IDs, such as `repo:acme@123/shop@456:environment:production`.
- **Credential lifetime** — The cloud returns temporary credentials for one role, so a leaked set stops working on its own.
== example
```bash
$ cat deploy.yml
permissions: {id-token: write, contents: read}
steps:
  - uses: aws-actions/configure-aws-credentials@v4
    with:
      role-to-assume: arn:aws:iam::123456789012:role/deploy
      aws-region: eu-west-1
$ cat trust-condition.json
"StringEquals": {
  "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
  "token.actions.githubusercontent.com:sub": "repo:acme/shop:environment:production"
}
```
== fail
**1. `Credentials could not be loaded`.**

`id-token: write` is missing.

**2. `Not authorized to perform sts:AssumeRoleWithWebIdentity`.**

The subject does not match: with an environment the claim names the environment, not the branch. Newer repositories also include owner and repository IDs in it.

**3. Any branch can deploy.**

The condition uses a wildcard.
== real
One role per repository and environment keeps permissions narrow and auditable.
== quiz
? When a job uses an environment, the subject claim refers to?
+ The environment
- The branch only
- The runner
- The actor's email
= Write the trust condition accordingly.
? Permission needed to request the token?
+ id-token: write
- contents: write
- packages: read
- actions: none
= Without it no token is issued.

@@ 8 Security: Dependabot and code scanning
== why
Dependabot proposes dependency updates and alerts on known vulnerabilities; code scanning (CodeQL or others) finds insecure code; secret scanning blocks committed tokens.

```mermaid
flowchart LR
  deps --> bot["Dependabot PR"] --> ci --> merge
  code --> ql["CodeQL"] --> alerts
  push --> sp["secret push protection"]
```
== concepts
- **Alerts and update pull requests** — Dependabot alerts report known vulnerable dependencies, security updates open fixes for them and version updates keep packages current on a schedule.
- **Dependency graph** — The inventory GitHub builds from manifests and lock files, on which dependency alerts rely.
- **CodeQL** — Treats code as a queryable database and reports paths that match vulnerability patterns.
- **Dependency review** — Shows which dependencies a pull request adds or changes, and can fail the check on vulnerable ones.
== example
```bash
$ cat .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: pip
    directory: /
    schedule: {interval: weekly}
  - package-ecosystem: github-actions
    directory: /
    schedule: {interval: weekly}
$ gh api repos/{owner}/{repo}/dependabot/alerts --jq '.[] | select(.state=="open") | .security_advisory.severity' | sort | uniq -c
```

Availability of some scanning features on private repositories depends on the plan.
== fail
**1. Update PRs fail because they lack secrets.**

Dependabot runs get a separate, limited secret set.

**2. Dozens of PRs pile up.**

Group updates.

**3. Alerts are dismissed without reason.**

Require and review a reason.
== real
Updating actions is as important as updating libraries: they run with your token.
== quiz
? Which ecosystem entry updates actions?
+ github-actions
- pip
- docker-compose only
- shell
= Actions are dependencies too.
? Push protection does what?
+ Blocks pushes containing detected secrets
- Encrypts code
- Reviews style
- Deletes branches
= It stops the leak before history.

@@ 9 Monorepo and release automation
== why
In a repository with several projects, running everything for every change is slow. Path filters run what changed; tags drive releases.

```mermaid
flowchart LR
  change --> f{"which paths?"}
  f -- "api/**" --> api["api pipeline"]
  f -- "web/**" --> web["web pipeline"]
  tag["tag v1.4.0"] --> rel["release job"]
```
== concepts
- **Branch and tag filters** — `tags: ["v*"]` under `push` runs only for matching tags, which separates releases from ordinary commits.
- **concurrency group** — Runs sharing a group do not execute at the same time, which prevents two releases racing each other.
- **Generated release notes** — `--generate-notes` builds notes from merged pull requests and contributors since the previous release.
- **Change detection job** — A first job that computes which projects changed can feed later jobs, keeping one workflow that always reports.
== example
```bash
$ cat api.yml
on:
  pull_request:
    paths: ["api/**", "shared/**"]
$ cat release.yml
on:
  push:
    tags: ["v*"]
permissions: {contents: write}
jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: gh release create "$GITHUB_REF_NAME" --generate-notes
        env: {GH_TOKEN: "${{ github.token }}"}
$ git tag v1.4.0 && git push origin v1.4.0
```
== fail
**1. A shared change does not test its users.**

The filter omits shared paths.

**2. A required check is skipped and blocks merge.**

Use a job that always runs and reports the combined result.

**3. A tag pushed with the default token triggers nothing.**

Events created with `GITHUB_TOKEN` do not start new workflows, with few exceptions.
== real
Release notes generated from merged pull requests stay accurate without extra work.
== quiz
? What limits a workflow to changed folders?
+ paths filter
- needs
- matrix
- environment
= It checks the changed files.
? A push made with GITHUB_TOKEN generally?
+ Does not trigger further workflows
- Triggers all twice
- Fails
- Needs no permission
= This prevents loops.

@@ 10 Enterprise org policies and audit
== why
Across many repositories, the organisation controls which actions may run, default token permissions and who can change protections, and keeps an audit log.

```mermaid
flowchart LR
  org["organisation policy"] --> allow["allowed actions"]
  org --> perm["default token: read"]
  org --> rules["rulesets"]
  org --> log["audit log"]
```
== concepts
- **Allowed actions policy** — An organisation can permit all actions, only local ones or a selected list.
- **GITHUB_TOKEN** — A token created for each job, scoped by `permissions` and no longer usable after the job ends.
- **Audit log** — Records who changed settings, permissions and protections, and when; stream or export it for retention.
- **Policy inheritance** — Enterprise and organisation settings limit what repositories may choose, so a repository cannot grant itself more than is allowed above.
== example
```bash
$ gh api orgs/{org}/actions/permissions --jq '{repos: .enabled_repositories, actions: .allowed_actions}'
{"actions":"selected","repos":"all"}
$ gh api "orgs/{org}/audit-log?phrase=action:protected_branch&per_page=2" --jq '.[] | [.actor, .action] | @tsv'
```

These need organisation admin rights; the audit log API is limited to certain plans.
== fail
**1. A workflow is blocked: action not allowed.**

It is not on the allow list; review and add it.

**2. Jobs fail with `Resource not accessible by integration`.**

The default read-only token lacks a permission; grant it in that workflow only.

**3. Nobody noticed a protection being disabled.**

Alert on audit events.
== real
A central team owns shared workflows and rulesets; product teams own their pipelines within them.
== quiz
? Error when the token lacks a permission?
+ Resource not accessible by integration
- Disk quota exceeded
- Merge conflict
- Runner offline
= Add the specific permission.
? Safest default token permission?
+ Read
- Write all
- Admin
- None can be set
= Elevate only where needed.
