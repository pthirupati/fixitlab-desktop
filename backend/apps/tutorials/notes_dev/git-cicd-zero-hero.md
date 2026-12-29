@@ 1 Git objects, branches, and remotes
== why
Git stores snapshots, not differences. A blob is file content, a tree is a directory, a commit points to one tree and its parent commits. A branch is only a movable name for a commit, which is why creating one is instant and deleting one loses nothing until the commits become unreachable and are later pruned.

```mermaid
flowchart LR
  head["HEAD"] --> br["branch main"] --> c2["commit B"] --> c1["commit A"]
  c2 --> t["tree"] --> b["blob: app.py"]
  rb["origin/main (last fetched)"] --> c1
```
== concepts
- **Index** — The staging area holds what the next commit will contain, separate from both the last commit and your working files.
- **Content addressing** — Each object is named by a hash of its type and content, so identical files are stored once and any change produces a new name.
- **Remote-tracking branch** — A local bookmark such as `origin/main` that records where the remote branch was when you last talked to it.
- **reflog** — A local record of where HEAD and branches have pointed, which makes recently abandoned commits findable for a limited time.
== example
```bash
$ git cat-file -p HEAD
tree 9c2d...
parent 4a1f...
author Dana <dana@example.com> 1760000000 +0000
committer Dana <dana@example.com> 1760000000 +0000

Fix checkout total
$ git branch -vv
* main 7e3b1a2 [origin/main: ahead 1] Fix checkout total
$ git fetch origin && git log --oneline HEAD..origin/main
```

`fetch` updates `origin/main` without touching your work; the last command lists what arrived.
== fail
**1. `! [rejected] main -> main (fetch first)`.**

The remote has commits you lack. Fetch, then rebase or merge, then push. Do not force.

**2. `You are in 'detached HEAD' state`.**

A commit, not a branch, is checked out. New commits need a name: `git switch -c keep-this`.

**3. A branch was deleted with work on it.**

Find the commit in `git reflog` and recreate the branch: `git branch rescue <hash>`.
== real
Knowing that `origin/main` is only your last fetched copy explains most "but I pulled" confusion in a team.
== quiz
? What is a branch in Git?
+ A movable pointer to a commit
- A copy of all files
- A list of diffs
- A remote server
= That is why branching is cheap.
? Which command updates remote-tracking branches without changing your files?
+ git fetch
- git pull
- git merge
- git reset --hard
= pull is fetch plus merge or rebase.

@@ 2 Merge vs rebase workflows
== why
Both combine work. Merge keeps both histories and adds a commit with two parents. Rebase replays your commits on top of another base, giving a straight line but new commit IDs. The rule that prevents trouble: do not rebase commits other people have already built on.

```mermaid
flowchart LR
  subgraph merge
    a1["A"] --> b1["B (main)"] --> m["M"]
    a1 --> f1["F (feature)"] --> m
  end
  subgraph rebase
    a2["A"] --> b2["B (main)"] --> f2["F' (new ID)"]
  end
```
== concepts
- **Fast-forward** — If the target branch has not diverged, Git can simply move its pointer forward and create no merge commit.
- **Merge base** — The common ancestor that Git compares both sides against to decide which changes conflict.
- **Interactive rebase** — `git rebase -i` lets you reorder, combine, reword or drop your own commits before others see them.
- **Conflict sides** — During a rebase, "ours" is the branch being rebased onto and "theirs" is your commit being replayed, the reverse of what many people expect.
== example
```bash
$ git switch feature
$ git rebase main
Auto-merging app.py
CONFLICT (content): Merge conflict in app.py
error: could not apply 1c9e0d2... Add discount
$ git status --short
UU app.py
$ git add app.py && git rebase --continue
Successfully rebased and updated refs/heads/feature.
$ git push --force-with-lease
```

`git rebase --abort` returns to where you started. `--force-with-lease` refuses to overwrite if the remote moved since you last fetched it.
== fail
**1. Colleagues see duplicated commits.**

A shared branch was rebased. Coordinate, and have them `git pull --rebase`.

**2. The same conflict returns at every commit.**

Each replayed commit touches the same lines. Squash first, or enable `git config rerere.enabled true`.

**3. A force push erased someone's commit.**

