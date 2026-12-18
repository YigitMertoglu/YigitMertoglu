"""GÖKVATAN Localhost Köprüsü — EFB / tablet / harici araç entegrasyonu için JSON API.

Güvenlik:
  * Yalnızca 127.0.0.1'e bağlanır (dış ağdan erişilemez).
  * /api/health dışındaki tüm uç noktalar `X-Bridge-Token` başlığı ister.
    Token ilk çalıştırmada rastgele üretilir ve kullanıcı klasöründe saklanır.
  * Güvenlik duvarı (firewall.py): IP izin listesi, uç nokta kontrolü, istek
    sınırı ve acil kilit — Güvenlik Operasyon Merkezi'nden yönetilir.
  * Token Güvenlik Operasyon Merkezi'nden yenilenebilir; çalışan servis yeni
    token'ı bir sonraki istekte kullanır.
  * İstek gövdesi 64 KB ile sınırlıdır; tüm çağrılar denetim kaydına yazılır.

Uç noktalar:
  GET  /api/health                 — servis durumu (token gerekmez)
  GET  /api/flights                — radar uygulamasının canlı anlık görüntüsü
  GET  /api/advisories             — aktif TCAS/STCA tavsiyeleri
  GET  /api/airports               — meydan veritabanı
  GET  /api/metar?raw=...          — METAR çözümleme  (veya ?icao=LTFM canlı)
  POST /api/fuel-plan              — {"model": {...} | "model_name": str, "origin": "ESB", "dest": "IST", "headwind_kt": 0}
  POST /api/diversion              — {"lat":..,"lon":..,"gs_kt":..,"required_rwy_m":..,"emergency":".."}
  POST /api/route                  — {"start":[lat,lon],"end":[lat,lon],"alt_ft":30000}
  POST /api/ftl                    — {"report":"06:30","sectors":4,"minutes":660}

Çalıştırma:  python cockpit_bridge.py  [--port 8765]
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from avionics import airports, diversion, fatigue, fuel, routing, weather
from avionics.airspace import Zone
from avionics.geo import haversine_nm

from . import paths
from .audit import AuditLog
from .firewall import Firewall

MAX_BODY = 64 * 1024
DEFAULT_PORT = 8765

DEFAULT_ZONES = [Zone("NOTAM T-07", 39.45, 33.10, 42), Zone("Ege Tatbikat", 38.65, 26.85, 34),
                 Zone("Doğu Tampon", 38.70, 41.20, 48)]


def _write_token(tok: str) -> None:
    p = paths.bridge_token_file()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(tok, "utf-8")
    tmp.replace(p)
    try:
        p.chmod(0o600)
    except OSError:
        pass


def load_token() -> str:
    p = paths.bridge_token_file()
    if p.exists():
        tok = p.read_text("utf-8").strip()
        if len(tok) >= 32:
            return tok
    tok = secrets.token_urlsafe(32)
    _write_token(tok)
    return tok


def token_fingerprint(tok: Optional[str] = None) -> str:
    """Token'ın kendisini göstermeden doğrulanabilir kısa parmak izi."""
    tok = tok if tok is not None else load_token()
    h = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16].upper()
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


def rotate_token(by: str, audit: Optional[AuditLog] = None) -> str:
    tok = secrets.token_urlsafe(32)
    _write_token(tok)
    (audit or AuditLog()).write(by, "BRIDGE_TOKEN_ROTATED", {"fingerprint": token_fingerprint(tok)})
    return tok


