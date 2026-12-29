@@ github-actions-ci-zero-hero-m01-workflow-syntax-and-triggers
summary: Read and write a workflow file, choose the events and filters that start it, and find out why a run did or did not happen.
minutes: 30
== overview
A workflow is a YAML file under `.github/workflows/` that tells GitHub Actions what to run and when. The `on:` key holds the when; `jobs:` holds the what.

Getting triggers right matters as much as getting the commands right. A workflow that runs on too much wastes minutes and teaches people to ignore results. A workflow that runs on too little lets an untested change reach the main branch while everyone believes CI is watching.

Actions is a good choice when the automation reacts to repository events: test a pull request, build on a tag, label an issue. It is a weak choice for a job that must start at an exact second, because scheduled runs can be delayed, or for a long-running service, because every job has a time limit and then disappears.
== how
An event carries a name, a payload and a Git ref. GitHub looks for workflow files at the commit the event refers to, evaluates each file's `on:` filters and creates a **run** for every match. The run reads the file from that commit, so a change to a workflow takes effect on the branch that contains it.

Some events behave differently. `schedule` and `workflow_dispatch` only work once the file is on the default branch. `pull_request` runs against a temporary merge of the branch into its base. Filters on `branches` and `paths` are combined with AND: both must match.

Events created with the run's own `GITHUB_TOKEN` do not start new runs, with `workflow_dispatch` and `repository_dispatch` as exceptions. This prevents loops.

| Event | Starts when | Note |
|---|---|---|
| `push` | Commits or tags are pushed | Branch, tag and path filters |
| `pull_request` | PR opened, updated, reopened | Read-only token for forks |
| `workflow_dispatch` | A person or API asks | Typed inputs |
| `schedule` | Cron time in UTC | Can be delayed |

> [!GOTCHA] A required status check for a workflow skipped by `paths` stays pending, so the pull request cannot merge. Filtering a required workflow needs another design, such as a job-level condition.
== diagram flow | From event to running job
Event :: push, pull request, timer or manual request
Workflow lookup :: files are read at the event's commit
Filters :: branches, tags, paths and activity types
Run :: a numbered execution is created
Jobs :: queued for runners
== walkthrough
The workflow combines a filtered push, pull requests and a manual start with an input. The commands lint it, start it by hand and list what actually ran.
== example Triggers with filters and a typed input
```yaml
name: ci
on:
  push:
    branches: [main]
    paths-ignore: ["docs/**"]
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  workflow_dispatch:
    inputs:
      log_level:
        type: choice
        options: [info, debug]
        default: info

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  test:
    if: github.event_name != 'pull_request' || !github.event.pull_request.draft
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - run: ./scripts/test.sh
        env:
          LOG_LEVEL: ${{ inputs.log_level || 'info' }}
```
== example Catch a misspelled key before pushing
`actionlint` checks workflow files locally.
```bash
$ actionlint .github/workflows/ci.yml
.github/workflows/ci.yml:4:5: unexpected key "branch" for "push" section. expected one of "branches", "branches-ignore", "paths", "paths-ignore", "tags", "tags-ignore", "types", "workflows" [syntax-check]
  |
4 |     branch: [main]
  |     ^~~~~~~
```
== example Start a run by hand and see which events fired
```bash
$ gh workflow run ci.yml --ref main -f log_level=debug
✓ Created workflow_dispatch event for ci.yml at main
$ gh run list --workflow ci.yml --limit 3 --json event,headBranch,conclusion \
    --jq '.[] | [.event, .headBranch, .conclusion] | @tsv'
workflow_dispatch	main	
pull_request	fix/rounding	success
push	main	success
```
== fail The manual "Run workflow" button is missing
cause: The file with `workflow_dispatch` exists only on a feature branch, or the key is indented under another event.
fix: Merge the workflow to the default branch and keep `workflow_dispatch` directly under `on:`.
check: git show origin/main:.github/workflows/ci.yml | grep -c workflow_dispatch
```output
0
```
== fail A push to main runs nothing
cause: Every changed file matched `paths-ignore`, or the commit message contains a skip instruction such as `[skip ci]`.
fix: Check the changed files and message; narrow the ignore list if those files affect the build.
check: git log -1 --name-only --format='%s'
```output
Update deploy notes [skip ci]

deploy/values.yaml
```
== fail A nightly schedule stops running
cause: Scheduled workflows run only from the default branch, and in public repositories they are disabled after 60 days without repository activity.
fix: Re-enable the workflow and confirm the cron line is on the default branch.
check: gh workflow list --all --json name,state --jq '.[] | "\(.name) \(.state)"'
```output
ci active
nightly disabled_inactivity
```
== practice
Write a workflow that runs on pull requests touching `src/**` and can be started by hand with a `name` input that is echoed. Verify success: a docs-only pull request creates no run, a source change creates one, and the manual run prints the name you typed.
== real
Teams keep pull request feedback fast and cancel superseded runs with a concurrency group, while leaving `main` runs to finish so every merged commit has a result. Path filters are popular in monorepos and then collide with required checks. Cron times are spread away from the top of the hour, where delays are most common, and anything that must run on time is triggered by an external scheduler calling `workflow_dispatch`.
== takeaways
- `on:` filters decide whether a run exists at all; `if:` decides whether a job inside it runs.
- Manual and scheduled triggers need the file on the default branch.
- Branch and path filters must both match.
- Lint workflow files locally, since a wrong key is easy to miss in review.

> [!TIP] While developing a new workflow, temporarily add your feature branch to the `push` filter so you can iterate without merging, and remove it before review.
== quiz
? A workflow has `branches: [main]` and `paths: ["api/**"]` on push. A push to main changes only `web/`. What happens?
+ No run, because both filters must match
- A run, because the branch filter matched
- A run that fails at the checkout step
- A queued run waiting for a path change
= Branch and path filters are combined, and the path filter did not match.
? Why does a new `schedule` trigger on a feature branch never fire?
+ Scheduled runs are taken from the default branch
- Cron expressions require a self-hosted runner
- Feature branches cannot contain workflow files
- Schedules start only after a release is tagged
= GitHub reads scheduled workflows from the default branch only.
? A workflow uses `GITHUB_TOKEN` to push a commit and expects a second workflow on push. Nothing starts. Why?
+ Events made with that token do not trigger new runs
- The token cannot push commits to any repository
- Push events are delayed by about one full day
- The second workflow needs the same file name
= This is a loop guard.
? What is the effect of `cancel-in-progress: true` with a group based on the ref?
+ A new push cancels the older run for the same ref
- All runs in the repository are cancelled together
- New runs wait until every older run has finished
- Only failed runs on that ref are cancelled early
= The group is per ref, so only superseded runs on that branch or PR stop.
? A required check never reports on a documentation pull request. What is the likely reason?
+ A path filter skipped the whole required workflow
- The documentation branch has no commit history
- Required checks ignore pull requests from members
- The job finished too quickly to publish a result
= A workflow that never starts reports no status for the rule to see.

@@ github-actions-ci-zero-hero-m02-jobs-steps-and-actions
summary: Order jobs with needs, pass data between steps and jobs, and package repeated steps as a composite action.
minutes: 35
== overview
A run is made of **jobs**, and a job is made of **steps**. A job gets its own runner and therefore its own filesystem. Steps in a job run one after another on that machine and can see each other's files.

A step either runs shell commands with `run:` or calls an **action** with `uses:`. An action is reusable code from a repository: checking out source, installing a toolchain, publishing a result.

The split matters for speed and safety. Independent jobs run in parallel; dependent jobs wait. But every extra job pays for a fresh machine and another checkout, so splitting a two-minute build into five jobs can make it slower. Third-party actions save work and also run with your job's permissions, so each one is a dependency you are trusting.
== how
Jobs without `needs:` start in parallel. `needs:` builds a directed graph; if a needed job fails or is skipped, dependents are skipped unless their `if:` says otherwise, for example with `if: ${{ !cancelled() }}`.

Each `run:` step is a new shell process. A variable exported in one step is gone in the next. To pass values, append `name=value` to the files named by `$GITHUB_ENV` (later steps in the job) or `$GITHUB_OUTPUT` (referenced by step id). A job exposes values to other jobs only through its `outputs:`. Files move between jobs as **artifacts**.

