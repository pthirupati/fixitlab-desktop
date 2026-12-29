@@ iam-identity-zero-hero-m01-identity-lifecycle
summary: Create, change and remove accounts from one source of truth so access follows the person's job.
minutes: 30
== overview
An identity is the record that stands for a person or a program; an account is its login in a particular system. The identity lifecycle is usually described as joiner, mover, leaver: create access when someone starts, change it when their job changes, and remove it when they go.

The problem it solves is access that outlives its reason. A contractor who left in March still has a VPN account. An engineer who moved to finance can still restart production databases. Attackers like such accounts because nobody is watching them.

It matters because lifecycle is where most access is decided, long before any firewall or MFA prompt. The fix is an authoritative source, usually the HR system for employees and a sponsor register for contractors, that drives every other system.

Full automation is not worth building for a five-person team with three applications; a written checklist, followed and signed, works. It stops working once you cannot remember every system a person can reach.
== how
The source system emits events: hired, changed department, terminated. An identity provider (IdP) or governance tool turns each into actions in target systems, using mapping rules such as "department is payments, so add to group `eng-payments`". Applications are updated by SCIM 2.0 (a standard HTTP and JSON API for users and groups), by vendor connectors, by scripts, or by a ticket to a human.

SCIM represents a user as a resource with `userName`, `active` and attributes. Deprovisioning is commonly a PATCH setting `active` to `false`, which keeps history.

| Event | Must happen | Often forgotten |
|---|---|---|
| Joiner | account, groups, MFA enrolment | an end date for contractors |
| Mover | add new access | remove the old access |
| Leaver | disable sign-in | sessions, tokens, SSH keys, shared secrets |

Disabling is not the same as deleting. Disable immediately, keep the account for the period your policy and investigations need, then delete and never reissue the identifier to someone else.

Reconciliation closes the loop: regularly list the accounts that really exist in each system and compare them with the source. Provisioning events show what should have happened; reconciliation shows what did.

> [!GOTCHA] Disabling a user in the IdP stops new single sign-on logins. Existing application sessions, API tokens, personal access tokens and local accounts can keep working until each is revoked.
== diagram flow | Leaver processing
HR record :: termination date and time set
IdP :: account disabled and sessions revoked
Applications :: SCIM deactivation or ticket
Local credentials :: hosts, tokens and keys removed
Reconciliation :: proves nothing was left behind
== walkthrough
Deactivate a user through SCIM, do the same on a Linux host where no connector exists, then reconcile the host against the HR export.
== example Deactivate over SCIM
The base URL and token come from the application. The response is the updated resource.

```bash
$ curl -s -X PATCH https://app.example.com/scim/v2/Users/2819c223 \
  -H "Authorization: Bearer $SCIM_TOKEN" -H 'Content-Type: application/scim+json' \
  -d '{"schemas":["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
       "Operations":[{"op":"replace","path":"active","value":false}]}' | jq '{userName, active}'
{
  "userName": "jdoe@example.com",
  "active": false
}
```
== example Lock out a leaver on a Linux host
`usermod -L` only disables the password. Expiring the account also stops public key logins.

```bash
$ sudo usermod --lock --expiredate 1 jdoe
$ sudo passwd -S jdoe
jdoe L 2026-06-02 0 99999 7 -1
$ sudo chage -l jdoe | grep 'Account expires'
Account expires						: Jan 02, 1970
$ sudo loginctl terminate-user jdoe
```
== example Reconcile host accounts against HR
`comm -23` prints names present on the host and missing from the active list.

```bash
$ sort hr_active.txt > /tmp/hr.txt
$ getent passwd | awk -F: '$3>=1000 && $3<65000 {print $1}' | sort > /tmp/host.txt
$ comm -23 /tmp/host.txt /tmp/hr.txt
jdoe
oldbackup
```
== fail A former employee can still log in with an SSH key
cause: Offboarding locked the password only. Key authentication does not use the password, so the lock had no effect on it.
fix: Expire the account, remove or move the `authorized_keys` file, end running sessions and check for keys the person added to other accounts.
check: sudo journalctl -u ssh --since today | grep 'Accepted publickey for jdoe'
```output
Dec 29 08:14:52 db02 sshd[4411]: Accepted publickey for jdoe from 198.51.100.23 port 50114 ssh2: ED25519 SHA256:Ff3k...
```
== fail A mover keeps administrator rights in the old team
cause: The provisioning rule adds groups from the new department but never removes groups that were granted by hand.
fix: Make role-derived groups fully managed by rules, give manual grants an expiry, and run a review for every transfer.
check: id mkumar
```output
uid=1043(mkumar) gid=1043(mkumar) groups=1043(mkumar),27(sudo),2010(finance)
```
== fail SCIM provisioning creates a second account for an existing person
cause: The matching attribute differs, for example the application stores an old email address as `userName`, so the lookup finds nothing and creates a new user.
fix: Match on a stable identifier such as `externalId` from the source system, and merge the duplicate after checking which holds the data.
check: curl -s -G https://app.example.com/scim/v2/Users -H "Authorization: Bearer $SCIM_TOKEN" --data-urlencode 'filter=userName eq "jdoe@example.com"' | jq .totalResults
```output
0
```
== practice
On a test VM create two users with SSH keys and group memberships. Write a leaver script that expires the account, ends sessions, moves `authorized_keys` aside and records what it did. Verify that a key login is refused afterwards, that the script can be run twice without errors, and that `comm` no longer reports unexpected accounts once you add the HR exception list.
== real
Companies usually automate the IdP and the twenty applications that matter most, and leave a ticket queue for the rest; that queue is where leavers are missed. Urgent terminations need a separate immediate path that does not wait for the nightly HR sync. Contractors are the common gap, so every non-employee identity gets a named sponsor and an end date that disables it unless renewed.
== takeaways
- Drive accounts from one authoritative source per population.
- Movers need removal of access as much as addition.
- Leaver work includes sessions, keys and tokens, not only the password.
- Reconcile real accounts against the source on a schedule.

> [!TIP] Time one leaver from HR click to last credential revoked. That number is more informative than any statement that offboarding is automated.
== quiz
? A user was locked with `usermod -L` but still connects by SSH. Why?
+ The lock applies to the password and key authentication does not use it
- The lock takes effect only after the next reboot
- SSH reads users from the IdP instead of the host
- The command locks the home directory but not the account
= Expire the account and remove keys as well.
? What does reconciliation find that provisioning logs cannot?
+ Accounts that exist although no event ever asked for them
- The time at which HR recorded a termination
- Which SCIM schema an application supports
- The password policy of the target system
= It compares reality with the source, including hand-made accounts.
? An employee moves from operations to sales. What is the key control?
+ Remove access tied to the old role as the new access is granted
- Delete the identity and create a new one
- Require a new password on the next sign-in
- Keep both sets of access until the yearly review
= Keeping both produces privilege accumulation.
? Why disable before deleting a leaver's account?
+ Ownership and audit history remain available while sign-in is blocked
- Deleting an account does not stop it from signing in
- Directories forbid deletion for thirty days
- Disabled accounts are removed from all groups automatically
= Immediate disablement removes risk; later deletion follows the retention policy.
? The IdP account is disabled but a CI token created by the leaver still works. What is missing?
+ Revocation of credentials that the application issued itself
- A longer password history in the directory
- A second MFA factor on the disabled account
- A SCIM create event for the token
= Long-lived tokens are validated by the application, not by each new SSO login.
@@ iam-identity-zero-hero-m02-authentication-factors-and-mfa
summary: Understand what each factor really resists, verify one-time codes and require phishing-resistant sign-in.
minutes: 30
== overview
Authentication answers "are you who you claim to be". Factors are something you know (password, PIN), something you have (phone, security key) and something you are (fingerprint, face). Multi-factor authentication requires at least two kinds, so a stolen password alone is not enough.

It solves the reuse and phishing of passwords, the most common way into accounts. But factors differ greatly in strength. A code typed into a web page can be typed into a fake page. A push notification can be approved by a tired user. A passkey or security key signs a challenge bound to the real site's domain and cannot be replayed to another one.

Do not add a second prompt to unattended processes; a script cannot hold a factor honestly, and workloads need their own credentials. Do not treat two passwords, or a password and a security question, as MFA.
== how
**HOTP** (RFC 4226) computes an HMAC over a shared secret and a counter and truncates it to digits. **TOTP** (RFC 6238) uses the current time divided into steps, normally 30 seconds, as the counter. The server holds the same secret, so the secret must be protected like a password database, and it accepts a small window of steps to tolerate clock drift.

**WebAuthn/FIDO2** uses a key pair. The private key stays in the authenticator or passkey provider; the server stores only the public key. The browser includes the site's origin in what gets signed, which is why a look-alike domain gets nothing usable. A local PIN or biometric unlocks the key and is never sent to the server.

