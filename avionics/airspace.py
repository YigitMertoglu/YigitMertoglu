"""Kısıtlı hava sahası (NOTAM / tatbikat / tampon bölge) modeli.

Yenilikler (v3.3'e göre):
  * Saha artık 3 boyutlu: alt/üst limit (ft). FL100 üstünden geçen bir uçak
    SFC–FL080 arası kapalı sahayı ihlal etmez.
  * Zaman penceresi: NOTAM'lar yalnızca aktif oldukları saatlerde uygulanır.
  * Rota kontrolü köşe noktası değil BACAK (segment) bazlı yapılır.
  * Uçuş içi "ihlale kalan süre" (time-to-infringement) tahmini.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time as dtime
from typing import Optional, Sequence

from .geo import LatLon, destination, haversine_nm, segment_distance_nm


@dataclass
class Zone:
    name: str
    lat: float
    lon: float
    radius_nm: float
    floor_ft: int = 0              # SFC
    ceiling_ft: int = 99_999       # UNL
    kind: str = "NOTAM"            # NOTAM | MILITARY | DANGER | PROHIBITED
    active_from: Optional[dtime] = None   # günlük aktiflik penceresi (UTC/yerel saat)
    active_to: Optional[dtime] = None
    buffer_nm: float = 5.0         # ICAO tipik tampon

    @property
    def center(self) -> LatLon:
        return (self.lat, self.lon)

    def is_active(self, when: Optional[datetime] = None) -> bool:
        if self.active_from is None or self.active_to is None:
            return True
        t = (when or datetime.now()).time()
        if self.active_from <= self.active_to:
            return self.active_from <= t <= self.active_to
        return t >= self.active_from or t <= self.active_to  # gece yarısını aşan pencere

    def vertical_overlap(self, alt_ft: float) -> bool:
        return self.floor_ft <= alt_ft <= self.ceiling_ft

    def label(self) -> str:
        fl = "SFC" if self.floor_ft == 0 else f"FL{self.floor_ft // 100:03d}"
        cl = "UNL" if self.ceiling_ft >= 99_999 else f"FL{self.ceiling_ft // 100:03d}"
        return f"{self.name} / {self.radius_nm:.0f} NM / {fl}-{cl}"

    @classmethod
    def from_tuple(cls, t: tuple) -> "Zone":
        """Eski (isim, lat, lon, yarıçap) biçimiyle geriye dönük uyum."""
        return cls(t[0], float(t[1]), float(t[2]), float(t[3]))


@dataclass
class RouteCheck:
    clear: bool
    min_margin_nm: float
    infringements: list[str] = field(default_factory=list)
    near_misses: list[str] = field(default_factory=list)


def check_route(route: Sequence[LatLon], zones: Sequence[Zone], cruise_alt_ft: float = 30_000,
                when: Optional[datetime] = None) -> RouteCheck:
    """Rotanın her bacağını her aktif sahaya karşı kontrol eder.

    margin = (bacağın saha merkezine en kısa mesafesi) - yarıçap.
    margin < 0 → ihlal; 0 <= margin < buffer → tampon ihlali (yakın geçiş)."""
    best = float("inf")
    infr: list[str] = []
    near: list[str] = []
    for z in zones:
        if not z.is_active(when) or not z.vertical_overlap(cruise_alt_ft):
            continue
        zmin = float("inf")
        if len(route) == 1:
            zmin = haversine_nm(route[0], z.center)
        for a, b in zip(route, route[1:]):
            zmin = min(zmin, segment_distance_nm(z.center, a, b))
        margin = zmin - z.radius_nm
        best = min(best, margin)
        if margin < 0:
            infr.append(f"{z.name} sahasının {abs(margin):.1f} NM içinden geçiyor")
        elif margin < z.buffer_nm:
            near.append(f"{z.name} tamponuna {margin:.1f} NM (tampon {z.buffer_nm:.0f} NM)")
    return RouteCheck(clear=not infr, min_margin_nm=best if best != float("inf") else 9999.0,
                      infringements=infr, near_misses=near)


def time_to_infringement_min(pos: LatLon, track_deg: float, gs_kt: float, alt_ft: float,
                             zones: Sequence[Zone], horizon_min: float = 15.0,
                             step_min: float = 0.5) -> Optional[tuple[str, float]]:
    """Mevcut iz ve yer hızıyla devam ederse ilk saha ihlaline kalan dakika.

    Uçuş içi 'erken uyarı' sağlar: 15 dk içinde ihlal yoksa None döner."""
    if gs_kt <= 0:
        return None
    t = 0.0
    while t <= horizon_min:
        p = destination(pos, track_deg, gs_kt * t / 60.0)
        for z in zones:
            if z.is_active() and z.vertical_overlap(alt_ft) and haversine_nm(p, z.center) <= z.radius_nm:
                return z.name, t
        t += step_min
    return None


def inside(pos: LatLon, alt_ft: float, zones: Sequence[Zone]) -> list[Zone]:
    return [z for z in zones if z.is_active() and z.vertical_overlap(alt_ft)
            and haversine_nm(pos, z.center) <= z.radius_nm]