The default Linux shell for `run` is `bash -e`. Setting `shell: bash` explicitly adds `-o pipefail`, which makes a failure inside a pipe fail the step.

| Data | Within one job | Across jobs |
|---|---|---|
| Value | `$GITHUB_OUTPUT`, `$GITHUB_ENV` | `outputs:` plus `needs` |
| Files | Workspace directory | `upload-artifact`, `download-artifact` |

> [!GOTCHA] `${{ }}` expressions are replaced in the script before the shell starts. Putting a pull request title directly inside `run:` lets its author execute commands. Pass it through `env:` and quote the variable.
== diagram flow | A three-job graph
lint :: starts at once
test :: starts at once, in parallel with lint
package :: needs lint and test
publish :: needs package and reads its version output
== walkthrough
The workflow computes a version in one job, passes it and a file to the next, and the composite action removes repeated setup. The last command reads only the failing log lines.
== example Outputs and artifacts across jobs
```yaml
on: push
jobs:
  package:
    runs-on: ubuntu-latest
    outputs:
      version: ${{ steps.meta.outputs.version }}
    steps:
      - uses: actions/checkout@v5
      - id: meta
        run: echo "version=1.4.${GITHUB_RUN_NUMBER}" >> "$GITHUB_OUTPUT"
      - run: tar czf app.tgz src/
      - uses: actions/upload-artifact@v6
        with:
          name: app
          path: app.tgz
  publish:
    needs: package
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v7
        with:
          name: app
      - run: echo "publishing $VERSION" && ls
        env:
          VERSION: ${{ needs.package.outputs.version }}
```
== example A composite action kept in the repository
Save this as `.github/actions/setup-app/action.yml` and call it with `uses: ./.github/actions/setup-app` after checkout.
```yaml
name: Set up app
inputs:
  python-version:
    default: "3.13"
runs:
  using: composite
  steps:
    - uses: actions/setup-python@v6
      with:
        python-version: ${{ inputs.python-version }}
    - run: pip install -r requirements.txt
      shell: bash
```
== example Read only the failed steps of a run
```bash
$ gh run view 9123456789 --log-failed
publish	Run echo "publishing $VERSION" && ls	2026-11-03T10:14:02Z publishing
publish	Run echo "publishing $VERSION" && ls	2026-11-03T10:14:02Z ##[error]Process completed with exit code 2.
```
== fail A value from another job is empty
cause: The producing job did not declare it under `outputs:`, or the consumer lacks `needs:` for that job, so the expression evaluates to an empty string without an error.
fix: Declare the job output from a step output and add the job to `needs`.
check: grep -nE 'needs:|outputs' .github/workflows/release.yml
```output
14:          VERSION: ${{ needs.package.outputs.version }}
```
== fail "Can't find 'action.yml', 'action.yaml' or 'Dockerfile'" for a local action
cause: The job did not check out the repository before `uses: ./...`, or the path is wrong.
fix: Put `actions/checkout` first and point at the directory containing `action.yml`.
check: ls .github/actions/setup-app
```output
action.yaml.bak
```
== fail Tests fail but the step is green
cause: The command was piped, for example into `tee`, and the default shell reports the exit status of the last command only.
fix: Set `shell: bash` on the step or add `set -o pipefail` as the first line.
check: bash -e -c 'false | tee /dev/null; echo "exit $?"'
```output
exit 0
```
== practice
Build two parallel jobs and a third that needs both, pass a value and a file into the third, then break one of the first two. Verify success: the third job prints the value and lists the file on a good run, and shows as skipped on the broken run.
== real
Teams start with one job and split it when a slow independent part, such as integration tests, delays fast feedback like linting. Repeated setup moves into composite actions so a toolchain upgrade is one change. Third-party actions are pinned to a full commit SHA and updated by a dependency bot, because a tag can be moved. Scripts longer than a few lines go into files that developers can run locally.
== takeaways
- Jobs are separate machines; steps in a job share one.
- Values cross jobs through `outputs` and `needs`, files through artifacts.
- Each `run` step is a new shell.
- Never interpolate untrusted event text into a script.

> [!TIP] Add `echo "### Result" >> "$GITHUB_STEP_SUMMARY"` with the key numbers of a job, so people see them on the run page without opening logs.
== quiz
? A step runs `export API_URL=...` and the next step finds it unset. Why?
+ Each run step starts a new shell process
- Exported variables are removed for safety
- The second step runs on a different runner
- Only secrets can be shared between steps
= Use `$GITHUB_ENV` to set it for later steps.
? Job B needs job A. A fails. What happens to B by default?
+ B is skipped
- B runs with empty outputs
- B waits until A is rerun
- B runs before A retries
= Dependents of a failed job are skipped unless their condition overrides it.
? How does a second job get a binary built by the first?
+ Upload it as an artifact and download it
- Write its path into the job's outputs
- Read it from the workspace directory
- Export its path through GITHUB_ENV
= The second job runs on a different machine.
? Which is the safe way to print a pull request title?
+ Set it in env and quote the variable in the script
- Put the expression inside single quotes in run
- Put the expression inside double quotes in run
- Put the expression in the step's name and reuse it
= Expressions are substituted before the shell parses, so quoting in the script cannot protect it.
? A composite action fails to load with a missing `shell` property. What is wrong?
+ A run step inside it does not declare its shell
- The calling job did not set a default shell
- Composite actions cannot run shell commands
- The runner image lacks the bash interpreter
= Composite run steps must state `shell:`.

@@ github-actions-ci-zero-hero-m03-runners-and-environments
summary: Choose hosted or self-hosted runners, gate deployments with environments and diagnose jobs that stay queued.
minutes: 35
== overview
A **runner** is the machine that executes a job. GitHub-hosted runners are fresh virtual machines created for one job and discarded. Self-hosted runners are machines you register and maintain.

An **environment** is a named deployment target such as `production`. It can require approval, delay a job, limit which branches may use it and hold its own secrets and variables.

Together they answer two questions: where does the code run, and what must be true before it may touch something important.

Self-hosting is justified by private network access, unusual hardware or large caches kept locally. It is a poor idea for public repositories, where a stranger's pull request can end up running code on your machine.
== how
The runner application keeps an outbound HTTPS connection to GitHub and waits for work; no inbound port is opened. A job states requirements in `runs-on`, either one label or a list. A self-hosted runner qualifies only if it has **all** listed labels. Hosted jobs have a six-hour execution limit.

A persistent self-hosted runner keeps its disk between jobs, including workspaces, tool caches and anything a job left behind. Registering it with `--ephemeral` makes it take one job and deregister, which pairs well with automated re-provisioning.

A job that names an `environment` does not start, and cannot read that environment's secrets, until its protection rules pass. Each such job also appears in the repository's deployment history.

| Protection rule | Effect |
|---|---|
| Required reviewers | A listed person or team approves |
| Wait timer | Delay before the job starts |
| Deployment branches and tags | Only matching refs may deploy |
| Environment secrets and variables | Visible only to jobs in it |