Plain `--force` was used. Restore from that person's clone or the host's reflog, and use `--force-with-lease`.
== real
A common team rule: rebase your own branch before review, merge (or squash) into main through the pull request, and protect main against force pushes.
== quiz
? Why does rebase change commit IDs?
+ The parent of each commit changes
- Git renames the author
- Files are compressed again
- IDs are random
= The ID is a hash of content including the parent.
? Safest way to push a rebased branch?
+ git push --force-with-lease
- git push --force
- git push --mirror
- git push --delete
= It fails if someone else pushed meanwhile.

@@ 3 Pull requests and code review
== why
A pull request proposes a change and collects the checks and approvals before it reaches the shared branch. Review catches design and correctness problems that tests do not, and spreads knowledge of the code.

```mermaid
flowchart LR
  br["feature branch"] --> pr["pull request"] --> ci["automated checks"] --> rv["review"] --> prot{"branch protection satisfied?"} --> main["merge to main"]
```
== concepts
- **Base and head** — The base is the branch that will receive the change and the head is the branch proposing it; the diff shows what the head adds.
- **Required reviews** — Branch rules can demand a number of approvals, including from code owners, before the merge button works.
- **Status checks** — Results reported against a commit by CI, which protection rules can make mandatory.
- **Draft pull request** — Signals work in progress: it can be discussed and tested but not merged until marked ready.
== example
```bash
$ git switch -c fix/total-rounding
$ git commit -am "Round order total to cents"
$ git push -u origin fix/total-rounding
$ gh pr create --fill
https://github.com/acme/shop/pull/214
$ gh pr checks 214
test    pass    1m12s
lint    fail    20s
$ gh pr diff 214 | head
```

A description that helps a reviewer says what was wrong, what changed, how it was tested and how to roll back.
== fail
**1. A 3000-line pull request is approved in two minutes.**

It is too large to review. Split it into changes that each stand alone.

**2. Main breaks although the PR was green.**

Main moved after the checks ran. Require the branch to be up to date, or use a merge queue.

**3. Review comments are addressed but the old approval still counts.**

Turn on dismissal of stale approvals for new commits.
== real
Teams agree response times for review, name owners for sensitive paths (CODEOWNERS), and never let authors approve their own change.
== quiz
? Why can a green PR still break main?
+ Main changed after the checks ran
- Tests always pass on branches
- Reviews change the code
- Git corrupts merges
= Checks tested a combination that no longer matches.
? What does CODEOWNERS do?
+ Requests review from the named owners of changed paths
- Encrypts files
- Blocks all commits
- Lists licence holders
= It routes review to people who know the area.

@@ 4 GitHub Actions / GitLab CI basics
== why
Continuous integration runs the same build and tests on every change, on a clean machine, so "works on my laptop" stops being the standard. Both systems read a YAML file in the repository.

```mermaid
flowchart LR
  push["push / PR"] --> wf["workflow file"] --> r["runner picks up job"] --> s["checkout, set up, test"] --> st["status on the commit"]
```
== concepts
- **Trigger** — The event that starts a run, such as a push, a pull or merge request, a schedule or a manual request.
- **Job and step** — A job runs on one runner and contains ordered steps or script lines that share its filesystem.
- **Exit code** — A command returning non-zero fails the step, and by default that fails the job.
- **Runner** — The machine that executes a job, either hosted by the service or operated by you.
== example
```bash
$ cat .github/workflows/test.yml
name: test
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.12"}
      - run: pip install -r requirements.txt
      - run: pytest -q
$ cat .gitlab-ci.yml
test:
  image: python:3.12
  script:
    - pip install -r requirements.txt
    - pytest -q
$ gh run list --limit 1
```

Each job starts from a fresh environment, so anything a later job needs must be passed as an artifact or cache.
== fail
**1. `No such file or directory` for a file that is in the repository.**

The checkout step is missing in that job (GitHub Actions does not check out by default).

**2. A workflow never runs.**

The file is not under `.github/workflows/`, the YAML is invalid, or the trigger filters exclude the branch.

**3. A job hangs until it times out.**

