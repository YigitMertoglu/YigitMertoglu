"""Büyük daire (great-circle) geometrisi.

Tüm açılar derece, mesafeler deniz mili (NM) cinsindendir.
Formüller: Ed Williams "Aviation Formulary" ve Chris Veness (movable-type).
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

EARTH_R_M = 6_371_008.8
NM_M = 1_852.0
EARTH_R_NM = EARTH_R_M / NM_M

LatLon = tuple[float, float]


def haversine_nm(a: LatLon, b: LatLon) -> float:
    """İki nokta arası büyük daire mesafesi (NM)."""
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_R_NM * math.asin(min(1.0, math.sqrt(h)))


def initial_bearing(a: LatLon, b: LatLon) -> float:
    """a'dan b'ye başlangıç kerterizi (gerçek, 0-360)."""
    la1, la2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination(p: LatLon, bearing_deg: float, dist_nm: float) -> LatLon:
    """p noktasından verilen kerteriz ve mesafede varılan nokta."""
    la1, lo1 = map(math.radians, p)
    brg = math.radians(bearing_deg)
    d = dist_nm / EARTH_R_NM
    la2 = math.asin(math.sin(la1) * math.cos(d) + math.cos(la1) * math.sin(d) * math.cos(brg))
    lo2 = lo1 + math.atan2(math.sin(brg) * math.sin(d) * math.cos(la1),
                           math.cos(d) - math.sin(la1) * math.sin(la2))
    return math.degrees(la2), (math.degrees(lo2) + 540.0) % 360.0 - 180.0


def intermediate(a: LatLon, b: LatLon, frac: float) -> LatLon:
    """a-b büyük dairesi üzerinde frac (0..1) oranındaki nokta."""
    if frac <= 0:
        return a
    if frac >= 1:
        return b
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    d = haversine_nm(a, b) / EARTH_R_NM
    if d < 1e-12:
        return a
    A = math.sin((1 - frac) * d) / math.sin(d)
    B = math.sin(frac * d) / math.sin(d)
    x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
    y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
    z = A * math.sin(la1) + B * math.sin(la2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def densify(route: Sequence[LatLon], step_nm: float = 20.0) -> list[LatLon]:
    """Rotayı büyük daire üzerinde step_nm aralıklarla sıklaştırır (çizim/simülasyon için)."""
    if len(route) < 2:
        return list(route)
    out: list[LatLon] = [tuple(route[0])]  # type: ignore[list-item]
    for a, b in zip(route, route[1:]):
        d = haversine_nm(a, b)
        n = max(1, int(math.ceil(d / step_nm)))
        for i in range(1, n + 1):
            out.append(intermediate(a, b, i / n))
    return out


def cross_track_nm(p: LatLon, a: LatLon, b: LatLon) -> float:
    """p noktasının a→b büyük dairesine işaretli dik mesafesi (sağ +, sol -)."""
    d13 = haversine_nm(a, p) / EARTH_R_NM
    t13 = math.radians(initial_bearing(a, p))
    t12 = math.radians(initial_bearing(a, b))
    return math.asin(max(-1.0, min(1.0, math.sin(d13) * math.sin(t13 - t12)))) * EARTH_R_NM


def along_track_nm(p: LatLon, a: LatLon, b: LatLon) -> float:
    """p'nin a→b üzerindeki izdüşümünün a'ya uzaklığı."""
    d13 = haversine_nm(a, p) / EARTH_R_NM
    xt = cross_track_nm(p, a, b) / EARTH_R_NM
    c = math.cos(xt)
    if abs(c) < 1e-12:
        return 0.0
    val = max(-1.0, min(1.0, math.cos(d13) / c))
    sign = 1.0 if math.cos(math.radians(initial_bearing(a, p)) - math.radians(initial_bearing(a, b))) >= 0 else -1.0
    return sign * math.acos(val) * EARTH_R_NM


def segment_distance_nm(p: LatLon, a: LatLon, b: LatLon) -> float:
    """p noktasının a-b büyük daire YAYINA (segmentine) en kısa mesafesi.

    Eski sürüm yalnızca rota köşe noktalarını kontrol ediyordu; iki köşe
    arasındaki bir bacak kapalı sahanın tam ortasından geçse bile tespit
    edilmiyordu. Bu fonksiyon o açığı kapatır."""
    seg = haversine_nm(a, b)
    if seg < 1e-9:
        return haversine_nm(p, a)
    at = along_track_nm(p, a, b)
    if at <= 0:
        return haversine_nm(p, a)
    if at >= seg:
        return haversine_nm(p, b)
    return abs(cross_track_nm(p, a, b))


def route_length_nm(route: Iterable[LatLon]) -> float:
    pts = list(route)
    return sum(haversine_nm(a, b) for a, b in zip(pts, pts[1:]))


def point_along_route(route: Sequence[LatLon], dist_nm: float) -> tuple[LatLon, float, int]:
    """Rota başından dist_nm ilerideki nokta, o andaki kerteriz ve bacak indeksi."""
    if len(route) == 1:
        return route[0], 0.0, 0
    remaining = max(0.0, dist_nm)
    for i, (a, b) in enumerate(zip(route, route[1:])):
        leg = haversine_nm(a, b)
        if remaining <= leg or i == len(route) - 2:
            frac = 0.0 if leg < 1e-9 else min(1.0, remaining / leg)
            p = intermediate(a, b, frac)
            # kerterizi bulunduğumuz noktadan bacak sonuna göre al (büyük daire üzerinde değişir)
            hdg = initial_bearing(p, b) if frac < 0.999 else initial_bearing(a, b)
            return p, hdg, i
        remaining -= leg
    return route[-1], initial_bearing(route[-2], route[-1]), len(route) - 2


def to_local_xy_nm(p: LatLon, origin: LatLon) -> tuple[float, float]:
    """Küçük alanlar için yerel düz (ENU) projeksiyon: x=doğu, y=kuzey (NM)."""
    x = (p[1] - origin[1]) * 60.0 * math.cos(math.radians(origin[0]))
    y = (p[0] - origin[0]) * 60.0
    return x, y


def wind_components(wind_dir: float, wind_kt: float, course: float) -> tuple[float, float]:
    """Rüzgarın verilen rotaya göre (karşı, yan) bileşenleri.

    Dönüş: (headwind, crosswind) — headwind + ise karşıdan, - ise kuyruk rüzgarı;
    crosswind + ise sağdan."""
    ang = math.radians(wind_dir - course)
    return wind_kt * math.cos(ang), wind_kt * math.sin(ang)


def wind_triangle(course: float, tas_kt: float, wind_dir: float, wind_kt: float) -> tuple[float, float]:
    """Rüzgar üçgeni: (yer hızı GS, rüzgar düzeltme açısı WCA).

    Heading = course + WCA ile uçulduğunda iz course üzerinde kalır."""
    if tas_kt <= 0:
        return 0.0, 0.0
    _, xw = wind_components(wind_dir, wind_kt, course)
    ratio = max(-1.0, min(1.0, xw / tas_kt))
    wca = math.degrees(math.asin(ratio))
    hw, _ = wind_components(wind_dir, wind_kt, course)
    gs = tas_kt * math.cos(math.radians(wca)) - hw
    return max(0.0, gs), wca


def tas_from_ias(ias_kt: float, altitude_ft: float) -> float:
    """Yaklaşık gerçek hava hızı: ISA'da her 1000 ft için ~%2 artış."""
    return ias_kt * (1 + 0.02 * altitude_ft / 1000.0)