> [!GOTCHA] Naming an environment in a workflow creates it if it does not exist, with no protection rules. A typo such as `prodution` deploys without approval and without the production secrets.
== diagram layers | What a self-hosted job depends on
GitHub queue :: job waiting with its labels
Runner application :: polls and reports results
Host operating system :: tools, disk and network the job sees
Target network :: databases and clusters reachable from the host
== walkthrough
The commands register a one-job runner, check what GitHub believes about it, and the workflow sends a gated job to it.
== example Register an ephemeral runner
The registration token comes from the repository's runner settings and expires after an hour.
```bash
$ ./config.sh --url https://github.com/acme/api --token AAAAEXAMPLETOKEN --labels gpu --ephemeral --unattended
...
√ Runner successfully added
√ Runner connection is good
...
√ Settings Saved.
$ ./run.sh
√ Connected to GitHub
...
2026-11-03 09:00:12Z: Listening for Jobs
```
== example See which runners can take work
```bash
$ gh api repos/acme/api/actions/runners \
    --jq '.runners[] | "\(.name) \(.status) busy=\(.busy) \([.labels[].name] | join(","))"'
gpu-01 online busy=false self-hosted,Linux,X64,gpu
gpu-02 offline busy=false self-hosted,Linux,X64,gpu
```
== example A gated job on that runner
```yaml
jobs:
  train-and-publish:
    runs-on: [self-hosted, linux, gpu]
    environment:
      name: production
      url: https://models.example.com
    timeout-minutes: 90
    steps:
      - uses: actions/checkout@v5
      - run: nvidia-smi --query-gpu=name --format=csv,noheader
      - run: ./scripts/publish.sh
        env:
          REGISTRY: ${{ vars.REGISTRY }}
```
== fail Job stays at "Waiting for a runner to pick up this job"
cause: No online runner carries every label in `runs-on`, the runner is in a group the repository cannot use, or all matches are busy.
fix: Compare labels, start the runner service, or grant the repository access to the runner group.
check: gh api repos/acme/api/actions/runners --jq '[.runners[] | select(.status=="online")] | length'
```output
0
```
== fail A job passes alone and fails after another job on the same runner
cause: A persistent runner kept files, containers or listening processes from the earlier job.
fix: Use ephemeral runners, or clean state at the start of the job and use unique names and ports.
check: docker ps --format '{{.Names}} {{.Ports}}'
```output
test-db 0.0.0.0:5432->5432/tcp
```
== fail Deploy from a feature branch is rejected by the environment
cause: The environment restricts deployment branches and the ref does not match, so the job fails before its first step.
fix: Deploy from an allowed branch or tag, or change the rule deliberately if this branch should be permitted.
check: gh api repos/acme/api/environments/production --jq '.deployment_branch_policy'
```output
{"custom_branch_policies":false,"protected_branches":true}
```
== practice
Create a `staging` environment with a required reviewer and a variable `TARGET`, and a job that echoes it. Verify success: the run pauses for review, the log shows the value only after approval, and a job without `environment:` prints it empty.
== real
Teams run most work on hosted runners and keep a small self-hosted pool for jobs that need the private network, placed in a runner group limited to named repositories. Pools are scaled automatically, often with Actions Runner Controller on Kubernetes, with one job per pod. Approval rules are kept for production only; approving every staging deploy trains people to click without reading.
== takeaways
- Hosted runners are clean each time; persistent self-hosted runners are not.
- A self-hosted runner needs all the labels a job lists.
- Environment rules and secrets apply only to jobs that name the environment exactly.
- Do not attach self-hosted runners to public repositories that accept outside pull requests.

> [!TIP] Set `timeout-minutes` on jobs that use your own hardware, so one hung process does not hold the only GPU for hours.
== quiz
? A job requires `[self-hosted, linux, gpu]` and the only online runner lacks `gpu`. What happens?
+ The job stays queued until a matching runner appears
- The job runs on that runner and skips GPU commands
- The job moves automatically to a hosted runner
- The job runs on any runner with the linux label
= All labels must match.
? Why is a persistent runner a risk for untrusted pull requests?
+ Code can leave changes that affect later trusted jobs
- Persistent runners cannot check out pull requests
- Hosted secrets are printed on persistent runners
- Pull requests delete the runner's registration
= State survives between jobs.
? A deploy ran without approval, and the workflow says `environment: prod` while the protected one is `production`. Why?
+ A new unprotected environment named prod was used
- Approval rules expire after a short period of use
- Short environment names disable protection rules
- The reviewer approved in advance for all runs
= Referencing an unknown environment creates it.
? When can a job read a production environment secret?
+ After it names the environment and passes its rules
- As soon as the workflow run has been created
- In any job of a workflow that uses production once
- Only when it runs on a self-hosted runner
= Secrets are released to the specific gated job.
? What does registering a runner as ephemeral change?
+ It accepts a single job and is then removed
- It runs jobs without needing any labels
- It stores no logs for any job it executes
- It connects inbound instead of outbound
= One job per registration gives a clean slate when the host is also rebuilt.

@@ github-actions-ci-zero-hero-m04-secrets-and-oidc-to-cloud
summary: Scope secrets and token permissions tightly, replace stored cloud keys with OIDC and fix trust policy mismatches.
minutes: 40
== overview
Pipelines need to prove who they are to registries, clouds and APIs. A **secret** is a stored value GitHub injects into a job. **OIDC** removes the stored value: the job asks GitHub for a signed statement of which repository and ref it is, and the cloud provider exchanges it for credentials that expire.

A stored cloud key is valid from anywhere until someone rotates it, and leaks through logs, forks and laptops. A short-lived credential issued only to a named repository and environment is far less useful to steal.

OIDC does not help when the target cannot validate tokens, such as a legacy API with a fixed key. There, keep a secret in an environment, limit its permissions and rotate it.
== how
Secrets exist at organisation, repository and environment level; on a name clash the most specific wins. They are passed to a step only when you reference them, and known values are replaced with `***` in logs. Masking is string matching, so an encoded or split secret is not masked. Workflows triggered by pull requests from forks do not receive secrets.

Every job also gets a `GITHUB_TOKEN` whose rights are set by `permissions:`. Once you list any permission, unlisted ones become `none`.

For OIDC the job needs `id-token: write`. The token's `sub` claim names the repository plus the environment, or the ref, or `pull_request`. Repositories created after 15 July 2026 include numeric ids, as in `repo:acme@123/api@456:...`; older ones keep `repo:acme/api:...` unless they opt in.

| Job context | End of `sub` |
|---|---|
| Names an environment | `:environment:production` |
| Push to a branch | `:ref:refs/heads/main` |
| Pull request, no environment | `:pull_request` |

> [!GOTCHA] Adding `environment:` to a job changes its `sub` from the branch form to the environment form, and a trust policy written for the branch stops matching.
== diagram flow | Exchanging a job identity for cloud credentials
Job :: asks GitHub for an ID token with an audience
GitHub :: signs claims about repository and context
Cloud :: verifies signature, audience and subject
Temporary credentials :: returned for the trusted role
Deploy step :: uses them until they expire
== walkthrough
The workflow requests only what it needs and assumes a role. The second example decodes the claims, which is the quickest way to debug a rejected exchange.
== example Least privilege and an assumed role
```yaml
permissions:
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v5
      - uses: aws-actions/configure-aws-credentials@v5
        with:
          role-to-assume: ${{ vars.DEPLOY_ROLE_ARN }}
          aws-region: eu-west-1
      - run: aws sts get-caller-identity --query Arn --output text
```
== example Print the claims the cloud will see
Run this inside a job with `id-token: write`. Print only the claims, never the token.
```bash
$ curl -s -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
    "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=sts.amazonaws.com" \
    | jq -r .value | cut -d. -f2 | tr '_-' '/+' | base64 -d 2>/dev/null | jq '{sub, aud}'
{
  "sub": "repo:acme/api:environment:production",
  "aud": "sts.amazonaws.com"
}
```
== example List which secrets a production job can receive
Values are never shown, only names and dates.
```bash
$ gh secret list --env production
NAME            UPDATED
PAGER_API_KEY   about 2 months ago
```
== fail "Could not load credentials from any providers"
cause: The job has no `id-token: write` permission, so no ID token can be requested.
fix: Add the permission to the job; remember that a `permissions` block at job level replaces the workflow's.
check: echo "${ACTIONS_ID_TOKEN_REQUEST_URL:-no token endpoint}"
```output
no token endpoint
```
== fail "Not authorized to perform sts:AssumeRoleWithWebIdentity"
cause: The role trust policy's `sub` or `aud` condition does not match the token, for example a branch condition on a job that now uses an environment, or the name form on a repository that issues ids.
fix: Print the claims and write the condition to match them exactly; avoid wildcards that admit other repositories.
check: aws iam get-role --role-name api-deploy --query 'Role.AssumeRolePolicyDocument.Statement[0].Condition'
```output
{
    "StringEquals": {
        "token.actions.githubusercontent.com:sub": "repo:acme/api:ref:refs/heads/main"
    }
}
```
== fail A secret is empty on a contributor's pull request
cause: Secrets are withheld from workflows started by forks.
fix: Keep the pull request job free of secrets and run the part that needs them after merge. Do not switch to `pull_request_target` and check out the fork's code.
check: gh pr view 52 --json isCrossRepository --jq .isCrossRepository
```output
true
```
== practice
Configure an OIDC trust for one test repository and one environment with read-only rights. Verify success: the job in that environment prints the role ARN, and the same steps in a job without the environment are refused.
== real
Teams create one role per repository and environment, so a compromised pipeline reaches only its own resources. Trust policies are generated from code, because hand-edited wildcards such as `repo:acme/*` quietly grant every repository in the organisation. The default `GITHUB_TOKEN` permission is set to read-only and jobs ask for more. Remaining static secrets get an owner and a rotation date.
== takeaways
- Masked logs are a safety net, not protection against a malicious step.
- Listing any permission sets all others to none.
- The `sub` claim changes with environment, branch and pull request context.
- Debug OIDC by reading claims, then align the trust policy.

