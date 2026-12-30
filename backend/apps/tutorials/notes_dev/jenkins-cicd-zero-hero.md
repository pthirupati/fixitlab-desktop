@@ 1 Controller and agent model
== why
The Jenkins controller stores configuration and schedules work; agents run the builds. Keeping builds off the controller protects it from build scripts and load.

```mermaid
flowchart LR
  u["users, webhooks"] --> c["controller: queue, config, history"]
  c --> a1["agent label=linux"]
  c --> a2["agent label=windows"]
```
== concepts
- **Executor** — A slot on a node that runs one build at a time.
- **Build queue** — Work waiting for a free executor on a node that matches its requirements.
- **SSH and inbound agents** — With SSH the controller connects to the agent; an inbound agent opens the connection to the controller itself.
- **Workspace** — The directory on an agent where a job's files are checked out and built, which may persist between builds.
== example
```bash
$ curl -sg -u "$USER:$TOKEN" 'https://ci.example.com/computer/api/json?tree=computer[displayName,offline]'
{"_class":"hudson.model.ComputerSet","computer":[{"_class":"...","displayName":"Built-In Node","offline":false}]}
```

The output is abridged. Set the built-in node's executors to 0 so jobs must run on agents.
== fail
**1. Jobs wait with "There are no nodes with the label".**

No online agent has it.

**2. An agent is offline after a restart.**

The launch method failed: check Java version, SSH key or the inbound agent's secret.

**3. The controller is slow.**

Builds run on it, or history is never discarded.
== real
Treat agents as disposable and describe their tools in an image.
== quiz
? Why avoid builds on the controller?
+ A build script could affect Jenkins itself
- It cannot run shell
- Agents are cheaper to license
- The queue would be removed
= Isolation and load.
? What selects an agent for a job?
+ Its label
- Its IP order
- The job name
- Random plugin
= agent { label '...' }.

@@ 2 Declarative pipelines
== why
A Jenkinsfile in the repository makes the build reviewable and versioned with the code. Declarative syntax has a fixed structure: agent, stages, steps and post actions.

```mermaid
flowchart LR
  scm["checkout"] --> b["stage Build"] --> t["stage Test"] --> d["stage Deploy (main only)"] --> p["post: always report"]
```
== concepts
- **stages and steps** — A stage is a named phase shown in the UI; its steps are the actions that do the work.
- **Declarative and scripted** — Declarative uses a `pipeline` block with a set structure; scripted pipelines are freer Groovy inside `node` blocks.
- **environment directive** — Sets variables for the whole pipeline or one stage, and can bind credentials with `credentials()`.
- **input step** — Pauses for a person's decision; place it so that it does not hold an executor while waiting.
== example
```bash
$ cat Jenkinsfile
pipeline {
  agent { label 'linux' }
  options { timeout(time: 20, unit: 'MINUTES') }
  stages {
    stage('Test')   { steps { sh 'make test' } }
    stage('Deploy') {
      when { branch 'main' }
      steps { sh './deploy.sh' }
    }
  }
  post {
    always { junit 'reports/*.xml' }
    failure { echo 'build failed' }
  }
}
```

`when { branch ... }` works in multibranch pipelines. Validate syntax with the declarative linter before committing.
== fail
**1. `No such DSL method`.**

A missing plugin or a typo.

**2. Variables are empty inside `sh`.**

Single quotes leave expansion to the shell; double quotes make Groovy expand, which is risky for secrets. Choose deliberately.

**3. A stage runs on every branch.**

No `when` condition.
== real
Keep logic in scripts the Jenkinsfile calls, so developers can run the same commands locally.
== quiz
? Where does a Jenkinsfile live?
+ In the source repository
- Only in the UI
- On each agent's /tmp
- In the plugin folder
= Versioned with the code.
? Which section runs even when stages fail?
+ post { always }
- when
- options
- agent
= Use it for reports and clean-up.

@@ 3 Shared libraries
== why
Copying the same pipeline into fifty repositories means fifty places to fix. A shared library holds common steps in one repository.

