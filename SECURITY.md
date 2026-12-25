# Security Policy

FixItLab Desktop runs entirely on your own computer: a local engine on `127.0.0.1`
and an app window. There is no hosted account and no user data on our servers.

## Reporting a vulnerability

**Please do not open a public issue for a security problem.** Use either:

- **Email**: fixitlab.admin@gmail.com
- **GitHub**: [private security advisory](https://github.com/pthirupati/fixitlab-desktop/security/advisories/new)

Say which version and operating system, the steps, what you expected and what happened.
We aim to acknowledge within 3 working days.

## In scope

- Another website, program or user reaching the local engine
- Script running inside the app window that should not (XSS), or escaping it
- The update path: the signed update list, installer and content pack downloads
- Learner code escaping the macOS or Linux sandbox, or learner SQL reaching outside its database (any system)
- Secrets or personal data written to logs, diagnostics or backups

## What learner code can do

Coding labs and playgrounds run real programs on your computer. So does `python3` in a
lab terminal, including the Python project labs. JavaScript, HTML, Python and shell
programs are only ever run inside an operating-system sandbox. Where there is none, the
app says so and does not run them. There is no setting to run them without one.

- **macOS**: the system sandbox (Seatbelt). No network except connecting to this machine, no accepting connections, no writes
  outside temporary folders, no reading of files under `/Users` or `/Volumes`, no asking
  system services or other apps to act for them, and no inspecting or signalling other
  processes. They can still read other system files, connect to services listening on
  this machine, start processes, and use CPU up to the limit. macOS gives us no way to cap
  their memory, and files in the shared temporary folders are readable and writable. Programs that
  need privileges, such as `ps`, do not run.
- **Linux**: [bubblewrap](https://github.com/containers/bubblewrap), which you install
  from your distribution. The program gets its own network (loopback only, so it cannot
  reach the internet or anything listening on your computer), its own process list, a
  private `/tmp`, and read-only copies of the system folders, the interpreters and the
  folders on your `PATH`. Your home folder, `/run` (Docker, D-Bus and display sockets)
  and the app's data are not there. It can read what is in those shared folders and use
  CPU, memory and temporary space up to the limits. No system-call filter is applied, so
  a kernel vulnerability is not contained. If bubblewrap is missing or cannot start,
  nothing runs.
- **Windows**: there is no sandbox we can put around an arbitrary interpreter yet, so
  JavaScript, HTML, Python and shell programs are not run at all.

**SQL labs and the SQL playground work on every system.** Learner SQL is not a program:
SQLite is the boundary. It may not attach or write any named file (`ATTACH`,
`VACUUM INTO`), load extensions, or change the settings that move files or lift limits,
and it has time and memory limits. Grading and Run use a separate process, which is also
inside the sandbox on macOS and on Linux with bubblewrap; the playground runs inside the
app. Where there is no operating-system sandbox, a memory-safety bug in SQLite itself
would not be contained.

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
