"""Street names for the map (OpenStreetMap, same roads file as base.py).

For every named street: join its OSM ways into chains, then put label anchors along each chain every few
hundred metres. Each anchor keeps how far the street stays straight around it, so the browser only writes a
name where it fits along the street.

Writes web/data/names.js (window.MADRID_NAMES = {names, n, bin}); bin = per anchor
int16 x, int16 y (m from Puerta del Sol), int16 angle (0.1°), uint16 straight half-length (m), uint16 name,
uint8 class, uint8 pad. Anchors sorted by importance (class, then street length).
"""
from __future__ import annotations

import base64
import gzip
import json
import math
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from base import CLASSES, MADRID_RAW  # noqa: E402
from geo import local  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data" / "names.js"
SPACING = {0: 400, 1: 300, 2: 200, 3: 140}        # metres between anchors of the same street
MAX_DEV = 7.0                                     # m a street may bend under its label
ABBR = [(r"^Calle ", "C. "), (r"^Avenida ", "Av. "), (r"^Paseo ", "P.º "), (r"^Plaza ", "Pl. "),
        (r"^Glorieta ", "Glta. "), (r"^Carretera ", "Ctra. "), (r"^Camino ", "Cno. "), (r"^Ronda ", "Rda. "),
        (r"^Travesía ", "Trva. "), (r"^Costanilla ", "Cost. "), (r"^Callejón ", "Cjón. "), (r"^Pasaje ", "Pje. ")]


def short(name: str) -> str:
    for a, b in ABBR:
        if re.match(a, name):
            return re.sub(a, b, name)
    return name


def chains(ways: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Join ways that share end points into long polylines."""
    key = lambda p: (round(p[0]), round(p[1]))
    ways = [w for w in ways if len(w) > 1]
    ends = defaultdict(list)
    for i, w in enumerate(ways):
        ends[key(w[0])].append(i); ends[key(w[-1])].append(i)
    used = [False] * len(ways)
    out = []
    for i in range(len(ways)):
        if used[i]:
            continue
        used[i] = True
        line = list(ways[i])
        for _ in range(2):                          # grow the tail, then flip and grow the other end
            while True:
                tip = key(line[-1])
                j = next((j for j in ends[tip] if not used[j]), None)
                if j is None:
                    break
                used[j] = True
                w = ways[j] if key(ways[j][0]) == tip else ways[j][::-1]
                line += w[1:]
            line.reverse()
        out.append(line)
    return out


def cum(line):
    d = [0.0]
    for a, b in zip(line, line[1:]):
        d.append(d[-1] + math.dist(a, b))
    return d


def point_at(line, c, s):
    i = max(0, min(len(c) - 2, next((k for k in range(len(c) - 1) if c[k + 1] >= s), len(c) - 2)))
    a, b = line[i], line[i + 1]
    f = 0 if c[i + 1] == c[i] else (s - c[i]) / (c[i + 1] - c[i])
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), i


def straight(line, c, s):
    """Largest half-length L (m) for which the street stays within MAX_DEV of a straight chord around s."""
    best = None
    for L in (15, 25, 40, 60, 85, 115, 150, 200, 260):
        if s - L < 0 or s + L > c[-1]:
            break
        (p0, i0), (p1, i1) = point_at(line, c, s - L), point_at(line, c, s + L)
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        n = math.hypot(dx, dy)
        if n < 1.6 * L:                            # doubles back
            break
        dev = max((abs((q[0] - p0[0]) * dy - (q[1] - p0[1]) * dx) / n for q in line[i0 + 1:i1 + 1]), default=0)
        if dev > MAX_DEV:
            break
        best = (L, p0, p1)
    return best


def main() -> None:
    raw = Path(sys.argv[1]) if len(sys.argv) > 1 else MADRID_RAW / "osm_madrid_roads.geojson.gz"
    feats = json.load(gzip.open(raw))["features"]
    cls_of = {h: c for c, hs in CLASSES.items() for h in hs}
    ways, klass = defaultdict(list), {}
    for f in feats:
        p = f["properties"]
        c, name = cls_of.get(p.get("highway")), p.get("name")
        if c is None or not name or p.get("highway", "").endswith("_link"):
            continue
        g = f["geometry"]
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"] if g["type"] == "MultiLineString" else []
        for part in parts:
            ways[name].append([local(lon, lat) for lon, lat in part])
        klass[name] = min(klass.get(name, 9), c)
    names = sorted(ways)
    idx = {n: i for i, n in enumerate(names)}
    anchors = []
    for name in names:
        c = klass[name]
        for line in chains(ways[name]):
            cl = cum(line)
            if cl[-1] < 40:
                continue
            sp = SPACING[c]
            k = max(1, int(cl[-1] // sp))
            for j in range(k):
                s = cl[-1] * (j + .5) / k
                st = straight(line, cl, s)
                if not st:
                    continue
                L, p0, p1 = st
                ang = math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0]))
                if ang > 90: ang -= 180
                if ang <= -90: ang += 180
                x, y = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
                if abs(x) > 32000 or abs(y) > 32000:
                    continue
                anchors.append((c, -cl[-1], x, y, ang, L, idx[name]))
    anchors.sort(key=lambda a: (a[0], a[1]))
    bin_ = b"".join(struct.pack("<hhhHHBB", round(x), round(y), round(ang * 10), round(L), n, c, 0)
                    for c, _, x, y, ang, L, n in anchors)
    OUT.write_text("window.MADRID_NAMES = " + json.dumps({
        "names": [short(n) for n in names], "n": len(anchors),
        "bin": base64.b64encode(bin_).decode()}, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"{len(names)} calles, {len(anchors)} etiquetas, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
