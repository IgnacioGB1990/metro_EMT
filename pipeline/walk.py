"""Walking network for the "Estás aquí" route: OpenStreetMap streets and footpaths of Madrid as a graph.

    python3 pipeline/walk.py            # reads ../madrid/data/raw/osm_madrid_roads.geojson.gz and osm_metro.json.gz

Vertices are the points where two or more ways meet (OSM ways share the exact same node there) plus way ends;
edges are the pieces of way between them, simplified to 3 m. Motorways, trunk roads and their slip roads are left
out (no pavement). Metro entrances (railway=subway_entrance) are kept as points so the route ends at a door, not at
the middle of the platform.

Writes web/data/walk.js: window.MADRID_WALK = {nv, ne, bin, entrances}. Binary, little endian:
  int16  vx[nv], vy[nv]            vertex position, metres from Puerta del Sol
  uint32 ea[ne], eb[ne]            edge ends
  uint16 elen[ne]                  edge length (m)
  uint32 goff[ne + 1]              offsets into the interior points of each edge
  int16  gxy[2 * ng]               interior points
"""
from __future__ import annotations

import base64
import gzip
import json
import math
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from geo import local, simplify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MADRID_RAW = ROOT.parent / "madrid" / "data" / "raw"
OUT = ROOT / "web" / "data" / "walk.js"

NO_WALK = {"motorway", "motorway_link", "trunk", "trunk_link", "construction", "proposed", "raceway", "bus_guideway"}
LIM = 32_000


def q(v: float) -> int:
    return max(-LIM, min(LIM, round(v)))


def main() -> None:
    raw = Path(sys.argv[1]) if len(sys.argv) > 1 else MADRID_RAW
    feats = json.load(gzip.open(raw / "osm_madrid_roads.geojson.gz"))["features"]
    ways = []
    for f in feats:
        p, g = f["properties"], f["geometry"]
        h = p.get("highway")
        if not h or h in NO_WALK or g["type"] != "LineString" or p.get("foot") == "no" or p.get("access") == "private":
            continue
        ways.append([(round(lon, 7), round(lat, 7)) for lon, lat in g["coordinates"]])

    uses = Counter()
    for w in ways:
        for c in w:
            uses[c] += 1
        uses[w[0]] += 1
        uses[w[-1]] += 1
    vid: dict = {}
    vx, vy = [], []

    def vertex(c):
        if c not in vid:
            vid[c] = len(vx)
            x, y = local(*c)
            vx.append(q(x))
            vy.append(q(y))
        return vid[c]

    ea, eb, elen, goff, gxy = [], [], [], [0], []
    for w in ways:
        start = 0
        for k in range(1, len(w)):
            if uses[w[k]] < 2 and k != len(w) - 1:
                continue
            seg = w[start:k + 1]
            pts = [local(*c) for c in seg]
            length = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(pts, pts[1:]))
            a, b = vertex(seg[0]), vertex(seg[-1])
            if a != b and length > 0:
                ea.append(a)
                eb.append(b)
                elen.append(max(1, min(65535, round(length))))
                for x, y in simplify(pts, 3.0)[1:-1]:
                    gxy += [q(x), q(y)]
                goff.append(len(gxy) // 2)
            start = k

    entrances = []
    try:
        for s in json.load(gzip.open(raw / "osm_metro.json.gz")):
            if s.get("k") == "e" and s.get("p"):
                x, y = local(*s["p"])
                entrances.append([round(x), round(y)])
    except FileNotFoundError:
        pass

    nv, ne = len(vx), len(ea)
    blob = bytearray()
    for code, arr in (("h", vx), ("h", vy), ("I", ea), ("I", eb), ("H", elen), ("I", goff), ("h", gxy)):
        blob += struct.pack(f"<{len(arr)}{code}", *arr)
        blob += b"\0" * (-len(blob) % 4)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("window.MADRID_WALK = " + json.dumps(
        {"nv": nv, "ne": ne, "ng": len(gxy) // 2, "entrances": entrances, "bin": base64.b64encode(bytes(blob)).decode()},
        separators=(",", ":")) + ";\n")
    print(f"{len(ways):,} vías a pie -> {nv:,} cruces, {ne:,} tramos, {len(entrances)} bocas de metro")
    print(f"-> {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
