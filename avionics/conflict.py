"""Trafik çatışma tespiti — STCA (yer) ve TCAS-II (hava) mantığının sadeleştirilmiş modeli.

Gerçek dünya referansları:
  * ICAO Doc 4444: radar ortamında yatay ayrım 5 NM (terminalde 3 NM),
    dikey ayrım 1000 ft (RVSM, FL290–FL410 arası dahil).
  * TCAS II v7.1 duyarlılık seviyeleri (SL): irtifaya göre tau eşikleri.
    TA (Traffic Advisory) ≈ 20–48 sn, RA (Resolution Advisory) ≈ 15–35 sn
    kalan süre (tau) ile tetiklenir; ayrıca DMOD/ZTHR mesafe/irtifa eşikleri.

Bu modül her uçak çifti için:
  1) Yerel düzlemde göreli konum/hız vektörlerini kurar,
  2) En yakın yaklaşma noktasına kalan süreyi (t_CPA) ve CPA'daki
     yatay mesafeyi hesaplar,
  3) Dikey hızlarla CPA anındaki irtifa farkını tahmin eder,
  4) Durumu CLEAR / PROXIMATE / TA / RA / LOSS olarak sınıflar ve
  5) RA için koordineli manevra (biri TIRMAN, diğeri ALÇAL) önerir.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

from .geo import LatLon, to_local_xy_nm


@dataclass
class Track:
    ident: str
    lat: float
    lon: float
    alt_ft: float
    gs_kt: float
    track_deg: float
    vs_fpm: float = 0.0


@dataclass
class Advisory:
    a: str
    b: str
    level: str                  # CLEAR | PROXIMATE | TA | RA | LOSS
    t_cpa_s: float
    hmd_nm: float               # CPA'daki yatay mesafe (horizontal miss distance)
    vsep_cpa_ft: float          # CPA anındaki dikey ayrım
    range_nm: float             # şu anki mesafe
    vsep_now_ft: float
    action_a: str = ""
    action_b: str = ""

    @property
    def severity(self) -> int:
        return {"CLEAR": 0, "PROXIMATE": 1, "TA": 2, "RA": 3, "LOSS": 4}[self.level]

    def text(self) -> str:
        base = (f"{self.a} ↔ {self.b}: {self.level}  menzil {self.range_nm:.1f} NM, "
                f"CPA {max(0, self.t_cpa_s):.0f} sn sonra {self.hmd_nm:.1f} NM / {abs(self.vsep_cpa_ft):.0f} ft")
        if self.action_a:
            base += f"  →  {self.a}: {self.action_a}, {self.b}: {self.action_b}"
        return base


# TCAS II v7.1 duyarlılık seviyesi tablosu (irtifa üst sınırı ft, TA tau, RA tau, TA DMOD NM, RA DMOD NM, RA ZTHR ft)
_SL_TABLE = [
    (2_350,  25, 15, 0.33, 0.20, 600),
    (5_000,  30, 20, 0.48, 0.35, 600),
    (10_000, 40, 25, 0.75, 0.55, 600),
    (20_000, 45, 30, 1.00, 0.80, 600),
    (42_000, 48, 35, 1.30, 1.10, 700),
    (10**9,  48, 35, 1.30, 1.10, 800),
]


def _sensitivity(alt_ft: float) -> tuple[int, int, float, float, int]:
    for top, ta, ra, ta_d, ra_d, zthr in _SL_TABLE:
        if alt_ft < top:
            return ta, ra, ta_d, ra_d, zthr
    return _SL_TABLE[-1][1:]  # type: ignore[return-value]


def _velocity(t: Track) -> tuple[float, float]:
    a = math.radians(t.track_deg)
    return t.gs_kt * math.sin(a), t.gs_kt * math.cos(a)   # NM/saat (x doğu, y kuzey)


def assess_pair(a: Track, b: Track, sep_h_nm: float = 5.0, sep_v_ft: float = 1000.0,
                lookahead_s: float = 120.0) -> Advisory:
    origin = (a.lat, a.lon)
    ax, ay = 0.0, 0.0
    bx, by = to_local_xy_nm((b.lat, b.lon), origin)
    avx, avy = _velocity(a)
    bvx, bvy = _velocity(b)
    rx, ry = bx - ax, by - ay
    vx, vy = bvx - avx, bvy - avy
    v2 = vx * vx + vy * vy
    rng = math.hypot(rx, ry)
    t_cpa_h = 0.0 if v2 < 1e-9 else -(rx * vx + ry * vy) / v2
    t_cpa_h = max(0.0, t_cpa_h)
    t_cpa_s = t_cpa_h * 3600.0
    cx, cy = rx + vx * t_cpa_h, ry + vy * t_cpa_h
    hmd = math.hypot(cx, cy)

    dz_now = b.alt_ft - a.alt_ft
    dz_cpa = dz_now + (b.vs_fpm - a.vs_fpm) * (t_cpa_s / 60.0)

    # tau (menzil / yaklaşma hızı) — TCAS'ın asıl kullandığı ölçü
    closure_kt = -(rx * vx + ry * vy) / rng if rng > 1e-9 else 0.0
    tau_s = (rng / closure_kt) * 3600.0 if closure_kt > 1e-6 else float("inf")

    ta_tau, ra_tau, ta_dmod, ra_dmod, zthr = _sensitivity(min(a.alt_ft, b.alt_ft))

    level = "CLEAR"
    if rng < sep_h_nm and abs(dz_now) < sep_v_ft:
        level = "LOSS"                                   # ayrım kaybı (separation infringement)
    elif abs(dz_cpa) < max(zthr, 850) and (tau_s <= ra_tau or rng <= ra_dmod) and hmd < sep_h_nm:
        level = "RA"
    elif abs(dz_cpa) < 1200 and (tau_s <= ta_tau or rng <= ta_dmod) and hmd < sep_h_nm:
        level = "TA"
    elif t_cpa_s <= lookahead_s and hmd < sep_h_nm and abs(dz_cpa) < sep_v_ft:
        level = "PROXIMATE"                              # STCA ön uyarısı (2 dk ileri bakış)
    elif rng < 6.0 and abs(dz_now) < 1200:
        level = "PROXIMATE"

    adv = Advisory(a.ident, b.ident, level, t_cpa_s, hmd, dz_cpa, rng, dz_now)
    if level in ("RA", "LOSS"):
        # Koordineli manevra: yüksekteki tırmanır, alçaktaki alçalır (eşitse ident sırası)
        if dz_now > 0 or (dz_now == 0 and a.ident > b.ident):
            adv.action_a, adv.action_b = "DESCEND, DESCEND", "CLIMB, CLIMB"
        else:
            adv.action_a, adv.action_b = "CLIMB, CLIMB", "DESCEND, DESCEND"
    elif level == "TA":
        adv.action_a = adv.action_b = "TRAFFIC, TRAFFIC"
    return adv


def scan(tracks: Sequence[Track], min_level: str = "PROXIMATE", **kw) -> list[Advisory]:
    """Tüm çiftleri tarar, önem derecesine göre sıralı tavsiye listesi döner.

    Kaba ön eleme: 60 NM ötesi ve 5000 ft dikey farkın üstü atlanır (O(n²) maliyetini düşürür)."""
    order = ["CLEAR", "PROXIMATE", "TA", "RA", "LOSS"]
    threshold = order.index(min_level)
    out: list[Advisory] = []
    for i in range(len(tracks)):
        for j in range(i + 1, len(tracks)):
            a, b = tracks[i], tracks[j]
            if abs(a.alt_ft - b.alt_ft) > 5000:
                continue
            if abs(a.lat - b.lat) > 1.0 or abs(a.lon - b.lon) > 1.4:
                continue
            adv = assess_pair(a, b, **kw)
            if order.index(adv.level) >= threshold:
                out.append(adv)
    out.sort(key=lambda x: (-x.severity, x.t_cpa_s))
    return out


def worst_for(ident: str, advisories: Sequence[Advisory]) -> Optional[Advisory]:
    for adv in advisories:
        if ident in (adv.a, adv.b):
            return adv
    return None
