@@ 1 Threat modeling and attack surfaces
== why
Threat modelling asks, before building: what are we protecting, who might attack it, where can they reach it, and what will we do about it? STRIDE (spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege) is a checklist for the second question.

```mermaid
flowchart LR
  user["browser"] -- "trust boundary" --> api["API"] -- "trust boundary" --> db[("database")]
  api --> ext["payment provider"]
```

Every arrow crossing a boundary is somewhere to check identity, input and logging.
== concepts
- **Asset** — What has value and needs protection, such as customer records, signing keys or the ability to move money.
- **Data flow diagram** — Processes, stores, external parties and the flows between them, drawn so threats can be checked element by element.
- **Attack surface** — Every point where an attacker can send input or interact, which shrinks when unused services are removed.
- **Risk rating** — A judgement of likelihood and impact used to order the work.
- **Defence in depth** — Independent layers of control, so one mistake does not give away the asset.
== example
| Threat | Where | Control |
|---|---|---|
| Spoofing | login | MFA, rate limit |
| Tampering | order total sent by browser | compute on the server |
| Information disclosure | `GET /orders/17` | check the order belongs to the caller |

```bash
$ ss -tlnp | awk 'NR>1 {print $4}'
0.0.0.0:22
127.0.0.1:5432
0.0.0.0:443
```

The listening sockets are part of the attack surface: here the database is local only.
== fail
**1. The model is done once and never updated.**

Revisit it when a data flow changes.

**2. A long list with no decisions.**

Give each threat a choice: fix, accept with an owner, or transfer.

**3. Only the front door is considered.**

Include CI, admin tools, backups and third parties.
== real
An hour with a diagram and the people who built the system finds problems that scanners cannot.
== quiz
? The browser sends the price of an order. Which threat?
+ Tampering
- Denial of service
- Repudiation
- None
= The client can change any value it sends.
? What marks a trust boundary?
+ Data crossing between different levels of control
- A new Git branch
- A CPU core
- A log rotation
= Checks belong where trust changes.

@@ 2 Identity, MFA, and SSO patterns
== why
Most breaches use valid credentials. Single sign-on puts authentication in one place that can require strong factors and be switched off once when someone leaves.

```mermaid
sequenceDiagram
  participant U as browser
  participant A as application
  participant I as identity provider
  U->>A: open app
  A-->>U: redirect with client id, state, PKCE challenge
  U->>I: sign in with MFA
  I-->>U: redirect with code
  U->>A: code
  A->>I: code + verifier
  I-->>A: ID and access tokens
```
== concepts
- **Authentication and authorisation** — The first establishes who someone is; the second decides what that identity may do.
- **Factors** — Something you know, have or are; MFA needs different kinds, not two passwords.
- **OpenID Connect and OAuth** — OAuth 2.0 delegates access with access tokens, and OpenID Connect adds an ID token describing the sign-in.
- **SAML** — An older XML-based single sign-on standard still common in enterprise applications.
- **PKCE** — A one-time verifier that stops a stolen authorisation code being exchanged by someone else.
== example
A TOTP code is derived from a shared secret and the time; passkeys (WebAuthn) are bound to the site and resist phishing.

```bash
$ oathtool --totp -b JBSWY3DPEHPK3PXP
123456
$ curl -s https://accounts.google.com/.well-known/openid-configuration | python3 -m json.tool | head -4
```

The six digits change every 30 seconds, so yours will differ. The discovery document lists the provider's endpoints and keys.
== fail
**1. TOTP codes are always rejected.**

The clock is wrong on one side. Synchronise time.

**2. An ex-employee can still sign in.**

A local account bypasses SSO. Remove local accounts and automate deprovisioning.

**3. Tokens from another application are accepted.**

The audience and issuer are not checked.
== real
Keep two break-glass accounts with strong, separately stored factors and alert whenever they are used.
== quiz
? Which factor resists phishing best?
+ Passkey or security key
- SMS code
- Password question
- Longer password alone
= It only works on the genuine site.
? What must an API verify in a token besides the signature?
+ Issuer, audience and expiry
- Its colour
- Only its length
- Nothing
= A valid token for another app is not valid here.

