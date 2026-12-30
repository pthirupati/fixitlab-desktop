#!/bin/sh
# Rewrite backend/requirements-lock.txt: every package a release installs, for every system, with its
# hashes. Run after changing a requirements file, or to take updates. Needs uv (pip install uv).
set -e
cd "$(dirname "$0")/../../backend"
uv pip compile --universal --generate-hashes --python-version 3.12 requirements-build.in -o requirements-lock.txt
