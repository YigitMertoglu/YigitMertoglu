"""Gerçekçi kinematik uçuş simülasyonu.

v3.3'te uçaklar rota üzerinde zamana bağlı sabit bir döngüyle "ışınlanıyor",
irtifa sinüs dalgasıyla rastgele oynuyor ve hız gerçek mesafeyle ilişkili
değildi. Bu modül:

  * Uçağı büyük daire bacakları boyunca TAS + rüzgar → yer hızıyla ilerletir.
  * Kalkış → tırmanış → seyir → alçalma (3:1 kuralı, Top of Descent) → iniş
    profilini uygular; dikey hız (VS) üretir (TCAS hesabı için gerekli).
  * Yakıtı faz çarpanlarıyla entegre eder (tırmanış ×1.35, alçalma ×0.35).
  * Zaman sıkıştırma (time compression) ile canlı demo hızını ayarlar.

Uçuş nesnesi "duck typing" ile kullanılır: lat, lon, heading, speed,
altitude, route, dist_nm, fuel_kg, status, ident alanları yeterlidir.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .fuel import climb_distance_nm, climb_rate_fpm
from .geo import (haversine_nm, initial_bearing, along_track_nm, segment_distance_nm,
                  point_along_route, route_length_nm, wind_triangle)

STOPPED = ("COMPLETED", "EMERGENCY_LANDED", "DELAYED", "CANCELLED")


@dataclass
class SimState:
    progress_nm: float
    total_nm: float
    cruise_alt: float
    alt: float
    vs_fpm: float = 0.0
    gs_kt: float = 0.0
    phase: str = "CRUISE"
    fob_kg: float = 0.0
    block_kg: float = 0.0
    burned_kg: float = 0.0
    arrived_at: Optional[float] = None
    elev_dep: float = 0.0
    elev_arr: float = 0.0
    ra_sense: int = 0            # +1 TIRMAN, -1 ALÇAL, 0 yok (TCAS RA tepkisi)
    ra_offset_ft: float = 0.0    # atanmış seviyeden sapma
    ra_delay_s: float = 0.0      # pilot tepki gecikmesi (sim saniyesi)

    @property
    def remaining_nm(self) -> float:
        return max(0.0, self.total_nm - self.progress_nm)


def project_on_route(route, pos) -> float:
    """Mevcut konumu rotaya izdüşürerek baştan itibaren kat edilen mesafeyi bulur."""
    best_d, best_prog, acc = float("inf"), 0.0, 0.0
    for a, b in zip(route, route[1:]):
        leg = haversine_nm(a, b)
        d = segment_distance_nm(pos, a, b)
        if d < best_d:
            at = min(max(0.0, along_track_nm(pos, a, b)), leg)
            best_d, best_prog = d, acc + at
        acc += leg
    return best_prog


class Simulator:
    def __init__(self, time_scale: float = 20.0, loop: bool = True, loop_pause_s: float = 8.0):
        self.time_scale = time_scale
        self.loop = loop
        self.loop_pause_s = loop_pause_s
        self.state: dict[str, SimState] = {}
        self.wind_dir = 0.0
        self.wind_kt = 0.0

    def set_wind(self, direction: float, speed_kt: float) -> None:
        self.wind_dir, self.wind_kt = direction, speed_kt

    def reset(self, ident: str) -> None:
        self.state.pop(ident, None)

    RA_RATE_FPM = 1500.0      # TCAS II RA: ilk tavsiye ±1500 fpm
    RETURN_RATE_FPM = 1000.0  # "Clear of conflict" sonrası atanmış seviyeye dönüş
    PILOT_DELAY_S = 5.0       # standart pilot tepki süresi (RTCA DO-185)

    def set_ra(self, ident: str, sense: int) -> None:
        st = self.state.get(ident)
        if st is None or st.ra_sense == sense:
            return
        if sense and not st.ra_sense:
            st.ra_delay_s = self.PILOT_DELAY_S
        st.ra_sense = sense

    def _init(self, f, model, block_kg: Optional[float]) -> SimState:
        route = [tuple(p) for p in f.route]
        total = route_length_nm(route)
        prog = project_on_route(route, (f.lat, f.lon)) if len(route) >= 2 else 0.0
        cruise = float(f.altitude or 25000)
        if model is not None and getattr(model, "alt_ft", 0):
            cruise = min(cruise, float(model.alt_ft))
        burn = float(getattr(model, "fuel_kgh", 0) or 0)
        tas = float(getattr(model, "speed_kt", 0) or f.speed or 250)
        if block_kg is None:
            # ICAO planına yakın kaba blok yakıt: trip + %5 + 30 dk rezerv + 100 NM alternatif
            block_kg = burn * (total / max(tas, 60) + 0.05 * total / max(tas, 60) + 0.5 + 100 / max(tas, 60))
        st = SimState(prog, total, cruise, cruise, block_kg=block_kg)
        st.burned_kg = burn * (prog / max(tas, 60))
        st.fob_kg = max(0.0, block_kg - st.burned_kg)
        st.alt = self._profile_alt(st, model)
        return st

    def _profile_alt(self, st: SimState, model) -> float:
        """Rota üzerindeki konuma göre hedef irtifa (tırmanış/seyir/alçalma)."""
        k = st.cruise_alt / 1000.0
        climb_nm = climb_distance_nm(st.cruise_alt, climb_rate_fpm(getattr(model, "mtype", "")))
        desc_nm = 3.0 * k
        if climb_nm + desc_nm > st.total_nm and climb_nm + desc_nm > 0:
            s = st.total_nm / (climb_nm + desc_nm)
            climb_nm, desc_nm = climb_nm * s, desc_nm * s
        if st.progress_nm < climb_nm:
            st.phase = "CLIMB"
            return st.cruise_alt * st.progress_nm / max(climb_nm, 1e-6)
        if st.progress_nm > st.total_nm - desc_nm:
            st.phase = "DESCENT"
            return st.cruise_alt * st.remaining_nm / max(desc_nm, 1e-6)
        st.phase = "CRUISE"
        return st.cruise_alt

    def step(self, f, model, dt_real_s: float, now: float, block_kg: Optional[float] = None) -> Optional[SimState]:
        if getattr(f, "status", "ACTIVE") in STOPPED or len(f.route) < 2:
            return self.state.get(f.ident)
        st = self.state.get(f.ident)
        if st is None:
            st = self._init(f, model, block_kg)
            self.state[f.ident] = st
        if st.arrived_at is not None:
            if self.loop and now - st.arrived_at >= self.loop_pause_s:
                route = [tuple(p) for p in f.route]
                f.lat, f.lon = route[0]
                f.dist_nm = 0.0
                f.fuel_kg = 0.0
                st.progress_nm = 0.0
                st.burned_kg = 0.0
                st.fob_kg = st.block_kg
                st.arrived_at = None
                st.phase = "TAKEOFF"
            return st
        dt_h = dt_real_s * self.time_scale / 3600.0
        tas = float(getattr(model, "speed_kt", 0) or f.speed or 250)
        route = [tuple(p) for p in f.route]
        _, track, _ = point_along_route(route, st.progress_nm)
        # Tırmanış/alçalmada TAS düşüktür
        phase_tas = tas * (0.72 if st.phase == "CLIMB" else 0.80 if st.phase == "DESCENT" else 1.0)
        gs, wca = wind_triangle(track, phase_tas, self.wind_dir, self.wind_kt)
        adv = gs * dt_h
        prev_alt = st.alt
        st.progress_nm = min(st.total_nm, st.progress_nm + adv)
        pos, track, _ = point_along_route(route, st.progress_nm)
        # TCAS RA tepkisi: pilot gecikmesinden sonra ±1500 fpm, çatışma bitince 1000 fpm ile geri dönüş
        dt_s = dt_h * 3600.0
        if st.ra_sense:
            eff = max(0.0, dt_s - st.ra_delay_s)
            st.ra_delay_s = max(0.0, st.ra_delay_s - dt_s)
            st.ra_offset_ft = max(-2500.0, min(2500.0, st.ra_offset_ft + st.ra_sense * self.RA_RATE_FPM * eff / 60.0))
        elif st.ra_offset_ft:
            step = self.RETURN_RATE_FPM * dt_s / 60.0
            st.ra_offset_ft = 0.0 if abs(st.ra_offset_ft) <= step else st.ra_offset_ft - step * (1 if st.ra_offset_ft > 0 else -1)
        st.alt = max(0.0, self._profile_alt(st, model) + st.ra_offset_ft)
        st.vs_fpm = (st.alt - prev_alt) / max(dt_h * 60, 1e-6)
        # Bildirilen yer hızı yeni faza göre (faz geçişinde eski değer kalmasın)
        new_tas = tas * (0.72 if st.phase == "CLIMB" else 0.80 if st.phase == "DESCENT" else 1.0)
        st.gs_kt = wind_triangle(track, new_tas, self.wind_dir, self.wind_kt)[0]
        burn = float(getattr(model, "fuel_kgh", 0) or 0)
        mult = {"CLIMB": 1.35, "DESCENT": 0.35}.get(st.phase, 1.0)
        st.burned_kg += burn * mult * dt_h
        st.fob_kg = max(0.0, st.block_kg - st.burned_kg)
        f.dist_nm += haversine_nm((f.lat, f.lon), pos)
        f.lat, f.lon = pos
        f.heading = (track + wca) % 360
        f.altitude = int(round(max(0.0, st.alt) / 100.0) * 100)
        f.speed = int(round(tas))
        f.fuel_kg = st.burned_kg
        if st.remaining_nm <= 0.05:
            st.phase = "LANDED"
            st.vs_fpm = 0.0
            st.arrived_at = now
        return st

    def ground_track(self, f) -> float:
        st = self.state.get(f.ident)
        if not st or len(f.route) < 2:
            return float(getattr(f, "heading", 0.0))
        _, trk, _ = point_along_route([tuple(p) for p in f.route], st.progress_nm)
        return trk

    def eta_minutes(self, ident: str) -> Optional[float]:
        st = self.state.get(ident)
        if not st or st.gs_kt <= 0:
            return None
        return st.remaining_nm / st.gs_kt * 60.0

    def bearing_to_dest(self, f) -> float:
        return initial_bearing((f.lat, f.lon), tuple(f.route[-1]))