@@ 3 Secrets management and Vault
== why
Secrets in code and files spread and never change. A secrets manager stores them encrypted, grants access by identity, records each read and can issue short-lived credentials on demand.

```mermaid
flowchart LR
  app["app authenticates with workload identity"] --> vault["Vault: policy check + audit"] --> dyn["create database user, 1 hour TTL"] --> db[("database")]
```
== concepts
- **Secret engine** — A Vault plugin mounted at a path that stores or generates a kind of secret.
- **Auth method** — The way a client proves identity, such as Kubernetes or AppRole, to receive a token carrying policies.
- **Policy** — Path rules listing capabilities; Vault denies anything not granted.
- **Lease** — A time limit on a dynamic secret, after which Vault revokes it unless renewed within its maximum.
- **Audit device** — A record of requests and responses, with sensitive values hashed by default.
== example
In a throwaway dev server only:

```bash
$ vault server -dev
$ export VAULT_ADDR=http://127.0.0.1:8200
$ vault kv put secret/shop db_password=example-only
$ vault kv get -field=db_password secret/shop
example-only
$ cat shop.hcl
path "secret/data/shop" { capabilities = ["read"] }
$ vault policy write shop shop.hcl
Success! Uploaded policy: shop
```

The KV version 2 policy path contains `data/`. Dev mode keeps everything in memory, unsealed, and must never hold real secrets.
== fail
**1. `permission denied` although a policy exists.**

The path lacks `data/` for KV v2, or the token has another policy.

**2. `Vault is sealed`.**

After a restart it must be unsealed, manually or with auto-unseal.

**3. Applications fail an hour later.**

The lease expired and was not renewed.
== real
The hardest part is the first credential; platform identity (Kubernetes service account, cloud role) avoids planting one.
== quiz
? Advantage of dynamic database credentials?
+ Each client gets its own short-lived user
- They never expire
- No database is needed
- They are stored in Git
= A leak is limited and traceable.
? What does a sealed Vault do?
+ Refuses to serve secrets until unsealed
- Deletes them
- Serves them without audit
- Exports them
= It cannot decrypt its storage.

@@ 4 TLS, certificates, and mTLS
== why
TLS encrypts traffic and proves the server's identity with a certificate signed by an authority the client trusts. Mutual TLS adds a client certificate, so both sides are identified.

```mermaid
sequenceDiagram
  participant C as client
  participant S as server
  C->>S: ClientHello (versions, SNI, key share)
  S-->>C: certificate chain + proof of private key
  C->>C: check name, dates, chain
  C->>S: finished, encrypted data follows
```
== concepts
- **Certificate authority chain** — A leaf is signed by an intermediate, which chains to a root already in the client's trust store.
- **Public and private key** — The certificate publishes the public key; possession of the private key is what the server proves.
- **TLS 1.3** — The current version, with a shorter handshake and forward secrecy from ephemeral key exchange for certificate-based sessions.
- **Revocation** — CRLs and OCSP can withdraw a certificate early, but checking varies between clients, so short lifetimes help.
- **Automated issuance** — The ACME protocol proves control of a name and renews certificates without manual steps.
== example
```bash
$ openssl s_client -connect example.com:443 -servername example.com </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -enddate
subject=CN = example.com
issuer=C = US, O = ...
notAfter=... GMT
$ openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=test' -addext 'subjectAltName=DNS:test' -keyout key.pem -out cert.pem
$ openssl verify -CAfile cert.pem cert.pem
cert.pem: OK
```

Clients match the host name against the subject alternative names, not the CN.
== fail
**1. `certificate has expired`.**

Automate renewal and alert days ahead.

**2. Works in a browser, fails in `curl` with "unable to get local issuer certificate".**

The server omits the intermediate certificate. Send the full chain.

**3. Hostname mismatch.**

