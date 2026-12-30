"""Sabit yapılandırma: dizinler, kategori adları, kısıtlı sahalar ve başlangıç verileri."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import time as dtime
from pathlib import Path

from avionics.airspace import Zone

IS_WINDOWS = sys.platform.startswith("win")

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent.parent


def data_root() -> Path:
    """Kullanıcı veri klasörü. GOKVATAN_HOME verilirse (test/taşınabilir kurulum) o kullanılır."""
    if os.environ.get("GOKVATAN_HOME"):
        return Path(os.environ["GOKVATAN_HOME"])
    if IS_WINDOWS:
        docs = Path.home() / "Documents"
        return (docs if docs.exists() else Path.home()) / "GOKVATAN"
    return Path.home() / "GOKVATAN"


def _writable(primary: Path, fallback: Path) -> Path:
    try:
        primary.mkdir(parents=True, exist_ok=True)
        probe = primary / ".write_test"
        probe.write_text("ok", "utf-8")
        probe.unlink(missing_ok=True)
        return primary
    except OSError:
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


@dataclass(frozen=True)
class Dirs:
    root: Path
    config: Path
    reports: Path
    logs: Path


def dirs() -> Dirs:
    """Çalışma dizinleri. GOKVATAN_HOME tanımlıysa her şey onun altında tutulur;
    aksi halde uygulama klasörü yazılabiliyorsa orası, değilse kullanıcı klasörü."""
    root = data_root()
    root.mkdir(parents=True, exist_ok=True)
    if os.environ.get("GOKVATAN_HOME"):
        d = Dirs(root, root / "config", root / "raporlar", root / "loglar")
    else:
        d = Dirs(root, _writable(APP_DIR / "config", root / "config"),
                 _writable(APP_DIR / "raporlar", root / "raporlar"),
                 _writable(APP_DIR / "loglar", root / "loglar"))
    for p in (d.config, d.reports, d.logs):
        p.mkdir(parents=True, exist_ok=True)
    return d


# Uçuş kategorileri (ekranda ve raporlarda kullanılan Türkçe adlar)
CATEGORIES = {
    "passenger": "Yolcu",
    "cargo": "Kargo",
    "military": "Askeri",
    "civil": "Genel havacılık",
}

STATUS_TEXT = {
    "ACTIVE": "Aktif",
    "SCHEDULED": "Planlandı",
    "DELAYED": "Rötarlı",
    "COMPLETED": "Tamamlandı",
    "EMERGENCY_LANDED": "Acil iniş",
    "CANCELLED": "İptal",
}

PHASE_TEXT = {
    "TAKEOFF": "Kalkış",
    "CLIMB": "Tırmanış",
    "CRUISE": "Seyir",
    "DESCENT": "Alçalma",
    "LANDED": "İndi",
    "GROUND": "Yerde",
}

# Hava aracı tip kısaltmaları (ICAO Doc 8643; resmi kodu olmayan yerli platformlar için kurum içi kısaltma)
TYPE_CODES = {
    "Airbus A321neo": "A21N",
    "Boeing 737-8": "B38M",
    "Airbus A320": "A320",
    "Airbus A330F": "A332",
    "ATR 72F": "AT76",
    "TAI HÜRJET": "HJT",
    "Bayraktar KIZILELMA": "KZLM",
    "Bayraktar AKINCI": "AKNC",
    "TAI ANKA-S": "ANKA",
    "TAI AKSUNGUR": "AKSG",
    "Kiralık tur uçağı": "C172",
    "HÜRKUŞ eğitim": "HRKS",
    "GÖKBEY sivil demo": "T625",
}


def type_code(model_name: str) -> str:
    if model_name in TYPE_CODES:
        return TYPE_CODES[model_name]
    cleaned = "".join(ch for ch in model_name.upper() if ch.isalnum())
    return cleaned[:4] or "ZZZZ"


# 3 boyutlu, zamanlı kısıtlı sahalar
ZONES = [
    Zone("T-07", 39.45, 33.10, 42, floor_ft=0, ceiling_ft=25_000, kind="NOTAM"),
    Zone("LTD-EGE", 38.65, 26.85, 34, floor_ft=0, ceiling_ft=99_999, kind="MILITARY",
         active_from=dtime(6, 0), active_to=dtime(20, 0)),
    Zone("LTD-DOGU", 38.70, 41.20, 48, floor_ft=0, ceiling_ft=99_999, kind="DANGER"),
]

ZONE_TITLES = {
    "T-07": "NOTAM sahası",
    "LTD-EGE": "Ege askeri tatbikat sahası",
    "LTD-DOGU": "Doğu tehlikeli saha",
}

BIRD_ROUTES = [
    ("Kuzey-Güney göç koridoru", [(41.45, 28.6), (40.1, 30.1), (38.8, 31.8), (37.2, 32.0), (36.35, 31.0)]),
    ("Doğu Anadolu göç koridoru", [(40.9, 39.8), (39.8, 38.4), (38.5, 37.6), (37.8, 36.8)]),
]

METAR_STATIONS = ("LTAC", "LTFM", "LTFJ", "LTBJ", "LTAI")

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
AIRPORT_LOOKUP = {code: (name, city) for city, items in CITY_AIRPORTS.items() for code, name in items}
