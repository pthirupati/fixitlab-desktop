# FixItLab Desktop: architecture and operations

## Architecture
- **Electron shell** (`desktop-app/`) starts a frozen Django ASGI backend (daphne) on `127.0.0.1:8765`, then opens a locked-down window onto it. A single-instance guard prevents two copies sharing one database.
- **Backend** (`backend/`, settings `config.settings_desktop`): SQLite database, per-install secret key and media in the user data directory. Loopback only; cross-site requests are rejected.
- **UI** (`frontend/`, built to `dist-desktop`): React, served by the backend. No login: a local user is created on first run and everything is unlocked. There are no free/paid tiers.
- **Scenarios**: shipped in a catalog; extra scenarios arrive as signed-or-checksummed update packs.

## Data and persistence
Everything lives in the per-OS app-data folder (override with `FIXITLAB_DATA_DIR`). SQLite runs with `synchronous=FULL`, so progress survives closing the app, a crash or a reboot. `make e2e` proves this by killing and restarting the engine.

## Lab engines and state
Engines, console routes, data models, API roots and lab counts are listed in [engine-inventory.md](engine-inventory.md), generated from the source by `python3 tools/inventory.py`.

- **Simulator engines** (`backend/apps/vmware_sim/`): each owns its state and registers with `sim_store` (`backend/apps/labs/provisioner/simulation/sim_store.py`), which keeps a `SimDocument` row in the database with the cache in front. State of a lab is removed when the lab ends; the learner's own Kubernetes cluster is kept and is part of the backup.
- **Terminal**: `UnifiedSimulationEngine`, held in memory and saved to `LabSession.simulation_snapshot` shortly after each command.
- **Across consoles**: engines publish rows to a shared resource index (`sim_adapters.py`, `sim_graph.py`), which monitoring and the company inventory read. The data-centre floor reaches the lab terminal (`dmesg`), GPU tools and monitoring; it does not reach Kubernetes clusters.
- **Lessons**: the machine of an interactive lesson is rebuilt from the commands stored for it.

## Integrations
- **Docker** (optional): container labs, when the learner chooses that runtime. Everything else is simulated.
- **Ollama** (optional): a local model for interviews and hints; rules are used without it. No account or key. First-run setup offers it by default with the download size, downloads in the background and resumes after a restart. An Ollama already installed or running is used as it is; otherwise the pinned standalone server from Ollama's GitHub release goes into the data folder (`backend/desktop/ollama_server.py`; update its version and checksums together) and runs as `ollama serve` with cloud features off. Ollama needs macOS 14 or newer. AMD ROCm libraries are a separate Ollama download that the app does not fetch. Proven on each system by the Local AI workflow (`tools/local_ai_smoke.py`).
- **Update service**: the signed manifest and GitHub Releases (see Updates).
- **Simulated, no outside service**: Jira, ITSM, the cloud providers, vCenter, Kubernetes and the other consoles.

## Tests across the product
- `backend/tests/test_journeys_*.py`: a learner's path through the HTTP routes (clusters, training and serving, agents, data centre to monitoring, security labs, an FDE project, lessons).
- `backend/tests/test_recovery.py`: every console across a restart, damaged state, cleanup, backup and restore, wrong requests. `test_upgrade_recovery.py` opens state written by earlier releases (`tools/make_upgrade_fixtures.py`).
- `tests/e2e/desktop/`: browser journeys against the served app, run by the Full checks workflow.

## Gaps in recovery and between engines
Found while writing the journey tests; none of them is covered by a test that expects otherwise.
- 1.2.0 kept GPU and data-centre lab state in the cache only, so a lab of those kinds that was open during an update from 1.2.0 started again. Lessons, progress and the other engines were not affected.
- Monitoring in a data-centre lab lists the floor's servers only after the floor has been opened, because the floor's state is created then.
- What else is and is not connected between technologies: [INTEGRATION.md](INTEGRATION.md).

## Backup and restore
Settings → Export backup writes one JSON file: progress, lab history, interview transcripts and reports, certificates, bookmarks, notes and preferences. Resumes and recorded video are not included. Restore only adds what is missing and never changes a record that is already there. Terminal output and recordings beyond 40 MB are left out, oldest sessions first. See `backend/desktop/backup.py` and `backup_history.py`.

