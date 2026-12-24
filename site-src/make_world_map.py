#!/usr/bin/env python3
"""Regenerate site-src/public/map/world.json from Natural Earth (public domain).

    python3 site-src/make_world_map.py ne_110m_admin_0_countries.geojson ne_50m_admin_0_countries.geojson

Source: github.com/nvkelso/natural-earth-vector, tag v5.1.2, geojson/. The 110m file
draws the land; the 50m file supplies a label point per country code (it includes
small places such as Singapore). Equirectangular, latitude 84 to -58.
"""
import json
import sys
from pathlib import Path

WIDTH, TOP, BOTTOM = 1000, 84, -58
SCALE = WIDTH / 360


def xy(lon, lat):
    return round((lon + 180) * SCALE, 1), round((TOP - lat) * SCALE, 1)


def ring_path(ring):
    points = []
    for lon, lat in ring:
        p = xy(lon, max(BOTTOM, min(TOP, lat)))
        if not points or abs(p[0] - points[-1][0]) + abs(p[1] - points[-1][1]) >= 1.2:
            points.append(p)
    return "M" + "L".join(f"{x:g} {y:g}" for x, y in points) + "Z" if len(points) > 2 else ""


def main(land_file, points_file):
    paths = []
    for f in json.loads(Path(land_file).read_text(encoding="utf-8"))["features"]:
        if f["properties"].get("ADM0_A3") == "ATA":
            continue
        g = f["geometry"]
        polygons = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        paths.extend(ring_path(polygon[0]) for polygon in polygons)
    points = {}
    features = json.loads(Path(points_file).read_text(encoding="utf-8"))["features"]
    # Sovereign states first, so a dependency sharing a code does not move the point.
    for f in sorted(features, key=lambda f: f["properties"].get("scalerank", 9)):
        p = f["properties"]
        code = p.get("ISO_A2_EH") or ""
        if len(code) == 2 and code.isalpha() and code != "AQ":
            points.setdefault(code, list(xy(p["LABEL_X"], p["LABEL_Y"])))
    out = Path(__file__).resolve().parent / "public" / "map" / "world.json"
    out.write_text(json.dumps({"width": WIDTH, "height": round((TOP - BOTTOM) * SCALE), "land": "".join(paths),
                               "points": dict(sorted(points.items()))}, separators=(",", ":")), encoding="utf-8")
    print(f"{out}: {out.stat().st_size} bytes, {len(points)} country points")


if __name__ == "__main__":
    main(*sys.argv[1:3])
