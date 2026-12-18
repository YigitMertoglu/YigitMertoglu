"""ICAO Annex 6 Bölüm I 4.3.6.3 / EASA CAT.OP.MPA.150 uyumlu yakıt planlaması.

Yakıt bileşenleri:
  taxi          : Apron–pist taksi yakıtı
  trip          : Kalkıştan varışa (tırmanış + seyir + alçalma, rüzgar dahil)
  contingency   : max(%5 trip, varış üzerinde 1500 ft'te 5 dk bekleme)
  alternate     : Varıştan alternatif meydana yakıt (pas geçme + seyir + yaklaşma)
  final_reserve : Türbin: 30 dk, pistonlu: 45 dk bekleme (1500 ft)
  extra         : Kaptanın takdiri / ek yakıt

Uçuş içi izleme (ICAO Doc 4444 / Annex 6 Amd. 36):
  "MINIMUM FUEL"         : Belirli meydana inişe bağlı kalındı, plandaki her
                           değişiklik final rezervin altında inişe yol açabilir.
  "MAYDAY MAYDAY MAYDAY FUEL" : En yakın uygun meydana inişte kalacak yakıt
                           final rezervin ALTINDA.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional

PISTON_TYPES = ("hafif uçak", "piston")


def climb_rate_fpm(mtype: str) -> float:
    """Tipik ortalama tırmanma oranı (ft/dk) — yakıt planı ve simülasyon AYNI değeri kullanır."""
    t = (mtype or "").lower()
    if "hafif" in t:
        return 650
    if "helikopter" in t:
        return 1000
    if "turboprop" in t or "temel eğitim" in t:
        return 1400
    if "iha" in t or "male" in t:
        return 1100
    if "jet eğitim" in t or "savaş" in t:
        return 4000
    return 2200


def climb_distance_nm(alt_ft: float, climb_fpm: float) -> float:
    """Tırmanış mesafesi: 2200 fpm'lik jet için ~2.2 NM / 1000 ft, oranla ölçeklenir."""
    return 2.2 * max(0.0, alt_ft) / 1000.0 * (2200.0 / max(600.0, climb_fpm))


@dataclass
class AircraftPerf:
    name: str
    cruise_kgh: float
    tas_kt: float
    ceiling_ft: int
    range_nm: float
    engine: str = "turbine"        # turbine | piston
    taxi_kg: Optional[float] = None
    max_fuel_kg: Optional[float] = None
    climb_fpm: float = 2200.0

    @property
    def taxi(self) -> float:
        # Varsayılan: ~10 dk yer rölantisi ≈ seyir tüketiminin %8'i / 10 dk
        return self.taxi_kg if self.taxi_kg is not None else round(self.cruise_kgh * 0.08 * 10 / 60 * 6, 0)

    @property
    def capacity(self) -> float:
        """Kullanılabilir yakıt kapasitesi; verilmemişse menzil+rezervden tahmin edilir."""
        if self.max_fuel_kg:
            return self.max_fuel_kg
        endurance_h = self.range_nm / max(1.0, self.tas_kt) + 0.75
        return round(self.cruise_kgh * endurance_h, 0)

    @property
    def reserve_min(self) -> int:
        return 45 if self.engine == "piston" else 30

    @classmethod
    def from_model(cls, m) -> "AircraftPerf":
        """main.py'deki Model dataclass'ından dönüştürür."""
        mtype = (getattr(m, "mtype", "") or "").lower()
        engine = "piston" if any(k in mtype for k in PISTON_TYPES) else "turbine"
        return cls(m.name, float(m.fuel_kgh), float(m.speed_kt), int(m.alt_ft), float(m.range_nm), engine,
                   climb_fpm=climb_rate_fpm(mtype))