A command is waiting for input. Use non-interactive flags and set `timeout-minutes`.
== real
The first useful pipeline is small: build and unit tests on every pull request, required before merge, finished in a few minutes.
== quiz
? Why does CI use a clean runner?
+ So hidden local state cannot make a build pass
- It is faster than a laptop
- YAML requires it
- To avoid using Git
= Everything the build needs must be declared.
? In GitHub Actions, what fetches your code into a job?
+ actions/checkout
- runs-on
- on: push
- setup-python
= Without it the workspace is empty.

@@ 5 Build matrices and caching
== why
A matrix runs the same job across versions or systems without copying it. A cache keeps downloaded dependencies between runs; it is an optimisation that must be safe to lose.

```mermaid
flowchart TB
  m["matrix: python 3.11, 3.12 x ubuntu, windows"] --> j1["job"] & j2["job"] & j3["job"] & j4["job"]
  key["cache key = OS + hash of lock file"] -.-> j1
```
== concepts
- **include and exclude** — These matrix keys add special combinations or remove ones that make no sense.
- **max-parallel** — Limits how many matrix jobs run at once, useful when they share a scarce service.
- **Cache key and restore keys** — The exact key is tried first; fallback prefixes can restore an older cache that the job then updates under the new key.
- **Cache versus artifact** — A cache speeds up future runs and may be missing; an artifact is an output a later job or a person relies on.
== example
```bash
$ cat matrix.yml
jobs:
  test:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
        python: ["3.11", "3.12"]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python }}
          cache: pip
      - run: pip install -r requirements.txt && pytest -q
```

This creates four jobs. `fail-fast: false` lets all finish, so you learn whether a failure is specific to one combination.
== fail
**1. Dependencies are stale after updating the lock file.**

The cache key does not include the lock file. Key on its hash.

**2. A build passes only when the cache is present.**

It depends on leftover files. Run once without cache to prove it builds from nothing.

**3. CI minutes explode.**

Matrix dimensions multiply. Test the full matrix on main and a small one on pull requests.
== real
Teams test the versions their users actually run and drop the rest when support ends.
== quiz
? 2 operating systems and 3 versions make how many jobs?
+ 6
- 5
- 3
- 2
= A matrix is the product of its dimensions.
? What should a cache key include?
+ A hash of the dependency lock file
- The current time
- The author's name
- The run number
= The cache changes exactly when dependencies change.

@@ 6 Artifact promotion and environments
== why
Build once, deploy the same bytes everywhere. If production is rebuilt from source, it is not what was tested: a dependency may have changed in between.

```mermaid
flowchart LR
  b["build once"] --> reg["registry: image@sha256"] --> dev["dev"] --> stg["staging"] --> appr{"approval"} --> prod["production"]
```

Only configuration differs between environments.
== concepts
- **Tag and digest** — A tag is a readable name that can be reassigned; a digest is derived from the manifest and always means the same image.
- **Promotion** — The same artifact gains permission to run in the next environment after passing that stage's checks.
- **Runtime configuration** — Addresses, limits and secrets are supplied by the environment through variables or mounted files, not baked in.
- **Environment parity** — The closer staging is to production in topology and data shape, the more its results mean.
== example
```bash
$ docker build -t registry.example.com/shop:1.4.0 .
$ docker push registry.example.com/shop:1.4.0
1.4.0: digest: sha256:8f1c... size: 1786
$ docker buildx imagetools inspect registry.example.com/shop:1.4.0 | grep Digest
Digest:    sha256:8f1c...
$ kubectl set image deployment/shop shop=registry.example.com/shop@sha256:8f1c... -n staging
deployment.apps/shop image updated
```

Deploying by digest pins the exact image; a tag can be moved.
== fail
**1. Staging works, production fails with the same version number.**

The tag was rebuilt or re-pushed. Deploy by digest and make tags immutable.

**2. A secret for staging reaches production.**

Configuration was baked into the image. Inject it at deploy time.

**3. Nobody can say what is running.**

Record the digest and commit for each deployment, for example as image labels and deployment annotations.
== real
Release records list artifact digest, commit, approver and time, which is what an auditor and an on-call engineer both ask for.
== quiz
? Why build once and promote?
+ What was tested is exactly what is released
- It avoids using a registry
- It removes the need for configuration
- It makes tags mutable
= Rebuilding can produce different bytes.
? What identifies an image immutably?
+ Its digest
- The latest tag
- Its name
- Its size
= A digest is a hash of the content.

