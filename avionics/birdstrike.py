"""Kuş çarpması (bird strike) risk modeli.

Türkiye, Afrika–Avrasya göç yolunun (Boğaziçi, Belen Geçidi, Doğu Anadolu)
üzerindedir; leylek ve süzülen yırtıcılar ilkbahar (Mart–Mayıs) ve sonbahar
(Ağustos–Ekim) dönemlerinde yoğun geçiş yapar.

Ağırlıklar FAA/EASA kuş çarpması istatistiklerinden esinlenmiştir:
  * Çarpmaların büyük çoğunluğu 3000 ft AGL altında, yaklaşık yarıdan fazlası
    500 ft altında (kalkış/iniş) yaşanır.
  * Şafak ve alacakaranlıkta kuş aktivitesi artar.
Risk = irtifa × mevsim × günün saati × koridora yakınlık (0..1)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from .geo import LatLon, densify, haversine_nm, segment_distance_nm

MONTH_FACTOR = {1: 0.30, 2: 0.40, 3: 0.80, 4: 1.00, 5: 0.90, 6: 0.50,
                7: 0.55, 8: 0.90, 9: 1.00, 10: 0.85, 11: 0.50, 12: 0.30}


def altitude_factor(alt_agl_ft: float) -> float:
    if alt_agl_ft <= 500:
        return 1.0
    if alt_agl_ft <= 1500:
        return 0.55
    if alt_agl_ft <= 3000:
        return 0.30
    if alt_agl_ft <= 6000:
        return 0.14
    if alt_agl_ft <= 10000:
        return 0.07
    if alt_agl_ft <= 20000:
        return 0.02
    return 0.005


def time_factor(hour: int) -> float:
    if 5 <= hour <= 8 or 17 <= hour <= 20:
        return 1.0      # şafak / alacakaranlık
    if 9 <= hour <= 16:
        return 0.7
    return 0.55         # gece (ötücü kuşlar gece göç eder)


def corridor_factor(pos: LatLon, corridors: Sequence[tuple[str, Sequence[LatLon]]]) -> tuple[float, Optional[str], float]:
    best_d, best_name = float("inf"), None
    for name, pts in corridors:
        if len(pts) == 1:
            d = haversine_nm(pos, pts[0])
        else:
            d = min(segment_distance_nm(pos, a, b) for a, b in zip(pts, pts[1:]))
        if d < best_d:
            best_d, best_name = d, name
    if best_d <= 10:
        f = 1.0
    elif best_d >= 40:
        f = 0.2
    else:
        f = 1.0 - 0.8 * (best_d - 10) / 30
    return f, best_name, best_d


@dataclass
class BirdRisk:
    score: float           # 0..1
    level: str             # DÜŞÜK | ORTA | YÜKSEK | ÇOK YÜKSEK
    corridor: Optional[str]
    corridor_nm: float
    advice: str


def _level(score: float) -> tuple[str, str]:
    if score >= 0.45:
        return "ÇOK YÜKSEK", "Kalkış/iniş saatini kaydırın, ATC ve meydan yaban hayatı birimini bilgilendirin; iniş ışıkları açık."
    if score >= 0.22:
        return "YÜKSEK", "Alçak irtifada hızı 250 kt altında tutun, iniş ışıklarını açın, koridordan sapma değerlendirin."
    if score >= 0.08:
        return "ORTA", "Tırmanış/alçalma bölümünde gözcülük; kuş raporlarını (BIRDTAM) kontrol edin."
    return "DÜŞÜK", "Standart prosedür."


def point_risk(pos: LatLon, alt_agl_ft: float, corridors, when: Optional[datetime] = None) -> BirdRisk:
    when = when or datetime.now()
    cf, name, d = corridor_factor(pos, corridors)
    score = altitude_factor(alt_agl_ft) * MONTH_FACTOR[when.month] * time_factor(when.hour) * cf
    lvl, adv = _level(score)
    return BirdRisk(round(score, 3), lvl, name, round(d, 1), adv)


def route_risk(route: Sequence[LatLon], cruise_alt_ft: float, corridors, when: Optional[datetime] = None) -> BirdRisk:
    """Rota boyunca irtifa profilini (tırmanış/alçalma) dikkate alarak en kötü noktayı döner."""
    pts = densify(route, 10.0)
    total = max(1, len(pts) - 1)
    worst: Optional[BirdRisk] = None
    for i, p in enumerate(pts):
        frac = i / total
        # İlk/son %12'lik kısım tırmanış/alçalma — irtifa doğrusal değişir
        if frac < 0.12:
            alt = cruise_alt_ft * frac / 0.12
        elif frac > 0.88:
            alt = cruise_alt_ft * (1 - frac) / 0.12
        else:
            alt = cruise_alt_ft
        r = point_risk(p, alt, corridors, when)
        if worst is None or r.score > worst.score:
            worst = r
    return worst or point_risk(route[0], cruise_alt_ft, corridors, when)


def season_level(when: Optional[datetime] = None) -> str:
    f = MONTH_FACTOR[(when or datetime.now()).month]
    return "Yüksek (göç dönemi)" if f >= 0.85 else ("Orta" if f >= 0.5 else "Düşük")