> [!TIP] When renaming a repository or an environment, update the cloud trust policy in the same change window; the next deploy will present a different subject.
== quiz
? What must a job have to request an OIDC token?
+ The id-token write permission
- A stored cloud access key
- A self-hosted runner label
- A secret named OIDC_TOKEN
= Without that permission the token endpoint is not provided.
? A trust policy expects the `main` branch subject. After adding `environment: production` deploys are refused. Why?
+ The subject now names the environment, not the branch
- Environments disable OIDC for protected deployments
- The role expires when a new environment is created
- The audience claim is removed for environment jobs
= The environment form replaces the ref form.
? A job sets `permissions: {packages: write}` only. Checkout of a private repository fails. Why?
+ The contents permission became none
- Package write access blocks any reads
- Checkout needs the id-token permission
- Private repositories need a fork token
= Unlisted permissions are set to none.
? A script prints a secret base64 encoded. What appears in the log?
+ The encoded text, which can be decoded back
- Three asterisks, as for the original value
- Nothing, since the line is dropped entirely
- An error that stops the job before printing
= Masking matches known strings only.
? Which trust condition is appropriate for a production role?
+ An exact subject for one repository and environment
- Any repository that belongs to the organisation
- Any subject with the expected audience value
- Any branch of any repository named like the app
= Narrow conditions keep other workflows from assuming the role.

@@ github-actions-ci-zero-hero-m05-matrix-builds-and-caching
summary: Fan one job out across versions and platforms, generate matrices dynamically and get real speed from caches.
minutes: 35
== overview
A **matrix** turns one job definition into many, one for each combination of values such as Python version and operating system. A **cache** saves downloaded dependencies from one run for the next.

The first answers "does it work everywhere we claim", the second "why are we downloading the same packages all day".

Both have costs. Three versions on three systems is nine jobs for every push, and minutes on some platforms are priced higher than Linux. Restoring a very large cache can take longer than a clean install. Test the combinations users run, and measure a cache before keeping it.
== how
The `strategy.matrix` keys are multiplied together. `exclude` removes combinations; `include` adds fields to matching ones or appends new ones. A matrix may produce at most 256 jobs in a run. `fail-fast`, on by default, cancels the remaining matrix jobs when one fails; `max-parallel` limits how many run at once. The matrix can come from JSON produced by an earlier job through `fromJSON`.

A cache is an archive stored under a **key**. Restore looks for the exact key, then prefixes in `restore-keys`. It is saved at the end of a successful job when the exact key was not found, and an existing key is never overwritten. A run can read caches from its own branch, the base branch of a pull request and the default branch, not from sibling branches. Unused entries are removed after seven days, and a repository has a 10 GB default limit.

| Output of the cache step | Meaning |
|---|---|
| `cache-hit` is `true` | Exact key restored |
| `cache-hit` is `false` | Restored from a restore key |
| `cache-hit` is empty | Nothing restored |

> [!GOTCHA] A key without the operating system and runtime version can restore binaries compiled for another platform, which fails in confusing ways far from the cache step.
== diagram flow | A dynamic matrix
plan job :: finds which packages changed
JSON output :: list of packages
fromJSON :: becomes the matrix
test jobs :: one per package in parallel
gate job :: single result for branch protection
== walkthrough
The workflow computes its matrix, tests each entry with a cache and reduces everything to one required check. The commands inspect the stored caches.
== example Dynamic matrix with one stable check
```yaml
on: pull_request
jobs:
  plan:
    runs-on: ubuntu-latest
    outputs:
      packages: ${{ steps.list.outputs.packages }}
    steps:
      - uses: actions/checkout@v5
      - id: list
        run: echo "packages=$(ls packages | jq -Rsc 'split("\n")[:-1]')" >> "$GITHUB_OUTPUT"
  test:
    needs: plan
    strategy:
      fail-fast: false
      max-parallel: 4
      matrix:
        package: ${{ fromJSON(needs.plan.outputs.packages) }}
        python: ["3.12", "3.13"]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: ${{ matrix.python }}
          cache: pip
      - run: pip install -e "packages/${{ matrix.package }}[test]" && pytest "packages/${{ matrix.package }}"
  result:
    needs: test
    if: always()
    runs-on: ubuntu-latest
    steps:
      - run: test "${{ needs.test.result }}" = "success"
```
== example Check the JSON a plan step will produce
```bash
$ ls packages | jq -Rsc 'split("\n")[:-1]'
["billing","ledger","money"]
```
== example See what is using the cache quota
```bash
$ gh cache list --limit 3 --sort size_in_bytes --json key,sizeInBytes,ref \
    --jq '.[] | "\(.sizeInBytes/1048576|floor)MB \(.ref) \(.key)"'
1840MB refs/heads/main setup-python-Linux-x64-...
1822MB refs/pull/88/merge setup-python-Linux-x64-...
410MB refs/heads/main npm-Linux-3f9c...
```
== fail One failing version hides the results of the others
cause: `fail-fast` is on by default and cancelled the remaining jobs.
fix: Set `fail-fast: false` when you need the full picture.
check: gh run view 9123456789 --json jobs --jq '.jobs[] | "\(.name) \(.conclusion)"'
```output
test (ledger, 3.12) failure
test (ledger, 3.13) cancelled
test (billing, 3.12) cancelled
```
== fail The cache never hits on pull requests
cause: The key was only ever saved by sibling branches, which other branches cannot read.
fix: Run the same job on pushes to the default branch so it creates a cache every pull request can restore.
check: gh cache list --ref refs/heads/main --json key --jq length
```output
0
```
== fail The plan job succeeds but the matrix fails to evaluate
cause: The output is not valid JSON, or the list is empty, which is an error for a matrix.
fix: Emit compact JSON on one line and skip the test job when the list is `[]`.
check: ls packages 2>/dev/null | jq -Rsc 'split("\n")[:-1]'
```output
[]
```
== practice
Matrix a small test over two runtime versions with one excluded combination and dependency caching. Verify success: the expected number of jobs appears, the second run reports a cache restore and is faster, and changing the lock file produces a new cache key.
== real
Teams run a narrow matrix on pull requests and the full one on `main` or nightly. A single aggregate job is made the required check, so adding a version does not mean editing branch rules. Large repositories watch cache churn: many pull requests each saving gigabytes push out the default branch cache that everyone depends on, and builds slow down for no visible reason.
== takeaways
- Matrices multiply quickly; choose combinations that matter.
- A cache is saved once per key and only from a successful job.
- Branch scoping means the default branch seeds caches for everyone.
- Use one aggregate job as the required check for a dynamic matrix.

