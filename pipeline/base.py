"""Base map: streets of Madrid (OpenStreetMap) + district outlines (sigma.madrid.es).

Reuses the raw files of the Madrid project (../madrid/data/raw), so nothing is downloaded:
    osm_madrid_roads.geojson.gz   -> calles por categoría, simplificadas a 4 m
    madrid_barrios.json.gz        -> límites de los 21 distritos (EPSG:25830)
    osm_metro.json.gz / osm_cercanias.json.gz -> estaciones (puntos, para el fondo)

Writes web/data/base.js (window.MADRID_BASE = {...}), int16 metres from Puerta del Sol, base64.
"""
from __future__ import annotations

import base64
import gzip
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from geo import ORIGIN, local, simplify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MADRID_RAW = ROOT.parent / "madrid" / "data" / "raw"
OUT = ROOT / "web" / "data" / "base.js"

CLASSES = {  # class index: highway values
    0: {"motorway", "trunk", "motorway_link", "trunk_link"},
    1: {"primary", "secondary", "primary_link", "secondary_link"},
    2: {"tertiary", "tertiary_link", "unclassified"},
    3: {"residential", "living_street", "pedestrian"},
}
LIM = 32_000


def q(v: float) -> int:
    return max(-LIM, min(LIM, round(v)))


def main() -> None:
    raw = Path(sys.argv[1]) if len(sys.argv) > 1 else MADRID_RAW
    roads = json.load(gzip.open(raw / "osm_madrid_roads.geojson.gz"))["features"]
    cls_of = {h: c for c, hs in CLASSES.items() for h in hs}
    lines = {c: [] for c in CLASSES}
    for f in roads:
        c = cls_of.get(f["properties"].get("highway"))
        g = f["geometry"]
        if c is None or g["type"] != "LineString":
            continue
        pts = simplify([local(lon, lat) for lon, lat in g["coordinates"]], 4.0 if c < 3 else 6.0)
        if len(pts) >= 2:
            lines[c].append(pts)

    b = json.load(gzip.open(raw / "madrid_barrios.json.gz"))
    districts = []
    for _, name, rings in b["d"]:
        for ring in rings:
            districts.append([(x - ORIGIN[0], y - ORIGIN[1]) for x, y in ring])

    def encode(polys):
        out = bytearray()
        for p in polys:
            out += struct.pack("<H", len(p))
            out += struct.pack(f"<{2 * len(p)}h", *[q(v) for xy in p for v in xy])
        return base64.b64encode(bytes(out)).decode()

    stations = []
    for name, cat in (("osm_metro.json.gz", "m"), ("osm_cercanias.json.gz", "c")):
        try:
            for s in json.load(gzip.open(raw / name)):
                if (cat == "c" or s.get("k") == "s") and s.get("p"):
                    x, y = local(*s["p"])
                    stations.append([round(x), round(y), cat])
        except FileNotFoundError:
            pass

    data = {"roads": {str(c): encode(v) for c, v in lines.items()}, "districts": encode(districts),
            "stations": stations}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("window.MADRID_BASE = " + json.dumps(data, separators=(",", ":")) + ";\n")
    print(", ".join(f"clase {c}: {len(v):,} calles" for c, v in lines.items()),
          f"| {len(districts)} anillos de distrito | {len(stations)} estaciones")
    print(f"-> {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
