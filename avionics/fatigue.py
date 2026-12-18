"""Ekip yorgunluğu — EASA ORO.FTL (Flight Time Limitations) hesapları.

ORO.FTL.205(b)(1): Aklimatize ekip için azami günlük uçuş görev süresi (FDP),
görev başlangıç saatine (referans saat) ve sektör (iniş) sayısına bağlıdır.
3. sektörden itibaren her sektör 30 dk düşürür, en az 9:00 olur.

ORO.FTL.210: Kümülatif görev limitleri
  * 7 günde 60 saat, 14 günde 110 saat, 28 günde 190 saat görev
  * 28 günde 100 saat, takvim yılında 900 saat, 12 ayda 1000 saat uçuş

ORO.FTL.235: Asgari dinlenme — ana üste önceki görev kadar veya ≥12 saat,
ana üs dışında önceki görev kadar veya ≥10 saat.

WOCL (Window of Circadian Low): 02:00–05:59 — en düşük uyanıklık penceresi.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Sequence

# (başlangıç dakikası dahil, bitiş dakikası hariç, 1-2 sektör için azami FDP dakikası)
_FDP_TABLE = [
    (6 * 60, 13 * 60 + 30, 13 * 60),
    (13 * 60 + 30, 14 * 60, 12 * 60 + 45),
    (14 * 60, 14 * 60 + 30, 12 * 60 + 30),
    (14 * 60 + 30, 15 * 60, 12 * 60 + 15),
    (15 * 60, 15 * 60 + 30, 12 * 60),
    (15 * 60 + 30, 16 * 60, 11 * 60 + 45),
    (16 * 60, 16 * 60 + 30, 11 * 60 + 30),
    (16 * 60 + 30, 17 * 60, 11 * 60 + 15),
    (5 * 60, 5 * 60 + 15, 12 * 60),
    (5 * 60 + 15, 5 * 60 + 30, 12 * 60 + 15),
    (5 * 60 + 30, 5 * 60 + 45, 12 * 60 + 30),
    (5 * 60 + 45, 6 * 60, 12 * 60 + 45),
]
_NIGHT_BASE = 11 * 60     # 17:00–04:59


def max_fdp_minutes(report_time: datetime, sectors: int) -> int:
    minute = report_time.hour * 60 + report_time.minute
    base = _NIGHT_BASE
    for lo, hi, val in _FDP_TABLE:
        if lo <= minute < hi:
            base = val
            break
    reduction = max(0, sectors - 2) * 30
    return max(9 * 60, base - reduction)


def wocl_overlap_minutes(start: datetime, end: datetime) -> int:
    """Görev süresinin 02:00–05:59 WOCL penceresiyle çakışan dakikası."""
    total = 0
    day = start.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    while day < end:
        w0 = day.replace(hour=2)
        w1 = day.replace(hour=6)
        lo, hi = max(start, w0), min(end, w1)
        if hi > lo:
            total += int((hi - lo).total_seconds() // 60)
        day += timedelta(days=1)
    return total


@dataclass
class Duty:
    start: datetime
    end: datetime
    flight_minutes: int = 0
    sectors: int = 1

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass
class FatigueReport:
    max_fdp_min: int
    planned_fdp_min: int
    fdp_ok: bool
    wocl_min: int
    duty_7d_h: float
    duty_14d_h: float
    duty_28d_h: float
    flight_28d_h: float
    min_rest_h: float
    rest_before_ok: bool
    risk: str
    findings: list = field(default_factory=list)


def assess(report_time: datetime, planned_minutes: int, sectors: int, history: Sequence[Duty] = (),
           at_home_base: bool = True) -> FatigueReport:
    findings: list[str] = []
    mx = max_fdp_minutes(report_time, sectors)
    ok = planned_minutes <= mx
    if not ok:
        findings.append(f"Planlanan FDP {planned_minutes // 60}:{planned_minutes % 60:02d} > azami {mx // 60}:{mx % 60:02d} (ORO.FTL.205)")
    end = report_time + timedelta(minutes=planned_minutes)
    wocl = wocl_overlap_minutes(report_time, end)
    if wocl:
        findings.append(f"Görev WOCL penceresine {wocl} dk giriyor — yorgunluk riski artar.")

    def duty_in(days: int) -> float:
        since = report_time - timedelta(days=days)
        mins = sum(max(0, int((min(d.end, report_time) - max(d.start, since)).total_seconds() // 60))
                   for d in history if d.end > since)
        return (mins + planned_minutes) / 60

    def flight_in(days: int) -> float:
        since = report_time - timedelta(days=days)
        return sum(d.flight_minutes for d in history if d.start >= since) / 60

    d7, d14, d28 = duty_in(7), duty_in(14), duty_in(28)
    f28 = flight_in(28)
    for val, lim, lbl in ((d7, 60, "7 günde 60"), (d14, 110, "14 günde 110"), (d28, 190, "28 günde 190")):
        if val > lim:
            ok = False
            findings.append(f"Kümülatif görev limiti aşıldı: {val:.1f} sa ({lbl} sa, ORO.FTL.210)")
    if f28 > 100:
        ok = False
        findings.append(f"28 günde uçuş süresi {f28:.1f} sa > 100 sa")

    rest_ok = True
    min_rest = 12.0 if at_home_base else 10.0
    if history:
        last = max(history, key=lambda d: d.end)
        need = max(min_rest, last.minutes / 60)
        min_rest = need
        got = (report_time - last.end).total_seconds() / 3600
        if got < need:
            rest_ok = False
            ok = False
            findings.append(f"Görev öncesi dinlenme {got:.1f} sa < asgari {need:.1f} sa (ORO.FTL.235)")

    usage = planned_minutes / mx
    if not ok:
        risk = "YASAK — planı değiştirin"
    elif usage > 0.9 or wocl > 120:
        risk = "YÜKSEK"
    elif usage > 0.75 or wocl > 0:
        risk = "ORTA"
    else:
        risk = "DÜŞÜK"
    if not findings:
        findings.append("Tüm FTL limitleri içinde.")
    return FatigueReport(mx, planned_minutes, ok, wocl, round(d7, 1), round(d14, 1), round(d28, 1),
                         round(f28, 1), min_rest, rest_ok, risk, findings)