```mermaid
flowchart LR
  lib["library repo: vars/standardBuild.groovy"] --> a["service A Jenkinsfile"]
  lib --> b["service B Jenkinsfile"]
```
== concepts
- **Library layout** — `vars/` holds global steps, `src/` holds Groovy classes and `resources/` holds files read with `libraryResource`.
- **Trusted and untrusted libraries** — Global libraries configured as trusted run outside the Groovy sandbox; folder-level ones run inside it.
- **call method** — Defining `call` in `vars/name.groovy` lets a pipeline invoke the file as `name()`.
- **Version selection** — A branch, tag or commit after `@` chooses the library code; a default version applies when none is given.
== example
```bash
$ cat vars/standardBuild.groovy
def call(Map cfg = [:]) {
  sh "make test"
  sh "docker build -t ${cfg.image} ."
}
$ cat Jenkinsfile
@Library('ci-lib@v2') _
pipeline {
  agent { label 'linux' }
  stages { stage('Build') { steps { standardBuild(image: 'shop:dev') } } }
}
```

The library name is registered in Jenkins' global configuration; `@v2` pins a tag.
== fail
**1. A library change breaks every job.**

Jobs track the default branch. Pin versions.

**2. `No such library resource`.**

The file requested with `libraryResource` is not at that path under `resources/`.

**3. Script approval errors.**

The library is loaded as untrusted.
== real
Test library changes on one pilot job before moving the tag.
== quiz
? Where do custom steps live in a library?
+ vars/
- resources only
- test/
- docs/
= Each file becomes a step name.
? Why pin @v2?
+ Changes arrive only when you choose
- It is faster
- Groovy requires it
- To skip SCM
= Reproducible pipelines.

@@ 4 Credentials and secrets
== why
Jenkins stores credentials encrypted and hands them to a step only while it runs, masking them in the log.

```mermaid
flowchart LR
  store["credential id"] --> bind["withCredentials"] --> env["variables inside the block"] --> gone["removed after"]
```
== concepts
- **Credential types** — Secret text, username with password, SSH private key and secret file are bound in different ways.
- **Credential ID** — The stable name pipelines use, so the value can be rotated without editing any Jenkinsfile.
- **System and Global scope** — System credentials are for Jenkins itself, such as connecting agents; Global ones are available to jobs.
- **Log masking** — Exact bound values are replaced with asterisks in console output; transformed copies are not recognised.
== example
```bash
$ cat deploy.groovy
withCredentials([usernamePassword(credentialsId: 'registry', usernameVariable: 'U', passwordVariable: 'P')]) {
  sh 'echo "$P" | docker login -u "$U" --password-stdin registry.example.com'
}
```

Single quotes matter: the shell expands `$P`, so Groovy never writes the secret into the command string.
== fail
**1. The secret appears in process listings or logs.**

It was interpolated with double quotes.

**2. `Could not find credentials entry with ID`.**

Wrong ID or folder scope.

**3. Anyone who can edit a job reads all secrets.**

Scope credentials to folders.
== real
Masking is best effort; a script can encode a secret and print it, so control who can change pipelines.
== quiz
? Why single quotes around the sh script?
+ So Groovy does not embed the secret in the command
- Shell requires them
- To enable masking off
- Double quotes are a syntax error
= Expansion happens in the shell.
? Limit which jobs can use a credential with?
+ Folder scope
- Longer IDs
- A label
- A stage name
= Only jobs in that folder see it.
? What happens to a bound variable after the withCredentials block ends?
+ It is no longer set for later steps
- It stays set for the rest of the build
- It is written to the workspace for the next stage
- It becomes a global environment variable
= The binding lasts only for the block.

@@ 5 Multibranch and PR builds
== why
A multibranch pipeline scans a repository and creates a job for each branch and pull request that has a Jenkinsfile, and removes it when the branch goes.

```mermaid
flowchart LR
  push["webhook"] --> scan["branch indexing"] --> jobs["main, feature-x, PR-12"]
```
== concepts
- **Branch source** — The plugin that knows how to discover branches and pull requests on a particular Git host.
- **Organisation folder** — Scans a whole organisation or group and creates multibranch projects for repositories that qualify.
- **Change variables** — `CHANGE_TARGET` names the branch a pull request will merge into, useful in `when` conditions.
- **Orphaned item strategy** — Decides how long jobs for deleted branches are kept.
== example
```bash
$ cat Jenkinsfile
stage('Info') {
  steps { sh 'echo branch=$BRANCH_NAME change=${CHANGE_ID:-none}' }
}
```

For a pull request build `CHANGE_ID` holds its number; on a branch build it is unset. Status is reported back to the Git host by the branch source plugin.
== fail
**1. A new branch is not built.**

No webhook or no Jenkinsfile.

**2. Fork pull requests run with secrets.**

Restrict trust in the branch source settings.

