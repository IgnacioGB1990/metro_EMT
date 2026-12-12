"""GTFS (Metro de Madrid, EMT, optionally Cercanías / Metro Ligero) -> one day of vehicle movements.

    python3 pipeline/build.py                     # next Tuesday covered by every feed
    python3 pipeline/build.py --date 2026-12-15   # a specific service day

Reads every data/raw/gtfs_*.zip (or unzipped folder). The mode comes from the file name:
gtfs_metro*, gtfs_emt*, gtfs_cercanias*, gtfs_ligero*. Writes web/data/day.js, a script that sets
window.MADRID_DAY = {meta, bin}, so web/index.html also opens straight from disk (no server needed).

What happens to the data
  1. calendar.txt + calendar_dates.txt -> service_ids running on that date
  2. trips.txt -> trips of those services; frequencies.txt trips are expanded into one trip per departure
  3. shapes.txt -> line geometry in metres (UTM 30N, origin Puerta del Sol), simplified to 2 m.
     Trips with no shape get a straight-line geometry through their stops.
  4. each stop is projected onto its trip's shape (monotonic, loop-safe) -> distance along the line
  5. stops that share the same minute (common in bus timetables) get their times spread by distance
     between the surrounding timed stops, so buses glide instead of jumping
  6. trips with the same shape + stop distances + headsign share one "pattern"; each trip stores only its
     start time and per-stop arrival / departure offsets (uint16 seconds)

Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import datetime as dt
import io
import json
import math
import re
import struct
import sys
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from geo import cumulative, local, project_stops, simplify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "web" / "data"

MODES = ["metro", "ligero", "cercanias", "emt"]
MODE_LABEL = {"metro": "Metro de Madrid", "ligero": "Metro Ligero", "cercanias": "Cercanías", "emt": "EMT"}
MODE_COLOR = {"metro": "#e8e8e8", "ligero": "#4f9fd9", "cercanias": "#e30613", "emt": "#cfe6ff"}

# official line colours, used when routes.txt has no route_color
METRO_COLORS = {
    "1": "#38A3DC", "2": "#E0292F", "3": "#FFE114", "4": "#814109", "5": "#96BF0D", "6": "#9A9999",
    "7": "#FA8F00", "8": "#E66AC0", "9": "#A3348C", "10": "#005AA9", "11": "#009B3A", "12": "#A49800",
    "R": "#FFFFFF", "ML1": "#4F9FD9", "ML2": "#9B4F98", "ML3": "#E2272B",
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


# ----------------------------------------------------------------------------- reading GTFS

class Feed:
    def __init__(self, path: Path, mode: str):
        self.path, self.mode = path, mode
        self.zip = zipfile.ZipFile(path) if path.is_file() else None
        names = self.zip.namelist() if self.zip else [p.name for p in path.iterdir()]
        # some zips wrap everything in a folder
        self.files = {n.rsplit("/", 1)[-1]: n for n in names if n.endswith(".txt")}

    def has(self, name: str) -> bool:
        return name in self.files

    def rows(self, name: str):
        if not self.has(name):
            return
        if self.zip:
            fh = io.TextIOWrapper(self.zip.open(self.files[name]), encoding="utf-8-sig", newline="")
        else:
            fh = open(self.path / self.files[name], encoding="utf-8-sig", newline="")
        with fh:
            for row in csv.DictReader(fh):
                yield {k.strip(): (v or "").strip() for k, v in row.items() if k}


def find_feeds() -> list[Feed]:
    feeds = []
    for p in sorted(RAW.glob("gtfs_*")):
        if p.suffix not in (".zip", "") or p.name.startswith("."):
            continue
        mode = next((m for m in MODES if m in p.stem.lower()), None)
        if mode is None:
            print(f"  ! {p.name}: no sé qué modo es (usa gtfs_metro / gtfs_emt / gtfs_cercanias / gtfs_ligero)")
            continue
        feeds.append(Feed(p, mode))
    return feeds


def secs(t: str) -> int | None:
    if not t:
        return None
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


# ----------------------------------------------------------------------------- calendar

def load_calendar(feed: Feed):
    cal = {}
    for r in feed.rows("calendar.txt"):
        cal[r["service_id"]] = (r["start_date"], r["end_date"], [r[d] == "1" for d in WEEKDAYS])
    exc = defaultdict(dict)
    for r in feed.rows("calendar_dates.txt"):
        exc[r["date"]][r["service_id"]] = r["exception_type"] == "1"
    return cal, exc


def services_on(cal, exc, day: dt.date) -> set[str]:
    key = day.strftime("%Y%m%d")
    wd = day.weekday()
    on = {sid for sid, (a, b, days) in cal.items() if a <= key <= b and days[wd]}
    for sid, added in exc.get(key, {}).items():
        (on.add if added else on.discard)(sid)
    return on


def feed_range(cal, exc) -> tuple[dt.date, dt.date]:
    starts = [a for a, _, _ in cal.values()] + list(exc)
    ends = [b for _, b, _ in cal.values()] + list(exc)
    p = lambda s: dt.datetime.strptime(s, "%Y%m%d").date()  # noqa: E731
    return p(min(starts)), p(max(ends))


def tuesdays(a: dt.date, b: dt.date, wd: int = 1) -> list[dt.date]:
    out, d = [], a + dt.timedelta(days=(wd - a.weekday()) % 7)
    while d <= b:
        out.append(d)
        d += dt.timedelta(days=7)
    return out


def _unused_pick_date(calendars, requested: str | None) -> dt.date:
    """The day shown: --date, else the next Tuesday covered by every feed, else (feeds published for
    different periods) the next Tuesday of the feed that reaches furthest into the future."""
    if requested:
        return dt.date.fromisoformat(requested)
    today = dt.date.today()
    ranges = [feed_range(c, e) for c, e in calendars]
    lo, hi = max(r[0] for r in ranges), min(r[1] for r in ranges)
    common = [d for d in tuesdays(lo, hi) if all(services_on(c, e, d) for c, e in calendars)]
    if common:
        fut = [d for d in common if d >= today]
        return fut[0] if fut else common[-1]
    k = max(range(len(ranges)), key=lambda i: ranges[i][1])
    c, e = calendars[k]
    cand = [d for d in tuesdays(*ranges[k]) if services_on(c, e, d)]
    fut = [d for d in cand if d >= today]
    if fut or cand:
        return fut[0] if fut else cand[-1]
    raise SystemExit("No encuentro un martes con servicio; pasa --date AAAA-MM-DD")


def covers(cal, exc, day: dt.date) -> bool:
    a, b = feed_range(cal, exc)
    return a <= day <= b and bool(services_on(cal, exc, day))


def is_holiday(calendars, day: dt.date) -> bool:
    """A weekday on which some feed that covers it adds a Sunday-only service (EMT: FE on 25 December)."""
    key = day.strftime("%Y%m%d")
    for cal, exc in calendars:
        for sid, added in exc.get(key, {}).items():
            if added and sid in cal and cal[sid][2] == [False] * 6 + [True]:
                return True
    return False


def equivalent_day(cal, exc, day: dt.date, weekday: int) -> dt.date:
    """`day` if the feed runs that day. Otherwise a date of the feed's calendar on `weekday`, about a whole
    number of years away (timetables repeat from one year to the next) and with no exceptions of its own."""
    if covers(cal, exc, day):
        return day
    a, b = feed_range(cal, exc)

    def ok(d):
        return a <= d <= b and d.strftime("%Y%m%d") not in exc and services_on(cal, exc, d)

    for k in range(1, 6):
        for sign in (-1, 1):
            base = day + dt.timedelta(days=364 * k * sign)
            for shift in (0, 1, -1, 2, -2, 3, -3):
                d = base + dt.timedelta(days=shift)
                if d.weekday() == weekday and ok(d):
                    return d
    cand = [d for d in tuesdays(a, b, weekday) if ok(d)]
    if not cand:
        raise SystemExit(f"Un GTFS no tiene ningún {DIAS[weekday]} con servicio")
    return min(cand, key=lambda d: abs((d - day).days))


def group_label(dates: list[dt.date], holidays: set) -> str:
    wds = sorted({d.weekday() for d in dates if d not in holidays})
    parts = []
    if wds:
        runs, run = [], [wds[0]]
        for w in wds[1:]:
            if w == run[-1] + 1:
                run.append(w)
            else:
                runs.append(run)
                run = [w]
        runs.append(run)
        for r in runs:
            parts.append(DIAS[r[0]] if len(r) == 1 else f"{DIAS[r[0]]} a {DIAS[r[-1]]}" if len(r) > 2
                         else f"{DIAS[r[0]]} y {DIAS[r[1]]}")
    hol = sorted(d for d in dates if d in holidays)
    if hol:
        meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
        parts.append("festivos (" + ", ".join(f"{d.day} {meses[d.month - 1]}" for d in hol) + ")")
    return ", ".join(parts[:-1]) + " y " + parts[-1] if len(parts) > 1 else parts[0]


# ----------------------------------------------------------------------------- per feed

def hex_color(c: str, fallback: str) -> str:
    c = (c or "").strip().lstrip("#")
    return "#" + c.upper() if re.fullmatch(r"[0-9A-Fa-f]{6}", c) else fallback


def process_feed(feed: Feed, used: dt.date, routes_out: list, heads: dict, shapes_out: list,
                 shape_key: dict, patterns: dict, trips_out: list, stations: dict) -> dict:
    cal, exc = load_calendar(feed)
    active = services_on(cal, exc, used)

    # routes
    route_idx = {}
    for r in feed.rows("routes.txt"):
        short = r.get("route_short_name") or r.get("route_id")
        mode = feed.mode
        if feed.mode == "metro" and (r.get("route_type") == "0" or short.upper().startswith("ML")):
            mode = "ligero"
        short_clean = re.sub(r"^(L|Línea\s*)", "", short, flags=re.I).strip() if mode == "metro" else short
        fallback = METRO_COLORS.get(short_clean.upper(), MODE_COLOR[mode]) if mode in ("metro", "ligero") else MODE_COLOR[mode]
        color = hex_color(r.get("route_color"), fallback)
        if mode == "emt":
            color = MODE_COLOR["emt"]  # EMT paints everything in its blue; one colour reads better
            routes_out.append({"n": short_clean, "l": r.get("route_long_name", ""), "c": color, "m": mode,
                               "oc": hex_color(r.get("route_color"), "#0178BC")})
            route_idx[r["route_id"]] = len(routes_out) - 1
            continue
        route_idx[r["route_id"]] = len(routes_out)
        routes_out.append({"n": short_clean, "l": r.get("route_long_name", ""), "c": color, "m": mode})

    # trips of the day
    trips = {}
    for t in feed.rows("trips.txt"):
        if t["service_id"] in active and t["route_id"] in route_idx:
            trips[t["trip_id"]] = (route_idx[t["route_id"]], t.get("shape_id", ""), t.get("trip_headsign", ""))
    if not trips:
        print(f"  {feed.path.name}: 0 viajes el {used}")
        return {"trips": 0, "date": used.isoformat()}

    # stops
    stops, stop_info = {}, {}
    for s in feed.rows("stops.txt"):
        try:
            stops[s["stop_id"]] = local(float(s["stop_lon"]), float(s["stop_lat"]))
        except (KeyError, ValueError):
            continue
        stop_info[s["stop_id"]] = (s.get("stop_name", ""), s.get("parent_station", ""), s.get("stop_code", ""))

    # stop_times, only for today's trips
    st = defaultdict(list)
    for r in feed.rows("stop_times.txt"):
        tid = r["trip_id"]
        if tid not in trips:
            continue
        a, d = secs(r.get("arrival_time")), secs(r.get("departure_time"))
        if a is None and d is None:
            a = d = -1  # untimed stop, interpolated below
        st[tid].append((int(r["stop_sequence"]), a if a is not None else d, d if d is not None else a, r["stop_id"]))

    # frequency-based trips
    freqs = defaultdict(list)
    for r in feed.rows("frequencies.txt"):
        if r["trip_id"] in trips:
            freqs[r["trip_id"]].append((secs(r["start_time"]), secs(r["end_time"]), int(r["headway_secs"])))

    # shapes (only the ones used today)
    used_shapes = {s for _, s, _ in trips.values() if s}
    raw_shapes = defaultdict(list)
    for r in feed.rows("shapes.txt"):
        if r["shape_id"] in used_shapes:
            raw_shapes[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lon"]), float(r["shape_pt_lat"])))

    def shape_index(key, pts):
        if key not in shape_key:
            pts = simplify(pts, 2.0)
            shape_key[key] = len(shapes_out)
            shapes_out.append((pts, cumulative(pts)))
        return shape_key[key]

    shape_cache = {}
    freq_seen = set()
    n_trips = 0
    skipped = 0
    for tid, rows in st.items():
        rows.sort()
        rows = [r for r in rows if r[3] in stops]
        if len(rows) < 2:
            skipped += 1
            continue
        route, sid, head = trips[tid]
        stop_xy = [stops[r[3]] for r in rows]
        st_keys = None
        if routes_out[route]["m"] != "emt":
            st_keys = []
            for r in rows:
                name, parent, _ = stop_info.get(r[3], ("", "", ""))
                key = (feed.path.name, parent or r[3])
                st_acc = stations.setdefault(key, {"name": name, "pts": {}, "routes": set()})
                st_acc["pts"][r[3]] = stops[r[3]]
                st_acc["routes"].add(route)
                st_keys.append(key)
        else:                                 # bus: every stop on its own (each side of the street is a stop)
            bus = stations.setdefault("__bus__", {})
            st_keys = []
            for r in rows:
                key = (feed.path.name, r[3])
                if key not in bus:
                    name, _, code = stop_info.get(r[3], ("", "", ""))
                    x, y = stops[r[3]]
                    bus[key] = [len(bus), round(x), round(y), name, code or r[3]]
                st_keys.append(("__bus__", bus[key][0]))

        if sid and sid in raw_shapes:
            if sid not in shape_cache:
                pts = [local(lon, lat) for _, lon, lat in sorted(raw_shapes[sid])]
                shape_cache[sid] = shape_index((feed.path.name, sid), pts)
            si = shape_cache[sid]
        else:
            si = shape_index((feed.path.name, "stops", tuple(r[3] for r in rows)), stop_xy)
        line, cum = shapes_out[si]
        dists = project_stops(line, cum, stop_xy)

        arr = [r[1] for r in rows]
        dep = [r[2] for r in rows]
        arr, dep = spread_times(arr, dep, dists)
        if arr is None:
            skipped += 1
            continue

        if head.isupper():
            head = head.title().replace(" De ", " de ").replace(" Del ", " del ").replace(" La ", " la ").replace(" Las ", " las ").replace(" Los ", " los ").replace(" El ", " el ")
        head_i = heads.setdefault(head, len(heads))
        pkey = (si, route, head_i, tuple(round(d) for d in dists))
        if pkey not in patterns:
            patterns[pkey] = len(patterns)
            stations.setdefault("__pat__", {})[patterns[pkey]] = st_keys
        pi = patterns[pkey]

        starts = [arr[0]]
        if tid in freqs:
            # EMT repeats the same window on every trip of a vehicle block that falls inside it
            # (LA0270019 … LA02700120 all say "10:00-19:59 every 360 s"): the window describes the line,
            # not each trip, so it is expanded once per line + shape + headsign + window.
            starts = []
            for a, b, h in freqs[tid]:
                key = (feed.path.name, route, sid or tuple(r[3] for r in rows), head, a, b, h)
                if key in freq_seen:
                    continue
                freq_seen.add(key)
                t = a
                while t < b:
                    starts.append(t)
                    t += max(h, 30)
            if not starts:
                continue
        base = arr[0]
        offs_a = [x - base for x in arr]
        offs_d = [x - base for x in dep]
        if offs_d[-1] > 65535:
            skipped += 1
            continue
        for s0 in starts:
            trips_out.append((pi, s0, s0 + offs_d[-1], offs_a, offs_d))
            n_trips += 1

    print(f"    {feed.path.name} ({used}): {n_trips:,} viajes ({len(freqs)} por frecuencia), "
          f"{len(raw_shapes)} shapes, {skipped} descartados")
    return {"trips": n_trips, "date": used.isoformat()}


def spread_times(arr, dep, dists):
    """Fill untimed stops and spread runs of equal times by distance."""
    n = len(arr)
    # pass time used for spreading: arrival
    t = [a if a >= 0 else None for a in arr]
    if t[0] is None or t[-1] is None:
        return None, None
    # a stop is an anchor if it has a time strictly greater than the previous anchor
    anchors = [0]
    for i in range(1, n):
        if t[i] is not None and t[i] > t[anchors[-1]]:
            anchors.append(i)
    if anchors[-1] != n - 1:
        anchors.append(n - 1)
    new_a = list(arr)
    new_d = list(dep)
    for i0, i1 in zip(anchors, anchors[1:]):
        d0, d1 = dists[i0], dists[i1]
        ta = dep[i0] if dep[i0] >= 0 else arr[i0]
        tb = arr[i1]
        for k in range(i0 + 1, i1):
            u = (dists[k] - d0) / (d1 - d0) if d1 > d0 else (k - i0) / (i1 - i0)
            new_a[k] = new_d[k] = round(ta + u * (tb - ta))
    for k in range(n):
        if new_d[k] < new_a[k]:
            new_d[k] = new_a[k]
    if any(b < a for a, b in zip(new_d, new_a[1:])):
        return None, None
    return new_a, new_d


# ----------------------------------------------------------------------------- output

SMALL = {"de", "del", "la", "las", "los", "el", "y", "a", "en"}
ROMAN = re.compile(r"^(?=[IVXLC]+$)M*(C[MD]|D?C{0,3})(X[CL]|L?X{0,3})(I[XV]|V?I{0,3})$")


def nice_name(n: str) -> str:
    """'PLAZA DE CASTILLA' -> 'Plaza de Castilla', 'ALFONSO XIII' -> 'Alfonso XIII', 'AEROPUERTO T1-T2-T3' kept."""
    if not n.isupper():
        return n
    out = []
    for k, w in enumerate(re.split(r"(\s+|-)", n)):
        if not w.strip() or w == "-":
            out.append(w)
        elif ROMAN.match(w) or any(ch.isdigit() for ch in w):
            out.append(w)
        elif k > 0 and w.lower() in SMALL:
            out.append(w.lower())
        else:
            out.append(w[:1] + w[1:].lower())
    return "".join(out)


def norm(n: str) -> str:
    n = unicodedata.normalize("NFD", n.lower())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in n if unicodedata.category(c) != "Mn"))


def osm_names() -> dict:
    """Station names with accents from OpenStreetMap (../madrid/data/raw/osm_metro.json.gz), by normalised name."""
    path = ROOT.parent / "madrid" / "data" / "raw" / "osm_metro.json.gz"
    out = defaultdict(list)
    if path.exists():
        for s in json.load(gzip.open(path)):
            if s.get("k") == "s" and s.get("n") and s.get("p"):
                out[norm(s["n"])].append((s["n"], local(*s["p"])))
    return out


def station_list(stations: dict, routes: list) -> list:
    """Merge platforms into stations: same name (ignoring accents and case) less than 600 m apart.
    The GTFS names each line's platform separately (TRIBUNAL on L1 and on L10), so interchanges only appear
    once they are merged."""
    groups = []
    for skey, st in stations.items():
        if skey in ("__pat__", "__bus__"):
            continue
        pts = list(st["pts"].values())
        x = sum(p[0] for p in pts) / len(pts)
        y = sum(p[1] for p in pts) / len(pts)
        key = norm(st["name"])
        for g in groups:
            if g["key"] == key and math.hypot(g["x"] - x, g["y"] - y) < 600:
                g["pts"] += pts
                g["routes"] |= st["routes"]
                g["x"] = sum(p[0] for p in g["pts"]) / len(g["pts"])
                g["y"] = sum(p[1] for p in g["pts"]) / len(g["pts"])
                g["keys"].append(skey)
                break
        else:
            groups.append({"key": key, "name": st["name"], "pts": pts, "routes": set(st["routes"]), "x": x, "y": y,
                           "keys": [skey]})
    osm = osm_names()
    out = []
    for g in groups:
        name = nice_name(g["name"])
        cands = [(math.hypot(px - g["x"], py - g["y"]), n) for n, (px, py) in osm.get(g["key"], [])]
        if cands and min(cands)[0] < 800:
            name = min(cands)[1]
        rs = sorted(g["routes"], key=lambda r: (int(routes[r]["n"]) if routes[r]["n"].isdigit() else 99, routes[r]["n"]))
        out.append(([round(g["x"]), round(g["y"]), name, rs], g["keys"]))
    out.sort(key=lambda s: -len(s[0][3]))     # interchanges first (they win label collisions)
    index = {k: i for i, (_, keys) in enumerate(out) for k in keys}
    return [o for o, _ in out], index


def counts_curve(trips_out, routes, pat_route, step=300):
    lo = min(t[1] for t in trips_out) // step * step
    hi = max(t[2] for t in trips_out) // step * step + step
    curve = {m: [0] * ((hi - lo) // step + 1) for m in MODES}
    for pi, s, e, *_ in trips_out:
        m = routes[pat_route[pi]]["m"]
        for k in range((s - lo + step - 1) // step, (e - lo) // step + 1):
            curve[m][k] += 1
    return lo, step, {m: v for m, v in curve.items() if any(v)}


def pack(arrays):
    """[(name, struct code, values)] -> (bytes, layout). Each array 4-byte aligned."""
    buf = bytearray()
    layout = []
    for name, code, vals in arrays:
        data = struct.pack(f"<{len(vals)}{code}", *vals)
        layout.append({"name": name, "type": code, "length": len(vals), "offset": len(buf)})
        buf += data
        buf += b"\0" * (-len(buf) % 4)
    return bytes(buf), layout


def build_day(feeds, used_dates, label) -> tuple[dict, bytes]:
    routes, heads, shapes, shape_key, patterns, trips, stations = [], {}, [], {}, {}, [], {}
    feed_info = []
    for f, used in zip(feeds, used_dates):
        info = process_feed(f, used, routes, heads, shapes, shape_key, patterns, trips, stations)
        feed_info.append({"file": f.path.name, "mode": f.mode, **info})
    if not trips:
        raise SystemExit("Ningún viaje ese día.")

    trips.sort(key=lambda t: t[1])
    pat_list = sorted(patterns.items(), key=lambda kv: kv[1])
    pat_shape = [k[0] for k, _ in pat_list]
    pat_route = [k[1] for k, _ in pat_list]
    pat_head = [k[2] for k, _ in pat_list]
    pat_off, pat_dist = [0], []
    for k, _ in pat_list:
        pat_dist.extend(k[3])
        pat_off.append(len(pat_dist))

    shape_off, shape_xy, shape_cum = [0], [], []
    for pts, cum in shapes:
        for (x, y), c in zip(pts, cum):
            shape_xy += [x, y]
            shape_cum.append(c)
        shape_off.append(len(shape_cum))

    trip_pat, trip_start, trip_end, t_arr, t_dep = [], [], [], [], []
    for pi, st, e, oa, od in trips:
        trip_pat.append(pi)
        trip_start.append(st)
        trip_end.append(e)
        t_arr += oa
        t_dep += od

    blob, layout = pack([
        ("shapeOff", "I", shape_off), ("shapeXY", "f", shape_xy), ("shapeCum", "f", shape_cum),
        ("patShape", "I", pat_shape), ("patRoute", "I", pat_route), ("patHead", "I", pat_head),
        ("patOff", "I", pat_off), ("patDist", "f", pat_dist),
        ("tripPat", "I", trip_pat), ("tripStart", "I", trip_start), ("tripEnd", "I", trip_end),
        ("tArr", "H", t_arr), ("tDep", "H", t_dep),
    ])
    st_list, st_index = station_list(stations, routes)
    pat_st_keys = stations.get("__pat__", {})
    # stop of each pattern stop: index into meta.stations for rail, into meta.busStops for EMT
    pat_station = []
    for pi, (k, _) in enumerate(pat_list):
        keys = pat_st_keys.get(pi)
        if not keys:
            pat_station += [65535] * len(k[3])
        else:
            pat_station += [x[1] if x[0] == "__bus__" else st_index.get(x, 65535) for x in keys]
    bus_stops = sorted(stations.get("__bus__", {}).values())
    pat_station += [0] * (len(pat_station) % 2)
    blob2, layout2 = pack([("patStation", "H", pat_station)])
    for a in layout2:
        a["offset"] += len(blob)
    blob += blob2
    layout += layout2
    lo, step, curve = counts_curve(trips, routes, pat_route)
    xs, ys = shape_xy[0::2], shape_xy[1::2]
    meta = {
        "label": label,
        "feeds": feed_info,
        "routes": routes, "heads": [h for h, _ in sorted(heads.items(), key=lambda kv: kv[1])],
        "bounds": [min(xs), min(ys), max(xs), max(ys)],
        # rail stations served that day: [x, y, name, [route indices]]
        "stations": st_list,
        # EMT stops served that day: [x, y, name, stop code]
        "busStops": [[b[1], b[2], b[3], b[4]] for b in bus_stops],
        "tMin": min(trip_start), "tMax": max(trip_end),
        "curve": {"t0": lo, "step": step, "counts": curve},
        "layout": layout,
    }
    peak = {m: max(v) for m, v in curve.items()}
    print(f"    {len(trips):,} viajes; máximo simultáneo: "
          + ", ".join(f"{MODE_LABEL[m]} {n}" for m, n in peak.items()))
    return meta, blob


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", help="primer día del calendario, AAAA-MM-DD (por defecto, ayer)")
    ap.add_argument("--days", type=int, default=60, help="días de calendario a preparar (por defecto 60)")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    feeds = find_feeds()
    if not feeds:
        raise SystemExit(f"No hay GTFS en {RAW}. Deja ahí gtfs_metro.zip y gtfs_emt.zip (ver README).")
    print("GTFS:", ", ".join(f"{f.path.name} ({f.mode})" for f in feeds))
    calendars = [load_calendar(f) for f in feeds]
    # yesterday too: before ~4:00 the page shows the previous service day (night buses, last trains)
    start = dt.date.fromisoformat(args.start) if args.start else dt.date.today() - dt.timedelta(days=1)
    dates = [start + dt.timedelta(days=k) for k in range(args.days)]

    # every date -> the service date used in each feed; dates with the same services share one file
    groups: dict[tuple, list] = {}
    holidays = set()
    for d in dates:
        hol = is_holiday(calendars, d)
        if hol:
            holidays.add(d)
        wd = 6 if hol else d.weekday()
        used = [equivalent_day(c, e, d, wd) for c, e in calendars]
        sig = tuple(frozenset(services_on(c, e, u)) for (c, e), u in zip(calendars, used))
        groups.setdefault(sig, []).append((d, used))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cal = {"from": dates[0].isoformat(), "to": dates[-1].isoformat(), "days": {}, "labels": {}, "holidays": []}
    for k, (sig, items) in enumerate(sorted(groups.items(), key=lambda kv: kv[1][0][0].weekday())):
        key = f"d{k}"
        label = group_label([d for d, _ in items], holidays)
        d0, used = items[0]
        print(f"[{key}] {label}: {len(items)} días; horario de " + ", ".join(
            f"{f.mode} {u}" for f, u in zip(feeds, used)))
        meta, blob = build_day(feeds, used, label)
        (out / f"day_{key}.js").write_text(
            "(window.MADRID_DAYS = window.MADRID_DAYS || {})." + key + " = {meta: "
            + json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
            + ', bin: "' + base64.b64encode(blob).decode() + '"};\n', encoding="utf-8")
        cal["labels"][key] = label
        for d, _ in items:
            cal["days"][d.isoformat()] = key
    cal["holidays"] = sorted(d.isoformat() for d in holidays)
    (out / "calendar.js").write_text("window.MADRID_CAL = " + json.dumps(cal, ensure_ascii=False) + ";\n",
                                     encoding="utf-8")
    sizes = sum((out / f"day_d{k}.js").stat().st_size for k in range(len(groups))) / 1e6
    print(f"-> {out.relative_to(ROOT)}/calendar.js + {len(groups)} días tipo ({sizes:.1f} MB), "
          f"del {dates[0]} al {dates[-1]}; festivos: {', '.join(cal['holidays']) or 'ninguno'}")


if __name__ == "__main__":
    main()