@dataclass
class FuelPlan:
    distance_nm: float
    gs_kt: float
    trip_time_min: float
    taxi: float
    trip: float
    contingency: float
    alternate: float
    final_reserve: float
    extra: float
    total: float
    capacity: float
    feasible: bool
    landing_fuel: float
    endurance_min: float
    warnings: list

    def as_rows(self) -> list[tuple[str, str]]:
        return [
            ("Mesafe", f"{self.distance_nm:,.0f} NM"),
            ("Ort. yer hızı", f"{self.gs_kt:,.0f} kt"),
            ("Uçuş süresi", f"{int(self.trip_time_min // 60)} sa {int(self.trip_time_min % 60):02d} dk"),
            ("Taksi", f"{self.taxi:,.0f} kg"),
            ("Trip", f"{self.trip:,.0f} kg"),
            ("Contingency", f"{self.contingency:,.0f} kg"),
            ("Alternate", f"{self.alternate:,.0f} kg"),
            ("Final rezerv", f"{self.final_reserve:,.0f} kg"),
            ("Ekstra", f"{self.extra:,.0f} kg"),
            ("TOPLAM (Block)", f"{self.total:,.0f} kg"),
            ("Tank kapasitesi", f"{self.capacity:,.0f} kg"),
            ("İnişte kalan", f"{self.landing_fuel:,.0f} kg"),
            ("Dayanım", f"{int(self.endurance_min // 60)} sa {int(self.endurance_min % 60):02d} dk"),
        ]

    def to_dict(self) -> dict:
        return asdict(self)


def _trip(perf: AircraftPerf, dist_nm: float, cruise_alt_ft: float, headwind_kt: float) -> tuple[float, float, float]:
    """(trip yakıtı kg, süre dk, ortalama GS) — basit 3 fazlı profil.

    Tırmanış: ~2.2 NM / 1000 ft (2200 fpm jet; oranla ölçeklenir), TAS'ın %72'si, seyir ×1.35.
    Alçalma : 3:1 kuralı (3 NM / 1000 ft), TAS'ın %80'i, seyir tüketiminin 0.35 katı.
    Kısa uçuşlarda seyir irtifasına ulaşılamıyorsa profil orantılı küçültülür."""
    alt_k = max(0.0, cruise_alt_ft) / 1000.0
    climb_d = climb_distance_nm(cruise_alt_ft, perf.climb_fpm)
    desc_d = 3.0 * alt_k
    scale = 1.0
    if climb_d + desc_d > dist_nm and climb_d + desc_d > 0:
        scale = dist_nm / (climb_d + desc_d)
        climb_d *= scale
        desc_d *= scale
    cruise_d = max(0.0, dist_nm - climb_d - desc_d)
    tas = perf.tas_kt
    gs_climb = max(40.0, tas * 0.72 - headwind_kt)
    gs_cruise = max(40.0, tas - headwind_kt)
    gs_desc = max(40.0, tas * 0.80 - headwind_kt)
    t_climb = climb_d / gs_climb
    t_cruise = cruise_d / gs_cruise
    t_desc = desc_d / gs_desc
    fuel = perf.cruise_kgh * (t_climb * 1.35 + t_cruise + t_desc * 0.35)
    total_h = t_climb + t_cruise + t_desc
    gs_avg = dist_nm / total_h if total_h > 0 else gs_cruise
    return fuel, total_h * 60.0, gs_avg


def plan(perf: AircraftPerf, dist_nm: float, cruise_alt_ft: Optional[float] = None,
         headwind_kt: float = 0.0, alternate_nm: float = 100.0, extra_kg: float = 0.0) -> FuelPlan:
    alt = min(cruise_alt_ft or perf.ceiling_ft * 0.85, perf.ceiling_ft)
    trip, t_min, gs = _trip(perf, dist_nm, alt, headwind_kt)
    holding_kgh = perf.cruise_kgh * 0.75                       # bekleme ~ seyrin %75'i
    contingency = max(0.05 * trip, holding_kgh * 5 / 60)
    alt_fuel = 0.0
    if alternate_nm > 0:
        # Pas geçme + alternatife düşük irtifada seyir (genelde FL100-200)
        alt_trip, _, _ = _trip(perf, alternate_nm, min(alt, 20_000), headwind_kt)
        alt_fuel = alt_trip + perf.cruise_kgh * 0.25 * 0.5     # +pas geçme (~yarım dk tam güç)
    final_reserve = holding_kgh * perf.reserve_min / 60
    taxi = perf.taxi
    total = taxi + trip + contingency + alt_fuel + final_reserve + extra_kg
    cap = perf.capacity
    warnings: list[str] = []
    feasible = total <= cap
    if not feasible:
        warnings.append(f"Gerekli yakıt ({total:,.0f} kg) tahmini kapasiteyi ({cap:,.0f} kg) aşıyor → ara iniş/teknik durak planlayın.")
    if dist_nm > perf.range_nm:
        warnings.append(f"Mesafe ({dist_nm:,.0f} NM) yayımlanan menzili ({perf.range_nm:,.0f} NM) aşıyor.")
    if headwind_kt > 0.25 * perf.tas_kt:
        warnings.append(f"Güçlü karşı rüzgar ({headwind_kt:.0f} kt) — farklı seyir seviyesi değerlendirin.")
    block = min(total, cap)
    landing = block - taxi - trip
    endurance_min = (block - taxi) / perf.cruise_kgh * 60
    return FuelPlan(round(dist_nm, 1), round(gs, 0), round(t_min, 1), round(taxi), round(trip), round(contingency),
                    round(alt_fuel), round(final_reserve), round(extra_kg), round(total), round(cap), feasible,
                    round(landing), round(endurance_min, 1), warnings)