**3. Hundreds of stale jobs.**

Set the orphaned item strategy.
== real
Require the Jenkins status check in the Git host before merge.
== quiz
? What creates jobs per branch?
+ Multibranch pipeline
- A freestyle job
- A view
- An agent label
= It indexes the repository.
? Risk with fork pull requests?
+ Untrusted code running with access to secrets
- Slower checkout
- Disk naming
- Nothing
= Restrict which Jenkinsfile is trusted.

@@ 6 Docker and Kubernetes agents
== why
Starting a fresh container for each build gives a clean, defined toolset and scales with demand.

```mermaid
flowchart LR
  job --> plug["Kubernetes plugin"] --> pod["agent pod: jnlp + tool containers"] --> done["pod deleted"]
```
== concepts
- **Pod template** — Describes the containers, volumes and resources of the agent pod that is created for a build.
- **jnlp container** — Runs the inbound agent that connects the pod to the controller.
- **Per-stage agent** — `agent none` at the top with an agent in each stage lets stages use different images.
- **Ephemeral workspace** — A deleted container or pod takes its files with it, so save results before the build ends.
== example
```bash
$ cat Jenkinsfile
pipeline {
  agent { docker { image 'python:3.12-slim' } }
  stages { stage('Test') { steps { sh 'python --version' } } }
}
```

This needs the Docker Pipeline plugin and Docker on the agent. With the Kubernetes plugin use `agent { kubernetes { yaml '...' } }` and `container('name') { }`.
== fail
**1. `docker: not found`.**

The node has no Docker.

**2. Pod agents stay Pending.**

No resources or a bad image; `kubectl describe pod`.

**3. Builds need the Docker socket.**

That grants host control. Use a rootless or daemonless builder.
== real
Pin tool images by version and keep them small so agents start quickly.
== quiz
? Benefit of container agents?
+ Each build starts from a defined image
- No controller needed
- No logs
- Unlimited memory
= Clean and reproducible.
? First check for a Pending agent pod?
+ kubectl describe pod
- Restart Jenkins
- Delete the job
- Change Java
= Events give the reason.

@@ 7 Quality gates and artifacts
== why
Publishing test results and keeping the built artifact makes a run inspectable and lets later stages use exactly what was tested.

```mermaid
flowchart LR
  build --> test --> report["junit"] --> gate{"failures?"}
  gate -- no --> arch["archive + fingerprint"] --> deploy
```
== concepts
- **Unstable and failed** — A test report with failures marks a build `UNSTABLE`, which is distinct from `FAILURE` and can be handled separately.
- **Archived artifacts** — Files saved with the build record and downloadable later.
- **Fingerprint** — A checksum that lets Jenkins track which builds produced or used a file.
- **Stash** — A small, temporary bundle passed between stages of one run; large files belong in an artifact repository.
== example
```bash
$ cat stages.groovy
stage('Package') {
  steps {
    sh 'make dist'
    archiveArtifacts artifacts: 'dist/*.tar.gz', fingerprint: true
  }
}
```

`junit` marks a build unstable when tests fail; `stash` and `unstash` move files between agents within one run.
== fail
**1. Failed tests but the build is green.**

The test command swallowed the exit code.

**2. A later stage cannot find the file.**

It runs on another agent; stash it.

**3. Disk full on the controller.**

Configure build discarding and use an external artifact store.
== real
Only artifacts from the main branch are promoted to deployment.
== quiz
? Move files between stages on different agents with?
+ stash / unstash
- echo
- when
- options
= Workspaces are per agent.
? What limits history growth?
+ buildDiscarder
- timeout
- agent none
- parallel
= It removes old builds.

@@ 8 Backup and HA controllers
== why
Everything important lives in `JENKINS_HOME`: jobs, configuration, credentials and the keys that decrypt them. Configuration as Code makes the controller rebuildable.

```mermaid
flowchart LR
  home["JENKINS_HOME"] --> bk["backup"]
  casc["jenkins.yaml (CasC)"] --> new["new controller"]
  bk --> new
```
== concepts
- **Secrets directory** — Holds the keys Jenkins uses to encrypt stored credentials, so the configuration files are of limited use without it.
- **Job history** — Build records and logs grow fastest; decide separately how much of them must survive a loss.
- **Quiet down** — Stops new builds from starting so that a copy can be taken from a calmer controller.
- **Restore test** — Starting a copy from the backup on an isolated host shows whether it is complete, without letting it run real jobs.
== example
```bash
$ tar --exclude='workspace' --exclude='caches' -czf jenkins-home.tgz -C /var/lib/jenkins .
$ tar -tzf jenkins-home.tgz | grep -E 'secrets/master.key|config.xml$' | head -3
./config.xml
./secrets/master.key
```

