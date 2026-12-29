@@ 1 Shift-left security culture
== why
A flaw found in review costs a comment; the same flaw found in production costs an incident. Shifting left means developers get security feedback while writing code, with security people helping rather than only approving at the end.

```mermaid
flowchart LR
  design["design: threat model"] --> code["editor and pre-commit"] --> ci["CI scans"] --> deploy["deploy policy"] --> run["runtime detection"]
```

Shifting left adds early checks; it does not remove the later ones.
== concepts
- **Threat modelling** — Before building, ask what you are protecting, who might attack it and how; STRIDE is one checklist for the how.
- **Defence in depth** — Several independent controls are used because any single check will miss something.
- **Signal quality** — A check that developers trust has few false positives and says how to fix the problem.
- **Shared responsibility** — The team writing the code owns its findings, while security specialists supply tools, guidance and escalation.
== example
```bash
$ pip install pre-commit
$ cat .pre-commit-config.yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.18.4
    hooks: [{id: gitleaks}]
$ pre-commit install
pre-commit installed at .git/hooks/pre-commit
$ git commit -m "add config"
Detect hardcoded secrets.................................................Failed
```

The commit is stopped on the developer's machine. Hooks can be skipped, so CI repeats the scan.
== fail
**1. Developers disable the tools.**

Slow or noisy checks. Start with few, high-confidence rules.

**2. Findings pile up with no owner.**

Route each to the team that owns the code, with a deadline by severity.

**3. Security is only a gate before release.**

Problems arrive too late to fix cheaply. Involve security at design.
== real
Many teams name a security champion per squad who triages findings and brings questions early.
== quiz
? What does shift left mean?
+ Move security checks earlier in development
- Move servers to another region
- Remove runtime monitoring
- Let only auditors test
= Earlier feedback is cheaper to act on.
? Why repeat a pre-commit check in CI?
+ Local hooks can be skipped
- CI is the only place scanners run
- Hooks delete code
- It is faster
= CI is the enforced control.

@@ 2 SAST in CI pipelines
== why
Static analysis reads source code without running it and flags patterns such as SQL built by string concatenation or unsafe deserialisation. It is fast and points at the line, but cannot know everything about runtime.

```mermaid
flowchart LR
  pr["pull request"] --> sast["SAST rules"] --> f{"new high finding?"}
  f -- yes --> block["comment and fail"]
  f -- no --> pass
```
== concepts
- **Data flow analysis** — Many analysers trace untrusted input from where it enters (source) to where it is used dangerously (sink).
- **Severity and confidence** — Severity estimates the harm if the finding is real; confidence estimates how likely it is to be real. Triage using both.
- **Baseline** — A recorded set of existing findings that lets the pipeline fail only on newly introduced ones.
- **Suppression comment** — A narrow, explained marker such as `# nosec B608` silences one finding without switching the rule off everywhere.
== example
```bash
$ cat app.py
def find(cur, name):
    cur.execute("SELECT * FROM users WHERE name = '%s'" % name)
$ pip install bandit && bandit -q app.py
>> Issue: [B608:hardcoded_sql_expressions] Possible SQL injection vector through string-based query construction.
   Severity: Medium   Confidence: Low
   Location: ./app.py:2:16
```

The fix passes the value separately: `cur.execute("SELECT * FROM users WHERE name = %s", (name,))`. The placeholder style depends on the database driver.
== fail
**1. Thousands of findings on the first run.**

Old code. Record a baseline and block only new findings, then pay down the rest.

**2. A real bug was marked false positive.**

Require a reason and review for suppressions.

**3. The scan passes while the flaw is exploitable.**

SAST misses logic and authorisation flaws. Add review and dynamic tests.
== real
Results are shown inline on the pull request, where they get fixed, not in a separate portal.
== quiz
? SAST analyses what?
+ Source code without running it
- A running website
- Network packets
- Server logs
= Dynamic testing is what exercises the running app.
? Best fix for string-built SQL?
+ Parameterised queries
- Escaping quotes by hand
- A longer password
- Disabling logs
= The value can no longer change the statement.