> [!TIP] Print `matrix` in the job name, such as `name: test ${{ matrix.package }} on ${{ matrix.python }}`, so a red square tells you which combination failed.
== quiz
? How many jobs does a matrix of 3 versions and 2 systems with one exclusion create?
+ Five
- Six
- Seven
- Four
= Three times two is six, minus the excluded combination.
? A cache with the exact key exists, but the directory changed during the job. What is saved?
+ Nothing, because an existing key is not overwritten
- The new directory replaces the stored archive
- A second copy is stored with the same key
- Only the changed files are added to the archive
= Change the key to store new content.
? Why can a pull request not use a cache made on another feature branch?
+ Cache access is limited to own, base and default branches
- Caches are deleted as soon as a run has finished
- Feature branches are not allowed to create caches
- Each cache can be restored only a single time
= Scoping prevents one branch from feeding files to an unrelated one.
? Why does the `result` job use `if: always()` and test the result?
+ So the required check fails instead of being skipped
- So the matrix jobs are retried until they all pass
- So the cache is saved even after a failed test run
- So the plan job runs after the test jobs complete
= A skipped required job can be treated as passing, so the gate must evaluate explicitly.
? What does `cache-hit` set to `false` indicate?
+ A partial restore from a restore key
- No matching archive was found at all
- The archive was found but is corrupted
- The cache action did not run in the job
= An exact match reports true; a prefix match reports false.

@@ github-actions-ci-zero-hero-m06-reusable-workflows
summary: Share whole pipelines across repositories with workflow_call, version them safely and understand what the caller passes in.
minutes: 35
== overview
A **reusable workflow** is a workflow that other workflows call as a job. The caller supplies inputs and secrets; the called file defines runners, jobs and steps. One organisation can then describe "how we build a service" once.

The alternative, copying the YAML into every repository, means fifty files drift apart and a security fix needs fifty pull requests.

Reuse is not free. A badly designed shared workflow with thirty switches is harder to understand than the copies it replaced. If you only need to share a few steps inside a job, a composite action is smaller and more flexible.
== how
The called file declares `on: workflow_call` with typed `inputs`, named `secrets` and `outputs`. A caller references it in `jobs.<id>.uses`, with `./.github/workflows/x.yml` for the same commit or `owner/repo/.github/workflows/x.yml@ref` for another repository.

The `github` context in the called workflow belongs to the caller, so checkout fetches the caller's code. The caller's workflow-level `env` is not passed in. Permissions can be kept or reduced along the chain, never raised. `secrets: inherit` forwards all secrets within the same organisation or enterprise. Calls can be nested up to ten levels, counting the top-level workflow, with at most 50 unique workflows per run.

| | Reusable workflow | Composite action |
|---|---|---|
| Unit | One or more jobs | Steps in a job |
| Chooses runner | Yes | No |
| Secrets | Declared or inherited | Passed as inputs |
| Logs | Each step visible | Grouped under one step |

> [!GOTCHA] Referencing `@main` means a commit to the shared repository changes every caller's pipeline immediately, including release pipelines nobody touched.
== diagram map | Who provides what | Called workflow
Caller repository :: source code and event context
Inputs :: typed values such as service name
Secrets :: passed by name or inherited
Shared repository :: job definitions at a chosen ref
Outputs :: results returned to the caller
== walkthrough
The shared file builds and reports an image reference. The caller uses it and deploys with the returned value, and the last command checks which commit a version tag means.
== example The shared workflow
```yaml
on:
  workflow_call:
    inputs:
      service:
        required: true
        type: string
    secrets:
      registry_token:
        required: true
    outputs:
      image:
        value: ${{ jobs.build.outputs.image }}

jobs:
  build:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    outputs:
      image: ${{ steps.ref.outputs.image }}
    steps:
      - uses: actions/checkout@v5
      - id: ref
        run: echo "image=registry.example.com/$SERVICE:$GITHUB_SHA" >> "$GITHUB_OUTPUT"
        env:
          SERVICE: ${{ inputs.service }}
      - run: ./scripts/build-and-push.sh "$IMAGE"
        env:
          IMAGE: ${{ steps.ref.outputs.image }}
          TOKEN: ${{ secrets.registry_token }}
```
== example The caller
```yaml
on:
  push:
    branches: [main]
jobs:
  build:
    uses: acme/pipelines/.github/workflows/build.yml@v2
    with:
      service: billing
    secrets:
      registry_token: ${{ secrets.REGISTRY_TOKEN }}
  announce:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo "Built $IMAGE"
        env:
          IMAGE: ${{ needs.build.outputs.image }}
```
== example Find the commit behind the version tag
```bash
$ git ls-remote --tags https://github.com/acme/pipelines 'v2*'
1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b	refs/tags/v2
1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b	refs/tags/v2.3.1
```
== fail "The workflow is requesting 'id-token: write', but is only allowed 'id-token: none'"
cause: The called workflow asks for a permission that the calling job did not grant.
fix: Add `permissions:` with `id-token: write` to the calling job; the called file cannot raise its own rights.
check: grep -A4 'permissions' .github/workflows/release.yml
```output
permissions:
  contents: read
```
== fail The called workflow cannot be found
cause: The ref does not exist, the path is not under `.github/workflows/`, or the shared private repository does not allow access from the caller.
fix: Correct the reference, and in the shared repository's Actions settings allow access from repositories in the organisation.
check: gh api repos/acme/pipelines/actions/permissions/access --jq .access_level
```output
none
```
== fail A variable set in the caller's env is empty inside the shared workflow
cause: Workflow-level `env` does not cross the call boundary.
fix: Pass the value as an input, or read a configuration variable through `vars`.
check: grep -n 'env\.' .github/workflows/build.yml
```output
21:      - run: ./scripts/build-and-push.sh "${{ env.REGISTRY }}"
```
== practice
Create a shared workflow with one required input and one output, call it from a second file, then tag it `v1`. Verify success: the caller prints the output, omitting the input fails before any runner starts, and a later change on the default branch does not affect a caller pinned to `v1`.
== real
A platform team owns the shared repository, releases it with semantic versions and announces breaking changes with a new major tag. Callers in regulated areas pin a full SHA and let a bot raise updates. The shared repository has its own tests: a sample service that calls the workflow from the branch under review. Escape hatches stay few; a team with unusual needs writes its own jobs beside the call.
== takeaways
- A reusable workflow is called as a job; a composite action as a step.
- Permissions can only shrink down the chain.
- Caller `env` does not travel; inputs do.
- Version shared pipelines and never point production callers at a moving branch.

> [!TIP] Have the shared workflow write its own release number to the step summary, so a failed run in any caller shows which version of the pipeline it used.
== quiz
? Which is the right tool to share three setup steps that run inside an existing job?
+ A composite action
- A reusable workflow
- A second repository
- A matrix strategy
= Composite actions add steps to the current job.
? The shared workflow runs `actions/checkout` with no options. Whose code is fetched?
+ The caller repository's code
- The shared repository's code
- The default organisation repository
- No code until a path is given
= The github context is the caller's.
? A release pipeline broke overnight with no commit in its repository. It uses `@main` of a shared workflow. What happened?
+ A change to the shared branch altered the pipeline
- The reference expired after a day of inactivity
- The caller lost its permission to run workflows
- Reusable workflows rebuild their runners weekly
= A branch reference follows every new commit.
? The called file needs to write packages but the caller grants read only. What is the result?
+ The call is rejected for requesting more than allowed
- The called file silently gains the write permission
- The package step is skipped and the run succeeds
- The caller's permission is raised for that one job
= Callee permissions cannot exceed the caller's.
? How should the shared workflow receive the service name?
+ As a declared input
- From the caller's env block
- From a file in the shared repository
- From a secret named after the service
= Inputs are the explicit interface.

@@ github-actions-ci-zero-hero-m07-container-and-service-jobs
summary: Run jobs inside containers, attach databases as service containers and fix the networking mistakes that follow.
minutes: 40
== overview
A job can run **inside a container** you choose, so every step sees the same compiler and system libraries as production. It can also start **service containers**, such as PostgreSQL or Redis, that live for the duration of the job.

This replaces a shared test database that every branch writes to, and long install steps that differ slightly between the runner and a developer's machine.

Service containers are for short-lived test dependencies, not for data you want to keep or for realistic performance numbers. If your tests need a complex multi-container topology with shared volumes and ordering, running Docker Compose in a step is clearer than stretching `services:`.
== how
Before the first step, the runner creates a Docker network, pulls the images, starts the services and then the job container. This needs a Linux runner with Docker.

Networking depends on where the job runs. In a **container job**, services are reached by their label as a host name, on the container's normal port. In a job that runs **directly on the runner**, services are reached on `localhost`, and only through ports you publish with `ports:`.

