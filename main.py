"""
GÖKVATAN v4.0 - Uçuş Operasyon ve Emniyet Karar Destek Sistemi
Windows 10/11, Linux ve Python 3.11+ ile çalışır.

v4.0 yenilikleri (avionics/ çekirdeği ile):
  * Gerçekçi uçuş simülasyonu: büyük daire bacakları, rüzgar üçgeni,
    tırmanış/seyir/alçalma profili, faz bazlı yakıt yakımı
  * STCA / TCAS-II benzeri çatışma tespiti (CPA, tau, TA/RA, koordineli manevra)
  * ICAO Annex 6 yakıt planı + uçuş içi MINIMUM FUEL / MAYDAY FUEL izleme
  * Havacılık rotalayıcısı (A*) — eski sürüm OSRM kara yolu rotası kullanıyordu
  * 3 boyutlu, zamanlı NOTAM sahaları ve bacak (segment) bazlı ihlal kontrolü
  * Emniyet Merkezi: METAR/pist rüzgarı, acil divert, kuş riski, EASA FTL, motor trendi
  * Canlı durumun localhost köprüsüne (EFB/tablet) aktarılması

Gereksinimler:
    pip install -r requirements.txt   (pillow, reportlab; pygame opsiyonel)
"""
from __future__ import annotations
import io, json, math, sys, threading, time, tkinter as tk
import tkinter.messagebox as mb
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from datetime import timedelta
from tkinter import ttk

from cockpit_ai import open_cockpit_ai
from cockpit_ai import paths as cpaths
from cockpit_ai.permissions import Actor, AuthorizationError, require
from cockpit_ai.ui import CockpitLogin

from avionics import airports as avair
from avionics import birdstrike as avbird
from avionics import conflict as avconf
from avionics import diversion as avdiv
from avionics import fatigue as avftl
from avionics import fuel as avfuel
from avionics import geo as avgeo
from avionics import health as avhealth
from avionics import weather as avwx
from avionics.airspace import Zone, inside as zones_inside, time_to_infringement_min
from avionics.routing import AviationRouter
from avionics.sim import Simulator

IS_WINDOWS = sys.platform.startswith("win")

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    raise SystemExit(
        "HATA: 'pillow' kütüphanesi kurulu değil.\n"
        "Komut istemini açıp şunu çalıştırın:  pip install pillow"
    )

# --- Ses motoru: pygame öncelikli (yumuşak, ayarlanabilir radar tonu),
#     yoksa Windows'un yerleşik winsound'u (sert bip), o da yoksa sessiz ---
WINSOUND_OK = False
PYGAME_OK   = False

try:
    import pygame
    pygame.mixer.quit()
    pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
    PYGAME_OK = True
except Exception:
    PYGAME_OK = False

if not PYGAME_OK and IS_WINDOWS:
    try:
        import winsound
        WINSOUND_OK = True
    except ImportError:
        WINSOUND_OK = False

try:
    from reportlab.lib import colors as RC
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    RL_OK = True
except ImportError:
    RL_OK = False

# ---------------------------------------------------------------------------
# Uygulama dizini: PyInstaller .exe içindeyken de doğru çalışır
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent

def _user_data_root() -> Path:
    """Yazma izni garanti olan kullanıcı veri klasörünü döner.
    Windows: %USERPROFILE%/Belgeler/GOKVATAN
    Diğer:   ~/GOKVATAN
    .exe Program Files gibi salt-okunur dizinlerde çalışsa bile veri kaybı olmaz.
    GOKVATAN_HOME ortam değişkeni verilirse (test/taşınabilir kurulum) o kullanılır."""
    import os
    if os.environ.get("GOKVATAN_HOME"):
        return Path(os.environ["GOKVATAN_HOME"])
    if IS_WINDOWS:
        docs = Path.home() / "Documents"
        if not docs.exists():
            docs = Path.home()
        return docs / "GOKVATAN"
    return Path.home() / "GOKVATAN"

DATA_ROOT  = _user_data_root()

def _writable_dir(primary: Path, fallback: Path) -> Path:
    """Bir klasör yazılabilir değilse kullanıcı veri klasörüne güvenli dönüş yapar."""
    try:
        primary.mkdir(parents=True, exist_ok=True)
        probe = primary / ".write_test"
        probe.write_text("ok", "utf-8")
        probe.unlink(missing_ok=True)
        return primary
    except Exception:
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

CONFIG_DIR = _writable_dir(APP_DIR / "config", DATA_ROOT / "config")
CACHE_DIR  = _writable_dir(DATA_ROOT / "tile_cache", DATA_ROOT / "tile_cache")
REPORT_DIR = _writable_dir(APP_DIR / "raporlar", DATA_ROOT / "raporlar")
LOG_DIR    = _writable_dir(APP_DIR / "loglar", DATA_ROOT / "loglar")
for d in (DATA_ROOT, CONFIG_DIR, CACHE_DIR, REPORT_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)

OP_LOG_FILE = LOG_DIR / "operasyon_kayitlari.jsonl"
PRINT_LOG_FILE = LOG_DIR / "yazdirma_kayitlari.txt"

TILE_SIZE      = 256
EARTH_R        = 6_371_008.8
NM             = 1_852.0

C = {
    "sky"   : "#071728", "sky2"  : "#0b1f34",
    "dark"  : "#0d253c", "mid"   : "#102f4c",
    "mid2"  : "#123653", "panel" : "#0a1e30",
    "acc"   : "#24c7ff", "ink"   : "#eaf7ff",
    "muted" : "#a8d8ef", "warn"  : "#ffe07a",
    "ok"    : "#65f2b0", "red"   : "#ff5372",
    "green" : "#24b36b", "white" : "#ffffff",
    "plane" : "#f6c744",
    "military":"#246bfe","cargo":"#f0a82e",
    "passenger":"#8d66ff","civil":"#30c7a6",
}

MODES = {
    "military":"Askeri uçuş","cargo":"Kargo uçuşu",
    "passenger":"Yolcu uçuşu","civil":"Sivil uçuş",
}

# Meydanlar artık avionics/airports.py veritabanından (ICAO, rakım, pistler ile) gelir
AIRPORTS = [(a.iata, a.lat, a.lon) for a in avair.AIRPORTS]

CITY_AIRPORTS = {
    "ADANA": [("ADA", "Adana Sakirpasa")],
    "ADIYAMAN": [("ADF", "Adiyaman")],
    "AGRI": [("AJI", "Agri Ahmed-i Hani")],
    "AMASYA": [("MZH", "Amasya Merzifon")],
    "ANKARA": [("ESB", "Ankara Esenboga")],
    "ANTALYA": [("AYT", "Antalya"), ("GZP", "Gazipasa-Alanya")],
    "BALIKESIR": [("BZI", "Balikesir Merkez"), ("EDO", "Balikesir Koca Seyit")],
    "BATMAN": [("BAL", "Batman")],
    "BINGOL": [("BGG", "Bingol")],
    "BURSA": [("YEI", "Bursa Yenisehir")],
    "CANAKKALE": [("CKZ", "Canakkale")],
    "DENIZLI": [("DNZ", "Denizli Cardak")],
    "DIYARBAKIR": [("DIY", "Diyarbakir")],
    "ELAZIG": [("EZS", "Elazig")],
    "ERZINCAN": [("ERC", "Erzincan Yildirim Akbulut")],
    "ERZURUM": [("ERZ", "Erzurum")],
    "ESKISEHIR": [("AOE", "Eskisehir Hasan Polatkan")],
    "GAZIANTEP": [("GZT", "Gaziantep Oguzeli")],
    "HAKKARI": [("YKO", "Hakkari Yuksekova Selahaddin Eyyubi")],
    "HATAY": [("HTY", "Hatay")],
    "IGDIR": [("IGD", "Igdir Sehit Bulent Aydin")],
    "ISPARTA": [("ISE", "Isparta Suleyman Demirel")],
    "ISTANBUL": [("IST", "Istanbul"), ("SAW", "Istanbul Sabiha Gokcen")],
    "IZMIR": [("ADB", "Izmir Adnan Menderes")],
    "KARS": [("KSY", "Kars Harakani")],
    "KASTAMONU": [("KFS", "Kastamonu")],
    "KAYSERI": [("ASR", "Kayseri Erkilet")],
    "KOCAELI": [("KCO", "Kocaeli Cengiz Topel")],
    "KONYA": [("KYA", "Konya")],
    "KUTAHYA": [("KZR", "Zafer")],
    "MALATYA": [("MLX", "Malatya Erhac")],
    "MARDIN": [("MQM", "Mardin")],
    "MUGLA": [("DLM", "Dalaman"), ("BJV", "Milas-Bodrum")],
    "MUS": [("MSR", "Mus Sultan Alparslan")],
    "NEVSEHIR": [("NAV", "Nevsehir Kapadokya")],
    "ORDU": [("OGU", "Ordu-Giresun")],
    "RIZE": [("RZV", "Rize-Artvin")],
    "SAMSUN": [("SZF", "Samsun Carsamba")],
    "SANLIURFA": [("GNY", "Sanliurfa GAP")],
    "SIIRT": [("SXZ", "Siirt")],
    "SINOP": [("NOP", "Sinop")],
    "SIVAS": [("VAS", "Sivas Nuri Demirag")],
    "SIRNAK": [("NKT", "Sirnak Serafettin Elci")],
    "TEKIRDAG": [("TEQ", "Tekirdag Corlu")],
    "TOKAT": [("TJK", "Tokat")],
    "TRABZON": [("TZX", "Trabzon")],
    "VAN": [("VAN", "Van Ferit Melen")],
    "ZONGULDAK": [("ONQ", "Zonguldak Caycuma")],
}

NO_AIRPORT_CITIES = {
    "AFYONKARAHISAR", "AKSARAY", "ARDAHAN", "ARTVIN", "AYDIN", "BARTIN",
    "BAYBURT", "BILECIK", "BITLIS", "BOLU", "BURDUR", "CANKIRI", "CORUM",
    "DUZCE", "EDIRNE", "GIRESUN", "GUMUSHANE", "KARAMAN", "KIRIKKALE",
    "KIRKLARELI", "KIRSEHIR", "KILIS", "MANISA", "MERSIN", "NIGDE",
    "OSMANIYE", "SAKARYA", "TUNCELI", "USAK", "YALOVA", "YOZGAT",
}

AIRPORT_LOOKUP = {code: (name, city) for city, items in CITY_AIRPORTS.items() for code, name in items}


CLOSED = [
    ("NOTAM T-07",39.45,33.10,42),
    ("Ege Tatbikat",38.65,26.85,34),
    ("Doğu Tampon",38.70,41.20,48),
]

# 3 boyutlu, zamanlı kısıtlı sahalar (CLOSED ile aynı merkezler; dikey limit ve aktiflik eklendi)
from datetime import time as _dtime
ZONES = [
    Zone("NOTAM T-07", 39.45, 33.10, 42, floor_ft=0, ceiling_ft=25_000, kind="NOTAM"),
    Zone("Ege Tatbikat", 38.65, 26.85, 34, floor_ft=0, ceiling_ft=99_999, kind="MILITARY",
         active_from=_dtime(6, 0), active_to=_dtime(20, 0)),
    Zone("Doğu Tampon", 38.70, 41.20, 48, floor_ft=0, ceiling_ft=99_999, kind="DANGER"),
]

BIRD_ROUTES = [
    ("Kuzey-Güney Göç",[(41.45,28.6),(40.1,30.1),(38.8,31.8),(37.2,32.0),(36.35,31.0)]),
    ("Doğu Anadolu Göç",[(40.9,39.8),(39.8,38.4),(38.5,37.6),(37.8,36.8)]),
]

TRANSLATIONS = {
    "TR":"GÖKVATAN veri ağı hazır. Uçak yaklaştığında sesli ikaz verilir.",
    "EN":"GOKVATAN data net ready. Aircraft proximity triggers audio alert.",
    "DE":"GOKVATAN Datennetz bereit. Nahe Flugzeuge lösen Tonalarm aus.",
    "FR":"Réseau GOKVATAN prêt. Une alerte sonore signale le trafic proche.",
    "AR":"شبكة GOKVATAN جاهزة. يتم تشغيل تنبيه صوتي عند اقتراب الطائرات.",
    "RU":"Сеть GOKVATAN готова. При сближении воздушных судов звучит сигнал.",
}

# ---------------------------------------------------------------------------
@dataclass
class Model:
    name:str; category:str; manufacturer:str; mtype:str
    fuel_kgh:int; speed_kt:int; alt_ft:int; range_nm:int
    source:str="tahmini"

    @classmethod
    def from_dict(cls,d):
        return cls(d["name"],d["category"],d.get("manufacturer",""),
                   d.get("type",""),d.get("fuel_kgh",0),d.get("cruise_speed_kt",0),
                   d.get("max_altitude_ft",0),d.get("range_nm",0),d.get("fuel_source","tahmini"))
    def to_dict(self):
        return {"name":self.name,"category":self.category,"manufacturer":self.manufacturer,
                "type":self.mtype,"fuel_kgh":self.fuel_kgh,"cruise_speed_kt":self.speed_kt,
                "max_altitude_ft":self.alt_ft,"range_nm":self.range_nm,"fuel_source":self.source}

@dataclass
class Flight:
    ident:str; kind:str; model:str; callsign:str
    lat:float; lon:float; heading:float; speed:int; altitude:int
    origin:str; dest:str; route:list
    start_time:float=field(default_factory=time.time)
    dist_nm:float=0.0; fuel_kg:float=0.0
    status:str="ACTIVE"
    incident:str=""
    completed_at:float=0.0
    last_report:str=""

    @classmethod
    def from_dict(cls,d):
        f = cls(d["ident"],d["kind"],d["model"],d["callsign"],
                   d["initial_lat"],d["initial_lon"],d["initial_heading"],0,
                   d["initial_altitude"],d["origin"],d["dest"],
                   [tuple(p) for p in d["route"]])
        f.status = d.get("status", "ACTIVE")
        f.incident = d.get("incident", "")
        f.completed_at = d.get("completed_at", 0.0)
        f.last_report = d.get("last_report", "")
        return f
    def to_dict(self):
        return {"ident":self.ident,"kind":self.kind,"model":self.model,"callsign":self.callsign,
                "origin":self.origin,"dest":self.dest,"route":[list(p) for p in self.route],
                "initial_lat":self.lat,"initial_lon":self.lon,
                "initial_heading":self.heading,"initial_altitude":self.altitude,
                "status":self.status,"incident":self.incident,
                "completed_at":self.completed_at,"last_report":self.last_report}

# ---------------------------------------------------------------------------
BUILTIN_MODELS = [
    {"name":"TAI HÜRJET","category":"military","manufacturer":"TAI","type":"Jet Eğitim","fuel_kgh":1500,"cruise_speed_kt":420,"max_altitude_ft":45000,"range_nm":1200,"fuel_source":"TAI tahmini"},
    {"name":"Bayraktar KIZILELMA","category":"military","manufacturer":"Baykar","type":"İnsansız Savaş","fuel_kgh":650,"cruise_speed_kt":310,"max_altitude_ft":35000,"range_nm":900,"fuel_source":"Baykar tahmini"},
    {"name":"Bayraktar AKINCI","category":"military","manufacturer":"Baykar","type":"MALE İHA","fuel_kgh":150,"cruise_speed_kt":180,"max_altitude_ft":40000,"range_nm":7500,"fuel_source":"Baykar yayın"},
    {"name":"TAI ANKA-S","category":"military","manufacturer":"TAI","type":"MALE İHA","fuel_kgh":75,"cruise_speed_kt":150,"max_altitude_ft":30000,"range_nm":4000,"fuel_source":"TAI tahmini"},
    {"name":"TAI AKSUNGUR","category":"military","manufacturer":"TAI","type":"Ağır İHA","fuel_kgh":120,"cruise_speed_kt":210,"max_altitude_ft":40000,"range_nm":6000,"fuel_source":"TAI tahmini"},
    {"name":"Airbus A321neo","category":"passenger","manufacturer":"Airbus","type":"Dar Gövde Yolcu","fuel_kgh":2810,"cruise_speed_kt":450,"max_altitude_ft":39800,"range_nm":4000,"fuel_source":"Airbus yayın"},
    {"name":"Boeing 737-8","category":"passenger","manufacturer":"Boeing","type":"Dar Gövde Yolcu","fuel_kgh":2500,"cruise_speed_kt":453,"max_altitude_ft":41000,"range_nm":3550,"fuel_source":"Boeing yayın"},
    {"name":"Airbus A320","category":"passenger","manufacturer":"Airbus","type":"Dar Gövde Yolcu","fuel_kgh":2500,"cruise_speed_kt":447,"max_altitude_ft":39800,"range_nm":3300,"fuel_source":"Airbus yayın"},
    {"name":"Airbus A330F","category":"cargo","manufacturer":"Airbus","type":"Geniş Gövde Kargo","fuel_kgh":6000,"cruise_speed_kt":470,"max_altitude_ft":40000,"range_nm":4000,"fuel_source":"Kargo tahmini"},
    {"name":"ATR 72F","category":"cargo","manufacturer":"ATR","type":"Turboprop Kargo","fuel_kgh":762,"cruise_speed_kt":270,"max_altitude_ft":25000,"range_nm":825,"fuel_source":"ATR yayın"},
    {"name":"Kiralık tur uçağı","category":"civil","manufacturer":"Çeşitli","type":"Hafif Uçak","fuel_kgh":55,"cruise_speed_kt":120,"max_altitude_ft":12000,"range_nm":600,"fuel_source":"tahmini"},
    {"name":"HÜRKUŞ eğitim","category":"civil","manufacturer":"TAI","type":"Temel Eğitim","fuel_kgh":170,"cruise_speed_kt":185,"max_altitude_ft":25000,"range_nm":950,"fuel_source":"TAI tahmini"},
    {"name":"GÖKBEY sivil demo","category":"civil","manufacturer":"TAI","type":"Helikopter","fuel_kgh":260,"cruise_speed_kt":130,"max_altitude_ft":20000,"range_nm":400,"fuel_source":"tahmini"},
]

BUILTIN_FLIGHTS = [
    {"ident":"GV-101","kind":"military","model":"TAI HÜRJET","callsign":"TURAF 101","origin":"ESB","dest":"IST","route":[[40.128,32.995],[40.45,31.4],[41.0,29.2],[41.275,28.752]],"initial_lat":39.83,"initial_lon":32.72,"initial_heading":278,"initial_altitude":28000},
    {"ident":"GV-217","kind":"military","model":"Bayraktar KIZILELMA","callsign":"AKINCI 27","origin":"BZI","dest":"ESB","route":[[39.62,27.93],[40.0,29.4],[40.128,32.995]],"initial_lat":40.15,"initial_lon":27.95,"initial_heading":85,"initial_altitude":24000},
    {"ident":"GV-330","kind":"military","model":"Bayraktar AKINCI","callsign":"MAVI 30","origin":"KYA","dest":"DIY","route":[[37.98,32.56],[38.6,36.2],[37.894,40.201]],"initial_lat":38.9,"initial_lon":35.1,"initial_heading":122,"initial_altitude":21000},
    {"ident":"GV-404","kind":"military","model":"TAI ANKA-S","callsign":"GÖKBEY 4","origin":"ERZ","dest":"ESB","route":[[39.956,41.17],[39.2,39.3],[40.128,32.995]],"initial_lat":39.2,"initial_lon":40.0,"initial_heading":307,"initial_altitude":19000},
    {"ident":"TK-1846","kind":"passenger","model":"Airbus A321neo","callsign":"TURKISH 1846","origin":"ADB","dest":"IST","route":[[38.292,27.157],[39.2,28.2],[40.4,29.0],[41.275,28.752]],"initial_lat":38.6,"initial_lon":29.4,"initial_heading":28,"initial_altitude":33000},
    {"ident":"VF-612","kind":"passenger","model":"Boeing 737-8","callsign":"ANADOLU 612","origin":"AYT","dest":"ADB","route":[[36.899,30.801],[37.3,30.2],[38.292,27.157]],"initial_lat":37.42,"initial_lon":31.4,"initial_heading":246,"initial_altitude":35000},
    {"ident":"XC-908","kind":"passenger","model":"Airbus A320","callsign":"SUN 908","origin":"ESB","dest":"TZX","route":[[40.128,32.995],[40.3,35.6],[40.995,39.79]],"initial_lat":39.8,"initial_lon":37.6,"initial_heading":96,"initial_altitude":31000},
    {"ident":"MNG-72","kind":"cargo","model":"Airbus A330F","callsign":"MNG CARGO 72","origin":"IST","dest":"ERZ","route":[[41.275,28.752],[40.9,33.0],[39.956,41.17]],"initial_lat":41.3,"initial_lon":30.9,"initial_heading":111,"initial_altitude":32000},
    {"ident":"PTT-18","kind":"cargo","model":"ATR 72F","callsign":"POSTA 18","origin":"AYT","dest":"DIY","route":[[36.899,30.801],[37.3,35.4],[37.894,40.201]],"initial_lat":37.9,"initial_lon":34.2,"initial_heading":72,"initial_altitude":19000},
    {"ident":"GVK-55","kind":"cargo","model":"TAI AKSUNGUR","callsign":"LOJISTIK 55","origin":"ADB","dest":"ESB","route":[[38.292,27.157],[39.0,29.4],[40.128,32.995]],"initial_lat":39.65,"initial_lon":30.4,"initial_heading":130,"initial_altitude":22000},
    {"ident":"TR-204","kind":"civil","model":"Kiralık tur uçağı","callsign":"TUR 204","origin":"DLM","dest":"DLM","route":[[36.713,28.792],[36.62,29.15],[36.86,29.28],[36.713,28.792]],"initial_lat":36.78,"initial_lon":29.05,"initial_heading":160,"initial_altitude":6500},
    {"ident":"HVK-09","kind":"civil","model":"HÜRKUŞ eğitim","callsign":"OKUL 09","origin":"ESB","dest":"ESB","route":[[40.128,32.995],[40.45,32.5],[39.9,32.1],[40.128,32.995]],"initial_lat":39.95,"initial_lon":32.58,"initial_heading":25,"initial_altitude":9000},
    # TCAS/STCA eğitim senaryosu: aynı seviyede (FL330) karşılıklı iki uçak — ATC hatası simülasyonu
    {"ident":"SIM-01","kind":"passenger","model":"Airbus A320","callsign":"EGITIM 01","origin":"ESB","dest":"ADB","route":[[40.128,32.995],[38.292,27.157]],"initial_lat":39.392,"initial_lon":30.506,"initial_heading":248,"initial_altitude":33000},
    {"ident":"SIM-02","kind":"passenger","model":"Boeing 737-8","callsign":"EGITIM 02","origin":"ADB","dest":"ESB","route":[[38.292,27.157],[40.128,32.995]],"initial_lat":39.099,"initial_lon":29.572,"initial_heading":68,"initial_altitude":33000},
    {"ident":"GBY-12","kind":"civil","model":"GÖKBEY sivil demo","callsign":"DEMO 12","origin":"SAW","dest":"IST","route":[[40.899,29.309],[41.1,29.25],[41.275,28.752]],"initial_lat":41.0,"initial_lon":29.62,"initial_heading":305,"initial_altitude":4500},
]
BUILTIN_FLIGHT_IDS = {d["ident"] for d in BUILTIN_FLIGHTS}

# ---------------------------------------------------------------------------
def clamp(v,lo,hi): return max(lo,min(hi,v))

def ll2w(lat,lon,z):
    lat=clamp(lat,-85.05112878,85.05112878)
    s=TILE_SIZE*(2**z)
    x=(lon+180)/360*s
    sl=math.sin(math.radians(lat))
    y=(0.5-math.log((1+sl)/(1-sl))/(4*math.pi))*s
    return x,y

