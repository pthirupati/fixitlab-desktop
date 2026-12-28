# Changelog

Notable changes to FixItLab Desktop, newest first. Versions match the git tags and the
installers on [GitHub Releases](https://github.com/pthirupati/fixitlab-desktop/releases).

## [1.0.2]

Keeps the app's building blocks up to date. There are no new features.

- Updated the code editor, the styling library and other interface packages.
- Updated the minimum versions of three engine libraries, including a new major version of the Stripe client.
- Updated the tools GitHub uses to test and build the installers.

## [1.0.1]

Uses less processor time and memory.

- A hidden or minimised window now slows its timers and animations. Interview screens are the exception.
- Speech models are unloaded after 10 minutes without use, and use at most 4 processor threads.
- Idle lab engines, expired cache files and old compiled sandboxes are cleaned up while the app runs.
- Ticket resets and team-mate replies share one timer instead of one thread each.
- The AWS console no longer rewrites its saved state every second, and the 3D hall stops drawing while covered.
- Terminal and console windows keep the last 1,000 entries.
- The database is migrated at start only when an update needs it.
- On Windows, fixed a code run now and then failing to start under load (the sandbox could not tell what processor it had).

## [1.0.0]

The first release: a desktop app in which the engine, content and interface run entirely on your own
computer, for macOS (Apple silicon and Intel, macOS 13 or newer), Windows and Linux.

### Labs and learning
- Break-fix labs with hints, solutions and automatic grading, in a built-in simulator or, where Docker
  is available, in containers. Most grading reads your files and the simulated machine; the cloud,
  virtualisation and datacenter consoles are simulations.
- Coding labs, shell-script labs, Python project labs and code playgrounds run inside a sandbox: the
  operating system's own where there is one, otherwise compiled to WebAssembly. The source of the GPL
  software used for shell labs is published on the same release (`FixItLab-shell-vm-source.tar`).
- A walkable AI datacenter in which you can buy, rack, cable and power your own servers.
- Tutorials with end-of-module quizzes, projects and certification practice tracks. The tracks do not
  cover every objective: several in the CKS, AWS, Azure and Google Cloud tracks have no lab yet.

- Datacenter hall servers have files, users, permissions and an editor; pulling a part needs an open
  change record. The GPU lab shell has `lsblk`, `rocm-smi` and `maas`.
- Revealed solutions list their commands one per line.

### Mock interviews
- The interviewer answers your own questions, recognises more ways of asking to repeat, and has its
  own SQLite and OpenStack questions.
- Spoken interviews in English, Hindi or Telugu with on-device voices and speech recognition. Camera
  and microphone are off each time you join until you turn them on.

### App
- Backup and restore of your progress, including lab history, interview transcripts and reports, and
  certificates.
- Signed update list: the app checks each download before installing it.

### Security
- Learner code runs only inside a sandbox, and learner SQL is kept inside its own database.
- If you have a 0.1.x build installed, update to 1.0.0: the SQL playground in 0.1.5 and earlier could
  read and write files on your computer.
- The local engine refuses requests that do not come from the app.
