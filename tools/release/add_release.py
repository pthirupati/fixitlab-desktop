#!/usr/bin/env python3
"""Make a newly published app release the latest in site/manifest.src.json.

    python3 tools/release/add_release.py 1.5.0 --notes "What is new"

The release it replaces moves to "versions", with the checksums that were signed for it,
so people on older versions can still choose it. Then run `make site-manifest`.
Nothing is signed or published here.

    python3 tools/release/add_release.py 1.0.0 --notes "..." --restart-numbering

starts the numbering again: the new release is the only one listed, whatever its number. Use it only when the
earlier releases and their tags have been deleted, because their downloads are dropped from the list. Apps
already installed with a higher number are not offered the new release.
"""
import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PREFIX = "https://github.com/pthirupati/fixitlab-desktop/releases/download/"
INSTALLERS = {"mac-arm64": "mac-arm64.dmg", "mac-x64": "mac-x64.dmg",
              "win-x64": "win-x64.exe", "linux-x64": "linux-x64.AppImage"}


def _numbers(version: str) -> tuple:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"Not a release version (X.Y.Z): {version!r}")
    return tuple(int(p) for p in version.split("."))


def add_release(source: dict, signed: dict, version: str, notes: str, restart: bool = False) -> dict:
    """The new source manifest. `signed` is the manifest published now, for its checksums."""
    _numbers(version)
    app = {"version": version, "notes": notes,
           "downloads": {p: f"{PREFIX}v{version}/FixItLab-{version}-{tail}" for p, tail in INSTALLERS.items()}}
    if restart or not source.get("app"):
        return {**source, "app": app, "versions": []}
    previous = dict(source["app"])
    if _numbers(version) <= _numbers(previous["version"]):
        raise SystemExit(f"{version} is not newer than {previous['version']}, the latest now "
                         "(--restart-numbering starts again once the earlier releases are deleted)")
    published = signed.get("app") or {}
    if published.get("version") == previous["version"] and published.get("downloads") == previous.get("downloads"):
        previous["sha256"] = published.get("sha256", {})
    older = [v for v in source.get("versions", []) if v["version"] != previous["version"]]
    return {**source, "app": app, "versions": [previous, *older]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    ap.add_argument("--notes", required=True)
    ap.add_argument("--src", type=Path, default=REPO / "site" / "manifest.src.json")
    ap.add_argument("--signed", type=Path, default=REPO / "site" / "manifest.json")
    ap.add_argument("--restart-numbering", action="store_true",
                    help="list only this release: the earlier releases and tags have been deleted")
    a = ap.parse_args(argv)
    signed = json.loads(a.signed.read_text()) if a.signed.is_file() else {}
    result = add_release(json.loads(a.src.read_text()), signed, a.version, a.notes, a.restart_numbering)
    a.src.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"{a.version} is now the latest in {a.src}. Publish the release, then run: make site-manifest")
    if result["versions"] and not result["versions"][0].get("sha256"):
        print(f"Note: {result['versions'][0]['version']} has no pinned checksums; "
              "signing will read them from its release.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