@@ 7 Deployment strategies (blue/green, canary)
== why
Every release carries risk; the strategy decides how many users meet a bad one and how fast you can undo it.

```mermaid
flowchart TB
  r["rolling: replace a few at a time"]
  bg["blue/green: full second copy, switch traffic"]
  cn["canary: small share to new, grow if healthy"]
```

Database changes need care in all three, because old and new code run against the same data: add first, migrate, remove later.
== concepts
- **maxSurge and maxUnavailable** — These Deployment settings control how many extra pods may be created and how many may be missing during a rolling update.
- **Traffic switch** — Blue/green changes where requests go, through a Service selector or load balancer, after the new copy is verified.
- **Canary analysis** — Compare the new version with the old one over the same period, so that general traffic changes do not mislead you.
- **Expand and contract** — Add the new schema element, move code and data over, then remove the old one in a later release.
== example
| Strategy | Rollback | Extra capacity | Best for |
|---|---|---|---|
| Rolling | roll forward or back gradually | little | ordinary stateless services |
| Blue/green | switch back | double | fast, clean rollback |
| Canary | shift weight to zero | small | risky changes with good metrics |

```bash
$ kubectl rollout status deployment/shop
deployment "shop" successfully rolled out
$ kubectl rollout undo deployment/shop
deployment.apps/shop rolled back
```
== fail
**1. Errors appear only during the rollout.**

Old and new versions disagree about a schema or message. Make changes backward compatible across one release.

**2. The canary looked fine, the full release failed.**

The sample was too small or too short, or did not include the heavy traffic. Define the metric and duration beforehand.

**3. Requests fail while pods are replaced.**

No readiness probe or no graceful shutdown. Add both.
== real
Automated analysis compares canary and baseline error rate and latency and rolls back without waiting for a person.
== quiz
? Which strategy needs about twice the capacity?
+ Blue/green
- Rolling
- Canary
- Recreate
= Both full environments exist at the switch.
? What protects a release that changes the database?
+ Backward-compatible schema changes
- A bigger runner
- A new branch name
- Disabling logs
= Old code must still work while new code rolls out.

@@ 8 Secrets in CI and OIDC to cloud
== why
Long-lived cloud keys stored in CI get copied, leaked in logs and forgotten. With OpenID Connect the pipeline proves its identity (repository, branch, environment) and receives credentials that expire in minutes.

```mermaid
sequenceDiagram
  participant J as CI job
  participant I as CI identity provider
  participant C as cloud token service
  J->>I: request signed token
  I-->>J: JWT with repo and ref claims
  J->>C: exchange token for role
  C->>C: check trust conditions
  C-->>J: temporary credentials
```
== concepts
- **id-token permission** — `id-token: write` lets a GitHub Actions job request an OIDC token; it grants no write access to repository content.
- **Trust policy** — The cloud side's rule stating which token issuer, audience and subject may assume a role.
- **Least privilege** — The assumed role gets only the actions the deployment needs, separately per environment.
- **Masking** — The CI system hides registered secret values in logs, which is a safety net and not permission to print them.
== example
```bash
$ cat deploy.yml
permissions:
  id-token: write
  contents: read
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/shop-deploy
          aws-region: eu-west-1
      - run: aws sts get-caller-identity
```

The last step prints the assumed role's ARN. The role's trust policy must restrict the token's `sub` claim to your repository and environment or branch.
== fail
**1. `Not authorized to perform sts:AssumeRoleWithWebIdentity`.**

The trust condition does not match the token's subject, or `id-token: write` is missing.

**2. A secret is visible in the log.**

Masking only covers the exact stored value; encoded or split forms slip through. Do not print secrets, and rotate any that leaked.

**3. A pull request from a fork can read secrets.**

A privileged trigger ran untrusted code. Never check out and execute fork code in a job that has secrets.
== real
Security teams remove stored cloud keys repository by repository and alert if a long-lived key is used from CI again.
== quiz
? Main benefit of OIDC over stored keys?
+ Short-lived credentials with no stored secret
- Faster builds
- No need for permissions
- Works without a network
= There is nothing long-lived to steal.
? Which claim restriction matters in the trust policy?
+ The subject identifying repository and branch or environment
- The runner's CPU count
- The job's duration
- The commit message
= Without it other repositories could assume the role.

