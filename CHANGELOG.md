# Changelog

Notable changes to FixItLab Desktop, newest first. Versions match the git tags and the
installers on [GitHub Releases](https://github.com/pthirupati/fixitlab-desktop/releases).

## [Unreleased]

### Added
- Coding labs, shell-script labs, Python project labs and code playgrounds now run on Windows, and on Linux without
  bubblewrap, inside a WebAssembly sandbox. The Windows and Linux installers are larger.
- CI: sandbox escape tests on Linux, Windows and macOS, and a run of every lab on Windows and Linux before a release.

## [0.1.6] - 2026-12-25

### Added
- Linux sandbox for learner code, using bubblewrap. Without bubblewrap on Linux, and on
  Windows, JavaScript, HTML, Python and shell programs are not run, and the app says why.
- CI security checks: Python and npm dependency audit, secret scan of the full history,
  CodeQL, and software bills of materials attached to each release.
- Contribution and support guides.
- A home screen with workspaces and a GPU Academy link; labs are marked local or simulated.
- AI datacenter: buy, rack, cable and power your own servers, and seven graded hall labs.
- New labs: two-sided incidents that need two tools, and QEMU/KVM virtualisation faults.
- Practice labs for DevOps, GitOps, Ansible, supply chain security, security and SOC are now
  graded. Their checks read your files; nothing is really executed.

### Changed
- Interview listening and turn-taking reworked.
- Lab content and simulators overhauled; the AI datacenter can be walked through.
- Templated hints rewritten; combined-ticket labs now grade faults on their own topic.
- The website no longer shows a download map or counts downloads.
- The typed hands-on task in English interview rounds is off.
- End-of-module quizzes are built from each lesson's own commands, troubleshooting notes
  and sections, instead of general operations questions.
- Certification tracks are named and described as practice tracks. They no longer claim
  that every objective has a lab: several objectives in CKS, AWS, Azure and Google Cloud
  tracks have none yet.
- Contact addresses: fixitlab.admin@gmail.com, and fixitlab.techsupport@gmail.com for
  technical support.
- A release is built only when the tag matches the app version and the desktop tests pass.

### Security
- The macOS sandbox also refuses incoming connections.
- Learner SQL is kept inside its own database. In 0.1.5 the SQL playground could read and
  write other files on your computer; update to close this.
- Workflow actions are pinned to commits, and only the publishing job can write to the
  repository.

## [0.1.5] - 2026-12-24

### Added
- Interviews spoken in English, Hindi or Telugu with on-device voices. Camera and
  microphone are opt-in.
- AI GPU hall in the 3D datacenter.
- In-place updates on macOS and Linux.
- macOS sandbox for learner code.
- New website with downloads and tutorials.

### Changed
- Every technology page lists all of its labs; Jira opens in a side panel; the sidebar
  and lab panel collapse.

### Fixed
- A resumed lab no longer grades a stale copy of the machine, so a correct fix made after
  reopening the app passes.
- The 3D datacenter no longer leaks memory or times out in the middle of a repair.

### Security
- Update lists must be signed.

## [0.1.4] - 2026-12-23

### Added
- Voice mock interviews, with speech recognition on this computer.
- Website with home, tutorials, downloads and support pages.

### Changed
- Every lab is available. The 5,919 retired template labs are unscored practice labs.
- New app icon. Electron 45, which requires macOS 13 or newer.

### Fixed
- AWS console errors, code grading, lab progress records, tutorials and playgrounds.
- Camera, microphone and new-window links work in the app.
- Content updates no longer block sign-in; server Docker cleanup never runs locally.
- The Intel Mac build uses libraries that run on macOS 13.

### Security
- Guard on requests to the local engine and a tighter content policy.

## [0.1.3] - 2026-12-23

### Fixed
- HTTPS works in the packaged app, so update checks and downloads succeed.

## [0.1.2] - 2026-12-23

### Added
- Online/offline indicator, in-app update download, Linux AppImage, scenario validator
  and documentation.

### Changed
- All content is open, without paid tiers.

## [0.1.1] - 2026-12-22

### Changed
- Desktop-only interface: admin, billing, sign-in and marketing screens removed;
  responsive layout.

### Fixed
- macOS no longer reports the app as damaged (the bundle signature was invalid).
- Progress survives a power loss.
- Top bar overlap.

## [0.1.0] - 2026-12-22

First desktop edition: the engine, content and interface running entirely on your own
computer, with a setup wizard, updates and a landing page. Builds for macOS (Apple silicon
and Intel), Windows and Linux.
