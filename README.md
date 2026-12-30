# FixItLab Desktop

Hands-on DevOps, Linux and cloud troubleshooting labs, 8,000+ auto-scored labs, tutorials and
AI mock interviews that run **entirely on the user's computer**. Free, no account, offline-first.

This is the desktop edition of the FixItLab platform. The server code is the same; a settings
profile (`backend/config/settings_desktop.py`) swaps the server infrastructure for local equivalents:

| Server | Desktop |
|---|---|
| Postgres | SQLite (WAL) in the user data folder |
| Redis cache and channels | in-memory |
| RabbitMQ, Celery workers and beat | eager tasks plus an in-process scheduler |
| nginx, gunicorn | Daphne on `127.0.0.1`, random free port |
| RSA JWT, login, billing | one local user with complimentary access, per-install HS256 secret |
| Hosted LLM | optional local Ollama (free); the rule engine works without it |

```
desktop-app/   Electron shell (security-hardened) that starts the engine and shows the UI
backend/       Django engine (+ backend/desktop/: setup, updates, Ollama, seeding, SPA serving)
frontend/      React UI; `npm run build:desktop` builds the desktop variant (src/desktop/ has the new screens)
scenarios/     Scenario content, bundled into the app and updatable through packs
site/          Website and update manifest, deployed to Vercel (built output is committed)
site-src/      React source of the home, about, FAQ and contact pages: `node site-src/build.mjs` (needs frontend/node_modules);
               other pages: `python3 tools/build_site_pages.py`
tools/         build_catalog_db.py and release/ (make_pack; keygen and sign_manifest are optional)
packaging/     PyInstaller spec for the engine
```

## Develop

```
make setup
make dev                                   # engine on 127.0.0.1:8765
cd frontend && npm run dev:desktop         # UI with hot reload, proxied to the engine
make test
```

## Build installers

Releases are built by CI (`.github/workflows/release.yml`): push a tag like `v1.0.0` and macOS arm64,
macOS x64, Windows x64 and Linux x64 installers are attached to a GitHub Release (with SHA256SUMS).
Locally: `make app-mac` on a Mac, `make app-win` on Windows.

Installers are **unsigned** (no paid certificates). First launch needs one confirmation:
Requirements: macOS 13 or newer, Windows 10/11 64-bit, or 64-bit Linux. 4 GB RAM, 8 GB recommended.

macOS: right-click the app, Open (or System Settings, Privacy & Security, Open Anyway).
Windows: SmartScreen, More info, Run anyway.
If macOS says FixItLab "is damaged", run `xattr -cr /Applications/FixItLab.app` once and open it again (the app is ad-hoc signed; this only clears the download quarantine flag).

**Updates install in place on macOS and Linux.** The app downloads the new version, checks it against the signed update list,
replaces itself, restarts, and puts the previous version back if the new one does not start (log: `logs/update.log` in
the data folder). Progress is untouched. A copy run from the disk image or from a folder it cannot write to opens the
installer instead. On Windows a copy set up by the installer runs the verified installer silently and opens again, with no
roll back (not yet proven on a real machine); any other copy opens the installer for you to run. Scenario packs also
update in place.

## Which labs run where

The app runs learner programs only inside a sandbox (details in [SECURITY.md](SECURITY.md)): the operating system's own
where there is one, otherwise compiled to WebAssembly. Every lab runs on macOS, Linux and Windows. Without a system
sandbox programs start and run more slowly, above all shell scripts (a small emulated Linux; a Check Solution can take
several seconds). There, Python and JavaScript have no threads or child processes, only part of the Node.js API is
available, `hashlib.scrypt` is missing, and code has no network access.

**Linux: the AppImage needs FUSE 2.** If it does not start and mentions `libfuse.so.2`, install `libfuse2`
(Ubuntu 24.04 and later: `sudo apt install libfuse2t64`; Fedora: `sudo dnf install fuse-libs`; Arch:
`sudo pacman -S fuse2`). Without it, `./FixItLab-*.AppImage --appimage-extract-and-run` also works.

**Linux: bubblewrap makes code labs faster** (`sudo apt install bubblewrap`, `sudo dnf install bubblewrap` or `sudo pacman -S bubblewrap`).
The AppImage cannot declare or install it for you. Ubuntu 23.10 and later also block the user namespaces it needs; to
let the app use it, allow them for `bwrap` alone, then restart the app:

```
printf 'abi <abi/4.0>,\ninclude <tunables/global>\nprofile bwrap /usr/bin/bwrap flags=(unconfined) {\n  userns,\n}\n' | sudo tee /etc/apparmor.d/bwrap
sudo apparmor_parser -r /etc/apparmor.d/bwrap
```

## Website and downloads (Vercel)

1. Create the GitHub repo `pthirupati/fixitlab-desktop` (edit `site/config.js` if the name differs).
2. In Vercel, import the repo with **Root Directory = `site`**, no build command. Free Hobby plan is enough.
3. The default manifest URL baked into the app is `https://fixitlab-desktop.vercel.app/manifest.json`
   (`UPDATE_MANIFEST_URL` in `settings_desktop.py`). If your Vercel domain differs, change it and rebuild,
   or set `FIXITLAB_UPDATE_URL`.
4. The releases page shows GitHub's download count for each installer (requests for the file, not people). It also shows opt-in version reports (below).
   For those, add free Redis storage to the Vercel project once: project > Storage > Upstash for Redis > Free, connect it
   to Production (this sets `KV_REST_API_URL` and `KV_REST_API_TOKEN`), then redeploy. Until then `/api/version-report`
   stores nothing and the releases page shows no version totals.
5. Website data comes from the shipped catalog. At each release rebuild it and both page sets:
   `backend/.venv/bin/python tools/build_catalog_db.py`, `python3 tools/build_site_data.py`,
   `node site-src/build.mjs`, `python3 tools/build_site_pages.py`, `node --test site-src/api.test.mjs`.
   Deploy the site with the release it describes.

## Publishing updates

Updates are described by `manifest.json` served over HTTPS from the project site. It **must be signed** with your
Ed25519 key (`~/.fixitlab-release-keys/manifest-signing.pem`, back it up; never commit it): the app
ignores an unsigned list. The signature covers each installer's and pack's SHA-256.

New or changed scenarios:
```
python tools/release/make_pack.py --id core-scenarios --version 2026.12.3 --title "Core scenarios" \
    --src scenarios --out dist-packs --url https://github.com/pthirupati/fixitlab-desktop/releases/download/packs-2026.12.3/core-scenarios-2026.12.3.zip
# upload the zip to a GitHub Release, paste the printed JSON into "packs" in site/manifest.src.json
make site-manifest      # signs the source file; commit site/manifest.json, Vercel redeploys, apps notice within 30 minutes
```
New app version: bump `desktop-app/package.json` and `FIXITLAB_APP_VERSION`, add its `CHANGELOG.md` heading and tag
the release. After it is published (installer checksums are read from its `SHA256SUMS.txt`):
```
python3 tools/release/add_release.py 1.5.0 --notes "What is new"   # sets "app", keeps the previous one in "versions"
make site-manifest
```
To start the numbering again (1.0.0 after 1.4.0), first delete the earlier GitHub releases and their tags, then add
`--restart-numbering`: the new release becomes the only one listed. Copies already installed with a higher number are
not offered it; their owners download and run the installer.
`app` is the latest release; old apps only read that. `versions` lists the earlier ones, which the update screen offers
to anyone older than them. Do not edit `app.version` by hand: the test suite fails when a release in the changelog is
missing from the list. To withdraw a release, remove it from the list and from that test's expectation.

## Data and privacy

User data lives in `~/Library/Application Support/FixItLab` (macOS) or `%APPDATA%\FixItLab` (Windows); deleting
it resets the app. The network traffic is the connection and update checks, downloads you ask for (app and content
updates, voices, the local AI server and model offered at first setup, Docker images) and, only if you say yes, a version report.

**Version report (off unless you say yes).** The app sends `{"version": "1.5.0", "os": "macos"}`, once per version per
calendar month (UTC), trying at most once a day. The first report after an update also carries `"from": "1.4.0"`, the
version it reported before, which gives upgrade counts (only between versions that both had sharing on). Nothing else is
sent. The website keeps only totals. A month's number for a
version therefore means: installs that opted in and ran that version at some point that month. It is not all users.
An install that updates during a month counts under both versions, a reinstall can count twice, and since there is no
identifier the public endpoint cannot tell a forged report from a real one (it caps reports at 5,000 a day). The
releases page and `GET /api/version-report` show the last 12 months: reports per version, the latest release's share and
upgrades. The download figures beside them are GitHub's request counts, not people, installs or active users.

## Known limits

- Windows and macOS x64 builds are produced by CI only; validate each release on real machines.
- Docker-backed labs need Docker Desktop; without it everything runs in the built-in simulator.
- The Team and Admin areas of the server product are hidden in the desktop build.