The name is not in the SAN list.
== real
Never fix these by disabling verification (`curl -k`); that removes the protection entirely.
== quiz
? Where does a client look for the host name?
+ Subject Alternative Name
- Issuer
- Serial number
- Key size
= CN is no longer used for this by modern clients.
? What does mTLS add?
+ The client also presents a certificate
- No encryption
- A second server
- Longer expiry
= Both ends are authenticated.

@@ 5 Container and supply-chain security
== why
A container shares the host kernel, so what it may do matters, and so does where its image came from. Run as non-root, drop capabilities, keep the filesystem read-only, and verify what you deploy.

```mermaid
flowchart LR
  src --> ci["trusted CI"] --> scan --> sign --> reg --> admit{"signature and policy ok?"} --> run["restricted container"]
```
== concepts
- **Namespaces and cgroups** — Kernel features that limit what a container can see and how much it can consume.
- **Capabilities** — Root's powers split into separate permissions that can be dropped or added one at a time.
- **SBOM** — A software bill of materials lists components and versions, so you can tell quickly whether a new flaw affects you.
- **Signing** — A signature over the image digest lets deployment verify which pipeline or key approved it.
- **Provenance** — A signed statement of how and from what source an artifact was built.
== example
```bash
$ docker run --rm --read-only --cap-drop ALL --user 10001 --security-opt no-new-privileges alpine sh -c 'id; touch /x'
uid=10001 gid=0(root) groups=0(root)
touch: /x: Read-only file system
$ docker image inspect alpine --format '{{index .RepoDigests 0}}'
alpine@sha256:...
```

The group stays 0 unless you set it too (`--user 10001:10001`).
== fail
**1. The app fails on a read-only filesystem.**

It writes temporary files. Mount a tmpfs for that path only.

**2. A container mounts `/var/run/docker.sock`.**

That is control of the host. Remove it.

**3. A dependency is replaced by a malicious release.**

Pin versions and hashes, and review updates.
== real
Admission policy rejects privileged pods and unsigned images, so the rule does not depend on memory.
== quiz
? Why is mounting the Docker socket dangerous?
+ It allows starting privileged containers on the host
- It slows networking
- It deletes images
- It only shows logs
= Access to the daemon is root-equivalent.
? What does pinning by digest guarantee?
+ The same image content every time
- No vulnerabilities
- Automatic updates
- Smaller size
= The digest identifies the bytes.

@@ 6 SIEM, detection, and incident response
== why
A SIEM collects logs from many systems and runs detection rules across them. Response follows a cycle: prepare, detect and analyse, contain, eradicate and recover, then learn.

```mermaid
flowchart LR
  logs["auth, endpoint, network, cloud"] --> siem["parse and correlate"] --> alert --> ir["contain"] --> erad["eradicate, recover"] --> learn["improve rules"] --> siem
```
== concepts
- **Normalisation** — Mapping different log formats to common field names so one rule can cover many sources.
- **Correlation** — Joining events by user, host or time to find patterns no single event shows.
- **Detection tuning** — Adjusting a rule's scope and exclusions to reduce noise without losing the behaviour it targets.
- **Containment** — Actions such as isolating a host or revoking a token that stop spread while preserving evidence.
- **Chain of custody** — A record of who handled evidence and when, with hashes showing it was not altered.
== example
A Sigma rule is a portable description of a detection:

```bash
$ cat ssh_bruteforce.yml
title: Many failed SSH logins
status: experimental
logsource: {product: linux, service: auth}
detection:
  sel: {message|contains: 'Failed password'}
  condition: sel
level: low
$ grep -c 'Failed password' /var/log/auth.log
57
```

The rule selects the events; the threshold (how many, per source, in how long) is added as a correlation in your SIEM. Red Hat systems log to `/var/log/secure`.
== fail
**1. The attack happened and no rule saw it.**

The log source was never onboarded.

**2. Logs were deleted on the compromised host.**

Ship them off the host as they are written.

**3. Times cannot be lined up.**

No common time sync or time zone.
== real
Test each rule with a harmless event; an untested rule may never have matched anything.
== quiz
? Why forward logs off the host?
+ An attacker on the host cannot erase the copy
- It saves CPU
- Logs cannot be stored locally
- To encrypt the disk
= Central copies preserve evidence.
? Which phase comes right after detection and analysis?
+ Containment
- Lessons learned
- Preparation
- Marketing
= Stop the spread before cleaning.