@@ 3 Dependency and SCA scanning
== why
Most of an application is other people's code. Software composition analysis compares your dependency list, including indirect ones, with published vulnerability databases.

```mermaid
flowchart LR
  lock["lock file"] --> sca["scanner"] --> db[("advisories / CVE")] --> report["affected package, fixed version"] --> upgrade["upgrade and test"]
```
== concepts
- **CVE and advisory** — A CVE is an identifier for one disclosed vulnerability; an advisory adds affected version ranges and fixed releases.
- **CVSS** — A scoring system for technical severity. It does not by itself say whether your use of the package is exploitable.
- **Exploitation signals** — EPSS estimates the likelihood of exploitation and CISA's KEV catalogue lists flaws known to be exploited, both useful for ordering the work.
- **Malicious packages** — Typosquatted or hijacked packages are a different risk from accidental bugs, so review new dependencies as well as scanning them.
== example
```bash
$ cat requirements.txt
requests==2.19.1
$ pip install pip-audit && pip-audit -r requirements.txt
Found ... known vulnerabilities in ... packages
Name     Version ID                  Fix Versions
requests 2.19.1  PYSEC-2018-28       2.20.0
$ npm audit --audit-level=high
```

The list is abridged and grows as advisories are published. Both commands exit non-zero when they find something.
== fail
**1. The vulnerable package is not in your file.**

It is transitive. Use the lock file and upgrade the parent, or pin an override.

**2. No fixed version exists.**

Judge whether the vulnerable code is reachable, mitigate, and record a review date.

**3. Automated upgrade PRs are ignored.**

Group them, and merge low-risk ones when tests pass.
== real
When a serious flaw is announced, the first question is "where do we use it?"; an inventory answers in minutes.
== quiz
? What is a transitive dependency?
+ A package pulled in by one of your packages
- A dev server
- A deleted library
- Your own module
= It can carry vulnerabilities you never chose.
? Why scan the lock file?
+ It lists the exact versions actually installed
- It is smaller
- It contains source code
- Scanners cannot read other files
= Ranges in manifests do not say what is installed.

@@ 4 Container image scanning
== why
An image carries an operating system's packages along with your code. Scanning finds known vulnerabilities and misconfigurations before the image is deployed, and again later, because new flaws are published for old images.

```mermaid
flowchart LR
  build --> scan["scan image"] --> gate{"critical with fix?"}
  gate -- yes --> fail
  gate -- no --> push --> rescan["scheduled rescan of the registry"]
```
== concepts
- **Operating system and language packages** — Scanners read the distribution's package database and application dependency files, then match each against the relevant advisories.
- **Multi-stage build** — Compilers and build tools stay in an early stage and only the runtime files are copied into the final image.
- **Rebuild to patch** — Fix containers by building and deploying a new image, not by upgrading packages inside a running one.
- **Exit code gate** — `--exit-code 1` turns selected findings into a failed job; without it Trivy reports and succeeds by default.
== example
```bash
$ trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 python:3.8
$ echo $?
1
$ trivy config Dockerfile
```

The first command prints a table of packages with installed and fixed versions and exits 1 when any remain; the second reports settings such as running as root. Smaller base images (slim, distroless) simply contain less to patch.
== fail
**1. The same CVEs return on every build.**

The base image is old or cached. Pull a newer base and rebuild.

**2. Teams ignore hundreds of low findings.**

Gate on severity and fix availability; track the rest.

**3. A clean image becomes vulnerable while running.**

New advisories. Rescan what is deployed, not only new builds.
== real
A platform team publishes maintained base images, so a single rebuild fixes many services.
== quiz
? What does --ignore-unfixed do?
+ Hides findings with no patched version yet
- Fixes the packages
- Skips scanning
- Removes layers
= It focuses on what you can act on now.
? Why rescan old images?
+ New vulnerabilities are published after the build
- Images change on their own
- Registries delete layers
- Scans expire daily by law
= The image is the same; knowledge about it is not.

