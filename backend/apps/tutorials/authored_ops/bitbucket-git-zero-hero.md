@@ bitbucket-git-zero-hero-m01-repositories-and-branching
summary: Create a Bitbucket repository, connect to it over SSH or HTTPS, and protect main with a branching model and branch restrictions.
minutes: 30
== overview
A Bitbucket Cloud repository is a Git repository with a hosting layer around it. Git stores commits and moves them between machines. Bitbucket adds the parts Git does not have: who may read or write, which branches can be changed directly, how changes are reviewed and what runs after a push.

Repositories live inside a **project**, and projects live inside a **workspace**. The workspace is the billing and membership boundary. A project groups repositories that share an owner team and settings such as default permissions.

Branching is how several people change the same codebase without overwriting each other. A branch is only a movable name pointing at a commit, so creating one costs nothing. The cost appears when a branch lives for weeks and drifts away from `main`. Prefer short branches that merge within a few days.

A separate repository is the wrong answer for two things that must always change together; splitting them forces two pull requests and a release order for every change.
== how
When you push, Git sends the missing objects and then asks the server to move a ref such as `refs/heads/feature/PAY-142-rounding`. Bitbucket checks your permission on the repository, then the **branch restrictions** that match the branch name. Only if both pass does the ref move. After that it raises events that start pipelines and webhooks.

The **branching model** is a setting that names your development branch, an optional production branch and prefixes for branch types. Bitbucket uses it to suggest names when you create a branch from a Jira work item and to pick the default destination of pull requests. It does not reject names on its own; restrictions do the enforcing.

Authentication has two common paths. SSH uses a key registered to your account or an access key on one repository. HTTPS uses an API token with scopes; the older app passwords have been retired, so scripts that still use one fail to authenticate.

| Restriction kind (API) | Effect |
|---|---|
| `push` | Only listed users or groups may push |
| `force` | Blocks history rewrite |
| `delete` | Blocks branch deletion |
| `restrict_merges` | Only listed users or groups may merge |
| `require_approvals_to_merge` | Merge check for a number of approvals |