## Online/offline indicator
The top bar badge is green (Online), red (Offline) or grey (Checking). It checks every 10 min while the window is visible (the answer is shared between screens) and on the browser online/offline events. `GET /api/desktop/connectivity/` reports `internet` (TCP to public resolvers) and `update_service` (the manifest is reachable) separately, so "internet but update service down" is distinguishable from "no network".

## Updates
- **Scenario packs**: Settings & Updates → Check for updates → Install. Pack SHA-256 and size are verified; the update list is signed and download URLs must be on this project's GitHub Releases.
- **App updates**: the app downloads the new installer and checks its SHA-256 against the signed update list. macOS (`.app`) and Linux (AppImage) are then swapped by a small helper that restarts the app and rolls back (program and database) if the new version does not start; the log is `logs/update.log` in the data folder. On Windows a copy set up by our installer runs the new one silently, with no roll back (not proven on a real machine). Any copy that cannot replace itself gets the installer opened instead. See `backend/desktop/self_update.py`.
- **Interrupted downloads** (app installer, content packs, voices) keep the partial file and continue with an HTTP range request; the checksum of the whole file is still checked. Cancel deletes the partial file.
- **Lab content without an app download:** a content pack holds only the labs changed since an app release (`tools/release/make_pack.py --since <tag> --for-app <version>`), listed in the signed update list and shown in Settings with its size. It is downloaded on request (or with automatic updates), checked for size and SHA-256, checked lab by lab, then applied in one transaction; any failure leaves the previous content. **Remove** goes back to the labs that came with the app, and progress is kept either way. An app newer than `for_app` drops the pack. A pack cannot carry engines or graders written in Python, and cannot delete a lab: those arrive with an app release.
- **Local AI and memory:** under 7.5 GB (an "8 GB" computer reports slightly less than 8) the built-in interview engine is the default and local AI is opt-in; from 7.5 GB the default is qwen2.5:1.5b. gemma3:4b is the default only from 12 GB with a usable graphics processor: Apple Silicon, an NVIDIA card with about 6 GB of its own memory (read from `nvidia-smi`), or an AMD card of that size when the Ollama in use is one the learner installed (the app's own server has no AMD libraries). Without one it stays selectable in Settings, with a note about speed. Measured by `tools/measure_local_ai.py` on CI machines without a usable graphics processor (7 GB Mac, 16 GB Linux): the engine holds about 0.25 GB; qwen2.5:1.5b 1.2 to 2.2 GB and answers in 2 to 5 s once warm (median, two runs on the 7 GB Mac; the first answer takes 8 to 19 s); gemma3:4b 2.8 to 3.7 GB and 18 to 31 s, which is over the 5 s a spoken turn waits, so the built-in lines are used. Pages stayed under 0.5 s (95th percentile) while a model answered. Budgets: `tools/local_ai_budgets.json`. The interface and computers with a graphics processor were not measured, so the graphics processor requirement is not itself proof that answers arrive within 5 s.
- **Disk space** (Settings) lists only what the app downloaded or installed: models it pulled, voices, content packs, installers, unfinished downloads, the local AI server the app installed and the Ollama application an earlier version installed. Each removal asks first.
- Manifest: `https://fixitlab-desktop.vercel.app/manifest.json`.

## Install
- **macOS**: open the DMG, drag to Applications. The app is ad-hoc signed, not notarised. If macOS says it is damaged: `xattr -cr /Applications/FixItLab.app`.
- **Windows**: run the installer. SmartScreen warns about an unsigned publisher: More info → Run anyway.
- **Linux**: `chmod +x FixItLab-*.AppImage && ./FixItLab-*.AppImage`.

## Build
`make setup`, `make test`, `make e2e`, `make validate-scenarios`, then `make app-mac` / `make app-win`, or tag `vX.Y.Z` to let CI build all installers and publish only if every job passes.

## Known limitations
- No paid code signing or notarisation, so first-run OS warnings are expected.
- Labs run in a simulator that models the tools; it does not reproduce every feature of the real products.
- Windows, Intel Mac and Linux installers are only smoke-tested in CI, not on physical machines.
- Fullscreen lab routes show an empty 62 px top bar.
