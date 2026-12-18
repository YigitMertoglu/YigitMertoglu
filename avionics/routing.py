"""Havacılık rotalayıcısı.

v3.3 sürümü rota önerisi için OSRM'nin *kara yolu (driving)* profilini
kullanıyordu; yani uçaklara otoyol güzergâhı öneriliyordu. Bu modül onun
yerine gerçek havacılık mantığıyla çalışır:

  1. Önce doğrudan büyük daire (DCT) rotası denenir.
  2. Kapalı sahalara (yarıçap + tampon, dikey limitlerle) giriyorsa
     enlem/boylam ızgarasında A* araması yapılır.
  3. Maliyet = mesafe × (1 + kuş koridoru cezası) + rüzgar etkisi.
  4. Görüş-hattı (line-of-sight) yumuşatmasıyla gereksiz kırılımlar atılır,
     sonuç az sayıda waypoint'e indirgenir.

Üç farklı profil üretilir:
  * "En kısa güvenli"   — saha tamponu 5 NM
  * "Kuş riski minimum" — kuş koridoru cezası yüksek
  * "Geniş tampon"      — saha tamponu 15 NM (askerî tatbikat / belirsiz NOTAM)
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Sequence

from .airspace import Zone, check_route
from .birdstrike import corridor_factor, route_risk
from .geo import LatLon, haversine_nm, route_length_nm, segment_distance_nm, wind_components, initial_bearing


@dataclass
class RouteOption:
    name: str
    route: list
    length_nm: float
    score: float
    notes: list = field(default_factory=list)
    est_time_min: float = 0.0
    headwind_kt: float = 0.0
    bird_level: str = ""

    def to_legacy(self, wind_kt: float, source: str) -> dict:
        """main.py'deki RouteSuggestDialog'un beklediği sözlük biçimi."""
        return {"route": self.route, "score": round(self.score, 1), "notes": [self.name] + self.notes,
                "length_nm": round(self.length_nm, 1), "wind_kt": round(wind_kt, 1), "source": source,
                "est_time_min": round(self.est_time_min), "bird_level": self.bird_level}


class AviationRouter:
    def __init__(self, zones: Sequence[Zone], bird_corridors: Sequence, grid_deg: float = 0.2):
        self.zones = list(zones)
        self.birds = list(bird_corridors)
        self.grid = grid_deg

    # ------------------------------------------------------------------
    def _blocked_segment(self, a: LatLon, b: LatLon, alt_ft: float, buffer_nm: float) -> bool:
        for z in self.zones:
            if not z.is_active() or not z.vertical_overlap(alt_ft):
                continue
            if segment_distance_nm(z.center, a, b) < z.radius_nm + buffer_nm:
                return True
        return False

    def _blocked_point(self, p: LatLon, alt_ft: float, buffer_nm: float) -> bool:
        for z in self.zones:
            if z.is_active() and z.vertical_overlap(alt_ft) and haversine_nm(p, z.center) < z.radius_nm + buffer_nm:
                return True
        return False

    def _astar(self, start: LatLon, end: LatLon, alt_ft: float, buffer_nm: float, bird_weight: float) -> Optional[list]:
        g = self.grid
        lat0 = min(start[0], end[0]) - 2.5
        lat1 = max(start[0], end[0]) + 2.5
        lon0 = min(start[1], end[1]) - 3.0
        lon1 = max(start[1], end[1]) + 3.0
        ni = int((lat1 - lat0) / g) + 1
        nj = int((lon1 - lon0) / g) + 1

        def node_pos(i: int, j: int) -> LatLon:
            return (lat0 + i * g, lon0 + j * g)

        def nearest_node(p: LatLon) -> tuple[int, int]:
            return (int(round((p[0] - lat0) / g)), int(round((p[1] - lon0) / g)))

        s, t = nearest_node(start), nearest_node(end)
        blocked_cache: dict = {}

        def blocked(n: tuple[int, int]) -> bool:
            if n in (s, t):
                return False
            if n not in blocked_cache:
                blocked_cache[n] = self._blocked_point(node_pos(*n), alt_ft, buffer_nm)
            return blocked_cache[n]

        bird_cache: dict = {}

        def bird_pen(n: tuple[int, int]) -> float:
            if bird_weight <= 0 or not self.birds:
                return 0.0
            if n not in bird_cache:
                f, _, _ = corridor_factor(node_pos(*n), self.birds)
                bird_cache[n] = bird_weight * max(0.0, f - 0.2)
            return bird_cache[n]

        moves = [(di, dj) for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj]
        moves += [(2, 1), (1, 2), (-1, 2), (-2, 1), (-2, -1), (-1, -2), (1, -2), (2, -1)]   # 16 yön: daha düzgün rota
        end_pos = node_pos(*t)
        openh = [(0.0, 0.0, s)]
        came: dict = {}
        gscore = {s: 0.0}
        closed = set()
        while openh:
            _, gc, cur = heapq.heappop(openh)
            if cur in closed:
                continue
            if cur == t:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                path.reverse()
                pts = [node_pos(*n) for n in path]
                pts[0], pts[-1] = start, end
                return pts
            closed.add(cur)
            cp = node_pos(*cur)
            for di, dj in moves:
                nb = (cur[0] + di, cur[1] + dj)
                if not (0 <= nb[0] < ni and 0 <= nb[1] < nj) or nb in closed or blocked(nb):
                    continue
                np_ = node_pos(*nb)
                step = haversine_nm(cp, np_) * (1.0 + bird_pen(nb))
                ng = gc + step
                if ng < gscore.get(nb, float("inf")):
                    gscore[nb] = ng
                    came[nb] = cur
                    heapq.heappush(openh, (ng + haversine_nm(np_, end_pos), ng, nb))
        return None

    def _smooth(self, pts: list, alt_ft: float, buffer_nm: float, bird_weight: float) -> list:
        """Görüş hattı yumuşatma: engel yoksa ara noktaları atla."""
        if len(pts) <= 2:
            return pts
        out = [pts[0]]
        i = 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1:
                ok = not self._blocked_segment(pts[i], pts[j], alt_ft, buffer_nm)
                if ok and bird_weight > 0:
                    # kuş-minimum profilde, koridoru kesen kısayollara izin verme
                    mid = ((pts[i][0] + pts[j][0]) / 2, (pts[i][1] + pts[j][1]) / 2)
                    f_mid, _, _ = corridor_factor(mid, self.birds)
                    ok = f_mid <= 0.35 or (corridor_factor(pts[i], self.birds)[0] > 0.35)
                if ok:
                    break
                j -= 1
            out.append(pts[j])
            i = j
        return out

    # ------------------------------------------------------------------
    def plan(self, start: LatLon, end: LatLon, alt_ft: float = 30_000, buffer_nm: float = 5.0,
             bird_weight: float = 0.0) -> list:
        if not self._blocked_segment(start, end, alt_ft, buffer_nm) and bird_weight <= 0:
            return [start, end]
        raw = self._astar(start, end, alt_ft, buffer_nm, bird_weight)
        if raw is None:
            return [start, end]
        return self._smooth(raw, alt_ft, buffer_nm, bird_weight)

    def suggest(self, start: LatLon, end: LatLon, alt_ft: float = 30_000, tas_kt: float = 450,
                wind_dir: float = 0.0, wind_kt: float = 0.0, when: Optional[datetime] = None) -> list[RouteOption]:
        profiles = [
            ("En kısa güvenli rota", 5.0, 0.0),
            ("Kuş riski minimum rota", 5.0, 2.5),
            ("Geniş tamponlu rota (15 NM)", 15.0, 0.0),
        ]
        results: list[RouteOption] = []
        seen: list = []
        for name, buf, bw in profiles:
            r = self.plan(start, end, alt_ft, buf, bw)
            key = tuple((round(a, 2), round(b, 2)) for a, b in r)
            if key in seen:
                continue
            seen.append(key)
            results.append(self.evaluate(name, r, alt_ft, tas_kt, wind_dir, wind_kt, when))
        results.sort(key=lambda o: -o.score)
        return results

    def evaluate(self, name: str, route: list, alt_ft: float, tas_kt: float, wind_dir: float,
                 wind_kt: float, when: Optional[datetime] = None) -> RouteOption:
        length = route_length_nm(route)
        notes: list[str] = []
        score = 100.0
        chk = check_route(route, self.zones, alt_ft, when)
        if chk.infringements:
            score -= 50
            notes += ["İhlal: " + x for x in chk.infringements]
        elif chk.near_misses:
            score -= 12
            notes += chk.near_misses
        else:
            notes.append(f"Kısıtlı sahalara en az {chk.min_margin_nm:.0f} NM marj")
        br = route_risk(route, alt_ft, self.birds, when)
        penalty = {"ÇOK YÜKSEK": 25, "YÜKSEK": 15, "ORTA": 6}.get(br.level, 0)
        score -= penalty
        notes.append(f"Kuş riski: {br.level}" + (f" ({br.corridor}, {br.corridor_nm:.0f} NM)" if br.corridor else ""))
        # Rüzgar: bacak ağırlıklı ortalama karşı rüzgar
        hw_sum = 0.0
        t_h = 0.0
        for a, b in zip(route, route[1:]):
            d = haversine_nm(a, b)
            hw, _ = wind_components(wind_dir, wind_kt, initial_bearing(a, b))
            hw_sum += hw * d
            t_h += d / max(60.0, tas_kt - hw)
        hw_avg = hw_sum / length if length else 0.0
        if hw_avg > 40:
            score -= 10
        notes.append(f"Ort. {'karşı' if hw_avg >= 0 else 'kuyruk'} rüzgar {abs(hw_avg):.0f} kt")
        direct = haversine_nm(route[0], route[-1])
        extra = length - direct
        if extra > 1:
            score -= min(15.0, extra / max(direct, 1) * 100 * 0.5)
            notes.append(f"Doğrudan rotaya göre +{extra:.0f} NM")
        else:
            notes.append("Doğrudan (DCT) rota")
        notes.append(f"Mesafe {length:.0f} NM · tahmini {t_h * 60:.0f} dk")
        return RouteOption(name, route, length, max(0.0, min(100.0, score)), notes, t_h * 60, hw_avg, br.level)