`options:` passes flags to `docker create`. With a health command, the runner waits for the service to report healthy before starting steps. Without one, steps may start while the database is still initialising.

| Job runs | Host name for service `db` | Port needs publishing |
|---|---|---|
| In a container | `db` | No |
| On the runner | `localhost` | Yes |

> [!GOTCHA] `env:` on a service configures that service only. The test step needs its own connection settings, and a mismatch shows up as an authentication error rather than a missing variable.
== diagram map | Network of a container job | Job network
Job container :: runs checkout and test steps
db service :: PostgreSQL reachable as db
cache service :: Redis reachable as cache
Runner host :: owns Docker and the workspace
== walkthrough
The workflow tests inside a Python image against PostgreSQL. The local commands reproduce the health check and show the two connection errors you meet most.
== example A container job with a healthy database
```yaml
on: pull_request
jobs:
  integration:
    runs-on: ubuntu-latest
    container: python:3.13-slim
    services:
      db:
        image: postgres:17
        env:
          POSTGRES_PASSWORD: ci-only
          POSTGRES_DB: app_test
        options: >-
          --health-cmd "pg_isready -U postgres -d app_test"
          --health-interval 5s
          --health-timeout 3s
          --health-retries 12
    env:
      DATABASE_URL: postgresql://postgres:ci-only@db:5432/app_test
    steps:
      - uses: actions/checkout@v5
      - run: pip install -r requirements-test.txt
      - run: pytest tests/integration
```
== example Reproduce the readiness check locally
```bash
$ docker run -d --name db -e POSTGRES_PASSWORD=ci-only -e POSTGRES_DB=app_test postgres:17
3f2c9b1e0a7d...
$ docker exec db pg_isready -U postgres -d app_test
/var/run/postgresql:5432 - no response
$ sleep 5; docker exec db pg_isready -U postgres -d app_test
/var/run/postgresql:5432 - accepting connections
```
== example The same database for a job on the runner
Publish the port and connect to localhost.
```yaml
jobs:
  integration:
    runs-on: ubuntu-latest
    services:
      db:
        image: postgres:17
        env:
          POSTGRES_PASSWORD: ci-only
        ports:
          - 5432:5432
        options: --health-cmd pg_isready --health-interval 5s --health-retries 12
    steps:
      - run: psql -h localhost -U postgres -c 'select 1'
        env:
          PGPASSWORD: ci-only
```
== fail Container job gets "connection to server at "localhost" (127.0.0.1), port 5432 failed: Connection refused"
cause: Inside a job container, `localhost` is that container, not the database.
fix: Use the service label as the host name.
check: getent hosts db
```output
172.18.0.2      db
```
== fail Job on the runner reports it could not translate host name "db"
cause: A job on the host is not attached to the service network, so the label does not resolve.
fix: Add `ports:` to the service and connect to `localhost`.
check: getent hosts db || echo "db does not resolve"
```output
db does not resolve
```
== fail Tests fail only sometimes with "the database system is starting up"
cause: No health check is defined, so steps race the database's initialisation.
fix: Add a health command with enough retries for the slowest start.
check: grep -n 'health-cmd' .github/workflows/integration.yml || echo "no health check"
```output
no health check
```
== practice
Run one test against a PostgreSQL service in a container job, then convert it to a runner job. Verify success: both pass, and the first uses `db` while the second uses `localhost`. Remove the health options and rerun a few times to see the race.
== real
Teams pin the database to the same major version as production, and often the exact digest, so an image update does not change test behaviour unannounced. Migrations run as a step before tests, which also exercises them on an empty database. Larger suites build their own job image with dependencies preinstalled; it must then be rebuilt and scanned on a schedule, or CI quietly runs on old packages.
== takeaways
- Container jobs reach services by label; runner jobs by published port on localhost.
- A health check is what makes steps wait.
- Service configuration and client configuration are separate and must agree.
- Test credentials in the YAML are acceptable only for throwaway databases.

> [!TIP] When a service misbehaves, open the "Initialize containers" section of the job log, which shows the image pull, the start command and the health polling.
== quiz
? In a container job, how do you reach a service labelled `cache`?
+ By the host name cache
- By localhost and a random port
- By the runner's public address
- By the image name of the service
= Labels become DNS names on the job network.
? A runner job cannot connect to `localhost:6379` although the Redis service is healthy. What is missing?
+ A ports mapping on the service
- A container key on the job
- A needs entry for the service
- A secret holding the Redis host
= Without publishing, the port is not open on the host.
? What does the health command change?
+ Steps wait until the service reports healthy
- The service restarts when a test step fails
- The job gets a larger runner automatically
- The database keeps its data between runs
= It gates step execution on readiness.
? Why does a test fail with a password error although `POSTGRES_PASSWORD` is set on the service?
+ The test step's connection string uses a different value
- Service variables are masked and arrive as asterisks
- PostgreSQL ignores passwords in service containers
- The health check resets the password on each poll
= Client settings are configured separately.
? Which job cannot use `services:`?
+ A job on a Windows runner
- A job on an Ubuntu runner
- A job that runs in a container
- A job that uses a matrix
= Service containers require a Linux runner with Docker.

@@ github-actions-ci-zero-hero-m08-security-scanning-in-ci
summary: Add code and dependency scanning to pull requests and harden the workflows themselves against injection and tampered actions.
minutes: 40
== overview
CI has two security jobs. It should **check the code** you are about to merge, and it must **not become the weak point**, since a workflow holds tokens and publishes what users run.

For the code: static analysis such as CodeQL, a review of newly added dependencies, and secret detection. For the pipeline: narrow permissions, pinned actions, no untrusted text in scripts and care with triggers that run with secrets.

A scan that nobody reads changes nothing. Decide who handles findings and which ones block a merge before turning tools on, and do not expect any scanner to find a broken authorisation rule in your business logic.
== how
CodeQL builds a database from the source and runs queries over how data flows through it; results are uploaded as code scanning alerts and shown on the pull request. Dependency review compares the dependency graph of the base and head and fails when the change introduces a vulnerable package. Both features are free for public repositories; private repositories need the corresponding paid security products.

Pipeline attacks usually use one of three doors: an action tag that was moved to malicious code, as happened to `tj-actions/changed-files` in 2025; a `pull_request_target` workflow that checks out and runs a fork's code with secrets available; or an expression that pastes attacker-controlled text into a shell script.

| Risk | Defence |
|---|---|
| Moved action tag | Pin to a full commit SHA |
| Script injection | Pass through `env`, quote |
| Fork code with secrets | Use `pull_request` for builds |
| Over-powerful token | `permissions:` per job |