@@ 7 WAF, DDoS, and edge protection
== why
The edge is where hostile traffic is cheapest to stop. A web application firewall inspects HTTP requests; rate limits slow abuse; large volumetric attacks need a provider with more capacity than the attacker.

```mermaid
flowchart LR
  net["internet"] --> cdn["CDN / DDoS absorption"] --> waf["WAF rules"] --> rl["rate limit"] --> app
```

A WAF is a safety net, not a fix for vulnerable code.
== concepts
- **Signature and rate rules** — One matches known attack patterns in a request; the other counts requests per client over time.
- **Volumetric, protocol and application attacks** — They exhaust bandwidth, connection state and server work respectively, and need different defences.
- **Anycast** — One address announced from many sites spreads traffic, including attack traffic, across them.
- **Caching at the edge** — Content served by the CDN never reaches the origin, which absorbs part of a flood.
- **False positive** — A legitimate request blocked by a rule, the main cost to measure before enforcing.
== example
```bash
$ cat ratelimit.conf
limit_req_zone $binary_remote_addr zone=login:10m rate=5r/m;
server {
  location /login {
    limit_req zone=login burst=3 nodelay;
    limit_req_status 429;
    proxy_pass http://app;
  }
}
$ for i in $(seq 6); do curl -s -o /dev/null -w '%{http_code} ' https://shop.example/login; done
200 200 200 200 429 429
```

One request plus a burst of three pass at once; the rest are refused until tokens refill.
== fail
**1. Legitimate users behind one office address are blocked.**

The limit is per IP. Raise it or key on account as well.

**2. The attacker goes straight to the origin address.**

Allow only the edge provider's ranges at the origin.

**3. A new WAF rule blocks real orders.**

Run it in log-only mode first.
== real
Have the provider contacts and the "under attack" settings written down before you need them.
== quiz
? What does a WAF inspect?
+ HTTP requests
- Disk blocks
- CPU instructions
- Git history
= It works at the application layer.
? Why restrict the origin to the edge's addresses?
+ So attackers cannot bypass the protection
- To speed up DNS
- TLS requires it
- To save storage
= A reachable origin ignores the WAF.

@@ 8 Compliance frameworks (SOC2, ISO)
== why
Customers need assurance without auditing you themselves. SOC 2 is an attestation report by an auditor against trust service criteria; ISO/IEC 27001 certifies a management system for information security. Both ask: do you do what you say, and can you show it?

```mermaid
flowchart LR
  risk["risk assessment"] --> ctrl["controls"] --> evid["evidence over time"] --> audit["auditor tests samples"] --> fix["corrective actions"] --> risk
```
== concepts
- **Control** — A safeguard or process that reduces a stated risk and can be tested.
- **Trust services criteria** — Security, availability, processing integrity, confidentiality and privacy; SOC 2 always includes security.
- **Statement of Applicability** — The ISO 27001 document listing which Annex A controls apply and why others are excluded.
- **Control owner** — The named person accountable for operating the control and producing its evidence.
- **Scope** — The systems, people and locations covered, which a reader must check before relying on a report or certificate.
== example
| Control | Evidence | Frequency |
|---|---|---|
| Access removed on leaving | ticket and directory log | each leaver |
| Changes reviewed | pull request approvals | each change |
| Backups restorable | restore test record | quarterly |

```bash
$ gh pr list --state merged --limit 100 --json number,reviews --jq '[.[]|select([.reviews[]|select(.state=="APPROVED")]|length==0)|.number]'
[208]
```

One merged change had no approval: better found by you than by the auditor.
== fail
**1. Evidence is assembled the week before the audit.**

Collect it continuously.

**2. Policies describe a process nobody follows.**

Write what you do, then improve it.

**3. "Compliant" is treated as "secure".**

