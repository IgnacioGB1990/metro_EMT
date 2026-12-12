"""Small geometry helpers, standard library only.

Everything is drawn in ETRS89 / UTM 30N metres (EPSG:25830, the same CRS as the Catastro and the
barrios layer of the Madrid project), shifted so that the origin is Puerta del Sol.
"""
from __future__ import annotations

import math

# Puerta del Sol (km 0) in EPSG:25830
ORIGIN = (440_310.0, 4_474_250.0)

_A = 6_378_137.0
_F = 1 / 298.257222101  # GRS80
_K0 = 0.9996
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_LON0 = math.radians(-3.0)  # UTM zone 30 central meridian


def utm30(lon: float, lat: float) -> tuple[float, float]:
    """WGS84 / ETRS89 lon, lat in degrees -> UTM 30N easting, northing (metres)."""
    phi = math.radians(lat)
    lam = math.radians(lon)
    n = _A / math.sqrt(1 - _E2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = _EP2 * math.cos(phi) ** 2
    a = math.cos(phi) * (lam - _LON0)
    e4, e6 = _E2 * _E2, _E2 * _E2 * _E2
    m = _A * ((1 - _E2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi
              - (3 * _E2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
              + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi)
              - (35 * e6 / 3072) * math.sin(6 * phi))
    x = _K0 * n * (a + (1 - t + c) * a ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * _EP2) * a ** 5 / 120)
    y = _K0 * (m + n * math.tan(phi) * (a * a / 2 + (5 - t + 9 * c + 4 * c * c) * a ** 4 / 24
                                         + (61 - 58 * t + t * t + 600 * c - 330 * _EP2) * a ** 6 / 720))
    return x + 500_000.0, y


def local(lon: float, lat: float) -> tuple[float, float]:
    """lon, lat -> metres east / north of Puerta del Sol."""
    x, y = utm30(lon, lat)
    return x - ORIGIN[0], y - ORIGIN[1]


def simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker, iterative (shapes can have thousands of points)."""
    if len(pts) < 3:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    tol2 = tol * tol
    while stack:
        i, j = stack.pop()
        ax, ay = pts[i]
        bx, by = pts[j]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        best, bi = -1.0, -1
        for k in range(i + 1, j):
            px, py = pts[k]
            if L2 == 0:
                d2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
                d2 = (px - ax - u * dx) ** 2 + (py - ay - u * dy) ** 2
            if d2 > best:
                best, bi = d2, k
        if best > tol2:
            keep[bi] = True
            stack.append((i, bi))
            stack.append((bi, j))
    return [p for p, k in zip(pts, keep) if k]


def cumulative(pts: list[tuple[float, float]]) -> list[float]:
    out = [0.0]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        out.append(out[-1] + math.hypot(bx - ax, by - ay))
    return out


def project_stops(line: list[tuple[float, float]], cum: list[float],
                  stops: list[tuple[float, float]]) -> list[float]:
    """Distance along `line` of each stop, monotonic in stop order.

    Scans forward from the previous stop and keeps the nearest segment, but stops scanning once a
    close match (< 40 m) is more than 1.5 km behind: that keeps loops (circular L6, buses that come
    back along the same street) from snapping a stop onto a later pass of the line.
    """
    out: list[float] = []
    seg0, d0 = 0, 0.0
    nseg = len(line) - 1
    for sx, sy in stops:
        best, best_d, best_seg = float("inf"), d0, seg0
        for j in range(seg0, nseg):
            ax, ay = line[j]
            bx, by = line[j + 1]
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((sx - ax) * dx + (sy - ay) * dy) / L2))
            along = cum[j] + u * math.sqrt(L2)
            if along < d0:  # same segment as the previous stop, but behind it
                u = (d0 - cum[j]) / math.sqrt(L2) if L2 else 0.0
                along = d0
            px, py = ax + u * dx, ay + u * dy
            dist = math.hypot(sx - px, sy - py)
            if dist < best:
                best, best_d, best_seg = dist, along, j
            if best < 40 and cum[j] - best_d > 1500:
                break
        out.append(best_d)
        seg0, d0 = best_seg, best_d
    return out