def w2ll(x,y,z):
    s=TILE_SIZE*(2**z)
    lon=x/s*360-180
    n=math.pi-2*math.pi*y/s
    lat=math.degrees(math.atan(math.sinh(n)))
    return lat,lon

def bearing(a,b):
    la,lb=math.radians(a[0]),math.radians(b[0])
    dl=math.radians(b[1]-a[1])
    y=math.sin(dl)*math.cos(lb)
    x=math.cos(la)*math.sin(lb)-math.sin(la)*math.cos(lb)*math.cos(dl)
    return (math.degrees(math.atan2(y,x))+360)%360

def hav_nm(a,b):
    la,lo=map(math.radians,a)
    lb,lp=map(math.radians,b)
    h=math.sin((lb-la)/2)**2+math.cos(la)*math.cos(lb)*math.sin((lp-lo)/2)**2
    return 2*EARTH_R*math.asin(math.sqrt(h))/NM

def _norm_place(value: str) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    return value.strip().translate(table).upper()

def airport_validation_message(value: str) -> Optional[str]:
    raw = value.strip()
    if not raw:
        return "Kalkis ve varis alani bos birakilamaz."
    code = raw.upper()
    if code in AIRPORT_LOOKUP:
        return None
    city = _norm_place(raw)
    if city in CITY_AIRPORTS:
        choices = ", ".join(f"{c} ({n})" for c, n in CITY_AIRPORTS[city])
        return f"{raw} sehri icin IATA kodu girin: {choices}"
    if city in NO_AIRPORT_CITIES:
        return f"{raw} sehrinde aktif tarifeli havalimani yok. En yakin havalimanini IATA kodu ile secin."
    return f"{raw} havalimani/ sehir kaydi dogrulanamadi. Lutfen IATA kodu girin."

class OperationLog:
    def __init__(self, path: Path = OP_LOG_FILE):
        self.path = path

    def write(self, flight_id: str, action: str, details: Optional[dict] = None) -> None:
        rec = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "flight_id": flight_id,
            "action": action,
            "details": details or {},
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def tail(self, limit: int = 80) -> list[dict]:
        if not self.path.exists():
            return []
        rows = self.path.read_text("utf-8", errors="ignore").splitlines()[-limit:]
        out = []
        for row in rows:
            try:
                out.append(json.loads(row))
            except Exception:
                pass
        return out

class PrintDispatcher:
    def __init__(self, log_path: Path = PRINT_LOG_FILE):
        self.log_path = log_path

    def print_pdf(self, pdf_path: Path, flight_id: str) -> tuple[bool, str]:
        ts  = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        ok  = False
        msg = ""

        if not IS_WINDOWS:
            # Linux: lp komutu ile varsayılan yazıcıya gönder
            try:
                import subprocess
                result = subprocess.run(
                    ["lp", "-o", "ColorModel=Gray", str(pdf_path)],
                    capture_output=True, timeout=10
                )
                ok  = result.returncode == 0
                msg = f"{ts} | {flight_id} | {'OK' if ok else 'FAIL'} | lp | {pdf_path.name}"
            except Exception as ex:
                msg = f"{ts} | {flight_id} | HATA | {ex} | {pdf_path.name}"
        else:
            # Windows — 3 yöntem dene, ilk başarılı olanda dur
            # Yöntem 1: win32print (pip install pywin32) — renksiz kopyaya izin verir
            try:
                import win32print, win32api
                printer = win32print.GetDefaultPrinter()
                # SumatraPDF varsa komut satırından renksiz yazdır
                import shutil
                sumatra = shutil.which("SumatraPDF") or shutil.which("SumatraPDF.exe")
                if sumatra:
                    import subprocess
                    subprocess.Popen([
                        sumatra, "-print-to", printer,
                        "-print-settings", "color=bw",
                        str(pdf_path)
                    ])
                    msg = f"{ts} | {flight_id} | OK | SumatraPDF->'{printer}' | {pdf_path.name}"
                else:
                    # win32api ShellExecute print fiili
                    win32api.ShellExecute(
                        0, "print", str(pdf_path),
                        f'/p /h "{printer}"', ".", 0
                    )
                    msg = f"{ts} | {flight_id} | OK | ShellExecute->'{printer}' | {pdf_path.name}"
                ok = True
            except ImportError:
                # Yöntem 2: os.startfile("print") — Windows yerleşik
                try:
                    import os
                    os.startfile(str(pdf_path), "print")  # type: ignore
                    msg = f"{ts} | {flight_id} | OK | os.startfile | {pdf_path.name}"
                    ok  = True
                except Exception as ex2:
                    msg = f"{ts} | {flight_id} | HATA | {ex2} | {pdf_path.name}"
            except Exception as ex:
                msg = f"{ts} | {flight_id} | HATA | {ex} | {pdf_path.name}"

        # Log yaz
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(msg + "\n")
        except Exception:
            pass

        return ok, msg

# ---------------------------------------------------------------------------
class DataMgr:
    MF = CONFIG_DIR/"models.json"
    FF = CONFIG_DIR/"flights.json"
    CF = CONFIG_DIR/"company.json"

    DEFAULT_COMPANY = {
        "name": "",
        "slogan": "",
        "address": "",
        "phone": "",
        "email": "",
        "tax_office": "",
        "tax_no": "",
        "website": "",
    }

    def __init__(self):
        self.models:dict[str,Model]={}
        self.flights:list[Flight]=[]
        self.company:dict = dict(self.DEFAULT_COMPANY)
        self._load()

    def _load(self):
        # Modeller
        if self.MF.exists():
            raw=json.loads(self.MF.read_text("utf-8"))
            for d in raw.get("models",[]):
                m=Model.from_dict(d); self.models[m.name]=m
        else:
            for d in BUILTIN_MODELS:
                m=Model.from_dict(d); self.models[m.name]=m
            self._save_models()
        # Uçuşlar
        if self.FF.exists():
            raw=json.loads(self.FF.read_text("utf-8"))
            for d in raw.get("flights",[]):
                f=Flight.from_dict(d)
                m=self.models.get(f.model)
                if m: f.speed=m.speed_kt
                self.flights.append(f)
        else:
            for d in BUILTIN_FLIGHTS:
                f=Flight.from_dict(d)
                m=self.models.get(f.model)
                if m: f.speed=m.speed_kt
                self.flights.append(f)
            self._save_flights()
        # Şirket bilgileri
        if self.CF.exists():
            try:
                raw = json.loads(self.CF.read_text("utf-8"))
                self.company.update(raw)
            except Exception:
                pass
        else:
            self._save_company()

    def _save_models(self):
        self.MF.write_text(json.dumps({"models":[m.to_dict() for m in self.models.values()]},
                           ensure_ascii=False,indent=2),"utf-8")
    def _save_flights(self):
        self.FF.write_text(json.dumps({"flights":[f.to_dict() for f in self.flights]},
                           ensure_ascii=False,indent=2),"utf-8")
    def _save_company(self):
        self.CF.write_text(json.dumps(self.company, ensure_ascii=False, indent=2), "utf-8")

    def save(self): self._save_models(); self._save_flights()
    def add(self,f:Flight): self.flights.append(f); self._save_flights()
    def remove(self,ident:str): self.flights=[x for x in self.flights if x.ident!=ident]; self._save_flights()
    def update(self,f:Flight):
        for i,x in enumerate(self.flights):
            if x.ident==f.ident: self.flights[i]=f; break
        self._save_flights()
    def get_model(self,name:str)->Optional[Model]: return self.models.get(name)
    def update_company(self, data: dict) -> None:
        self.company.update(data)
        self._save_company()