@@ 9 Quality gates: lint, test, SAST
== why
A gate is a check that must pass before a change moves on. Lint catches style and simple bugs, tests check behaviour, static analysis (SAST) looks for insecure patterns. Order them fast to slow.

```mermaid
flowchart LR
  l["lint (seconds)"] --> u["unit tests"] --> s["SAST and dependency scan"] --> i["integration tests"] --> ok["mergeable"]
```
== concepts
- **Linter** — Checks source for likely mistakes and style violations without running the program.
- **Coverage threshold** — `--cov-fail-under` fails the run when the measured percentage drops below the number given.
- **Flaky test** — A test whose result changes without a code change, often from timing, ordering or shared state.
- **Required check** — A gate only protects the branch when the Git host is configured to block merging until it passes.
== example
```bash
$ ruff check .
app/db.py:14:5: F841 Local variable `conn` is assigned to but never used
Found 1 error.
$ pytest -q --cov=app --cov-fail-under=80
12 passed in 1.90s
$ semgrep scan --config auto --error
```

Each returns a non-zero exit code on findings, which is what fails the job. `semgrep --config auto` downloads rules and sends usage metrics; pin a ruleset where that matters.
== fail
**1. Everyone adds ignore comments.**

The rules are noisy. Tune them, and require a reason for each suppression.

**2. Tests pass or fail at random.**

Flaky tests teach people to rerun until green. Quarantine and fix them.

**3. Coverage is 90% and bugs still ship.**

Coverage shows lines run, not results checked. Look for assertions.
== real
Teams start a gate as a warning on new code only, then make it blocking once the noise is low.
== quiz
? Why run lint before integration tests?
+ Cheap checks fail fast
- Lint needs the integration results
- Tests are optional
- It changes the outcome
= Order by cost so feedback is quick.
? What does coverage not tell you?
+ Whether the results were verified
- Which lines ran
- Which files were loaded
- The percentage of lines executed
= A test without assertions still counts as coverage.

@@ 10 Release engineering at scale
== why
With many services and teams, a release must be identifiable, repeatable and reversible. Versioning, tags, changelogs and feature flags separate shipping code from turning behaviour on.

```mermaid
flowchart LR
  c["commits on main"] --> tag["annotated tag v2.3.0"] --> art["signed artifact + notes"] --> dep["progressive deploy"] --> flag["feature flag on for 1%, then all"]
```
== concepts
- **Annotated tag** — A tag object with its own tagger, date and message, which `git describe` uses by default.
- **git describe output** — `v2.2.1-14-g7e3b1a2` means 14 commits after tag v2.2.1, at the commit whose abbreviated hash is `7e3b1a2`.
- **Changelog** — A human-readable summary of what changed for users, which is more useful than a raw commit list.
- **Release versus deployment** — Deployment puts code on servers; release makes the behaviour available to users.
== example
```bash
$ git describe --tags
v2.2.1-14-g7e3b1a2
$ git log v2.2.1..HEAD --pretty='- %s' | head -3
- Round order total to cents
- Add payment retry
$ git tag -a v2.3.0 -m "Release 2.3.0"
$ git push origin v2.3.0
 * [new tag]         v2.3.0 -> v2.3.0
```

Semantic versioning: MAJOR for breaking changes, MINOR for added features, PATCH for fixes.
== fail
**1. The same version has two different builds.**

A tag was moved. Protect release tags.

**2. A rollback is impossible.**

The release included a destructive migration. Separate schema removal into a later release.

**3. Old feature flags cause strange behaviour.**

Give every flag an owner and a removal date.
== real
Frequent small releases are easier to debug than quarterly ones, because each contains few changes.
== quiz
? A breaking API change bumps which number?
+ MAJOR
- MINOR
- PATCH
- None
= Semantic versioning signals incompatibility with MAJOR.
? What do feature flags separate?
+ Deploying code from enabling behaviour
- Testing from building
- Git from CI
- Logs from metrics
= Code can ship dark and be switched on later.
