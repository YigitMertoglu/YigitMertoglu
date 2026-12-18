"""Acil durum alternatif meydan (diversion) danışmanı.

Bir uçuşta motor arızası, medikal durum, yakıt sorunu veya kabin dumanı
gibi bir acil durum olduğunda pilota ve harekât merkezine en uygun
meydanları puanlayarak sunar. Kriterler:

  * Ulaşma süresi (mevcut yer hızıyla)
  * Pist uzunluğu ≥ uçak tipinin ihtiyacı
  * Yakıtın yetip yetmediği (final rezerv korunarak)
  * Meteoroloji kategorisi (METAR varsa) ve pist yan rüzgarı
  * Acil durumun türüne göre aciliyet ağırlığı (ör. duman/yangın → en yakın)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .airports import AIRPORTS, Airport
from .geo import LatLon, haversine_nm, initial_bearing
from .weather import Metar, runway_winds

# Acil durum türüne göre "zaman" ağırlığı: 1.0 = sadece en yakın; düşük = kalite önemli
URGENCY = {
    "Kabin dumanı / yangın": 1.0,
    "Motor arızası": 0.75,
    "Medikal acil durum": 0.65,
    "Yakıt (MAYDAY FUEL)": 0.9,
    "Hidrolik arıza": 0.45,
    "Basınçlandırma kaybı": 0.7,
    "Güvenlik tehdidi": 0.6,
}


@dataclass
class DiversionOption:
    airport: Airport
    distance_nm: float
    bearing: float
    eta_min: float
    score: float
    reachable: bool
    notes: list

    def line(self) -> str:
        flag = "UYGUN" if self.reachable else "MENZİL DIŞI"
        return (f"{flag} {self.airport.iata}/{self.airport.icao} {self.airport.name} — "
                f"{self.distance_nm:.0f} NM, {self.bearing:03.0f}°, ~{self.eta_min:.0f} dk, puan {self.score:.0f}")


def advise(pos: LatLon, gs_kt: float, required_rwy_m: int, emergency: str = "Motor arızası",
           fob_kg: Optional[float] = None, burn_kgh: Optional[float] = None, reserve_min: int = 30,
           metars: Optional[dict[str, Metar]] = None, max_xwind_kt: float = 33.0,
           allow_military: bool = True, candidates: Sequence[Airport] = AIRPORTS, top: int = 5) -> list[DiversionOption]:
    urgency = URGENCY.get(emergency, 0.7)
    gs = max(80.0, gs_kt)
    out: list[DiversionOption] = []
    for ap in candidates:
        if ap.military and not allow_military:
            continue
        d = haversine_nm(pos, ap.pos)
        if d > 600:
            continue
        eta = d / gs * 60 + 8                       # +8 dk yaklaşma/iniş
        notes: list[str] = []
        reachable = True
        score = 100.0
        # Zaman cezası (aciliyet ile ölçeklenir)
        score -= urgency * min(70.0, eta * 1.2)
        # Pist
        if ap.longest_rwy_m < required_rwy_m:
            reachable = False
            notes.append(f"Pist kısa ({ap.longest_rwy_m} m < {required_rwy_m} m)")
            score -= 60
        else:
            margin = ap.longest_rwy_m - required_rwy_m
            score += min(10.0, margin / 200)
            notes.append(f"En uzun pist {ap.longest_rwy_m} m")
        # Yakıt
        if fob_kg is not None and burn_kgh:
            need = burn_kgh * (eta / 60) + burn_kgh * 0.75 * reserve_min / 60
            if fob_kg < need:
                reachable = False
                score -= 80
                notes.append(f"Yakıt yetersiz (gerekli ~{need:,.0f} kg)")
            else:
                notes.append(f"İnişte ~{fob_kg - burn_kgh * eta / 60:,.0f} kg yakıt")
        # Hava
        m = (metars or {}).get(ap.icao)
        if m:
            cat = m.category
            score -= {"VFR": 0, "MVFR": 5, "IFR": 15, "LIFR": 35}[cat]
            rw = runway_winds(m, ap.runway_headings(), max_xwind_kt)
            if rw:
                best = rw[0]
                notes.append(f"{cat}, en iyi pist {best.runway} (yan {abs(best.crosswind):.0f} kt)")
                if not best.within_limit:
                    score -= 30
                    notes.append("Yan/kuyruk rüzgar limit dışı")
            for hz in m.has_hazard:
                score -= 10
                notes.append(hz)
        if ap.military:
            notes.append("Askerî meydan — koordinasyon gerekli")
            score -= 3
        out.append(DiversionOption(ap, round(d, 1), round(initial_bearing(pos, ap.pos)), round(eta, 1),
                                   round(score, 1), reachable, notes))
    out.sort(key=lambda o: (not o.reachable, -o.score))
    return out[:top]