@dataclass
class FuelStatus:
    level: str                    # NORMAL | LOW | MINIMUM_FUEL | MAYDAY_FUEL
    fob_kg: float
    burn_to_dest_kg: float
    landing_fuel_kg: float
    final_reserve_kg: float
    message: str


def remaining_burn_kg(perf: AircraftPerf, remaining_nm: float, gs_kt: float, phase: Optional[str] = None,
                      alt_ft: float = 0.0, cruise_alt_ft: Optional[float] = None) -> float:
    """Varışa kadar yakılacak yakıt — plan ile AYNI faz modeli (tırmanış ×1.35, alçalma ×0.35)."""
    gs = max(60.0, gs_kt)
    if phase is None:
        return perf.cruise_kgh * remaining_nm / gs
    rem = max(0.0, remaining_nm)
    if phase == "DESCENT":
        return perf.cruise_kgh * 0.35 * rem / max(40.0, gs)
    cruise_alt = cruise_alt_ft or alt_ft
    desc = min(rem, 3.0 * cruise_alt / 1000.0)
    climb = 0.0
    if phase in ("CLIMB", "TAKEOFF") and cruise_alt > alt_ft:
        climb = min(rem - desc, climb_distance_nm(cruise_alt - alt_ft, perf.climb_fpm))
    cruise = max(0.0, rem - desc - climb)
    tas = perf.tas_kt
    gs_cruise = gs if phase == "CRUISE" else max(60.0, tas)
    return perf.cruise_kgh * (climb / max(40.0, tas * 0.72) * 1.35 + cruise / gs_cruise + desc / max(40.0, tas * 0.80) * 0.35)


def monitor(perf: AircraftPerf, fob_kg: float, remaining_nm: float, gs_kt: float,
            alternate_nm: float = 100.0, phase: Optional[str] = None, alt_ft: float = 0.0,
            cruise_alt_ft: Optional[float] = None) -> FuelStatus:
    """Uçuş içi yakıt durumunu ICAO frazeolojisine göre sınıflar.

    phase verilirse kalan yakım, planla aynı faz modeliyle hesaplanır; alternatif ve
    final rezerv de plan() ile birebir aynı formüldür → planlı bir uçuş NORMAL kalır,
    contingency tükenip alternatif yakıtına girilince LOW, final rezerve yaklaşınca
    MINIMUM FUEL, altına düşülecekse MAYDAY FUEL."""
    burn = remaining_burn_kg(perf, remaining_nm, gs_kt, phase, alt_ft, cruise_alt_ft)
    holding_kgh = perf.cruise_kgh * 0.75
    final_reserve = holding_kgh * perf.reserve_min / 60
    alt_trip, _, _ = _trip(perf, alternate_nm, min(cruise_alt_ft or perf.ceiling_ft * 0.85, 20_000), 0.0)
    alt_need = alt_trip + perf.cruise_kgh * 0.25 * 0.5
    landing = fob_kg - burn
    if landing < final_reserve:
        lvl, msg = "MAYDAY_FUEL", "MAYDAY MAYDAY MAYDAY FUEL — inişte final rezervin altında kalınacak, en yakın uygun meydana yönelin."
    elif landing < final_reserve + alt_need * 0.5:
        lvl, msg = "MINIMUM_FUEL", "MINIMUM FUEL — varış meydanına bağlı kalındı, gecikme kabul edilemez. ATC'ye bildirin."
    elif landing < final_reserve + alt_need * 0.98:
        lvl, msg = "LOW", "Alternatif yakıtına girildi — divert kararı için son nokta yaklaşıyor."
    else:
        lvl, msg = "NORMAL", "Yakıt planlanan sınırlar içinde."
    return FuelStatus(lvl, round(fob_kg), round(burn), round(landing), round(final_reserve), msg)