@@ 5 Secrets detection in Git
== why
Keys committed to a repository are found by attackers quickly, and Git history keeps them after the file is edited. Detection scans commits for key formats and high-entropy strings.

```mermaid
flowchart LR
  commit --> hook["pre-commit scan"] --> push["host push protection"] --> hist["CI scan of history"] --> resp["revoke, replace, then clean up"]
```
== concepts
- **Pattern and entropy rules** — Known token formats are matched precisely, while randomness measures catch unfamiliar secrets at the cost of more false positives.
- **Push protection** — The Git host rejects a push that contains a recognised secret, before it enters the shared history.
- **Rotation** — Issue a new credential, move consumers to it and disable the old one; a tested procedure makes this quick during a leak.
- **Secret manager** — Applications fetch values at run time from a controlled store that records access, so nothing needs to be committed.
== example
```bash
$ gitleaks detect --source . --redact -v
Finding:     aws_key = REDACTED
RuleID:      generic-api-key
File:        deploy/env.sh
Commit:      9c1e2f7
WRN leaks found: 1
$ git log --oneline -- deploy/env.sh
```

`--redact` keeps the secret out of the scan log. Order matters: revoke the credential first; rewriting history (for example with git filter-repo) does not reach existing clones or forks.
== fail
**1. The key was deleted and the alert stays.**

It is still in history. Revoke it.

**2. Test fixtures trigger constantly.**

Add a narrow allowlist entry with a comment, not a whole directory.

**3. A secret sits in a CI log.**

Delete the log if possible and rotate the secret.
== real
Short-lived credentials make a leak far less serious, so teams replace static keys with workload identity where they can.
== quiz
? A live key was pushed. First step?
+ Revoke it
- Rewrite history
- Make the repository private
- Delete the branch
= Assume it has been read.
? Why is removing the line not enough?
+ Earlier commits still contain it
- Git encrypts it
- Scanners ignore deletions
- The file is cached by the editor
= History is permanent until rewritten, and copies exist.

@@ 6 DAST and penetration testing
== why
Dynamic testing attacks a running application from outside and sees real behaviour: missing headers, injection that works, broken access control. Penetration testers add human judgement about chaining weaknesses.

```mermaid
flowchart LR
  env["test environment"] --> base["baseline (passive) scan"] --> full["active scan"] --> pt["manual penetration test"] --> fix
```

Only test systems you have written permission to test.
== concepts
- **Passive and active scanning** — Passive checks only observe requests and responses; active checks send attack payloads.
- **Authenticated scanning** — Giving the scanner a test account and session handling lets it reach the pages where most functionality lives.
- **Broken access control** — One user reading or changing another's data is often missed by automated tools because they do not know who should own what.
- **Scope and rules of engagement** — A written agreement on targets, time window, forbidden actions and contacts.
== example
```bash
$ docker run --rm -t ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t https://staging.example.com
WARN-NEW: Content Security Policy (CSP) Header Not Set [10038] x 3
WARN-NEW: Missing Anti-clickjacking Header [10020] x 3
FAIL-NEW: 0   WARN-NEW: 2   PASS: 60
$ curl -sI https://staging.example.com | grep -i -E 'content-security|strict-transport'
```

The baseline scan is passive; output is abridged. An active scan sends attacks and can change data.
== fail
**1. The scanner only sees the login page.**

No authenticated session. Configure one, or results cover very little.

**2. A scan damaged test data or sent emails.**

Active scans submit forms. Use an isolated environment.

**3. The report repeats the same issues each year.**

Turn findings into tests and owned tickets.
== real
Automated baseline scans run on every deploy to staging; manual tests are scheduled for high-risk releases.
== quiz
? Difference between DAST and SAST?
+ DAST tests the running application
- DAST reads source only
- SAST needs a deployed server
- They are identical
= One looks at behaviour, the other at code.
? Required before penetration testing?
+ Written authorisation and a defined scope
- A faster network
- Production passwords in chat
- Nothing
= Testing without permission is illegal in many places.

