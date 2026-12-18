"""Motor sağlığı trend izleme (Engine Condition Trend Monitoring - ECTM).

Gerçek dünyada motor üreticileri her uçuştan seyir anı verisi (EGT, N1/N2,
yakıt akışı, titreşim, yağ basıncı) toplar ve trendi izler. Bu modül:

  * EGT marjının çevrimlere göre doğrusal regresyonunu çıkarır ve marjın
    eşik değere (ör. 15 °C) düşeceği çevrimi tahmin eder → planlı bakım/yıkama.
  * Titreşimde kayan pencere z-skoru + asgari fiziksel sapma eşiği
    ile ani sapmaları (kuş yutma, kanat hasarı vb.) yakalar.
  * Yağ basıncı/ sıcaklığı limit dışı değerleri işaretler.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Optional, Sequence


@dataclass
class Sample:
    cycle: int
    egt_margin_c: float
    vib_ips: float
    oil_psi: float
    oil_temp_c: float = 90.0


@dataclass
class HealthReport:
    engine: str
    egt_slope_per_1000: float
    cycles_to_limit: Optional[int]
    vib_anomalies: list = field(default_factory=list)
    oil_findings: list = field(default_factory=list)
    status: str = "NORMAL"
    recommendation: str = ""


def linear_fit(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 2:
        return 0.0, ys[0] if ys else 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return slope, my - slope * mx


def window_anomalies(values: Sequence[float], window: int = 20, z: float = 4.0,
                     min_delta: float = 0.15, warmup: int = 10) -> list[int]:
    """Kayan pencere z-skoru: son `window` normal örneğin ortalama/std'sine göre
    hem istatistiksel (z) hem fiziksel (min_delta, ips) olarak anlamlı sapmalar.
    Anomali sayılan örnek tabana katılmaz (kirlenmeyi önler)."""
    base: list[float] = []
    out = []
    for i, v in enumerate(values):
        if len(base) >= warmup:
            ref = base[-window:]
            mean = sum(ref) / len(ref)
            sd = math.sqrt(sum((x - mean) ** 2 for x in ref) / (len(ref) - 1)) or 1e-6
            if abs(v - mean) > min_delta and abs(v - mean) / sd > z:
                out.append(i)
                continue
        base.append(v)
    return out


def analyse(engine: str, samples: Sequence[Sample], egt_limit_c: float = 15.0,
            vib_limit_ips: float = 1.2, oil_range: tuple[float, float] = (25.0, 95.0)) -> HealthReport:
    xs = [s.cycle for s in samples]
    slope, icpt = linear_fit(xs, [s.egt_margin_c for s in samples])
    ctl: Optional[int] = None
    if slope < 0 and samples:
        last = samples[-1].cycle
        target = (egt_limit_c - icpt) / slope
        ctl = max(0, int(target - last))
    rep = HealthReport(engine, round(slope * 1000, 2), ctl)
    vib = [s.vib_ips for s in samples]
    idxs = window_anomalies(vib)
    groups: list[list[int]] = []
    for idx in idxs:                       # ardışık anomalileri tek olay olarak grupla
        if groups and idx - groups[-1][-1] <= 2:
            groups[-1].append(idx)
        else:
            groups.append([idx])
    for g in groups:
        i0 = g[0]
        if len(g) >= 5:
            avg = sum(vib[i] for i in g) / len(g)
            rep.vib_anomalies.append(f"Çevrim {samples[i0].cycle}'den itibaren KALICI titreşim artışı "
                                     f"(ort. {avg:.2f} ips, {len(g)} nokta) — yabancı madde / kuş yutma veya fan hasarı şüphesi")
        else:
            rep.vib_anomalies.append(f"Çevrim {samples[i0].cycle}: titreşim {vib[i0]:.2f} ips (ani sapma)")
    for s in samples[-20:]:
        if s.vib_ips > vib_limit_ips:
            rep.vib_anomalies.append(f"Çevrim {s.cycle}: titreşim limit üstü {s.vib_ips:.2f} ips")
        if not (oil_range[0] <= s.oil_psi <= oil_range[1]):
            rep.oil_findings.append(f"Çevrim {s.cycle}: yağ basıncı {s.oil_psi:.0f} psi limit dışı")
    current = samples[-1].egt_margin_c if samples else 99
    if current <= egt_limit_c or (rep.vib_anomalies and any("limit üstü" in a for a in rep.vib_anomalies)) or rep.oil_findings:
        rep.status = "ACİL BAKIM"
        rep.recommendation = "Uçağı AOG değerlendirmesine alın: boroskop muayenesi ve motor üreticisi bildirimi."
    elif rep.vib_anomalies or (ctl is not None and ctl < 300):
        rep.status = "İZLEMEDE"
        rep.recommendation = ("Motor yıkama (compressor wash) planlayın, sonraki A-check'te boroskop; "
                              "titreşim sapması varsa fan balansı kontrolü.")
    else:
        rep.status = "NORMAL"
        rep.recommendation = "Rutin trend izlemeye devam."
    return rep


def synthetic(engine: str, cycles: int = 120, degrade_per_1000: float = -6.0, start_margin: float = 45.0,
              event_at: Optional[int] = None, seed: Optional[int] = None, cycle_step: int = 10) -> list[Sample]:
    """Demo/test için gerçekçi sentetik ECTM verisi üretir.

    `cycles` adet trend noktası üretilir; her nokta `cycle_step` uçuş çevriminde bir
    alınan ortalama değerdir (ör. 150 nokta × 10 = 1500 çevrimlik geçmiş)."""
    rnd = random.Random(seed if seed is not None else hash(engine) & 0xFFFF)
    out = []
    base_cycle = 8000 + rnd.randint(0, 4000)
    for i in range(cycles):
        c = base_cycle + i * cycle_step
        egt = start_margin + degrade_per_1000 * (i * cycle_step) / 1000 + rnd.gauss(0, 0.8)
        vib = 0.45 + rnd.gauss(0, 0.04)
        oil = 55 + rnd.gauss(0, 2.0)
        if event_at is not None and i >= event_at:
            vib += 0.5 if i == event_at else 0.25
            egt -= 4
        out.append(Sample(c, round(egt, 2), round(vib, 3), round(oil, 1)))
    return out