| Method | Phishable | Main weakness |
|---|---|---|
| SMS code | yes | SIM swap, interception |
| TOTP app | yes | real-time relay |
| Push approve | yes | prompt fatigue |
| Push with number match | yes, harder to abuse | real-time relay |
| FIDO2 key or passkey | no | loss and recovery process |

NIST SP 800-63B-4 treats SMS and voice codes as restricted and expects phishing-resistant options to be offered at assurance level 2; level 3 requires a non-exportable key.

> [!GOTCHA] The recovery path is part of the factor. A helpdesk that resets MFA after a friendly phone call makes the security key on the account irrelevant.
== diagram flow | A WebAuthn sign-in
Server :: sends a random challenge
Browser :: adds the true origin of the page
Authenticator :: user verifies locally, key signs
Server :: checks signature with the stored public key
Session :: issued, and must itself be protected
== walkthrough
Generate codes from the published RFC test secret, see how a few seconds change a TOTP, and require two methods for SSH.
== example HOTP codes for the RFC 4226 test secret
The secret is the ASCII string `12345678901234567890` written in hex. Never use it for a real account.

```bash
$ oathtool --hotp --counter=0 --window=2 3132333435363738393031323334353637383930
755224
287082
359152
```
== example Two seconds apart, two different TOTP steps
These times are RFC 6238 test vectors that fall either side of a 30-second boundary.

```bash
$ oathtool --totp --digits=8 --now="2005-03-18 01:58:29 UTC" 3132333435363738393031323334353637383930
07081804
$ oathtool --totp --digits=8 --now="2005-03-18 01:58:31 UTC" 3132333435363738393031323334353637383930
14050471
```
== example Require a key and a code for SSH
With the PAM module from `libpam-google-authenticator` enabled for `sshd`, this demands both. Keep an existing session open while testing.

```bash
$ grep -r -E '^(KbdInteractiveAuthentication|AuthenticationMethods)' /etc/ssh/sshd_config.d/
/etc/ssh/sshd_config.d/10-mfa.conf:KbdInteractiveAuthentication yes
/etc/ssh/sshd_config.d/10-mfa.conf:AuthenticationMethods publickey,keyboard-interactive
$ sudo sshd -T | grep -i '^authenticationmethods'
authenticationmethods publickey,keyboard-interactive
```
== fail Correct codes from the app are always rejected
cause: The server or phone clock is off by more than the accepted window, so both compute different time steps.
fix: Synchronise the server with NTP and let the phone set time automatically. Do not widen the window to hide drift.
check: timedatectl show -p NTPSynchronized
```output
NTPSynchronized=no
```
== fail A user receives repeated push prompts at night
cause: Someone holds the correct password and is hoping the user approves one of the prompts (MFA fatigue, ATT&CK T1621).
fix: Block the attempts, reset the password, require number matching or move to security keys, and limit prompts per user. Check sign-in logs for an approval.
check: jq -r 'select(.user=="jdoe" and .factor=="push") | .result' idp-signin.jsonl | sort | uniq -c
```output
      1 approved
     14 denied
```
== fail Accounts with MFA are still taken over after a phishing page
cause: A proxy page relayed the password and code, then kept the session cookie the real site issued (adversary in the middle).
fix: Require FIDO2 or passkeys for high value accounts, bind access to managed devices, shorten sessions and revoke all sessions of affected users.
check: jq -r 'select(.session=="s-77ab") | .ip' app-access.jsonl | sort -u
```output
198.51.100.23
203.0.113.77
```
== practice
Enrol a TOTP secret for a test user, then produce codes with `oathtool --totp -b <secret>` and compare them with a phone app; they should match in the same 30-second step. Set the VM clock five minutes ahead and observe the failure. If you have a security key or passkey, register it on a test account and confirm that sign-in is not offered on a different domain.
== real
Rollouts go in order of risk: administrators and IdP managers first with two security keys each, then finance and engineering, then everyone. The hard part is recovery and enrolment, not the technology: identity must be proven when someone loses a device, and legacy protocols that cannot do MFA, such as basic authentication for mail, have to be switched off or attackers simply use them.
== takeaways
- Count kinds of factor, not number of prompts.
- Codes and pushes can be relayed; origin-bound keys cannot.
- TOTP depends on a shared secret and accurate clocks.
- Protect enrolment and recovery as carefully as sign-in.

> [!TIP] Register two authenticators per privileged user on day one. It removes most of the pressure to keep a weak fallback method.
== quiz
? Why does a FIDO2 passkey resist a look-alike login page?
+ The signature covers the origin, so it is useless for the real site
- The passkey encrypts the password before it is sent
- The key only works on one specific network address
- The server sends a new public key at every sign-in
= The browser supplies the true origin and the credential is scoped to the real domain.
? TOTP codes fail for every user of one server. What is the likely cause?
+ The server clock has drifted out of the accepted window
- All phone apps lost their secrets at once
- The HMAC algorithm expires every thirty days
- Users are typing codes from the previous account
= A fault common to all users points at the shared side of the calculation.
? Which pair is true multi-factor authentication?
+ A security key and its local PIN
- A password and a second password
- A password and a security question
- A username and a long passphrase
= The key is possession and the PIN is knowledge.
? A user got twenty push prompts and approved one. What should happen first?
+ Revoke the user's sessions and reset the credential
- Ask the user to reinstall the authenticator app
- Raise the number of prompts allowed per hour
- Wait for the next access review to confirm
= An approval means the attacker probably holds a live session.
? Which assumption about SMS codes is wrong?
+ That they are phishing resistant because they arrive on a separate device
- That they can be diverted by moving the phone number to another SIM
- That a fake page can ask the user to type the code
- That they are weaker than a hardware security key
= A separate channel does not stop the user entering the code into a fake site.
@@ iam-identity-zero-hero-m03-sso-with-saml-and-oidc
summary: Follow a federated login, read the tokens and fix the usual trust, clock and audience errors.
minutes: 40
== overview
Single sign-on (SSO) lets one identity provider (IdP) authenticate users for many applications. The application, called a service provider in SAML and a relying party in OpenID Connect, never sees the password; it receives a signed statement that says who signed in.

It solves password sprawl and makes control central: MFA and disablement are enforced in one place. SAML 2.0 uses signed XML and is common in enterprise web applications. OpenID Connect (OIDC) is a layer on OAuth 2.0 using JSON Web Tokens and suits web, mobile and API use.

The trade-off is concentration. A compromised or unavailable IdP affects everything behind it. Keep a small number of guarded emergency accounts outside SSO, and do not use an OAuth access token as proof of login: authorisation and authentication are different jobs, and the ID token exists for the second.
== how
In the OIDC authorization code flow with PKCE, the application redirects the browser to the IdP with a `state` value, a `nonce` and a hash of a random code verifier. After authentication the IdP redirects back with a one-time code. The application exchanges the code, plus the verifier, for tokens. It then validates the ID token: signature against the IdP's published keys, `iss`, `aud`, `exp` and `nonce`.

In SAML the service provider sends an AuthnRequest and the IdP posts a Response containing an Assertion to the Assertion Consumer Service URL. The service provider checks the XML signature, issuer, audience restriction, recipient and validity times.

| Item | SAML | OIDC |
|---|---|---|
| Message | XML assertion | JWT ID token |
| Trust setup | metadata with certificate | discovery URL and client ID |
| Key rotation | often manual | published JWKS |
| User identifier | NameID | `sub` |

Link accounts on the stable identifier (`sub`, or a persistent NameID), not on an email address that can change or be reassigned. Single logout is patchy, so application sessions need their own lifetime.

> [!GOTCHA] Decoding a JWT proves nothing. Anyone can write the payload. A token is trustworthy only after the signature, issuer, audience and expiry have all been verified by a maintained library.
== diagram flow | OIDC authorization code flow with PKCE
Application :: redirects with state, nonce and challenge
IdP :: authenticates the user, applies MFA
Redirect back :: one-time authorization code
Token request :: code plus PKCE verifier
Validation :: signature, issuer, audience, expiry, nonce
== walkthrough
Read the provider's discovery document, decode a token to see its claims while troubleshooting, and check the SAML signing certificate before it expires.
== example Discovery tells the client where everything is
This is a Keycloak realm; other providers publish the same well-known path.

```bash
$ curl -s https://sso.example.com/realms/corp/.well-known/openid-configuration \
  | jq '{issuer, authorization_endpoint, token_endpoint, jwks_uri}'
{
  "issuer": "https://sso.example.com/realms/corp",
  "authorization_endpoint": "https://sso.example.com/realms/corp/protocol/openid-connect/auth",
  "token_endpoint": "https://sso.example.com/realms/corp/protocol/openid-connect/token",
  "jwks_uri": "https://sso.example.com/realms/corp/protocol/openid-connect/certs"
}
```
== example Look inside a test token
For debugging only, on a test token. This does not verify it.

