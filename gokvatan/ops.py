"""Operasyon motoru — arayüzden bağımsız.

Simülasyonu ilerletir; trafik çatışması (STCA/TCAS), yakıt durumu ve kısıtlı saha
öngörülerini hesaplar; aktif uyarı listesini tutar; CockpitAI ve localhost köprüsü
için canlı durum anlık görüntüsü üretir. Tkinter içermez, test edilebilir.
"""
from __future__ import annotations

import json
import time
import urllib.request
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from avionics import adsb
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
ALERT_RANK = {"FEED": 0, "LOSS": 0, "EMERG": 1, "RA": 1, "MAYDAY_FUEL": 2, "TA": 3, "AIRSPACE": 4,
              "MINIMUM_FUEL": 5, "NOTAM": 6, "PROXIMATE": 7, "LOW_FUEL": 8}
ALERT_TEXT = {"LOSS": "AYRIM KAYBI", "RA": "TCAS RA", "TA": "TCAS TA", "PROXIMATE": "YAKIN TRAFİK",
              "MAYDAY_FUEL": "MAYDAY FUEL", "MINIMUM_FUEL": "MINIMUM FUEL", "LOW_FUEL": "DÜŞÜK YAKIT",
              "AIRSPACE": "SAHA İHLALİ", "NOTAM": "NOTAM", "EMERG": "ACİL DURUM",
              "FEED": "GÖZETİM VERİSİ YOK"}
# Gerçek gözetim verisinde çatışma öngörüsü yer sisteminindir (STCA); hava aracındaki TCAS'ın ne dediği bilinmez.
ALERT_TEXT_LIVE = {"TA": "STCA ÖN UYARI", "RA": "STCA UYARI"}
EMERG_TAG = {"general": "EMRG", "downed": "EMRG", "nordo": "RCF", "unlawful": "HIJ", "minfuel": "MINFUEL",
             "lifeguard": "MED"}
# Meydan yakınında alçak irtifada çatışma taraması yapılmaz (yaklaşma / kalkış; yer sistemlerindeki STCA
# bastırma bölgesinin ve TCAS'ın alçak irtifa kısıtının sadeleştirilmiş karşılığı).
TERMINAL_INHIBIT_NM = 6.0
TERMINAL_INHIBIT_FT = 2500.0


@dataclass
class Alert:
    key: str
    level: str
    ident: str
    text: str
    since: float
    live: bool = False

    @property
    def rank(self) -> int:
        return ALERT_RANK.get(self.level, 9)

    @property
    def title(self) -> str:
        if self.live and self.level in ALERT_TEXT_LIVE:
            return ALERT_TEXT_LIVE[self.level]
        return ALERT_TEXT.get(self.level, self.level)


def _tti_text(zone: str, minutes: float) -> str:
    return f"{zone} sahasına 1 dk'dan az" if minutes < 1 else f"{zone} sahasına {minutes:.0f} dk"


def _phase(tr: adsb.AdsbTrack) -> str:
    if tr.on_ground:
        return "GROUND"
    if tr.vs_fpm > 500:
        return "CLIMB"
    if tr.vs_fpm < -500:
        return "DESCENT"
    return "CRUISE"


