"""Uçuş tarifesi: dosyadan ya da servisten otomatik alınır (yerleşik örnek uçuşların yerine geçer).

Kaynaklar:
  * off  — kapalı (varsayılan): yerleşik örnek uçuşlar ve elle girilen planlar.
  * file — havalimanı işletme veri tabanından (AODB) ya da tarife programından dışa aktarılan CSV / JSON dosyası.
           Dosya değiştikçe yeniden okunur; ağ paylaşımı olabilir.
  * http — CSV ya da JSON veren HTTP(S) servisi; belirlenen aralıkla sorulur.

Sütun adları Türkçe ya da İngilizce olabilir (`ALIASES`); tanınmayan adlar ayardaki `mapping` ile eşlenir. Bozuk
satırlar atlanır ve satır numarasıyla bildirilir. Kaynak kesilirse son bilinen tarife korunur, "güncel değil"
uyarısı verilir; boş ya da çoğu bozuk bir yanıt eldeki tarifeyi silmez.

Ayar istasyona aittir (`config/tarife.json`); bilgisayar geneli `tarife.json` varsa o geçerlidir. Bu modül arayüz
içermez.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

from avionics import airports as avair
from avionics import geo as avgeo
from cockpit_ai import paths

from . import __version__

SOURCES = {"off": "Kapalı (yerleşik örnek uçuşlar)", "file": "Dosya (CSV veya JSON)", "http": "Servis (HTTP / HTTPS)"}
ZONES_TZ = {"TR": ("Türkiye saati (UTC+3)", timezone(timedelta(hours=3))), "UTC": ("UTC", timezone.utc)}
DEFAULTS = {"source": "off", "home": "", "file": "", "url": "", "interval": 60, "tz": "TR", "header": "",
            "token": "", "max_age_min": 1440, "mapping": {}}
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 20_000
MAX_ERRORS = 200
FILE_POLL_S = 5.0
HTTP_TIMEOUT_S = 15
DELAY_MIN = 15                 # bu süre ve üstü rötar sayılır (sektördeki yaygın "15 dakika" ölçütü)
LOST_AFTER_S = 6 * 3600        # iniş bilgisi gelmeyen uçuş, beklenen varıştan bu kadar sonra kapanmış sayılır
USER_AGENT = f"GOKVATAN/{__version__}"

STATUS_LABEL = {"SCHEDULED": "Planlandı", "DELAYED": "Rötarlı", "BOARDING": "Biniş", "GATE_CLOSED": "Kapı kapandı",
                "DEPARTED": "Kalktı", "ARRIVED": "İndi", "CANCELLED": "İptal", "DIVERTED": "Divert"}


class ScheduleError(ValueError):
    pass


class ConfigManaged(PermissionError):
    pass


# ------------------------------------------------------------------ meydanlar
@dataclass(frozen=True)
class Place:
    iata: str
    icao: str
    city: str
    name: str
    lat: float
    lon: float

    @property
    def pos(self) -> tuple:
        return self.lat, self.lon


@lru_cache(maxsize=1)
def _world() -> dict:
    out: dict[str, Place] = {}
    try:
        with open(Path(__file__).parent / "data" / "meydanlar.csv", encoding="utf-8", newline="") as fh:
            for r in csv.reader(line for line in fh if not line.startswith("#")):
                p = Place(r[0], r[1], r[2], r[3], float(r[4]), float(r[5]))
                out[p.iata] = p
                out.setdefault(p.icao, p)
    except OSError:
        pass
    for a in avair.AIRPORTS:                          # Türkiye meydanları: Türkçe ad ve ayrıntılı kayıt
        p = Place(a.iata, a.icao, a.city, a.name, a.lat, a.lon)
        out[a.iata] = out[a.icao] = p
    return out


def place(code: str) -> Optional[Place]:
    return _world().get((code or "").strip().upper())


def place_label(code: str) -> str:
    p = place(code)
    if p is None:
        return code or "—"
    name = p.name if avair.find(p.icao) else (p.city or p.name)
    return f"{name} ({p.iata})"


# ------------------------------------------------------------------ ayar
def _int(v, default: int, lo: int, hi: int) -> int:
    try:
        return min(max(int(v), lo), hi)
    except (TypeError, ValueError):
        return default


def _clean(cfg) -> dict:
    out = dict(DEFAULTS, mapping={})
    if not isinstance(cfg, dict):
        return out
    out["source"] = cfg.get("source") if cfg.get("source") in SOURCES else "off"
    out["home"] = str(cfg.get("home") or "").strip().upper()[:4]
    out["file"] = str(cfg.get("file") or "").strip()[:1000]
    out["url"] = str(cfg.get("url") or "").strip()[:2000]
    out["interval"] = _int(cfg.get("interval"), 60, 15, 3600)
    out["tz"] = cfg.get("tz") if cfg.get("tz") in ZONES_TZ else "TR"
    out["header"] = str(cfg.get("header") or "").strip()[:100]
    out["token"] = str(cfg.get("token") or "").strip()[:4000]
    out["max_age_min"] = _int(cfg.get("max_age_min"), 1440, 0, 60 * 24 * 14)
    m = cfg.get("mapping")
    if isinstance(m, dict):
        out["mapping"] = {k: str(v)[:200] for k, v in m.items() if k in FIELDS and v}
    return out


def load_config() -> dict:
    machine = paths.machine_schedule_file()
    if machine.is_file():
        try:
            return dict(_clean(json.loads(machine.read_text("utf-8-sig"))), managed=True, managed_file=str(machine))
        except (OSError, ValueError):
            return dict(DEFAULTS, mapping={}, managed=True, managed_file=str(machine), invalid=True)
    try:
        return _clean(json.loads(paths.schedule_file().read_text("utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS, mapping={})


def save_config(cfg: dict) -> dict:
    if paths.machine_schedule_file().is_file():
        raise ConfigManaged(f"Tarife kaynağı bu bilgisayarda bilgi işlem birimi tarafından belirlenmiş "
                            f"({paths.machine_schedule_file()}); uygulamadan değiştirilemez.")
    clean = _clean(cfg)
    paths.write_json_atomic(paths.schedule_file(), clean)
    return clean


def _is_loopback(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")


def validate(cfg: dict) -> Optional[str]:
    """Kaydetmeden önce denetim; hata metni veya None."""
    src = cfg.get("source")
    if src in (None, "off"):
        return None
    if place(cfg.get("home", "")) is None:
        return "Meydan kodu tanınmadı. Tarifenin ait olduğu meydanın IATA ya da ICAO kodunu girin (ör. ESB)."
    if src == "file" and not cfg.get("file"):
        return "Tarife dosyası seçilmedi."
    if src == "http":
        try:
            u = urllib.parse.urlsplit(cfg.get("url", ""))
            host, _ = u.hostname, u.port
        except ValueError:
            return "Servis adresi geçersiz."
        if u.scheme not in ("http", "https") or not host:
            return "Servis adresi http:// veya https:// ile başlamalı."
        if u.username or u.password:
            return "Kullanıcı adı ve parola adrese yazılmaz; anahtar alanını kullanın."
        if cfg.get("token"):
            if u.scheme != "https" and not _is_loopback(host):
                return "Anahtar yalnızca https:// adresine gönderilir (şifresiz bağlantıda ağdan okunabilir)."
            if re.search(r"[\r\n]", cfg["token"]) or not cfg["token"].isascii():
                return "Anahtar geçersiz karakter içeriyor."
        if cfg.get("header") and not re.fullmatch(r"[A-Za-z0-9-]+", cfg["header"]):
            return "Başlık adı yalnızca harf, rakam ve tire içerebilir (ör. X-API-Key)."
    return None


def target_text(cfg: dict) -> str:
    """Kayıtlarda ve durum satırında gösterilen hedef: adresin sorgu bölümü (anahtar içerebilir) yazılmaz."""
    if cfg.get("source") == "file":
        return cfg.get("file", "")
    if cfg.get("source") == "http":
        try:
            u = urllib.parse.urlsplit(cfg.get("url", ""))
            port = f":{u.port}" if u.port else ""
            return f"{u.scheme}://{u.hostname or ''}{port}{u.path}"
        except ValueError:
            return "geçersiz adres"
    return ""


# ------------------------------------------------------------------ kayıt
@dataclass
class Entry:
    flight: str
    origin: str
    dest: str
    std: float                       # planlanan kalkış / varış (UTC, epoch sn)
    sta: float
    etd: Optional[float] = None
    eta: Optional[float] = None
    atd: Optional[float] = None
    ata: Optional[float] = None
    std_calc: bool = False           # kaynakta yok: mesafeden hesaplandı
    sta_calc: bool = False
    day: int = 0                     # işletme günü (kaynağın saat diliminde)
    callsign: str = ""
    airline: str = ""
    kind: str = "passenger"
    acft: str = ""
    reg: str = ""
    terminal: str = ""
    gate: str = ""
    stand: str = ""
    belt: str = ""
    status: str = ""                 # STATUS_LABEL anahtarı; kaynakta yoksa ya da tanınmıyorsa ""
    status_raw: str = ""
    remark: str = ""
    key: str = ""

    @property
    def dep(self) -> float:
        """Kalkış için en güncel bilgi; kalkışı kaynakta olmayan gelişte beklenen varıştan geriye hesaplanır."""
        if self.atd or self.etd:
            return self.atd or self.etd
        if self.std_calc:
            return (self.ata or self.eta or self.sta) - (self.sta - self.std)
        return self.std

    @property
    def arr(self) -> float:
        """Varış için en güncel bilgi; yalnızca kalkış rötarı biliniyorsa varışa da yansıtılır."""
        if self.ata or self.eta:
            return self.ata or self.eta
        return self.sta + max(0.0, self.dep - self.std)

    @property
    def dep_delay(self) -> int:
        return round((self.dep - self.std) / 60) if not self.std_calc else 0

    @property
    def arr_delay(self) -> int:
        return round((self.arr - self.sta) / 60) if not self.sta_calc else self.dep_delay

    def is_departure(self, home: str) -> bool:
        return self.origin == home

    def delay(self, home: str) -> int:
        return self.dep_delay if self.is_departure(home) else self.arr_delay

    def time_at(self, home: str) -> tuple[float, float]:
        """(planlanan, güncel) saat: gidişte kalkış, gelişte varış."""
        return (self.std, self.dep) if self.is_departure(home) else (self.sta, self.arr)


def phase(e: Entry, now: float, home: str, reports: bool) -> str:
    """SCHEDULED / AIRBORNE / ARRIVED / CANCELLED. `reports`: kaynak gerçekleşen kalkışları bildiriyor; bu durumda
    meydandan kalkacak uçuş, saati geçse de bildirim gelene kadar havada sayılmaz."""
    if e.status == "CANCELLED":
        return "CANCELLED"
    if e.ata or e.status == "ARRIVED":
        return "ARRIVED"
    if now >= e.arr + LOST_AFTER_S:
        return "ARRIVED"
    if e.atd or e.status in ("DEPARTED", "DIVERTED"):
        gone = True
    elif e.status in ("BOARDING", "GATE_CLOSED"):
        gone = False
    else:
        gone = now >= e.dep and not (reports and e.is_departure(home))
    if not gone:
        return "SCHEDULED"
    if e.origin == home and now >= e.arr:             # gidişin inişini meydanın tarifesi bildirmez
        return "ARRIVED"
    return "AIRBORNE"


def status_text(e: Entry, now: float, home: str, reports: bool) -> str:
    ph = phase(e, now, home, reports)
    if e.status == "DIVERTED":
        return STATUS_LABEL["DIVERTED"]
    if ph == "CANCELLED":
        return STATUS_LABEL["CANCELLED"]
    if ph == "ARRIVED":
        return "Tamamlandı" if e.is_departure(home) and not e.ata and e.status != "ARRIVED" else "İndi"
    if ph == "AIRBORNE" and (e.atd or e.status == "DEPARTED"):
        return "Kalktı" if e.is_departure(home) else "Havada"
    if e.status in ("BOARDING", "GATE_CLOSED"):
        return STATUS_LABEL[e.status]
    if e.delay(home) >= DELAY_MIN or e.status == "DELAYED":
        return STATUS_LABEL["DELAYED"]
    if ph == "AIRBORNE":                              # yalnızca saate göre: kaynak kalkışı doğrulamadı
        return "Saati geçti" if e.is_departure(home) else "Bekleniyor"
    return STATUS_LABEL["SCHEDULED"]


# ------------------------------------------------------------------ sütunlar
_TR = str.maketrans("çğıİöşüÇĞÖŞÜâîûÂÎÛ", "cgiiosuCGOSUaiuAIU")


def norm(v) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").translate(_TR).lower())


FIELDS = {
    "flight": "Uçuş no", "callsign": "Çağrı işareti", "airline": "Havayolu", "direction": "Yön (geliş / gidiş)",
    "airport": "Karşı meydan", "origin": "Kalkış meydanı", "dest": "Varış meydanı", "date": "Tarih",
    "sched": "Planlanan saat", "est": "Tahmini saat", "act": "Gerçekleşen saat",
    "std": "Planlanan kalkış", "etd": "Tahmini kalkış", "atd": "Gerçekleşen kalkış",
    "sta": "Planlanan varış", "eta": "Tahmini varış", "ata": "Gerçekleşen varış",
    "acft": "Uçak tipi", "reg": "Tescil", "kind": "Uçuş türü", "terminal": "Terminal", "gate": "Kapı",
    "stand": "Park yeri", "belt": "Bagaj bandı", "status": "Durum", "delay": "Rötar (dk)", "remark": "Açıklama",
}
ALIASES = {
    "flight": "ucusno ucus ucusnumarasi ucuskodu seferno sefer sefersayisi flightno flightnumber flight flt fltno "
              "flightiata flightcode flightid ident flightnum",
    "callsign": "cagriisareti cagrikodu callsign atccallsign flighticao icaocallsign",
    "airline": "havayolu havayollari tasiyici isletici airline airlinename carrier operator airlineiata",
    "direction": "yon gelisgidis gelengiden direction arrdep deparr movement movementtype hareket hareketturu",
    "airport": "meydan karsimeydan havalimani airport airportcode airportiata yer sehir origindestination "
               "destinationorigin originordestination neredennereye",
    "origin": "kalkismeydani kalkisyeri kalkishavalimani kalkisnoktasi nereden origin originairport originiata from "
              "adep departureairport departureiata departureairportiata departurestation depairport depstn depiata",
    "dest": "varismeydani varisyeri varishavalimani varisnoktasi nereye destination destinationairport "
            "destinationiata dest to ades arrivalairport arrivaliata arrivalairportiata arrivalstation arrairport "
            "arrstn arriata",
    "date": "tarih gun ucustarihi date flightdate operationdate opdate scheduledate",
    "sched": "planlanan planlanansaat plansaati tarifesaati tarifelisaat saat scheduled scheduledtime sched time "
             "schedtime sibtsobt",
    "est": "tahmini tahminisaat beklenen beklenensaat yenisaat estimated estimatedtime est expected expectedtime",
    "act": "gerceklesen gerceklesensaat fiili fiilisaat actual actualtime act",
    "std": "planlanankalkis plankalkis tarifelikalkis kalkissaati std scheduleddeparture scheduleddeparturetime "
           "departurescheduled departurescheduledtime departuretime deptime sobt",
    "etd": "tahminikalkis beklenenkalkis etd estimateddeparture estimateddeparturetime departureestimated "
           "departureestimatedtime eobt",
    "atd": "gerceklesenkalkis fiilikalkis atd actualdeparture actualdeparturetime departureactual "
           "departureactualtime aobt atot",
    "sta": "planlananvaris planvaris tarifelivaris varissaati sta scheduledarrival scheduledarrivaltime "
           "arrivalscheduled arrivalscheduledtime arrivaltime arrtime sibt",
    "eta": "tahminivaris beklenenvaris eta estimatedarrival estimatedarrivaltime arrivalestimated "
           "arrivalestimatedtime eibt eldt",
    "ata": "gerceklesenvaris fiilivaris ata actualarrival actualarrivaltime arrivalactual arrivalactualtime aibt "
           "aldt",
    "acft": "ucaktipi tip havaaracitipi ucak aircrafttype aircraft actype acft equipment aircrafticao aircraftiata "
            "aircraftcode",
    "reg": "tescil kuyruk kuyrukno tescilisareti registration reg tail tailnumber aircraftregistration",
    "kind": "ucusturu hizmetturu servicetype flighttype category",
    "terminal": "terminal term departureterminal arrivalterminal",
    "gate": "kapi kapino binskapisi biniskapisi gate gateno departuregate",
    "stand": "park parkyeri parkno parkpozisyonu stand standno parkingposition bay",
    "belt": "bant bagajbandi bantno belt baggagebelt carousel arrivalbaggage",
    "status": "durum ucusdurumu status flightstatus state",
    "delay": "rotar rotardk rotardakika gecikme gecikmedk delay delayminutes delaymin departuredelay",
    "remark": "aciklama not remark remarks note comment",
}
_ALIAS = {a: f for f, names in ALIASES.items() for a in names.split()}
# "Kalkış" / "Varış" başlığı meydan da olabilir saat de: değerlere bakılarak karar verilir.
_AMBIGUOUS = {"kalkis": ("origin", "std"), "departure": ("origin", "std"), "dep": ("origin", "std"),
              "varis": ("dest", "sta"), "arrival": ("dest", "sta"), "arr": ("dest", "sta")}
_TIMEISH = re.compile(r"\d{1,2}[:.]\d{2}|\d{4}-\d{2}-\d{2}|^\d{3,4}$|^\d{10,13}$")


def match_columns(columns: list, sample: list, mapping: Optional[dict] = None) -> dict:
    """{alan: sütun adı}. Elle eşleme otomatik eşlemeden üstündür."""
    out: dict[str, str] = {}
    for f, col in (mapping or {}).items():
        if col in columns:
            out[f] = col
    taken = set(out.values())
    for col in columns:
        if col in taken:
            continue
        n = norm(col)
        f = _ALIAS.get(n)
        if n in _AMBIGUOUS:
            vals = [str(r.get(col) or "").strip() for r in sample]
            vals = [v for v in vals if v]
            timeish = sum(1 for v in vals if _TIMEISH.search(v))
            f = _AMBIGUOUS[n][1 if vals and timeish * 2 > len(vals) else 0]
        if f and f not in out:
            out[f] = col
    return out


# ------------------------------------------------------------------ değerler
def _utc(d: datetime, tz) -> float:
    return (d if d.tzinfo else d.replace(tzinfo=tz)).timestamp()


_RE_DMY = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})$")
_RE_HM = re.compile(r"^(\d{1,2})[:.]?(\d{2})(?:[:.]\d{2})?\s*(?:\(?\+(\d)\)?)?$")


def parse_date(v: str) -> date:
    v = v.strip()
    m = _RE_DMY.match(v)
    if m:
        y = int(m[3])
        return date(y + 2000 if y < 100 else y, int(m[2]), int(m[1]))
    if re.fullmatch(r"\d{8}", v):
        return date(int(v[:4]), int(v[4:6]), int(v[6:]))
    return datetime.fromisoformat(v).date()


def parse_time(v, tz, day: Optional[date] = None, near: Optional[float] = None) -> Optional[float]:
    """Saat değeri → UTC epoch. Boşsa None, anlaşılmıyorsa ValueError.
    Yalnızca saat verilmişse gün: `near` (planlanan saat) varsa ona en yakın gün, yoksa `day`."""
    if v is None or isinstance(v, bool):
        return None
    s = str(v).strip()
    if not s or s in ("-", "--", "—", "null", "None"):
        return None
    if re.fullmatch(r"\d{10}(\.\d+)?", s):
        return float(s)
    if re.fullmatch(r"\d{13}", s):
        return float(s) / 1000
    m = _RE_HM.match(s)
    if m:
        h, mi = int(m[1]), int(m[2])
        if h == 24 and mi == 0:
            h, plus = 0, 1
        else:
            plus = 0
        if h > 23 or mi > 59:
            raise ValueError(s)
        if near is not None and not m[3]:
            base = datetime.fromtimestamp(near, tz)
            c = base.replace(hour=h, minute=mi, second=0, microsecond=0).timestamp()
            return min((c - 86400, c, c + 86400), key=lambda x: abs(x - near))
        if day is None:
            raise ValueError(s)
        return _utc(datetime(day.year, day.month, day.day, h, mi) + timedelta(days=plus + int(m[3] or 0)), tz)
    parts = s.split()
    if len(parts) == 2 and _RE_DMY.match(parts[0]):
        return parse_time(parts[1], tz, parse_date(parts[0]))
    return _utc(datetime.fromisoformat(s), tz)


_STATUS_RULES = (
    ("CANCELLED", ("iptal", "cancel")), ("DIVERTED", ("divert", "yonlendir")),
    ("GATE_CLOSED", ("kapikapandi", "kapikapali", "kapandi", "gateclos", "closed", "soncagri", "finalcall", "lastcall")),
    ("BOARDING", ("binis", "boarding", "gateopen", "kapiacik", "gotogate")),
    ("ARRIVED", ("indi", "landed", "arrived", "onblock", "geldi")),
    ("DEPARTED", ("kalkti", "havada", "departed", "airborne", "enroute", "inflight", "takenoff", "active",
                  "yaklas", "approach")),
    ("DELAYED", ("rotar", "gecik", "delay")),
    ("SCHEDULED", ("plan", "tarifeli", "zamaninda", "sched", "ontime", "checkin", "kontuar", "bekleniyor",
                   "expected")),
)


def parse_status(v) -> str:
    n = norm(v)
    if not n or n.startswith(("not", "inactive")):
        return ""
    return next((code for code, words in _STATUS_RULES if any(w in n for w in words)), "")


_ARR = {"a", "arr", "arrival", "arrivals", "in", "inbound", "gelis", "gelen", "varis"}
# "G" kasıtlı olarak yok: hem geliş hem gidiş olabilir
_DEP = {"d", "dep", "departure", "departures", "out", "outbound", "gidis", "giden", "kalkis"}
_ICAO_AIRLINE = {"TK": "THY", "PC": "PGT", "VF": "TKJ", "XQ": "SXS", "XC": "CAI", "FH": "FHY", "LH": "DLH", "BA": "BAW",
                 "AF": "AFR", "KL": "KLM", "QR": "QTR", "EK": "UAE", "EY": "ETD", "OS": "AUA", "LX": "SWR",
                 "W6": "WZZ", "FR": "RYR", "U2": "EZY", "EW": "EWG", "J2": "AHY", "SV": "SVA", "MS": "MSR",
                 "RJ": "RJA", "A3": "AEE", "IB": "IBE", "SK": "SAS", "AY": "FIN", "LO": "LOT", "DE": "CFG",
                 "HV": "TRA", "HY": "UZB", "KC": "KZR"}
_RE_FLIGHT = re.compile(r"^([A-Z0-9]{2}|[A-Z]{3})(\d{1,4})([A-Z]?)$")


def flight_no(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").translate(_TR).upper())


def derived_callsign(flight: str) -> str:
    """Uçuş numarasından ICAO çağrı işareti (TK1846 → THY1846). Havayolu farklı bir çağrı işareti kullanıyorsa
    (alfanümerik çağrı işaretleri) eşleşmez; kaynakta çağrı işareti sütunu varsa o kullanılır."""
    m = _RE_FLIGHT.match(flight)
    if not m or m[1] not in _ICAO_AIRLINE:
        return flight
    return f"{_ICAO_AIRLINE[m[1]]}{int(m[2])}{m[3]}"


def _kind(v) -> str:
    n = norm(v)
    if "kargo" in n or "cargo" in n or "freight" in n:
        return "cargo"
    if "genelhavacilik" in n or "general" in n or n == "ga" or "ozel" in n or "private" in n:
        return "civil"
    return "passenger"


def _leg_minutes(a: str, b: str) -> float:
    pa, pb = place(a), place(b)
    if pa is None or pb is None:
        return 90.0
    return 30 + avgeo.haversine_nm(pa.pos, pb.pos) / 430 * 60


def _code(v) -> str:
    """Meydan kodu: 'ESB', 'LTAC', 'Ankara (ESB)'. Tanınan ICAO kodu IATA koduna çevrilir."""
    s = str(v or "").strip()
    if not s:
        return ""
    for c in ([s.upper()] if len(s) <= 4 else re.findall(r"\b[A-Z]{3,4}\b", s)):
        p = place(c)
        if p is not None:
            return p.iata
    if len(s) <= 4 and re.fullmatch(r"[A-Za-z]{3,4}", s):
        return s.upper()                              # tabloda olmayan kod: olduğu gibi, haritada konumsuz
    raise ValueError(s)


# ------------------------------------------------------------------ çözümleme
@dataclass
class Report:
    rows: int = 0
    ok: int = 0
    duplicates: int = 0
    errors: list = field(default_factory=list)        # [(satır no, açıklama)]
    n_errors: int = 0
    columns: list = field(default_factory=list)
    used: dict = field(default_factory=dict)          # {alan: sütun}
    unknown_status: list = field(default_factory=list)

    def fail(self, row: int, text: str) -> None:
        self.n_errors += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append((row, text))

    def summary(self) -> str:
        t = f"{self.ok} uçuş okundu"
        if self.n_errors:
            t += f", {self.n_errors} satır atlandı"
        if self.duplicates:
            t += f", {self.duplicates} yinelenen satır"
        return t


def decode(data: bytes) -> str:
    if data[:4] == b"PK\x03\x04" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise ScheduleError("Bu bir Excel dosyası. Excel'de Farklı Kaydet → CSV UTF-8 ile kaydedip o dosyayı seçin.")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1254", "replace")


def _flatten(d: dict, prefix: str = "", depth: int = 0) -> dict:
    out = {}
    for k, v in d.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict) and depth < 4:
            out.update(_flatten(v, name + ".", depth + 1))
        elif not isinstance(v, (list, dict)):
            out[name] = v
    return out


def _json_records(doc) -> list:
    """Kayıt listesi: kökteki liste ya da nesnenin içindeki en uzun kayıt listesi (en çok üç düzey aranır)."""
    found: list[list] = []

    def walk(x, depth):
        if isinstance(x, list):
            if x and all(isinstance(i, dict) for i in x):
                found.append(x)
        elif isinstance(x, dict) and depth < 3:
            for v in x.values():
                walk(v, depth + 1)
    walk(doc, 0)
    return max(found, key=len) if found else []


def read_table(text: str, mapping: Optional[dict] = None) -> tuple[list, list, int]:
    """(sütunlar, satırlar[dict], ilk satırın dosyadaki numarası)"""
    head = text.lstrip()[:1]
    if head in ("{", "["):
        try:
            recs = _json_records(json.loads(text))
        except (ValueError, RecursionError) as ex:
            raise ScheduleError(f"JSON okunamadı: {ex}") from ex
        rows = [_flatten(r) for r in recs[:MAX_ROWS + 1]]
        cols: dict = {}
        for r in rows:
            cols.update(dict.fromkeys(r))
        return list(cols), rows, 1
    if head == "<":
        raise ScheduleError("Yanıt XML ya da web sayfası. Kaynak CSV veya JSON vermeli.")
    lines = text.splitlines()
    best = None
    wanted = {norm(c) for c in (mapping or {}).values()}
    for i, line in enumerate(lines[:15]):             # başlık satırından önce rapor başlığı olabilir
        for delim in ";\t|,":
            cells = next(csv.reader([line], delimiter=delim), [])
            score = sum(1 for c in cells if norm(c) in _ALIAS or norm(c) in _AMBIGUOUS or norm(c) in wanted and c.strip())
            if score >= 2 and (best is None or score > best[0]):
                best = (score, i, delim)
    if best is None:                                  # tanınan başlık yok: ilk dolu satır (elle eşleme için)
        i = next((k for k, ln in enumerate(lines) if ln.strip()), None)
        if i is None:
            return [], [], 1
        delim = max(";\t|,", key=lines[i].count)
        best = (0, i, delim)
    _, hi, delim = best
    rd = csv.reader(io.StringIO("\n".join(lines[hi:])), delimiter=delim)
    try:
        cols = [c.strip() for c in next(rd, [])]
        seen: Counter = Counter()
        for k, c in enumerate(cols):                  # yinelenen / boş başlık
            c = c or f"sütun {k + 1}"
            seen[c] += 1
            cols[k] = c if seen[c] == 1 else f"{c} ({seen[c]})"
        rows = []
        for r in rd:
            rows.append(dict(zip(cols, r)))
            if len(rows) > MAX_ROWS:
                break
    except csv.Error as ex:
        raise ScheduleError(f"CSV okunamadı: {ex}") from ex
    return cols, rows, hi + 2


def _parse_row(r: dict, m: dict, home: str, tz, today: date) -> Entry:
    def get(f):
        v = r.get(m[f]) if f in m else None
        return "" if v is None else str(v).strip()

    fl = flight_no(re.split(r"[/,;]", get("flight"))[0])       # ortak uçuşta ilk (işleten) numara
    if not fl:
        raise ValueError("uçuş numarası yok")
    if not (2 <= len(fl) <= 10 and any(c.isdigit() for c in fl)):
        raise ValueError(f"uçuş numarası anlaşılmadı: {get('flight')[:20]}")

    def code(f):
        try:
            return _code(get(f))
        except ValueError:
            raise ValueError(f"{FIELDS[f].lower()} tanınmadı: {get(f)[:30]}") from None
    org, dst, other = code("origin"), code("dest"), code("airport")
    d = norm(get("direction"))
    arrival = True if d in _ARR else False if d in _DEP else None
    if d and arrival is None:
        raise ValueError(f"yön anlaşılmadı: {get('direction')[:20]}")
    if arrival is None and (org or dst):
        if org == home or dst == home:
            arrival = org != home
        elif org and dst:
            raise ValueError(f"uçuş {home} meydanına ait değil: {org}–{dst}")
        else:
            arrival = bool(org)
    if arrival is None:
        raise ValueError("geliş mi gidiş mi belli değil (yön ya da kalkış / varış meydanı gerekli)")
    if arrival:
        org, dst = org or other, dst or home
    else:
        org, dst = org or home, dst or other
    if not org or not dst:
        raise ValueError("karşı meydan yok")
    if home not in (org, dst):
        raise ValueError(f"uçuş {home} meydanına ait değil: {org}–{dst}")

    day = None
    if get("date"):
        try:
            day = parse_date(get("date"))
        except ValueError:
            raise ValueError(f"tarih anlaşılmadı: {get('date')[:20]}") from None

    def tm(f, near=None):
        try:
            return parse_time(get(f), tz, day or today, near)
        except (ValueError, OverflowError):
            raise ValueError(f"{FIELDS[f].lower()} anlaşılmadı: {get(f)[:25]}") from None
    std, sta = tm("std"), None
    if std is not None:
        sta = tm("sta")
        if sta is not None and sta < std:             # gece yarısını geçen uçuş (yalnızca saat verilmiş)
            sta += 86400
            if sta < std:
                raise ValueError("varış saati kalkıştan önce")
    else:
        sta = tm("sta")
    gen = tm("sched")
    if gen is not None:
        if arrival and sta is None:
            sta = gen
        elif not arrival and std is None:
            std = gen
    if std is None and sta is None:
        raise ValueError("planlanan saat yok")
    leg = _leg_minutes(org, dst) * 60
    std_calc, sta_calc = std is None, sta is None
    if std is None:
        std = sta - leg
    if sta is None:
        sta = std + leg
    if sta - std > 24 * 3600:
        raise ValueError("uçuş süresi 24 saatten uzun")
    etd, atd = tm("etd", std), tm("atd", std)
    eta, ata = tm("eta", sta), tm("ata", sta)
    est, act = tm("est", sta if arrival else std), tm("act", sta if arrival else std)
    if arrival:
        eta, ata = eta or est, ata or act
    else:
        etd, atd = etd or est, atd or act
    if get("delay") and re.fullmatch(r"\d{1,4}(\.0)?", get("delay")):
        dl = float(get("delay")) * 60
        if arrival and eta is None:
            eta = sta + dl
        elif not arrival and etd is None:
            etd = std + dl
    acft = re.sub(r"\s+", " ", get("acft"))[:30]
    cs = flight_no(get("callsign"))[:8] or derived_callsign(fl)
    ref = std if not std_calc and not (arrival and not sta_calc) else sta
    return Entry(flight=fl, origin=org, dest=dst, std=std, sta=sta, etd=etd, eta=eta, atd=atd, ata=ata,
                 std_calc=std_calc, sta_calc=sta_calc, day=datetime.fromtimestamp(ref, tz).toordinal(), callsign=cs,
                 airline=get("airline")[:40], kind=_kind(f"{get('kind')} {get('airline')}"), acft=acft,
                 reg=get("reg").upper()[:12], terminal=get("terminal")[:10], gate=get("gate")[:10],
                 stand=get("stand")[:10], belt=get("belt")[:10], status=parse_status(get("status")),
                 status_raw=get("status")[:40], remark=get("remark")[:200])


def parse(data: bytes, cfg: dict, today: Optional[date] = None) -> tuple[dict, Report]:
    """Ham veri → ({anahtar: Entry}, rapor). Hiçbir satır okunamıyorsa ya da satırların çoğu bozuksa ScheduleError."""
    if len(data) > MAX_BYTES:
        raise ScheduleError(f"Tarife {MAX_BYTES // 2**20} MB sınırını aşıyor.")
    tz = ZONES_TZ[cfg.get("tz", "TR")][1]
    hp = place(cfg.get("home", ""))
    if hp is None:
        raise ScheduleError("Meydan kodu tanınmadı.")
    cols, rows, first = read_table(decode(data), cfg.get("mapping"))
    rep = Report(columns=cols)
    if len(rows) > MAX_ROWS:
        raise ScheduleError(f"Tarife {MAX_ROWS} satır sınırını aşıyor.")
    if not rows:
        raise ScheduleError("Kaynakta uçuş kaydı yok.")
    rep.used = m = match_columns(cols, rows[:50], cfg.get("mapping"))
    if "flight" not in m:
        raise MappingError("Uçuş numarası sütunu bulunamadı. Sütun eşlemesini elle yapın.", rep)
    if not {"std", "sta", "sched"} & set(m):
        raise MappingError("Planlanan saat sütunu bulunamadı. Sütun eşlemesini elle yapın.", rep)
    today = today or datetime.now(tz).date()
    found: dict[tuple, Entry] = {}
    unknown: Counter = Counter()
    for i, r in enumerate(rows):
        if not any(str(v if v is not None else "").strip() for v in r.values()):
            continue
        rep.rows += 1
        try:
            e = _parse_row(r, m, hp.iata, tz, today)
        except (ValueError, OverflowError, OSError) as ex:
            rep.fail(first + i, str(ex))
            continue
        if e.status_raw and not e.status:
            unknown[e.status_raw] += 1
        k = (e.flight, e.day, e.origin, e.dest)
        rep.duplicates += k in found
        found[k] = e
    rep.unknown_status = [s for s, _ in unknown.most_common(8)]
    rep.ok = len(found)
    if not found:
        why = f" İlk hata, satır {rep.errors[0][0]}: {rep.errors[0][1]}." if rep.errors else ""
        raise MappingError("Hiçbir satır okunamadı." + why, rep)
    if rep.n_errors > rep.rows / 2:
        raise MappingError(f"{rep.rows} satırın {rep.n_errors} tanesi okunamadı; tarife kullanılmadı. İlk hata, satır "
                           f"{rep.errors[0][0]}: {rep.errors[0][1]}.", rep)
    n = Counter((k[0], k[1]) for k in found)
    out = {}
    for (fl, day, org, dst), e in sorted(found.items(), key=lambda kv: kv[1].std):
        e.key = f"{fl}-{date.fromordinal(day):%d}"
        if n[(fl, day)] > 1:                          # aynı gün aynı numarayla iki bacak
            e.key += f"-{org}{dst}"
        if e.key in out:                              # aylık tarife: aynı gün numarası başka ayda
            e.key += f"-{date.fromordinal(day):%m}"
        out[e.key] = e
    return out, rep


class MappingError(ScheduleError):
    """Veri alındı fakat sütunlar / satırlar anlaşılmadı; rapor eşleme penceresinde kullanılır."""

    def __init__(self, text: str, report: Report):
        super().__init__(text)
        self.report = report


def has_reports(entries) -> bool:
    """Kaynak gerçekleşen hareketleri bildiriyor mu (yoksa yalnızca planlanan saatleri mi veriyor)?"""
    return any(e.atd or e.ata or e.status in ("DEPARTED", "ARRIVED", "BOARDING", "GATE_CLOSED") for e in entries)


# ------------------------------------------------------------------ değişiklikler
@dataclass
class Change:
    t: float
    key: str
    kind: str              # CANCELLED / DIVERTED / DELAY / GATE / STAND / RESTORED
    text: str


def diff(old: dict, new: dict, home: str, tz, now: float) -> list[Change]:
    out = []

    def hm(t):
        return datetime.fromtimestamp(t, tz).strftime("%H:%M")
    for k, e in new.items():
        o = old.get(k)
        if o is None:
            continue
        name = f"{e.flight} {e.origin}–{e.dest}"
        if e.status == "CANCELLED" != o.status:
            out.append(Change(now, k, "CANCELLED", f"{name} iptal edildi"))
            continue
        if o.status == "CANCELLED" != e.status:
            out.append(Change(now, k, "RESTORED", f"{name} iptali kaldırıldı"))
        if e.status == "DIVERTED" != o.status:
            out.append(Change(now, k, "DIVERTED", f"{name} başka meydana yönlendirildi"))
        a, b = o.time_at(home)[1], e.time_at(home)[1]
        final = e.ata if not e.is_departure(home) else e.atd
        if abs(b - a) >= 300 and not final:
            dl = e.delay(home)
            out.append(Change(now, k, "DELAY", f"{name} yeni saat {hm(b)} (planlanan {hm(e.time_at(home)[0])}"
                              + (f", {dl} dk rötar)" if dl > 0 else ")")))
        if o.gate and e.gate and o.gate != e.gate:
            out.append(Change(now, k, "GATE", f"{name} kapı {o.gate} → {e.gate}"))
        if o.stand and e.stand and o.stand != e.stand:
            out.append(Change(now, k, "STAND", f"{name} park yeri {o.stand} → {e.stand}"))
    return out


# ------------------------------------------------------------------ erişim
class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Yönlendirme yalnızca aynı sunucu içinde izlenir: anahtar başka bir sunucuya ya da şifresiz adrese gitmesin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (a.scheme, a.hostname, a.port) != (b.scheme, b.hostname, b.port):
            raise urllib.error.URLError(f"servis başka bir adrese yönlendiriyor ({b.scheme}://{b.hostname}); "
                                        "ayara doğrudan o adres yazılmalı")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_http(cfg: dict, timeout: float = HTTP_TIMEOUT_S) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/csv;q=0.9, */*;q=0.1"}
    if cfg.get("token"):
        name = cfg.get("header") or "Authorization"
        headers[name] = f"Bearer {cfg['token']}" if name.lower() == "authorization" and " " not in cfg["token"] \
            else cfg["token"]
    req = urllib.request.Request(cfg["url"], headers=headers)
    with urllib.request.build_opener(_SafeRedirect).open(req, timeout=timeout) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ScheduleError(f"Yanıt {MAX_BYTES // 2**20} MB sınırını aşıyor.")
    return body


def read_file(path: str) -> bytes:
    with open(path, "rb") as fh:
        data = fh.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ScheduleError(f"Dosya {MAX_BYTES // 2**20} MB sınırını aşıyor.")
    return data


def error_text(ex: Exception) -> str:
    """Kullanıcıya gösterilen hata; adresin sorgu bölümü ve anahtar içermez."""
    if isinstance(ex, ScheduleError):
        return str(ex)
    if isinstance(ex, urllib.error.HTTPError):
        hint = {401: " (anahtar geçersiz ya da eksik)", 403: " (erişim izni yok)", 404: " (adres bulunamadı)",
                429: " (çok sık soruluyor; aralığı artırın)"}.get(ex.code, "")
        return f"servis HTTP {ex.code} yanıtı verdi{hint}"
    if isinstance(ex, FileNotFoundError):
        return "tarife dosyası bulunamadı"
    if isinstance(ex, PermissionError):
        return "tarife dosyasını okuma izni yok"
    if isinstance(ex, urllib.error.URLError):
        return f"servise ulaşılamadı: {ex.reason}"
    if isinstance(ex, TimeoutError):
        return "servis zamanında yanıt vermedi"
    return f"{ex.__class__.__name__}: {ex}"


def probe(cfg: dict) -> tuple[bool, str, Optional[Report], dict]:
    """Kaynağı bir kez okur (kaydetmeden önce sınama): (başarılı, açıklama, rapor, uçuşlar)."""
    err = validate(cfg)
    if err:
        return False, err, None, {}
    try:
        data = read_file(cfg["file"]) if cfg["source"] == "file" else fetch_http(cfg)
        entries, rep = parse(data, cfg)
        return True, rep.summary() + ".", rep, entries
    except MappingError as ex:
        return False, str(ex), ex.report, {}
    except Exception as ex:                           # noqa: BLE001 - her hata kullanıcıya metin olarak döner
        return False, f"Tarife alınamadı: {error_text(ex)}", None, {}


# ------------------------------------------------------------------ besleme
class Feed:
    """Tarifeyi arka planda okuyan iş parçacığı. Arayüz `entries`, `version`, `stale()` ve `take_events()` okur;
    `entries` yerinde değiştirilmez, her okumada yeni sözlükle değişir."""

    def __init__(self, cfg: dict, cache: bool = True):
        self.cfg = _clean(cfg)
        hp = place(self.cfg["home"])
        self.home = hp.iata if hp else self.cfg["home"]
        self.tz = ZONES_TZ[self.cfg["tz"]][1]
        self.entries: dict[str, Entry] = {}
        self.reports = False
        self.version = 0
        self.last_ok = 0.0               # son başarılı okuma
        self.data_time = 0.0             # verinin zamanı (dosyada değişiklik zamanı)
        self.error = ""
        self.report: Optional[Report] = None
        self.from_cache = False
        self.changes: deque = deque(maxlen=300)
        self._events: deque = deque(maxlen=300)
        self._cache = cache
        self._sig = self._pending = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.started_t = time.time()
        if cache:
            self._load_cache()

    # -- önbellek
    def _fingerprint(self) -> str:
        c = self.cfg
        raw = json.dumps([c["source"], c["home"], c["file"] if c["source"] == "file" else c["url"], c["tz"],
                          c["mapping"]], sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _load_cache(self) -> None:
        try:
            d = json.loads(paths.schedule_cache_file().read_text("utf-8"))
            if d.get("source") != self._fingerprint():
                return
            self.entries = {k: Entry(**v) for k, v in d["entries"].items()}
            self.last_ok, self.data_time = float(d["last_ok"]), float(d["data_time"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.entries = {}
            return
        self.reports = has_reports(self.entries.values())
        self.from_cache = True
        self.version += 1

    def _save_cache(self) -> None:
        if not self._cache:
            return
        try:
            paths.write_json_atomic(paths.schedule_cache_file(), {
                "source": self._fingerprint(), "last_ok": self.last_ok, "data_time": self.data_time,
                "entries": {k: asdict(e) for k, e in self.entries.items()}})
        except OSError:
            pass

    # -- çalışma
    def start(self) -> "Feed":
        self._thread = threading.Thread(target=self._run, name="tarife", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def refresh_now(self) -> None:
        self._sig = None
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll()
            self._wake.wait(FILE_POLL_S if self.cfg["source"] == "file" else self.cfg["interval"])
            self._wake.clear()

    def poll(self) -> bool:
        """Kaynağı bir kez denetler; yeni veri alındıysa True. Hata durumunda eldeki tarife korunur."""
        try:
            if self.cfg["source"] == "file":
                sig = paths.file_signature(Path(self.cfg["file"]))
                if sig is None:
                    raise FileNotFoundError(self.cfg["file"])
                if sig == self._sig:
                    return False                      # değişmedi (son hata varsa sürer)
                if time.time() - sig[0] / 1e9 < 2 and sig != self._pending:
                    self._pending = sig               # yazılıyor olabilir: bir sonraki denetimde aynıysa okunur
                    return False
                data, t = read_file(self.cfg["file"]), sig[0] / 1e9
                if paths.file_signature(Path(self.cfg["file"])) != sig:
                    return False
                self._sig = sig
            else:
                data, t = fetch_http(self.cfg), time.time()
            entries, rep = parse(data, self.cfg)
        except Exception as ex:                       # noqa: BLE001 - kaynak hatası programı durdurmaz
            if isinstance(ex, MappingError):
                self.report = ex.report
            if isinstance(ex, FileNotFoundError):
                self._sig = None
            self.error = error_text(ex)
            return False
        if self._stop.is_set():
            return False
        ch = diff(self.entries, entries, self.home, self.tz, time.time()) if self.entries else []
        self.changes.extend(ch)
        self._events.extend(ch)
        self.entries, self.report, self.reports = entries, rep, has_reports(entries.values())
        self.last_ok, self.data_time = time.time(), t
        self.error, self.from_cache = "", False
        self.version += 1
        self._save_cache()
        return True

    def take_events(self) -> list[Change]:
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    # -- durum
    def problem(self, now: Optional[float] = None) -> str:
        """Tarife güncel değilse nedeni, güncelse ''."""
        now = now or time.time()
        if self.cfg["source"] == "file":
            if self.error:
                return self.error
            if self.last_ok and self.cfg["max_age_min"] and now - self.data_time > self.cfg["max_age_min"] * 60:
                return "tarife dosyası yenilenmiyor"
            return "" if self.last_ok or now - self.started_t < 30 else "tarife okunamadı"
        limit = max(3 * self.cfg["interval"], 300)
        if now - (self.last_ok or 0) <= limit:
            return ""
        if not self.last_ok and not self.error and now - self.started_t < 30:
            return ""
        return self.error or "servisten yanıt alınamıyor"

    def age_text(self, now: Optional[float] = None) -> str:
        if not self.last_ok:
            return "henüz alınmadı"
        t = datetime.fromtimestamp(self.data_time or self.last_ok)
        same = t.date() == datetime.fromtimestamp(now or time.time()).date()
        return f"{t:%H:%M}" if same else f"{t:%d.%m %H:%M}"

    def status(self) -> tuple[bool, str]:
        p = self.problem()
        if p:
            tail = f" Son tarife {self.age_text()}." if self.entries else ""
            return False, f"Tarife güncel değil: {p}.{tail}"
        if not self.entries:
            return True, "Tarife: alınıyor…"
        skipped = f", {self.report.n_errors} satır atlandı" if self.report and self.report.n_errors else ""
        return True, f"Tarife: {len(self.entries)} uçuş, {self.age_text()}{skipped}"


# ------------------------------------------------------------------ tahmini konum
@dataclass
class EstState:
    """Tarife saatlerinden hesaplanan konumun durumu. Gözetim verisi değildir: çatışma, yakıt ve saha taramasına
    girmez."""
    alt: float
    gs_kt: float
    vs_fpm: float
    phase: str
    remaining_nm: float
    eta: float
    lat: float = 0.0
    lon: float = 0.0
    track: float = 0.0
    estimated = True


def estimate(route: list, dep: float, arr: float, cruise_ft: float, now: float) -> Optional[EstState]:
    """Kalkış ve varış saatine göre büyük daire üzerinde tahmini konum. Uçuş aralığının dışında None."""
    if len(route) < 2 or not dep <= now < arr or arr - dep < 300:
        return None
    a, b = tuple(route[0]), tuple(route[-1])
    total = avgeo.haversine_nm(a, b)
    if total < 5:
        return None
    done = total * (now - dep) / (arr - dep)
    gs = total / ((arr - dep) / 3600)
    cruise = min(cruise_ft, max(6000.0, total * 90))
    up, down = min(cruise / 250, total * 0.4), min(cruise / 320, total * 0.45)
    if done < up:
        alt, vs, ph = cruise * done / up, cruise / (up / gs * 60), "CLIMB"
    elif total - done < down:
        alt, vs, ph = cruise * (total - done) / down, -cruise / (down / gs * 60), "DESCENT"
    else:
        alt, vs, ph = cruise, 0.0, "CRUISE"
    lat, lon = avgeo.intermediate(a, b, done / total)
    return EstState(round(alt, -2), gs, vs, ph, total - done, arr, lat, lon, avgeo.initial_bearing((lat, lon), b))


# ------------------------------------------------------------------ örnek dosya
def write_sample(path, home: str = "ESB", now: Optional[float] = None) -> int:
    """Denemek için ÖRNEK tarife dosyası: uydurma havayolu ve uçuşlar, saatler şimdiye göre (−4 / +8 saat).
    Dosya biçimini gösterir; gerçek uçuş içermez. Döner: uçuş sayısı."""
    hp = place(home)
    if hp is None:
        raise ScheduleError("Meydan kodu tanınmadı.")
    now, tz = now or time.time(), ZONES_TZ["TR"][1]
    others = [c for c in ("IST", "SAW", "ADB", "AYT", "TZX", "DIY", "ERZ", "VAN", "GZT", "BJV", "FRA", "GYD", "ESB")
              if c != hp.iata]
    types = ("A21N", "B38M", "A320", "AT76")
    rows = []
    base = now - now % 300 - 4 * 3600
    for i in range(48):
        t = base + i * 15 * 60
        arr, other = i % 2 == 0, others[i * 5 % len(others)]
        ahead = t - now
        late = {7: 35, 18: 25, 23: 50, 30: 20, 37: 70}.get(i, 0)
        cur, act, status = t + late * 60, "", "Planlandı"
        if i in (21, 40):
            status, late = "İptal", 0
        elif cur < now - 300:
            act, status = cur, "İndi" if arr else "Kalktı"
        elif not arr and ahead + late * 60 < 1800:
            status = "Biniş"
        elif late:
            status = "Rötarlı"

        def hm(x):
            return datetime.fromtimestamp(x, tz).strftime("%H:%M") if x else ""
        rows.append([datetime.fromtimestamp(t, tz).strftime("%d.%m.%Y"), f"GV {101 + i * 7}",
                     "Geliş" if arr else "Gidiş", other, hm(t), hm(cur) if late else "", hm(act),
                     types[i % len(types)], "" if arr else str(101 + i % 9), str(1 + i % 14),
                     str(1 + i % 5) if arr else "", status])
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["ÖRNEK VERİ - gerçek uçuş değildir"])
        w.writerow(["Tarih", "Uçuş No", "Yön", "Meydan", "Planlanan", "Tahmini", "Gerçekleşen", "Uçak Tipi", "Kapı",
                    "Park", "Bant", "Durum"])
        w.writerows(rows)
    return len(rows)


def main(argv=None) -> int:
    """`python -m gokvatan.schedule --ornek DOSYA` örnek dosya üretir; `--sina DOSYA` bir dosyayı okuyup raporlar."""
    import argparse
    paths.utf8_stdio()
    ap = argparse.ArgumentParser(prog="python -m gokvatan.schedule", description="Uçuş tarifesi yardımcıları.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--ornek", metavar="DOSYA", help="örnek tarife dosyası üret (uydurma uçuşlar)")
    g.add_argument("--sina", metavar="DOSYA", help="tarife dosyasını oku ve sonucu yaz")
    ap.add_argument("--meydan", default="ESB", help="tarifenin ait olduğu meydan (varsayılan ESB)")
    a = ap.parse_args(argv)
    if a.ornek:
        try:
            print(f"{write_sample(a.ornek, a.meydan)} örnek uçuş yazıldı: {a.ornek}")
        except (ScheduleError, OSError) as ex:
            print(f"Dosya yazılamadı: {ex}")
            return 1
        return 0
    ok, text, rep, _ = probe(_clean({"source": "file", "file": a.sina, "home": a.meydan}))
    print(text)
    for n, t in (rep.errors if rep else [])[:20]:
        print(f"  satır {n}: {t}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