```bash
$ jq -R 'split(".")[1] | gsub("-";"+") | gsub("_";"/") | @base64d | fromjson
    | {iss, aud, sub, exp, amr}' id_token.txt
{
  "iss": "https://sso.example.com/realms/corp",
  "aud": "grafana",
  "sub": "8c1f2b60-5a0e-4a57-9d55-1f0a7f3b2c11",
  "exp": 1798538400,
  "amr": [
    "pwd",
    "otp"
  ]
}
```
== example Find the SAML certificate expiry
The IdP metadata carries the signing certificate as base64.

```bash
$ { echo '-----BEGIN CERTIFICATE-----'
    xmllint --xpath 'string(//*[local-name()="X509Certificate"])' idp-metadata.xml | tr -d ' \n' | fold -w 64
    echo; echo '-----END CERTIFICATE-----'; } | openssl x509 -noout -enddate
notAfter=Jan 15 12:00:00 2027 GMT
```
== fail Login fails with a redirect URI error at the IdP
cause: The URI the application sends differs from the registered one, often by scheme, trailing slash or an internal host name behind a proxy.
fix: Register the exact public URI and make the application build it from the forwarded headers. Do not register wildcards to silence the error.
check: curl -s -o /dev/null -w '%{redirect_url}\n' https://grafana.example.com/login/generic_oauth | tr '&' '\n' | grep redirect_uri
```output
redirect_uri=http%3A%2F%2Fgrafana%3A3000%2Flogin%2Fgeneric_oauth
```
== fail SAML response rejected as not yet valid or expired
cause: The clocks of the IdP and the service provider differ by more than the allowed skew.
fix: Synchronise both with NTP and allow only a small tolerance such as a few minutes.
check: chronyc tracking | grep 'System time'
```output
System time     : 412.338012695 seconds slow of NTP time
```
== fail Every SAML login breaks on one morning
cause: The IdP signing certificate was rotated or expired and the service provider still trusts only the old one.
fix: Upload the new certificate or metadata before the switch; where supported, trust both during the overlap.
check: grep -c 'KeyDescriptor use="signing"' idp-metadata.xml
```output
1
```
== practice
Run Keycloak locally in development mode, create a realm, a user and a client with PKCE required, and sign in with any OIDC-capable application or test client. Decode the ID token and explain each claim. Then break it on purpose: register a wrong redirect URI and shorten the token lifetime, and record the exact error for each.
== real
Enterprises run hundreds of integrations, so they standardise: one template per protocol, groups sent as claims under agreed names, and an inventory of certificate and client secret expiry dates with owners. Large group lists can overflow headers or be truncated by the IdP, so send only the groups an application needs. Applications without SSO support are put behind an authenticating proxy or tracked as exceptions.
== takeaways
- The application receives a signed assertion, never the password.
- Validate signature, issuer, audience, expiry and nonce; decoding is not validating.
- Identify users by a stable subject, not by email.
- Watch certificate and secret expiry dates.

> [!TIP] When SSO breaks, capture the exact request and response (browser developer tools) before changing settings. Most faults are one mismatched string.
== quiz
? An API accepts a JWT issued for a different application. Which check is missing?
+ Validation of the audience claim
- Validation of the token's encoding
- A redirect from the API to the IdP
- A nonce in every API request
= Without an audience check, any token from the same issuer is accepted.
? What does PKCE protect against?
+ An intercepted authorization code being redeemed by someone else
- A user choosing a weak password at the IdP
- The IdP signing key being stolen
- A session cookie being copied from the browser
= Only the client holding the original verifier can exchange the code.
? Why link accounts on `sub` instead of email?
+ Email addresses can change or be given to another person later
- Email claims are never included in ID tokens
- The subject is shorter and therefore faster to index
- Email cannot be transported over TLS
= A reassigned address would inherit the previous owner's account.
? Users are disabled in the IdP but remain logged in to one application. Why?
+ The application keeps its own session until that session expires
- The IdP cannot disable users who already signed in once
- SAML assertions never expire
- The application stores the user's IdP password
= SSO controls new logins; existing sessions need expiry or revocation.
? A SAML error says the audience is invalid. What is wrong?
+ The assertion names an entity ID different from the service provider's
- The user is not a member of any group
- The signing certificate has the wrong key size
- The browser blocked the redirect back
= The audience restriction must equal the configured entity ID exactly.
@@ iam-identity-zero-hero-m04-rbac-and-abac-models
summary: Design roles and attribute rules that express least privilege without multiplying into chaos.
minutes: 35
== overview
Authorisation decides what an authenticated identity may do. **Role-based access control (RBAC)** grants permissions to roles and roles to people: `payments-readonly` can view payment logs. **Attribute-based access control (ABAC)** evaluates a rule over attributes of the subject, resource, action and environment: allow if the user's team equals the resource's team and the device is managed.

Both replace permissions assigned person by person, which cannot be reviewed and only ever grow. RBAC is easy to explain and audit: list a role's members and permissions. ABAC handles many similar resources without a role for each.

Do not use ABAC when the attributes are not trustworthy. If anyone can edit a resource tag, anyone can grant themselves access. Do not create a role per person or per exception; that is individual assignment with a longer name.
== how
An enforcement point asks a decision function whether subject, action and resource are allowed. In RBAC the answer comes from stored bindings. Kubernetes RBAC is purely additive: Roles list verbs on resources, RoleBindings attach them in a namespace, and there is no deny rule. In AWS, IAM evaluates policies where conditions on tags give ABAC behaviour and an explicit deny overrides any allow.

| Question | RBAC | ABAC |
|---|---|---|
| Who can access X | list bindings | evaluate rules over attributes |
| New project | often new roles | tag it, no policy change |
| Failure mode | role explosion | bad or missing attributes |
| Audit effort | low | higher, needs test cases |

**Role explosion** is arithmetic: 8 job functions, 20 teams and 3 environments give 480 roles. A common design keeps a few roles for the job function and lets attributes narrow the scope.

**Separation of duties** adds constraints: the person who creates a payment must not approve it. It can be static (never hold both roles) or dynamic (not both for the same transaction).

> [!GOTCHA] Missing attributes must deny. A rule like "deny if resource team differs from user team" allows everything when both values are absent and compared as equal or undefined.
== diagram flow | An authorisation decision
Request :: subject, action, resource, context
Enforcement point :: blocks until a decision arrives
Policy :: roles, bindings or attribute rules
Attributes :: from IdP, resource tags and device
Decision :: allow or deny, and logged
== walkthrough
Check a Kubernetes role for what it allows and what it does not, then write an attribute rule in Rego and test both outcomes.
== example A namespaced read-only role
The bindings go to a group from the IdP, not to individuals.

```bash
$ kubectl -n payments create role log-reader --verb=get,list,watch --resource=pods,pods/log
role.rbac.authorization.k8s.io/log-reader created
$ kubectl -n payments create rolebinding log-reader --role=log-reader --group=payments-devs
rolebinding.rbac.authorization.k8s.io/log-reader created
$ kubectl -n payments auth can-i get pods --subresource=log --as=ana --as-group=payments-devs
yes
$ kubectl -n payments auth can-i delete pods --as=ana --as-group=payments-devs
no
```
== example An attribute rule in Rego
Default deny, then one rule. `object.get` with distinct defaults stops two missing values from matching.

```text
# policy.rego
package docs

default allow := false

allow if {
    input.action == "read"
    object.get(input.user, "team", "no-user-team") == object.get(input.resource, "team", "no-resource-team")
}
```
== example Evaluate one allowed and one denied input
The second input has no team on the resource.

```bash
$ echo '{"action":"read","user":{"team":"pay"},"resource":{"team":"pay"}}' \
  | opa eval --format raw --stdin-input --data policy.rego data.docs.allow
true
$ echo '{"action":"read","user":{"team":"pay"},"resource":{}}' \
  | opa eval --format raw --stdin-input --data policy.rego data.docs.allow
false
```
== fail A user has more access than their role shows
cause: Permissions are the union of every binding, including group memberships and cluster-wide bindings that are not visible in the namespace.
fix: Enumerate effective permissions, remove the broad ClusterRoleBinding and grant narrowly per namespace.
check: kubectl get clusterrolebindings -o json | jq -r '.items[] | select(.subjects[]?.name=="payments-devs") | .metadata.name + " -> " + .roleRef.name'
```output
legacy-dev-access -> cluster-admin
```
== fail Forbidden although a Role grants the verb
cause: The binding is in another namespace, the subresource is not listed, or the group name differs from the one the authenticator sends.
fix: Compare the groups of the real identity with the binding subject and include subresources such as `pods/log` explicitly.
check: kubectl auth whoami -o jsonpath='{.status.userInfo.groups}'
```output
["pay-devs","system:authenticated"]
```
== fail Tag-based access lets a developer read another team's data
cause: The developer's role may also change the tags the rule trusts, so they relabel the resource as their own.
fix: Restrict tagging permissions for security attributes and alert on changes to them.
check: aws iam simulate-principal-policy --policy-source-arn arn:aws:iam::111122223333:role/dev --action-names ec2:CreateTags --query 'EvaluationResults[0].EvalDecision' --output text
```output
allowed
```
== practice
Model access for three teams, two environments and the job functions viewer, operator and admin. First count the roles pure RBAC needs, then design a hybrid with three roles and a team attribute. Implement the hybrid in Rego with at least six test inputs, including a missing attribute and a production write by a viewer, and confirm each result matches your table.
== real
Most organisations settle on coarse RBAC through IdP groups, with attributes for environment and team. Roles get an owner and a description, and unused ones are deleted using access logs. Policy kept as code is reviewed like any change and tested with examples of both allow and deny. The recurring struggle is data quality: an HR reorganisation that renames teams can remove access from hundreds of people overnight.
== takeaways
- Bind roles to groups, not to individual people.
- RBAC is easy to enumerate; ABAC scales across similar resources.
- Deny by default, especially when attributes are missing.
- Whoever can edit the attributes controls the access.

