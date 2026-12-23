# FixItLab Desktop: architecture and operations

## Architecture
- **Electron shell** (`desktop-app/`) starts a frozen Django ASGI backend (daphne) on `127.0.0.1:8765`, then opens a locked-down window onto it. A single-instance guard prevents two copies sharing one database.
- **Backend** (`backend/`, settings `config.settings_desktop`): SQLite database, per-install secret key and media in the user data directory. Loopback only; cross-site requests are rejected.
- **UI** (`frontend/`, built to `dist-desktop`): React, served by the backend. No login: a local user is created on first run and everything is unlocked. There are no free/paid tiers.
- **Scenarios**: shipped in a catalog; extra scenarios arrive as signed-or-checksummed update packs.

## Data and persistence
Everything lives in the per-OS app-data folder (override with `FIXITLAB_DATA_DIR`). SQLite runs with `synchronous=FULL`, so progress survives closing the app, a crash or a reboot. `make e2e` proves this by killing and restarting the engine.

## Online/offline indicator
The top bar badge is green (Online), red (Offline) or grey (Checking). It polls every 30 s and on the browser online/offline events. `GET /api/desktop/connectivity/` reports `internet` (TCP to public resolvers) and `update_service` (the manifest is reachable) separately, so "internet but update service down" is distinguishable from "no network".

## Updates
- **Scenario packs**: Settings & Updates → Check for updates → Install. Pack SHA-256 and size are verified; download URLs must be on this project's GitHub Releases.
- **App updates**: the app shows current and latest version, downloads the installer with progress, verifies SHA-256 (from the manifest or `SHA256SUMS.txt`), deletes it on mismatch, then opens it. Updating needs a connection; everything else works offline. In-place auto-update is not used because the builds are unsigned.
- Manifest: `https://fixitlab-desktop.vercel.app/manifest.json`.

## Install
- **macOS**: open the DMG, drag to Applications. The app is ad-hoc signed, not notarised. If macOS says it is damaged: `xattr -cr /Applications/FixItLab.app`.
- **Windows**: run the installer. SmartScreen warns about an unsigned publisher: More info → Run anyway.
- **Linux**: `chmod +x FixItLab-*.AppImage && ./FixItLab-*.AppImage`.

## Build
`make setup`, `make test`, `make e2e`, `make validate-scenarios`, then `make app-mac` / `make app-win`, or tag `vX.Y.Z` to let CI build all installers and publish only if every job passes.

## Known limitations
- No paid code signing or notarisation, so first-run OS warnings are expected.
- Of 8,173 catalog scenarios, 2,254 are active; 5,919 are retired because their graders are not trustworthy.
- Windows, Intel Mac and Linux installers are only smoke-tested in CI, not on physical machines.
- Fullscreen lab routes show an empty 62 px top bar.