> [!GOTCHA] A restriction pattern is matched against the branch name. A rule on `release/*` does not cover a branch named `release-2.4`, and nothing warns you that the branch is unprotected.
== diagram flow | What happens on a push
Local commit :: exists only on your machine
Authentication :: SSH key or API token identifies you
Permission and restriction check :: repository access, then rules for the branch name
Ref update :: the branch on Bitbucket moves to your commit
Events :: pipelines and webhooks start
== walkthrough
The examples check that SSH works, publish a feature branch and protect `main` through the REST API with an account email and API token.
== example Confirm your SSH key, then push a branch
```bash
$ ssh -T git@bitbucket.org
authenticated via ssh key.

You can use git to connect to Bitbucket. Shell access is disabled.

$ git switch -c feature/PAY-142-rounding
Switched to a new branch 'feature/PAY-142-rounding'

$ git push -u origin feature/PAY-142-rounding
...
remote: Create pull request for feature/PAY-142-rounding:
remote:   https://bitbucket.org/acme/billing-api/pull-requests/new?source=feature/PAY-142-rounding&t=1
To bitbucket.org:acme/billing-api.git
 * [new branch]      feature/PAY-142-rounding -> feature/PAY-142-rounding
branch 'feature/PAY-142-rounding' set up to track 'origin/feature/PAY-142-rounding'.
```
== example Block direct pushes to main
An empty `users` and `groups` list means nobody may push to the branch; changes arrive through pull requests.
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" -H 'Content-Type: application/json' \
    -X POST https://api.bitbucket.org/2.0/repositories/acme/billing-api/branch-restrictions \
    -d '{"kind":"push","pattern":"main","users":[],"groups":[]}'
{"type": "branchrestriction", "kind": "push", "branch_match_kind": "glob", "pattern": "main", "users": [], "groups": [], "id": 4410, ...}
```
== fail Push to main is rejected with "pre-receive hook declined"
cause: A `push` restriction matches `main` and your account is not on its allow list. Git reports it as `! [remote rejected] main -> main (pre-receive hook declined)`.
fix: Keep the restriction. Move the commits to a branch with `git switch -c fix/name`, push that branch and open a pull request.
check: git log --oneline origin/main..main
```output
9c1e7ab Round invoice totals to two decimals
```
== fail HTTPS clone or fetch fails with "Authentication failed"
cause: The remote still uses a stored app password, or the API token lacks the `read:repository:bitbucket` scope.
fix: Create an API token with repository read and write scopes, clear the old entry from your credential helper, and use `x-bitbucket-api-token-auth` or your Bitbucket username with the token as the password.
check: git remote -v
```output
origin  https://bitbucket.org/acme/billing-api.git (fetch)
origin  https://bitbucket.org/acme/billing-api.git (push)
```
== fail SSH says "Permission denied (publickey)"
cause: The client offered a key that Bitbucket does not know, often because a non-default key file is not loaded or listed in `~/.ssh/config`.
fix: Add the public key in your account settings and point the `bitbucket.org` host entry at the matching private key with `IdentityFile`.
check: ssh -G bitbucket.org | grep -i identityfile
```output
identityfile ~/.ssh/id_rsa
identityfile ~/.ssh/id_ed25519
...
```
== practice
Create a test repository, clone it over SSH and push one commit to `main`. Add `push`, `force` and `delete` restrictions for `main`. Verify success three ways: a direct push is rejected, `git push --force` is rejected, and the same commit pushed on a `feature/` branch is accepted and prints a pull request URL.
== real
Teams usually set restrictions at project level so a new repository is protected on the day it is created. CI jobs that only need to read one repository use an access key or a repository access token, not a person's token, so that someone leaving the company does not break the build. Long-lived `release/` branches are kept only where several versions are supported at once; each one is another place a security fix has to be applied.
== takeaways
- Workspace, project and repository are three separate levels of membership and settings.
- The branching model suggests names; branch restrictions are what actually reject a push.
- HTTPS automation needs a scoped API token or access token, since app passwords no longer work.
- A restriction only protects names its pattern matches, so test each pattern with a throwaway branch.

> [!TIP] Before adding a `push` restriction on a busy repository, run `git log origin/main --first-parent --no-merges --since=2.weeks` to see who still commits straight to `main` and warn them.
== quiz
? A push to `main` fails with a declined hook, but pushing a feature branch with the same commit works. What does this tell you?
+ A branch restriction on main excludes your account
- Your SSH key has expired on the Bitbucket side
- The repository has reached its storage limit
- Your local branch is behind the remote branch
= Authentication and repository write access clearly work, so only a rule tied to the branch name remains.
? A team sets the branching model prefix to `feature/`. A developer pushes `my-experiment`. What happens?
+ The push succeeds unless a restriction blocks that name
- The push is rejected because the prefix is missing
- Bitbucket renames the branch to add the prefix
- The branch is created but hidden from pull requests
= The branching model drives suggestions and default destinations; it does not enforce naming.
? A nightly job cloned with a person's app password and now fails to authenticate. What is the durable fix?
+ Use a repository access token or access key owned by the job
- Ask the same person to create a new app password
- Make the repository public so no login is needed
- Increase the clone timeout in the job definition
= App passwords are retired, and a credential tied to the repository survives people leaving.
? Which change removes the risk of someone rewriting the history of `main`?
+ A force restriction with a pattern matching main
- A delete restriction with a pattern matching main
- A development branch setting pointing at main
- A default reviewer added to the repository
= Rewriting history needs a forced ref update, which the `force` kind blocks.
? A restriction with the pattern `release/*` exists, yet `release-3.1` was deleted. Why?
+ The branch name does not match the pattern
- Delete restrictions apply only to the main branch
- The person deleting it used SSH rather than HTTPS
- Restrictions apply only after a first pull request
= The pattern requires a slash after `release`, so the hyphenated branch was never covered.

@@ bitbucket-git-zero-hero-m02-pull-requests-and-merge-checks
summary: Open pull requests, add default reviewers, require approvals and green builds, and choose a merge strategy that keeps history readable.
minutes: 30
== overview
A pull request is a standing request to merge one branch into another, with a place to discuss the diff before it happens. It exists so that a second person and an automated build look at a change while it is still cheap to fix.

**Merge checks** turn team agreements into conditions Bitbucket evaluates: enough approvals, a successful build, no open tasks. **Default reviewers** are added to pull requests opened in the web interface, so nobody has to remember whom to ask.

Review has limits. A reviewer scanning 2,000 changed lines will approve what they cannot follow, and a required approval then records a review that did not really happen. Keep pull requests small, and let linters and tests catch what machines catch better than people. A repository with one maintainer gains little from a required approval it cannot satisfy.
== how
A pull request stores the source branch, destination branch, title, reviewers and comments. The diff is computed from the two branches, so pushing to the source branch updates the open pull request. A pipeline defined under `pull-requests:` first merges the destination into a temporary copy of the source, then runs, so it tests the combination that would result.

Builds report to a **commit**, through the build status API, with a key and a state of `INPROGRESS`, `SUCCESSFUL`, `FAILED` or `STOPPED`. The pull request shows the statuses of its latest source commit. A new commit therefore starts with no result at all.

Every plan can display merge checks. Only Premium can **prevent** a merge while checks are unresolved; on other plans the author sees a warning and can continue. Resetting approvals when new commits arrive is also a Premium setting.

| Merge strategy | History on the destination | Good when |
|---|---|---|
| Merge commit | All commits plus a merge commit | You want to see branch boundaries |
| Squash | One new commit | Branch commits are work in progress |
| Fast forward | Branch commits, no merge commit | Branch is already on top of the destination |

> [!GOTCHA] Checking "require a successful build" without Premium enforcement does not stop anyone. Test by merging a pull request with a red build in a scratch repository before you rely on it.
== diagram flow | From branch to merged change
Open :: author picks destination, default reviewers are added
Build :: pipeline reports status on the source commit
Review :: comments, tasks and approvals
Merge checks :: approvals, builds and tasks are evaluated
Merge :: chosen strategy writes to the destination
== walkthrough
The examples require two approvals on `main`, open a pull request through the API and read the build status that a merge check would look at.
== example Require two approvals before merging into main
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" -H 'Content-Type: application/json' \
    -X POST https://api.bitbucket.org/2.0/repositories/acme/billing-api/branch-restrictions \
    -d '{"kind":"require_approvals_to_merge","pattern":"main","value":2}'
{"type": "branchrestriction", "kind": "require_approvals_to_merge", "pattern": "main", "value": 2, "id": 4411, ...}
```
== example Open a pull request that deletes its branch after merge
The API does not add default reviewers for you, so the request names them by UUID.
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" -H 'Content-Type: application/json' \
    -X POST https://api.bitbucket.org/2.0/repositories/acme/billing-api/pullrequests \
    -d '{"title":"PAY-142 Round invoice totals","source":{"branch":{"name":"feature/PAY-142-rounding"}},"destination":{"branch":{"name":"main"}},"close_source_branch":true,"reviewers":[{"uuid":"{11111111-0000-4000-8000-000000000001}"},{"uuid":"{22222222-0000-4000-8000-000000000002}"}]}' \
    | jq '{id, state, reviewers: [.reviewers[].display_name]}'
{
  "id": 87,
  "state": "OPEN",
  "reviewers": [
    "Priya Raman",
    "Sam Okafor"
  ]
}
```
== example Read the build result the check will use
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" \
    https://api.bitbucket.org/2.0/repositories/acme/billing-api/pullrequests/87/statuses \
    | jq -r '.values[] | "\(.state)  \(.name)"'
SUCCESSFUL  Pipeline #311 for feature/PAY-142-rounding
FAILED  contract-tests
```
== fail The build check stays unmet although yesterday's build passed
cause: A newer commit is on the source branch and no build has reported success on it, often because no `pull-requests` or branch pipeline matches that branch name.
fix: Add a pipeline that matches the branch or push event, run it for the latest commit and confirm it reports a status.
check: curl -s -u "$BB_EMAIL:$BB_TOKEN" https://api.bitbucket.org/2.0/repositories/acme/billing-api/pullrequests/87/statuses | jq '.values | length'
```output
0
```
== fail Pull request shows a merge conflict
cause: The destination and source changed the same lines after the branch point, so Git cannot combine them.
fix: Merge or rebase the destination into the source locally, resolve the marked files, run the tests and push. Rebasing a shared branch rewrites commits others have, so agree on that first.
check: git merge --no-commit --no-ff origin/main
```output
Auto-merging src/invoice.py
CONFLICT (content): Merge conflict in src/invoice.py
Automatic merge failed; fix conflicts and then commit the result.
```
== fail Fast-forward merge is refused
cause: The destination gained commits after the branch was created, so it cannot simply be moved to the source commit.
fix: Rebase the source on the destination and push with `--force-with-lease`, or pick a merge commit or squash strategy.
check: git rev-list --left-right --count origin/main...HEAD
```output
3	2
```
== practice
In a scratch repository, add a default reviewer, require one approval and one successful build on `main`, and add a pipeline that fails on purpose. Open a pull request. Verify that the unmet checks are listed, then fix the pipeline, get the approval and merge with squash. `git log --oneline origin/main` should show exactly one new commit.
== real
Large teams agree on one or two merge strategies and disable the others, so history looks the same in every repository. Squash is common for application code; merge commits are kept where release branches must be merged repeatedly. The frequent failure is review latency: a pull request waits a day, the author starts the next branch on top of it, and conflicts pile up. Teams measure time to first review and keep changes small enough to read in one sitting.
== takeaways
- A pull request's build result belongs to its latest source commit, not to the pull request as a whole.
- Merge checks warn on every plan but block only with Premium enforcement turned on.
- Choose the merge strategy for the history you want to read during an incident.
- Default reviewers remove the step of remembering whom to ask.

> [!TIP] When you find a required change during review, add it as a task on the comment. An unresolved-task check then keeps it from being forgotten in a long thread.
== quiz
? Approvals are complete and the build was green this morning. After a one-line push the build check is unmet. Why?
+ The new commit has no successful build status yet
- Bitbucket discards all statuses older than an hour
- A one-line push closes and reopens the pull request
- The approval count was reset by the merge strategy
= Statuses attach to commits, so a new head commit needs its own result.
? A team configured two required approvals, yet someone merged with none. What is the most likely reason?
+ The plan shows checks as warnings without blocking
- The merge used squash, which skips all approvals
- Default reviewers were not configured on the branch
- The pull request was opened through the REST API
= Preventing a merge with unresolved checks needs the Premium setting.
? Which strategy gives one commit on `main` per pull request?
+ Squash
- Merge commit
- Fast forward
- Cherry pick
= Squash combines the branch changes into a single new commit.
? Why does a `pull-requests` pipeline sometimes fail when the same branch build passes?
+ It tests the source merged with the current destination
- It runs on a smaller machine with less memory available
- It cannot read any of the repository variables at all
- It always checks out the destination branch only
= A change on the destination can conflict in behaviour with yours even without a textual conflict.
? `git rev-list --left-right --count origin/main...HEAD` prints `3 2`. What does it mean for a fast-forward merge?
+ It is not possible until the branch includes the 3 commits
- It is possible because the branch is 2 commits ahead
- It is possible after deleting the 3 commits on the remote
- It is not possible because there are fewer than 5 commits
= Main has 3 commits the branch lacks, so main cannot just move forward to the branch tip.

@@ bitbucket-git-zero-hero-m03-bitbucket-pipelines
summary: Write a bitbucket-pipelines.yml with branch, pull request and manual pipelines, pass artifacts between steps and debug failing steps.
minutes: 35
== overview
Bitbucket Pipelines is the CI service inside Bitbucket. A file named `bitbucket-pipelines.yml` at the repository root describes what to run, and it is versioned with the code, so a branch can change its own build together with the change that needs it.

It solves the "works on my laptop" problem: every push is built in a clean container from a declared image, with the result attached to the commit where reviewers can see it.

Pipelines is a good fit for building, testing and deploying code that already lives in Bitbucket. It fits poorly for long batch work, since steps have a time limit and you pay in build minutes, and for jobs that need special hardware unless you bring your own runner.
== how
When an event arrives, Bitbucket reads the YAML **from the commit being built** and picks one pipeline. `default` runs for pushes that match nothing more specific; `branches` and `tags` match by glob; `pull-requests` runs for open pull requests by source branch; `custom` runs only when started by hand, by schedule or through the API.

A pipeline is a list of **steps**, optionally grouped in `parallel` or `stages`. Each step gets a new container from its `image` and a fresh clone (shallow, 50 commits by default). The commands in `script` run in order and the first non-zero exit fails the step. Nothing on disk reaches the next step unless you declare it as an **artifact** or restore it from a **cache**.

| Section | Runs when | Typical use |
|---|---|---|
| `default` | A push matches no other branch rule | Tests for any branch |
| `branches` | Branch name matches the glob | Deploy from `main` |
| `pull-requests` | Source branch matches, PR is open | Test the merged result |
| `custom` | Started manually, scheduled or by API | Reindex, rollback |

> [!GOTCHA] A branch with an open pull request can match both a `branches` or `default` pipeline and a `pull-requests` pipeline, so one push runs two builds and spends minutes twice.
== diagram flow | One push through a two-step pipeline
Event :: push, tag, pull request or manual start
Selection :: one pipeline is chosen from the YAML of that commit
Build step :: fresh container runs the script
Artifacts :: listed files are stored after the step
Next step :: new container, artifacts copied back in
== walkthrough
The file below tests on every branch, packages on `main` and offers a manual smoke test. The commands then reproduce a step locally and start the custom pipeline from outside.
== example A pipeline with a shared test step
```yaml
image: node:22

definitions:
  steps:
    - step: &test
        name: Test
        caches:
          - node
        script:
          - npm ci
          - npm test

pipelines:
  default:
    - step: *test
  branches:
    main:
      - step: *test
      - step:
          name: Package
          script:
            - npm ci
            - npm run build
          artifacts:
            - dist/**
      - step:
          name: Check package
          script:
            - ls dist
  custom:
    smoke:
      - step:
          script:
            - curl --fail https://staging.example.com/healthz
```
== example Reproduce a failing step on your machine
Run the same image with a memory limit like a standard step, against a clean clone.
```bash
$ git clone --depth 50 git@bitbucket.org:acme/billing-api.git /tmp/repro && cd /tmp/repro
Cloning into '/tmp/repro'...
...
$ docker run --rm -v "$PWD":/work -w /work --memory=4g node:22 sh -c 'npm ci && npm test'
added 412 packages, and audited 413 packages in 9s
...
npm error Missing script: "test"
```
== example Start the custom pipeline through the API
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" -H 'Content-Type: application/json' \
    -X POST https://api.bitbucket.org/2.0/repositories/acme/billing-api/pipelines/ \
    -d '{"target":{"type":"pipeline_ref_target","ref_type":"branch","ref_name":"main","selector":{"type":"custom","pattern":"smoke"}}}' \
    | jq '{build_number, state: .state.name}'
{
  "build_number": 318,
  "state": "PENDING"
}
```
== fail The next step cannot find the build output
cause: The directory was not listed under `artifacts` in the step that produced it, or the pattern does not match the path relative to the clone directory.
fix: Declare the output in the producing step, for example `dist/**`, and list it with `ls` in the consuming step.
check: ls dist
```output
ls: cannot access 'dist': No such file or directory
```
== fail Pipeline does not start and reports an error in bitbucket-pipelines.yml
cause: The YAML is invalid for the schema, commonly wrong indentation under `step`, or an anchor used before it is defined.
fix: Validate the file with the Pipelines validator in Bitbucket or an editor using the schema, and keep shared steps under `definitions` above `pipelines`.
check: python3 -c 'import yaml; yaml.safe_load(open("bitbucket-pipelines.yml"))'
```output
yaml.composer.ComposerError: found undefined alias 'test'
  in "bitbucket-pipelines.yml", line 9, column 13
```
== fail Step is killed with "Container 'Build' exceeded memory limit."
cause: A standard step has a fixed memory budget shared by the build container and its services, and the tool used more than its share.
fix: Lower the tool's parallelism or heap, or set `size: 2x` on that step only; larger sizes consume minutes faster.
check: grep -n 'size:' bitbucket-pipelines.yml
```output
```
== practice
Add a pipeline to a small repository with a test step and a packaging step that passes a file to a third step. Verify success: the third step prints the file, a deliberately failing test turns the commit status red, and the custom pipeline appears in the run dialog for a branch.
== real
Teams keep the YAML thin and put logic into scripts in the repository, because a script can be run and debugged on a laptop while YAML cannot. Shared steps are declared once with anchors; organisations with many repositories on Premium also export pipelines from one central repository. The usual growth problem is build minutes: every branch runs every step. Restrict expensive steps to pull requests and `main`, and set `max-time` so a hung test does not run for two hours.
== takeaways
- The YAML used is the one in the commit being built.
- Every step starts from an empty container; only artifacts and caches carry files across.
- One push can trigger both a branch pipeline and a pull request pipeline.
- Reproduce failures with the same image and memory limit before editing YAML.

> [!TIP] Put `set -euo pipefail` at the top of any shell script called from a step, so a failure in the middle of a pipe is not reported as success.
== quiz
? A file created in the first step is missing in the second. What explains it?
+ Each step runs in a new container and nothing declared it
- The second step runs before the first step finishes
- Bitbucket deletes files that Git does not track yet
- The default image cannot write to the clone directory
= Only artifacts and caches move data between steps.
? A developer edits the YAML on a feature branch. Which version runs when they push it?
+ The version in the pushed commit
- The version currently on the main branch
- The version on the repository's first commit
- The version saved in repository settings
= Pipelines reads the file from the commit it is building.
? One push creates two pipeline runs. What is the likely configuration?
+ Both a branch or default rule and a pull-requests rule match
- Two steps in the same pipeline share one anchor name
- The clone depth is lower than the number of commits
- A custom pipeline is declared with the branch name
= An open pull request lets the push match two separate sections.
? How do you run a maintenance task only when someone asks for it?
+ Declare it under custom
- Declare it under default
- Declare it under tags
- Declare it under parallel
= Custom pipelines do not start from pushes.
? A step fails with the Build container exceeding memory. Which change addresses it for that step only?
+ Set size 2x on the step or reduce test workers
- Add the node cache to every step in the pipeline
- Increase max-time on the step to 240 minutes
- Move the script lines into an after-script block
= Memory is set by step size and by how much the tool allocates, not by caches or time limits.

@@ bitbucket-git-zero-hero-m04-runners-and-caches
summary: Speed up builds with keyed caches and Docker layer reuse, and run steps on your own self-hosted runners safely.
minutes: 35
== overview
Two things decide how long a step takes: how much it downloads and rebuilds, and what machine it runs on. **Caches** keep dependency directories between runs. **Runners** let you execute steps on machines you operate instead of Atlassian's.

A cache is an optimisation, never a source of truth: the build must still succeed when the cache is empty. A self-hosted runner is useful when a job needs network access to private systems, special hardware, more memory, or when it uses so many minutes that your own machine is cheaper.

Do not reach for a runner to avoid fixing a slow build. You then own patching, disk cleanup, capacity and isolation, and a shared runner that executes pull request code can expose whatever that host can reach.
== how
At the start of a step Pipelines restores each listed cache into its directory. When the step succeeds, a cache that did not already exist is compressed and uploaded. An existing cache is **not** refreshed just because its contents changed; it lives until it expires after one week, is deleted, or its key changes. Only caches under 1 GB compressed are saved.

A custom cache may declare `key: files:` listing lock files. The key is derived from their content, so changing a lock file produces a new cache. Predefined caches such as `node`, `pip`, `maven` and `docker` do not accept file keys.

A runner is a process registered to a workspace or repository. It asks Bitbucket for work and runs it, so the connection is outbound. A step selects runners with `runs-on`; every listed label must be present on the runner, and `self.hosted` must be included.

| Label | Selects |
|---|---|
| `self.hosted` | Any of your own runners (required) |
| `linux` | Linux Docker runner |
| `linux.shell` | Linux shell runner, no container |
| `linux.arm64` | ARM Linux Docker runner |
| `windows`, `macos` | Those operating systems |

> [!GOTCHA] Without the OS-specific label, a step for a Windows, macOS or shell runner is scheduled as a Linux Docker step and never reaches the machine you meant.
== diagram map | What feeds a fast step | Pipeline step
Image :: preinstalled tools, so the script installs less
Dependency cache :: package downloads kept between runs
Docker cache :: image layers for docker build
Artifacts :: build output from earlier steps
Runner :: the CPU, memory, disk and network used
== walkthrough
The YAML defines a cache that follows the lock file and sends one step to a tagged runner. The commands check how large the cached directory is and whether the runner container is alive.
== example A cache keyed on the lock file, and a runner step
```yaml
definitions:
  caches:
    pip-locked:
      key:
        files:
          - requirements.lock
      path: ~/.cache/pip

pipelines:
  default:
    - step:
        name: Unit tests
        image: python:3.13
        caches:
          - pip-locked
        script:
          - pip install -r requirements.lock
          - pytest -q
    - step:
        name: Integration against private database
        runs-on:
          - self.hosted
          - linux
          - db-network
        script:
          - ./scripts/integration.sh
```
== example Measure what you are about to cache
Add this to the end of the script once, or run it in the same image locally.
```bash
$ du -sh ~/.cache/pip
412M	/root/.cache/pip
```
== example Confirm the runner host is healthy
The runner command is generated when you add the runner in Bitbucket; keep it in your configuration management as a secret, since it carries the runner's credentials.
```bash
$ docker ps --format 'table {{.Names}}\t{{.Status}}'
NAMES                                          STATUS
runner-5f0c1c9e-0000-4c1a-9d52-000000000000    Up 3 days
$ df -h /var/lib/docker
Filesystem      Size  Used Avail Use% Mounted on
/dev/sda1       200G  161G   30G  85% /
```
== fail Dependencies download on every run although a cache is listed
cause: The step keeps failing before the cache is saved, the compressed cache is over the 1 GB limit, or the tool writes somewhere other than the cached path.
fix: Make one run succeed, trim what is cached, and point `path` at the directory the tool really uses.
check: pip cache dir
```output
/var/cache/pip
```
== fail A new dependency version is never cached
cause: The cache is not keyed on files, so the old archive is restored and, because a cache with that name exists, the updated directory is not uploaded.
fix: Define a custom cache with `key: files:` on the lock file, or delete the cache from the Caches panel on the Pipelines page.
check: grep -A4 'caches:' bitbucket-pipelines.yml
```output
definitions:
  caches:
    pip: ~/.cache/pip
```
== fail Step on a self-hosted runner fails or waits without starting
cause: No online runner carries all the labels in `runs-on`, or all matching runners are busy.
fix: Compare the labels on the runner page with the step, start the runner container, or add capacity.
check: docker ps -a --filter name=runner --format '{{.Status}}'
```output
Exited (137) 2 hours ago
```
== practice
Take a step that installs dependencies and add a cache keyed on its lock file. Record the step duration on a cold run and on a second run. Then change one dependency. Success means the second run is faster and the run after the change creates a new cache entry visible in the Caches panel.
== real
Teams with private networks run a small pool of runners per trust level: one for pull requests with no access to production, another for deployments restricted to `main`. Runner hosts are rebuilt from an image on a schedule, because workspaces and Docker layers fill the disk and leftover state makes failures hard to reproduce. Exit code 137 in the runner status usually means the host killed it for memory, so capacity planning counts the biggest step size times the number of concurrent steps.
== takeaways
- A cache that already exists is not overwritten; a file-based key is what makes it follow your lock file.
- Caches expire after a week and must never be required for correctness.
- `runs-on` needs `self.hosted` plus every label that identifies the machine.
- Treat a runner as a production host: patched, disposable and separated by trust level.

> [!TIP] When a build behaves strangely after a tool upgrade, delete the cache first and rerun. It costs one slow build and rules out stale files.
== quiz
? A lock file changed, but each run still restores old packages and downloads the new ones again. What fixes it?
+ Key the cache on the lock file
- Increase the step's size to 2x
- Add the lock file to artifacts
- Run the install command twice
= Without a file key the existing cache stays and is never replaced until it expires.
? A step lists `self.hosted` and `gpu` and fails to find a runner that shows only `self.hosted` and `linux`. Why?
+ A runner must have every label the step lists
- GPU steps require the custom pipeline section
- The linux label cancels all other custom labels
- Runners accept steps only from the main branch
= Matching requires all listed labels, and `gpu` is missing.
? Which job is the strongest reason to use a self-hosted runner?
+ Tests that must reach a database on a private network
- A lint step that takes under a minute to finish
- A build that fails because of a missing dependency
- A step that needs a repository variable to be set
= Network reachability is something a cloud build container does not have.
? Why is it risky to run pull request builds on the same runner host as production deploys?
+ Untrusted branch code executes near deploy credentials and state
- Pull request builds cannot use any cache on shared hosts
- Bitbucket limits a runner to one branch type per day
- Deploy steps would be skipped while tests are running
= The script in a pull request is arbitrary code running on that machine.
? A cache of 1.6 GB compressed never appears. What is the reason?
+ It exceeds the size limit for saved caches
- Caches are saved only for the main branch
- Large caches are saved after a one week delay
- The cache name must contain the file type
= Caches over the limit are discarded, so cache a smaller directory.

@@ bitbucket-git-zero-hero-m05-deployment-environments
summary: Model test, staging and production with deployment environments, scoped variables, manual gates and OIDC credentials.
minutes: 35
== overview
A **deployment environment** tells Bitbucket that a step releases software somewhere, not merely builds it. Once a step says `deployment: production`, Bitbucket records which commit and pipeline reached production, offers that environment its own variables and stops two releases to it from running at once.

This answers the questions asked during an incident: what is running, since when, and what changed from the previous release.

Environments are not infrastructure. Bitbucket does not create servers or check that your script deployed anything; it records that a step with that label succeeded. If a tool such as Argo CD pulls changes from Git, the pipeline only commits the desired version and the real deployment record lives in that tool.
== how
Each environment has a name and a type: test, staging or production. Three exist by default (`test`, `staging`, `production`) and you can add more. Within one pipeline, deployment steps must appear in type order: test, then staging, then production.

**Deployment variables** are visible only to steps that name that environment and override repository and workspace variables with the same name. Mark credentials as secured so they are masked in logs.

Only one deployment per environment can be in progress; a later pipeline that reaches the same environment is paused. A step with `trigger: manual` waits for someone to press Run. Restricting who may deploy and from which branches, and redeploy permissions, are Premium features.

With `oidc: true`, the step receives a signed token in `BITBUCKET_STEP_OIDC_TOKEN`. A cloud provider configured to trust the workspace's identity provider exchanges it for short-lived credentials, so no access key is stored.

| Variable scope | Visible to | Use for |
|---|---|---|
| Workspace | All repositories | Shared non-secret settings |
| Repository | All steps in the repository | Build settings |
| Deployment | Steps naming that environment | Target and credentials |

> [!GOTCHA] A secret stored as a repository variable is readable by any branch pipeline, including one a contributor edits to print or send it. Production secrets belong to the environment, with branch restrictions.
== diagram flow | A release moving through environments
Build :: one artifact is produced once
Test :: deploys automatically and runs checks
Staging :: same artifact, staging variables
Manual gate :: a person presses Run
Production :: recorded with commit and pipeline number
== walkthrough
The pipeline builds one archive and promotes it. The commands list the configured environments and show a step proving which cloud role it received.
== example Promote one artifact through three environments
```yaml
pipelines:
  branches:
    main:
      - step:
          name: Build
          script:
            - ./scripts/package.sh "$BITBUCKET_COMMIT"
          artifacts:
            - release.tar.gz
      - step:
          name: Deploy test
          deployment: test
          script:
            - ./scripts/deploy.sh release.tar.gz "$TARGET_HOST"
      - step:
          name: Deploy staging
          deployment: staging
          script:
            - ./scripts/deploy.sh release.tar.gz "$TARGET_HOST"
      - step:
          name: Deploy production
          deployment: production
          trigger: manual
          oidc: true
          image: amazon/aws-cli:2.27.0
          script:
            - echo "$BITBUCKET_STEP_OIDC_TOKEN" > /tmp/token
            - export AWS_WEB_IDENTITY_TOKEN_FILE=/tmp/token
            - export AWS_ROLE_ARN="$DEPLOY_ROLE_ARN"
            - aws sts get-caller-identity
            - ./scripts/deploy.sh release.tar.gz "$TARGET_HOST"
```
== example List environments and their types
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" \
    https://api.bitbucket.org/2.0/repositories/acme/billing-api/environments \
    | jq -r '.values[] | "\(.environment_type.name)\t\(.name)"'
Test	test
Staging	staging
Production	production
```
== example The identity a production step assumed
```bash
$ aws sts get-caller-identity
{
    "UserId": "AROAEXAMPLEID:botocore-session-1700000000",
    "Account": "111122223333",
    "Arn": "arn:aws:sts::111122223333:assumed-role/billing-deploy/botocore-session-1700000000"
}
```
== fail A deploy script reports an empty target host
cause: `TARGET_HOST` is defined under a different environment than the one named in the step, or the step has no `deployment` key at all.
fix: Add the variable to that environment and keep the `deployment` name identical to the environment name.
check: printenv TARGET_HOST || echo "TARGET_HOST is unset"
```output
TARGET_HOST is unset
```
== fail A second release sits paused at the production step
cause: Another pipeline still has a deployment to that environment in progress, frequently one waiting or hung in its script.
fix: Finish or stop the older run, then resume the paused one. Make sure the newer commit is what you want before resuming an older pipeline, which would release older code.
check: git log --oneline -1 "$BITBUCKET_COMMIT"
```output
4be09d1 PAY-142 Round invoice totals
```
== fail AWS rejects the token with "Not authorized to perform sts:AssumeRoleWithWebIdentity"
cause: The role's trust policy does not match the audience or subject in the step's token, for example it names a different repository or environment UUID.
fix: Decode the token payload, compare `aud` and `sub` with the policy conditions and correct the policy, keeping it specific to the repository and environment.
check: echo "$BITBUCKET_STEP_OIDC_TOKEN" | cut -d. -f2 | tr '_-' '/+' | base64 -d 2>/dev/null | jq -r .aud
```output
ari:cloud:bitbucket::workspace/00000000-0000-0000-0000-000000000000
```
== practice
Create a pipeline with test, staging and manual production steps that print the environment's own `TARGET_HOST`. Verify success: each step shows a different value, production waits for a click, and the Deployments page shows the same commit reaching all three.
== real
Teams build once and promote that file, so what passed staging is byte for byte what reaches production. Rollback is rehearsed as a procedure: either redeploy a previous successful release while its artifacts still exist, or run a custom pipeline that takes a version number and fetches it from a registry, which keeps working after artifacts expire. Database migrations need their own plan, because redeploying old code does not undo a schema change.
== takeaways
- `deployment:` adds history, scoped variables and one-at-a-time release control to a step.
- Steps must be ordered test, staging, production within a pipeline.
- Production credentials belong to the environment, and OIDC removes the need to store keys.
- Resuming an old paused pipeline releases old code.

> [!TIP] Have the deployed service expose its commit hash on a version endpoint and check it at the end of the deploy step, so a green deployment record means the new code is really answering.
== quiz
? Why should the production step receive the same archive that staging tested?
+ Rebuilding can produce different contents than what was tested
- Bitbucket cannot run a build command in a deployment step
- Production variables are unavailable to any build command
- Manual steps are not allowed to create their own artifacts
= Dependencies or tools may change between builds, so promote one tested artifact.
? A variable exists for `production` but a step without `deployment:` prints it empty. Why?
+ Deployment variables reach only steps naming the environment
- Secured variables are blank in every step that prints them
- Production variables load only for manually started steps
- Variables are read only from the workspace settings page
= The environment scope is the point of deployment variables; printing a secured one shows asterisks, not nothing.
? A pipeline declares a production step before the staging step. What should you expect?
+ The configuration is rejected for breaking environment order
- The staging step is skipped and production runs alone
- Bitbucket silently reorders the two steps before running
- Both steps run in parallel against their own targets
= Deployment steps must follow test, staging, production order.
? Which setup avoids storing a long-lived cloud key in Bitbucket?
+ OIDC with a role that trusts the specific repository
- A secured repository variable holding the access key
- A key file committed in a private repository folder
- A workspace variable rotated by hand every quarter
= OIDC exchanges a short-lived signed token for temporary credentials.
? Who can run production deploys from any branch is a concern on a shared repository. What limits it?
+ Deployment branch restrictions on the environment
- A larger step size on the production deploy step
- A cache keyed on the branch name of the pipeline
- A custom pipeline that repeats the deploy script
= Restricting branches on the environment also protects its secrets; it is a Premium feature.

@@ bitbucket-git-zero-hero-m06-security-scanning
summary: Scan commits for secrets and dependencies in Pipelines, publish findings on the pull request and respond correctly to a leaked credential.
minutes: 35
== overview
Scanning in CI looks for problems a reviewer is unlikely to see: a token pasted into a config file, a library with a published vulnerability, an insecure pattern in code. Running it on each pull request reports the problem while the author still remembers the change.

Different scanners answer different questions. **Secret scanning** reads file contents and history. **Dependency scanning** compares the versions in lock files with advisory databases. **Static analysis** reads your code's structure.

A scanner is not a proof of safety. It misses logic flaws and reports things that do not apply. Turning every finding into a blocking failure on day one teaches people to bypass the check; start by blocking new secrets and new severe findings.
== how
In Pipelines a scanner is an ordinary command or a **pipe**, a prepackaged container you call with variables. It runs against the clone, and its exit code decides whether the step fails.

The clone is shallow by default, so a history scan sees only the last 50 commits unless the step sets `clone: depth: full`. For pull requests, scanning the commit range between destination and source keeps results limited to the change.

Results can be published to **Code Insights**: a report attached to a commit, with up to 1,000 annotations pointing at files and lines. Inside a step, a proxy on `localhost:29418` adds authentication to report API calls, so no token is needed. The report and its annotations appear on the pull request.

Blocking the merge combines two things: the step fails, and a required successful build check is enforced on the destination branch.

| Scan type | Reads | Fix is usually |
|---|---|---|
| Secrets | Files and commit history | Revoke and replace the credential |
| Dependencies | Lock files and manifests | Upgrade the package |
| Static analysis | Source code | Change the code |
| Image | Built container layers | Newer base image |

> [!GOTCHA] Deleting a leaked key in a new commit leaves it readable in history and in every existing clone. Only revoking it at the issuer makes it harmless.
== diagram flow | A finding from commit to fix
Commit :: change is pushed to a branch
Scanner step :: exits non-zero on a finding
Report :: annotations attached to the commit
Merge check :: failed build keeps the PR unmerged
Remediation :: revoke, upgrade or fix, then rerun
== walkthrough
The pipeline runs a secret scan over full history and a filesystem vulnerability scan. A short call then publishes a report, and a local run shows what a secret finding looks like.
== example Scan secrets and dependencies on every pull request
```yaml
pipelines:
  pull-requests:
    '**':
      - parallel:
          - step:
              name: Secrets
              image:
                name: ghcr.io/gitleaks/gitleaks:v8.28.0
              clone:
                depth: full
              script:
                - gitleaks git --redact --verbose .
          - step:
              name: Dependencies
              image:
                name: aquasec/trivy:0.65.0
              script:
                - trivy fs --scanners vuln --severity HIGH,CRITICAL --exit-code 1 .
```
== example What a secret finding looks like
```bash
$ gitleaks git --redact --verbose .
...
Finding:     GITHUB_TOKEN = "REDACTED"
Secret:      REDACTED
RuleID:      github-pat
File:        deploy/.env.sample
Line:        4
Commit:      7d1f0c2a9e0b4c51a2f6e0d9b3c8a7f612345678
...
2:41PM INF 214 commits scanned.
2:41PM WRN leaks found: 1
```
== example Publish a report on the commit
```bash
$ curl -s --proxy http://localhost:29418 -X PUT -H 'Content-Type: application/json' \
    "http://api.bitbucket.org/2.0/repositories/$BITBUCKET_REPO_FULL_NAME/commit/$BITBUCKET_COMMIT/reports/secret-scan" \
    -d '{"title":"Secret scan","details":"1 finding in deploy/.env.sample","report_type":"SECURITY","result":"FAILED","data":[{"title":"Findings","type":"NUMBER","value":1}]}' \
    | jq -r '.result'
FAILED
```
== fail The history scan passes but an old secret is known to exist
cause: The step cloned only recent commits, so the commit that added the secret was never read.
fix: Set `clone: depth: full` on the scanning step, then revoke any credential the fuller scan finds.
check: git rev-list --count HEAD
```output
50
```
== fail Scanner step fails on a test fixture that is not a real secret
cause: A sample value matches a rule's pattern.
fix: Add a narrow allowlist entry for that file or finding fingerprint in the scanner configuration, reviewed like code. Do not disable the rule or make the step ignore its exit code.
check: cat .gitleaksignore
```output
cat: .gitleaksignore: No such file or directory
```
== fail The dependency step passes while the report lists critical issues
cause: The scanner prints findings but exits 0, because no failing exit code was requested or the script appends `|| true`.
fix: Set `--exit-code 1` with a severity filter and remove the swallowed status.
check: grep -n 'trivy' bitbucket-pipelines.yml
```output
12:                - trivy fs --severity CRITICAL . || true
```
== practice
Add the two parallel scan steps to a scratch repository, then commit a fake token in the format your scanner detects. Verify success: the secrets step fails and names the file and line, the pull request shows a failed build, and after removing the value from the branch history the step passes. Never use a real credential for this test.
== real
Teams adopting scanning on an old codebase first record a baseline and block only findings introduced by the change, then work through the backlog by owner. Scanner images are pinned and updated deliberately, since an unpinned scanner is third-party code with access to your source and variables. A leaked credential follows an incident path: revoke, check the issuer's access logs for use, replace, then clean history if policy requires it.
== takeaways
- Match the scanner to the question: secrets, dependencies, code or image.
- Full history needs `clone: depth: full`.
- A finding only blocks a merge when the step fails and the branch requires a successful build.
- A leaked secret is fixed by revocation, not by deletion.

> [!TIP] Run the secret scanner as a local pre-commit hook as well. A secret caught before commit needs no rotation.
== quiz
? A token was committed and then deleted in the next commit. What must happen first?
+ Revoke the token with the service that issued it
- Squash the two commits before the branch merges
- Add the file name to the repository's ignore list
- Delete the feature branch from the remote server
= Anyone with a clone or the old commit can still read it until it is revoked.
? A secret scan reports nothing, yet the step used default clone settings on a 900 commit repository. What is wrong?
+ Only recent history was available to the scanner
- Secret scanners cannot read any files in pipelines
- The scan must run in a custom pipeline to work
- Pipelines removes secrets from clones automatically
= The default shallow clone hides older commits.
? Why does a red scan step sometimes not prevent merging?
+ The destination branch does not enforce passing builds
- Parallel steps never report status to pull requests
- Security reports override the status of the build
- Pull request pipelines run after the merge finishes
= A failing step is only information unless merge checks block on it.
? What does a Code Insights report add to a failing log?
+ Findings shown on the pull request at files and lines
- Automatic upgrades of each vulnerable dependency
- Revocation of credentials that the scanner found
- A second scan using a different advisory database
= Reports and annotations present results where reviewers look; they do not fix anything.
? Which policy is most likely to survive contact with an old codebase?
+ Block new severe findings and plan the existing backlog
- Block every finding of any severity from the first day
- Report findings by email and never fail any pipeline
- Scan only on a yearly schedule and review the totals
= Blocking new problems stops growth without halting all work.

@@ bitbucket-git-zero-hero-m07-integrations-and-webhooks
summary: Connect Bitbucket to Jira and your own services, verify signed webhooks and debug missing or duplicate deliveries.
minutes: 35
== overview
Integrations let other systems react to what happens in a repository. The Jira connection links commits, branches and pull requests to work items when their key appears in the name or message. **Webhooks** send an HTTP POST to a URL you choose when a chosen event occurs.

Webhooks replace polling: a chat bot, a ticket system or a release tool learns about a merge within seconds without asking every minute.

A webhook is a notification, not a guaranteed queue. Deliveries can be delayed, repeated or lost if your receiver is down. When a missed event would matter, such as an audit record, reconcile periodically against the REST API. For building and testing the commit itself, use Pipelines instead of a webhook to a homemade runner.
== how
A webhook belongs to a repository or workspace and lists a URL, a set of events and optionally a secret. When an event fires, Bitbucket posts a JSON body and sets `X-Event-Key` to the event name, such as `pullrequest:fulfilled` for a merge.

If a secret is set, `X-Hub-Signature` carries `sha256=` followed by an HMAC of the raw body. The receiver computes the same HMAC and compares in constant time.

Bitbucket waits 10 seconds for a response. On a 500 to 599 response it sends the request up to two more times, and `X-Attempt-Number` shows which attempt you are seeing. Request history is off until you enable it on the webhook's request log page.

| Event key | Fires when |
|---|---|
| `repo:push` | Commits or tags are pushed |
| `pullrequest:created` | A pull request is opened |
| `pullrequest:fulfilled` | A pull request is merged |
| `pullrequest:rejected` | A pull request is declined |
| `repo:commit_status_updated` | A build status changes |

> [!GOTCHA] The signature covers the exact bytes received. Parsing the JSON and serialising it again changes spacing or key order, and every verification then fails.
== diagram flow | A delivery and what the receiver must do
Event :: a merge happens in the repository
POST :: body, event key and signature are sent
Verify :: HMAC of the raw body is compared
Acknowledge :: respond quickly with a 2xx status
Process :: work runs from the receiver's own queue
== walkthrough
The examples create a signed webhook for merges, then verify a captured delivery by hand so you can tell a signing problem from an application bug.
== example Subscribe to merged and declined pull requests
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" -H 'Content-Type: application/json' \
    -X POST https://api.bitbucket.org/2.0/repositories/acme/billing-api/hooks \
    -d '{"description":"release-notes","url":"https://hooks.example.com/bitbucket","active":true,"secret":"'"$HOOK_SECRET"'","events":["pullrequest:fulfilled","pullrequest:rejected"]}' \
    | jq '{uuid, active, events}'
{
  "uuid": "{0f3a0000-0000-4000-8000-000000000000}",
  "active": true,
  "events": [
    "pullrequest:fulfilled",
    "pullrequest:rejected"
  ]
}
```
== example Recompute the signature of a saved body
```bash
$ openssl dgst -sha256 -hmac "$HOOK_SECRET" body.json
SHA2-256(body.json)= 5b8c0e4f...9a31
$ grep -i x-hub-signature headers.txt
X-Hub-Signature: sha256=5b8c0e4f...9a31
```
== example The receiver's verification
Read the raw bytes first, verify, and only then parse.
```python
import hashlib
import hmac

def valid(secret: str, raw_body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")
```
== fail Request log shows status -1
cause: The receiver did not answer within 10 seconds, usually because it did the real work before responding.
fix: Store the payload, return 202 immediately and process it in a worker.
check: curl -s -o /dev/null -w '%{http_code} %{time_total}\n' -X POST https://hooks.example.com/bitbucket -d '{}'
```output
401 12.418322
```
== fail The same merge is announced twice
cause: The receiver returned a 5xx after it had already done part of the work, so Bitbucket sent the request again.
fix: Make processing idempotent by recording a business key such as repository, pull request id and event, and skip repeats.
check: grep 'pullrequest:fulfilled' receiver.log | grep 'pr=87'
```output
10:02:11 event=pullrequest:fulfilled pr=87 attempt=1 status=500
10:02:12 event=pullrequest:fulfilled pr=87 attempt=2 status=202
```
== fail Commits do not appear on the Jira work item
cause: The work item key is missing or written in a form Jira does not recognise, or the repository is not connected to that Jira site.
fix: Include the key in upper case, such as `PAY-142`, in the branch name or commit message, and confirm the workspace is linked in Jira.
check: git log --format='%s' origin/main..HEAD
```output
pay 142 fix rounding
```
== practice
Run a small HTTP receiver that prints headers and body, expose it at a test URL you control and subscribe it to pull request events. Verify success: a merge arrives with `X-Event-Key: pullrequest:fulfilled`, your recomputed signature matches, and changing one byte of the saved body makes verification fail.
== real
Teams put a small ingest service between Bitbucket and their tools: it verifies signatures, writes each payload to a queue and answers at once, so a slow chat API cannot cause timeouts. Secrets are kept in a secret manager and rotated by creating a second webhook, switching and deleting the old one. A scheduled job that lists recently merged pull requests catches anything lost while the receiver was being redeployed.
== takeaways
- Verify the HMAC over the raw bytes before trusting any field.
- Answer within 10 seconds and do the work afterwards.
- 5xx responses cause repeat deliveries, so handlers must be idempotent.
- Jira linking depends on the work item key appearing in branch names or commit messages.

> [!TIP] Turn on request history before you need it. It records only deliveries made after you enable it.
== quiz
? Signatures fail after you added a JSON parsing middleware before verification. Why?
+ The HMAC is computed over re-serialised bytes, not the originals
- Middleware removes the signature header from all requests
- Bitbucket signs only requests that are sent without JSON
- Parsing changes the shared secret stored by the receiver
= Any change to whitespace or ordering changes the digest.
? The request log shows -1 for many deliveries. What should the receiver do?
+ Acknowledge first and process the event afterwards
- Return a 500 status so Bitbucket waits much longer
- Disable certificate verification on the webhook
- Subscribe the webhook to fewer repository branches
= -1 is a client timeout; the 10 second window is spent doing the work.
? Which response makes Bitbucket send a delivery again?
+ A status in the 500 range
- A status of 202 Accepted
- A status of 204 No Content
- A status of 200 with an empty body
= Server errors trigger further attempts.
? How should a handler protect against repeat deliveries?
+ Record a key for work already done and skip it
- Reject every request with attempt number above zero
- Delete the webhook after its first successful event
- Sleep for ten seconds before answering each request
= Idempotency is safe whether the repeat comes from retries or replay.
? Compliance needs a complete list of merges. Why are webhooks alone not enough?
+ A receiver outage can lose events that are not resent
- Webhooks do not include the pull request identifier
- Merge events are only sent once per calendar day
- Signed webhooks cannot be stored for later review
= Reconcile against the API to close gaps.

@@ bitbucket-git-zero-hero-m08-monorepo-patterns
summary: Run only the affected parts of a monorepo with path conditions, keep clones fast and avoid required checks that never report.
minutes: 35
== overview
A **monorepo** holds several services or libraries in one repository. A change to an API and to its two callers lands as one commit, reviewed together, with no version juggling between repositories.

The price is paid by tooling. Without care, a typo fix in documentation builds and deploys everything, clones grow, and every team is asked to review every change.

A monorepo suits code that changes together and teams that share build practices. It suits poorly when parts have different access rules, because anyone who can read the repository can read all of it; Bitbucket permissions are per repository, not per folder. It is also a poor home for large binary files.
== how
Pipelines decides what to run with **changeset conditions**. A step or stage with `condition: changesets: includePaths` runs only if a changed file matches one of the glob patterns; otherwise it is skipped. In a pull request pipeline, all commits of the pull request are considered. In a branch pipeline, only the last commit is considered, which for a merge commit covers everything the merge brought in.

Shared code is the hard part. A change in `libs/money/` must also run every service that imports it, and Bitbucket does not know your dependency graph. You list the shared paths in each consumer's condition, or compute the affected set with a build tool.

Clone cost has two controls: `clone: depth` limits history, and a partial clone with sparse checkout limits which file contents are downloaded.

| Technique | Saves | Watch for |
|---|---|---|
| Path conditions | Build minutes | Missing shared paths |
| Parallel steps | Wall time | Concurrency limits |
| Shallow clone | History download | Diff tools needing a base |
| Sparse checkout | Working tree size | Scripts reading other folders |

> [!GOTCHA] On a direct push of three commits to a branch, only the last commit is compared. If that one touches only docs, the service changed two commits earlier is not built.
== diagram map | Who is affected by a change | Changed paths
services/billing :: build when its folder changes
services/ledger :: build when its folder changes
libs/money :: build both services when this changes
docs :: build nothing but the docs check
pipeline file :: build everything when CI itself changes
== walkthrough
The pipeline gives each service a condition that includes the shared library. The commands reproduce what the condition sees and make a small clone for one service.
== example Conditional steps per service
```yaml
pipelines:
  pull-requests:
    '**':
      - parallel:
          - step:
              name: Billing tests
              condition:
                changesets:
                  includePaths:
                    - "services/billing/**"
                    - "libs/money/**"
                    - "bitbucket-pipelines.yml"
              script:
                - make -C services/billing test
          - step:
              name: Ledger tests
              condition:
                changesets:
                  includePaths:
                    - "services/ledger/**"
                    - "libs/money/**"
                    - "bitbucket-pipelines.yml"
              script:
                - make -C services/ledger test
```
== example See which paths a pull request changes
```bash
$ git fetch origin main
From bitbucket.org:acme/platform
 * branch            main       -> FETCH_HEAD
$ git diff --name-only origin/main...HEAD
libs/money/round.go
services/billing/invoice.go
```
== example Clone only what one team works on
```bash
$ git clone --filter=blob:none --sparse git@bitbucket.org:acme/platform.git
Cloning into 'platform'...
...
$ cd platform && git sparse-checkout set services/billing libs/money
$ git sparse-checkout list
libs/money
services/billing
```
== fail A library change merged and broke a service that was never tested
cause: The consumer's `includePaths` does not list the shared library it imports.
fix: Add the library path to every consumer's condition, or generate conditions from the dependency graph and fail CI when they drift.
check: grep -rl 'acme/platform/libs/money' services/ --include=*.go | cut -d/ -f2 | sort -u
```output
billing
ledger
payouts
```
== fail A service is skipped after pushing several commits to a branch
cause: A branch pipeline evaluates only the last commit, and it did not touch that service.
fix: Do testing in pull request pipelines, which consider all commits, and merge through pull requests.
check: git show --name-only --format= HEAD
```output
docs/runbook.md
```
== fail Build time grows although each service is small
cause: Each parallel step clones the whole repository, including old history and large files.
fix: Lower `clone: depth` where no diff against history is needed, move binaries to artifact storage and check the pack size.
check: git count-objects -vH
```output
count: 0
size: 0 bytes
in-pack: 184220
packs: 1
size-pack: 2.71 GiB
...
```
== practice
Create a repository with two services and one shared folder, each with a conditional step. Verify success with three pull requests: a change to one service runs one step, a change to the shared folder runs both, and a documentation-only change runs neither.
== real
Teams start with path conditions and outgrow them when the list of shared paths is maintained by hand. The next stage is a build tool that knows the graph and caches results, or dynamically generated pipelines. Default reviewers are per repository, so ownership of folders is usually handled by agreement or an app. Release versioning needs a decision early: one version for everything, or a tag per service such as `billing/v2.3.0`.
== takeaways
- Path conditions know files, not dependencies; you must list shared code.
- Pull request pipelines see all commits, branch pipelines only the last one.
- Include the pipeline file in every condition so CI changes are tested.
- Repository permissions cannot hide one folder from a reader.

> [!TIP] Add one small step without any condition that always runs and reports. A pull request touching only skipped paths then still produces a build result for the merge check.
== quiz
? `libs/money` changed and only the billing tests ran, although ledger imports it too. What is missing?
+ The library path in the ledger step's condition
- A second clone of the repository in that step
- A larger step size for the ledger test command
- A separate default branch for the ledger folder
= Conditions match listed paths and know nothing about imports.
? A branch receives a service change followed by a docs commit, pushed together. The service step is skipped. Why?
+ Only the last commit is evaluated for a branch pipeline
- Documentation commits cancel earlier commits' builds
- Path conditions apply only to files added that day
- Parallel steps run only for the first commit pushed
= Branch pipelines look at the latest commit's changes.
? Why add the pipeline file itself to each `includePaths`?
+ So a change to CI logic is exercised by the steps it affects
- So Bitbucket can find the file when the step begins
- So the clone depth is raised for pipeline changes
- So reviewers are assigned to every pipeline change
= Otherwise an edit that breaks a step merges without running it.
? A security rule says contractors must not read one service's source. What should you do?
+ Put that service in a separate repository
- Use sparse checkout in the contractors' clones
- Add a path condition that skips their folder
- Restrict pushes to the folder's branch pattern
= Read access applies to the whole repository; sparse checkout is only a client convenience.
? Which command shows what a pull request changes relative to where it branched?
+ git diff --name-only origin/main...HEAD
- git log --oneline -1 origin/main
- git status --short --branch
- git diff --name-only HEAD HEAD~0
= The three-dot form compares HEAD with the merge base.

@@ bitbucket-git-zero-hero-m09-data-center-vs-cloud
summary: Compare Bitbucket Cloud and Data Center in operation, APIs and limits, and plan a migration that does not break automation.
minutes: 40
== overview
Bitbucket comes in two products that share a name and Git, and much less else. **Cloud** is run by Atlassian at bitbucket.org. **Data Center** is software you install and operate on your own infrastructure.

The choice decides who patches it, who restores it, where source code physically sits and how far you can customise it. Data Center gives server-side hooks, control of network and data location and an upgrade schedule you choose. Cloud gives Pipelines, no servers to run and new features without upgrades.

Self-hosting only for habit is expensive: someone must be on call for it. Atlassian has announced end of life for much of its Data Center line, with Bitbucket treated differently through a hybrid license; read the current licensing terms before committing to either path.
== how
Data Center stores repositories on disk under its home directory, metadata in an external database such as PostgreSQL, and a search index in OpenSearch. A cluster puts several application nodes behind a load balancer with shared storage, and mirrors serve clones close to distant teams. CI is external: Bamboo, Jenkins or another server.

Cloud exposes REST 2.0 at `api.bitbucket.org` with `workspace/repository` addressing. Data Center exposes its own REST API under `/rest/api/` with `project key/repository slug` addressing. Scripts, apps and webhooks written for one do not run against the other.

| Area | Cloud | Data Center |
|---|---|---|
| Hierarchy | Workspace, project, repository | Project, repository |
| HTTPS clone path | `/ws/repo.git` | `/scm/KEY/repo.git` |
| Built-in CI | Pipelines | None, use an external server |
| Server-side Git hooks | Not available | Supported through hooks and apps |
| Upgrades and backups | Atlassian | You |

> [!GOTCHA] A migration moves repositories and much of their metadata, but custom server hooks and apps do not come along. A policy enforced by a pre-receive hook silently disappears unless you rebuild it.
== diagram layers | What you operate with Data Center
Load balancer :: TLS termination and node routing
Application nodes :: web, REST and Git hosting processes
Shared storage :: repository data and attachments
Database :: users, permissions, pull requests
Search server :: code and repository search index
== walkthrough
The commands check a Data Center instance's health and version, contrast a repository listing call on each product and repoint a clone after a migration.
== example Health and version of a Data Center instance
```bash
$ curl -s https://bitbucket.example.com/status
{"state":"RUNNING"}
$ curl -s https://bitbucket.example.com/rest/api/latest/application-properties | jq -r '.displayName, .version'
Bitbucket
9.4.8
```
== example The same question on both products
```bash
$ curl -s -H "Authorization: Bearer $DC_TOKEN" \
    'https://bitbucket.example.com/rest/api/latest/projects/PAY/repos?limit=2' | jq -r '.values[].slug'
billing-api
ledger
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" \
    'https://api.bitbucket.org/2.0/repositories/acme?q=project.key%3D%22PAY%22&pagelen=2' | jq -r '.values[].slug'
billing-api
ledger
```
== example Repoint a clone after moving to Cloud
```bash
$ git remote set-url origin git@bitbucket.org:acme/billing-api.git
$ git remote -v
origin  git@bitbucket.org:acme/billing-api.git (fetch)
origin  git@bitbucket.org:acme/billing-api.git (push)
$ git ls-remote --heads origin main
4be09d1c6c3e1a7b2f9d8e5a0c4b3a2f1e0d9c8b	refs/heads/main
```
== fail Automation returns 404 after the migration
cause: The script still calls `/rest/api/` paths with a project key, which exist only on Data Center.
fix: Port the calls to REST 2.0 with workspace and repository slug, and check pagination, which uses a `next` URL in Cloud.
check: grep -rn 'rest/api/' ci-scripts/
```output
ci-scripts/release.sh:14:API="https://bitbucket.example.com/rest/api/1.0/projects/PAY/repos"
```
== fail Clones against Data Center time out for a remote office
cause: Every clone crosses the slow link to the primary instance, often repeated by CI for the same repositories.
fix: Place a mirror near the office or runners, and use shallow or partial clones in CI.
check: git -c http.lowSpeedLimit=0 clone --depth 1 https://bitbucket.example.com/scm/PAY/billing-api.git /tmp/t
```output
Cloning into '/tmp/t'...
fatal: unable to access 'https://bitbucket.example.com/scm/PAY/billing-api.git/': Failed to connect to bitbucket.example.com port 443 after 75002 ms: Couldn't connect to server
```
== fail Push of a large file is rejected after moving to Cloud
cause: Cloud applies its own repository and file size limits that the self-hosted instance did not.
fix: Move binaries to Git LFS or artifact storage and rewrite history before migrating, with all developers re-cloning.
check: git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' | sort -k2 -nr | head -n 1
```output
blob 734003200 fixtures/dump.sql
```
== practice
Write an inventory for one repository you know: hooks, integrations, scripts calling the API, CI jobs, permissions and largest files. For each item note the Cloud equivalent or the gap. Success is a list where every entry has an owner and a test that can be run after cutover.
== real
Migrations are run in waves: a trial copy, script and pipeline fixes against the copy, then a short freeze for the real move. Old repositories are left read-only for a while to catch forgotten jobs still fetching from them. On Data Center the recurring work is upgrade testing, disk growth, and making sure the database and repository files are backed up consistently and restored in a drill, because one without the other is not usable.
== takeaways
- The two products differ in APIs, URLs, extensibility and CI.
- Server hooks and apps need a replacement plan before migration.
- Data Center backups must cover database and repository files together.
- Fix oversized history before cutover.

> [!TIP] Search all CI configuration and scripts for the old host name before the freeze. The jobs you forget are the ones that run monthly.
== quiz
? A policy script runs as a pre-receive hook on Data Center. What happens to it in a move to Cloud?
+ It must be rebuilt with restrictions, checks or an app
- It is converted into a pipeline step automatically
- It continues to run because hooks live in the repo
- It is executed by each developer's local clone
= Cloud does not run your server-side hooks.
? Why do API scripts need rewriting rather than a new host name?
+ Paths, resource naming and pagination differ between products
- Cloud has no REST API for reading repository settings
- Data Center tokens are accepted only on weekdays
- Cloud accepts only requests sent from inside pipelines
= They are different APIs that happen to manage similar objects.
? Which backup of a Data Center instance can be restored into a working system?
+ Database and repository storage captured consistently together
- The repository directories copied without the database
- The database dump taken without the repository storage
- The search index copied together with the server logs
= Metadata and Git data must agree; the index can be rebuilt.
? A distant team reports slow clones from a self-hosted instance. What helps most?
+ A mirror close to them
- A second main branch
- More default reviewers
- A larger database server
= Clone time is dominated by data transfer over the distance.
? When should a 700 MB dump in history be dealt with?
+ Before migration, by rewriting history and using storage elsewhere
- After migration, once the first push has been accepted
- Never, since Git compresses files to a tiny size
- During review of the next pull request on that path
= It may block the transfer and it bloats every clone until history is rewritten.

@@ bitbucket-git-zero-hero-m10-enterprise-git-governance
summary: Apply permissions, branch policy and token rules across many repositories and prove they are still in place with an audit script.
minutes: 40
== overview
Governance answers who can change which code, under what conditions, and how you would show it to an auditor. With five repositories people remember the rules. With five hundred, rules exist only where someone configured them.

The aim is a secure default that new repositories inherit, a short documented path for exceptions, and a check that reports drift.

Governance is not maximum restriction. If every change waits for a central team, people copy code elsewhere or share the one account that can bypass the rules. Require what manages a real risk, such as review and a passing build on production branches, and leave experiments free in a clearly separate project.
== how
Access is layered. **Workspace** membership and groups come first. **Project** permissions and settings flow to repositories in the project. **Repository** permissions add specific grants. A person's effective access is the highest grant they have from any source, so removing one grant may change nothing.

Branch restrictions and merge checks can be set per project, which makes placement of a repository a policy decision.

Non-human access should use repository, project or workspace **access tokens** with narrow scopes, or SSH access keys for read-only fetches. These are not tied to an employee.

Premium adds controls such as enforced merge checks, deployment permissions, IP allowlisting and required two-step verification. Identity features such as single sign-on come through Atlassian account administration.

| Control | Level | Catches |
|---|---|---|
| Group permissions | Project | Ad hoc personal grants |
| Branch restrictions | Project or repository | Direct and forced pushes |
| Required checks | Branch | Unreviewed or failing changes |
| Access tokens | Repository to workspace | Personal credentials in CI |

> [!GOTCHA] Administrators can change the restrictions that apply to them. A rule you never re-check proves only what was true on the day it was created.
== diagram layers | Where a policy can live
Organisation identity :: sign-on, two-step verification, offboarding
Workspace :: membership, groups, IP allowlist
Project :: default permissions and branch rules
Repository :: exceptions and extra grants
Pipeline environment :: who may release and with which secrets
== walkthrough
The examples list repository permissions across the workspace and audit every repository for a missing restriction on its main branch.
== example Find personal grants of admin rights
```bash
$ curl -s -u "$BB_EMAIL:$BB_TOKEN" \
    'https://api.bitbucket.org/2.0/workspaces/acme/permissions/repositories?q=permission%3D%22admin%22&pagelen=100' \
    | jq -r '.values[] | "\(.repository.name)\t\(.user.display_name)"'
billing-api	Priya Raman
ledger	Sam Okafor
legacy-export	Former Contractor
```
== example Report repositories whose main branch allows force pushes
The script looks for a `force` restriction with the pattern `main`; a rule written as a wider glob would need to be accepted as well.
```bash
$ cat audit.sh
url='https://api.bitbucket.org/2.0/repositories/acme?pagelen=100'
while [ -n "$url" ]; do
  page=$(curl -sf -u "$BB_EMAIL:$BB_TOKEN" "$url") || exit 1
  for repo in $(echo "$page" | jq -r '.values[].slug'); do
    n=$(curl -sf -u "$BB_EMAIL:$BB_TOKEN" \
      "https://api.bitbucket.org/2.0/repositories/acme/$repo/branch-restrictions?kind=force&pattern=main" | jq '.size')
    [ "$n" = "0" ] && echo "MISSING force rule: $repo"
  done
  url=$(echo "$page" | jq -r '.next // empty')
done
$ sh audit.sh
MISSING force rule: legacy-export
MISSING force rule: sandbox-terraform
```
== fail A removed user can still push
cause: Access also comes from a group or a project-level grant, so deleting the repository grant did not lower it.
fix: Remove the person from the workspace or the groups that grant access, preferably through identity provisioning at offboarding.
check: curl -s -u "$BB_EMAIL:$BB_TOKEN" 'https://api.bitbucket.org/2.0/workspaces/acme/permissions/repositories/billing-api' | jq -r '.values[] | "\(.permission) \(.user.display_name)"'
```output
write Former Contractor
```
== fail The audit script reports no problems but repositories are unprotected
cause: The script read only the first page of results, or a failed request was treated as an empty list.
fix: Follow the `next` link until it is absent and fail on HTTP errors with `curl -f`.
check: curl -s -u "$BB_EMAIL:$BB_TOKEN" 'https://api.bitbucket.org/2.0/repositories/acme?pagelen=100' | jq '{size, has_next: (.next != null)}'
```output
{
  "size": 263,
  "has_next": true
}
```
== fail Releases stop after an employee leaves
cause: A pipeline or external job authenticated with that person's token.
fix: Replace it with an access token scoped to the repository or project, record its owner team and expiry, and rotate it on a schedule.
check: grep -rn 'BB_EMAIL' ci-scripts/
```output
ci-scripts/tag-release.sh:7:curl -s -u "$BB_EMAIL:$BB_TOKEN" ...
```
== practice
Write a one-page baseline: group permissions, `main` restrictions, required approvals and build, token type for automation, and how exceptions expire. Then run the audit script against a test workspace. Success means a deliberately unprotected repository is reported and protecting it clears the report.
== real
Platform teams run the audit on a schedule and open a ticket for the owning team rather than silently changing settings, because a silent change can block an urgent release. Exceptions carry an expiry date. Break-glass access is a small group whose use raises an alert and is reviewed afterwards. The evidence auditors ask for is usually a sample of merged pull requests showing a second person's approval and a passing build.
== takeaways
- Put defaults at project level so new repositories start protected.
- Effective access is the highest grant from any source.
- Automation uses access tokens with an owning team, never a person's credential.
- Audit continuously and treat API errors and pagination as part of the check.

> [!TIP] Keep the baseline and the audit script in their own repository with the strictest rules of all, since whoever edits them decides what counts as compliant.
== quiz
? You removed a repository grant but the user can still push. What should you check?
+ Group and project grants that also give access
- The branch prefix set in the branching model
- The number of default reviewers on the repository
- The expiry date of the repository's pipeline caches
= The highest grant from any source applies.
? Which credential should a release job use?
+ A scoped access token owned by the repository or project
- The team lead's API token stored as a secured variable
- A shared user account whose password the team knows
- An SSH key from a developer's laptop with write access
= It survives staff changes and limits what a leak can do.
? An audit reports all 263 repositories compliant but checked only 100. What was missed?
+ Following the pagination link to later pages
- Sorting the repositories by their project key
- Running the script from inside a pipeline step
- Requesting the settings in XML instead of JSON
= List endpoints return pages, and later repositories were never examined.
? Why should an audit create a ticket instead of silently rewriting a rule?
+ The owning team may have a reason and an active release
- The API does not permit any changes to restrictions
- Restrictions can only be edited by Atlassian support
- Changing a rule deletes the repository's pull requests
= Drift should be fixed with the owner, or recorded as a time-limited exception.
? What best shows that a specific production change was reviewed?
+ The merged pull request with another person's approval
- The commit message saying the change was reviewed
- The developer's local reflog for that working day
- The repository description naming the code owners
= The pull request is a system record of who approved what.