def probe(port: int = DEFAULT_PORT, timeout: float = 0.4) -> bool:
    """Köprü servisi bu bilgisayarda çalışıyor mu?"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def read_live_state() -> dict:
    p = paths.live_state_file()
    if not p.exists():
        return {"flights": [], "advisories": [], "stale": True, "note": "Radar uygulaması (main.py) çalışmıyor."}
    try:
        data = json.loads(p.read_text("utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"flights": [], "advisories": [], "stale": True}
    data["stale"] = time.time() - data.get("ts", 0) > 15
    return data


class Handler(BaseHTTPRequestHandler):
    token: str = ""            # boşsa token dosyadan okunur (yenileme anında geçerli olur)
    audit: AuditLog = None  # type: ignore[assignment]
    firewall: Firewall = None  # type: ignore[assignment]
    server_version = "GOKVATAN-Bridge/4.2"

    # -------------------------------------------------------------- yardımcılar
    def log_message(self, fmt, *args):  # konsolu sessiz tut, denetim kaydı yeterli
        pass

    def _send(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        got = self.headers.get("X-Bridge-Token", "")
        return bool(got) and hmac.compare_digest(got, self.token or load_token())

    def _deny(self, path: str, reason: str, code: int, msg: str) -> None:
        self.audit.write("bridge", "BRIDGE_DENIED", {"path": path, "ip": self.client_address[0], "reason": reason})
        self._send(code, {"error": msg})

    def _firewall(self) -> bool:
        path = urlparse(self.path).path
        ok, reason, code = self.firewall.check(self.client_address[0], path)
        if ok:
            return True
        from .firewall import DENY_TEXT
        self._deny(path, reason, code, DENY_TEXT.get(reason, "Erişim reddedildi"))
        return False

    def _body(self) -> Optional[dict]:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self._send(413, {"error": "İstek çok büyük"})
            return None
        try:
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send(400, {"error": "Geçersiz JSON"})
            return None

    def _guard(self) -> bool:
        if not self._authorized():
            self._deny(urlparse(self.path).path, "token", 401, "Geçersiz veya eksik X-Bridge-Token")
            return False
        return True

    # -------------------------------------------------------------- GET
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not self._firewall():
            return
        if url.path == "/api/health":
            st = read_live_state()
            return self._send(200, {"status": "ok", "time": datetime.now().isoformat(timespec="seconds"),
                                    "radar_online": not st.get("stale", True)})
        if not self._guard():
            return
        self.audit.write("bridge", "BRIDGE_GET", {"path": url.path})
        if url.path == "/api/flights":
            st = read_live_state()
            return self._send(200, {"stale": st.get("stale"), "flights": st.get("flights", [])})
        if url.path == "/api/advisories":
            return self._send(200, {"advisories": read_live_state().get("advisories", [])})
        if url.path == "/api/airports":
            return self._send(200, [{"icao": a.icao, "iata": a.iata, "name": a.name, "lat": a.lat, "lon": a.lon,
                                     "elev_ft": a.elev_ft, "runways": a.runways} for a in airports.AIRPORTS])
        if url.path == "/api/metar":
            raw = q.get("raw") or (weather.fetch_metar(q["icao"]) if q.get("icao") else None)
            if not raw:
                return self._send(400, {"error": "raw veya icao parametresi gerekli / METAR alınamadı"})
            m = weather.parse_metar(raw)
            ap = airports.find(m.station)
            rw = weather.runway_winds(m, ap.runway_headings()) if ap else []
            return self._send(200, {"raw": m.raw, "category": m.category, "ceiling_ft": m.ceiling_ft,
                                    "wind": [m.wind_dir, m.wind_kt, m.gust_kt], "visibility_m": m.visibility_m,
                                    "hazards": m.has_hazard, "summary": m.describe(),
                                    "runways": [r.__dict__ for r in rw]})
        return self._send(404, {"error": "Bulunamadı"})

    # -------------------------------------------------------------- POST
    def do_POST(self):
        url = urlparse(self.path)
        if not self._firewall() or not self._guard():
            return
        body = self._body()
        if body is None:
            return
        self.audit.write("bridge", "BRIDGE_POST", {"path": url.path})
        try:
            if url.path == "/api/fuel-plan":
                return self._send(200, self._fuel(body))
            if url.path == "/api/diversion":
                opts = diversion.advise((float(body["lat"]), float(body["lon"])), float(body.get("gs_kt", 300)),
                                        int(body.get("required_rwy_m", 2000)), body.get("emergency", "Motor arızası"),
                                        fob_kg=body.get("fob_kg"), burn_kgh=body.get("burn_kgh"))
                return self._send(200, [{"icao": o.airport.icao, "iata": o.airport.iata, "name": o.airport.name,
                                         "distance_nm": o.distance_nm, "bearing": o.bearing, "eta_min": o.eta_min,
                                         "score": o.score, "reachable": o.reachable, "notes": o.notes} for o in opts])
            if url.path == "/api/route":
                r = routing.AviationRouter(DEFAULT_ZONES, [])
                opts = r.suggest(tuple(body["start"]), tuple(body["end"]), float(body.get("alt_ft", 30000)),
                                 float(body.get("tas_kt", 450)))
                return self._send(200, [o.to_legacy(0, "gokvatan-astar") for o in opts])
            if url.path == "/api/ftl":
                hh, mm = map(int, str(body["report"]).split(":"))
                start = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
                rep = fatigue.assess(start, int(body["minutes"]), int(body.get("sectors", 2)))
                return self._send(200, rep.__dict__)
        except (KeyError, ValueError, TypeError) as ex:
            return self._send(400, {"error": f"Eksik/hatalı alan: {ex}"})
        return self._send(404, {"error": "Bulunamadı"})

    @staticmethod
    def _fuel(body: dict) -> dict:
        m = body.get("model")
        if not m:
            models = read_live_state().get("models", {})
            m = models.get(body.get("model_name", ""))
            if not m:
                raise KeyError("model / model_name")
        perf = fuel.AircraftPerf(m.get("name", body.get("model_name", "?")), float(m["fuel_kgh"]),
                                 float(m["speed_kt"]), int(m["alt_ft"]), float(m["range_nm"]))
        a, b = airports.find(body["origin"]), airports.find(body["dest"])
        if not a or not b:
            raise ValueError("Bilinmeyen meydan kodu")
        alt = min((x for x in airports.AIRPORTS if x.icao != b.icao and x.longest_rwy_m >= 2000),
                  key=lambda x: haversine_nm(x.pos, b.pos))
        p = fuel.plan(perf, haversine_nm(a.pos, b.pos), body.get("cruise_alt_ft"), float(body.get("headwind_kt", 0)),
                      haversine_nm(b.pos, alt.pos))
        d = p.to_dict()
        d["alternate_airport"] = alt.icao
        return d


def make_server(port: int = DEFAULT_PORT, token: Optional[str] = None) -> ThreadingHTTPServer:
    load_token()     # ilk çalıştırmada token dosyasını oluştur
    handler = type("BoundHandler", (Handler,), {"token": token or "", "audit": AuditLog(), "firewall": Firewall()})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def run_localhost_bridge(argv: Optional[list] = None) -> None:
    ap = argparse.ArgumentParser(description="GÖKVATAN localhost köprüsü")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--show-token", action="store_true", help="Erişim token'ını yazdır ve çık")
    args = ap.parse_args(argv)
    token = load_token()
    if args.show_token:
        print(token)
        return
    srv = make_server(args.port, token)
    AuditLog().write("bridge", "BRIDGE_START", {"port": args.port})
    print(f"GÖKVATAN köprüsü: http://127.0.0.1:{args.port}  (yalnızca bu bilgisayardan erişilebilir)")
    print(f"Token dosyası   : {paths.bridge_token_file()}")
    print("Örnek          : curl -H \"X-Bridge-Token: $(python cockpit_bridge.py --show-token)\" "
          f"http://127.0.0.1:{args.port}/api/flights")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        AuditLog().write("bridge", "BRIDGE_STOP", {})
