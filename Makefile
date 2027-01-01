# FixItLab Desktop task runner. Run `make help`.
PY := backend/.venv/bin/python
TEST_SETTINGS := DJANGO_SETTINGS_MODULE=config.settings_desktop

.DEFAULT_GOAL := help
.PHONY: validate-scenarios e2e help setup dev test frontend catalog backend-bundle app-mac app-win site-manifest clean

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

setup:  ## Create the backend venv and install all dependencies
	python3.12 -m venv backend/.venv
	$(PY) -m pip install -r backend/requirements-desktop.txt pyinstaller
	cd frontend && npm ci
	cd desktop-app && npm ci

dev:  ## Run the engine on :8765 (use `cd frontend && npm run dev:desktop` in another tab)
	cd backend && ../$(PY) -m desktop.run_server

test:  ## Run the desktop backend test suite
	cd backend && $(TEST_SETTINGS) ../$(PY) manage.py test desktop
	cd desktop-app && node --test test/*.test.js

validate-scenarios:  ## Validate scenario.yaml files and the bundled catalog (non-zero exit on errors)
	$(PY) tools/validate_scenarios.py

frontend:  ## Build the desktop web bundle
	cd frontend && npm run build:desktop

catalog:  ## Seed and compress the bundled catalog database (about 3 minutes)
	$(PY) tools/build_catalog_db.py

backend-bundle: frontend catalog  ## Freeze the engine with PyInstaller
	cd backend && DJANGO_SETTINGS_MODULE=config.settings_desktop ../$(PY) -m PyInstaller ../packaging/backend.spec --noconfirm \
		--distpath ../build/backend-dist --workpath ../build/pyi-work

app-mac: backend-bundle  ## Build the macOS installer (run on a Mac)
	cd desktop-app && npm run dist:mac

app-win: backend-bundle  ## Build the Windows installer (run on Windows)
	cd desktop-app && npm run dist:win

MANIFEST_SRC ?= site/manifest.src.json
MANIFEST_OUT ?= site/manifest.json

site-manifest:  ## Sign site/manifest.src.json into site/manifest.json (needs the release published and your signing key)
	$(PY) tools/release/sign_manifest.py $(MANIFEST_SRC) $(MANIFEST_OUT)

e2e:  ## Restart-persistence and scenario-update end-to-end checks (needs build/catalog)
	$(PY) tools/e2e/persistence.py
	$(PY) tools/e2e/update_flow.py

clean:  ## Remove build output
	rm -rf build frontend/dist-desktop desktop-app/dist