class LiveFlight:
    """Gözetim verisinden gelen iz. Arayüz için hem uçuş (Flight) hem durum (SimState) gibi davranır.
    Çağrı işareti bir uçuş planıyla eşleşirse (`plan`) kimlik, tip ve rota plandan gelir; konum, seviye ve hız her
    zaman gözetim verisindendir."""
    live = True
    status = "ACTIVE"
    ra_sense = 0

    def __init__(self, ident: str, tr: adsb.AdsbTrack, now: float, plan: Optional[Flight] = None):
        self.ident = ident
        self.icao = tr.icao
        self.plan = plan
        self.callsign = tr.callsign or (plan.callsign if plan else "")
        self.lat, self.lon = tr.lat, tr.lon
        self.alt = float(tr.alt_ft) if tr.alt_ft is not None else 0.0
        self.alt_known = tr.alt_ft is not None
        self.gs_kt = float(tr.gs_kt or 0.0)
        self.track = float(tr.track_deg or 0.0)
        self.vs_fpm = float(tr.vs_fpm or 0.0)
        self.phase = _phase(tr)
        self.squawk = tr.squawk
        self.emergency = tr.emergency_kind
        self.category = tr.category
        self.pos_age = tr.pos_age(now)
        self.coasting = tr.coasting(now)
        self.messages = tr.messages
        self.rejected = tr.rejected

    # Flight uyumluluğu
    @property
    def kind(self) -> str:
        return self.plan.kind if self.plan else "surveillance"

    @property
    def model(self) -> str:
        return self.plan.model if self.plan else ""

    @property
    def origin(self) -> str:
        return self.plan.origin if self.plan else ""

    @property
    def dest(self) -> str:
        return self.plan.dest if self.plan else ""

    @property
    def route(self) -> list:
        return self.plan.route if self.plan else []

    @property
    def heading(self) -> float:
        return self.track

    @property
    def speed(self) -> int:
        return int(self.gs_kt)

    @property
    def altitude(self) -> int:
        return int(self.alt)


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
        self.source = None                         # None: simülasyon; aksi halde gokvatan.traffic.Source
        self.live: dict[str, LiveFlight] = {}

    # ------------------------------------------------------------ trafik kaynağı
    def set_source(self, src) -> None:
        """Trafik kaynağını değiştirir (None = simülasyon). Önceki kaynak durdurulur, canlı görüntü temizlenir."""
        old, self.source = self.source, None
        if old is not None:
            old.stop()
        self.live, self.history, self.alerts = {}, {}, {}
        self.advisories, self.fuel_status, self.zone_warn = [], {}, {}
        self._ra_pairs.clear()
        self._last_hist = 0.0
        if src is not None:
            if src._thread is None:
                src.start()
            self.source = src

    def stop(self) -> None:
        if self.source is not None:
            self.source.stop()

    @property
    def is_live(self) -> bool:
        return self.source is not None

    def traffic(self) -> list:
        """Haritada ve trafik listesinde gösterilen izler."""
        return list(self.live.values()) if self.source is not None else self.data.flights

    def get(self, ident: Optional[str]):
        if not ident:
            return None
        if self.source is not None:
            return self.live.get(ident)
        return self.data.get(ident)

    def state(self, ident: str):
        """İzin anlık durumu (irtifa, yer sürati, dikey hız, faz). Canlı izde izin kendisi."""
        if self.source is not None:
            return self.live.get(ident)
        return self.sim.state.get(ident)

    def ground_track(self, f) -> float:
        if getattr(f, "live", False):
            return f.track
        return self.sim.ground_track(f)

    def clock(self) -> float:
        return self.source.clock() if self.source is not None else time.time()

    def source_status(self) -> tuple[bool, str]:
        if self.source is None:
            return True, f"Trafik kaynağı: simülasyon ×{self.sim.time_scale:.0f}"
        st = self.source.status()
        return st.ok, f"Trafik kaynağı: {st.text}"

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
        """Simülasyonu dt saniye ilerletir (canlı kaynakta gözetim verisini okur); YENİ uyarıları döner."""
        if self.source is not None:
            return self._step_live()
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
                    self.zone_warn[f.ident] = _tti_text(*tti)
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

    # ------------------------------------------------------------ canlı gözetim verisi
    def _step_live(self) -> list[Alert]:
        src = self.source
        t = src.clock()
        snap = src.tracker.snapshot(t)
        plans: dict[str, Flight] = {}
        for f in self.data.flights:
            if f.status in ("COMPLETED", "CANCELLED"):
                continue
            for k in (adsb.callsign_key(f.callsign), adsb.callsign_key(f.ident)):
                if k:
                    plans.setdefault(k, f)
        counts = Counter(tr.callsign for tr in snap if tr.callsign)
        plan_idents = {f.ident for f in self.data.flights}
        live: dict[str, LiveFlight] = {}
        used: set[str] = set()
        for tr in sorted(snap, key=lambda x: x.icao):
            plan = plans.get(tr.callsign) if tr.callsign and counts[tr.callsign] == 1 else None
            if plan is not None and plan.ident not in used:
                ident = plan.ident
                used.add(ident)
            else:
                plan = None
                ident = tr.callsign if tr.callsign and counts[tr.callsign] == 1 else tr.icao
                if ident in plan_idents or ident in live:
                    ident = tr.icao
            live[ident] = LiveFlight(ident, tr, t, plan)
        self.live = live
        if t - self._last_hist >= 4.0 or t < self._last_hist:
            self._last_hist = t
            for ident in list(self.history):
                if ident not in live:
                    del self.history[ident]
            for lf in live.values():
                h = self.history.setdefault(lf.ident, [])
                if not lf.coasting and (not h or avgeo.haversine_nm(h[-1], (lf.lat, lf.lon)) > 0.5):
                    h.append((lf.lat, lf.lon))
                    del h[:-6]
        self._update_safety_live()
        return self._update_alerts(t)

    _MAX_ELEV_FT = max((a.elev_ft for a in avair.AIRPORTS), default=0)

    @classmethod
    def _terminal_inhibited(cls, lf: LiveFlight) -> bool:
        if lf.phase == "GROUND" or not lf.alt_known:
            return True
        if lf.alt > cls._MAX_ELEV_FT + TERMINAL_INHIBIT_FT:
            return False                       # hiçbir meydanın bastırma hacminde olamaz (çoğu iz; hızlı yol)
        near = avair.nearest((lf.lat, lf.lon), n=1)
        if near:
            ap, d = near[0]
            return d <= TERMINAL_INHIBIT_NM and lf.alt <= ap.elev_ft + TERMINAL_INHIBIT_FT
        return False

    def _update_safety_live(self) -> None:
        tracks = []
        self.fuel_status, self.zone_warn = {}, {}
        for lf in self.live.values():
            if lf.coasting or lf.phase == "GROUND" or not lf.alt_known:
                continue
            inz = zones_inside((lf.lat, lf.lon), lf.alt, ZONES)
            if inz:
                self.zone_warn[lf.ident] = f"{inz[0].name} sahası içinde"
            elif lf.gs_kt > 30:
                tti = time_to_infringement_min((lf.lat, lf.lon), lf.track, lf.gs_kt, lf.alt, ZONES, horizon_min=6)
                if tti:
                    self.zone_warn[lf.ident] = _tti_text(*tti)
            if not self._terminal_inhibited(lf):
                tracks.append(avconf.Track(lf.ident, lf.lat, lf.lon, lf.alt, lf.gs_kt, lf.track, lf.vs_fpm))
        self.advisories = avconf.scan(tracks, "PROXIMATE")

    def _update_alerts(self, now: float) -> list[Alert]:
        current: dict[str, Alert] = {}
        live = self.source is not None

        def add(key, level, ident, text):
            prev = self.alerts.get(key)
            current[key] = Alert(key, level, ident, text, prev.since if prev else now, live)

        if live:
            src = self.source
            if src.stale():
                add("FEED", "FEED", "GÖZETİM", f"{src.describe()}: {src.data_age():.0f} sn veri gelmedi"
                    + (f" ({src.error})" if src.error else "") + ". Haritadaki izler güncel değil.")
            for lf in self.live.values():
                if lf.emergency:
                    add(f"EM:{lf.icao}", "EMERG", lf.ident,
                        f"{adsb.EMERGENCY_TEXT[lf.emergency]}  SSR {lf.squawk or '—'}  ICAO {lf.icao}")

        for a in self.advisories:
            if a.level == "PROXIMATE":
                continue
            add(f"TR:{a.a}:{a.b}", a.level, f"{a.a}/{a.b}",
                f"{a.a}–{a.b}  menzil {a.range_nm:.1f} NM, CPA {a.t_cpa_s:.0f} sn, "
                f"dikey {abs(a.vsep_cpa_ft):.0f} ft"
                + (f"  [{a.action_a} / {a.action_b}]" if a.action_a and not live else ""))
        for ident, fs in self.fuel_status.items():
            if fs.level in ("MAYDAY_FUEL", "MINIMUM_FUEL"):
                add(f"FU:{ident}", fs.level, ident, fs.message)
            elif fs.level == "LOW":
                add(f"FU:{ident}", "LOW_FUEL", ident, fs.message)
        for ident, msg in self.zone_warn.items():
            add(f"AS:{ident}", "AIRSPACE", ident, msg)
        for ident, msg in notam.flight_warnings(self.traffic()).items():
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
        for lf in (self.live.values() if self.source is not None else ()):
            flights.append({
                "ident": lf.ident, "callsign": lf.callsign, "kind": lf.kind, "model": lf.model,
                "origin": lf.origin, "dest": lf.dest, "status": "ACTIVE", "source": "ADS-B",
                "icao24": lf.icao, "squawk": lf.squawk, "emergency": lf.emergency or None,
                "lat": round(lf.lat, 4), "lon": round(lf.lon, 4), "alt": round(lf.alt), "heading": round(lf.track),
                "gs": round(lf.gs_kt), "vs_fpm": round(lf.vs_fpm), "phase": lf.phase,
                "position_age_s": round(lf.pos_age, 1), "fuel_status": "?", "zone_warning": self.zone_warn.get(lf.ident),
            })
        for f in (self.data.flights if self.source is None else ()):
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
        return {"ts": time.time(), "traffic_source": "sim" if self.source is None else self.source.kind,
                "flights": flights,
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