@@ 7 SBOM and supply chain
== why
A software bill of materials lists every component in an artifact. Signing and provenance let a deployer check that the artifact came from your pipeline and was not replaced.

```mermaid
flowchart LR
  build --> sbom["SBOM (SPDX or CycloneDX)"]
  build --> sign["signature + provenance"]
  sign --> reg["registry"] --> verify{"verify at deploy"} --> run
  sbom --> search["find affected services when a CVE lands"]
```
== concepts
- **SPDX and CycloneDX** — The two widely used SBOM formats, both machine readable so inventories can be queried.
- **Provenance** — A signed record of which builder produced an artifact, from which source and with what inputs; SLSA defines levels of assurance for it.
- **Keyless signing** — A short-lived certificate bound to an OIDC identity replaces a long-lived private key, and the signature is logged in Rekor.
- **Sign the digest** — Signing `image@sha256:...` ties the signature to exact content, while a tag could later point somewhere else.
== example
```bash
$ syft registry.example.com/shop:1.4.0 -o cyclonedx-json > sbom.json
$ grype sbom:sbom.json --fail-on high
$ cosign sign --yes registry.example.com/shop@sha256:8f1c...
$ cosign verify --certificate-identity-regexp '^https://github.com/acme/shop/' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    registry.example.com/shop@sha256:8f1c...
```

Signing without a key uses the job's identity, so verification states which repository and issuer are trusted. It records the signature in a public log, so do not use it for confidential names without checking your policy.
== fail
**1. Verification passes for anyone's signature.**

Identity was not restricted. Verify the expected signer.

**2. The SBOM misses vendored code.**

Scanners see package metadata. Note manually included components.

**3. A signed image is still vulnerable.**

A signature proves origin, not safety. Scan as well.
== real
Admission control refuses unsigned images in production.
== quiz
? What does an SBOM list?
+ The components inside an artifact
- Open firewall ports
- User accounts
- Test results
= It is an ingredient list.
? What does a signature prove?
+ Who produced the artifact and that it is unchanged
- That it has no vulnerabilities
- That it is fast
- That it was reviewed
= Integrity and origin, not quality.

@@ 8 Policy as code (OPA)
== why
Rules written in a wiki are not enforced. Open Policy Agent evaluates rules written in Rego against structured input, in CI or at cluster admission, so the same policy applies every time and is reviewed like code.

```mermaid
flowchart LR
  input["JSON: manifest or plan"] --> opa["OPA"]
  policy["Rego rules in Git"] --> opa --> d{"deny messages?"}
  d -- yes --> reject
  d -- no --> allow
```
== concepts
- **Rego rule** — A rule builds a set of messages when all conditions in its body are true; an empty `deny` set means nothing was objected to.
- **Input document** — The JSON being judged, such as a manifest or a Terraform plan, available as `input`.
- **Gatekeeper** — An admission controller that uses OPA to enforce policies on objects as they are created in Kubernetes.
- **Decision and enforcement** — OPA returns a decision; the calling tool decides whether to block, warn or only record it.
== example
```bash
$ cat policy.rego
package main

deny contains msg if {
  input.kind == "Deployment"
  some c in input.spec.template.spec.containers
  not c.securityContext.runAsNonRoot
  msg := sprintf("container %s must set runAsNonRoot", [c.name])
}
$ conftest test deploy.yaml
FAIL - deploy.yaml - main - container web must set runAsNonRoot

1 test, 0 passed, 0 warnings, 1 failure, 0 exceptions
```

This uses the current Rego syntax (`contains`, `if`); older Conftest releases need `import rego.v1`. A pod-level `runAsNonRoot` would not satisfy this simple rule.
== fail
**1. The policy never fires.**

The path does not match the input. Test with a known bad example.

**2. A new policy blocks every deployment.**

Introduce it in warn or audit mode first.

**3. Teams cannot tell why they were rejected.**

Write messages that name the object and the fix.
== real
Policies have unit tests (`opa test`) and an exception process with an expiry date.
== quiz
? Why keep policy in Git?
+ Changes are reviewed, tested and traceable
- OPA only reads Git
- It encrypts rules
- To avoid testing
= Policy is code.
? Safest way to introduce a strict rule?
+ Audit first, then enforce
- Enforce at once everywhere
- Email a reminder
- Disable CI
= You see the impact before blocking.

