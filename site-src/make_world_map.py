#!/usr/bin/env python3
"""Regenerate site-src/public/map/world.json from Natural Earth (public domain).

    python3 site-src/make_world_map.py ne_50m_admin_0_countries.geojson

Source: github.com/nvkelso/natural-earth-vector, tag v5.1.2, geojson/.
Writes one grid dot per patch of land, grouped by country code.
Equirectangular, latitude 84 to -58.
"""
import json
import sys
from pathlib import Path

WIDTH, TOP, BOTTOM = 1000, 84, -58
SCALE = WIDTH / 360
STEP = 5.5  # dot spacing in map units


def xy(lon, lat):
    return round((lon + 180) * SCALE, 1), round((TOP - lat) * SCALE, 1)


def inside(lon, lat, ring):
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def main(countries_file):
    shapes, points = [], {}
    features = json.loads(Path(countries_file).read_text(encoding="utf-8"))["features"]
    # Sovereign states first, so a dependency sharing a code does not move the point.
    for f in sorted(features, key=lambda f: f["properties"].get("scalerank", 9)):
        p = f["properties"]
        if p.get("ADM0_A3") == "ATA":
            continue
        code = p.get("ISO_A2_EH") or ""
        if not (len(code) == 2 and code.isalpha()):
            code = "--"  # land with no country code is drawn but never coloured
        g = f["geometry"]
        for polygon in g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]:
            ring = polygon[0]
            lons, lats = [c[0] for c in ring], [c[1] for c in ring]
            shapes.append((code, ring, min(lons), max(lons), min(lats), max(lats)))
        if code != "--":
            points.setdefault(code, (p["LABEL_X"], p["LABEL_Y"]))

    dots = {}
    height = round((TOP - BOTTOM) * SCALE)
    for row in range(int(height // STEP)):
        lat = TOP - (row + 0.5) * STEP / SCALE
        near = [s for s in shapes if s[4] <= lat <= s[5]]
        for col in range(int(WIDTH // STEP)):
            lon = (col + 0.5) * STEP / SCALE - 180
            for code, ring, west, east, _, _ in near:
                if west <= lon <= east and inside(lon, lat, ring):
                    dots.setdefault(code, []).extend((col, row))
                    break
    # Small places (Singapore, Bahrain) fall between grid points: give each one its own dot.
    for code, (lon, lat) in points.items():
        if code not in dots and BOTTOM < lat < TOP:
            x, y = xy(lon, lat)
            dots[code] = [int(x // STEP), int(y // STEP)]
    out = Path(__file__).resolve().parent / "public" / "map" / "world.json"
    out.write_text(json.dumps({"width": WIDTH, "height": height, "step": STEP,
                               "dots": dict(sorted(dots.items()))}, separators=(",", ":")), encoding="utf-8")
    print(f"{out}: {out.stat().st_size} bytes, {len(dots)} countries")


if __name__ == "__main__":
    main(sys.argv[1])
