"""Veri modelleri ve kalıcı kayıt: hava aracı modelleri, uçuşlar, firma bilgisi, operasyon kaydı."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from cockpit_ai.paths import write_json_atomic

from .config import (AIRPORT_LOOKUP, BUILTIN_FLIGHT_IDS, BUILTIN_FLIGHTS, BUILTIN_MODELS, CITY_AIRPORTS,
                     NO_AIRPORT_CITIES, dirs)


@dataclass
class Model:
    name: str
    category: str
    manufacturer: str
    mtype: str
    fuel_kgh: int
    speed_kt: int
    alt_ft: int
    range_nm: int
    source: str = "tahmini"

    @classmethod
    def from_dict(cls, d: dict) -> "Model":
        return cls(d["name"], d["category"], d.get("manufacturer", ""), d.get("type", ""),
                   d.get("fuel_kgh", 0), d.get("cruise_speed_kt", 0), d.get("max_altitude_ft", 0),
                   d.get("range_nm", 0), d.get("fuel_source", "tahmini"))

    def to_dict(self) -> dict:
        return {"name": self.name, "category": self.category, "manufacturer": self.manufacturer,
                "type": self.mtype, "fuel_kgh": self.fuel_kgh, "cruise_speed_kt": self.speed_kt,
                "max_altitude_ft": self.alt_ft, "range_nm": self.range_nm, "fuel_source": self.source}


@dataclass
class Flight:
    ident: str
    kind: str
    model: str
    callsign: str
    lat: float
    lon: float
    heading: float
    speed: int
    altitude: int
    origin: str
    dest: str
    route: list
    start_time: float = field(default_factory=time.time)
    dist_nm: float = 0.0
    fuel_kg: float = 0.0
    status: str = "ACTIVE"
    incident: str = ""
    completed_at: float = 0.0
    last_report: str = ""
    schedule: Optional[object] = None      # tarifeden gelen uçuşta gokvatan.schedule.Entry (dosyaya yazılmaz)

    @classmethod
    def from_dict(cls, d: dict) -> "Flight":
        f = cls(d["ident"], d["kind"], d["model"], d["callsign"], d["initial_lat"], d["initial_lon"],
                d["initial_heading"], 0, d["initial_altitude"], d["origin"], d["dest"],
                [tuple(p) for p in d["route"]])
        f.status = d.get("status", "ACTIVE")
        f.incident = d.get("incident", "")
        f.completed_at = d.get("completed_at", 0.0)
        f.last_report = d.get("last_report", "")
        return f

    def to_dict(self) -> dict:
        return {"ident": self.ident, "kind": self.kind, "model": self.model, "callsign": self.callsign,
                "origin": self.origin, "dest": self.dest, "route": [list(p) for p in self.route],
                "initial_lat": self.lat, "initial_lon": self.lon, "initial_heading": self.heading,
                "initial_altitude": self.altitude, "status": self.status, "incident": self.incident,
                "completed_at": self.completed_at, "last_report": self.last_report}


def _norm_place(value: str) -> str:
    return value.strip().translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).upper()


def airport_validation_message(value: str) -> Optional[str]:
    """Kalkış/varış alanı için hata metni; geçerliyse None."""
    raw = value.strip()
    if not raw:
        return "Kalkış ve varış meydanı boş bırakılamaz."
    if raw.upper() in AIRPORT_LOOKUP:
        return None
    city = _norm_place(raw)
    if city in CITY_AIRPORTS:
        choices = ", ".join(f"{c} ({n})" for c, n in CITY_AIRPORTS[city])
        return f"{raw}: şehir adı yerine IATA kodu girin — {choices}"
    if city in NO_AIRPORT_CITIES:
        return f"{raw}: bu ilde tarifeli sefere açık meydan yok. En yakın meydanın IATA kodunu girin."
    return f"{raw}: meydan kaydı bulunamadı. IATA kodu girin."


def _register_paths() -> None:
    """Yerel modda operasyon kaydı uygulamanın log klasöründe tutulur (v4.1 ile aynı dosya)."""
    from cockpit_ai import store
    store.LOGS["oplog"] = lambda: dirs().logs / "operasyon_kayitlari.jsonl"


_register_paths()


class OperationLog:
    """Uçuş bazlı operasyon olayları. Merkezi sunucu modunda tüm istasyonlar aynı kaydı paylaşır;
    kayıtlar hash zinciriyle bağlanır."""

    def __init__(self, path: Optional[Path] = None):
        from cockpit_ai.store import LocalStore, get_store
        self.store = LocalStore(log_paths={"oplog": path}) if path else get_store()
        self.path = self.store.log_path("oplog") if isinstance(self.store, LocalStore) else None

    def write(self, flight_id: str, action: str, details: Optional[dict] = None) -> None:
        rec = {"timestamp": datetime.now().isoformat(timespec="seconds"), "flight_id": flight_id,
               "action": action, "details": json.loads(json.dumps(details or {}, default=str))}
        try:
            self.store.append("oplog", rec)
        except Exception:
            pass

    def tail(self, limit: int = 80) -> list[dict]:
        """Son `limit` kayıt; limit=0 tüm kayıtlar."""
        try:
            rows = [r for r in self.store.read("oplog") if "action" in r]
        except Exception:
            return []
        return rows[-limit:] if limit else rows


class DataMgr:
    """models.json / flights.json / company.json okuma-yazma.

    `plans`: bu istasyonda kayıtlı uçuş planları (flights.json). Uçuş tarifesi açıkken `set_scheduled` ile gelen
    uçuşlar yerleşik örnek uçuşların yerine geçer; elle girilen planlar kalır. Tarife uçuşları flights.json'a
    yazılmaz; istasyonda onlara yapılan işlemler (rötar, acil iniş, divert) `tarife_islemleri.json`'da tutulur."""

    DEFAULT_COMPANY = {"name": "", "slogan": "", "address": "", "phone": "", "email": "",
                       "tax_office": "", "tax_no": "", "website": ""}

    def __init__(self, config_dir: Optional[Path] = None):
        cdir = config_dir or dirs().config
        self.MF, self.FF, self.CF = cdir / "models.json", cdir / "flights.json", cdir / "company.json"
        self.models: dict[str, Model] = {}
        self.plans: list[Flight] = []
        self._scheduled: Optional[list[Flight]] = None
        self._merged: list[Flight] = []
        self.OF = cdir / "tarife_islemleri.json"
        self.overrides: dict = {}
        self.company: dict = dict(self.DEFAULT_COMPANY)
        self._load()

    def _load(self) -> None:
        if self.MF.exists():
            for d in json.loads(self.MF.read_text("utf-8")).get("models", []):
                m = Model.from_dict(d)
                self.models[m.name] = m
        else:
            for d in BUILTIN_MODELS:
                m = Model.from_dict(d)
                self.models[m.name] = m
            self._save_models()
        raw = (json.loads(self.FF.read_text("utf-8")).get("flights", []) if self.FF.exists()
               else BUILTIN_FLIGHTS)
        for d in raw:
            f = Flight.from_dict(d)
            m = self.models.get(f.model)
            if m:
                f.speed = m.speed_kt
            self.plans.append(f)
        if not self.FF.exists():
            self._save_flights()
        if self.CF.exists():
            try:
                self.company.update(json.loads(self.CF.read_text("utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self._save_company()

    def _save_models(self) -> None:
        self.MF.write_text(json.dumps({"models": [m.to_dict() for m in self.models.values()]},
                                      ensure_ascii=False, indent=2), "utf-8")

    def _save_flights(self) -> None:
        self.FF.write_text(json.dumps({"flights": [f.to_dict() for f in self.plans]},
                                      ensure_ascii=False, indent=2), "utf-8")

    def _save_company(self) -> None:
        self.CF.write_text(json.dumps(self.company, ensure_ascii=False, indent=2), "utf-8")

    def save(self) -> None:
        self._save_models()
        self._save_flights()

    # ------------------------------------------------------------ uçuşlar
    @property
    def flights(self) -> list[Flight]:
        return self.plans if self._scheduled is None else self._merged

    @flights.setter
    def flights(self, value: list) -> None:
        self.plans = [f for f in value if f.schedule is None]
        self._merge()

    def _merge(self) -> None:
        if self._scheduled is not None:
            self._merged = [f for f in self.plans if f.ident not in BUILTIN_FLIGHT_IDS] + self._scheduled

    def set_scheduled(self, flights: Optional[list]) -> None:
        """Tarifeden gelen uçuşlar; None: tarife kapalı (yerleşik örnek uçuşlar geri gelir)."""
        self._scheduled = flights
        self._merge()

    def load_overrides(self) -> None:
        try:
            d = json.loads(self.OF.read_text("utf-8"))
            self.overrides = {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}
        except (OSError, ValueError):
            self.overrides = {}

    def save_overrides(self) -> None:
        try:
            write_json_atomic(self.OF, self.overrides)
        except OSError:
            pass

    def add(self, f: Flight) -> None:
        self.plans.append(f)
        self._merge()
        self._save_flights()

    def remove(self, ident: str) -> None:
        self.plans = [x for x in self.plans if x.ident != ident]
        self._merge()
        self._save_flights()

    def update(self, f: Flight) -> None:
        if f.schedule is not None:
            self._keep_override(f)
            return
        for i, x in enumerate(self.plans):
            if x.ident == f.ident:
                self.plans[i] = f
                break
        self._merge()
        self._save_flights()

    def _keep_override(self, f: Flight) -> None:
        """Tarife uçuşunda istasyonda yapılan işlem, tarife yeniden okunduğunda kaybolmasın."""
        e = f.schedule
        ov = {"status": f.status, "incident": f.incident, "completed_at": f.completed_at,
              "last_report": f.last_report, "src_status": e.status, "src_dest": e.dest, "t": time.time()}
        if f.dest != e.dest:
            prev = self.overrides.get(f.ident) or {}
            ov.update(dest=f.dest, route=[list(p) for p in f.route],
                      divert_t=prev["divert_t"] if prev.get("dest") == f.dest and "divert_t" in prev
                      else time.time())
        self.overrides[f.ident] = ov
        self.save_overrides()

    def get(self, ident: str) -> Optional[Flight]:
        return next((f for f in self.flights if f.ident == ident), None)

    def get_model(self, name: str) -> Optional[Model]:
        return self.models.get(name)

    def update_company(self, data: dict) -> None:
        self.company.update(data)
        self._save_company()


ACTION_TEXT = {
    "GUNCELLEME": "Program güncellemesi", "TARIFE_KAYNAGI": "Tarife kaynağı", "TARIFE": "Uçuş tarifesi",
    "UYARI": "Uyarı", "TCAS_RA": "TCAS RA", "DIVERT": "Divert", "RAPOR": "Rapor", "YAZDIRMA": "Yazdırma",
    "PLAN_EKLENDI": "Plan eklendi", "PLAN_DEGISTI": "Plan değişti", "UCUS_KALDIRILDI": "Uçuş kaldırıldı",
    "KURUM_BILGISI": "Kurum bilgisi", "RAPOR_HATASI": "Rapor hatası", "ACIL_DURUM": "Acil durum",
}
EMERGENCY_LEVELS = {"RA", "LOSS", "MAYDAY_FUEL", "MINIMUM_FUEL"}


def is_emergency(rec: dict) -> bool:
    """Acil durum kayıtlarına girecek operasyon olayları."""
    act = rec.get("action", "")
    if act in ("ACIL_DURUM", "DIVERT", "TCAS_RA"):
        return True
    return act == "UYARI" and (rec.get("details") or {}).get("level") in EMERGENCY_LEVELS


def describe_record(rec: dict) -> tuple[str, str, str, str]:
    """Operasyon kaydını tablo satırına çevirir: (zaman, uçuş, işlem, açıklama)."""
    d = rec.get("details") or {}
    act = rec.get("action", "")
    if act == "UYARI":
        det = f"{d.get('level', '')}: {d.get('text', '')}"
    elif act == "TCAS_RA":
        det = f"Karşı trafik {d.get('intruder')}, manevra {d.get('own')} / {d.get('intruder_action')}, " \
              f"menzil {d.get('range_nm')} NM, CPA {d.get('t_cpa_s')} sn"
    elif act == "DIVERT":
        det = f"{d.get('from')} → {d.get('to')}  ({d.get('reason')}), operatör {d.get('operator', '')}"
    elif act == "RAPOR":
        det = f"{d.get('pdf', '')}  {d.get('operation', '')}".strip()
    elif act == "ACIL_DURUM":
        det = f"{d.get('type', '')} ({d.get('severity', '')}) — iniş {d.get('landing', '')}, operatör {d.get('operator', '')}"
    elif act == "YAZDIRMA":
        det = ("Gönderildi" if d.get("ok") else "Gönderilemedi") + f"  {d.get('pdf', '')}"
    elif act == "GUNCELLEME":
        det = f"Yeni sürüm {d.get('surum', '')} etkinleştirildi (çalışan {d.get('calisan', '')}); " \
              "program yeniden açıldığında başlar"
    else:
        det = ", ".join(f"{k}: {v}" for k, v in d.items() if not isinstance(v, (dict, list)))
    ts = rec.get("timestamp", "").replace("T", " ")
    return ts, rec.get("flight_id", ""), ACTION_TEXT.get(act, act.replace("_", " ").capitalize()), det