> [!TIP] Name roles after the task they permit, such as `invoice-approver`, not after a person or team nickname. Reviewers can then judge whether a member needs that task.
== quiz
? How can you remove one permission from a user who receives it through a second Kubernetes binding?
+ Change or delete that binding, because RBAC has no deny rule
- Add a Role with a deny verb in the namespace
- Order the bindings so the restrictive one is last
- Annotate the user object with the denied verb
= Permissions are the union of all bindings.
? 6 job functions, 15 teams and 4 environments use one role per combination. How many roles?
+ 360
- 25
- 90
- 150
= Six times fifteen times four is 360.
? What is the main precondition for safe ABAC?
+ Only trusted processes can set the attributes used in decisions
- Every resource has the same owner
- Users hold no group memberships at all
- Policies are stored only in the application database
= Attribute integrity is the security boundary.
? A rule compares two team attributes and both are absent. What should the outcome be?
+ Deny, because nothing proves the user owns the resource
- Allow, because the values are equal
- Allow with a warning in the audit log
- Retry until the attributes appear
= Absence of evidence must not grant access.
? Which is separation of duties?
+ The requester of a change cannot also approve it
- Developers and operators use different password lengths
- Each team has its own log storage
- Administrators sign in from a separate subnet only
= It splits a sensitive action between two identities.
@@ iam-identity-zero-hero-m05-cloud-iam-aws-azure-gcp
summary: Compare how AWS, Azure and Google Cloud grant access and find out why a call is allowed or denied.
minutes: 45
== overview
Cloud IAM controls every API call that creates, reads or destroys infrastructure. A single over-broad grant can expose a whole account, so the cloud's permission model is often the real security perimeter.

All three large providers answer the same question (may this principal do this action on this resource) with different objects. Learning the differences prevents the classic mistake of carrying one cloud's habits into another, such as expecting a deny to work the same way or forgetting that a grant is inherited by everything below it.

Start with managed or predefined roles to get moving, then narrow using access data. Do not hand-write hundreds of minimal policies before you know what the workload calls, and do not leave the broad grant in place once you do.
== how
**AWS**: identity-based and resource-based policies are JSON documents. Every request is denied by default; an allow is required, and any explicit deny wins. Service control policies, resource control policies, permissions boundaries and session policies limit what an allow can achieve; they do not grant.

**Azure**: Microsoft Entra ID holds identities. Azure RBAC assigns a role definition to a principal at a scope (management group, subscription, resource group, resource), and it is inherited downwards. Assignments add up; deny assignments exist but are created by Azure features rather than written freely. Entra directory roles are a separate system from Azure resource roles.

**Google Cloud**: allow policies bind roles to principals on an organisation, folder, project or resource, and are inherited. Deny policies and principal access boundary policies are separate tools.

| Concept | AWS | Azure | Google Cloud |
|---|---|---|---|
| Container | account | subscription | project |
| Guardrail | SCP, boundary | Azure Policy, management groups | organisation policy, deny policy |
| Workload identity | role | managed identity | service account |
| Activity log | CloudTrail | Activity log | Cloud Audit Logs |

> [!GOTCHA] `iam:PassRole` combined with permission to create compute lets a user launch something that runs as a more powerful role. The same idea exists as "act as" on a Google service account. Scope it to specific roles.
== diagram flow | AWS evaluation in one account, simplified
Explicit deny :: any matching deny ends the request
Organisation guardrails :: SCP and RCP must permit
Identity or resource policy :: an allow must exist
Boundary and session policy :: must also permit where set
Result :: allowed, otherwise implicitly denied
== walkthrough
Ask each cloud what a principal can do, instead of reading policy documents and guessing.
== example Simulate AWS decisions
The simulator distinguishes a missing allow from an explicit deny. It does not model every condition, so confirm with a real call in a test account.

```bash
$ aws iam simulate-principal-policy \
  --policy-source-arn arn:aws:iam::111122223333:role/app-reader \
  --action-names s3:GetObject s3:DeleteObject iam:CreateUser \
  --resource-arns arn:aws:s3:::example-reports/q4.csv \
  --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output text
s3:GetObject	allowed
s3:DeleteObject	explicitDeny
iam:CreateUser	implicitDeny
```
== example List Azure role assignments including inherited ones
The scope shows where each grant was made.

```bash
$ az role assignment list --assignee ana@example.com --all --include-inherited \
  --query '[].{role:roleDefinitionName, scope:scope}' -o table
Role         Scope
-----------  -----------------------------------------------------------------------------
Reader       /subscriptions/00000000-0000-0000-0000-000000000000
Contributor  /subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-web
```
== example Roles bound to one user in a Google Cloud project
This shows project-level bindings only; folder and organisation policies add more.

```bash
$ gcloud projects get-iam-policy example-project \
  --flatten='bindings[].members' \
  --filter='bindings.members:user:ana@example.com' \
  --format='value(bindings.role)'
roles/logging.viewer
roles/storage.objectAdmin
```
== fail AccessDenied although the identity policy allows the action
cause: An SCP, permissions boundary, session policy or resource policy denies or does not permit it.
fix: Read the whole error message, which often names the kind of policy responsible, and change that layer rather than widening the identity policy.
check: aws s3 rm s3://example-reports/q4.csv
```output
delete failed: s3://example-reports/q4.csv An error occurred (AccessDenied) when calling the DeleteObject operation: User: arn:aws:sts::111122223333:assumed-role/app-reader/s1 is not authorized to perform: s3:DeleteObject on resource: "arn:aws:s3:::example-reports/q4.csv" with an explicit deny in a service control policy
```
== fail Azure Contributor cannot grant access to a colleague
cause: Contributor manages resources but excludes `Microsoft.Authorization` write actions.
fix: Ask an owner of the scope, or assign a role built for access administration, narrowly and temporarily.
check: az role definition list --name Contributor --query '[0].permissions[0].notActions' -o tsv
```output
Microsoft.Authorization/*/Delete
Microsoft.Authorization/*/Write
Microsoft.Authorization/elevateAccess/Action
...
```
== fail Removing a project binding does not remove a user's access on Google Cloud
cause: The same principal or one of their groups holds a role on a parent folder or the organisation.
fix: Inspect the ancestors and remove or narrow the inherited binding.
check: gcloud projects get-ancestors-iam-policy example-project --flatten='policy.bindings[].members' --filter='policy.bindings.members:ana@example.com' --format='value(id,policy.bindings.role)'
```output
example-project	roles/logging.viewer
482910571234	roles/editor
```
== practice
In a free or sandbox account of one provider, create a principal that may read objects in one bucket or container only. Prove it with three calls: read succeeds, delete is refused, listing another bucket is refused. Then add a guardrail at a higher level that blocks a region and capture the error. Remove everything afterwards.
== real
Organisations separate accounts, subscriptions or projects per application and environment, so that a mistake is contained. Humans federate from one IdP and receive temporary credentials; long-lived IAM user keys are removed. Guardrails at organisation level forbid disabling audit logs or making storage public. Right-sizing tools such as AWS IAM Access Analyzer and Google's role recommender use observed activity, which needs review because yearly jobs look unused for eleven months.
== takeaways
- AWS needs an allow and obeys any explicit deny.
- Azure and Google grants are inherited from parent scopes.
- Guardrails limit permissions and do not grant them.
- Verify effective access with the provider's tools.