> [!GOTCHA] Pinning an action to a SHA does not pin what that action downloads at run time, such as a tool fetched with `latest`.
== diagram layers | Checks on one pull request
Workflow lint :: the pipeline definition itself
Secret detection :: values that must not be committed
Dependency review :: newly added vulnerable packages
Static analysis :: dangerous data flows in code
Merge rule :: required checks block the merge
== walkthrough
The workflow runs both code checks with the permissions they need. The commands audit the workflow files and turn a tag into a SHA for pinning.
== example Code scanning and dependency review
```yaml
on: pull_request
permissions:
  contents: read

jobs:
  codeql:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v5
      - uses: github/codeql-action/init@v4
        with:
          languages: python
      - uses: github/codeql-action/analyze@v4
  dependencies:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/dependency-review-action@v4
        with:
          fail-on-severity: high
```
== example Audit the workflows for injection
`zizmor` is a static analyser for GitHub Actions files.
```bash
$ zizmor .github/workflows/
error[template-injection]: code injection via template expansion
  --> .github/workflows/triage.yml:11:24
...
error[unpinned-uses]: unpinned action reference
...
```
== example Resolve a release tag to the commit to pin
If the tag is annotated, use the line ending in `^{}`.
```bash
$ git ls-remote https://github.com/actions/checkout 'refs/tags/v5' 'refs/tags/v5^{}'
08c6903cd8c0fde910a37f88322edcfb5dd907a8	refs/tags/v5
```
== fail CodeQL upload ends with "Resource not accessible by integration"
cause: The job token lacks `security-events: write`, or the run comes from a fork or bot with a read-only token.
fix: Grant the permission on the analysis job and use the `pull_request` trigger that code scanning supports.
check: grep -B1 -A3 'permissions' .github/workflows/scan.yml
```output
permissions:
  contents: read
```
== fail A pull request title executes commands in the runner
cause: The script contains `${{ github.event.pull_request.title }}`, substituted before the shell parses it.
fix: Assign the expression to an `env` entry and use `"$TITLE"`; rotate any secret that job could read.
check: grep -rnE 'run:.*\$\{\{ *github\.event' .github/workflows/
```output
.github/workflows/triage.yml:11:      - run: echo "${{ github.event.pull_request.title }}"
```
== fail Dependency review fails with a message that the dependency graph is not enabled
cause: The repository does not have the dependency graph, or the plan does not include the feature for private repositories.
fix: Enable the graph in the security settings, or use a scanner that reads the lock files directly.
check: gh api repos/acme/api --jq '{visibility, security: .security_and_analysis}'
```output
{"security":{"advanced_security":{"status":"disabled"}},"visibility":"private"}
```
== practice
On a test repository, add a workflow with an injectable `run` line, find it with `zizmor` or `grep`, and fix it with `env`. Verify success: a pull request titled `$(id)` prints the literal characters and the audit reports no injection.
== real
Teams start in report-only mode, clear or dismiss the existing alerts with written reasons, then make new high-severity findings block. Action updates come as bot pull requests that change the SHA, which gives a place to read the release notes. After a compromised action is announced, the questions are which runs used it and what secrets those jobs held, so keeping job permissions narrow pays off then.
== takeaways
- Scan the change and harden the pipeline; neither replaces the other.
- A full commit SHA is the only reference that cannot be moved.
- Never run fork code in a context that has secrets.
- Findings need an owner and a blocking rule.

> [!TIP] Put the release version in a comment after each pinned SHA, such as `# v5.0.0`, so reviewers can see what an update changes.
== quiz
? Which reference to a third-party action cannot later point to different code?
+ A full length commit SHA
- A major version tag
- A release branch name
- An exact semantic tag
= Tags and branches can be moved.
? Why is `pull_request_target` plus checkout of the fork's head dangerous?
+ Untrusted code runs with the base repository's rights
- The workflow cannot read any file from the fork
- Scans are skipped whenever the trigger is used
- The fork receives write access to the runner image
= That trigger has access to secrets and a stronger token.
? What fixes injection through an issue title?
+ Reference an environment variable in the script
- Wrap the expression in double quotes in run
- Limit the title to fifty characters in settings
- Run the same script on a self-hosted runner
= The value then reaches the shell as data.
? Which check answers "does this pull request add a vulnerable library"?
+ Dependency review
- Static code analysis
- Secret detection
- Workflow linting
= It compares dependencies between base and head.
? A compromised action ran in a job with `contents: read` and no secrets. Why does that matter?
+ There was little for the malicious code to take or change
- Malicious actions are inactive without write access
- Read-only jobs never download any third-party code
- The runner is kept and can be inspected for a week
= Narrow permissions limit the damage, though the incident still needs review.

@@ github-actions-ci-zero-hero-m09-deployment-strategies
summary: Deploy with rolling, blue-green and canary patterns from Actions, serialise releases and roll back on a failed check.
minutes: 40
== overview
A deployment strategy decides how users move from the old version to the new one. **Rolling** replaces instances gradually. **Blue-green** runs both and switches traffic at once. **Canary** sends a small share of traffic to the new version and watches before continuing.

The goal is to limit how many users a bad release reaches and how long it takes to return.

Each step up costs something: blue-green needs double capacity for a while, canary needs traffic splitting and metrics good enough to judge. All of them assume old and new versions can run side by side against the same database. If a change breaks that, no strategy rescues it.
== how
Actions provides the order and the gates; the platform performs the traffic movement. A typical pipeline builds an image once, deploys it, runs a health check and either continues or reverses.

`concurrency` stops two releases to one target from interleaving. For deployments keep `cancel-in-progress: false`, so a running release is not killed halfway. By default one run per group can wait, and a newer waiting run replaces the older waiting one.

A step with `if: failure()` runs only when an earlier step failed, which is where an automatic rollback belongs.

| Strategy | Extra capacity | Rollback | Blast radius |
|---|---|---|---|
| Rolling | Small | Roll the old version back | Grows as pods change |
| Blue-green | A full copy | Switch traffic back | Everyone after switch |
| Canary | Small | Remove the canary | The canary share |

> [!GOTCHA] `kubectl apply` returns as soon as the API accepts the object. Without waiting on `kubectl rollout status`, a job is green while the new pods are crash looping.
== diagram flow | Blue-green release from a workflow
Build :: image tagged with the commit SHA
Deploy green :: new version beside the live one
Verify :: health check against green only
Switch :: service selector moves to green
Keep blue :: held until confidence, then removed
== walkthrough
The rolling job waits and undoes itself on failure. The commands show a blue-green switch and what a stuck rollout looks like.
== example Serialised rolling deploy with automatic undo
The job is assumed to have cluster credentials already, for example through OIDC.
```yaml
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: production
    concurrency:
      group: deploy-production
      cancel-in-progress: false
    steps:
      - run: kubectl set image deployment/web web=registry.example.com/web:$GITHUB_SHA
      - run: kubectl rollout status deployment/web --timeout=180s
      - run: curl --fail --retry 5 --retry-delay 5 https://shop.example.com/healthz
      - if: failure()
        run: |
          kubectl rollout undo deployment/web
          kubectl rollout status deployment/web --timeout=180s
```
== example Switch a Service from blue to green
```bash
$ kubectl rollout status deployment/web-green --timeout=120s
deployment "web-green" successfully rolled out
$ kubectl patch service web -p '{"spec":{"selector":{"app":"web","color":"green"}}}'
service/web patched
$ kubectl get service web -o jsonpath='{.spec.selector}{"\n"}'
{"app":"web","color":"green"}
```
== example A rollout that does not complete
```bash
$ kubectl rollout status deployment/web --timeout=60s
Waiting for deployment "web" rollout to finish: 1 out of 3 new replicas have been updated...
error: timed out waiting for the condition
$ kubectl get pods -l app=web
NAME                   READY   STATUS             RESTARTS      AGE
web-6d9c7b8f4d-2xk9p   1/1     Running            0             3d
web-6d9c7b8f4d-8mzqj   1/1     Running            0             3d
web-6d9c7b8f4d-n4wvt   1/1     Running            0             3d
web-7f8b9c6d5e-qqt7l   0/1     CrashLoopBackOff   3 (20s ago)   1m
```
== fail The workflow is green but users see errors
cause: The job did not wait for the rollout or test the service after it.
fix: Wait with `rollout status` and then call an endpoint that exercises real dependencies.
check: kubectl get deployment web -o jsonpath='{.status.unavailableReplicas}{"\n"}'
```output
3
```
== fail A queued release silently never deploys
cause: A newer run entered the same concurrency group and replaced the waiting one.
fix: This is safe when each release contains the earlier commits; if every version must deploy, drive releases from a queue outside the group.
check: gh run list --workflow deploy.yml --limit 3 --json headSha,conclusion --jq '.[] | "\(.headSha[0:7]) \(.conclusion)"'
```output
9c1e7ab success
4be09d1 cancelled
7d1f0c2 success
```
== fail Rollback restores the code but the application still fails
cause: The release ran a destructive schema change that the old code cannot use.
fix: Split schema changes: add new structures, deploy code that works with both, and remove old ones in a later release.
check: kubectl logs deployment/web --tail=1
```output
ERROR:  column "total_amount" does not exist
```
== practice
Deploy a small app to a test cluster with the rolling job, then push an image that exits at start. Verify success: the job fails, the undo step runs, and the previous image is serving again.
== real
Many teams stay with rolling updates and good readiness probes, adding canaries only for services where a bad release is expensive. Automated canary analysis is usually handled by a controller such as Argo Rollouts, with the workflow just updating the version. Teams practise rollback regularly, because the undo path that was never run tends to fail when needed.
== takeaways
- Actions sequences and gates; the platform moves traffic.
- A deploy step must wait and verify before reporting success.
- Do not cancel a running deployment to start a newer one.
- Rollback works only if old code still fits the data.

