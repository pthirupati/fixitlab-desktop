# Changelog

Notable changes to FixItLab Desktop, newest first. Versions match the git tags and the
installers on [GitHub Releases](https://github.com/pthirupati/fixitlab-desktop/releases).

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
- Learner code runs only inside a sandbox, and learner SQL is kept inside its own database. In the
  earlier 0.1.5 build the SQL playground could read and write other files on your computer; if you have
  it installed, update to close this.
- The local engine refuses requests that do not come from the app.