The archive contains the key that unlocks stored credentials; protect it, and test a restore on a spare host.
== fail
**1. Restored credentials are unreadable.**

`secrets/` was excluded.

**2. Backup taken mid-write.**

Use filesystem snapshots or quiet down first.

**3. Assuming two controllers can share one home.**

The open source controller is not active-active.
== real
Aim for fast rebuild (image plus CasC plus job definitions in Git) rather than clustering.
== quiz
? Which directory must be backed up?
+ JENKINS_HOME
- /tmp
- The agent workspace
- /var/log only
= It holds state.
? Without secrets/master.key?
+ Stored credentials cannot be decrypted
- Jobs run faster
- Nothing changes
- Plugins reinstall
= The key is required.

@@ 9 Plugin security
== why
Plugins provide most features and most vulnerabilities. Fewer plugins, kept current, shrink the attack surface.

```mermaid
flowchart LR
  inv["installed plugins"] --> adv["security advisories"] --> upd["test upgrade on staging"] --> prod
```
== concepts
- **LTS line** — The long-term support releases change less often than weekly ones and receive selected fixes.
- **Plugin dependencies** — Installing one plugin can bring in several others, each part of the attack surface.
- **Script Security** — Sandboxes pipeline and library Groovy and requires administrator approval for methods outside the allowed set.
- **Administrative monitors** — Warnings on the management page that include published security problems in installed versions.
== example
```bash
$ cat plugins.txt
git:latest
workflow-aggregator:latest
$ jenkins-plugin-cli -f plugins.txt --list
```

`jenkins-plugin-cli` ships in the official container image. Replace `latest` with exact versions for reproducible builds. Jenkins publishes security advisories and shows warnings on the management page.
== fail
**1. Upgrade breaks pipelines.**

No staging test. Keep the previous image to roll back.

**2. Unused plugins stay installed.**

Remove them.

**3. Controller exposed to the internet.**

Put it behind SSO and network restrictions.
== real
Schedule monthly plugin updates and faster ones for critical advisories.
== quiz
? Best way to reduce plugin risk?
+ Install fewer and keep them updated
- Never update
- Disable logins
- Run as root
= Less code, fewer flaws.
? Why pin plugin versions?
+ Rebuilds are identical and upgrades deliberate
- It hides advisories
- Required by Java
- To skip testing
= Control over change.

@@ 10 Enterprise Jenkins ops
== why
At scale the problems are consistency and ownership: who may configure what, how teams are separated and how you know the service is healthy.

```mermaid
flowchart LR
  casc["configuration in Git"] --> c1["controller per group"]
  folders["folders + roles"] --> c1
  c1 --> mon["queue length, agent health, disk"]
```
== concepts
- **Folders** — Group jobs by team and give each group its own credentials and permissions.
- **Authorisation strategy** — Matrix-based or role-based rules decide who can view, build or configure.
- **Job DSL and seed jobs** — Job definitions written as code, so they can be reviewed and recreated.
- **Health metrics** — A metrics plugin can expose queue size, busy executors and build durations to a monitoring system.
== example
```bash
$ cat jenkins.yaml
jenkins:
  systemMessage: "Managed by code. UI changes are overwritten."
  numExecutors: 0
$ export CASC_JENKINS_CONFIG=/var/jenkins_home/jenkins.yaml
$ curl -sg -u "$USER:$TOKEN" 'https://ci.example.com/queue/api/json?tree=items[why]'
{"_class":"hudson.model.Queue","items":[]}
```

Each queued item's `why` text says what it is waiting for.
== fail
**1. Manual changes vanish.**

CasC reapplied. Change the file.

**2. One team's load delays all.**

Separate agents or controllers.

**3. Nobody owns old jobs.**

Folder ownership and periodic clean-up.
== real
Track queue wait time; it is what developers feel.
== quiz
? numExecutors: 0 on the controller means?
+ It runs no builds itself
- Jenkins is stopped
- No agents allowed
- Unlimited builds
= All work goes to agents.
? What does Configuration as Code give?
+ Rebuildable, reviewable settings
- Faster compiles
- Free plugins
- No backups needed at all
= Settings live in Git.