> [!TIP] Write the image reference and the previous one into the step summary, so the person handling an incident does not have to search logs for what to restore.
== quiz
? Which strategy exposes a small share of users to the new version first?
+ Canary
- Blue-green
- Recreate
- Rolling restart
= Canary limits initial exposure by traffic share.
? A deploy job succeeds right after `kubectl apply`, yet pods crash. What step is missing?
+ Waiting for the rollout and checking health
- Adding a larger runner for the deploy job
- Caching the manifests between deploy runs
- Running the apply command a second time
= Apply only submits the desired state.
? Why set `cancel-in-progress: false` on a production concurrency group?
+ To avoid killing a release halfway through
- To let two releases modify the target together
- To keep every waiting run in the queue forever
- To skip approval for runs that wait in line
= A half-applied release can leave mixed state.
? What makes blue-green rollback fast?
+ The old version is still running and can receive traffic
- The cluster stores a copy of every earlier database
- The workflow rebuilds the old commit in seconds
- Failed pods are repaired by the Service object
= Only the selector or router changes back.
? A release renamed a column and was rolled back, but errors continue. Why?
+ The old code expects the column that no longer exists
- Rollback removes all environment variables at once
- The image tag cannot be reused after a rollback
- Health checks block traffic to older versions
= Schema and code must stay compatible across versions.

@@ github-actions-ci-zero-hero-m10-enterprise-actions-governance
summary: Control which actions may run, default tokens to read-only, segment runners and audit repositories against the policy.
minutes: 40
== overview
In a large organisation, every repository can define automation that runs code with credentials. Governance sets the limits inside which teams write their own workflows.

The main controls are which actions and reusable workflows are allowed, what the default token may do, which runners each repository may use and which checks must pass before merging.

The purpose is to make the safe path the easy one. A policy that allows nothing outside a tiny list pushes teams to copy action code into their repositories, where nobody updates it. Allow a reviewed set, give a quick way to request additions and measure compliance.
== how
Actions policy can be set at enterprise, organisation and repository level, and a lower level cannot loosen a restriction set above it. The allowed set can be everything, only actions from your own organisation or enterprise, or a selected list of GitHub-created, verified and pattern-matched actions. A separate setting can require every action to be pinned to a full commit SHA.

The default `GITHUB_TOKEN` can be read-only, which workflows then raise per job. Actions can also be blocked from creating or approving pull requests.

**Runner groups** restrict which repositories, and optionally which workflows, may use a set of self-hosted runners. **Rulesets** can require a particular workflow to pass before merging in chosen repositories, so a central check does not depend on each team copying a file.

| Control | Set where | Stops |
|---|---|---|
| Allowed actions | Enterprise, org, repo | Unreviewed third-party code |
| SHA pinning requirement | Actions policy | Moved tags |
| Token default | Actions settings | Unintended write access |
| Runner groups | Org or enterprise | Low-trust jobs on sensitive hosts |
| Required workflows rule | Rulesets | Skipping central checks |

> [!GOTCHA] Composite actions and reusable workflows you allow can call further actions. Review what they use, since the policy applies to nested references and a blocked one fails the run.
== diagram layers | Policy from broad to narrow
Enterprise policy :: the outer limit for all organisations
Organisation settings :: allowed actions, token default, runner groups
Rulesets :: required workflows and reviews on chosen repositories
Repository settings :: may tighten, not loosen
Workflow permissions :: per job rights
== walkthrough
The commands read the effective policy of a repository and search a checkout for references that would break SHA pinning. The file is a minimal central check.
== example Read the policy that applies to a repository
```bash
$ gh api repos/acme/api/actions/permissions
{"enabled":true,"allowed_actions":"selected","selected_actions_url":"...","sha_pinning_required":true}
$ gh api repos/acme/api/actions/permissions/workflow
{"default_workflow_permissions":"read","can_approve_pull_request_reviews":false}
$ gh api repos/acme/api/actions/permissions/selected-actions
{"github_owned_allowed":true,"verified_allowed":false,"patterns_allowed":["acme/*","docker/login-action@*"]}
```
== example Find references that are not pinned to a SHA
Local `./` actions are part of the repository and are filtered out.
```bash
$ grep -rhoE 'uses: +[^ ]+' .github | grep -vE '@[0-9a-f]{40}|\./' | sort | uniq -c
      4 uses: actions/checkout@v5
      1 uses: docker/login-action@v3
```
== example A central check to require through a ruleset
```yaml
name: org-baseline
on:
  pull_request:
  merge_group:
permissions:
  contents: read
jobs:
  workflow-audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@08c6903cd8c0fde910a37f88322edcfb5dd907a8 # v5.0.0
      - run: pipx run zizmor --offline .github/workflows/
```
== fail A run fails at startup saying an action is not allowed
cause: The action is outside the allowed list, or is referenced by tag while SHA pinning is required.
fix: Use an approved action, pin it to a SHA, or request an addition to the list with a review of its source.
check: gh api repos/acme/api/actions/permissions --jq '{allowed_actions, sha_pinning_required}'
```output
{"allowed_actions":"selected","sha_pinning_required":true}
```
== fail A step that comments on pull requests gets HTTP 403 after the policy change
cause: The default token became read-only and the job does not ask for write access.
fix: Add `permissions:` with `pull-requests: write` to that job only.
check: grep -n 'pull-requests' .github/workflows/comment.yml || echo "not requested"
```output
not requested
```
== fail A required check stays pending when the merge queue is used
cause: The required workflow does not trigger on `merge_group`, so it never runs for the queued commit.
fix: Add `merge_group` to the workflow's triggers.
check: grep -c 'merge_group' .github/workflows/baseline.yml
```output
0
```
== practice
In a test organisation or repository, restrict actions to GitHub-created ones, set the token default to read, and run a workflow using a third-party action. Verify success: it is refused, the same workflow passes after the action is added to the list, and a write attempt without `permissions:` fails.
== real
Platform teams roll out restrictions after inventorying what is already used, otherwise the first day breaks hundreds of pipelines. They announce a date, open pull requests that pin references, then enforce. Runner groups separate deployment hosts from general build hosts and allow only named workflows on the former. Exceptions are recorded with an owner and reviewed, and compliance is measured by scripts over the API.
== takeaways
- Higher-level Actions policy limits what repositories can allow.
- Read-only token defaults with per-job grants contain mistakes.
- Runner groups are the boundary between trust levels on your hardware.
- Central checks belong in rulesets, not in copied files.

> [!TIP] Before enforcing SHA pinning, let a dependency bot convert tags to SHAs across repositories; hand editing hundreds of references invites errors.
== quiz
? A repository admin allows all actions, but the organisation allows a selected list. What applies?
+ The organisation's selected list
- The repository's allow-all choice
- Whichever was changed most recently
- Both lists combined into a union
= A lower level cannot loosen a higher restriction.
? After setting the token default to read, what should a release job do?
+ Request the write permission it needs on that job
- Switch the organisation default back to write
- Store a personal token with full repository access
- Run on a self-hosted runner to bypass the default
= Per-job grants keep the rest of the organisation safe.
? How can every pull request be forced to run a central audit?
+ Require the workflow through a ruleset
- Ask each team to copy the workflow file
- Add the audit to a shared composite action
- Schedule the audit nightly on one repository
= A ruleset does not depend on each repository opting in.
? Which control keeps a low-trust repository off the production deploy runners?
+ A runner group limited to chosen repositories
- A matrix excluding that repository name
- A longer timeout on the deploy workflows
- A cache key containing the repository name
= Groups define which repositories may schedule onto the hosts.
? Why inventory used actions before restricting them?
+ To avoid breaking pipelines that depend on them
- To let GitHub pin them automatically afterwards
- To reduce the number of runners that are needed
- To remove the need for any later review process
= You need to approve or replace what is in use first.
