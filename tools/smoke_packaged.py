#!/usr/bin/env python3
"""Start the built app as a user would and check that its window shows the interface.

    python tools/smoke_packaged.py desktop-app/dist

macOS runs the built .app, Windows installs the NSIS installer silently and runs the installed app, Linux runs the
AppImage (needs libfuse2 and xvfb). The app is started with FIXITLAB_SMOKE_TEST=1: it loads, prints SMOKE_RESULT
and quits. Used by .github/workflows/release.yml.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def one(paths, what: str) -> Path:
    found = sorted(paths)
    if not found:
        raise SystemExit(f"{what} not found")
    return found[0]


def command(dist: Path) -> list[str]:
    if sys.platform == "darwin":
        return [str(one(dist.glob("mac*/FixItLab.app/Contents/MacOS/FixItLab"), "FixItLab.app"))]
    if sys.platform == "win32":
        installer = one(dist.glob("*win-x64.exe"), "the installer")
        subprocess.run([str(installer), "/S"], check=True, timeout=900)  # noqa: S603 built by this run
        programs = Path(os.environ["LOCALAPPDATA"]) / "Programs"
        return [str(one(programs.glob("*/FixItLab.exe"), "the installed app"))]
    image = one(dist.glob("*.AppImage"), "the AppImage")
    image.chmod(0o755)
    return ["xvfb-run", "-a", str(image)]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        env = {**os.environ, "FIXITLAB_SMOKE_TEST": "1", "FIXITLAB_DATA_DIR": data}
        done = subprocess.run(command(Path(argv[0]).resolve()), env=env, capture_output=True,  # noqa: S603
                              text=True, encoding="utf-8", errors="replace", timeout=600)
    print(done.stdout[-8000:], done.stderr[-8000:], sep="\n")
    line = next((x for x in done.stdout.splitlines() if x.startswith("SMOKE_RESULT ")), "")
    result = json.loads(line.partition(" ")[2]) if line else {}
    ok = done.returncode == 0 and result.get("ok") is True and result.get("chars", 0) > 0
    print("the packaged app started" if ok else f"the packaged app did not start (exit code {done.returncode})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
