"""Operasyon motoru — arayüzden bağımsız.

Simülasyonu ilerletir; trafik çatışması (STCA/TCAS), yakıt durumu ve kısıtlı saha
öngörülerini hesaplar; aktif uyarı listesini tutar; CockpitAI ve localhost köprüsü
için canlı durum anlık görüntüsü üretir. Tkinter içermez, test edilebilir.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from typing import Optional

from avionics import airports as avair
from avionics import conflict as avconf
from avionics import fuel as avfuel
from avionics import geo as avgeo
from avionics import weather as avwx
from avionics.airspace import inside as zones_inside
from avionics.airspace import time_to_infringement_min
from avionics.routing import AviationRouter
from avionics.sim import Simulator
from cockpit_ai import paths as cpaths

from . import notam
from .config import BIRD_ROUTES, METAR_STATIONS, ZONES
from .models import DataMgr, Flight, OperationLog

# Uyarı öncelik sırası (küçük = daha acil)
ALERT_RANK = {"LOSS": 0, "RA": 1, "MAYDAY_FUEL": 2, "TA": 3, "AIRSPACE": 4, "MINIMUM_FUEL": 5,
              "NOTAM": 6, "PROXIMATE": 7, "LOW_FUEL": 8}
ALERT_TEXT = {"LOSS": "AYRIM KAYBI", "RA": "TCAS RA", "TA": "TCAS TA", "PROXIMATE": "YAKIN TRAFİK",
              "MAYDAY_FUEL": "MAYDAY FUEL", "MINIMUM_FUEL": "MINIMUM FUEL", "LOW_FUEL": "DÜŞÜK YAKIT",
              "AIRSPACE": "SAHA İHLALİ", "NOTAM": "NOTAM"}


@dataclass
class Alert:
    key: str
    level: str
    ident: str
    text: str
    since: float

    @property
    def rank(self) -> int:
        return ALERT_RANK.get(self.level, 9)

    @property
    def title(self) -> str:
        return ALERT_TEXT.get(self.level, self.level)


class RoutePlanner:
    """A* havacılık rotalayıcısı + Open-Meteo seyir seviyesi rüzgarı (ağ yoksa rüzgarsız)."""

    METEO_URL = "https://api.open-meteo.com/v1/forecast"
    TIMEOUT = 6

    def __init__(self, zones=ZONES, bird_routes=BIRD_ROUTES):
        self.router = AviationRouter(list(zones), bird_routes)
        self.router.zones = zones           # ortak liste: NOTAM sahaları eklendiğinde rota önerisi de görür

    @staticmethod
    def pressure_level(alt_ft: float) -> int:
        if alt_ft >= 32_000:
            return 250
        if alt_ft >= 24_000:
            return 300
        if alt_ft >= 14_000:
            return 500
        if alt_ft >= 7_000:
            return 700
        return 850

    def fetch_winds_aloft(self, lat: float, lon: float, alt_ft: float) -> tuple[float, float]:
        lvl = self.pressure_level(alt_ft)
        url = (f"{self.METEO_URL}?latitude={lat:.2f}&longitude={lon:.2f}"
               f"&hourly=wind_speed_{lvl}hPa,wind_direction_{lvl}hPa&forecast_hours=1&wind_speed_unit=kn")
        req = urllib.request.Request(url, headers={"User-Agent": "GOKVATAN-RoutePlanner/4.1"})
        with urllib.request.urlopen(req, timeout=self.TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
        h = data.get("hourly", {})
        return float(h[f"wind_direction_{lvl}hPa"][0]), float(h[f"wind_speed_{lvl}hPa"][0])

    def suggest(self, start: tuple, end: tuple, alt_ft: float = 30_000, tas_kt: float = 450) -> list[dict]:
        mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        try:
            wdir, wkt = self.fetch_winds_aloft(mid[0], mid[1], alt_ft)
            source = f"Open-Meteo {self.pressure_level(alt_ft)} hPa"
        except Exception:
            wdir, wkt = 0.0, 0.0
            source = "Rüzgar verisi yok"
        opts = self.router.suggest(start, end, alt_ft, tas_kt, wdir, wkt)
        return [o.to_legacy(wkt, source) for o in opts]


class OpsEngine:
    def __init__(self, data: Optional[DataMgr] = None, oplog: Optional[OperationLog] = None):
        self.data = data or DataMgr()
        self.oplog = oplog or OperationLog()
        self.route_planner = RoutePlanner()
        self.sim = Simulator(time_scale=20.0, loop=True)
        self.advisories: list = []
        self.fuel_status: dict = {}
        self.zone_warn: dict = {}
        self.alerts: dict[str, Alert] = {}
        self.metar_cache: dict[str, str] = {}
        self.wind_source = "yok"
        self.metar_source = "bekleniyor"
        self.history: dict[str, list] = {}        # iz geçmişi (son konumlar)
        self._ra_pairs: dict = {}
        self._last_hist = 0.0
        self.operator = ""

    # ------------------------------------------------------------ hava verisi
    def load_weather(self) -> None:
        """Arka planda çağrılır. Ağ yoksa sessizce geçer."""
        got = 0
        for icao in METAR_STATIONS:
            raw = avwx.fetch_metar(icao, timeout=4)
            if raw:
                self.metar_cache[icao] = raw
                got += 1
        self.metar_source = f"{got}/{len(METAR_STATIONS)} istasyon" if got else "alınamadı"
        try:
            wdir, wkt = self.route_planner.fetch_winds_aloft(39.0, 34.0, 33_000)
            self.sim.set_wind(wdir, wkt)
            self.wind_source = f"FL330 {wdir:03.0f}°/{wkt:.0f} kt"
        except Exception:
            self.wind_source = "alınamadı"

    def metar(self, icao: str) -> Optional[avwx.Metar]:
        raw = self.metar_cache.get(icao)
        return avwx.parse_metar(raw) if raw else None

    # ------------------------------------------------------------ simülasyon
    def block_fuel(self, f: Flight, m) -> Optional[float]:
        if not m or len(f.route) < 2:
            return None
        perf = avfuel.AircraftPerf.from_model(m)
        total = avgeo.route_length_nm(f.route)
        hw = sum(avgeo.wind_components(self.sim.wind_dir, self.sim.wind_kt, avgeo.initial_bearing(a, b))[0]
                 * avgeo.haversine_nm(a, b) for a, b in zip(f.route, f.route[1:])) / max(total, 1e-6)
        p = avfuel.plan(perf, total, f.altitude, headwind_kt=hw)
        return p.total - p.taxi

    def step(self, dt: float, now: Optional[float] = None) -> list[Alert]:
        """Simülasyonu dt saniye ilerletir; YENİ ortaya çıkan uyarıları döner."""
        now = now or time.time()
        for f in self.data.flights:
            m = self.data.get_model(f.model)
            block = None if f.ident in self.sim.state else self.block_fuel(f, m)
            self.sim.step(f, m, dt, now, block)
        if now - self._last_hist >= 4.0:
            self._last_hist = now
            for f in self.data.flights:
                h = self.history.setdefault(f.ident, [])
                if not h or avgeo.haversine_nm(h[-1], (f.lat, f.lon)) > 0.5:
                    h.append((f.lat, f.lon))
                    del h[:-6]
        self._update_safety()
        return self._update_alerts(now)

    def _update_safety(self) -> None:
        tracks = []
        self.fuel_status, self.zone_warn = {}, {}
        for f in self.data.flights:
            st = self.sim.state.get(f.ident)
            if not st or st.phase == "LANDED" or f.status in ("COMPLETED", "EMERGENCY_LANDED"):
                continue
            trk = self.sim.ground_track(f)
            tracks.append(avconf.Track(f.ident, f.lat, f.lon, f.altitude, st.gs_kt, trk, st.vs_fpm))
            m = self.data.get_model(f.model)
            if m:
                self.fuel_status[f.ident] = avfuel.monitor(
                    avfuel.AircraftPerf.from_model(m), st.fob_kg, st.remaining_nm, st.gs_kt or m.speed_kt,
                    phase=st.phase, alt_ft=st.alt, cruise_alt_ft=st.cruise_alt)
            inz = zones_inside((f.lat, f.lon), f.altitude, ZONES)
            if inz:
                self.zone_warn[f.ident] = f"{inz[0].name} sahası içinde"
            else:
                tti = time_to_infringement_min((f.lat, f.lon), trk, st.gs_kt, f.altitude, ZONES, horizon_min=6)
                if tti:
                    self.zone_warn[f.ident] = f"{tti[0]} sahasına {tti[1]:.0f} dk"
        self.advisories = avconf.scan(tracks, "PROXIMATE")
        by_pair = {(a.a, a.b): a for a in self.advisories}
        for a in self.advisories:
            if a.level in ("RA", "LOSS") and a.action_a and (a.a, a.b) not in self._ra_pairs:
                self._ra_pairs[(a.a, a.b)] = (1 if a.action_a.startswith("CLIMB") else -1,
                                              1 if a.action_b.startswith("CLIMB") else -1)
                self.oplog.write(a.a, "TCAS_RA", {"intruder": a.b, "own": a.action_a,
                                                  "intruder_action": a.action_b,
                                                  "range_nm": round(a.range_nm, 1), "t_cpa_s": round(a.t_cpa_s)})
        for pair in list(self._ra_pairs):
            cur = by_pair.get(pair)
            if cur is None or cur.t_cpa_s <= 0:
                del self._ra_pairs[pair]
        senses = {}
        for (ia, ib), (sa, sb) in self._ra_pairs.items():
            senses[ia], senses[ib] = sa, sb
        for f in self.data.flights:
            self.sim.set_ra(f.ident, senses.get(f.ident, 0))

    def _update_alerts(self, now: float) -> list[Alert]:
        current: dict[str, Alert] = {}

        def add(key, level, ident, text):
            prev = self.alerts.get(key)
            current[key] = Alert(key, level, ident, text, prev.since if prev else now)

        for a in self.advisories:
            if a.level == "PROXIMATE":
                continue
            add(f"TR:{a.a}:{a.b}", a.level, f"{a.a}/{a.b}",
                f"{a.a}–{a.b}  menzil {a.range_nm:.1f} NM, CPA {a.t_cpa_s:.0f} sn, "
                f"dikey {abs(a.vsep_cpa_ft):.0f} ft" + (f"  [{a.action_a} / {a.action_b}]" if a.action_a else ""))
        for ident, fs in self.fuel_status.items():
            if fs.level in ("MAYDAY_FUEL", "MINIMUM_FUEL"):
                add(f"FU:{ident}", fs.level, ident, fs.message)
            elif fs.level == "LOW":
                add(f"FU:{ident}", "LOW_FUEL", ident, fs.message)
        for ident, msg in self.zone_warn.items():
            add(f"AS:{ident}", "AIRSPACE", ident, msg)
        for ident, msg in notam.flight_warnings(self.data.flights).items():
            add(f"NT:{ident}", "NOTAM", ident, msg)
        new = [a for k, a in current.items() if k not in self.alerts
               or self.alerts[k].level != a.level]
        self.alerts = current
        return sorted(new, key=lambda a: a.rank)

    def sorted_alerts(self) -> list[Alert]:
        return sorted(self.alerts.values(), key=lambda a: (a.rank, a.since))

    def worst_level(self, ident: str) -> Optional[str]:
        lv = [a for a in self.alerts.values() if ident in a.ident.split("/")]
        return min(lv, key=lambda a: a.rank).level if lv else None

    # ------------------------------------------------------------ bağlam
    def cockpit_context(self) -> dict:
        flights = []
        for f in self.data.flights:
            m = self.data.get_model(f.model)
            st = self.sim.state.get(f.ident)
            fs = self.fuel_status.get(f.ident)
            flights.append({
                "ident": f.ident, "callsign": f.callsign, "kind": f.kind, "model": f.model,
                "origin": f.origin, "dest": f.dest, "status": f.status,
                "lat": round(f.lat, 4), "lon": round(f.lon, 4), "alt": f.altitude, "heading": round(f.heading),
                "gs": round(st.gs_kt) if st else f.speed, "vs_fpm": round(st.vs_fpm) if st else 0,
                "phase": st.phase if st else "", "remaining_nm": round(st.remaining_nm, 1) if st else None,
                "eta_min": self.sim.eta_minutes(f.ident), "fob_kg": round(st.fob_kg) if st else None,
                "burn_kgh": m.fuel_kgh if m else None,
                "req_rwy_m": avair.required_runway_m(m.mtype if m else "", f.kind),
                "fuel_status": fs.level if fs else "?",
                "fuel_status_detail": fs.__dict__ if fs else None,
                "zone_warning": self.zone_warn.get(f.ident),
            })
        return {"ts": time.time(), "flights": flights,
                "models": {n: {"name": n, "fuel_kgh": m.fuel_kgh, "speed_kt": m.speed_kt, "alt_ft": m.alt_ft,
                               "range_nm": m.range_nm, "mtype": m.mtype} for n, m in self.data.models.items()},
                "advisories": [a.text() for a in self.advisories],
                "zones": [z.label() + ("" if z.is_active() else " (pasif)") for z in ZONES]}

    def write_snapshot(self) -> None:
        try:
            p = cpaths.live_state_file()
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cockpit_context(), ensure_ascii=False, default=str), "utf-8")
            tmp.replace(p)
        except OSError:
            pass
