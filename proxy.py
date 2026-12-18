"""Local proxy for EMT Madrid's MobilityLabs API + static server for the map.

    python3 proxy.py              # then open http://localhost:8651

Why a proxy: the API needs your credentials (X-ClientId + passKey, or email + password), and they must not end
up in index.html where anyone could read them. This script keeps them on your Mac (read from .env), logs in,
reuses the accessToken until it expires, caches each stop for 15 s and adds the CORS header the browser needs.

.env (same folder, never commit it):
    EMT_CLIENT_ID=...
    EMT_PASS_KEY=...
  or
    EMT_EMAIL=...
    EMT_PASSWORD=...

Endpoints
    /                       the map (web/), served from localhost so geolocation works in any browser
    /api/ping               {"ok": true, "auth": "clientid" | "email" | null}
    /api/arrivals?stop=72   next buses at EMT stop 72: line, destination, seconds, metres, bus, lon/lat
    /api/arrivals?stop=72&raw=1   the API's answer untouched (to check the format; it holds no credentials)

Standard library only.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
PORT = int(os.environ.get("PORT", "8651"))
API = "https://openapi.emtmadrid.es"
CACHE_S = 15


def load_env() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("EMT_CLIENT_ID", "EMT_PASS_KEY", "EMT_EMAIL", "EMT_PASSWORD"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


ENV = load_env()
AUTH = "clientid" if ENV.get("EMT_CLIENT_ID") and ENV.get("EMT_PASS_KEY") else \
       "email" if ENV.get("EMT_EMAIL") and ENV.get("EMT_PASSWORD") else None


def http(method: str, url: str, headers: dict, body: dict | None = None, timeout: float = 30) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**headers, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            return e.code, {}


# ------------------------------------------------------------------------------------------- login

_token = {"value": None, "until": 0.0}
_lock = threading.Lock()


def token(force: bool = False) -> str:
    with _lock:
        if not force and _token["value"] and time.time() < _token["until"]:
            return _token["value"]
        if AUTH == "clientid":
            h = {"X-ClientId": ENV["EMT_CLIENT_ID"], "passKey": ENV["EMT_PASS_KEY"]}
        elif AUTH == "email":
            h = {"email": ENV["EMT_EMAIL"], "password": ENV["EMT_PASSWORD"]}
        else:
            raise RuntimeError("Faltan credenciales en .env")
        status, d, err = 0, {}, None
        for attempt in range(3):                 # the login endpoint is sometimes slow: retry before giving up
            try:
                t0 = time.time()
                status, d = http("GET", f"{API}/v1/mobilitylabs/user/login/", h, timeout=45)
                print(f"  login: HTTP {status} en {time.time() - t0:.1f} s")
                break
            except (TimeoutError, OSError) as e:      # socket timeout, DNS, connection refused
                err = e
                print(f"  login: intento {attempt + 1} sin respuesta ({e})")
                time.sleep(2)
        else:
            raise RuntimeError(f"La EMT no responde al login ({err}). Prueba de nuevo en un rato.")
        data = (d.get("data") or [{}])[0]
        tok = data.get("accessToken")
        if not tok:
            raise RuntimeError(f"Login rechazado (HTTP {status}, code {d.get('code')}: {d.get('description')})")
        life = float(data.get("tokenSecExpiration") or 3600)
        _token.update(value=tok, until=time.time() + max(60.0, life - 120))
        print(f"  login OK ({AUTH}); token válido {int(life / 60)} min")
        return tok


# ------------------------------------------------------------------------------------------- arrivals

_cache: dict = {}


def arrives_raw(stop: str) -> dict:
    body = {"cultureInfo": "ES", "Text_StopRequired_YN": "Y", "Text_EstimationsRequired_YN": "Y",
            "Text_IncidencesRequired_YN": "N",
            "DateTime_Referenced_Incidencies_YYYYMMDD": dt.date.today().strftime("%Y%m%d")}
    last = None
    for attempt in range(2):
        tok = token(force=attempt == 1)
        for url in (f"{API}/v3/transport/busemtmad/stops/{stop}/arrives/all/",
                    f"{API}/v2/transport/busemtmad/stops/{stop}/arrives/"):
            status, d = http("POST", url, {"accessToken": tok}, body)
            last = (status, d)
            if status == 401 or str(d.get("code")) in ("80", "81", "83"):   # token expired / not valid
                break
            if status == 200 and d.get("data"):
                return d
        else:
            break
    status, d = last
    raise RuntimeError(f"La API respondió HTTP {status}, code {d.get('code')}: {d.get('description')}")


def find_arrive_list(d) -> list:
    """The arrivals list is data[0].Arrive in v2/v3; look for it anywhere to be safe."""
    if isinstance(d, dict):
        for k, v in d.items():
            if k.lower() == "arrive" and isinstance(v, list):
                return v
        for v in d.values():
            r = find_arrive_list(v)
            if r:
                return r
    elif isinstance(d, list):
        for v in d:
            r = find_arrive_list(v)
            if r:
                return r
    return []


SMALL = {"de", "del", "la", "las", "los", "el", "y", "a", "en"}


def nice(name: str) -> str:
    """'ESTACION DE ATOCHA' -> 'Estacion de Atocha' (the API gives destinations in capitals)."""
    words = name.strip().lower().split()
    return " ".join(w if k and w in SMALL else w[:1].upper() + w[1:] for k, w in enumerate(words))


def simplify(d: dict, stop: str) -> dict:
    out = []
    for a in find_arrive_list(d):
        g = (a.get("geometry") or {}).get("coordinates") or [None, None]
        secs = a.get("estimateArrive")
        out.append({
            "line": str(a.get("line", "")).strip(),
            "dest": nice(str(a.get("destination", ""))),
            "secs": int(secs) if isinstance(secs, (int, float)) or str(secs).isdigit() else None,
            "dist": a.get("DistanceBus"),
            "bus": a.get("bus"),
            "lon": g[0], "lat": g[1],
        })
    out.sort(key=lambda a: (a["secs"] is None, a["secs"] or 0))
    return {"ok": True, "stop": stop, "at": time.time(), "arrivals": out}


def arrivals(stop: str, raw: bool) -> dict:
    now = time.time()
    hit = _cache.get(stop)
    if not hit or now - hit[0] > CACHE_S:
        hit = (now, arrives_raw(stop))
        _cache[stop] = hit
    return hit[1] if raw else {**simplify(hit[1], stop), "at": hit[0]}


# ------------------------------------------------------------------------------------------- server

class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def json(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return None
        if u.path == "/api/ping":
            return self.json(200, {"ok": True, "auth": AUTH})
        if u.path == "/api/arrivals":
            q = parse_qs(u.query)
            stop = (q.get("stop") or [""])[0]
            if not stop.isdigit():
                return self.json(400, {"ok": False, "error": "stop debe ser el número de parada EMT"})
            try:
                return self.json(200, arrivals(stop, raw="raw" in q))
            except (TimeoutError, OSError) as e:
                return self.json(504, {"ok": False, "error": f"la EMT no responde ({e})"})
            except Exception as e:               # noqa: BLE001 - report to the page, keep serving
                return self.json(502, {"ok": False, "error": str(e)})
        return super().do_GET()

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)


def main():
    if not AUTH:
        print("Aviso: no hay credenciales en .env; la página funcionará solo con el horario programado.")
    else:
        try:
            token()
        except Exception as e:                   # noqa: BLE001
            print("Aviso:", e)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, directory=str(WEB)))
    print(f"Mapa en http://localhost:{PORT}   (Ctrl+C para parar)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