@@ 9 Runtime security (Falco)
== why
Scanning cannot see what happens after deployment. Falco watches system calls and raises an event when behaviour matches a rule, such as a shell started inside a container or a sensitive file read.

```mermaid
flowchart LR
  k["kernel events (eBPF)"] --> f["Falco engine"] --> rules["rules"] --> out["stdout, webhook, SIEM"] --> resp["investigate, isolate"]
```
== concepts
- **System call events** — Falco observes what processes ask the kernel to do, such as executing programs and opening files.
- **Rule condition** — A filter over event fields such as process name, container image and file path, with an output template and a priority.
- **Macros and lists** — Named pieces of conditions that keep rules readable and make local exceptions easier to maintain.
- **Detection, not prevention** — Falco reports behaviour; stopping it needs a response tool or a separate enforcement control.
== example
```bash
$ kubectl exec -it deploy/shop -- sh
$ kubectl logs -n falco daemonset/falco --tail=1
10:14:02.5 Notice A shell was spawned in a container with an attached terminal (user=root container=shop ... command=sh)
```

The line is abridged; the exact wording depends on the ruleset version. A legitimate debugging session triggers it too, which is why context and change records matter.
== fail
**1. Constant noise from a known job.**

Add a narrow exception for that image and command.

**2. No events at all.**

The driver or probe did not load on the node. Check the Falco pod's start-up log.

**3. Alerts are collected and never read.**

Send them where someone is on duty, with a response step.
== real
Response usually means isolating the workload with a network policy and keeping it for analysis rather than deleting it at once.
== quiz
? What does Falco observe?
+ System calls and events at runtime
- Source code style
- Git history
- DNS registrar records
= It detects behaviour, not code.
? A suspicious shell is detected. A sensible first step?
+ Isolate the pod and preserve evidence
- Delete all logs
- Ignore if root
- Rebuild the whole cluster immediately
= Containment without destroying evidence.

@@ 10 Enterprise DevSecOps programs
== why
Tools alone do not reduce risk. A programme sets minimum controls, ownership, time limits for fixing by severity, and measures that show whether findings actually get closed.

```mermaid
flowchart LR
  std["baseline standard"] --> paved["built into shared pipelines"] --> data["findings in one place"] --> sla["fix deadlines by severity"] --> report["trend to leadership"] --> std
```
== concepts
- **Security baseline** — The minimum controls every repository and service must have, stated so that compliance can be checked.
- **Remediation SLA** — The time allowed to fix a finding, set by severity and exposure and tracked until it is closed.
- **Coverage** — The share of known assets on which each control actually runs, which is meaningless without an asset inventory.
- **Maturity model** — A framework such as OWASP SAMM helps assess current practice and choose the next improvement.
== example
```bash
$ cat findings.csv
team,severity,age_days,status
payments,critical,3,open
search,high,45,open
search,critical,10,open
$ awk -F, 'NR>1 && $4=="open" && (($2=="critical" && $3>7) || ($2=="high" && $3>30)) {print $1, $2, $3" days"}' findings.csv
search high 45 days
search critical 10 days
```

The limits here (7 and 30 days) are examples; use your organisation's policy.
== fail
**1. Success is measured by the number of scans.**

Activity is not risk reduction. Track time to fix and overdue items.

**2. Exceptions never expire.**

Each needs an owner and an end date.

**3. Coverage is unknown.**

Keep an inventory of repositories and services and which controls each has.
== real
Controls delivered inside the standard pipeline reach most teams without any extra work from them.
== quiz
? A better programme measure than scan count?
+ Time to fix findings by severity
- Number of tools bought
- Lines of policy
- Meeting attendance
= It reflects risk actually removed.
? What must every exception have?
+ An owner and an expiry
- Unlimited duration
- No record
- A new tool
= Otherwise exceptions become the rule.