# ---------------------------------------------------------------------------
class Sound:
    """Radar ses motoru.
    pygame: yumuşak, fade in/out'lu ve frekans kaymalı uzun radar tonu (öncelikli).
    winsound: pygame yoksa Windows'un yerleşik sert bip sesi (yedek).
    Hiçbiri yoksa: sessiz çalışır, uygulama çökmez.

    Tüm sesler TEK arka plan thread'inde sırayla çalınır; üst üste binen
    çağrılar UI'da kasma/donma yaratmaz."""

    SR = 44100

    def __init__(self):
        self.engine = "pygame" if PYGAME_OK else ("winsound" if WINSOUND_OK else "none")
        self.on = self.engine != "none"
        self._queue: "list[tuple[str,dict]]" = []
        self._lock = threading.Lock()
        self._worker_running = False

    # --- Yumuşak, frekans kaymalı radar tonu (fade in/out + hafif chirp) ---
    def _tone_buf(self, freq: float, duration_ms: int, vol: float = 0.35,
                  chirp: float = 0.0) -> bytes:
        """chirp>0: ton süresince frekans yükselir (radar 'ping' hissi).
        Kenarlarda yumuşak fade-in/out ile tıklama/çıtırtı önlenir."""
        n = int(self.SR * duration_ms / 1000)
        buf = bytearray(n * 2)
        fade_n = max(1, min(n // 3, int(self.SR * 0.012)))  # ~12ms yumuşak geçiş
        phase = 0.0
        for i in range(n):
            f_now = freq + chirp * (i / n)
            phase += 2 * math.pi * f_now / self.SR
            env = 1.0
            if i < fade_n:
                env = i / fade_n
            elif i > n - fade_n:
                env = (n - i) / fade_n
            v = max(-32768, min(32767, int(32767 * vol * env * math.sin(phase))))
            buf[2*i]   = v & 0xFF
            buf[2*i+1] = (v >> 8) & 0xFF
        return bytes(buf)

    def _play_now(self, kind: str, p: dict) -> None:
        try:
            if self.engine == "pygame":
                buf = self._tone_buf(p["freq"], p["ms"], p.get("vol", 0.35), p.get("chirp", 0.0))
                pygame.mixer.Sound(buffer=buf).play()
                time.sleep(p["ms"] / 1000)
            elif self.engine == "winsound":
                winsound.Beep(int(p["freq"]), int(p["ms"]))
        except Exception:
            pass

    def _worker(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._worker_running = False
                    return
                kind, p = self._queue.pop(0)
                if len(self._queue) > 6:
                    self._queue = self._queue[-2:]
            self._play_now(kind, p)

    def _enqueue(self, freq: float, ms: int, vol: float = 0.35, chirp: float = 0.0) -> None:
        if not self.on:
            return
        with self._lock:
            self._queue.append(("tone", {"freq": freq, "ms": ms, "vol": vol, "chirp": chirp}))
            if not self._worker_running:
                self._worker_running = True
                threading.Thread(target=self._worker, daemon=True).start()

    def sweep(self) -> None:
        """Radar süpürme sesi — yumuşak, kısa, hafif yükselen ton."""
        self._enqueue(560, 160, vol=0.22, chirp=120)

    def alert(self) -> None:
        """Yakınlık uyarısı — iki uzun, yumuşak ping (sert bip değil)."""
        self._enqueue(660, 220, vol=0.4, chirp=80)
        self._enqueue(880, 260, vol=0.4, chirp=100)


# ---------------------------------------------------------------------------
class LogoLoader:
    """Firma logosunu config veya uygulama klasöründen bulup yükler.
    Desteklenen dosya adları:
        Gökvatan_logo.png, GOKVATAN_logo.png, logo.png / .jpg / .jpeg
    Logo bulunamazsa None döner; uygulama varsayılan rozetle çalışmaya devam eder."""

    CANDIDATES = [
        "Gökvatan_logo.png", "GÖKVATAN_logo.png",
        "GOKVATAN_logo.png", "GOKVATAN_logo.jpg", "GOKVATAN_logo.jpeg",
        "gokvatan_logo.png", "gokvatan_logo.jpg", "gokvatan_logo.jpeg",
        "logo.png", "logo.jpg",
    ]

    def __init__(self):
        self._cache: dict[int, ImageTk.PhotoImage] = {}
        self._path = self._find()
        self._pil_img: Optional[Image.Image] = None
        if self._path:
            try:
                self._pil_img = Image.open(self._path).convert("RGBA")
            except Exception:
                self._pil_img = None

    def _find(self) -> Optional[Path]:
        for folder in (CONFIG_DIR, APP_DIR):
            for name in self.CANDIDATES:
                p = folder / name
                if p.exists():
                    return p
        return None

    @property
    def available(self) -> bool:
        return self._pil_img is not None

    def get(self, size: int) -> Optional["ImageTk.PhotoImage"]:
        """Verilen kare boyuta (px) sığdırılmış, oranı korunmuş PhotoImage döner."""
        if not self._pil_img:
            return None
        if size in self._cache:
            return self._cache[size]
        img = self._pil_img.copy()
        img.thumbnail((size, size), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
        self._cache[size] = photo
        return photo


# ---------------------------------------------------------------------------
class Tiles:
    URL="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    UA ="GOKVATAN-Radar/3.0"
    def __init__(self):
        self._mem={}
        img=Image.new("RGB",(TILE_SIZE,TILE_SIZE),"#b9e4ff")
        d=ImageDraw.Draw(img)
        for i in range(0,TILE_SIZE,32):
            d.line([(0,i),(TILE_SIZE,i)],fill="#a6d8f5")
            d.line([(i,0),(i,TILE_SIZE)],fill="#a6d8f5")
        d.text((16,112),"OSM...",fill="#31769d")
        self._ph=img

    def get(self,z,x,y):
        mt=2**z
        if y<0 or y>=mt: return self._ph
        x%=mt; k=(z,x,y)
        if k in self._mem: return self._mem[k]
        p=CACHE_DIR/str(z)/str(x)/f"{y}.png"
        if p.exists():
            img=Image.open(p).convert("RGB"); self._mem[k]=img; return img
        try:
            req=urllib.request.Request(self.URL.format(z=z,x=x,y=y),headers={"User-Agent":self.UA})
            with urllib.request.urlopen(req,timeout=4) as r: data=r.read()
            p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data)
            img=Image.open(io.BytesIO(data)).convert("RGB")
        except: img=self._ph.copy()
        self._mem[k]=img; return img

# ---------------------------------------------------------------------------
class RoutePlanner:
    """Havacılık rota önerici (v4.0).

    v3.3 OSRM'nin 'driving' (kara yolu) profilini kullanıyordu — uçaklara
    otoyol güzergâhı öneriliyordu. Artık:
      * avionics.routing.AviationRouter: A* + görüş hattı yumuşatma,
        3B/zamanlı NOTAM sahalarından tamponlu kaçınma, kuş koridoru cezası
      * Open-Meteo'dan seyir seviyesine uygun basınç seviyesinde (250/300/500/700 hPa)
        yüksek irtifa rüzgarı — anahtarsız, ücretsiz
    İnternet yoksa rüzgarsız hesaplar; uygulama asla çökmez."""

    METEO_URL = "https://api.open-meteo.com/v1/forecast"
    TIMEOUT   = 6

    def __init__(self, zones: list, bird_routes: list):
        self._zones = [z if isinstance(z, Zone) else Zone.from_tuple(z) for z in zones]
        self._birds = bird_routes
        self.router = AviationRouter(self._zones, bird_routes)

    @staticmethod
    def pressure_level(alt_ft: float) -> int:
        if alt_ft >= 32_000: return 250
        if alt_ft >= 24_000: return 300
        if alt_ft >= 14_000: return 500
        if alt_ft >= 7_000:  return 700
        return 850

    def fetch_winds_aloft(self, lat: float, lon: float, alt_ft: float) -> tuple[float, float]:
        """(rüzgar yönü °, hız kt) — seyir irtifasındaki basınç seviyesi için."""
        lvl = self.pressure_level(alt_ft)
        url = (f"{self.METEO_URL}?latitude={lat:.2f}&longitude={lon:.2f}"
               f"&hourly=wind_speed_{lvl}hPa,wind_direction_{lvl}hPa&forecast_hours=1&wind_speed_unit=kn")
        req = urllib.request.Request(url, headers={"User-Agent": "GOKVATAN-RoutePlanner/4.0"})
        with urllib.request.urlopen(req, timeout=self.TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
        h = data.get("hourly", {})
        return float(h[f"wind_direction_{lvl}hPa"][0]), float(h[f"wind_speed_{lvl}hPa"][0])

    def suggest(self, start: tuple, end: tuple, alt_ft: float = 30_000, tas_kt: float = 450) -> list[dict]:
        """En fazla 3 rota önerisi (en yüksek güven skoru ilk sırada)."""
        mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        try:
            wdir, wkt = self.fetch_winds_aloft(mid[0], mid[1], alt_ft)
            source = f"GÖKVATAN A* + Open-Meteo {self.pressure_level(alt_ft)} hPa rüzgarı"
        except Exception:
            wdir, wkt = 0.0, 0.0
            source = "GÖKVATAN A* (rüzgar verisi alınamadı)"
        opts = self.router.suggest(start, end, alt_ft, tas_kt, wdir, wkt)
        return [o.to_legacy(wkt, source) for o in opts]

# ---------------------------------------------------------------------------
class PDF:
    """
    GOKVATAN PDF Report Engine
    - DejaVuSans TTF font embedded (Turkish chars: no broken squares)
    - Grayscale print (no color backgrounds, printer-friendly)
    - Unique style names per call (no duplicate-style crash)
    - Full flight data: platform, metrics, waypoints, events, signature
    - Auto-prints to default printer after save
    """

    _counter: int = 0
    _font_ok: bool = False
    _fn:  str = "Helvetica"
    _fnb: str = "Helvetica-Bold"

    # Font arama sırası: Windows → Linux → macOS
    _FONTS: list[tuple[str,str]] = [
        (r"C:\Windows\Fonts\DejaVuSans.ttf",     r"C:\Windows\Fonts\DejaVuSans-Bold.ttf"),
        (r"C:\Windows\Fonts\arial.ttf",          r"C:\Windows\Fonts\arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ]

    @classmethod
    def _uid(cls) -> str:
        cls._counter += 1
        return f"GV{cls._counter}"

    @classmethod
    def _init_fonts(cls) -> None:
        if cls._font_ok:
            return
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            from pathlib import Path as _P
            for reg, bold in cls._FONTS:
                if not _P(reg).exists():
                    continue
                pdfmetrics.registerFont(TTFont("GVF", reg))
                cls._fn = "GVF"
                if bold and _P(bold).exists():
                    pdfmetrics.registerFont(TTFont("GVF-B", bold))
                    cls._fnb = "GVF-B"
                else:
                    cls._fnb = "GVF"
                cls._font_ok = True
                return
        except Exception:
            pass
        cls._font_ok = True  # fallback Helvetica

    @classmethod
    def _safe(cls, text: str) -> str:
        """Helvetica fallback durumunda Türkçe karakterleri ASCII'ye çevirir."""
        if cls._fn != "Helvetica":
            return str(text)
        return str(text).translate(str.maketrans(
            "çğışöüÇĞIŞÖÜâêîôûÂÊÎÔÛ",
            "cgisouCGISOU" + "aeiouAEIOU"
        ))

    def make(self,
             f: "Flight",
             m: "Optional[Model]",
             company: "Optional[dict]" = None,
             operation: "Optional[dict]" = None) -> Path:

        if not RL_OK:
            raise RuntimeError(
                "reportlab not installed.\n"
                "Run: pip install reportlab"
            )

        self._init_fonts()
        company = company or {}
        op = operation or {}

        # ── Dosya ──────────────────────────────────────────────────────────
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        try:
            _t = REPORT_DIR / ".wtest"; _t.write_text("x"); _t.unlink()
        except Exception as ex:
            raise RuntimeError(f"Cannot write to report folder ({REPORT_DIR}): {ex}")

        ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = REPORT_DIR / f"GOKVATAN_{f.ident}_{ts}.pdf"

        doc = SimpleDocTemplate(str(out), pagesize=A4,
            leftMargin=1.8*cm, rightMargin=1.8*cm,
            topMargin=1.8*cm,  bottomMargin=1.8*cm)

        sty = getSampleStyleSheet()
        st: list = []
        fn  = self._fn
        fnb = self._fnb
        S   = self._safe
        uid = self._uid

        BLK = RC.black
        GRY = RC.HexColor("#333333")
        LGT = RC.HexColor("#777777")

        def H(text: str, size: int = 13) -> Paragraph:
            return Paragraph(S(text), ParagraphStyle(
                uid(), fontName=fnb, fontSize=size,
                textColor=BLK, spaceAfter=3, spaceBefore=5))

        def N(text: str, size: int = 9, color=GRY) -> Paragraph:
            return Paragraph(S(text), ParagraphStyle(
                uid(), fontName=fn, fontSize=size,
                textColor=color, spaceAfter=2))

        def HR(t: float = 0.8) -> HRFlowable:
            return HRFlowable(width="100%", thickness=t,
                              color=RC.HexColor("#aaaaaa"))

        def tbl(data: list, cw: list, hdr: bool = True) -> Table:
            rows = [[S(str(c)) for c in row] for row in data]
            t = Table(rows, colWidths=cw)
            s = [
                ("FONTNAME",      (0,0),(-1,-1), fn),
                ("FONTSIZE",      (0,0),(-1,-1), 8),
                ("GRID",          (0,0),(-1,-1), 0.3, RC.HexColor("#999999")),
                ("ROWBACKGROUNDS",(0,0),(-1,-1), [RC.HexColor("#f2f2f2"), RC.white]),
                ("BOTTOMPADDING", (0,0),(-1,-1), 4),
                ("TOPPADDING",    (0,0),(-1,-1), 4),
                ("LEFTPADDING",   (0,0),(-1,-1), 5),
                ("VALIGN",        (0,0),(-1,-1), "MIDDLE"),
            ]
            if hdr:
                s += [
                    ("BACKGROUND", (0,0),(-1,0), RC.HexColor("#1a1a1a")),
                    ("TEXTCOLOR",  (0,0),(-1,0), RC.white),
                    ("FONTNAME",   (0,0),(-1,0), fnb),
                ]
            t.setStyle(TableStyle(s)); return t

        # ── Zaman hesapları ────────────────────────────────────────────────
        now_str   = datetime.now().strftime("%d.%m.%Y  %H:%M:%S")
        start_dt  = datetime.fromtimestamp(f.start_time)
        elapsed_s = time.time() - f.start_time
        elapsed_h = elapsed_s / 3600
        fuel_kg   = (m.fuel_kgh if m else 0) * elapsed_h
        dur_str   = f"{int(elapsed_s//3600):02d}h {int((elapsed_s%3600)//60):02d}m"
        dist_km   = f.dist_nm * 1.852

        # ── 1. Firma başlığı ───────────────────────────────────────────────
        co = (company.get("name") or "").strip()
        if co:
            st.append(H(co, 16))
            parts = [x for x in [company.get("slogan",""), company.get("address","")] if x]
            if parts: st.append(N(" | ".join(parts), 8, LGT))
            contacts = [x for x in [
                f"Tel: {company.get('phone','')}"       if company.get("phone")      else "",
                f"Email: {company.get('email','')}"     if company.get("email")      else "",
                f"Web: {company.get('website','')}"     if company.get("website")    else "",
                f"Tax: {company.get('tax_office','')} No:{company.get('tax_no','')}"
                    if company.get("tax_no") else "",
            ] if x]
            if contacts: st.append(N(" | ".join(contacts), 8, LGT))
            st.append(Spacer(1, 0.15*cm))
            st.append(HR(0.4))
            st.append(Spacer(1, 0.1*cm))

        # ── 2. Rapor başlığı ───────────────────────────────────────────────
        st.append(H("GOKVATAN — FLIGHT OPERATION REPORT", 16))
        st.append(HR(1.5))
        st.append(Spacer(1, 0.2*cm))

        # ── 3. Kimlik özeti ────────────────────────────────────────────────
        st.append(tbl(
            [["Report Date","Flight ID","Callsign","Origin","Destination","Status"],
             [now_str, f.ident, f.callsign, f.origin, f.dest,
              f.status if hasattr(f,"status") else "ACTIVE"]],
            [4.2*cm, 2.5*cm, 3.0*cm, 2.5*cm, 2.5*cm, 2.3*cm]))
        st.append(Spacer(1, 0.3*cm))

        # ── 4. Operasyon durumu (varsa) ────────────────────────────────────
        if op:
            st.append(H("OPERATION STATUS", 11))
            st.append(tbl(
                [["Incident","Severity","Delay (min)","Landing","Transfer","Resolution"],
                 [op.get("incident_type","Normal"),
                  op.get("severity","INFO"),
                  str(op.get("delay_min",0)),
                  op.get("landing_site", f.dest),
                  op.get("transfer_mode","N/A"),
                  op.get("resolution","Completed")]],
                [3.5*cm, 2.5*cm, 2.2*cm, 2.5*cm, 2.5*cm, 4.0*cm]))

            # Notlar
            for k in ("cause","passenger_action","captain_note","ops_note"):
                v = op.get(k,"").strip()
                if v: st.append(N(f"  - {v}", 8, GRY))

            # Olay zaman çizelgesi
            timeline = op.get("timeline") or []
            if timeline:
                st.append(Spacer(1, 0.15*cm))
                st.append(H("Event Timeline", 10))
                st.append(tbl([["Time","Record"]] + [[r[0],r[1]] for r in timeline],
                               [3.0*cm, 14.0*cm]))
            st.append(Spacer(1, 0.3*cm))

        # ── 5. Platform ────────────────────────────────────────────────────
        st.append(H("AIRCRAFT PLATFORM", 11))
        if m:
            st.append(tbl(
                [["Model","Manufacturer","Type","Category",
                  "Cruise Speed","Max Altitude","Range","Fuel Flow"],
                 [m.name, m.manufacturer, m.mtype, MODES.get(m.category, m.category),
                  f"{m.speed_kt} kt", f"{m.alt_ft:,} ft",
                  f"{m.range_nm:,} NM", f"{m.fuel_kgh:,} kg/h"]],
                [3.8*cm, 3.0*cm, 3.0*cm, 2.0*cm,
                 2.2*cm, 2.2*cm, 2.0*cm, 2.2*cm]))
        else:
            st.append(N(f"Model: {S(f.model)} | Category: {MODES.get(f.kind, f.kind)}", 9))
        st.append(Spacer(1, 0.3*cm))

        # ── 6. Uçuş verileri (tam) ─────────────────────────────────────────
        st.append(H("FLIGHT DATA", 11))
        fuel_per_nm = f"{(fuel_kg/f.dist_nm):.1f} kg/NM" if f.dist_nm > 0 else "N/A"
        st.append(tbl(
            [["Parameter", "Value"],
             ["Departure Time",  start_dt.strftime("%d.%m.%Y %H:%M:%S")],
             ["Report Time",     now_str],
             ["Block Time",      dur_str],
             ["Distance Flown",  f"{f.dist_nm:.1f} NM  ({dist_km:.1f} km)"],
             ["Fuel Consumed",   f"{fuel_kg:,.0f} kg  ({fuel_kg/1000:.3f} ton)" if fuel_kg>0 else "N/A"],
             ["Fuel Efficiency", fuel_per_nm],
             ["Last Altitude",   f"{f.altitude:,} ft  ({int(f.altitude*0.3048):,} m)"],
             ["Last Speed",      f"{f.speed} kt  ({int(f.speed*1.852)} km/h)"],
             ["Last Heading",    f"{int(f.heading):03d} deg"],
             ["Waypoints",       str(len(f.route))],
             ["Incident",        S(getattr(f,"incident","None") or "None")],
             ["Last Report",     S(str(getattr(f,"last_report","—")))],
            ],
            [5.5*cm, 11.5*cm], hdr=False))
        st.append(Spacer(1, 0.3*cm))

        # ── 7. Rota waypoint tablosu ───────────────────────────────────────
        st.append(H("ROUTE WAYPOINTS", 11))
        wp_rows = [["#", "Latitude (N)", "Longitude (E)", "Segment NM", "Cumulative NM"]]
        prev = None; cumul = 0.0
        for i, (la, lo) in enumerate(f.route, 1):
            seg = hav_nm(prev, (la, lo)) if prev else 0.0
            cumul += seg
            wp_rows.append([str(i),
                             f"{la:.5f}",
                             f"{lo:.5f}",
                             f"{seg:.1f}" if i > 1 else "—",
                             f"{cumul:.1f}"])
            prev = (la, lo)
        total_nm = cumul
        wp_rows.append(["", "TOTAL", "", f"{total_nm:.1f}", f"{total_nm:.1f}"])
        st.append(tbl(wp_rows, [1.2*cm, 4.0*cm, 4.0*cm, 3.5*cm, 4.3*cm]))
        st.append(Spacer(1, 0.4*cm))

        # ── 8. İmza alanı ──────────────────────────────────────────────────
        st.append(HR(0.5))
        st.append(Spacer(1, 0.2*cm))
        sig = Table(
            [["Prepared By", "Operations Officer", "Approved By"],
             ["", "", ""],
             ["Name / Signature", "Name / Signature", "Name / Signature"]],
            colWidths=[5.7*cm, 5.7*cm, 5.7*cm])
        sig.setStyle(TableStyle([
            ("FONTNAME",      (0,0),(-1,-1), fn),
            ("FONTNAME",      (0,0),(-1,0),  fnb),
            ("FONTSIZE",      (0,0),(-1,-1), 8),
            ("ALIGN",         (0,0),(-1,-1), "CENTER"),
            ("ROWHEIGHT",     (0,1),(-1,1),  1.1*cm),
            ("GRID",          (0,0),(-1,-1), 0.4, RC.HexColor("#aaaaaa")),
            ("BOTTOMPADDING", (0,0),(-1,-1), 4),
            ("TOPPADDING",    (0,0),(-1,-1), 4),
        ]))
        st.append(sig)
        st.append(Spacer(1, 0.2*cm))

        # ── 9. Alt bilgi ───────────────────────────────────────────────────
        footer = f"GOKVATAN v4.0  |  Auto-generated  |  {now_str}  |  {out.name}"
        if co: footer = f"{S(co)}  |  " + footer
        st.append(N(footer, 7, LGT))

        # ── PDF oluştur ────────────────────────────────────────────────────
        try:
            doc.build(st)
        except Exception as ex:
            raise RuntimeError(
                f"PDF build error: {ex}\n"
                f"Target: {out}\nFolder: {REPORT_DIR}"
            )

        # ── Log ───────────────────────────────────────────────────────────
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            line = (f"[{now_str}] PDF_SAVED | {f.ident} | {f.callsign} | "
                    f"{f.origin}->{f.dest} | {dur_str} | {f.dist_nm:.1f}NM | {out.name}\n")
            (LOG_DIR / "pdf_log.txt").open("a", encoding="utf-8").write(line)
        except Exception:
            pass

        return out

# ---------------------------------------------------------------------------
class AiAssistant(tk.Toplevel):
    """
    GOKVATAN Yapay Zeka Asistani
    ─────────────────────────────
    Uygulama hakkinda sorulari yanıtlar, ucus planlamasi yapar.
    Backend secenekleri (kullanılabilene gore otomatik gececir):
      1. Ollama yerel AI (localhost:11434) — en iyi gizlilik
      2. OpenAI uyumlu herhangi API
      3. Dahili kural motoru (internet/AI gerektirmez)
    """

    BG  = "#071728"; BG2 = "#0d2035"; FG  = "#eaf7ff"
    MUT = "#6a9ab8"; ACC = "#00bfff"; OK  = "#00d084"

    SYSTEM_PROMPT = """You are GOKVATAN Assistant, an expert flight operations AI integrated 
into the GOKVATAN Flight Route Optimization System.

You help users with:
- Flight planning and route optimization
- Understanding airspace restrictions and NOTAMs  
- Fuel calculation and aircraft performance
- Operational procedures (delays, diversions, emergencies)
- Reading and interpreting flight reports
- Turkish aviation regulations and ICAO standards
- Using the GOKVATAN application features

The GOKVATAN system tracks: military (TAI HURJET, Bayraktar KIZILELMA, AKINCI, ANKA-S), 
cargo (Airbus A330F, ATR 72F), passenger (A321neo, B737-8, A320), and civil (training/tour) flights.
Operational areas: Turkey and surrounding region. Airports: IST, SAW, ESB, ADB, AYT, TZX, DIY, ERZ, DLM, GZP.

Always answer in the same language the user writes in (Turkish or English).
Be concise, professional, and technically accurate."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app   = app
        self.title("GOKVATAN AI Asistan")
        self.geometry("700x580")
        self.configure(bg=self.BG)
        self.resizable(True, True)
        self.history: list[dict] = []   # [{role, content}, ...]
        self._build()
        self._check_backend()

    # ── Arayüz ──────────────────────────────────────────────────────────
    def _build(self) -> None:
        # Başlık
        top = tk.Frame(self, bg=self.BG2, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="🤖  GOKVATAN AI Asistan",
                 bg=self.BG2, fg=self.ACC,
                 font=("Segoe UI", 13, "bold")).pack(side="left", padx=14)
        self._status_lbl = tk.Label(top, text="Bağlantı kontrol ediliyor...",
                                    bg=self.BG2, fg=self.MUT,
                                    font=("Segoe UI", 8))
        self._status_lbl.pack(side="right", padx=14)

        # Sohbet alanı
        mid = tk.Frame(self, bg=self.BG); mid.pack(fill="both", expand=True, padx=12, pady=(8,4))
        sb  = tk.Scrollbar(mid)
        self._chat = tk.Text(mid, bg=self.BG2, fg=self.FG,
                             font=("Segoe UI", 10), wrap="word",
                             relief="flat", state="disabled",
                             yscrollcommand=sb.set, padx=10, pady=8)
        sb.config(command=self._chat.yview)
        self._chat.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # Renk etiketleri
        self._chat.tag_config("user",   foreground="#ffdd44", font=("Segoe UI", 10, "bold"))
        self._chat.tag_config("ai",     foreground=self.FG,   font=("Segoe UI", 10))
        self._chat.tag_config("system", foreground=self.MUT,  font=("Segoe UI", 8, "italic"))
        self._chat.tag_config("error",  foreground="#ff6060",  font=("Segoe UI", 9, "italic"))

        # Hızlı sorular
        quick_frame = tk.Frame(self, bg=self.BG); quick_frame.pack(fill="x", padx=12, pady=(0,4))
        tk.Label(quick_frame, text="Hızlı:", bg=self.BG, fg=self.MUT,
                 font=("Segoe UI", 8)).pack(side="left")
        for q in ["Aktif uçuşları anlat", "Kapalı sahaları açıkla",
                  "Yakıt hesabı nasıl yapılır?", "Rötar prosedürü nedir?"]:
            tk.Button(quick_frame, text=q, command=lambda s=q: self._quick(s),
                      bg="#0d2035", fg=self.ACC, font=("Segoe UI", 8),
                      relief="flat", cursor="hand2", padx=6, pady=2
                      ).pack(side="left", padx=3)

        # Giriş alanı
        bot = tk.Frame(self, bg=self.BG2, pady=8); bot.pack(fill="x", padx=12, pady=(0,10))
        self._inp = tk.Entry(bot, bg="#102030", fg=self.FG, insertbackground=self.FG,
                             font=("Segoe UI", 11), relief="flat", bd=6)
        self._inp.pack(side="left", fill="x", expand=True)
        self._inp.bind("<Return>", lambda _: self._send())
        tk.Button(bot, text="Gönder ▶", command=self._send,
                  bg=self.ACC, fg="#000000", font=("Segoe UI", 10, "bold"),
                  relief="flat", padx=12, cursor="hand2").pack(side="left", padx=(8,0))
        tk.Button(bot, text="Temizle", command=self._clear,
                  bg="#0d2035", fg=self.MUT, font=("Segoe UI", 9),
                  relief="flat", padx=8, cursor="hand2").pack(side="left", padx=(4,0))

    # ── Backend tespiti ──────────────────────────────────────────────────
    def _check_backend(self) -> None:
        def check():
            backend, msg = self._detect_backend()
            self.after(0, lambda: self._on_backend(backend, msg))
        threading.Thread(target=check, daemon=True).start()

    def _detect_backend(self) -> tuple[str, str]:
        """Sırayla dener: Ollama → dahili kural motoru."""
        # Ollama
        try:
            req = urllib.request.Request(
                "http://localhost:11434/api/tags",
                headers={"User-Agent": "GOKVATAN/1.0"})
            with urllib.request.urlopen(req, timeout=2) as r:
                data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            if models:
                return "ollama", f"Ollama hazır  |  Modeller: {', '.join(models[:3])}"
            return "ollama_nomodel", "Ollama kurulu ama model yok. 'ollama pull llama3' çalıştırın."
        except Exception:
            pass
        return "builtin", "Dahili kural motoru aktif (Ollama bulunamadı)"

    def _on_backend(self, backend: str, msg: str) -> None:
        self._backend = backend
        color = self.OK if backend == "ollama" else self.MUT
        self._status_lbl.configure(text=msg, fg=color)
        welcome = (
            "Merhaba! GOKVATAN AI Asistanıyım.\n"
            f"Backend: {backend.upper()}\n\n"
            "Uçuş planlaması, rota optimizasyonu, operasyonel prosedürler "
            "ve uygulama kullanımı hakkında sorularınızı yanıtlarım.\n"
        )
        if backend == "ollama_nomodel":
            welcome += "\n⚠ Ollama kurulu ama model bulunamadı.\nTerminalde: ollama pull llama3\n"
        self._append("system", welcome)

    # ── Mesaj gönderme ───────────────────────────────────────────────────
    def _quick(self, text: str) -> None:
        self._inp.delete(0, "end"); self._inp.insert(0, text); self._send()

    def _send(self) -> None:
        text = self._inp.get().strip()
        if not text:
            return
        self._inp.delete(0, "end")
        self._append("user", f"Sen: {text}")
        self.history.append({"role": "user", "content": text})

        # Uygulama bağlamı enjekte et
        context = self._build_context()
        full_history = [{"role": "system", "content": self.SYSTEM_PROMPT + "\n\n" + context}]
        full_history += self.history[-20:]  # Son 20 mesaj

        self._append("system", "⏳ Yanıt bekleniyor...")
        threading.Thread(target=self._ask, args=(full_history,), daemon=True).start()

    def _build_context(self) -> str:
        """Anlık uçuş verilerini bağlama ekle."""
        try:
            flights = self.app.data.flights
            active  = [f for f in flights if getattr(f, "status", "") == "ACTIVE"]
            lines = [
                f"=== CURRENT GOKVATAN STATUS ===",
                f"Total flights: {len(flights)}",
                f"Active flights: {len(active)}",
            ]
            for f in active[:5]:
                m = self.app.data.get_model(f.model)
                lines.append(
                    f"  {f.ident} ({f.callsign}): {f.origin}->{f.dest} "
                    f"FL{round(f.altitude/100)} {f.speed}kt {int(f.heading)}deg "
                    f"fuel:{m.fuel_kgh if m else '?'}kg/h"
                )
            return "\n".join(lines)
        except Exception:
            return ""

    def _ask(self, messages: list) -> None:
        try:
            if self._backend == "ollama":
                reply = self._ask_ollama(messages)
            else:
                reply = self._ask_builtin(messages[-1]["content"] if messages else "")
            self.history.append({"role": "assistant", "content": reply})
            self.after(0, lambda: self._replace_last("system", "AI: " + reply, "ai"))
        except Exception as ex:
            self.after(0, lambda: self._replace_last("system", f"Hata: {ex}", "error"))

    def _ask_ollama(self, messages: list) -> str:
        """Ollama yerel API'ye istek gönder."""
        # Hangi model mevcut?
        try:
            req = urllib.request.Request("http://localhost:11434/api/tags",
                                         headers={"User-Agent": "GOKVATAN/1.0"})
            with urllib.request.urlopen(req, timeout=3) as r:
                data = json.loads(r.read())
            models = [m["name"] for m in data.get("models", [])]
            model  = next((m for m in models if any(k in m.lower()
                           for k in ["llama3","llama2","mistral","gemma","phi"])),
                          models[0] if models else "llama3")
        except Exception:
            model = "llama3"

        payload = json.dumps({
            "model":    model,
            "messages": messages,
            "stream":   False,
        }).encode("utf-8")
        req = urllib.request.Request(
            "http://localhost:11434/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "GOKVATAN/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
        return resp.get("message", {}).get("content", "Yanıt alınamadı.")

    def _ask_builtin(self, user_msg: str) -> str:
        """Internet/AI gerektirmez — kural tabanlı yanıt motoru."""
        msg = user_msg.lower()
        flights = self.app.data.flights

        if any(w in msg for w in ["aktif","ucus","flight","uçuş"]):
            active = [f for f in flights if getattr(f,"status","")=="ACTIVE"]
            if not active:
                return "Şu anda aktif uçuş bulunmuyor."
            lines = [f"Aktif uçuşlar ({len(active)} adet):"]
            for f in active:
                m = self.app.data.get_model(f.model)
                lines.append(f"  • {f.ident} ({f.callsign}) — {f.origin}→{f.dest} "
                             f"FL{round(f.altitude/100)} {f.speed}kt — {f.model}")
            return "\n".join(lines)

        if any(w in msg for w in ["kapalı","notam","closed","airspace","saha"]):
            lines = ["Sistemde tanımlı kapalı/kısıtlı sahalar:"]
            for name, lat, lon, r in CLOSED:
                lines.append(f"  • {name}: {lat:.2f}N {lon:.2f}E  yarıçap {r} NM")
            return "\n".join(lines)

        if any(w in msg for w in ["yakıt","fuel","tüketim"]):
            return (
                "Yakıt tüketimi platform modeline göre hesaplanır:\n"
                "  • TAI HÜRJET: 1,500 kg/saat\n"
                "  • Airbus A321neo: 2,810 kg/saat\n"
                "  • Boeing 737-8: 2,500 kg/saat\n"
                "  • Airbus A330F (kargo): 6,000 kg/saat\n"
                "Hesaplama: Toplam Yakıt = Tüketim × Uçuş Süresi (saat)"
            )

        if any(w in msg for w in ["rötar","delay","gecikme"]):
            return (
                "Rötar prosedürü (HAVAŞ uyumlu):\n"
                "1. Gecikme süresi belirlenir (dakika cinsinden)\n"
                "2. Sebep kategorisi seçilir (Teknik / Hava / ATC / Yakıt vb.)\n"
                "3. Yolcu bilgilendirmesi yapılır\n"
                "4. 2+ saat rötar: HAVAŞ ikram yükümlülüğü doğar\n"
                "5. 5+ saat rötar: Yolcu bilet iadesi hakkı\n"
                "6. Uçuş raporu 'DELAY' statüsüyle kaydedilir"
            )

        if any(w in msg for w in ["karayolu","bus","ikame","transfer"]):
            return (
                "Karayolu ikamesi prosedürü:\n"
                "1. Uçuş iptal / teknik arıza kararı\n"
                "2. HAVAŞ koordinasyonu (taşıma organizasyonu)\n"
                "3. Yolcu manifest hazırlanır\n"
                "4. Araç temin edilir\n"
                "5. Rapor: 'ROAD_SUB' statüsü ile kaydedilir\n"
                "6. Ceza: İptal tazminatı + HAVAŞ ikram bedeli"
            )

        if any(w in msg for w in ["nasıl","kullan","how","nedir","ne"]):
            return (
                "GOKVATAN Kullanım Kılavuzu:\n"
                "  • Sol Panel: Uçuş türü seçimi, filtreler, ayarlar\n"
                "  • Sağ Panel: Aktif uçuş listesi, detaylar\n"
                "  • Harita: Tıklayarak yakınlaştır/uzaklaştır, uçağa tıkla\n"
                "  • + Yeni Uçuş: Form veya haritadan koordinat seç\n"
                "  • AI Rota: Hava durumu + kapalı saha analizi\n"
                "  • Firma Ayarları: PDF raporlarda görünecek bilgiler\n"
                "  • PDF Rapor: Otomatik oluşturulur + yazıcıya gönderilir"
            )

        return (
            "Anlayamadım, biraz daha açar mısınız?\n\n"
            "Şu konularda yardımcı olabilirim:\n"
            "  • Aktif uçuşlar ve durumları\n"
            "  • Kapalı sahalar ve NOTAM bilgisi\n"
            "  • Yakıt hesabı\n"
            "  • Rötar ve karayolu ikamesi prosedürleri\n"
            "  • Uygulama kullanımı"
        )

    # ── Chat yardımcıları ────────────────────────────────────────────────
    def _append(self, tag: str, text: str) -> None:
        self._chat.configure(state="normal")
        self._chat.insert("end", text + "\n\n", tag)
        self._chat.configure(state="disabled")
        self._chat.see("end")

    def _replace_last(self, old_tag: str, new_text: str, new_tag: str) -> None:
        """Son 'bekleniyor' mesajını gerçek yanıtla değiştir."""
        self._chat.configure(state="normal")
        content = self._chat.get("1.0", "end")
        lines   = content.rstrip("\n").split("\n")
        # ⏳ içeren son bloğu bul ve sil
        for i in range(len(lines)-1, -1, -1):
            if "⏳" in lines[i]:
                idx = f"{i+1}.0"
                self._chat.delete(idx, "end")
                break
        self._chat.insert("end", new_text + "\n\n", new_tag)
        self._chat.configure(state="disabled")
        self._chat.see("end")

    def _clear(self) -> None:
        self._chat.configure(state="normal")
        self._chat.delete("1.0", "end")
        self._chat.configure(state="disabled")
        self.history.clear()

# ---------------------------------------------------------------------------
class Editor(tk.Toplevel):
    BG="#0d1e30"; BG2="#102f4c"; FG="#eaf7ff"; MUT="#a8d8ef"; ACC="#24c7ff"

    def __init__(self,app:"App",flight:Optional[Flight]=None):
        super().__init__(app)
        self.app=app; self.flight=flight; self.result=None
        self.title("Uçuş Düzenle" if flight else "Yeni Uçuş Ekle")
        self.geometry("620x780"); self.configure(bg=self.BG)
        self.resizable(True,True); self.transient(app); self.lift(); self.focus_force()
        # Harita tıklama modu: None | "start" | "end"
        self._pick_mode: Optional[str] = None
        self._start_pt: Optional[tuple] = None
        self._end_pt: Optional[tuple] = None
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build()
        if flight: self._fill(flight)

    def _lbl(self,p,t):
        return tk.Label(p,text=t,bg=self.BG,fg=self.MUT,font=("Segoe UI",10,"bold"),anchor="w")
    def _ent(self,p):
        return tk.Entry(p,bg=self.BG2,fg=self.FG,insertbackground=self.FG,
                        relief="groove",font=("Segoe UI",10),bd=3)

    def _build(self):
        tk.Label(self,text="── UÇUŞ BİLGİLERİ ──",bg=self.BG,fg=self.ACC,
                 font=("Segoe UI",13,"bold")).pack(pady=(12,6))
        f=tk.Frame(self,bg=self.BG); f.pack(fill="both",expand=False,padx=18)
        f.columnconfigure(1,weight=1)
        FIELDS=[("Uçuş Kimliği:","ident"),("Çağrı İşareti:","callsign"),
                ("Kalkış IATA:","origin"),("İniş IATA:","dest")]
        self._e={}
        for r,(lbl,k) in enumerate(FIELDS):
            self._lbl(f,lbl).grid(row=r,column=0,sticky="w",pady=3)
            e=self._ent(f); e.grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)
            self._e[k]=e

        # --- Başlangıç / Hedef koordinat seçimi (harita tıklamalı) ---
        r = len(FIELDS)
        self._lbl(f,"Başlangıç Noktası:").grid(row=r,column=0,sticky="w",pady=3)
        sf = tk.Frame(f,bg=self.BG); sf.grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)
        self._e["lat"] = self._ent(sf); self._e["lat"].pack(side="left",fill="x",expand=True)
        self._e["lon"] = self._ent(sf); self._e["lon"].pack(side="left",fill="x",expand=True,padx=(4,4))
        self._btn_start = tk.Button(sf, text="📍 Haritadan Seç", command=lambda:self._enable_pick("start"),
                  bg="#1aa8df", fg="#fff", font=("Segoe UI",8,"bold"), relief="flat", padx=6, cursor="hand2")
        self._btn_start.pack(side="left")

        r += 1
        self._lbl(f,"Hedef Noktası:").grid(row=r,column=0,sticky="w",pady=3)
        ef = tk.Frame(f,bg=self.BG); ef.grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)
        self._e["end_lat"] = self._ent(ef); self._e["end_lat"].pack(side="left",fill="x",expand=True)
        self._e["end_lon"] = self._ent(ef); self._e["end_lon"].pack(side="left",fill="x",expand=True,padx=(4,4))
        self._btn_end = tk.Button(ef, text="📍 Haritadan Seç", command=lambda:self._enable_pick("end"),
                  bg="#1aa8df", fg="#fff", font=("Segoe UI",8,"bold"), relief="flat", padx=6, cursor="hand2")
        self._btn_end.pack(side="left")

        r += 1
        self._lbl(f,"İrtifa (ft):").grid(row=r,column=0,sticky="w",pady=3)
        self._e["altitude"] = self._ent(f); self._e["altitude"].grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)

        # Model listbox
        r += 1
        self._lbl(f,"Uçak Modeli:").grid(row=r,column=0,sticky="nw",pady=3)
        mf=tk.Frame(f,bg=self.BG); mf.grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)
        sb=tk.Scrollbar(mf); self._mlb=tk.Listbox(mf,bg=self.BG2,fg=self.FG,
            selectbackground=self.ACC,selectforeground="#000",font=("Segoe UI",9),
            height=4,relief="groove",bd=2,exportselection=False,yscrollcommand=sb.set)
        sb.config(command=self._mlb.yview)
        self._mlb.pack(side="left",fill="both",expand=True); sb.pack(side="right",fill="y")
        self._mnames=list(self.app.data.models.keys())
        for n in self._mnames: self._mlb.insert("end",n)
        if self._mnames: self._mlb.selection_set(0); self._mlb.see(0)

        # Tür
        r += 1
        self._lbl(f,"Uçuş Türü:").grid(row=r,column=0,sticky="nw",pady=3)
        kf=tk.Frame(f,bg=self.BG); kf.grid(row=r,column=1,sticky="ew",padx=(8,0),pady=3)
        self._kv=tk.StringVar(value="military")
        for k,lbl in MODES.items():
            tk.Radiobutton(kf,text=lbl,variable=self._kv,value=k,bg=self.BG,fg=self.FG,
                selectcolor=self.BG2,activebackground=self.BG,activeforeground=self.ACC,
                font=("Segoe UI",9)).pack(side="left",padx=4)

        # --- AI Rota Önerisi butonu ---
        ai_frame = tk.Frame(self, bg=self.BG); ai_frame.pack(fill="x", padx=18, pady=(10,0))
        self._ai_btn = tk.Button(ai_frame, text="🤖 Yapay Zekâ ile 3 Rota Öner (hava durumu + kapalı saha analizi)",
                  command=self._suggest_routes, bg="#2c8fca", fg="#fff",
                  font=("Segoe UI",9,"bold"), relief="flat", pady=6, cursor="hand2")
        self._ai_btn.pack(fill="x")
        self._ai_status = tk.Label(ai_frame, text="", bg=self.BG, fg=self.MUT, font=("Segoe UI",8))
        self._ai_status.pack(anchor="w", pady=(2,0))

        # Rota
        tk.Label(self,text="Rota Noktaları  (her satır: enlem,boylam)",
                 bg=self.BG,fg=self.MUT,font=("Segoe UI",10,"bold")).pack(anchor="w",padx=18,pady=(8,2))
        rf=tk.Frame(self,bg=self.BG); rf.pack(fill="both",expand=True,padx=18)
        rsb=tk.Scrollbar(rf)
        self._rt=tk.Text(rf,height=6,bg=self.BG2,fg=self.FG,insertbackground=self.FG,
                         font=("Courier New",9),bd=3,relief="groove",yscrollcommand=rsb.set)
        rsb.config(command=self._rt.yview)
        self._rt.pack(side="left",fill="both",expand=True); rsb.pack(side="right",fill="y")
        self._rt.insert("end","# Örnek:\n# 40.128,32.995\n# 41.275,28.752\n")

        bf=tk.Frame(self,bg=self.BG); bf.pack(pady=12)
        tk.Button(bf,text="✔ Kaydet",command=self._save,bg="#1aa8df",fg="#fff",
                  font=("Segoe UI",11,"bold"),relief="flat",pady=6,cursor="hand2").pack(side="left",padx=10)
        tk.Button(bf,text="✖ İptal",command=self._on_close,bg="#123653",fg=self.FG,
                  font=("Segoe UI",11,"bold"),relief="flat",pady=6,cursor="hand2").pack(side="left",padx=10)

    # ------------------------------------------------------------------
    # Harita tıklama entegrasyonu
    # ------------------------------------------------------------------
    def _enable_pick(self, which: str) -> None:
        """Ana penceredeki haritayı 'nokta seçme' moduna alır."""
        self._pick_mode = which
        self.app.start_map_pick(self._on_map_pick)
        btn = self._btn_start if which == "start" else self._btn_end
        btn.configure(text="🖱 Haritaya tıklayın...", bg="#ff9d2e")
        self._ai_status.configure(text="Haritada istediğiniz noktaya tıklayın. (Pencereyi kapatmayın)")

    def _on_map_pick(self, lat: float, lon: float) -> None:
        """App, haritaya tıklanınca bu callback'i çağırır."""
        if self._pick_mode == "start":
            self._e["lat"].delete(0,"end"); self._e["lat"].insert(0, f"{lat:.4f}")
            self._e["lon"].delete(0,"end"); self._e["lon"].insert(0, f"{lon:.4f}")
            self._start_pt = (lat, lon)
            self._btn_start.configure(text="📍 Haritadan Seç", bg="#1aa8df")
        elif self._pick_mode == "end":
            self._e["end_lat"].delete(0,"end"); self._e["end_lat"].insert(0, f"{lat:.4f}")
            self._e["end_lon"].delete(0,"end"); self._e["end_lon"].insert(0, f"{lon:.4f}")
            self._end_pt = (lat, lon)
            self._btn_end.configure(text="📍 Haritadan Seç", bg="#1aa8df")
        self._pick_mode = None
        self._ai_status.configure(text="")
        self.lift(); self.focus_force()

    def _on_close(self) -> None:
        self.app.cancel_map_pick()
        self.destroy()

    # ------------------------------------------------------------------
    # AI rota önerisi
    # ------------------------------------------------------------------
    def _suggest_routes(self) -> None:
        try:
            slat = float(self._e["lat"].get()); slon = float(self._e["lon"].get())
            elat = float(self._e["end_lat"].get()); elon = float(self._e["end_lon"].get())
        except ValueError:
            mb.showwarning("Eksik Bilgi", "Önce Başlangıç ve Hedef noktalarını girin (veya haritadan seçin).")
            return
        sel = self._mlb.curselection()
        m = self.app.data.get_model(self._mnames[sel[0]]) if sel else None
        try:
            alt = float(self._e["altitude"].get())
        except ValueError:
            alt = (m.alt_ft * 0.85) if m else 30_000
        tas = float(m.speed_kt) if m else 450.0
        self._ai_btn.configure(state="disabled", text="⏳ Rotalar hesaplanıyor (A* + yüksek irtifa rüzgarı + saha analizi)...")
        self._ai_status.configure(text="Rüzgar verisi çekiliyor ve hava sahası taranıyor...")
        self.update_idletasks()

        def worker():
            try:
                results = self.app.route_planner.suggest((slat, slon), (elat, elon), alt, tas)
            except Exception as ex:
                results = None
                err = str(ex)
            else:
                err = None
            self.after(0, lambda: self._on_routes_ready(results, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_routes_ready(self, results: Optional[list], err: Optional[str]) -> None:
        self._ai_btn.configure(state="normal", text="🤖 Yapay Zekâ ile 3 Rota Öner (hava durumu + kapalı saha analizi)")
        self._ai_status.configure(text="")
        if err or not results:
            mb.showwarning("Rota Önerisi", f"Rotalar hesaplanamadı:\n{err or 'Sonuç bulunamadı'}\n\nİnternet bağlantınızı kontrol edin.")
            return
        RouteSuggestDialog(self, results, self._apply_route)

    def _apply_route(self, route: list) -> None:
        self._rt.delete("1.0","end")
        for la, lo in route:
            self._rt.insert("end", f"{la:.4f},{lo:.4f}\n")

    # ------------------------------------------------------------------
    def _fill(self,f:Flight):
        for k,v in [("ident",f.ident),("callsign",f.callsign),("origin",f.origin),
                    ("dest",f.dest),("lat",str(f.lat)),("lon",str(f.lon)),("altitude",str(f.altitude))]:
            self._e[k].insert(0,v)
        if f.route:
            elat, elon = f.route[-1]
            self._e["end_lat"].insert(0, str(elat)); self._e["end_lon"].insert(0, str(elon))
        if f.model in self._mnames:
            i=self._mnames.index(f.model)
            self._mlb.selection_clear(0,"end"); self._mlb.selection_set(i); self._mlb.see(i)
        self._kv.set(f.kind)
        self._rt.delete("1.0","end")
        for la,lo in f.route: self._rt.insert("end",f"{la},{lo}\n")

    def _save(self):
        try:
            ident=self._e["ident"].get().strip()
            cs=self._e["callsign"].get().strip()
            org=self._e["origin"].get().strip().upper()
            dst=self._e["dest"].get().strip().upper()
            org_msg = airport_validation_message(org)
            dst_msg = airport_validation_message(dst)
            if org_msg or dst_msg:
                msg = "\n".join(x for x in [org_msg, dst_msg] if x)
                mb.showerror("Havalimanı Doğrulaması", msg)
                return
            lat=float(self._e["lat"].get())
            lon=float(self._e["lon"].get())
            alt=int(self._e["altitude"].get())
            kind=self._kv.get()
            sel=self._mlb.curselection()
            model=self._mnames[sel[0]] if sel else (self._mnames[0] if self._mnames else "")
            route=[]
            for ln in self._rt.get("1.0","end").strip().splitlines():
                ln=ln.strip()
                if not ln or ln.startswith("#"): continue
                p=ln.split(","); route.append((float(p[0].strip()),float(p[1].strip())))
            if not ident or not cs or len(route)<2:
                mb.showerror("Hata","Kimlik, çağrı ve en az 2 rota noktası zorunlu."); return
            m=self.app.data.get_model(model)
            # v4.0: performans ve hava sahası doğrulaması
            if m and alt > m.alt_ft:
                mb.showerror("Performans", f"{m.name} servis tavanı {m.alt_ft:,} ft; {alt:,} ft planlanamaz."); return
            from avionics.airspace import check_route
            rc = check_route(route, ZONES, alt)
            dist = avgeo.route_length_nm(route)
            warns = list(rc.infringements) + list(rc.near_misses)
            if m and dist > m.range_nm:
                warns.append(f"Rota uzunluğu {dist:,.0f} NM > menzil {m.range_nm:,} NM")
            if warns and not mb.askyesno("Uçuş Planı Uyarısı", "\n".join(warns) + "\n\nYine de kaydedilsin mi?"):
                return
            self.result=Flight(ident,kind,model,cs,lat,lon,0.0,m.speed_kt if m else 0,alt,org,dst,route)
            self.app.cancel_map_pick()
            self.destroy()
        except Exception as ex: mb.showerror("Hata",str(ex))


class RouteSuggestDialog(tk.Toplevel):
    """3 alternatif rotayı risk skoru ve gerekçeleriyle gösterir, seçileni uygular."""

    BG="#0d1e30"; BG2="#102f4c"; FG="#eaf7ff"; MUT="#a8d8ef"; ACC="#24c7ff"

    def __init__(self, parent: Editor, results: list, on_select):
        super().__init__(parent)
        self.title("Önerilen Rotalar")
        self.geometry("560x600"); self.configure(bg=self.BG)
        self.transient(parent); self.lift(); self.focus_force()
        self._on_select = on_select

        tk.Label(self, text="🤖 Yapay Zekâ Destekli Rota Önerileri", bg=self.BG, fg=self.ACC,
                 font=("Segoe UI",13,"bold")).pack(pady=(14,4))
        tk.Label(self, text="A* havacılık rotalayıcısı: 3B NOTAM sahaları, kuş göç koridorları ve seyir seviyesi rüzgarına göre sıralandı.",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9), wraplength=480).pack(pady=(0,10))

        labels = ["🥇 En Güvenli", "🥈 Alternatif", "🥉 Alternatif"]
        colors = ["#24b36b", "#2c8fca", "#9a7c2a"]

        for i, res in enumerate(results[:3]):
            card = tk.Frame(self, bg=self.BG2, bd=0)
            card.pack(fill="x", padx=18, pady=6)
            top = tk.Frame(card, bg=self.BG2); top.pack(fill="x", padx=12, pady=(10,2))
            tk.Label(top, text=labels[i] if i < len(labels) else f"Seçenek {i+1}",
                     bg=self.BG2, fg=colors[i % len(colors)], font=("Segoe UI",11,"bold")).pack(side="left")
            tk.Label(top, text=f"Güven Skoru: {res['score']:.0f}/100",
                     bg=self.BG2, fg=self.FG, font=("Segoe UI",10,"bold")).pack(side="right")

            info = tk.Frame(card, bg=self.BG2); info.pack(fill="x", padx=12)
            tk.Label(info, text=f"Mesafe: {res['length_nm']:.0f} NM   |   Süre: ~{res.get('est_time_min',0):.0f} dk   |   Rüzgar: {res['wind_kt']:.0f} kt   |   Kaynak: {res['source']}",
                     bg=self.BG2, fg=self.MUT, font=("Segoe UI",8), wraplength=490, justify="left").pack(anchor="w")

            notes_txt = "  •  ".join(res["notes"])
            tk.Label(card, text=notes_txt, bg=self.BG2, fg=self.FG, font=("Segoe UI",8),
                     wraplength=460, justify="left").pack(anchor="w", padx=12, pady=(4,8))

            tk.Button(card, text="Bu Rotayı Kullan", bg=colors[i % len(colors)], fg="#fff",
                      font=("Segoe UI",9,"bold"), relief="flat", cursor="hand2",
                      command=lambda r=res["route"]: self._select(r)
                      ).pack(anchor="e", padx=12, pady=(0,10))

        tk.Button(self, text="İptal", command=self.destroy, bg="#123653", fg=self.FG,
                  font=("Segoe UI",10,"bold"), relief="flat", pady=6, cursor="hand2").pack(pady=10)

    def _select(self, route: list) -> None:
        self._on_select(route)
        self.destroy()


class FlightTrackingWindow(tk.Toplevel):
    BG="#0d1e30"; BG2="#102f4c"; FG="#eaf7ff"; MUT="#a8d8ef"; ACC="#24c7ff"
    CUSTOM_BG="#d9f4ff"; CUSTOM_FG="#062638"

    INCIDENTS = [
        "Normal operasyon",
        "Teknik arıza",
        "Kabin/medikal durum",
        "Güvenlik prosedürü",
        "Operasyonel rötar",
    ]
    TRANSFERS = ["Gerekmedi", "Kara yolu", "Deniz yolu", "Kara yolu + deniz yolu"]

    def __init__(self, app: "App", flight: Optional[Flight] = None):
        super().__init__(app)
        self.app = app
        self.selected_ident = flight.ident if flight else ""
        self.title("Canlı Uçuş Takip ve Operasyon Merkezi")
        self.geometry("1040x700"); self.minsize(900,620); self.configure(bg=self.BG)
        self.transient(app); self.lift(); self.focus_force()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._build()
        self._refresh()

    def _build(self) -> None:
        tk.Label(self, text="CANLI UÇUŞ TAKİP VE OPERASYON MERKEZİ",
                 bg=self.BG, fg=self.ACC, font=("Segoe UI",15,"bold")).pack(pady=(14,2))
        tk.Label(self, text="Açık mavi kayıtlar kullanıcı tarafından eklenen uçuşlardır.",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9)).pack(pady=(0,6))
        body = tk.Frame(self, bg=self.BG); body.pack(fill="both", expand=True, padx=16, pady=10)
        body.columnconfigure(1, weight=1); body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=self.BG); left.grid(row=0, column=0, sticky="ns", padx=(0,14))
        tk.Label(left, text="Uçuşlar", bg=self.BG, fg=self.MUT, font=("Segoe UI",10,"bold")).pack(anchor="w")
        self.lb = tk.Listbox(left, width=34, height=24, bg=self.BG2, fg=self.FG,
                             selectbackground=self.ACC, selectforeground="#001824",
                             font=("Segoe UI",10), exportselection=False)
        self.lb.pack(fill="y", expand=True, pady=(6,0))
        self.lb.bind("<<ListboxSelect>>", lambda _e: self._on_select())

        right = tk.Frame(body, bg=self.BG); right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        self.info = tk.Text(right, height=14, bg="#071f33", fg=self.FG, insertbackground=self.FG,
                            relief="groove", bd=2, font=("Consolas",10), wrap="word")
        self.info.grid(row=0, column=0, sticky="ew")
        self.info.configure(state="disabled")

        form = tk.Frame(right, bg=self.BG); form.grid(row=1, column=0, sticky="ew", pady=(12,0))
        form.columnconfigure(1, weight=1); form.columnconfigure(3, weight=1)
        self.vars = {
            "incident_type": tk.StringVar(value=self.INCIDENTS[0]),
            "transfer_mode": tk.StringVar(value=self.TRANSFERS[0]),
            "landing_site": tk.StringVar(),
            "delay_min": tk.StringVar(value="0"),
            "severity": tk.StringVar(value="Bilgi"),
            "cause": tk.StringVar(value="Operasyon normal seyrinde tamamlandı."),
            "passenger_action": tk.StringVar(value="Yolcu aktarımı gerekmedi."),
            "captain_note": tk.StringVar(value="Kaptan ve operasyon kontrol onayı alındı."),
            "ops_note": tk.StringVar(value="Rapor otomatik oluşturuldu ve yazdırma kuyruğuna gönderildi."),
        }
        self._row(form, 0, "Olay", self._menu(form, self.vars["incident_type"], self.INCIDENTS), "Öncelik", self._entry(form, "severity"))
        self._row(form, 1, "İniş yeri", self._entry(form, "landing_site"), "Rötar dk", self._entry(form, "delay_min"))
        self._row(form, 2, "Transfer", self._menu(form, self.vars["transfer_mode"], self.TRANSFERS), "Neden", self._entry(form, "cause"))
        self._wide(form, 3, "Yolcu aksiyonu", "passenger_action")
        self._wide(form, 4, "Kaptan notu", "captain_note")
        self._wide(form, 5, "Ops notu", "ops_note")

        buttons = tk.Frame(right, bg=self.BG); buttons.grid(row=2, column=0, sticky="ew", pady=14)
        for text, color, cmd in [
            ("Rötar Kaydet", "#9a7c2a", lambda:self._event("DELAY")),
            ("Acil İniş / Aktarım", "#b8334f", lambda:self._event("EMERGENCY")),
            ("Uçuş Tamamlandı", "#24b36b", lambda:self._event("COMPLETED")),
            ("Sadece PDF Rapor", "#1670a8", lambda:self._event("REPORT_ONLY")),
        ]:
            tk.Button(buttons, text=text, command=cmd, bg=color, fg="#fff",
                      font=("Segoe UI",10,"bold"), relief="flat", padx=14, pady=8,
                      cursor="hand2").pack(side="left", padx=(0,8))

        self.logbox = tk.Text(right, height=7, bg="#071f33", fg=self.MUT, insertbackground=self.FG,
                              relief="groove", bd=2, font=("Consolas",9), wrap="word")
        self.logbox.grid(row=3, column=0, sticky="ew")
        self.logbox.configure(state="disabled")

    def _menu(self, parent, var, values):
        m = tk.OptionMenu(parent, var, *values)
        m.configure(bg=self.BG2, fg=self.FG, activebackground=self.BG2,
                    activeforeground=self.ACC, highlightthickness=0, relief="groove")
        m["menu"].configure(bg=self.BG2, fg=self.FG)
        return m

    def _entry(self, parent, key):
        return tk.Entry(parent, textvariable=self.vars[key], bg=self.BG2, fg=self.FG,
                        insertbackground=self.FG, relief="groove", bd=2, font=("Segoe UI",9))

    def _row(self, parent, row, l1, w1, l2, w2):
        tk.Label(parent, text=l1, bg=self.BG, fg=self.MUT, font=("Segoe UI",9,"bold")).grid(row=row,column=0,sticky="w",pady=4)
        w1.grid(row=row,column=1,sticky="ew",padx=(8,12),pady=4)
        tk.Label(parent, text=l2, bg=self.BG, fg=self.MUT, font=("Segoe UI",9,"bold")).grid(row=row,column=2,sticky="w",pady=4)
        w2.grid(row=row,column=3,sticky="ew",padx=(8,0),pady=4)

    def _wide(self, parent, row, label, key):
        tk.Label(parent, text=label, bg=self.BG, fg=self.MUT, font=("Segoe UI",9,"bold")).grid(row=row,column=0,sticky="w",pady=4)
        self._entry(parent, key).grid(row=row,column=1,columnspan=3,sticky="ew",padx=(8,0),pady=4)

    def _close(self):
        self.destroy()

    def _current(self) -> Optional[Flight]:
        return next((f for f in self.app.data.flights if f.ident == self.selected_ident), None)

    def _is_custom(self, f: Flight) -> bool:
        return f.ident not in BUILTIN_FLIGHT_IDS

    def _on_select(self):
        sel = self.lb.curselection()
        if sel:
            ident = self.lb.get(sel[0]).split()[0]
            self.selected_ident = ident
            f = self._current()
            if f and not self.vars["landing_site"].get():
                self.vars["landing_site"].set(f.dest)
        self._render()

    def _refresh(self):
        items = [f"{f.ident}  {f.origin}->{f.dest}  {f.status}" for f in self.app.data.flights]
        old = self.selected_ident
        self.lb.delete(0, "end")
        for i, item in enumerate(items):
            self.lb.insert("end", item)
            f = self.app.data.flights[i]
            if self._is_custom(f):
                self.lb.itemconfig(i, bg=self.CUSTOM_BG, fg=self.CUSTOM_FG)
        if old:
            for i, f in enumerate(self.app.data.flights):
                if f.ident == old:
                    self.lb.selection_set(i); self.lb.see(i); break
        elif self.app.data.flights:
            self.selected_ident = self.app.data.flights[0].ident
            self.lb.selection_set(0)
        f = self._current()
        if f and not self.vars["landing_site"].get():
            self.vars["landing_site"].set(f.dest)
        self._render()
        if self.winfo_exists():
            self.after(1500, self._refresh)

    def _render(self):
        f = self._current()
        custom = bool(f and self._is_custom(f))
        self.info.configure(state="normal", bg=self.CUSTOM_BG if custom else "#071f33",
                            fg=self.CUSTOM_FG if custom else self.FG)
        self.info.delete("1.0", "end")
        if f:
            m = self.app.data.get_model(f.model)
            elapsed = int((time.time() - f.start_time) / 60)
            source = "KULLANICI EKLİ UÇUŞ" if custom else "SİSTEM HAZIR UÇUŞU"
            lines = [
                f"Kayıt Kaynağı     : {source}",
                f"Uçuş Kodu        : {f.ident}",
                f"Çağrı İşareti    : {f.callsign}",
                f"Rota             : {f.origin} -> {f.dest}",
                f"Model            : {f.model}",
                f"Durum            : {f.status}",
                f"Konum            : {f.lat:.4f}, {f.lon:.4f}",
                f"İrtifa / Hız     : {f.altitude:,} ft / {f.speed} kt",
                f"Baş / Mesafe     : {int(f.heading)}° / {f.dist_nm:.1f} NM",
                f"Yakıt            : {f.fuel_kg:,.0f} kg (anlık hesap)",
                f"Uçuş Süresi      : {elapsed} dk",
                f"Motor/Tip        : {(m.manufacturer + ' / ' + m.mtype) if m else 'Bilinmiyor'}",
                f"Son Rapor        : {f.last_report or '-'}",
                f"Olay Notu        : {f.incident or '-'}",
            ]
            self.info.insert("end", "\n".join(lines))
        else:
            self.info.insert("end", "Takip için kayıtlı uçuş bulunamadı.")
        self.info.configure(state="disabled")

        self.logbox.configure(state="normal"); self.logbox.delete("1.0", "end")
        for rec in self.app.oplog.tail(8):
            self.logbox.insert("end", f"{rec.get('timestamp')} | {rec.get('flight_id')} | {rec.get('action')}\n")
        self.logbox.configure(state="disabled")

    def _event(self, kind: str):
        f = self._current()
        if not f:
            mb.showwarning("Uçuş Seçilmedi", "Önce takip edilecek uçuşu seçin.")
            return
        try:
            delay = int(self.vars["delay_min"].get() or "0")
        except ValueError:
            mb.showerror("Hata", "Rötar dakikası sayısal olmalı.")
            return
        operation = {
            "report_title": "Uçuş Tamamlama ve Olay Raporu",
            "incident_type": self.vars["incident_type"].get(),
            "severity": self.vars["severity"].get().strip() or "Bilgi",
            "landing_site": self.vars["landing_site"].get().strip() or f.dest,
            "delay_min": delay,
            "transfer_mode": self.vars["transfer_mode"].get(),
            "cause": self.vars["cause"].get().strip(),
            "passenger_action": self.vars["passenger_action"].get().strip(),
            "captain_note": self.vars["captain_note"].get().strip(),
            "ops_note": self.vars["ops_note"].get().strip(),
            "resolution": "Uçuş tamamlandı" if kind in ("COMPLETED", "REPORT_ONLY") else ("Acil iniş sonrası yolcu transfer planı devrede" if kind == "EMERGENCY" else "Rötar kaydı oluşturuldu"),
            "timeline": [
                [datetime.now().strftime("%H:%M:%S"), f"{kind} işlemi operatör tarafından onaylandı."],
                [datetime.now().strftime("%H:%M:%S"), "PDF raporu oluşturuldu, log kaydı yazıldı ve yazıcı kuyruğuna gönderildi."],
            ],
        }
        if kind == "EMERGENCY":
            f.status = "EMERGENCY_LANDED"
        elif kind == "DELAY":
            f.status = "DELAYED"
        elif kind == "COMPLETED":
            f.status = "COMPLETED"
            f.completed_at = time.time()
        f.incident = f"{operation['incident_type']} | {operation['resolution']}"
        self.app._complete_operational_report(f, operation, auto_print=True)
        self._render()


class CompanySettingsWindow(tk.Toplevel):
    """PDF raporlarda kullanılacak firma bilgilerini düzenleme penceresi."""

    BG="#0d1e30"; BG2="#102f4c"; FG="#eaf7ff"; MUT="#a8d8ef"; ACC="#24c7ff"

    FIELDS = [
        ("Firma Adı:", "name"),
        ("Slogan:", "slogan"),
        ("Adres:", "address"),
        ("Telefon:", "phone"),
        ("E-posta:", "email"),
        ("Web Sitesi:", "website"),
        ("Vergi Dairesi:", "tax_office"),
        ("Vergi No:", "tax_no"),
    ]

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.title("Firma Bilgileri (PDF Rapor Ayarları)")
        self.geometry("480x560"); self.configure(bg=self.BG)
        self.transient(app); self.lift(); self.focus_force()
        self._build()

    def _build(self):
        tk.Label(self, text="── FİRMA BİLGİLERİ ──", bg=self.BG, fg=self.ACC,
                 font=("Segoe UI",13,"bold")).pack(pady=(14,4))
        tk.Label(self, text="Bu bilgiler oluşturulan tüm PDF raporlarının başında gösterilir.",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9), wraplength=420).pack(pady=(0,12))

        f = tk.Frame(self, bg=self.BG); f.pack(fill="both", expand=True, padx=20)
        f.columnconfigure(1, weight=1)
        self._e = {}
        for r, (lbl, key) in enumerate(self.FIELDS):
            tk.Label(f, text=lbl, bg=self.BG, fg=self.MUT, font=("Segoe UI",10,"bold"),
                     anchor="w").grid(row=r, column=0, sticky="w", pady=5)
            e = tk.Entry(f, bg=self.BG2, fg=self.FG, insertbackground=self.FG,
                        relief="groove", font=("Segoe UI",10), bd=3)
            e.grid(row=r, column=1, sticky="ew", padx=(10,0), pady=5)
            e.insert(0, self.app.data.company.get(key, ""))
            self._e[key] = e

        bf = tk.Frame(self, bg=self.BG); bf.pack(pady=16)
        tk.Button(bf, text="✔ Kaydet", command=self._save, bg="#1aa8df", fg="#fff",
                  font=("Segoe UI",11,"bold"), relief="flat", pady=6, cursor="hand2").pack(side="left", padx=10)
        tk.Button(bf, text="✖ Kapat", command=self.destroy, bg="#123653", fg=self.FG,
                  font=("Segoe UI",11,"bold"), relief="flat", pady=6, cursor="hand2").pack(side="left", padx=10)

    def _save(self):
        data = {key: self._e[key].get().strip() for _lbl, key in self.FIELDS}
        self.app.data.update_company(data)
        mb.showinfo("Kaydedildi", "Firma bilgileri güncellendi. Yeni raporlarda kullanılacak.")
        self.destroy()