> [!TIP] Read an AWS denial message to the end. "No identity-based policy allows" and "explicit deny in a service control policy" send you to completely different owners.
== quiz
? An identity policy allows an action and an SCP denies it. What happens?
+ The request is denied
- The identity policy wins because it is more specific
- The request is allowed only from the console
- The two cancel out and the resource policy decides
= An explicit deny always wins.
? Where is an Azure role inherited when assigned on a resource group?
+ To all resources inside that resource group
- To the whole subscription containing it
- To other resource groups with the same name
- Only to resources created after the assignment
= Scope flows downwards, never upwards.
? A permissions boundary allows S3 and EC2 but no identity policy grants anything. What can the role do?
+ Nothing through identity permissions, since boundaries do not grant
- Everything in S3 and EC2
- Read-only actions in S3 and EC2
- Only actions on resources it created
= The effective set is the overlap of grants and limits.
? Why is `iam:PassRole` with compute creation risky?
+ The user can run code as a role more powerful than their own
- The user can read other users' passwords
- The role is copied into the user's permanent policy
- CloudTrail stops recording for that session
= Code running on the new resource uses the passed role's permissions.
? A right-sizing tool says a permission has not been used in 60 days. What should you consider?
+ Whether rare tasks such as yearly jobs or recovery still need it
- Whether to delete the role immediately in all accounts
- Whether the audit log should be shortened
- Whether the permission was granted by an SCP
= Observation windows miss infrequent but legitimate use.
@@ iam-identity-zero-hero-m06-service-accounts-and-workload-id
summary: Replace long-lived keys for programs with short-lived, verifiable workload identities.
minutes: 40
== overview
Pipelines, services and scheduled jobs authenticate too. The old answer was a service account with a password or access key copied into configuration. Such secrets spread into repositories, images and laptops, rarely expire and belong to no one in particular.

**Workload identity** lets the platform vouch for the program. Kubernetes, a CI system or a cloud VM issues a short-lived signed token describing what is running, and the target system exchanges it for temporary access after checking who signed it and which workload it names. There is no secret to store or rotate.

Use it wherever the platform and target both support it. It does not fit every legacy system; there, keep the key in a secrets manager, limit it, rotate it and give it an owner. Never let people share a service account for interactive work, because the audit log then cannot say who acted.
== how
The pattern is OIDC federation. The issuer signs a JWT with claims `iss`, `sub`, `aud` and a short `exp`. The target has been told to trust that issuer, and a trust rule states which `sub` and `aud` may assume which role. The exchange returns temporary credentials.

In Kubernetes, pods receive projected service account tokens that are bound to the pod, have an audience and expire; the kubelet refreshes the file, so clients must re-read it. On EKS, IRSA uses the cluster's OIDC issuer with `AssumeRoleWithWebIdentity`, while EKS Pod Identity uses an agent and an association. GitHub Actions jobs request a token when the job has `id-token: write`.

| Platform | Identity | Keyless mechanism |
|---|---|---|
| EKS | pod service account | Pod Identity or IRSA |
| GKE | Kubernetes service account | Workload Identity Federation for GKE |
| AKS | pod service account | Microsoft Entra Workload ID |
| VMs | instance | instance profile, managed identity, attached service account |

GitHub's `sub` format matters: repositories created after mid 2026 use an immutable form that includes numeric owner and repository IDs, while older ones keep `repo:org/name:...` unless opted in. Copy the real claim, do not type it from memory.

> [!GOTCHA] A trust rule that checks only the issuer lets any repository or service account on that platform assume your role. Constrain both audience and subject.
== diagram flow | Token exchange from CI to cloud
Job :: asks the CI provider for an ID token
Token :: signed claims naming repository and branch
Cloud STS :: verifies signature, audience and subject
Temporary credentials :: expire within the hour or so
Cloud API :: logs the role and session
== walkthrough
Look at a Kubernetes workload token, write the AWS trust policy for one branch and confirm which identity the job actually has.
== example Inspect a short-lived service account token
`create token` asks the API server for a token for this audience. Print only the claims, never the token.

```bash
$ kubectl -n pay create token api --audience=vault --duration=10m \
  | jq -R 'split(".")[1] | gsub("-";"+") | gsub("_";"/") | @base64d | fromjson | {aud, sub, lifetime: (.exp - .iat)}'
{
  "aud": [
    "vault"
  ],
  "sub": "system:serviceaccount:pay:api",
  "lifetime": 600
}
```
== example Trust one repository branch only
This repository uses the classic subject format.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {"StringEquals": {
      "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub": "repo:example-org/shop:ref:refs/heads/main"
    }}
  }]
}
```
== example Confirm the identity inside the job
The session name shows that temporary role credentials are in use.

```bash
$ aws sts get-caller-identity --query Arn --output text
arn:aws:sts::111122223333:assumed-role/shop-deploy/GitHubActions
```
== fail Not authorized to perform sts:AssumeRoleWithWebIdentity
cause: The token's subject or audience does not match the trust policy. Jobs using a GitHub environment or a pull request have a different subject from a branch push.
fix: Read the event in CloudTrail or print the claims in a throwaway job, then match exactly that value.
check: aws cloudtrail lookup-events --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity --max-results 1 --query 'Events[0].Username' --output text
```output
repo:example-org/shop:environment:production
```
== fail A pod uses the node's permissions instead of its own
cause: The service account has no role association, or the SDK is too old to read the projected token and fell back to the instance profile.
fix: Add the association, restart the pod so the environment and volume are injected, upgrade the SDK and restrict pod access to instance metadata.
check: kubectl -n pay exec deploy/api -- aws sts get-caller-identity --query Arn --output text
```output
arn:aws:sts::111122223333:assumed-role/eks-node-role/i-0abc123def4567890
```
== fail An old access key is still in daily use
cause: One forgotten consumer was never moved to federation, so the key cannot be removed.
fix: Find the consumer from the last-used data and CloudTrail source address, migrate it, deactivate the key, wait, then delete.
check: aws iam get-access-key-last-used --access-key-id AKIAIOSFODNN7EXAMPLE --query AccessKeyLastUsed
```output
{
    "LastUsedDate": "2026-12-29T03:00:11+00:00",
    "ServiceName": "s3",
    "Region": "eu-west-1"
}
```
== practice
Inventory every non-human credential in one project: keys, tokens, passwords, their owner, age and last use. Replace one with a federated identity (a pod on a test cluster, or a CI job against a sandbox account). Success means the old key is deactivated, the workload still works, and a second branch or service account is refused.
== real
Non-human identities usually outnumber people many times over. Teams require an owner and purpose on creation, forbid new long-lived keys by organisational policy and report remaining ones by age. Vault or a cloud secrets manager covers targets that cannot federate, issuing dynamic database credentials where possible. Migration stalls on vendors and old batch jobs, which need dated exceptions rather than silence.
== takeaways
- The platform proves what is running; no stored secret is needed.
- Constrain trust by issuer, audience and subject.
- Re-read projected tokens because they rotate.
- Deactivate before deleting, after checking last use.

> [!TIP] Give each workload its own identity even when permissions match today. Shared identities cannot be narrowed later without breaking someone.
== quiz
? What is the main security gain of OIDC federation for CI?
+ No long-lived cloud secret is stored in the CI system
- The pipeline no longer needs any cloud permissions
- Jobs run faster because signing is skipped
- Audit logs are no longer required
= Each job obtains expiring credentials from its identity.
? A trust policy checks the audience but not the subject. What is the risk?
+ Workflows in unrelated repositories could assume the role
- The role can only be assumed once per day
- Tokens stop expiring
- The issuer's signing keys become public
= Many repositories receive tokens from the same issuer with the same audience.
? A long-running client fails authentication after an hour in Kubernetes. What is likely?
+ It cached the projected token and never re-read the rotated file
- The service account was deleted by the scheduler
- Projected tokens are valid for one request only
- The audience claim changes every hour
= The kubelet refreshes the file; the client must reload it.
? Why deactivate an access key before deleting it?
+ An unknown consumer can be restored quickly while you find it
- Deactivation erases the key from CloudTrail
- Deletion is refused for keys that were never deactivated
- Inactive keys are rotated automatically
= It is a reversible test of whether anything still depends on the key.
? Why should two services not share one service account?
+ Permissions and audit records cannot then be separated per service
- A service account can hold only one role in any platform
- Shared accounts cannot receive short-lived tokens
- The second service would be unable to start
= Least privilege and attribution both need distinct identities.
@@ iam-identity-zero-hero-m07-privileged-access-management
summary: Make administrator access temporary, approved, attributable and recorded, with a tested emergency path.
minutes: 40
== overview
Privileged access can change security controls, read everyone's data or destroy systems: root, domain administrators, cloud owners, database superusers. Privileged access management (PAM) limits who has it, when, for how long, and leaves evidence of what was done.

The problem is standing privilege. An administrator account that is always powerful is valuable to an attacker at any hour, and a shared `root` password tells you nothing about who typed the command.

The goals are no shared secrets, just-in-time elevation, separate privileged identities and recorded sessions. PAM is not a reason to slow down every routine action: automate the common repair so that nobody needs a shell, and keep approval for what is truly powerful. A control that is unbearable during an outage will be bypassed.
== how
Common building blocks: a **vault** that stores or generates privileged secrets and rotates them after use; a **broker or bastion** that connects the administrator without revealing the secret; **short-lived certificates** instead of static keys; and **approval workflows** that grant a role for a fixed time, as in Microsoft Entra Privileged Identity Management.

SSH certificates show the idea. A certificate authority signs a user's public key with principals and an expiry. Servers trust the CA (`TrustedUserCAKeys`), so there are no per-user keys to distribute, and access ends by itself. The key ID is written to the server log, tying the session to a person and ticket.

| Model | Access lasts | Attribution | Revocation |
|---|---|---|---|
| Shared password | until rotated | poor | disruptive |
| Personal static key | until removed | good | per host |
| SSH certificate | hours | good | expiry, or a revocation list |
| Just-in-time role | minutes to hours | good | remove activation |

A **break glass** account bypasses the normal path for emergencies such as an IdP outage. It has strong offline-held credentials, is excluded only from the dependencies it must survive, and every use raises an alert.

> [!GOTCHA] Allowing `sudo vim`, `sudo less`, `sudo find` or `sudo tar` gives a full root shell through their built-in ways to run commands. Grant specific wrapper commands, not general tools.
== diagram flow | Just-in-time administration
Request :: who, which system, why and how long
Approval :: a second person for high-risk scope
Issue :: short certificate or role activation
Session :: brokered and recorded
Expiry :: access ends without cleanup work
== walkthrough
Sign a one-hour SSH certificate tied to a ticket, inspect it, and restrict a sudo rule to the exact commands needed.
== example Sign a one-hour certificate
The CA private key belongs in an HSM or vault; a file is used here for the lab. `-O clear` removes default extensions before adding only a terminal.

```bash
$ ssh-keygen -s ca_key -I ana-INC-2041 -n dbadmin -V +1h -z 42 -O clear -O permit-pty id_ed25519.pub
Signed user key id_ed25519-cert.pub: id "ana-INC-2041" serial 42 for dbadmin valid from 2026-12-29T10:14:00 to 2026-12-29T11:15:00
```
== example Check what the certificate grants
Verify principals and validity before blaming the server.

```bash
$ ssh-keygen -L -f id_ed25519-cert.pub
id_ed25519-cert.pub:
        Type: ssh-ed25519-cert-v01@openssh.com user certificate
        Public key: ED25519-CERT SHA256:9v0Qn...
        Signing CA: ED25519 SHA256:Lr2cK... (using ssh-ed25519)
        Key ID: "ana-INC-2041"
        Serial: 42
        Valid: from 2026-12-29T10:14:00 to 2026-12-29T11:15:00
        Principals:
                dbadmin
        Critical Options: (none)
        Extensions:
                permit-pty
