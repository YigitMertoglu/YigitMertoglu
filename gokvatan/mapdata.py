"""Çevrimdışı vektör harita: Natural Earth 1:10m ülke ve göl sınırları (kamu malı).

Veri, Türkiye ve çevresi için kırpılıp sadeleştirilmiş olarak gokvatan/data/basemap.json
dosyasında tutulur; uygulama internet olmadan da harita çizebilir.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "basemap.json"


class Polygon:
    __slots__ = ("name", "lats", "lons", "bbox")

    def __init__(self, name: str, flat: list):
        self.name = name
        self.lons = flat[0::2]
        self.lats = flat[1::2]
        self.bbox = (min(self.lons), min(self.lats), max(self.lons), max(self.lats))


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        raw = json.loads(DATA.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"land": [], "lakes": [], "source": ""}
    return {"land": [Polygon(p["n"], p["p"]) for p in raw.get("land", [])],
            "lakes": [Polygon(p["n"], p["p"]) for p in raw.get("lakes", [])],
            "source": raw.get("source", "")}