# ---------------------------------------------------------------------------
class SafetyCenter(tk.Toplevel):
    """Emniyet Merkezi — uçuş harekât ve kokpit karar destek araçları.

    Sekmeler: Yakıt Planı (ICAO) · METAR & Pist · Acil Divert · Trafik (TCAS/STCA)
              Kuş Riski · Ekip FTL · Motor Sağlığı (yalnızca bakım yetkisi)"""

    BG="#0d1e30"; BG2="#102f4c"; FG="#eaf7ff"; MUT="#a8d8ef"; ACC="#24c7ff"
    LEVEL_COL = {"LOSS":"#ff3df2","RA":"#ff5372","TA":"#ffb02e","PROXIMATE":"#ffe07a",
                 "MAYDAY_FUEL":"#ff5372","MINIMUM_FUEL":"#ffb02e","LOW":"#ffe07a","NORMAL":"#65f2b0"}

    def __init__(self, app: "App", tab: str = "fuel", flight: Optional[Flight] = None):
        super().__init__(app)
        self.app = app
        self.title("GÖKVATAN Emniyet Merkezi")
        self.geometry("1100x720"); self.minsize(960,620); self.configure(bg=self.BG)
        self.transient(app)
        self._style()
        tk.Label(self, text="EMNİYET MERKEZİ  ·  Karar Destek", bg=self.BG, fg=self.ACC,
                 font=("Segoe UI",15,"bold")).pack(pady=(12,0))
        tk.Label(self, text="Hesaplamalar ICAO/EASA kurallarının sadeleştirilmiş modelleridir; nihai karar yetkili personelindir.",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9)).pack(pady=(0,6))
        self.nb = ttk.Notebook(self); self.nb.pack(fill="both", expand=True, padx=12, pady=(0,12))
        self.tabs = {}
        for key, title, builder in [
            ("fuel","⛽ Yakıt Planı",self._tab_fuel), ("metar","🌦 METAR & Pist",self._tab_metar),
            ("divert","🚨 Acil Divert",self._tab_divert), ("traffic","✈ Trafik TCAS/STCA",self._tab_traffic),
            ("birds","🕊 Kuş Riski",self._tab_birds), ("ftl","🕑 Ekip FTL",self._tab_ftl),
        ] + ([("engine","🔧 Motor Sağlığı",self._tab_engine)] if app._has_permission("maintenance.view") else []):
            fr = tk.Frame(self.nb, bg=self.BG); self.nb.add(fr, text=title); self.tabs[key]=fr
            builder(fr)
        if tab in self.tabs: self.nb.select(self.tabs[tab])
        if flight is not None and hasattr(self, "div_flight"):
            self.div_flight.set(flight.ident)
            if tab == "divert": self._run_divert()
        self._live()

    # ── ortak
    def _style(self):
        st = ttk.Style(self)
        try: st.theme_use("clam")
        except tk.TclError: pass
        st.configure("TNotebook", background=self.BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=self.BG2, foreground=self.FG, padding=(12,6), font=("Segoe UI",9,"bold"))
        st.map("TNotebook.Tab", background=[("selected","#1670a8")])
        st.configure("Treeview", background=self.BG2, fieldbackground=self.BG2, foreground=self.FG, rowheight=24, font=("Segoe UI",9))
        st.configure("Treeview.Heading", background="#123653", foreground=self.FG, font=("Segoe UI",9,"bold"))
        st.configure("TCombobox", fieldbackground=self.BG2, background=self.BG2, foreground=self.FG)

    def _lbl(self, p, t, r, c, **kw):
        tk.Label(p, text=t, bg=self.BG, fg=self.MUT, font=("Segoe UI",9,"bold")).grid(row=r, column=c, sticky="w", padx=(0,6), pady=3, **kw)

    def _ent(self, p, r, c, default="", w=12):
        e = tk.Entry(p, bg=self.BG2, fg=self.FG, insertbackground=self.FG, relief="flat", bd=4, width=w, font=("Segoe UI",10))
        e.grid(row=r, column=c, sticky="w", pady=3); e.insert(0, default); return e

    def _combo(self, p, r, c, values, default="", w=22):
        v = tk.StringVar(value=default)
        cb = ttk.Combobox(p, textvariable=v, values=values, width=w, state="readonly")
        cb.grid(row=r, column=c, sticky="w", pady=3); return v

    def _out(self, p, h=12):
        t = tk.Text(p, bg=self.BG2, fg=self.FG, font=("Consolas",10), relief="flat", height=h, wrap="word", padx=8, pady=6)
        t.tag_config("warn", foreground="#ffb02e"); t.tag_config("bad", foreground="#ff5372"); t.tag_config("ok", foreground="#65f2b0")
        t.tag_config("h", foreground=self.ACC, font=("Consolas",10,"bold"))
        return t

    @staticmethod
    def _write(t: tk.Text, lines: list):
        t.configure(state="normal"); t.delete("1.0","end")
        for item in lines:
            text, tag = (item if isinstance(item, tuple) else (item, ""))
            t.insert("end", text + "\n", tag)
        t.configure(state="disabled")

    def _tree(self, p, cols, widths, height=10):
        tv = ttk.Treeview(p, columns=cols, show="headings", height=height)
        for c, w in zip(cols, widths):
            tv.heading(c, text=c); tv.column(c, width=w, anchor="w")
        for lvl, col in self.LEVEL_COL.items(): tv.tag_configure(lvl, foreground=col)
        return tv

    def _btn(self, p, text, cmd, r=None, c=None, **grid):
        b = tk.Button(p, text=text, command=cmd, bg="#1aa8df", fg="#fff", font=("Segoe UI",9,"bold"),
                      relief="flat", padx=12, pady=4, cursor="hand2")
        if r is not None: b.grid(row=r, column=c, **grid)
        return b

    def _iatas(self):
        return [f"{a.iata} - {a.name}" for a in avair.AIRPORTS]

    # ── Yakıt
    def _tab_fuel(self, fr):
        top = tk.Frame(fr, bg=self.BG); top.pack(fill="x", padx=12, pady=10)
        names = list(self.app.data.models)
        self.f_model = self._combo(top,0,1,names,names[5] if len(names)>5 else (names[0] if names else ""),28); self._lbl(top,"Uçak modeli",0,0)
        self.f_org = self._combo(top,1,1,self._iatas(),"ESB - Ankara Esenboğa",28); self._lbl(top,"Kalkış",1,0)
        self.f_dst = self._combo(top,2,1,self._iatas(),"IST - İstanbul Havalimanı",28); self._lbl(top,"Varış",2,0)
        self._lbl(top,"Seyir irtifası (ft)",0,2); self.f_alt = self._ent(top,0,3,"")
        self._lbl(top,"Karşı rüzgar (kt, kuyruk -)",1,2); self.f_hw = self._ent(top,1,3,"0")
        self._lbl(top,"Ekstra yakıt (kg)",2,2); self.f_extra = self._ent(top,2,3,"0")
        self._btn(top,"ICAO Yakıt Planı Hesapla",self._run_fuel,3,1,sticky="w",pady=6)
        self.f_out = self._out(fr, 13); self.f_out.pack(fill="x", padx=12)
        tk.Label(fr, text="UÇUŞ İÇİ YAKIT İZLEME (ICAO MINIMUM FUEL / MAYDAY FUEL)", bg=self.BG, fg=self.MUT,
                 font=("Segoe UI",9,"bold")).pack(anchor="w", padx=12, pady=(10,2))
        self.f_tree = self._tree(fr, ("Uçuş","Model","Faz","FOB kg","Varışa kg","İnişte kg","Final rezerv","Durum"),
                                 (80,150,80,80,80,80,90,320), 7)
        self.f_tree.pack(fill="both", expand=True, padx=12, pady=(0,8))

    def _run_fuel(self):
        m = self.app.data.get_model(self.f_model.get())
        a = avair.find(self.f_org.get()[:3]); b = avair.find(self.f_dst.get()[:3])
        if not (m and a and b):
            return mb.showwarning("Eksik", "Model, kalkış ve varış seçin.", parent=self)
        try:
            alt = float(self.f_alt.get()) if self.f_alt.get().strip() else None
            hw = float(self.f_hw.get() or 0); extra = float(self.f_extra.get() or 0)
        except ValueError:
            return mb.showerror("Hata", "Sayısal alanları kontrol edin.", parent=self)
        perf = avfuel.AircraftPerf.from_model(m)
        dist = avgeo.haversine_nm(a.pos, b.pos)
        alt_ap = min((x for x in avair.AIRPORTS if x.icao != b.icao and x.longest_rwy_m >= avair.required_runway_m(m.mtype, m.category)),
                     key=lambda x: avgeo.haversine_nm(x.pos, b.pos), default=None)
        alt_nm = avgeo.haversine_nm(b.pos, alt_ap.pos) if alt_ap else 100
        p = avfuel.plan(perf, dist, alt, hw, alt_nm, extra)
        lines = [(f"{m.name}  {a.iata}/{a.icao} → {b.iata}/{b.icao}   alternatif: {alt_ap.iata if alt_ap else '—'} ({alt_nm:.0f} NM)"
                  f"   final rezerv: {perf.reserve_min} dk", "h")]
        lines += [f"  {k:<17}{v}" for k, v in p.as_rows()]
        lines += [("  ⚠ " + w, "warn") for w in p.warnings]
        lines.append(("  ✔ Plan uygulanabilir" if p.feasible else "  ✖ Plan kapasiteyi aşıyor", "ok" if p.feasible else "bad"))
        self._write(self.f_out, lines)

    # ── METAR
    def _tab_metar(self, fr):
        top = tk.Frame(fr, bg=self.BG); top.pack(fill="x", padx=12, pady=10)
        self._lbl(top,"Meydan",0,0); self.m_ap = self._combo(top,0,1,self._iatas(),"ESB - Ankara Esenboğa",28)
        self._btn(top,"Canlı METAR Çek (aviationweather.gov)",self._fetch_metar,0,2,padx=8)
        self._lbl(top,"Azami yan rüzgar (kt)",1,0); self.m_xw = self._ent(top,1,1,"33",8)
        tk.Label(fr, text="Ham METAR (yapıştırın veya canlı çekin):", bg=self.BG, fg=self.MUT, font=("Segoe UI",9,"bold")).pack(anchor="w", padx=12)
        self.m_raw = tk.Text(fr, height=3, bg=self.BG2, fg="#ffe07a", insertbackground=self.FG, font=("Consolas",11), relief="flat", padx=6, pady=4)
        self.m_raw.pack(fill="x", padx=12)
        self.m_raw.insert("1.0", "LTAC 181350Z 21018G30KT 6000 -SHRA BKN025 SCT040CB 09/04 Q1012 TEMPO 3000 TSRA")
        self._btn(fr,"Çözümle",self._run_metar).pack(anchor="w", padx=12, pady=6)
        self.m_out = self._out(fr, 9); self.m_out.pack(fill="x", padx=12)
        self.m_tree = self._tree(fr, ("Pist","Manyetik baş","Karşı rüzgar kt","Yan rüzgar kt","Hamlede yan kt","Uygun"), (80,110,130,130,130,90), 8)
        self.m_tree.pack(fill="both", expand=True, padx=12, pady=8)

    def _fetch_metar(self):
        ap = avair.find(self.m_ap.get()[:3])
        if not ap: return
        self.m_raw.delete("1.0","end"); self.m_raw.insert("1.0", f"{ap.icao} için METAR alınıyor...")
        def work():
            raw = avwx.fetch_metar(ap.icao)
            self.after(0, lambda: self._metar_ready(ap, raw))
        threading.Thread(target=work, daemon=True).start()

    def _metar_ready(self, ap, raw):
        if not self.winfo_exists(): return
        self.m_raw.delete("1.0","end")
        if not raw:
            self.m_raw.insert("1.0", f"{ap.icao} 000000Z 00000KT 9999 NSC 15/05 Q1013")
            return mb.showwarning("METAR", "Canlı METAR alınamadı (internet/servis). Örnek değer konuldu; ham METAR yapıştırabilirsiniz.", parent=self)
        self.m_raw.insert("1.0", raw); self._run_metar()

    def _run_metar(self):
        raw = self.m_raw.get("1.0","end").strip()
        m = avwx.parse_metar(raw)
        ap = avair.find(m.station) or avair.find(self.m_ap.get()[:3])
        try: xw = float(self.m_xw.get())
        except ValueError: xw = 33.0
        cat_tag = {"VFR":"ok","MVFR":"warn","IFR":"bad","LIFR":"bad"}[m.category]
        lines = [(m.describe(), "h"), (f"Uçuş kategorisi: {m.category}   Tavan: {m.ceiling_ft or 'yok'} ft   Görüş: {m.visibility_m} m", cat_tag)]
        if ap and m.qnh_hpa and m.temp_c is not None:
            da = avwx.density_altitude_ft(ap.elev_ft, m.qnh_hpa, m.temp_c)
            lines.append((f"Yoğunluk irtifası: {da:,.0f} ft  (meydan rakımı {ap.elev_ft:,} ft)", "warn" if da - ap.elev_ft > 2000 else ""))
        lines += [("⚠ " + h, "warn") for h in m.has_hazard]
        if m.trend: lines.append(f"Trend: {m.trend}")
        self._write(self.m_out, lines)
        self.m_tree.delete(*self.m_tree.get_children())
        if ap:
            for r in avwx.runway_winds(m, ap.runway_headings(), xw):
                tag = "NORMAL" if r.within_limit else "RA"
                self.m_tree.insert("", "end", values=(r.runway, f"{r.heading:03.0f}°", f"{r.headwind:+.0f}", f"{r.crosswind:+.0f}",
                                                       f"{r.gust_crosswind:.0f}", "✔" if r.within_limit else "✖ limit dışı"), tags=(tag,))

    # ── Divert
    def _tab_divert(self, fr):
        top = tk.Frame(fr, bg=self.BG); top.pack(fill="x", padx=12, pady=10)
        ids = [f.ident for f in self.app.data.flights]
        self._lbl(top,"Uçuş",0,0); self.div_flight = self._combo(top,0,1,ids,ids[0] if ids else "",16)
        self._lbl(top,"Acil durum",0,2); self.div_kind = self._combo(top,0,3,list(avdiv.URGENCY),"Motor arızası",26)
        self.div_mil = tk.BooleanVar(value=True)
        tk.Checkbutton(top, text="Askerî meydanlar dahil", variable=self.div_mil, bg=self.BG, fg=self.FG, selectcolor=self.BG2,
                       activebackground=self.BG).grid(row=0, column=4, padx=10)
        self._btn(top,"Alternatifleri Hesapla",self._run_divert,0,5,padx=6)
        self.div_info = tk.Label(fr, text="", bg=self.BG, fg=self.FG, font=("Segoe UI",10), justify="left", anchor="w")
        self.div_info.pack(fill="x", padx=12)
        self.div_tree = self._tree(fr, ("Meydan","ICAO","Mesafe NM","Kerteriz","ETA dk","Puan","Ulaşılabilir","Notlar"),
                                   (180,60,80,70,60,60,90,420), 9)
        self.div_tree.pack(fill="both", expand=True, padx=12, pady=8)
        bot = tk.Frame(fr, bg=self.BG); bot.pack(fill="x", padx=12, pady=(0,10))
        self._btn(bot,"Seçili Meydana Divert Rotası Uygula",self._apply_divert).pack(side="left")
        tk.Label(bot, text="  ATC: MAYDAY/PAN PAN · Transponder 7700 · Kaptan son karar mercii", bg=self.BG, fg=self.MUT,
                 font=("Segoe UI",9)).pack(side="left")
        self._div_opts = []

    def _flight(self, ident):
        return next((f for f in self.app.data.flights if f.ident == ident), None)

    def _run_divert(self):
        f = self._flight(self.div_flight.get())
        if not f: return
        m = self.app.data.get_model(f.model)
        st = self.app.sim.state.get(f.ident)
        req = avair.required_runway_m(m.mtype if m else "", f.kind)
        gs = st.gs_kt if st and st.gs_kt else (m.speed_kt if m else 300)
        fob = st.fob_kg if st else None
        perf = avfuel.AircraftPerf.from_model(m) if m else None
        metars = {i: avwx.parse_metar(r) for i, r in self.app.metar_cache.items() if r}
        self._div_opts = avdiv.advise((f.lat, f.lon), gs, req, self.div_kind.get(), fob, m.fuel_kgh if m else None,
                                      perf.reserve_min if perf else 30, metars, allow_military=self.div_mil.get() or f.kind == "military")
        self.div_info.configure(text=f"{f.ident} {f.callsign}  ·  {f.lat:.2f}N {f.lon:.2f}E  FL{f.altitude//100:03d}  GS {gs:.0f} kt  ·  "
                                     f"gerekli pist ≥ {req} m  ·  FOB {fob:,.0f} kg" if fob is not None else f"{f.ident}")
        self.div_tree.delete(*self.div_tree.get_children())
        for i, o in enumerate(self._div_opts):
            self.div_tree.insert("", "end", iid=str(i), values=(o.airport.name, o.airport.icao, f"{o.distance_nm:.0f}", f"{o.bearing:03.0f}°",
                                 f"{o.eta_min:.0f}", f"{o.score:.0f}", "✔" if o.reachable else "✖", "; ".join(o.notes)),
                                 tags=("NORMAL" if o.reachable else "RA",))

    def _apply_divert(self):
        sel = self.div_tree.selection()
        f = self._flight(self.div_flight.get())
        if not sel or not f: return mb.showwarning("Seçim", "Önce bir alternatif meydan seçin.", parent=self)
        if not self.app._require_permission("flights.manage"): return
        o = self._div_opts[int(sel[0])]
        if not mb.askyesno("Divert", f"{f.ident} → {o.airport.iata} ({o.airport.name}) divert rotası uygulansın mı?", parent=self): return
        old = f.dest
        f.route = [(round(f.lat,4), round(f.lon,4)), (o.airport.lat, o.airport.lon)]
        f.dest = o.airport.iata
        f.incident = f"DIVERT {old}→{o.airport.iata}: {self.div_kind.get()}"
        self.app.sim.reset(f.ident)
        self.app.data.update(f)
        self.app.oplog.write(f.ident, "DIVERT", {"from": old, "to": o.airport.icao, "reason": self.div_kind.get(),
                                                 "eta_min": o.eta_min, "operator": self.app.actor.staff_id if self.app.actor else ""})
        mb.showinfo("Divert", f"{f.ident} yeni varış: {o.airport.iata}. Operasyon kaydı yazıldı.", parent=self)

    # ── Trafik
    def _tab_traffic(self, fr):
        tk.Label(fr, text="Ayrım minimumu: 5 NM yatay / 1000 ft dikey (ICAO Doc 4444).  TA/RA eşikleri TCAS II v7.1 duyarlılık seviyelerine göre.",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9)).pack(anchor="w", padx=12, pady=8)
        self.t_tree = self._tree(fr, ("Seviye","Uçak A","Uçak B","Menzil NM","CPA sn","CPA NM","Dikey CPA ft","Manevra A","Manevra B"),
                                 (80,90,90,80,70,70,90,160,160), 14)
        self.t_tree.pack(fill="both", expand=True, padx=12, pady=4)
        self.t_sum = tk.Label(fr, text="", bg=self.BG, fg=self.FG, font=("Segoe UI",10,"bold")); self.t_sum.pack(anchor="w", padx=12, pady=6)

    # ── Kuş
    def _tab_birds(self, fr):
        tk.Label(fr, text=f"Mevsimsel göç seviyesi: {avbird.season_level()}  ·  Risk = irtifa × mevsim × saat × koridora yakınlık",
                 bg=self.BG, fg=self.MUT, font=("Segoe UI",9)).pack(anchor="w", padx=12, pady=8)
        self.b_tree = self._tree(fr, ("Uçuş","İrtifa ft","Risk","Skor","Koridor","Mesafe NM","Öneri"), (90,80,90,60,150,80,480), 14)
        self.b_tree.tag_configure("ÇOK YÜKSEK", foreground="#ff5372"); self.b_tree.tag_configure("YÜKSEK", foreground="#ffb02e")
        self.b_tree.tag_configure("ORTA", foreground="#ffe07a"); self.b_tree.tag_configure("DÜŞÜK", foreground="#65f2b0")
        self.b_tree.pack(fill="both", expand=True, padx=12, pady=4)

    # ── FTL
    def _tab_ftl(self, fr):
        top = tk.Frame(fr, bg=self.BG); top.pack(fill="x", padx=12, pady=10)
        self._lbl(top,"Göreve başlama (SS:DD)",0,0); self.l_start = self._ent(top,0,1,"06:30",8)
        self._lbl(top,"Sektör (iniş) sayısı",1,0); self.l_sec = self._ent(top,1,1,"4",8)
        self._lbl(top,"Planlanan FDP (saat)",2,0); self.l_hrs = self._ent(top,2,1,"11.5",8)
        self._lbl(top,"Önceki görev bitişi (SS:DD, dün)",0,2); self.l_prev_end = self._ent(top,0,3,"20:00",8)
        self._lbl(top,"Önceki görev süresi (saat)",1,2); self.l_prev_len = self._ent(top,1,3,"10",8)
        self._lbl(top,"Son 7 gün görev (saat, dün hariç)",2,2); self.l_7d = self._ent(top,2,3,"38",8)
        self.l_home = tk.BooleanVar(value=True)
        tk.Checkbutton(top, text="Ana üste (home base)", variable=self.l_home, bg=self.BG, fg=self.FG, selectcolor=self.BG2,
                       activebackground=self.BG).grid(row=3, column=0, sticky="w")
        self._btn(top,"EASA FTL Kontrol",self._run_ftl,3,1,sticky="w",pady=6)
        self.l_out = self._out(fr, 16); self.l_out.pack(fill="both", expand=True, padx=12, pady=(0,12))

    def _run_ftl(self):
        try:
            hh, mm = map(int, self.l_start.get().split(":"))
            start = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            sectors = int(self.l_sec.get()); minutes = int(float(self.l_hrs.get().replace(",", ".")) * 60)
            history = []
            if self.l_prev_end.get().strip():
                ph, pm = map(int, self.l_prev_end.get().split(":"))
                pend = (start - timedelta(days=1)).replace(hour=ph, minute=pm)
                if pend >= start: pend -= timedelta(days=1)
                plen = float(self.l_prev_len.get().replace(",", "."))
                history.append(avftl.Duty(pend - timedelta(hours=plen), pend, int(plen * 40), 2))
            prior7 = float(self.l_7d.get().replace(",", ".") or 0)
            if prior7 > 0:
                # önceki 7 günün görevi (dünkü hariç) — tek blok olarak modellenir
                s7 = start - timedelta(days=6)
                history.append(avftl.Duty(s7, s7 + timedelta(hours=prior7), int(prior7 * 40), 4))
        except (ValueError, IndexError):
            return mb.showerror("Hata", "Saat SS:DD, diğer alanlar sayı olmalı.", parent=self)
        r = avftl.assess(start, minutes, sectors, history, self.l_home.get())
        tag = "ok" if r.risk == "DÜŞÜK" else ("warn" if r.risk in ("ORTA", "YÜKSEK") else "bad")
        self._write(self.l_out, [
            ("EASA ORO.FTL — Uçuş Görev Süresi Değerlendirmesi", "h"),
            f"  Göreve başlama     : {start:%H:%M}   Sektör: {sectors}",
            f"  Azami FDP (205)    : {r.max_fdp_min//60}:{r.max_fdp_min%60:02d}",
            f"  Planlanan FDP      : {minutes//60}:{minutes%60:02d}   ({minutes/r.max_fdp_min*100:.0f}% kullanım)",
            f"  WOCL (02-06) çakış.: {r.wocl_min} dk",
            f"  Kümülatif görev    : 7g {r.duty_7d_h} sa / 14g {r.duty_14d_h} sa / 28g {r.duty_28d_h} sa",
            f"  Asgari dinlenme    : {r.min_rest_h:.1f} sa  → {'✔ sağlandı' if r.rest_before_ok else '✖ sağlanmadı'}",
            (f"  YORGUNLUK RİSKİ    : {r.risk}", tag), "",
        ] + [("  • " + x, "warn" if not r.fdp_ok else "") for x in r.findings])

    # ── Motor
    def _tab_engine(self, fr):
        top = tk.Frame(fr, bg=self.BG); top.pack(fill="x", padx=12, pady=10)
        self._lbl(top,"Tescil / Motor",0,0); self.e_tail = self._ent(top,0,1,"TC-GVA",12)
        self._lbl(top,"Senaryo",0,2)
        self.e_scn = self._combo(top,0,3,["Normal yıpranma","Hızlı EGT kaybı","Kuş yutma (titreşim sıçraması)"],"Hızlı EGT kaybı",28)
        self._btn(top,"Trend Analizi",self._run_engine,0,4,padx=8)
        self.e_cv = tk.Canvas(fr, height=220, bg=self.BG2, highlightthickness=0); self.e_cv.pack(fill="x", padx=12, pady=6)
        self.e_out = self._out(fr, 9); self.e_out.pack(fill="both", expand=True, padx=12, pady=(0,12))

    def _run_engine(self):
        tail = self.e_tail.get().strip().upper() or "TC-GVA"
        scn = self.e_scn.get()
        deg, ev = {"Normal yıpranma": (-3.0, None), "Hızlı EGT kaybı": (-15.0, None)}.get(scn, (-5.0, 110))
        samples = avhealth.synthetic(tail, 150, deg, 40, ev, seed=sum(map(ord, tail)))
        r = avhealth.analyse(f"{tail} #1", samples)
        cv = self.e_cv; cv.delete("all"); cv.update_idletasks()
        W, H = max(cv.winfo_width(), 600), 220; pad = 40
        ys = [s.egt_margin_c for s in samples]; lo, hi = min(min(ys), 10) - 2, max(ys) + 2
        X = lambda i: pad + i * (W - 2 * pad) / (len(samples) - 1)
        Y = lambda v: H - pad + (pad * 2 - H) * (v - lo) / (hi - lo)
        cv.create_line(pad, Y(15), W - pad, Y(15), fill="#ff5372", dash=(6, 4))
        cv.create_text(W - pad, Y(15) - 8, text="limit 15°C", fill="#ff5372", anchor="e", font=("Segoe UI", 8))
        pts = []
        for i, v in enumerate(ys): pts += [X(i), Y(v)]
        cv.create_line(*pts, fill="#24c7ff", width=2)
        slope, icpt = avhealth.linear_fit([s.cycle for s in samples], ys)
        c0, c1 = samples[0].cycle, samples[-1].cycle
        cv.create_line(X(0), Y(slope * c0 + icpt), X(len(samples) - 1), Y(slope * c1 + icpt), fill="#ffe07a", width=2, dash=(4, 3))
        cv.create_text(pad, 14, text="EGT marjı (°C) — çevrim", fill=self.MUT, anchor="w", font=("Segoe UI", 9, "bold"))
        tag = {"NORMAL": "ok", "İZLEMEDE": "warn"}.get(r.status, "bad")
        self._write(self.e_out, [(f"{r.engine}  —  durum: {r.status}", tag),
                                 f"  EGT marjı eğilimi : {r.egt_slope_per_1000:+.1f} °C / 1000 çevrim",
                                 f"  Limite kalan      : {r.cycles_to_limit if r.cycles_to_limit is not None else '—'} çevrim",
                                 f"  Son değer         : {ys[-1]:.1f} °C  ·  titreşim {samples[-1].vib_ips:.2f} ips"]
                                + [("  ⚠ " + a, "warn") for a in (r.vib_anomalies + r.oil_findings)[:6]]
                                + [("  Öneri: " + r.recommendation, "h")])

    # ── canlı yenileme
    def _live(self):
        if not self.winfo_exists(): return
        app = self.app
        self.t_tree.delete(*self.t_tree.get_children())
        for a in app.advisories:
            self.t_tree.insert("", "end", values=(a.level, a.a, a.b, f"{a.range_nm:.1f}", f"{a.t_cpa_s:.0f}", f"{a.hmd_nm:.1f}",
                                                  f"{a.vsep_cpa_ft:+.0f}", a.action_a, a.action_b), tags=(a.level,))
        n_ra = sum(1 for a in app.advisories if a.level in ("RA", "LOSS"))
        self.t_sum.configure(text=f"{len(app.advisories)} tavsiye · {n_ra} RA/ayrım kaybı" if app.advisories else "✔ Çatışma yok",
                             fg="#ff5372" if n_ra else "#65f2b0")
        self.f_tree.delete(*self.f_tree.get_children())
        for f in app.data.flights:
            fs = app.fuel_status.get(f.ident); st = app.sim.state.get(f.ident)
            if not fs or not st: continue
            self.f_tree.insert("", "end", values=(f.ident, f.model, st.phase, f"{fs.fob_kg:,}", f"{fs.burn_to_dest_kg:,}",
                                                  f"{fs.landing_fuel_kg:,}", f"{fs.final_reserve_kg:,}", fs.message), tags=(fs.level,))
        self.b_tree.delete(*self.b_tree.get_children())
        for f in app.data.flights:
            r = avbird.point_risk((f.lat, f.lon), f.altitude, BIRD_ROUTES)
            self.b_tree.insert("", "end", values=(f.ident, f"{f.altitude:,}", r.level, f"{r.score:.2f}", r.corridor or "—",
                                                  f"{r.corridor_nm:.0f}", r.advice), tags=(r.level,))
        self.after(1500, self._live)


