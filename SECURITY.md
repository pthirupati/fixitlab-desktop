# Security Policy

FixItLab Desktop runs entirely on your own computer: a local engine on `127.0.0.1`
and an app window. There is no hosted account and no user data on our servers.

## Reporting a vulnerability

**Please do not open a public issue for a security problem.** Use either:

- **Email**: security@fixitlab.in
- **GitHub**: [private security advisory](https://github.com/pthirupati/fixitlab-desktop/security/advisories/new)

Say which version and operating system, the steps, what you expected and what happened.
We aim to acknowledge within 3 working days.

## In scope

- Another website, program or user reaching the local engine
- Script running inside the app window that should not (XSS), or escaping it
- The update path: the signed update list, installer and content pack downloads
- Learner code escaping the macOS sandbox
- Secrets or personal data written to logs, diagnostics or backups

## What learner code can do

Coding labs and playgrounds run real programs on your computer.

- **macOS**: they run in the system sandbox. No network except this machine, no writes
  outside temporary folders, no reading of files under `/Users` or `/Volumes`, no asking
  system services or other apps to act for them, and no inspecting or signalling other
  processes. They can still read other system files, connect to services listening on
  this machine, start processes and use CPU and memory up to the limits. Programs that
  need privileges, such as `ps`, do not run.
- **Windows and Linux**: there is no sandbox. The code runs with your user's full access
  to files and the network, limited only by time (and on Linux by resource limits).

Only run code you understand.

## Updates

The app uses an update list only if it is signed with the publisher's key. The signature
covers version numbers, download addresses and checksums. Installers themselves are not
signed with a paid operating-system certificate, so macOS and Windows ask for
confirmation on first launch. An in-place update (macOS and Linux) applies only a file
whose checksum is in the signed list, then lets it start without a second confirmation.
On Windows the verified installer is opened for you to run.

## Out of scope

- Attacks that need control of your computer or your user account
- Automated scanner output with no working proof of concept
- Dependency advisories with no reachable path in the app (a heads-up is still welcome)
