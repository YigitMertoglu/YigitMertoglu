"""Türkiye meydan veritabanı (ICAO, IATA, konum, rakım, pistler).

Değerler kamuya açık kaynaklardan (AIP Türkiye özetleri, OurAirports)
derlenmiş YAKLAŞIK değerlerdir. Pist başları manyetik pist numarasından
türetilmiştir (ör. 34L → 340°). Operasyonel kullanımda güncel AIP esas alınmalıdır.

Pist listesi: (pist adı, manyetik başı, uzunluk_m) — her fiziksel pist iki yönüyle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .geo import LatLon, haversine_nm


@dataclass
class Airport:
    icao: str
    iata: str
    name: str
    city: str
    lat: float
    lon: float
    elev_ft: int
    runways: list = field(default_factory=list)   # [(ad, baş, uzunluk_m)]
    military: bool = False
    h24: bool = True

    @property
    def pos(self) -> LatLon:
        return (self.lat, self.lon)

    @property
    def longest_rwy_m(self) -> int:
        return max((r[2] for r in self.runways), default=0)

    def runway_headings(self) -> list[tuple[str, float]]:
        return [(r[0], float(r[1])) for r in self.runways]


def _rw(a: str, b: str, length: int) -> list[tuple[str, int, int]]:
    def hdg(n: str) -> int:
        return int("".join(ch for ch in n if ch.isdigit())) * 10
    return [(a, hdg(a), length), (b, hdg(b), length)]


AIRPORTS: list[Airport] = [
    Airport("LTFM", "IST", "İstanbul Havalimanı", "İstanbul", 41.2753, 28.7519, 325,
            _rw("16L", "34R", 4100) + _rw("16R", "34L", 3750) + _rw("17L", "35R", 4100) + _rw("17R", "35L", 3750) + _rw("18", "36", 3060)),
    Airport("LTFJ", "SAW", "Sabiha Gökçen", "İstanbul", 40.8986, 29.3092, 312,
            _rw("06", "24", 3000) + _rw("04", "22", 3500)),
    Airport("LTAC", "ESB", "Ankara Esenboğa", "Ankara", 40.1281, 32.9951, 3125,
            _rw("03L", "21R", 3750) + _rw("03R", "21L", 3750)),
    Airport("LTBJ", "ADB", "İzmir Adnan Menderes", "İzmir", 38.2924, 27.1570, 412,
            _rw("16L", "34R", 3240) + _rw("16R", "34L", 3240)),
    Airport("LTAI", "AYT", "Antalya", "Antalya", 36.8987, 30.8005, 177,
            _rw("18L", "36R", 3400) + _rw("18C", "36C", 3400) + _rw("18R", "36L", 2990)),
    Airport("LTFG", "GZP", "Gazipaşa-Alanya", "Antalya", 36.2992, 32.3006, 86, _rw("08", "26", 2350)),
    Airport("LTCG", "TZX", "Trabzon", "Trabzon", 40.9951, 39.7897, 104, _rw("11", "29", 2640)),
    Airport("LTCC", "DIY", "Diyarbakır", "Diyarbakır", 37.8939, 40.2010, 2251, _rw("16", "34", 3350)),
    Airport("LTCE", "ERZ", "Erzurum", "Erzurum", 39.9565, 41.1702, 5763, _rw("08", "26", 3850)),
    Airport("LTBS", "DLM", "Dalaman", "Muğla", 36.7131, 28.7925, 20, _rw("01", "19", 3000)),
    Airport("LTFE", "BJV", "Milas-Bodrum", "Muğla", 37.2506, 27.6643, 21, _rw("11L", "29R", 3000)),
    Airport("LTAF", "ADA", "Adana Şakirpaşa", "Adana", 36.9822, 35.2804, 65, _rw("05", "23", 2750)),
    Airport("LTAU", "ASR", "Kayseri Erkilet", "Kayseri", 38.7704, 35.4954, 3463, _rw("07", "25", 3048), military=True),
    Airport("LTAN", "KYA", "Konya", "Konya", 37.9790, 32.5619, 3392, _rw("01L", "19R", 3300), military=True),
    Airport("LTAJ", "GZT", "Gaziantep Oğuzeli", "Gaziantep", 36.9472, 37.4787, 2315, _rw("10", "28", 3000)),
    Airport("LTCI", "VAN", "Van Ferit Melen", "Van", 38.4682, 43.3323, 5480, _rw("03", "21", 2750)),
    Airport("LTFH", "SZF", "Samsun Çarşamba", "Samsun", 41.2545, 36.5671, 18, _rw("13", "31", 3000)),
    Airport("LTAT", "MLX", "Malatya Erhaç", "Malatya", 38.4353, 38.0910, 2828, _rw("03", "21", 3300), military=True),
    Airport("LTBU", "TEQ", "Tekirdağ Çorlu", "Tekirdağ", 41.1382, 27.9191, 574, _rw("05", "23", 3000)),
    Airport("LTBR", "YEI", "Bursa Yenişehir", "Bursa", 40.2552, 29.5626, 764, _rw("07", "25", 3000)),
    Airport("LTBQ", "KCO", "Kocaeli Cengiz Topel", "Kocaeli", 40.7350, 30.0833, 182, _rw("07", "25", 2860)),
    Airport("LTAZ", "NAV", "Nevşehir Kapadokya", "Nevşehir", 38.7719, 34.5345, 3100, _rw("02", "20", 3000)),
    Airport("LTCF", "KSY", "Kars Harakani", "Kars", 40.5622, 43.1150, 5889, _rw("07", "25", 3500)),
    Airport("LTAR", "VAS", "Sivas Nuri Demirağ", "Sivas", 39.8138, 36.9035, 5239, _rw("02", "20", 3800), military=True),
    Airport("LTCS", "GNY", "Şanlıurfa GAP", "Şanlıurfa", 37.4457, 38.8956, 2708, _rw("04", "22", 4000)),
    Airport("LTBF", "BZI", "Balıkesir Merkez", "Balıkesir", 39.6193, 27.9260, 340, _rw("17", "35", 3000), military=True),
    Airport("LTBH", "CKZ", "Çanakkale", "Çanakkale", 40.1377, 26.4268, 23, _rw("05", "23", 1850)),
    Airport("LTAY", "DNZ", "Denizli Çardak", "Denizli", 37.7856, 29.7013, 2795, _rw("05", "23", 3000), military=True),
    Airport("LTCA", "EZS", "Elazığ", "Elazığ", 38.6069, 39.2914, 2927, _rw("08", "26", 3000)),
    Airport("LTCO", "AJI", "Ağrı Ahmed-i Hani", "Ağrı", 39.6546, 43.0259, 5462, _rw("04", "22", 3800)),
    Airport("LTCB", "OGU", "Ordu-Giresun", "Ordu", 40.9668, 38.0800, 10, _rw("10", "28", 3000)),
    Airport("LTCP", "ADF", "Adıyaman", "Adıyaman", 37.7314, 38.4689, 2216, _rw("05", "23", 2500)),
    Airport("LTDA", "HTY", "Hatay", "Hatay", 36.3628, 36.2822, 269, _rw("06", "24", 3000)),
    Airport("LTBZ", "KZR", "Zafer", "Kütahya", 39.1131, 30.1286, 3327, _rw("02", "20", 3000)),
    Airport("LTAP", "MZH", "Amasya Merzifon", "Amasya", 40.8294, 35.5220, 1758, _rw("05", "23", 3000), military=True),
    Airport("LTFC", "ISE", "Isparta Süleyman Demirel", "Isparta", 37.8554, 30.3684, 2835, _rw("05", "23", 3000)),
]

BY_IATA = {a.iata: a for a in AIRPORTS}
BY_ICAO = {a.icao: a for a in AIRPORTS}


def find(code: str) -> Optional[Airport]:
    code = (code or "").strip().upper()
    return BY_IATA.get(code) or BY_ICAO.get(code)


def nearest(pos: LatLon, n: int = 5, min_rwy_m: int = 0, exclude_military: bool = False) -> list[tuple[Airport, float]]:
    rows = []
    for a in AIRPORTS:
        if a.longest_rwy_m < min_rwy_m:
            continue
        if exclude_military and a.military:
            continue
        rows.append((a, haversine_nm(pos, a.pos)))
    rows.sort(key=lambda r: r[1])
    return rows[:n]


# Uçak kategorisine göre gereken yaklaşık iniş pisti uzunluğu (m, ıslak pist + %15 pay)
REQUIRED_RWY_M = {
    "military": 2000, "cargo": 2500, "passenger": 2200, "civil": 800,
}


def required_runway_m(model_type: str, kind: str) -> int:
    t = (model_type or "").lower()
    if "geniş gövde" in t:
        return 2800
    if "dar gövde" in t:
        return 2200
    if "turboprop" in t:
        return 1400
    if "helikopter" in t:
        return 0
    if "hafif" in t or "temel eğitim" in t:
        return 800
    if "iha" in t:
        return 1200
    return REQUIRED_RWY_M.get(kind, 2000)