class App(tk.Tk):
    LAT=(34.0,43.0); LON=(24.0,45.0); ZR=(5,9)
    ALERT_CD=7; PROX=16; SWEEP=6; TICK=500; LBL_GAP=100

    def __init__(self):
        super().__init__()
        self.title("GÖKVATAN v4.0 | Uçuş Radar ve Emniyet Sistemi")
        self.geometry("1366x768"); self.minsize(1100,680)
        self.configure(bg=C["sky2"])
        if IS_WINDOWS:
            # Windows'ta -fullscreen taskbar'ı gizler; maksimize daha profesyonel davranır
            self.state("zoomed")
        else:
            self.attributes("-fullscreen", True)

        self.data=DataMgr(); self.tiles=Tiles(); self.snd=Sound(); self.pdf=PDF()
        self.oplog=OperationLog(); self.printer=PrintDispatcher()
        self.logo=LogoLoader()
        self.route_planner = RoutePlanner(ZONES, BIRD_ROUTES)
        # v4.0: simülasyon, trafik ve yakıt durumu
        self.sim = Simulator(time_scale=20.0, loop=True)
        self.advisories: list = []
        self.fuel_status: dict = {}
        self.zone_warn: dict = {}
        self.metar_cache: dict = {}
        self.wx_summary = "Hava verisi bekleniyor..."
        self._last_tick = time.time(); self._last_snapshot = 0.0; self._last_ra: set = set()
        self._ra_pairs: dict = {}   # (a,b) -> (a yönü, b yönü): "clear of conflict" olana kadar korunur
        threading.Thread(target=self._load_weather, daemon=True).start()

        self.clat=39.05; self.clon=34.75; self.zoom=6
        self.mode="military"; self.lang="TR"
        self.intro=True; self.sound=True; self.closed=True; self.birds=True; self.trails=True
        self.credits=False
        self.drag=None; self._imgs=[]; self.last_alert=0.0
        self.sweep=0.0; self.popup:Optional[str]=None
        self.actor: Optional[Actor] = None

        # Harita üzerinden nokta seçme modu (Editor tarafından tetiklenir)
        self._map_pick_cb = None  # type: Optional[callable]

        self.cv=tk.Canvas(self,highlightthickness=0,bg=C["sky"])
        self.cv.pack(fill="both",expand=True)
        self.bind("<Escape>",self._toggle_fullscreen_off)
        self.bind("<F11>",self._toggle_fullscreen)
        self.bind("<Configure>",lambda _:self.draw())
        self.cv.bind("<ButtonPress-1>",self._press)
        self.cv.bind("<B1-Motion>",self._drag)
        self.cv.bind("<ButtonRelease-1>",lambda _:setattr(self,"drag",None))
        self.cv.bind("<MouseWheel>",self._wheel)
        self.cv.bind("<Button-4>",lambda e:self._zoom(1,e.x,e.y))
        self.cv.bind("<Button-5>",lambda e:self._zoom(-1,e.x,e.y))
        self.draw()
        self.after(50, self._open_access_login)
        self.after(self.TICK,self._tick)

    def _open_access_login(self) -> None:
        """The legacy radar cannot be used until a persistent staff account signs in."""
        CockpitLogin(self, self._on_login, self.destroy)

    def _on_login(self, actor: Actor) -> None:
        self.actor = actor
        self.title(f"GÖKVATAN v4.0 | {actor.role_label} | {actor.full_name}")
        self.draw()

    def _has_permission(self, permission: str) -> bool:
        if self.actor is None:
            return False
        try:
            require(self.actor, permission)
            return True
        except AuthorizationError:
            return False

    def _require_permission(self, permission: str) -> bool:
        if self._has_permission(permission):
            return True
        mb.showerror("Yetkisiz Erişim", "Bu rol bu GÖKVATAN modülüne erişemiyor.")
        return False

    # ── harita-tıklama-ile-koordinat-seçme köprüsü (Editor için)
    def start_map_pick(self, callback) -> None:
        """Editor penceresi, kullanıcının haritaya tıklamasını beklemek için çağırır."""
        self._map_pick_cb = callback
        self.config(cursor="crosshair")
        self.cv.config(cursor="crosshair")

    def cancel_map_pick(self) -> None:
        self._map_pick_cb = None
        self.config(cursor="")
        self.cv.config(cursor="")

    # ── koordinat
    def ll2s(self,la,lo):
        w=max(self.cv.winfo_width(),1); h=max(self.cv.winfo_height(),1)
        cx,cy=ll2w(self.clat,self.clon,self.zoom); wx,wy=ll2w(la,lo,self.zoom)
        return wx-cx+w/2, wy-cy+h/2
    def s2ll(self,x,y):
        w=max(self.cv.winfo_width(),1); h=max(self.cv.winfo_height(),1)
        cx,cy=ll2w(self.clat,self.clon,self.zoom)
        return w2ll(cx+x-w/2,cy+y-h/2,self.zoom)
    def _pt(self,x,y,r): return r[0]<=x<=r[2] and r[1]<=y<=r[3]

    def _toggle_fullscreen(self, _e=None) -> None:
        if IS_WINDOWS:
            cur = self.state()
            self.state("normal" if cur == "zoomed" else "zoomed")
        else:
            self.attributes("-fullscreen", not bool(self.attributes("-fullscreen")))

    def _toggle_fullscreen_off(self, _e=None) -> None:
        if IS_WINDOWS:
            self.state("normal")
        else:
            self.attributes("-fullscreen", False)


    # ── olaylar
    def _press(self,e):
        if self.actor is None:
            return
        if not self._has_permission("radar.view"):
            self._restricted_click(e.x, e.y)
            return
        # Editor'den bir koordinat bekleniyorsa, tıklama önce ona gider
        if self._map_pick_cb is not None:
            lat, lon = self.s2ll(e.x, e.y)
            cb = self._map_pick_cb
            self.cancel_map_pick()
            cb(lat, lon)
            return
        self.drag=(e.x,e.y,self.clat,self.clon)
        if self.intro: self._intro_click(e.x,e.y)
        else: self._hud_click(e.x,e.y)
    def _drag(self,e):
        if self.intro or not self.drag: return
        sx,sy,la,lo=self.drag
        cx,cy=ll2w(la,lo,self.zoom)
        nl,nlo=w2ll(cx-(e.x-sx),cy-(e.y-sy),self.zoom)
        self.clat=clamp(nl,*self.LAT); self.clon=clamp(nlo,*self.LON); self.draw()
    def _wheel(self,e): self._zoom(1 if e.delta>0 else -1,e.x,e.y)
    def _zoom(self,d,x,y):
        if self.intro or not self._has_permission("radar.view"): return
        pv=self.s2ll(x,y); self.zoom=int(clamp(self.zoom+d,*self.ZR))
        ax,ay=self.ll2s(*pv); cx,cy=ll2w(self.clat,self.clon,self.zoom)
        self.clat,self.clon=w2ll(cx+ax-x,cy+ay-y,self.zoom); self.draw()

    def _intro_click(self,x,y):
        w,h=self.cv.winfo_width(),self.cv.winfo_height()
        if self.credits:
            if self._pt(x,y,(76,h-88,250,h-44)):
                self.credits=False; self.draw()
            return
        for mode,r in self._cards(w,h).items():
            if self._pt(x,y,r): self.mode=mode; self.draw(); return
        if self._pt(x,y,(76,h-96,248,h-50)): self.sound=True; self._start()
        elif self._pt(x,y,(264,h-96,452,h-50)): self.sound=False; self._start()
        elif self._pt(x,y,(468,h-96,640,h-50)): self.credits=True; self.draw()

    def _hud_click(self,x,y):
        w,h=self.cv.winfo_width(),self.cv.winfo_height()
        pw=min(300,w-32)
        for k,r in self._lbtns(pw,16).items():
            if k.startswith("_"): continue
            if self._pt(x,y,r): self._btn(k); return
        if x>w-340: self._list_click(y)

    def _btn(self,k):
        if not self._has_permission("radar.view"):
            return
        if k in MODES: self.mode=k
        elif k=="menu": self.intro=True
        elif k=="sound": self.sound=not self.sound
        elif k=="closed": self.closed=not self.closed
        elif k=="birds": self.birds=not self.birds
        elif k=="trails": self.trails=not self.trails
        elif k=="add":
            if self._require_permission("flights.manage"): self._editor()
        elif k=="track": self._open_tracking()
        elif k=="company": self._open_company_settings()
        elif k=="ai": open_cockpit_ai(self, self.actor)
        elif k=="safety": self._open_safety()
        elif k in TRANSLATIONS: self.lang=k
        self.draw()

    def _list_click(self,y):
        top=140; row_h=68
        idx=int((y-top)//row_h)
        vis=[f for f in self.data.flights if f.kind==self.mode]
        if 0<=idx<len(vis):
            f=vis[idx]; self.clat=f.lat; self.clon=f.lon
            self.zoom=max(self.zoom,8); self.popup=f.ident
            if self.sound: self.snd.alert()
            self.draw()

    def _start(self):
        self.intro=False
        self.credits=False
        if self.sound: self.snd.sweep()
        self.draw()

    def _editor(self,f=None):
        if not self._require_permission("flights.manage"): return
        w=Editor(self,f); self.wait_window(w)
        if w.result:
            if f: self.data.update(w.result)
            else: self.data.add(w.result)
            self.draw()

    def _del(self,ident):
        if not self._require_permission("flights.manage"): return
        if not mb.askyesno("Sil",f"{ident} silinsin mi?"): return
        f=next((x for x in self.data.flights if x.ident==ident),None)
        if f:
            try:
                p=self.pdf.make(f,self.data.get_model(f.model),self.data.company)
                f.last_report = str(p); self.data.update(f)
                self.oplog.write(f.ident, "SILME_ONCESI_PDF", {"pdf": str(p)})
                ok, msg = self.printer.print_pdf(p, f.ident)
                self.oplog.write(f.ident, "YAZDIRMA", {"ok": ok, "message": msg, "pdf": str(p)})
                if mb.askyesno("Rapor Oluşturuldu",f"PDF kaydedildi:\n{p}\n\nŞimdi açılsın mı?"):
                    self._open_file(p)
            except Exception as ex: mb.showwarning("Rapor hatası",str(ex))
        self.data.remove(ident)
        if self.popup==ident: self.popup=None
        self.draw()

    def _rpt(self,f):
        if not self._require_permission("flights.manage"): return
        try:
            p=self.pdf.make(f,self.data.get_model(f.model),self.data.company)
            f.last_report = str(p); self.data.update(f)
            self.oplog.write(f.ident, "PDF_RAPOR", {"pdf": str(p)})
            ok, msg = self.printer.print_pdf(p, f.ident)
            self.oplog.write(f.ident, "YAZDIRMA", {"ok": ok, "message": msg, "pdf": str(p)})
            if mb.askyesno("Rapor Oluşturuldu",f"PDF kaydedildi:\n{p}\n\nŞimdi açılsın mı?"):
                self._open_file(p)
        except Exception as ex: mb.showerror("Rapor hatası",str(ex))

    def _complete_operational_report(self, f: Flight, operation: dict, auto_print: bool = True) -> Optional[Path]:
        if not self._require_permission("flights.manage"): return None
        try:
            p = self.pdf.make(f, self.data.get_model(f.model), self.data.company, operation)
            f.last_report = str(p)
            self.data.update(f)
            self.oplog.write(f.ident, "OPERASYON_RAPORU", {"pdf": str(p), "operation": operation})
            if auto_print:
                ok, msg = self.printer.print_pdf(p, f.ident)
                self.oplog.write(f.ident, "YAZDIRMA", {"ok": ok, "message": msg, "pdf": str(p)})
            mb.showinfo("Operasyon Raporu", f"PDF oluşturuldu:\n{p}\n\nLog kaydı yazıldı ve yazdırma kuyruğu tetiklendi.")
            return p
        except Exception as ex:
            self.oplog.write(f.ident, "RAPOR_HATASI", {"error": str(ex)})
            mb.showerror("Operasyon Raporu Hatası", str(ex))
            return None

    def _open_tracking(self, flight: Optional[Flight] = None) -> None:
        if not self._require_permission("radar.view"): return
        FlightTrackingWindow(self, flight)

    def _open_safety(self, tab: str = "fuel", flight: Optional[Flight] = None) -> None:
        if not self._require_permission("safety.view"): return
        SafetyCenter(self, tab, flight)

    # ── v4.0: hava verisi, bağlam, canlı durum
    def _load_weather(self) -> None:
        """Ana meydanların METAR'ı ve seyir seviyesi rüzgarı (arka planda, ağ yoksa sessizce geçer)."""
        for icao in ("LTAC", "LTFM", "LTFJ", "LTBJ", "LTAI"):
            raw = avwx.fetch_metar(icao, timeout=4)
            if raw: self.metar_cache[icao] = raw
        raw = self.metar_cache.get("LTAC")
        if raw:
            m = avwx.parse_metar(raw)
            wind = "değişken" if m.wind_dir is None else f"{m.wind_dir:03d}°/{m.wind_kt} kt"
            self.wx_summary = f"ESB {m.category} · {wind}"
        else:
            self.wx_summary = "METAR yok (çevrimdışı)"
        try:
            wdir, wkt = self.route_planner.fetch_winds_aloft(39.0, 34.0, 33_000)
            self.sim.set_wind(wdir, wkt)
            self.wx_summary += f" · FL330 {wdir:03.0f}°/{wkt:.0f} kt"
        except Exception:
            pass

    def _block_fuel(self, f: Flight, m) -> Optional[float]:
        if not m or len(f.route) < 2: return None
        perf = avfuel.AircraftPerf.from_model(m)
        total = avgeo.route_length_nm(f.route)
        # Dispeçer planı bilinen yüksek irtifa rüzgarını içerir: bacak ağırlıklı ortalama karşı rüzgar
        hw = sum(avgeo.wind_components(self.sim.wind_dir, self.sim.wind_kt, avgeo.initial_bearing(a, b))[0]
                 * avgeo.haversine_nm(a, b) for a, b in zip(f.route, f.route[1:])) / max(total, 1e-6)
        p = avfuel.plan(perf, total, f.altitude, headwind_kt=hw)
        return p.total - p.taxi          # kalkış yakıtı: taksi yerde yakıldı

    def cockpit_context(self) -> dict:
        """CockpitAI ve localhost köprüsü için canlı operasyon anlık görüntüsü."""
        flights = []
        for f in self.data.flights:
            m = self.data.get_model(f.model); st = self.sim.state.get(f.ident); fs = self.fuel_status.get(f.ident)
            flights.append({
                "ident": f.ident, "callsign": f.callsign, "kind": f.kind, "model": f.model,
                "origin": f.origin, "dest": f.dest, "status": f.status,
                "lat": round(f.lat, 4), "lon": round(f.lon, 4), "alt": f.altitude, "heading": round(f.heading),
                "gs": round(st.gs_kt) if st else f.speed, "vs_fpm": round(st.vs_fpm) if st else 0,
                "phase": st.phase if st else "", "remaining_nm": round(st.remaining_nm, 1) if st else None,
                "eta_min": self.sim.eta_minutes(f.ident), "fob_kg": round(st.fob_kg) if st else None,
                "burn_kgh": m.fuel_kgh if m else None,
                "req_rwy_m": avair.required_runway_m(m.mtype if m else "", f.kind),
                "fuel_status": fs.level if fs else "?",
                "fuel_status_detail": fs.__dict__ if fs else None,
                "zone_warning": self.zone_warn.get(f.ident),
            })
        return {"ts": time.time(), "flights": flights,
                "models": {n: {"name": n, "fuel_kgh": m.fuel_kgh, "speed_kt": m.speed_kt, "alt_ft": m.alt_ft,
                               "range_nm": m.range_nm, "mtype": m.mtype} for n, m in self.data.models.items()},
                "advisories": [a.text() for a in self.advisories],
                "zones": [z.label() + ("" if z.is_active() else " (pasif)") for z in ZONES]}

    def _write_snapshot(self) -> None:
        try:
            p = cpaths.live_state_file()
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cockpit_context(), ensure_ascii=False, default=str), "utf-8")
            tmp.replace(p)
        except Exception:
            pass

    def _open_company_settings(self) -> None:
        if not self._require_permission("flights.manage"): return
        CompanySettingsWindow(self)

    @staticmethod
    def _open_file(path: Path) -> None:
        """Dosyayı işletim sisteminin varsayılan uygulamasıyla açar."""
        try:
            if IS_WINDOWS:
                import os
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(path)])
        except Exception:
            pass

    # ── ana çizim
    def draw(self):
        self.cv.delete("all"); self._imgs.clear()
        w=max(self.cv.winfo_width(),1); h=max(self.cv.winfo_height(),1)
        if self.actor is None:
            self._draw_access_gate(w, h)
            return
        if not self._has_permission("radar.view"):
            self._draw_restricted_workspace(w, h)
            return
        self._map(w,h)
        if self.intro: self._draw_intro(w,h)
        else: self._overlays(w,h); self._hud(w,h)

    def _draw_access_gate(self, w, h):
        self.cv.create_rectangle(0, 0, w, h, fill="#071728", outline="")
        self.cv.create_text(w/2, h/2-30, text="GÖKVATAN GÜVENLİ ERİŞİM", fill=C["acc"], font=("Segoe UI", 20, "bold"))
        self.cv.create_text(w/2, h/2+8, text="Sicil numarası ve erişim PIN'i ile giriş yapın.", fill=C["muted"], font=("Segoe UI", 11))

    def _draw_restricted_workspace(self, w, h):
        self.cv.create_rectangle(0, 0, w, h, fill="#071728", outline="")
        self.cv.create_rectangle(0, 0, w, 92, fill="#081b2c", outline="")
        logo_img = self.logo.get(58)
        if logo_img:
            self._imgs.append(logo_img)
            self.cv.create_image(34, 46, image=logo_img, anchor="w")
        self.cv.create_text(118, 35, text="GÖKVATAN", anchor="w", fill=C["white"], font=("Segoe UI", 18, "bold"))
        self.cv.create_text(118, 58, text=f"{self.actor.role_label} güvenli çalışma alanı", anchor="w", fill=C["muted"], font=("Segoe UI", 9))
        profile = {
            "cybersecurity": ("SİBER GÜVENLİK OPERASYON MASASI", "Güvenlik olayları, denetim kayıtları ve Siber Güvenlik AI"),
            "ground": ("YER HİZMETLERİ OPERASYON MASASI", "Yolcu aktarımı, saha koordinasyonu ve Yer Hizmetleri AI"),
            "technical": ("TEKNİK EKİP OPERASYON MASASI", "Arıza ilk değerlendirmesi, bakım koordinasyonu ve Teknik AI"),
        }.get(self.actor.role, (f"{self.actor.role_label.upper()} MODÜLÜ", "Rolüne atanmış CockpitAI operasyon ekranı"))
        self.cv.create_text(w/2, h/2-70, text=profile[0], fill=C["acc"], font=("Segoe UI", 20, "bold"), width=min(w-120, 760))
        self.cv.create_text(w/2, h/2-28, text=profile[1], fill=C["ink"], font=("Segoe UI", 11), width=min(w-120, 720))
        self.cv.create_text(w/2, h/2+4, text="Uçuş radarı, uçuş listeleri, takip ve raporlara bu rol için erişim verilmemiştir.", fill=C["muted"], font=("Segoe UI", 10), width=min(w-120, 720))
        x1, y1, x2, y2 = w/2-120, h/2+55, w/2+120, h/2+103
        self._rrect((x1,y1,x2,y2), 7, "#1aa8df", C["acc"], 1)
        self.cv.create_text(w/2, (y1+y2)/2, text="CockpitAI'yi Aç", fill=C["white"], font=("Segoe UI", 11, "bold"))

    def _restricted_click(self, x, y):
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if w/2-120 <= x <= w/2+120 and h/2+55 <= y <= h/2+103:
            open_cockpit_ai(self, self.actor)

    def _map(self,w,h):
        cx,cy=ll2w(self.clat,self.clon,self.zoom)
        tlx,tly=cx-w/2,cy-h/2
        for tx in range(math.floor(tlx/TILE_SIZE),math.floor((tlx+w)/TILE_SIZE)+1):
            for ty in range(math.floor(tly/TILE_SIZE),math.floor((tly+h)/TILE_SIZE)+1):
                img=self.tiles.get(self.zoom,tx,ty)
                ph=ImageTk.PhotoImage(img); self._imgs.append(ph)
                self.cv.create_image(tx*TILE_SIZE-tlx,ty*TILE_SIZE-tly,image=ph,anchor="nw")
        sl=max(w,h)
        for r in range(120,sl,120):
            self.cv.create_oval(w/2-r,h/2-r,w/2+r,h/2+r,outline="#1a6080",width=1)
        for x in range(0,w,64): self.cv.create_line(x,0,x,h,fill="#152d40",width=1)
        for y in range(0,h,64): self.cv.create_line(0,y,w,y,fill="#152d40",width=1)
        a=math.radians(self.sweep)
        self.cv.create_line(w/2,h/2,w/2+math.sin(a)*sl,h/2-math.cos(a)*sl,fill="#25c8ff",width=3)

    def _overlays(self,w,h):
        # Kısıtlı sahalar (3B + zamanlı)
        if self.closed:
            for z in ZONES:
                x,y=self.ll2s(z.lat,z.lon)
                ex,_=self.ll2s(z.lat,z.lon+z.radius_nm/(60*math.cos(math.radians(z.lat))))
                r=abs(ex-x)
                act=z.is_active()
                self.cv.create_oval(x-r,y-r,x+r,y+r,outline=C["red"] if act else "#7d8b99",width=3 if act else 2,
                                    dash=(8,6),fill="#ffccd5" if act else "#d9e1e8",stipple="gray25")
                self.cv.create_text(x,y-r-13,text=z.label()+("" if act else " · PASİF"),
                                    fill="#8f1830" if act else "#4d5d6b",font=("Segoe UI",9,"bold"))
        # Kuş göçleri
        if self.birds:
            for nm,pts in BIRD_ROUTES:
                coords=[]
                for la,lo in pts: coords.extend(self.ll2s(la,lo))
                if len(coords)>=4:
                    self.cv.create_line(*coords,fill="#8be2b5",width=14,capstyle="round",smooth=True)
                    self.cv.create_line(*coords,fill=C["green"],width=3,dash=(5,8),smooth=True)
                    self.cv.create_text(coords[0],coords[1]-16,text=nm,fill="#075629",font=("Segoe UI",9,"bold"))
        # Havalimanları (küçük zoomda yalnızca büyük meydan etiketleri)
        for ap in avair.AIRPORTS:
            x,y=self.ll2s(ap.lat,ap.lon)
            if -20<=x<=w+20 and -20<=y<=h+20:
                big = ap.longest_rwy_m>=3000
                rr=5 if big else 3
                self.cv.create_oval(x-rr,y-rr,x+rr,y+rr,fill=C["white"] if not ap.military else "#cfe3ff",outline="#064872",width=2)
                if big or self.zoom>=7:
                    self.cv.create_text(x+9,y-10,text=ap.iata,anchor="w",fill="#063351",font=("Segoe UI",8,"bold"))
        # Uçuş izleri (büyük daire üzerinde)
        if self.trails:
            for f in self.data.flights:
                coords=[]
                for la,lo in avgeo.densify(f.route, 25.0): coords.extend(self.ll2s(la,lo))
                if len(coords)>=4:
                    self.cv.create_line(*coords,fill=C[f.kind],width=2,dash=(6,8))
        # Trafik tavsiyeleri (STCA/TCAS) — uçaklar arası çizgi
        pos={f.ident:self.ll2s(f.lat,f.lon) for f in self.data.flights}
        colors={"LOSS":"#ff3df2","RA":"#ff2b4a","TA":"#ffb02e","PROXIMATE":"#ffe07a"}
        for a in self.advisories:
            if a.a in pos and a.b in pos:
                (x1,y1),(x2,y2)=pos[a.a],pos[a.b]
                col=colors[a.level]
                self.cv.create_line(x1,y1,x2,y2,fill=col,width=3 if a.level in ("RA","LOSS") else 2,
                                    dash=() if a.level in ("RA","LOSS") else (4,4))
                self.cv.create_text((x1+x2)/2,(y1+y2)/2-10,text=f"{a.level} {a.t_cpa_s:.0f}s {abs(a.vsep_cpa_ft):.0f}ft",
                                    fill=col,font=("Segoe UI",9,"bold"))
        # Uçaklar — etiket çakışma takibi
        placed=[]
        for f in self.data.flights:
            self._plane(f,placed)
        # Popup
        if self.popup:
            f=next((x for x in self.data.flights if x.ident==self.popup),None)
            if f: self._popup(f)

    def _plane(self,f:Flight,placed:list):
        x,y=self.ll2s(f.lat,f.lon)
        active=f.kind==self.mode
        sz=16 if active else 10
        st=self.sim.state.get(f.ident)
        adv=avconf.worst_for(f.ident,self.advisories)
        fs=self.fuel_status.get(f.ident)
        # Uyarı halkası (TCAS / yakıt / saha)
        ring=None
        if adv and adv.level in ("RA","LOSS"): ring="#ff2b4a"
        elif adv and adv.level=="TA": ring="#ffb02e"
        elif fs and fs.level in ("MAYDAY_FUEL","MINIMUM_FUEL"): ring="#ff7a00"
        elif self.zone_warn.get(f.ident): ring="#ff5372"
        if ring:
            pulse=6+4*abs(math.sin(time.time()*4))
            self.cv.create_oval(x-sz-pulse,y-sz-pulse,x+sz+pulse,y+sz+pulse,outline=ring,width=3)
        # Sembol
        pts=self._poly(x,y,sz,f.heading)
        fill=C["plane"] if active else "#9a7c2a"
        if st and st.phase=="LANDED": fill="#7d8b99"
        ol="#111" if active else "#555"
        self.cv.create_polygon(pts,fill=fill,outline=ol,width=2 if active else 1)
        # Etiket — sadece aktif kategoride veya zoom>=8
        if not active and self.zoom<8: return
        fl=round(f.altitude/100)
        vs=st.vs_fpm if st else 0
        arrow="↑" if vs>300 else ("↓" if vs<-300 else "")
        line1=f"{f.ident}  FL{fl:03d}{arrow}"
        gs=f"{st.gs_kt:.0f}" if st and st.gs_kt else f"{f.speed}"
        phase=st.phase if st else ""
        line2=f"GS{gs}  {int(f.heading)}°  {phase}"
        if adv and adv.level in ("RA","LOSS","TA"):
            line2=f"{adv.level}: {adv.action_a if adv.a==f.ident else adv.action_b}"
        lw=max(120,max(len(line1),len(line2))*7+12)
        # Çakışmayan offset bul
        dx,dy=20,-18
        for cdx,cdy in [(20,-18),(20,18),(-lw-8,-18),(-lw-8,18),(20,-38),(20,38)]:
            lx,ly=x+cdx,y+cdy
            if not any(abs(lx-px)<self.LBL_GAP and abs(ly-py)<24 for px,py in placed):
                dx,dy=cdx,cdy; break
        lx,ly=x+dx,y+dy
        placed.append((lx,ly))
        lc="#ffe07a" if active else "#9a7c2a"
        if ring and active: lc="#ffc2c9" if ring in ("#ff2b4a","#ff5372") else "#ffd9a8"
        self.cv.create_line(x,y,lx+lw/2,ly+8,fill="#888",width=1,dash=(3,4))
        self._rrect((lx,ly-2,lx+lw,ly+28),6,lc,"#333" if active else "#666",1)
        self.cv.create_text(lx+6,ly+8,text=line1,anchor="w",fill="#111",font=("Segoe UI",9,"bold"))
        self.cv.create_text(lx+6,ly+21,text=line2,anchor="w",fill="#333",font=("Segoe UI",8))

    @staticmethod
    def _poly(x,y,sz,hdg):
        base=[(0,-sz),(sz*.45,sz*.5),(0,sz*.22),(-sz*.45,sz*.5)]
        a=math.radians(hdg); ca,sa=math.cos(a),math.sin(a)
        pts=[]
        for px,py in base: pts.extend((x+px*ca-py*sa,y+px*sa+py*ca))
        return pts

    def _popup(self,f:Flight):
        m=self.data.get_model(f.model)
        st=self.sim.state.get(f.ident); fs=self.fuel_status.get(f.ident)
        adv=avconf.worst_for(f.ident,self.advisories)
        x,y=self.ll2s(f.lat,f.lon)
        W,H=self.cv.winfo_width(),self.cv.winfo_height()
        pw=320; ph=290
        px=clamp(x+30,10,W-pw-10); py=clamp(y-36,96,H-ph-10)
        # Arka plan + başlık şeridi
        self._rrect((px,py,px+pw,py+ph),8,"#071f33","#1e4d6b",1)
        self.cv.create_rectangle(px,py,px+pw,py+36,fill="#0d2c45",outline="")
        self.cv.create_text(px+14,py+12,text=f.callsign,anchor="nw",fill=C["acc"],font=("Segoe UI",11,"bold"))
        kind_dot_col=C[f.kind]
        self.cv.create_oval(px+pw-34,py+14,px+pw-24,py+24,fill=kind_dot_col,outline="")
        # Kapat butonu
        self.cv.create_text(px+pw-8,py+6,text="×",fill="#5f8aa6",font=("Segoe UI",12,"bold"),anchor="ne",tags="pclose")
        self.cv.tag_bind("pclose","<ButtonPress-1>",lambda _:self._close_popup())
        eta=self.sim.eta_minutes(f.ident)
        fcol={"NORMAL":C["ok"],"LOW":C["warn"],"MINIMUM_FUEL":"#ffb02e","MAYDAY_FUEL":C["red"]}.get(fs.level if fs else "",C["ink"])
        tcol={"RA":C["red"],"LOSS":"#ff3df2","TA":"#ffb02e","PROXIMATE":C["warn"]}.get(adv.level if adv else "",C["ok"])
        rows=[
            ("Rota",f"{f.origin} → {f.dest}",C["ink"]),("Model",f.model,C["ink"]),
            ("Faz",st.phase if st else "—",C["ink"]),("İrtifa",f"{f.altitude:,} ft",C["ink"]),
            ("Yer hızı",f"{st.gs_kt:.0f} kt" if st else f"{f.speed} kt",C["ink"]),
            ("Dikey",f"{st.vs_fpm:+,.0f} fpm" if st else "—",C["ink"]),
            ("Kalan",f"{st.remaining_nm:,.0f} NM" if st else "—",C["ink"]),
            ("ETA",f"{eta:.0f} dk (sim)" if eta is not None else "—",C["ink"]),
            ("FOB",f"{st.fob_kg:,.0f} kg" if st else "—",C["ink"]),
            ("Yakıt",fs.level.replace("_"," ") if fs else "—",fcol),
            ("Trafik",adv.level if adv else "CLEAR",tcol),
            ("Tüketim",f"{m.fuel_kgh:,} kg/h" if m else "—",C["ink"]),
            ("Menzil",f"{m.range_nm:,} NM" if m else "—",C["ink"]),
            ("Tavan",f"{m.alt_ft:,} ft" if m else "—",C["ink"]),
        ]
        for i,(lbl,val,col) in enumerate(rows):
            c=i%2; r=i//2
            rx=px+12+c*156; ry=py+44+r*22
            self.cv.create_text(rx,ry,text=f"{lbl}:",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8,"bold"))
            self.cv.create_text(rx+58,ry,text=val,anchor="nw",fill=col,font=("Segoe UI",8,"bold" if col!=C["ink"] else ""),width=94)
        zw=self.zone_warn.get(f.ident)
        note = (adv.text() if adv and adv.level in ("RA","LOSS","TA") else (zw or (fs.message if fs and fs.level!="NORMAL" else "")))
        if note:
            self.cv.create_text(px+12,py+44+7*22+2,text=note,anchor="nw",fill=C["warn"],font=("Segoe UI",8),width=pw-24)
        # Alt butonlar
        by=py+ph-36
        self.cv.create_line(px+8,by-4,px+pw-8,by-4,fill="#1e4d6b",width=1)
        bw2=(pw-16-4*4)/5
        for i,(bt,bcmd) in enumerate([
            ("Takip",lambda _,f=f:self._open_tracking(f)),
            ("Düzenle",lambda _,f=f:self._editor(f)),
            ("Sil",lambda _,fid=f.ident:self._del(fid)),
            ("Rapor",lambda _,f=f:self._rpt(f)),
            ("ACİL",lambda _,f=f:self._open_safety("divert",f)),
        ]):
            bx=px+8+i*(bw2+4)
            danger=bt=="ACİL"
            self._rrect((bx,by,bx+bw2,by+28),5,"#5a1020" if danger else "#0d2c45","#ff5372" if danger else "#1e4d6b",1)
            self.cv.create_text(bx+bw2/2,by+14,text=bt,fill="#ffd0d6" if danger else C["muted"],font=("Segoe UI",8,"bold" if danger else ""))
            tag=f"pb_{id(f)}_{bt[:3]}"
            self.cv.create_rectangle(bx,by,bx+bw2,by+28,fill="",outline="",tags=tag)
            self.cv.tag_bind(tag,"<ButtonPress-1>",bcmd)

    def _close_popup(self): self.popup=None; self.draw()

    # ── giriş ekranı
    def _draw_intro(self,w,h):
        if self.credits:
            self._draw_credits(w,h)
            return
        self.cv.create_rectangle(0,0,w,h,fill="#071728",outline="")
        self.cv.create_rectangle(0,0,w,h,fill="#071728",outline="")
        self.cv.create_rectangle(0,0,w,112,fill="#081b2c",outline="")
        self.cv.create_text(w-30,30,text=datetime.now().strftime("%d.%m.%Y  %H:%M:%S"),
                            anchor="e",fill=C["ok"],font=("Segoe UI",9,"bold"))

        logo_img = self.logo.get(118)
        if logo_img:
            self._imgs.append(logo_img)
            self.cv.create_image(76,64,image=logo_img,anchor="w")
            title_x = 76 + logo_img.width() + 18
            self.cv.create_text(title_x,42,text="GÖKVATAN",anchor="w",fill=C["white"],font=("Segoe UI",32,"bold"))
            self.cv.create_text(title_x,76,text="Uçuş Operasyon Kontrol Merkezi",anchor="w",fill=C["muted"],font=("Segoe UI",12))
        else:
            self.cv.create_text(76,52,text="GÖK",  anchor="w",fill=C["white"],font=("Segoe UI",30,"bold"))
            self.cv.create_text(150,52,text="VATAN",anchor="w",fill=C["acc"],  font=("Segoe UI",30,"bold"))
            self.cv.create_text(76,82,text="Uçuş Operasyon Kontrol Merkezi",anchor="w",fill=C["muted"],font=("Segoe UI",11))

        total=len(self.data.flights); custom=sum(1 for f in self.data.flights if f.ident not in BUILTIN_FLIGHT_IDS)
        for i,(label,value,col) in enumerate([("Kayıtlı Uçuş",total,C["acc"]),("Kullanıcı Uçuşu",custom,"#d9f4ff"),("Rapor Klasörü","Hazır",C["ok"])]):
            x=76+i*170; y=126
            self._rrect((x,y,x+150,y+56),8,"#0d2035","#214d6c",1)
            self.cv.create_text(x+12,y+9,text=str(value),anchor="nw",fill=col,font=("Segoe UI",15,"bold"),width=126)
            self.cv.create_text(x+12,y+34,text=label,anchor="nw",fill="#7daec8",font=("Segoe UI",8,"bold"))

        self.cv.create_text(76,214,text="Operasyon Görünümü Seçin",anchor="w",fill=C["ink"],font=("Segoe UI",20,"bold"))
        subs={"military":"Askeri platformlar, İHA/SİHA ve eğitim uçuşları",
              "cargo":"Kargo, lojistik ve kritik ikmal operasyonları",
              "passenger":"Yolcu uçuşu, rötar, aktarım ve kapanış raporları",
              "civil":"Genel havacılık, demo ve eğitim uçuşları"}
        for mode,r in self._cards(w,h).items():
            act=mode==self.mode
            self._rrect(r,10,"#123653" if act else "#0f2438",C["acc"] if act else "#234861",2 if act else 1)
            x1,y1,x2,_=r
            self.cv.create_rectangle(x1+16,y1+18,x1+22,y1+82,fill=C[mode],outline="")
            self.cv.create_text(x1+34,y1+14,text=MODES[mode],anchor="nw",fill=C["ink"],font=("Segoe UI",14,"bold"),width=x2-x1-48)
            cnt=sum(1 for f in self.data.flights if f.kind==mode)
            custom_cnt=sum(1 for f in self.data.flights if f.kind==mode and f.ident not in BUILTIN_FLIGHT_IDS)
            self.cv.create_text(x1+34,y1+46,text=subs[mode],anchor="nw",fill="#9fc8e0",font=("Segoe UI",9),width=x2-x1-54)
            self.cv.create_text(x1+34,y1+90,text=f"{cnt} uçuş kayıtlı  ·  {custom_cnt} kullanıcı ekli",anchor="nw",
                                fill=C["acc"] if act else "#5f8aa6",font=("Segoe UI",9,"bold"),width=x2-x1-54)

        self._rrect((76,h-96,248,h-50),8,"#1aa8df",C["acc"],2)
        self.cv.create_text(162,h-73,text="▶  Başlat",fill=C["white"],font=("Segoe UI",12,"bold"))
        self._rrect((264,h-96,452,h-50),8,"#152d40","#2c6d93",1)
        self.cv.create_text(358,h-73,text="Sessiz Önizleme",fill=C["ink"],font=("Segoe UI",11))
        self._rrect((468,h-96,640,h-50),8,"#0d2035","#2c6d93",1)
        self.cv.create_text(554,h-73,text="Credits",fill=C["muted"],font=("Segoe UI",11,"bold"))
        self.cv.create_text(w-30,h-22,text="F11 tam ekran  ·  ESC pencere modu",anchor="e",fill="#5f8aa6",font=("Segoe UI",9))

    def _cards(self,w,h):
        cw=min(360,max(270,(w-620)/2)); sx=max(540,w-cw*2-92); sy=max(220,h/2-120); g=16; ch=132
        return {"military":(sx,sy,sx+cw,sy+ch),"cargo":(sx+cw+g,sy,sx+cw*2+g,sy+ch),
                "passenger":(sx,sy+ch+g,sx+cw,sy+ch*2+g),"civil":(sx+cw+g,sy+ch+g,sx+cw*2+g,sy+ch*2+g)}

    def _draw_credits(self,w,h):
        self.cv.create_rectangle(0,0,w,h,fill="#071728",outline="")
        self.cv.create_rectangle(0,0,w,110,fill="#081b2c",outline="")
        logo_img = self.logo.get(86)
        title_x = 76
        if logo_img:
            self._imgs.append(logo_img)
            self.cv.create_image(76,58,image=logo_img,anchor="w")
            title_x = 76 + logo_img.width() + 18
        self.cv.create_text(title_x,42,text="GÖKVATAN CREDITS",anchor="w",fill=C["white"],font=("Segoe UI",26,"bold"))
        self.cv.create_text(title_x,74,text="Proje ekibi, sunum, koordinasyon ve teknoloji altyapısı",anchor="w",fill=C["muted"],font=("Segoe UI",11))

        cards = [
            ("Yazılım Ekibi Lideri", "Yiğit MERTOĞLU"),
            ("Reklamlama ve Sunum", "Mete KARACA"),
            ("Proje Koordinatörü", "Ayşen Mercan DUYAR"),
            ("Yazılım Ekibi", "Yiğit MERTOĞLU\nRüzgar ŞENTABAKLAR\nHüseyin AKKOÇ"),
            ("Proje Tabanına Destek Veren Yapay Zekalar", "OpenStreetMap (Harita)\nGÖKVATAN A* Rotalayıcı + Open-Meteo (Yüksek irtifa rüzgarı)\naviationweather.gov (METAR)\nClaude - Codex (Geliştirme ve Hata Ayıklama)"),
        ]
        maxw=min(1060,w-120); x0=(w-maxw)/2; y=140
        for i,(title,body) in enumerate(cards):
            colw=maxw/2-12 if i < 4 else maxw
            x=x0+(i%2)*(colw+24) if i < 4 else x0
            if i == 4:
                y += 152
            elif i == 2:
                y += 126
            height=106 if i < 4 else 154
            self._rrect((x,y,x+colw,y+height),8,"#0d2035","#214d6c",1)
            self.cv.create_text(x+18,y+14,text=title,anchor="nw",fill=C["acc"],font=("Segoe UI",10,"bold"),width=colw-36)
            self.cv.create_text(x+18,y+42,text=body,anchor="nw",fill=C["ink"],font=("Segoe UI",12 if i < 3 else 10),
                                width=colw-36)
        self._rrect((76,h-88,250,h-44),8,"#152d40","#2c6d93",1)
        self.cv.create_text(163,h-66,text="← Ana Menü",fill=C["ink"],font=("Segoe UI",11,"bold"))

    # ── HUD
    def _hud(self,w,h):
        self._rrect((16,16,w-16,84),10,C["dark"],"#2c8fca")
        logo_img = self.logo.get(48)
        if logo_img:
            self._imgs.append(logo_img)
            self.cv.create_image(34,50,image=logo_img,anchor="w")
            text_x = 34 + logo_img.width() + 14
        else:
            self.cv.create_rectangle(32,29,74,71,fill="#0a6fb2",outline=C["acc"],width=2)
            self.cv.create_text(53,50,text="GV",fill=C["white"],font=("Segoe UI",13,"bold"))
            text_x = 88
        self.cv.create_text(text_x,36,text="GÖKVATAN",anchor="w",fill=C["white"],font=("Segoe UI",17,"bold"))
        self.cv.create_text(text_x,58,text="Uçuş Rota Optimizasyonu",anchor="w",fill=C["muted"],font=("Segoe UI",9))
        now=datetime.now().strftime("%H:%M:%S")
        self._pill(w-360,34,"CANLI","#143f36",C["ok"])
        self._pill(w-270,34,now,C["mid2"],C["ink"])
        self._pill(w-162,34,MODES[self.mode],C["mid2"],C["ink"])
        self._left(w,h)
        if w>=1120: self._right(w,h)
        self._bottom(w,h)

    def _left(self,w,h):
        pw = min(300,w-32); px = 16
        L=self._lbtns(pw,px)
        # Panel
        self._rrect((px,96,px+pw,h-88),8,"#071f33","#1e4d6b",1)

        # Başlık + menü
        self.cv.create_text(px+14,112,text="PANEL",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8,"bold"))
        self._btn_draw(L["menu"],"MENÜ")

        # Mod butonları (2×2)
        for k in MODES: self._btn_draw(L[k], MODES[k].split()[0], self.mode==k)

        # Toggle'lar
        for k,lbl in [("sound","Radar Sesi"),("closed","Kapalı Sahalar"),("birds","Kuş Göçleri"),("trails","Uçuş İzleri")]:
            on={"sound":self.sound,"closed":self.closed,"birds":self.birds,"trails":self.trails}[k]
            self._toggle_draw(L[k],lbl,on)

        # Butonlar
        self._btn_draw(L["add"],"＋  Yeni Uçuş",True)
        self._btn_draw(L["track"],"◎ Canlı Takip")
        self._btn_draw(L["company"],"⚙ Firma")
        self._btn_draw(L["ai"],"CockpitAI")
        self._btn_draw(L["safety"],"🛡 Emniyet Merkezi")

        # Metrik kartlar
        vis=[f for f in self.data.flights if f.kind==self.mode]
        alerts=self._alerts(vis); nm=self._nm()
        vis_ids={f.ident for f in vis}
        tcas=sum(1 for a in self.advisories if a.level in ("TA","RA","LOSS") and (a.a in vis_ids or a.b in vis_ids))
        avg=int(sum((self.data.get_model(f.model).fuel_kgh if self.data.get_model(f.model) else 0)
                    for f in vis)/max(1,len(vis)))
        my=L["_metrics_y"]; cw=(pw-24-18)/4
        for i,(v,lb,col) in enumerate([
            (len(vis),"Aktif",C["acc"]),
            (alerts,"Saha",  "#ff6b7a" if alerts else "#65f2b0"),
            (tcas,"TCAS",    "#ff2b4a" if tcas else "#65f2b0"),
            (f"{nm}","NM","#65f2b0"),
        ]):
            cx=px+12+i*(cw+6)
            self._rrect((cx,my,cx+cw,my+54),6,"#0d2035","#1e4d6b",1)
            self.cv.create_text(cx+8,my+8,text=str(v),anchor="nw",fill=col,font=("Segoe UI",15,"bold"))
            self.cv.create_text(cx+8,my+36,text=lb,anchor="nw",fill="#5f8aa6",font=("Segoe UI",8))

        fy=L["_fuel_y"]
        low=sum(1 for f in vis if self.fuel_status.get(f.ident) and self.fuel_status[f.ident].level!="NORMAL")
        self._rrect((px+12,fy,px+pw-12,fy+38),6,"#0d2035","#1e4d6b",1)
        self.cv.create_text(px+22,fy+6,text=f"⛽  {avg:,} kg/saat ort.",anchor="nw",fill=C["warn"],font=("Segoe UI",10,"bold"))
        self.cv.create_text(px+22,fy+24,text=(f"{low} uçakta yakıt uyarısı" if low else "Tüm uçaklarda yakıt planlı sınırda"),
                            anchor="nw",fill="#ff8a8a" if low else "#5f8aa6",font=("Segoe UI",8))

        # Dil butonları
        for code in ("TR","EN","DE","FR","AR","RU"):
            self._btn_draw(L[code],code,code==self.lang)

    def _lbtns(self,pw,px=16):
        """Sol panel yerleşimi — çizim (_left) ve tıklama testleri TEK kaynaktan beslenir.
        (v3.3'te iki ayrı hesap vardı ve dil butonlarının tıklama alanı 30 px kayıktı.)"""
        bw=(pw-36)/2; by=134; ty=by+74; ab=ty+4*32+4
        b={
            "military":(px+12,by,px+12+bw,by+28),
            "cargo":(px+24+bw,by,px+pw-12,by+28),
            "passenger":(px+12,by+34,px+12+bw,by+62),
            "civil":(px+24+bw,by+34,px+pw-12,by+62),
            "sound":(px+12,ty,px+pw-12,ty+26),
            "closed":(px+12,ty+32,px+pw-12,ty+58),
            "birds":(px+12,ty+64,px+pw-12,ty+90),
            "trails":(px+12,ty+96,px+pw-12,ty+122),
            "add":(px+12,ab,px+pw-12,ab+28),
            "track":(px+12,ab+34,px+12+bw,ab+62),
            "company":(px+24+bw,ab+34,px+pw-12,ab+62),
            "ai":(px+12,ab+68,px+12+bw,ab+96),
            "safety":(px+24+bw,ab+68,px+pw-12,ab+96),
            "menu":(px+pw-64,106,px+pw-8,128),
        }
        my=ab+104; fy=my+62; lly=fy+46
        b["_metrics_y"]=my; b["_fuel_y"]=fy
        lw=(pw-36-5*4)/6
        for i,code in enumerate(("TR","EN","DE","FR","AR","RU")):
            lx=px+12+i*(lw+4); b[code]=(lx,lly,lx+lw,lly+24)
        return b

    def _right(self,w,h):
        x1=w-340; pw=318
        self._rrect((x1,100,w-16,h-92),10,"#071f33","#1e4d6b",1)
        self.cv.create_text(x1+16,118,text="ROTA LİSTESİ",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8,"bold"))
        vis=[f for f in self.data.flights if f.kind==self.mode]
        row_h=68; top=140
        max_rows=min(7,max(1,(h-top-160)//row_h))
        for i,f in enumerate(vis[:max_rows]):
            y=top+i*row_h; m=self.data.get_model(f.model); fuel=m.fuel_kgh if m else 0
            # Satır arka planı
            self._rrect((x1+10,y,w-22,y+row_h-4),7,"#0d2035","#1e4d6b",1)
            # Sol renk şeridi
            self.cv.create_rectangle(x1+10,y,x1+14,y+row_h-4,fill=C[f.kind],outline="")
            # İçerik
            self.cv.create_text(x1+24,y+9, text=f"{f.origin} → {f.dest}",anchor="nw",fill=C["ink"],font=("Segoe UI",10,"bold"))
            self.cv.create_text(x1+24,y+26,text=f"{f.ident}  ·  {f.callsign}",anchor="nw",fill=C["muted"],font=("Segoe UI",8))
            self.cv.create_text(x1+24,y+42,text=f"{fuel:,} kg/h  ·  {MODES.get(f.kind,f.kind)}",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8))
            self._btn_draw((w-62,y+14,w-24,y+row_h-18),"→")

        # Durum kutusu
        wy=h-186
        self._rrect((x1+10,wy,w-22,wy+94),7,"#0d2035","#1e4d6b",1)
        self.cv.create_text(w-30,wy+12,text=f"Sim ×{self.sim.time_scale:.0f}",anchor="ne",fill="#5f8aa6",font=("Segoe UI",8))
        self.cv.create_text(x1+22,wy+12,text="DURUM",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8,"bold"))
        n_act=sum(1 for z in ZONES if z.is_active())
        n_ra=sum(1 for a in self.advisories if a.level in ("RA","LOSS"))
        items=[
            ("Hava",self.wx_summary,C["muted"]),
            ("Kuş Göçü",f"Mevsim: {avbird.season_level()}",C["ok"]),
            ("NOTAM",f"{n_act}/{len(ZONES)} saha aktif","#ffb1bf"),
            ("Trafik",(f"{len(self.advisories)} tavsiye · {n_ra} RA" if self.advisories else "Çatışma yok"),
             "#ff5372" if n_ra else C["ok"]),
        ]
        for j,(lbl,val,col) in enumerate(items):
            yy=wy+30+j*16
            self.cv.create_text(x1+22,yy,text=f"{lbl}:",anchor="nw",fill="#5f8aa6",font=("Segoe UI",8,"bold"))
            self.cv.create_text(x1+90,yy,text=val,anchor="nw",fill=col,font=("Segoe UI",8),width=210)

    def _bottom(self,w,h):
        self._rrect((16,h-80,w-16,h-16),8,"#071f33","#1e4d6b",1)
        # Sistem durumu solda
        snd_txt="🔊 Ses: Açık" if self.sound else "🔇 Ses: Kapalı"
        self.cv.create_text(32,h-56,text=snd_txt,anchor="nw",fill=C["ok"] if self.sound else "#5f8aa6",font=("Segoe UI",9))
        self.cv.create_text(32,h-36,text=TRANSLATIONS.get(self.lang,""),anchor="nw",fill="#5f8aa6",font=("Segoe UI",8),width=max(280,w-600))
        # Legend sağda
        x=max(w-560,200)
        for lbl,k in [("Askeri","military"),("Kargo","cargo"),("Yolcu","passenger"),("Sivil","civil")]:
            self.cv.create_oval(x,h-54,x+8,h-46,fill=C[k],outline="")
            self.cv.create_text(x+12,h-58,text=lbl,anchor="nw",fill="#5f8aa6",font=("Segoe UI",8))
            x+=74
        for lbl,col in [("TA","#ffb02e"),("RA","#ff2b4a"),("Yakıt","#ff7a00")]:
            self.cv.create_oval(x,h-55,x+10,h-45,outline=col,width=2)
            self.cv.create_text(x+14,h-58,text=lbl,anchor="nw",fill="#5f8aa6",font=("Segoe UI",8))
            x+=52

    # ── bileşenler
    def _btn_draw(self,r,text,active=False):
        x1,y1,x2,y2=r
        if active:
            self._rrect(r,6,"#1670a8",C["acc"],1)
            self.cv.create_text((x1+x2)/2,(y1+y2)/2,text=text,fill=C["white"],font=("Segoe UI",9,"bold"))
        else:
            self._rrect(r,6,"#0d2035","#1e4d6b",1)
            self.cv.create_text((x1+x2)/2,(y1+y2)/2,text=text,fill=C["muted"],font=("Segoe UI",9))

    def _toggle_draw(self,r,text,on=False):
        x1,y1,x2,y2=r
        self._rrect(r,6,"#0d2035","#1e4d6b",1)
        dot_col=C["ok"] if on else "#2a4a60"
        dot_x=x1+12; dot_y=(y1+y2)//2
        self.cv.create_oval(dot_x-4,dot_y-4,dot_x+4,dot_y+4,fill=dot_col,outline="")
        self.cv.create_text(dot_x+10,dot_y,text=text,anchor="w",fill=C["ink"] if on else "#5f8aa6",font=("Segoe UI",9))

    def _pill(self,x,y,text,fill,color):
        pw=max(70,len(text)*8+16)
        self._rrect((x,y,x+pw,y+28),6,fill,"#2c6d93")
        self.cv.create_text(x+pw/2,y+14,text=text,fill=color,font=("Segoe UI",9,"bold"))

    def _rrect(self,rect,r=8,fill="#fff",ol="#000",w=1):
        x1,y1,x2,y2=rect
        self.cv.create_rectangle(x1+r,y1,x2-r,y2,fill=fill,outline=fill)
        self.cv.create_rectangle(x1,y1+r,x2,y2-r,fill=fill,outline=fill)
        for sx,sy,st in [(x1,y1,90),(x2-r*2,y1,0),(x2-r*2,y2-r*2,270),(x1,y2-r*2,180)]:
            self.cv.create_arc(sx,sy,sx+r*2,sy+r*2,start=st,extent=90,fill=fill,outline=fill)
            self.cv.create_arc(sx,sy,sx+r*2,sy+r*2,start=st,extent=90,outline=ol,width=w,style="arc")
        self.cv.create_line(x1+r,y1,x2-r,y1,fill=ol,width=w)
        self.cv.create_line(x2,y1+r,x2,y2-r,fill=ol,width=w)
        self.cv.create_line(x1+r,y2,x2-r,y2,fill=ol,width=w)
        self.cv.create_line(x1,y1+r,x1,y2-r,fill=ol,width=w)

    # ── animasyon
    def _tick(self):
        now=time.time()
        dt=clamp(now-self._last_tick,0.0,2.0); self._last_tick=now
        self.sweep=(self.sweep+self.SWEEP)%360
        if self.actor is not None:
            for f in self.data.flights: self._move(f,dt,now)
            self._update_safety()
            vis=[f for f in self.data.flights if f.kind==self.mode]
            ra_now={(a.a,a.b) for a in self.advisories if a.level in ("RA","LOSS")}
            new_ra=bool(ra_now-self._last_ra); self._last_ra=ra_now
            if (new_ra or self._alerts(vis)) and now-self.last_alert>self.ALERT_CD:
                if self.sound and not self.intro: self.snd.alert()
                self.last_alert=now
            if self.sound and not self.intro and int(now*10)%26==0: self.snd.sweep()
            if now-self._last_snapshot>=2.0:
                self._last_snapshot=now; self._write_snapshot()
        self.draw()
        self.after(self.TICK,self._tick)

    def _move(self,f:Flight,dt:float,now:float):
        """Kinematik simülasyon (avionics.sim): büyük daire, rüzgar, tırmanış/seyir/alçalma, yakıt."""
        m=self.data.get_model(f.model)
        block=None if f.ident in self.sim.state else self._block_fuel(f,m)
        self.sim.step(f,m,dt,now,block)

    def _update_safety(self):
        """Trafik çatışması, yakıt durumu ve saha ihlali öngörüsü."""
        tracks=[]
        self.fuel_status={}; self.zone_warn={}
        for f in self.data.flights:
            st=self.sim.state.get(f.ident)
            if not st or st.phase=="LANDED" or f.status in ("COMPLETED","EMERGENCY_LANDED"): continue
            trk=self.sim.ground_track(f)
            tracks.append(avconf.Track(f.ident,f.lat,f.lon,f.altitude,st.gs_kt,trk,st.vs_fpm))
            m=self.data.get_model(f.model)
            if m:
                # Kalan yakım planla aynı faz modeliyle (tırmanış/seyir/alçalma) hesaplanır
                self.fuel_status[f.ident]=avfuel.monitor(avfuel.AircraftPerf.from_model(m),st.fob_kg,st.remaining_nm,
                                                         st.gs_kt or m.speed_kt,phase=st.phase,alt_ft=st.alt,
                                                         cruise_alt_ft=st.cruise_alt)
            inz=zones_inside((f.lat,f.lon),f.altitude,ZONES)
            if inz:
                self.zone_warn[f.ident]=f"⚠ {inz[0].name} sahası İÇİNDE"
            else:
                tti=time_to_infringement_min((f.lat,f.lon),trk,st.gs_kt,f.altitude,ZONES,horizon_min=6)
                if tti: self.zone_warn[f.ident]=f"⚠ {tti[0]} sahasına ~{tti[1]:.0f} dk (sim)"
        self.advisories=avconf.scan(tracks,"PROXIMATE")
        # TCAS RA tepkisi: RA/LOSS çiftine koordineli manevra; yaklaşma bitince (CPA geçti) "clear of conflict"
        by_pair={(a.a,a.b):a for a in self.advisories}
        for a in self.advisories:
            if a.level in ("RA","LOSS") and a.action_a and (a.a,a.b) not in self._ra_pairs:
                self._ra_pairs[(a.a,a.b)]=(1 if a.action_a.startswith("CLIMB") else -1, 1 if a.action_b.startswith("CLIMB") else -1)
                self.oplog.write(a.a,"TCAS_RA",{"intruder":a.b,"own":a.action_a,"intruder_action":a.action_b,
                                                "range_nm":round(a.range_nm,1),"t_cpa_s":round(a.t_cpa_s)})
        for pair in list(self._ra_pairs):
            cur=by_pair.get(pair)
            if cur is None or cur.t_cpa_s<=0:
                del self._ra_pairs[pair]
        senses={}
        for (ia,ib),(sa,sb) in self._ra_pairs.items():
            senses[ia]=sa; senses[ib]=sb
        for f in self.data.flights:
            self.sim.set_ra(f.ident,senses.get(f.ident,0))

    def _alerts(self,flights):
        return sum(1 for f in flights if self.zone_warn.get(f.ident))

    def _nm(self):
        w=max(self.cv.winfo_width(),1); h=self.cv.winfo_height()
        return int(hav_nm(self.s2ll(0,h/2),self.s2ll(w,h/2)))

# ---------------------------------------------------------------------------
def main() -> None:
    try:
        App().mainloop()
    except Exception as ex:  # beklenmeyen hata — kullanıcıya pencereyle bildir
        try:
            import tkinter.messagebox as _mb
            _root = tk.Tk(); _root.withdraw()
            _mb.showerror(
                "GÖKVATAN - Beklenmeyen Hata",
                f"Uygulama bir hatayla karşılaştı:\n\n{ex}\n\n"
                "Lütfen bu mesajı geliştiriciye iletin."
            )
        except Exception:
            print(f"GÖKVATAN HATA: {ex}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