The standard is a floor.
== real
A SOC 2 Type I looks at design at a point in time; Type II tests operation over a period.
== quiz
? What does SOC 2 Type II add over Type I?
+ Testing that controls operated over a period
- A second company
- A penetration test only
- A certificate of zero risk
= Time is the difference.
? ISO 27001 certifies?
+ An information security management system
- A single server
- A programming language
- A firewall model
= It covers how security is managed.

@@ 9 Purple-team exercises
== why
Defences that were never exercised are assumptions. Running a known technique against a test system, with defenders watching, shows what is prevented, logged and alerted.

```mermaid
flowchart LR
  t["technique, e.g. T1053 scheduled task"] --> run --> p{"prevented?"} --> l{"logged?"} --> a{"alerted?"} --> gap["fix the first 'no'"]
```
== concepts
- **MITRE ATT&CK** — A public catalogue of adversary tactics and techniques that gives both teams a shared vocabulary.
- **Rules of engagement** — The written authorisation, targets, time window, limits and stop contact for the exercise.
- **Atomic test** — A small, repeatable action that exercises one technique and has a defined cleanup.
- **Telemetry gap** — Activity that leaves no record, which no rule can detect until collection is added.
- **Retest** — Running the same technique after a fix to prove the gap is closed.
== example
With authorisation, on a test host, create and detect a persistence entry:

```bash
$ echo '* * * * * /bin/true # purple-test' | crontab -
$ crontab -l
* * * * * /bin/true # purple-test
$ sudo grep -i 'crontab' /var/log/auth.log /var/log/syslog | tail -2
$ crontab -r
```

The first line replaces your user's crontab and the last removes it, so use a throwaway account. If the search finds nothing, you have no record of this persistence: add file monitoring on the cron directories.
== fail
**1. Testing on production without telling anyone.**

Agree scope and contacts.

**2. Artefacts are left behind.**

Clean up and confirm.

**3. Only the alert is checked.**

Also check that someone knew what to do with it.
== real
Record results per technique and repeat after every significant change to logging.
== quiz
? What should follow every test action?
+ Cleanup and a check that it is gone
- Leaving it for the next test
- Deleting the logs
- Rebooting production
= Test artefacts can become real weaknesses.
? Why check prevented, logged and alerted separately?
+ Each can fail independently
- They are the same
- Only alerts matter
- Logs are optional
= It tells you which layer to fix.

@@ 10 Security automation in CI/CD
== why
Manual review cannot keep up with frequent releases. Pipelines can run secret, code, dependency, image and infrastructure checks on each change and block only what is worth blocking.

```mermaid
flowchart LR
  pr --> s["secrets"] --> sast --> sca["dependencies"] --> iac["IaC scan"] --> img["image scan"] --> gate{"policy"} --> deploy
```
== concepts
- **SAST and DAST** — Static analysis reads source code; dynamic testing probes a running application.
- **Software composition analysis** — Compares declared dependencies with vulnerability databases.
- **Secret scanning** — Searches commits and history for credentials; a found secret must be rotated, not only deleted.
- **OIDC federation** — Pipeline jobs exchange a signed identity token for short-lived cloud credentials, so no long-lived key is stored.
- **Gate policy** — A written rule for which severities block, plus how exceptions are approved and when they expire.
== example
```bash
$ cat security.yml
on: [pull_request]
permissions: {contents: read}
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install bandit pip-audit
      - run: bandit -r app
      - run: pip-audit -r requirements.txt
```

Give the job read-only permission, and pin third-party actions to a full commit hash in real pipelines: a tag can be moved.
== fail
**1. The scanner fails and the pipeline still passes.**

`|| true` or `continue-on-error` hid it.

**2. The pipeline itself is the target.**

Limit its permissions and protect workflow changes with review.

**3. Developers cannot act on the output.**

Show file, line and fix.
== real
Start in report mode, remove noise, then make high findings blocking.
== quiz
? Why pin actions to a commit hash?
+ A tag can be moved to different code
- Hashes run faster
- Tags are not allowed
- To skip review
= The hash identifies exactly what runs.
? A check is wrapped in "|| true". Effect?
+ It can never fail the pipeline
- It runs twice
- It blocks more
- Nothing changes
= The exit status is discarded.
