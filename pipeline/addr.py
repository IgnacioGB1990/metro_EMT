"""Street addresses of Madrid (official street directory) for the "¿A dónde vas?" search.

    python3 pipeline/addr.py        # reads data/raw/madrid_direcciones.csv

Source: Ayuntamiento de Madrid, «Callejero oficial · Relación de direcciones vigentes, con coordenadas»
(datos.madrid.es, dataset 213605, CC BY 4.0): ~214,000 numbered addresses (portals) with ETRS89 / UTM 30N
coordinates. Kilometre points and plots of motorways are left out.

Writes web/data/addr.js: window.MADRID_ADDR = {streets, quals, bin}
  streets: [display name, search key, first address, count]   (addresses sorted by street, then number)
  quals:   address qualifiers ("", "A", "B", "BIS"...)
  bin:     int16 x[n], int16 y[n] (metres from Puerta del Sol), uint16 number[n], uint8 qualifier[n]
"""
from __future__ import annotations

import base64
import csv
import json
import re
import struct
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from geo import ORIGIN  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "raw" / "madrid_direcciones.csv"
OUT = ROOT / "web" / "data" / "addr.js"

SMALL = {"de", "del", "la", "las", "los", "el", "y", "a", "en", "e"}
ROMAN = re.compile(r"^(?=[IVXLC]+$)M*(C[MD]|D?C{0,3})(X[CL]|L?X{0,3})(I[XV]|V?I{0,3})$")


def nice(words: str, first_upper: bool = True) -> str:
    out = []
    for k, w in enumerate(words.split()):
        if ROMAN.match(w) or any(ch.isdigit() for ch in w):
            out.append(w)
        elif (k or not first_upper) and w.lower() in SMALL:
            out.append(w.lower())
        else:
            out.append("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")))
    return " ".join(out)


def norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    return re.sub(r"[^a-z0-9ñ ]+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


def num(s: str) -> float:
    return float(s.replace(",", "."))


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC
    by_street = defaultdict(list)
    names = {}
    with open(src, encoding="latin-1", newline="") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            if r["CLASE_APP"].strip() != "NUMERO":
                continue
            try:
                n = int(r["NUMERO"])
                x, y = num(r["UTMX_ETRS"]) - ORIGIN[0], num(r["UTMY_ETRS"]) - ORIGIN[1]
            except ValueError:
                continue
            via = r["COD_VIA"]
            if via not in names:
                clase = nice(r["VIA_CLASE"].strip())
                par = r["VIA_PAR"].strip().lower()
                nombre = nice(r["VIA_NOMBRE_ACENTOS"].strip() or r["VIA_NOMBRE"].strip())
                names[via] = " ".join(p for p in (clase, par, nombre) if p)
            by_street[via].append((n, r["CALIFICADOR"].strip().upper(), round(x), round(y)))

    quals = [""]
    qidx = {"": 0}
    streets, xs, ys, ns, qs = [], [], [], [], []
    for via, items in sorted(by_street.items(), key=lambda kv: norm(names[kv[0]])):
        items.sort()
        first = len(xs)
        seen = set()
        for n, q, x, y in items:
            if (n, q) in seen:
                continue
            seen.add((n, q))
            if q not in qidx:
                qidx[q] = len(quals)
                quals.append(q)
            xs.append(max(-32000, min(32000, x)))
            ys.append(max(-32000, min(32000, y)))
            ns.append(min(65535, n))
            qs.append(qidx[q])
        streets.append([names[via], norm(names[via]), first, len(xs) - first])

    blob = bytearray()
    for code, arr in (("h", xs), ("h", ys), ("H", ns), ("B", qs)):
        blob += struct.pack(f"<{len(arr)}{code}", *arr)
        blob += b"\0" * (-len(blob) % 4)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("window.MADRID_ADDR = " + json.dumps(
        {"n": len(xs), "streets": streets, "quals": quals, "bin": base64.b64encode(bytes(blob)).decode()},
        ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"{len(streets):,} calles, {len(xs):,} portales -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")
    print("ejemplos:", [s[0] for s in streets[:3]], [s[0] for s in streets if "Alcal" in s[0]][:3])


if __name__ == "__main__":
    main()