```
== example A narrow sudo rule
The group may restart and inspect one service, nothing else.

```bash
$ sudo cat /etc/sudoers.d/db-operators
%db-operators ALL=(root) /usr/bin/systemctl restart postgresql, /usr/bin/systemctl status postgresql --no-pager
$ sudo visudo -cf /etc/sudoers.d/db-operators
/etc/sudoers.d/db-operators: parsed OK
$ sudo -l -U ana
User ana may run the following commands on db02:
    (root) /usr/bin/systemctl restart postgresql, /usr/bin/systemctl status postgresql --no-pager
```
== fail The server rejects a valid-looking certificate
cause: The principal in the certificate is not one the server allows for that login, or the CA is not listed in `TrustedUserCAKeys`.
fix: Align the principals file for the account with the certificate, and confirm the CA public key on the host.
check: sudo sshd -T | grep -E '^(trustedusercakeys|authorizedprincipalsfile)'
```output
trustedusercakeys none
authorizedprincipalsfile none
```
== fail Nobody can administer systems during an identity provider outage
cause: Every privileged path, including the emergency one, depends on the same IdP.
fix: Keep a break glass credential that does not depend on it, store it split or sealed, alert on use and test it on a schedule.
check: aws iam list-mfa-devices --user-name breakglass --query 'length(MFADevices)'
```output
0
```
== fail A permitted sudo command gave a root shell
cause: The rule allowed a general program with a wildcard or a built-in shell escape.
fix: Replace it with a root-owned script that takes no free-form arguments, and review all rules for editors, pagers, interpreters and wildcards.
check: sudo grep -rE 'NOPASSWD|\*|vim|less|find' /etc/sudoers.d/
```output
/etc/sudoers.d/legacy:ops ALL=(root) NOPASSWD: /usr/bin/less /var/log/*
```
== practice
On a test VM, create an SSH CA, configure `TrustedUserCAKeys` and an `AuthorizedPrincipalsFile`, and sign a certificate valid for five minutes. Log in, confirm the key ID appears in the SSH log, then wait for expiry and confirm refusal. Write the break glass procedure for that VM and walk through it once.
== real
PAM rollouts start with the highest tier: IdP administrators, cloud organisation owners, domain controllers, the backup system. Teams measure standing privileged assignments and try to reach none except break glass. Session recordings are only useful if stored outside the reach of the recorded administrator and reviewed for a sample. Separate admin accounts and workstations stop a phishing email in a daily mailbox from reaching privileged sessions.
== takeaways
- Remove standing privilege and elevate for a bounded time.
- Tie every privileged action to a named person and reason.
- Narrow sudo to specific commands without escapes.
- Keep an independent, alerted and tested emergency path.

> [!TIP] Put the ticket number in the certificate key ID or role session name. Investigators then get the reason directly from the server log.
== quiz
? What does a short-lived SSH certificate improve over distributed public keys?
+ Access ends on its own and hosts need only trust the CA
- The private key no longer has to be protected
- Servers no longer need to log authentication
- Every user can choose their own principals
= Expiry and central signing replace per-host key cleanup.
? Why is `sudo less` on log files dangerous?
+ The pager can start a shell that keeps root privileges
- It copies the logs to the user's home directory
- It disables sudo logging for the session
- It changes the ownership of the files read
= Interactive programs often offer command execution.
? Which property matters most for a break glass account?
+ It works when the normal identity system does not
- It is used daily so that people remember it
- It shares its password with the on-call team chat
- It has no logging to avoid noise
= Its purpose is recovery, with alerting on any use.
? A certificate is valid but login as `postgres` is refused. What should you check?
+ Whether its principals are allowed for that account on the host
- Whether the client's password has expired
- Whether the certificate serial number is even
- Whether the CA key is older than the user key
= Trusting the CA is not enough; the principal must be permitted for the login.
? Where should session recordings be kept?
+ Where the administrators being recorded cannot alter them
- On the server where each session took place
- In the administrator's own home directory
- In the same database the session can modify
= Evidence that its subject can edit is not evidence.
@@ iam-identity-zero-hero-m08-access-reviews-and-audits
summary: Verify who still needs access using real data, remove what is unused and keep proof for auditors.
minutes: 35
== overview
An access review asks, for a defined set of permissions, whether each holder should still have them. An audit asks whether the organisation can show that its access controls operated as described.

Reviews catch what lifecycle automation misses: hand-made grants, movers who kept access, unused service accounts and vendors whose contract ended. Attackers exploit exactly these.

The failure mode is rubber stamping. A manager given 900 rows of cryptic group names clicks approve on all of them. Do not review everything at the same frequency; review privileged and sensitive access often, low-risk access rarely, and remove by rule whatever a rule can decide, such as accounts unused for a defined period.
== how
A campaign has a scope, a reviewer, data, decisions, remediation and evidence. The reviewer should be the person able to judge need: the resource owner for application roles, the manager for general membership, never the holder alone.

Data should include more than names: what the permission allows in plain words, when it was last used, how it was granted and whether it conflicts with another (separation of duties).

| Item | Source of truth | Useful signal |
|---|---|---|
| Human accounts | HR and IdP | employment status, last sign-in |
| Cloud users and keys | credential report | MFA state, key age, last use |
| Roles | Access Analyzer, recommenders | unused permissions |
| Local accounts | host scans | not in the directory |

Removal is the point. A decision to revoke becomes a change with a due date, and a second pull of the data confirms it happened.

For evidence keep the population (the full list the review covered, with time and query), decisions with reviewer and date, and proof of remediation. Auditors of a SOC 2 Type II or ISO 27001 programme sample from the population, so an incomplete population invalidates the review.

> [!GOTCHA] "Last used: never" may mean the data source does not track that kind of access, or that it began tracking recently. Confirm the tracking period before deleting.
== diagram flow | One review campaign
Scope :: systems, roles and period
Extract :: full population with last use
Decide :: owner keeps, removes or time-limits
Remediate :: changes applied by a due date
Evidence :: before and after data retained
== walkthrough
Pull the AWS credential report, find the riskiest users and compare an application's users with the HR list.
== example Generate and save the credential report
Generation is asynchronous; run the first command until the state is `COMPLETE`.

```bash
$ aws iam generate-credential-report
{
    "State": "COMPLETE"
}
$ aws iam get-credential-report --query Content --output text | base64 --decode > creds.csv
$ head -n 1 creds.csv | cut -d, -f1-8
user,arn,user_creation_time,password_enabled,password_last_used,password_last_changed,password_next_rotation,mfa_active
```
== example Console users without MFA
Columns are looked up by header name, so the command survives new columns.

```bash
$ awk -F, 'NR==1{for(i=1;i<=NF;i++) c[$i]=i; next}
  $c["password_enabled"]=="true" && $c["mfa_active"]=="false" {print $c["user"], $c["password_last_used"]}' creds.csv
jsmith 2026-11-30T17:02:11+00:00
temp-vendor N/A
```
== example Accounts in the application that HR does not know
Both files hold one lowercase email per line.

```bash
$ comm -23 <(sort app_users.txt) <(sort hr_active.txt) | tee orphaned.txt
j.old@example.com
vendor1@partner.example
$ wc -l < app_users.txt
214
```
== fail Every row in the campaign was approved in two minutes
cause: Reviewers received too many items with no description or usage data, and approving was the default.
fix: Split by owner, show last use and plain descriptions, require a reason for keeping privileged access and remove unconfirmed items after the deadline.
check: awk -F, 'NR>1{n[$2]++; if($3=="keep") k[$2]++} END{for(r in n) print r, k[r]+0 "/" n[r]}' decisions.csv
```output
mgr-lee 412/412
```
== fail Revoked access is found again next quarter
cause: The group is populated by a rule or sync that re-adds the user after the manual removal.
fix: Change the source rule or HR attribute, and verify with a second extract after the next sync.
check: grep 'mkumar' idp-audit.log | tail -n 2
```output
2026-10-02T09:11:04Z action=group.remove group=prod-admins user=mkumar actor=reviewer
2026-10-02T10:00:07Z action=group.add group=prod-admins user=mkumar actor=rule:dept-ops
```
== fail The auditor rejects the review as incomplete
cause: The export was paginated or filtered and covered only part of the accounts, with no record of how it was produced.
fix: Save the query, timestamp and row count, reconcile the count with the system's own total and rerun the review for the missing items.
check: wc -l < reviewed_users.txt
```output
100
```
== practice
Export the accounts of two systems you control (for example Linux hosts and a Git organisation). Build a review sheet with user, access in plain words, last use and grant source. Decide each row, apply removals, export again and write three lines of evidence: query used, row counts before and after, and who decided.
== real
Privileged access is typically reviewed monthly or quarterly and the rest every six or twelve months, as policy and obligations require. Governance products automate campaigns, but value comes from small, frequent, well described ones. Automatic expiry for elevated groups removes much of the work. Audit findings usually concern missing remediation evidence, not bad decisions.
== takeaways
- Review by the person who can judge need, with usage data in view.
- A revoke decision is not done until a new extract confirms it.
- Prove completeness of the population.
- Let expiry and rules remove what needs no judgement.

> [!TIP] Seed one obviously wrong entry, such as a test account with admin rights, into a campaign. If it is approved, the process needs work before the results are trusted.
== quiz
? Who is the best reviewer of a finance application's approver role?
+ The owner of the finance process that role controls
- The person who currently holds the role
- The network team that hosts the application
- The newest member of the security team
= Judging need requires knowing what the permission does.
? A removed group member reappears an hour later. What is the likely cause?
+ An automated membership rule or sync re-added them
- The removal requires two reviewers to take effect
- The directory restores deleted entries every hour
- The user's cached password restored the group
= Fix the source of the membership, not the result.
? Why record the population of a review?
+ Without it nobody can show that all in-scope access was examined
- It reduces the number of decisions required
- It is needed to disable the accounts
- It stops new grants during the campaign
= Completeness is what an auditor tests first.
? A key shows no last use. What should you do before deleting it?
+ Confirm the tracking coverage, then deactivate and observe
- Delete it at once since it is clearly unused
- Rotate it and send the new key to everyone
- Keep it permanently to be safe
= Absence of data is not always absence of use.
? Which signal suggests rubber stamping?
+ Hundreds of items kept within minutes by one reviewer
- A reviewer asking what a role allows
- Several items marked for removal
- A campaign finished before its deadline by many reviewers
= Speed with total approval shows no judgement was applied.
@@ iam-identity-zero-hero-m09-zero-trust-identity
summary: Decide each access from verified identity, device and context, and revoke it when those change.
minutes: 40
== overview
Zero trust removes the assumption that being on the internal network means being trusted. Each request to a resource is authenticated and authorised using the identity of the user or workload, the state of the device and the context, with the least access needed. NIST SP 800-207 describes the architecture.

It addresses the flat network behind a VPN: one stolen credential or infected laptop reaches everything. With per-application decisions, the same theft reaches far less and leaves a clearer trail.

It is a direction, not a product, and it cannot be switched on. Do not begin by replacing the network; begin with strong authentication, an inventory and a few important applications. Some legacy protocols cannot carry identity and need isolation around them.
== how
A **policy decision point** evaluates rules; a **policy enforcement point** (identity-aware proxy, API gateway, service mesh sidecar, host agent) applies them. Signals feed the decision: IdP authentication strength, device management and patch state, location, risk scores and resource sensitivity.

Access is time-bound and re-evaluated. Short token lifetimes force this. The OpenID Shared Signals Framework and its CAEP events let an identity provider tell applications that a session should end now, for example after a device falls out of compliance, where both sides support it.

For services, **mutual TLS** with workload identities replaces trust in source addresses. SPIFFE defines an identity URI such as `spiffe://example.org/ns/pay/sa/api`, carried in a short-lived certificate.

| Perimeter model | Zero trust model |
|---|---|
| trust by network location | trust by verified identity and device |
| broad VPN access | per-application access |
| checked at login | checked continuously |
| service trusts subnet | service verifies peer identity |

The decision point, IdP and device service become critical infrastructure. Decide in advance whether each enforcement point fails closed or serves cached decisions, and for how long.

> [!GOTCHA] Putting an identity-aware proxy in front of an application achieves nothing if the application is still reachable directly by address. Close the side door and have the backend verify the proxy's signed assertion.
== diagram map | Signals behind one decision | Access decision
User identity :: authentication strength and freshness
Device :: managed, patched and healthy
Workload identity :: certificate of the calling service
Context :: location, time and behaviour risk
Resource :: sensitivity and required assurance
== walkthrough
Express a device-aware rule, test it, and verify the identity inside a service certificate.
== example Policy that asks for more on sensitive resources
Admin tools need a phishing-resistant method and a managed device.

```text
# access.rego
package access

default decision := "deny"

decision := "allow" if {
    input.device.managed == true
    input.resource.tier != "admin"
    input.user.mfa == true
}

decision := "allow" if {
    input.device.managed == true
    input.resource.tier == "admin"
    input.user.phishing_resistant == true
}

decision := "step_up" if {
    input.device.managed == true
    input.resource.tier == "admin"
    input.user.mfa == true
    not input.user.phishing_resistant
}
```
== example Evaluate a user with only one-time codes
The answer asks the enforcement point to request stronger authentication.

```bash
$ echo '{"device":{"managed":true},"resource":{"tier":"admin"},"user":{"mfa":true}}' \
  | opa eval --format raw --stdin-input --data access.rego data.access.decision
step_up
$ echo '{"device":{"managed":false},"resource":{"tier":"wiki"},"user":{"mfa":true}}' \
  | opa eval --format raw --stdin-input --data access.rego data.access.decision
deny
```
== example Read the workload identity of a service certificate
The identity is in the URI subject alternative name, not in the host name.

```bash
$ openssl x509 -in api-svid.pem -noout -ext subjectAltName -enddate
X509v3 Subject Alternative Name: 
    URI:spiffe://example.org/ns/pay/sa/api
notAfter=Dec 29 11:14:07 2026 GMT
```
== fail The application is still reachable without the proxy
cause: The origin has a public address or a firewall rule that allows more than the proxy, and it trusts identity headers from anyone.
fix: Allow only the proxy to connect and verify its signed token in the application.
check: curl -s -o /dev/null -w '%{http_code}\n' --resolve app.example.com:443:203.0.113.50 -H 'X-Forwarded-User: admin@example.com' https://app.example.com/admin
```output
200
```
== fail A disabled user keeps working for hours
cause: Access tokens and proxy sessions were issued with long lifetimes and nothing pushes revocation.
fix: Shorten lifetimes, revoke refresh tokens and sessions on disable, and use shared signals where supported.
check: jq -R 'split(".")[1] | gsub("-";"+") | gsub("_";"/") | @base64d | fromjson | (.exp - .iat) / 3600' access_token.txt
```output
24
```
== fail Service calls fail after certificate rotation
cause: A process loaded the certificate once at start and continued presenting the expired one.
fix: Use a library or sidecar that reloads certificates, and alert well before expiry.
check: openssl x509 -in api-svid.pem -noout -checkend 0
```output
Certificate will expire
```
== practice
Choose one internal web application in a lab. Place an authenticating proxy (for example oauth2-proxy with a local Keycloak) in front of it, restrict the application to accept connections from the proxy only, and require a group claim. Prove three things with curl: unauthenticated requests are redirected, a user outside the group is refused, and direct access to the backend fails.
== real
Adoption proceeds application by application, often starting with administrator consoles and replacing VPN access gradually. Policies run in report-only mode first to find who would be blocked. Device posture is the usual gap, since contractors and personal phones need a defined tier of their own. Success is measured by how much of the sensitive estate requires verified identity and device, not by which product was bought.
== takeaways
- Network location is not proof of identity.
- Separate the decision from the enforcement and protect both.
- Re-evaluate access; do not trust a login for a whole day.
- Make bypass paths impossible, not merely unused.

> [!TIP] Start every new policy in report-only mode for a week and read who would have been denied. It turns surprise outages into a short list of exceptions to discuss.
== quiz
? An app behind an identity proxy trusts the `X-Forwarded-User` header. When is this unsafe?
+ When clients can reach the app without passing through the proxy
- When the proxy uses TLS 1.3
- When users belong to several groups
- When the header contains an email address
= Anyone with a direct path can write the header.
? What does `step_up` let the enforcement point do?
+ Ask for stronger authentication before granting the sensitive resource
- Grant access now and check the factor next week
- Move the device into management automatically
- Raise the user's role permanently
= It is a third outcome between allow and deny.
? Why are short token lifetimes useful?
+ Changes to identity or device take effect at the next issue
- Short tokens cannot be copied from a browser
- They remove the need for signature checks
- They make the IdP optional after login
= Each renewal is a chance to evaluate again.
? What identifies a calling service under zero trust?
+ A verifiable workload credential such as a short-lived certificate
- Its source IP address inside the cluster network
- The name it sends in a request header
- The port number it connects from
= Addresses and headers can be spoofed or reused.
? Which is a sensible first step?
+ Require strong sign-in and device checks on a few critical applications
- Remove all firewalls on the first day
- Buy one product and declare the programme complete
- Give every employee a separate network
= Incremental coverage of high value resources brings benefit early.
@@ iam-identity-zero-hero-m10-enterprise-iam-architecture
summary: Join HR, directory, identity provider, clouds and applications into a resilient, governed identity platform.
minutes: 45
== overview
Enterprise IAM architecture decides where identities are mastered, how they flow to targets, which system authenticates, where authorisation lives and what happens when a part fails.

Without it, each team builds its own directory, the same person has five accounts and nobody can disable them all. With it, a new application is connected by a known pattern in days, and an incident responder can cut off an identity in one place.

Centralise authentication and lifecycle; be careful about centralising every authorisation decision, since fine-grained business rules belong with the application that understands them. Do not add a second identity provider for convenience. Mergers force it, and then there must be a plan and an owner for the joining.
== how
A typical design has these layers. **Sources**: HR for employees, a sponsor register for partners, a registry for workloads; customer identity is usually a separate system. **Hub**: the IdP and governance engine, holding groups derived by rule. **Targets**: applications through SAML, OIDC and SCIM; clouds through federation into temporary roles; servers through directory or certificates.

| Tier | Examples | Extra protection |
|---|---|---|
| 0 | IdP admins, CA keys, domain controllers | dedicated devices and accounts |
| 1 | cloud organisation and production admins | just-in-time, recorded |
| 2 | ordinary users and apps | MFA, lifecycle automation |

Tier 0 is anything that can grant itself access to everything else, including the HR integration that creates identities and the CI system that applies IdP configuration.

Resilience: sessions already issued survive a short IdP outage, new logins do not. Plan emergency accounts per critical platform, export configuration, and manage IdP policy as code with review.

In AWS the usual pattern is IAM Identity Center fed by the IdP, permission sets per job, and service control policies as guardrails across the organisation. The other clouds have equivalent federation into their scopes.

> [!GOTCHA] Whoever controls the sync source controls the accounts. A script with write access to HR data or to on-premises directory sync can create an administrator without touching the IdP console.
== diagram layers | Identity platform
Sources of truth :: HR, sponsors and workload registry
Governance :: rules, approvals and reviews
Identity provider :: authentication, sessions and federation
Provisioning :: SCIM, connectors and group sync
Targets :: applications, clouds, servers and data
Detection :: identity logs in the SIEM
== walkthrough
Check the federated identity of a human session, add an organisation guardrail, and watch for use of an emergency account.
== example A human session through federation
The role name shows that it came from an IAM Identity Center permission set.

```bash
$ aws sso login --profile prod-readonly
...
Successfully logged into Start URL: https://example.awsapps.com/start
$ aws sts get-caller-identity --profile prod-readonly --query Arn --output text
arn:aws:sts::111122223333:assumed-role/AWSReservedSSO_ReadOnly_0123456789abcdef/ana@example.com
```
== example A guardrail no account administrator can lift
This service control policy stops member accounts from disabling their audit trail. SCPs do not restrict the management account.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "ProtectAuditTrail",
    "Effect": "Deny",
    "Action": ["cloudtrail:StopLogging", "cloudtrail:DeleteTrail", "cloudtrail:UpdateTrail"],
    "Resource": "*"
  }]
}
```
== example Look for emergency account sign-ins
Any result outside a declared emergency or test is an incident. Console sign-in events are recorded in the region that served the sign-in.

```bash
$ aws cloudtrail lookup-events --region us-east-1 \
  --lookup-attributes AttributeKey=Username,AttributeValue=breakglass \
  --query 'Events[].[EventTime,EventName]' --output text
2026-12-01T09:00:12+00:00	ConsoleLogin
```
== fail Disabling a person leaves cloud access working
cause: The person also has a local IAM user or application account created outside federation.
fix: Forbid local human users by guardrail and review, find existing ones and migrate them, then include the rest in leaver processing.
check: aws iam list-users --query 'Users[].UserName' --output text
```output
breakglass	ana-old	deploy-legacy
```
== fail A directory sync change removes thousands of memberships
cause: A source attribute or filter was changed and the rules faithfully applied the empty result.
fix: Set a threshold that pauses synchronisation on mass deletion, stage rule changes with a preview and keep a way to restore memberships.
check: grep -c 'action=group.remove' provisioning.log
```output
3841
```
== fail Nobody can sign in to the IdP administration after a policy change
cause: A conditional access rule was applied to all users, including every administrator, with a condition they could not meet.
fix: Use the excluded emergency account to revert, then require report-only testing and peer review for policy changes.
check: jq -r '.[] | select(.enabled and (.excluded_users|length==0)) | .name' policies.json
```output
require-compliant-device-all-users
```
== practice
Draw the identity architecture of an imagined company of 3,000 staff with two clouds and forty applications: sources, hub, provisioning per target type, tiers and emergency accounts. Then test it on paper against four events: an urgent dismissal, an IdP outage of four hours, a stolen administrator session and an acquisition of a company with its own directory. Success is a named action and system for each.
== real
These programmes run for years and are delivered in slices: MFA and SSO coverage first, then lifecycle automation, then privileged access and governance. Useful measures are the share of applications behind SSO, time to deprovision and number of standing administrators. Mergers, shared accounts and applications with their own user tables are what slow progress, so each gets an owner and a date.
== takeaways
- Name the authoritative source for every identity population.
- Treat whatever can create or elevate identities as tier 0.
- Design for IdP failure and for a mistaken mass change.
- Guardrails and federation replace local human accounts.

> [!TIP] Keep a one-page "how to cut off an identity now" sheet listing every place a session or credential can survive. Exercise it twice a year.
== quiz
? Which component belongs in tier 0?
+ The integration that can create users and set their groups
- A read-only dashboard used by managers
- A wiki that documents the joiner process
- A laptop belonging to a sales employee
= It can grant access to everything downstream.
? What keeps working during a short identity provider outage?
+ Sessions and tokens already issued and still valid
- New single sign-on logins to all applications
- Provisioning of new joiners
- Password resets through the IdP portal
= Verification of an existing token does not require a new login.
? Where should fine-grained business authorisation usually live?
+ In the application that understands the business objects
- In the HR system that records employees
- In the network firewall rules
- In the certificate authority
= The IdP supplies identity and coarse groups; the application decides details.
? Why set a mass change threshold on provisioning?
+ A bad source change would otherwise be applied to everyone at once
- SCIM cannot send more than one request per minute
- Large changes are never legitimate
- Groups cannot hold more than a thousand users
= Pausing for a human limits the blast radius of an error.
? An SCP denies stopping CloudTrail. Which account is not restricted by it?
+ The organisation's management account
- Every production member account
- Accounts created after the policy
- Accounts whose administrators use root
= SCPs do not apply to the management account, so keep workloads out of it.
