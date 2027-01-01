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
programs are only ever run inside a sandbox: the operating system's, or else
WebAssembly. Where neither can start, the app says so and does not run them. There is no
setting to run them without one.

- **macOS**: the system sandbox (Seatbelt). No network at all, connections to this machine included, no writes
  outside the lab's working folder, `/tmp` and what `mktemp` makes, no reading of files under `/Users` or `/Volumes`, no asking
  system services or other apps to act for them, and no inspecting or signalling other
  processes. They can still read other system files, start processes, and use CPU up to the limit.
  macOS gives us no way to cap their memory, What is already in `/tmp` when a program starts is closed to it;
  files made there later (its own, or another program's) and those `mktemp` made for this user are
  readable and writable. Programs that
  need privileges, such as `ps`, do not run.
- **Linux**: [bubblewrap](https://github.com/containers/bubblewrap), which you install
  from your distribution. The program gets its own network (loopback only, so it cannot
  reach the internet or anything listening on your computer), its own process list, a
  private `/tmp`, and read-only copies of the system folders, the interpreters and the
  folders on your `PATH`. Your home folder, `/run` (Docker, D-Bus and display sockets)
  and the app's data are not there. It can read what is in those shared folders and use
  CPU, memory and temporary space up to the limits. No system-call filter is applied, so
  a kernel vulnerability is not contained. If bubblewrap is missing or cannot start,
  the WebAssembly sandbox is used.
- **Windows, and Linux without a working bubblewrap**: the program runs as WebAssembly
  under [Wasmtime](https://wasmtime.dev), in a child process. Python is CPython and
  JavaScript is QuickJS, both compiled to WebAssembly; shell scripts run in a small Linux
  inside a RISC-V emulator that is itself WebAssembly. The program sees one throwaway
  folder (read-only for shell scripts) and the interpreter's own library (read-only). It
  has no sockets and cannot start a process on your computer, its memory is capped, and it
  is stopped at its time limit or when it writes more than 64 MB. The disk limit is
  checked ten times a second, so a burst can overshoot it before the folder is removed.
  The boundary is Wasmtime: a flaw in it would not be contained, which is why its version
  is pinned. If it cannot start, nothing runs.

**SQL labs and the SQL playground work on every system.** Learner SQL is not a program:
SQLite is the boundary. It may not attach or write any named file (`ATTACH`,
`VACUUM INTO`), load extensions, or change the settings that move files or lift limits,
and it has time and memory limits. Grading and Run use a separate process, which is also
inside the sandbox on macOS and on Linux with bubblewrap; the playground runs inside the
app. Where there is no operating-system sandbox, a memory-safety bug in SQLite itself
would not be contained.

**The Run button in the coding IDE** runs JavaScript and Python inside the app window, as
a Web Worker in a sandboxed frame with no origin of its own. That code has no page, storage
or cookies, its Content-Security-Policy lets it connect to nothing but the Python runtime
files, and the engine refuses any request from it. It is stopped at its time limit.

Only run code you understand.

## Updates

The app uses an update list only if it is signed with the publisher's key. The signature
covers version numbers, download addresses and checksums, and each list is numbered and
expires, so an earlier one served again is ignored. The checksums signed are the ones the
release build recorded, and each installer is compared with them before signing.
Installers themselves are not signed with a paid operating-system certificate, so macOS
and Windows ask for confirmation on first launch.

- **macOS and Linux**: an in-place update applies only a file whose checksum is in the
  signed list, then lets it start without a second confirmation. If the new version does
  not get as far as drawing its window, the previous version and database are put back.
- **Windows**: the app runs the verified installer silently. If the new version does not
  come up, the app is started again and reports it, but **there is no roll back**: no copy
  of the old program is kept. A copy of the database made before the update stays in the
  data folder. A copy not set up by our installer opens the installer for you to run.

## Local AI

Local AI needs no account or key. If there is no Ollama on the computer, the app downloads the server build that
Ollama publishes on GitHub, checks it against a SHA-256 pinned in the app, and on macOS and Windows also requires
Ollama's own code signature. Linux builds are not signed, so there the pinned checksum is the check. The server is
unpacked into the app's data folder, run only as `ollama serve` on `127.0.0.1`, with Ollama's cloud features turned
off (`OLLAMA_NO_CLOUD=1`). Model files come from Ollama's registry, which checks each one by its digest. An Ollama
you installed yourself is used with your own settings. Ollama's server has no authentication: any program running
under your account can use it while it runs, and learner code in the sandbox cannot connect to it.

## Out of scope

- Attacks that need control of your computer or your user account
- Automated scanner output with no working proof of concept
- Dependency advisories with no reachable path in the app (a heads-up is still welcome)
