"""ADS-B gözetim verisi: alıcı çıktısını çözme, iz birleştirme, kayıt dosyası biçimi.

Desteklenen alıcı çıktıları (dump1090, dump1090-fa, readsb ve aynı biçimi veren alıcılar):

  * SBS-1 / BaseStation metin akışı — TCP, alışılmış kapı 30003. Her satır bir mesajdır, virgülle ayrılmış
    22 alan: MSG, mesaj türü (1–8), oturum, hava aracı, ICAO adresi, uçuş, üretim tarihi / saati, kayıt tarihi /
    saati, çağrı işareti, irtifa (ft, basınç), yer sürati (kt), iz (°), enlem, boylam, dikey hız (ft/dk), SSR
    kodu, uyarı, acil durum, SPI, yerde. Bir mesajda yalnızca türüne ait alanlar doludur; iz, aynı ICAO adresine
    gelen mesajlar birleştirilerek kurulur.
  * aircraft.json — HTTP; alıcının o anki tüm hava araçları (hex, flight, alt_baro, gs, track, baro_rate,
    squawk, emergency, category, lat, lon, seen, seen_pos). Eski dump1090 adları (altitude, speed, vert_rate)
    da okunur.

ADS-B kimlik doğrulamasız bir yayındır: hatalı veya sahte konum gönderilebilir. Bu modül yalnızca makullük
denetimi yapar (geçersiz değer, fiziksel olarak imkânsız konum sıçraması, aşırı uzun satır, iz sayısı sınırı);
gözetim verisinin doğruluğunu garanti etmez. Operasyonel kullanımda kurumun onaylı gözetim kaynağı esastır.

Bu modül ağ ve dosya işlemi yapmaz (bkz. `gokvatan/traffic.py`); saf ve test edilebilirdir.
"""
from __future__ import annotations

import calendar
import json
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Iterable, Iterator, Optional

from .geo import haversine_nm, initial_bearing

MAX_LINE = 512             # SBS satırı bundan uzunsa bozuk sayılır
MAX_TRACKS = 3000          # aynı anda tutulan en fazla iz (taşkın verisine karşı)
COAST_S = 12.0             # bu süre konum gelmezse iz "son konum" (coast) olarak gösterilir, çatışma taramasına girmez
DROP_S = 60.0              # bu süre hiç mesaj gelmezse iz silinir
MAX_SPEED_KT = 1200.0      # iki konum arası bundan hızlı sıçrama makul değildir
JUMP_MIN_NM = 2.0          # kısa mesafeli sıçramalar (konum çözümleme gürültüsü) denetlenmez
JUMP_ACCEPT_AFTER = 3      # art arda bu kadar tutarlı "sıçrama" gelirse eski konumun hatalı olduğu kabul edilir

_HEX = re.compile(r"~?[0-9A-F]{6}")
_SQUAWK = re.compile(r"[0-7]{4}")

# SSR acil durum kodları (ICAO Doc 4444 / Doc 8168) ve aircraft.json "emergency" değerleri
EMERGENCY_SQUAWK = {"7500": "unlawful", "7600": "nordo", "7700": "general"}
EMERGENCY_TEXT = {
    "unlawful": "YASA DIŞI MÜDAHALE (7500)",
    "nordo": "TELSİZ ARIZASI (7600)",
    "general": "GENEL ACİL DURUM (7700)",
    "minfuel": "MİNİMUM YAKIT",
    "lifeguard": "AMBULANS UÇUŞU (öncelik)",
    "downed": "DÜŞEN HAVA ARACI",
}
EMERGENCY_ORDER = ("unlawful", "downed", "general", "nordo", "minfuel", "lifeguard")


@dataclass
class Message:
    """Tek bir alıcı mesajının çözülmüş alanları. None: alan bu mesajda yok."""
    icao: str
    t: float                                   # mesajın zamanı (alıcı saati, epoch sn)
    source: str = ""                           # "SBS3", "JSON" ...
    callsign: Optional[str] = None
    alt_ft: Optional[float] = None
    gs_kt: Optional[float] = None
    track_deg: Optional[float] = None
    vs_fpm: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    pos_t: Optional[float] = None              # konumun zamanı (JSON'da seen_pos); yoksa t
    squawk: Optional[str] = None
    emergency: Optional[str] = None            # EMERGENCY_TEXT anahtarı veya "" (yok)
    on_ground: Optional[bool] = None
    category: Optional[str] = None


@dataclass
class AdsbTrack:
    icao: str
    first_t: float
    last_t: float
    callsign: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    pos_t: float = 0.0
    alt_ft: Optional[float] = None
    gs_kt: Optional[float] = None
    track_deg: Optional[float] = None
    vs_fpm: float = 0.0
    squawk: str = ""
    emergency: str = ""
    on_ground: bool = False
    category: str = ""
    messages: int = 0
    positions: int = 0
    rejected: int = 0
    _jump_run: int = 0

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None

    def pos_age(self, now: float) -> float:
        return max(0.0, now - self.pos_t) if self.has_position else float("inf")

    def coasting(self, now: float) -> bool:
        return self.pos_age(now) > COAST_S

    @property
    def emergency_kind(self) -> str:
        """En ağır acil durum: SSR kodu veya ADS-B acil durum alanı. Yoksa ""."""
        found = {EMERGENCY_SQUAWK.get(self.squawk, ""), self.emergency}
        return next((k for k in EMERGENCY_ORDER if k in found), "")


# ------------------------------------------------------------------ ayrıştırma
def _num(v) -> Optional[float]:
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def _flag(v: str) -> Optional[bool]:
    v = (v or "").strip()
    if v in ("-1", "1"):
        return True
    if v == "0":
        return False
    return None


_TR = str.maketrans("ÇĞİIÖŞÜçğıiöşü", "CGIIOSUCGIIOSU")
_CS_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def callsign_key(v) -> str:
    """Çağrı işaretinin karşılaştırma anahtarı: ADS-B'de çağrı işareti en çok 8 karakterlik A–Z / 0–9'dur.
    Türkçe harfler ve ayraçlar uçuş planındaki yazımla eşleşebilsin diye sadeleştirilir ("GÖKBEY 4" → "GOKBEY4")."""
    return "".join(ch for ch in str(v or "").translate(_TR).upper() if ch in _CS_CHARS)[:8]


def _callsign(v) -> Optional[str]:
    cs = "".join(ch for ch in str(v or "").upper() if ch in _CS_CHARS)[:8]
    return cs or None


def _in(v: Optional[float], lo: float, hi: float) -> Optional[float]:
    return v if v is not None and lo <= v <= hi else None


def _sanitize(m: Message) -> Message:
    """Aralık dışı değerleri atar (alan yokmuş gibi)."""
    m.alt_ft = _in(m.alt_ft, -2000, 70000)
    m.gs_kt = _in(m.gs_kt, 0, 2000)
    m.track_deg = None if m.track_deg is None or not 0 <= m.track_deg <= 360 else m.track_deg % 360
    m.vs_fpm = _in(m.vs_fpm, -20000, 20000)
    if _in(m.lat, -90, 90) is None or _in(m.lon, -180, 180) is None or (m.lat == 0 and m.lon == 0):
        m.lat = m.lon = m.pos_t = None
    if m.squawk is not None and not _SQUAWK.fullmatch(m.squawk):
        m.squawk = None
    return m


def _sbs_time(date: str, clock: str) -> Optional[float]:
    """SBS tarih/saat alanları ("2026/12/28", "15:03:44.123") → epoch. Alıcı saati UTC kabul edilir; yalnızca
    kayıttan oynatmada göreli zaman için kullanılır."""
    try:
        dt = datetime.strptime(f"{date.strip()} {clock.strip()}", "%Y/%m/%d %H:%M:%S.%f")
    except ValueError:
        try:
            dt = datetime.strptime(f"{date.strip()} {clock.strip()}", "%Y/%m/%d %H:%M:%S")
        except ValueError:
            return None
    return calendar.timegm(dt.timetuple()) + dt.microsecond / 1e6


def parse_sbs(line: str, t_rx: Optional[float] = None) -> Optional[Message]:
    """SBS-1 satırı → Message. Bozuk veya desteklenmeyen satır için None.

    t_rx verilmezse mesajın kendi üretim zamanı kullanılır (kayıttan oynatma)."""
    if not line or len(line) > MAX_LINE:
        return None
    p = line.strip().split(",")
    if len(p) < 11 or p[0] != "MSG":
        return None
    try:
        mtype = int(p[1])
    except ValueError:
        return None
    if not 1 <= mtype <= 8:
        return None
    icao = p[4].strip().upper()
    if not _HEX.fullmatch(icao):
        return None
    p += [""] * (22 - len(p))
    t = t_rx if t_rx is not None else _sbs_time(p[6], p[7])
    if t is None:
        return None
    m = Message(icao, t, f"SBS{mtype}", callsign=_callsign(p[10]), alt_ft=_num(p[11]), gs_kt=_num(p[12]),
                track_deg=_num(p[13]), lat=_num(p[14]), lon=_num(p[15]), vs_fpm=_num(p[16]),
                squawk=p[17].strip() or None, on_ground=_flag(p[21]))
    if m.lat is not None:
        m.pos_t = t
    return _sanitize(m)


def parse_json(doc, t_rx: Optional[float] = None) -> list[Message]:
    """aircraft.json → Message listesi. Zaman: t_rx (alındığı an) veya belgenin "now" alanı; her hava aracının
    "seen" / "seen_pos" süresi düşülür."""
    if not isinstance(doc, dict):
        return []
    base = t_rx if t_rx is not None else _num(doc.get("now"))
    if base is None:
        return []
    out: list[Message] = []
    items = doc.get("aircraft")
    for a in (items if isinstance(items, list) else [])[:MAX_TRACKS]:
        if not isinstance(a, dict):
            continue
        icao = str(a.get("hex", "")).strip().upper()
        if not _HEX.fullmatch(icao):
            continue
        seen = _num(a.get("seen"))
        if seen is not None and seen > DROP_S:
            continue                             # alıcının da uzun süredir duymadığı hava aracı
        seen = max(seen or 0.0, 0.0)
        alt = a.get("alt_baro", a.get("altitude"))
        ground = alt == "ground"
        emerg = str(a.get("emergency") or "").strip().lower()
        m = Message(icao, base - seen, "JSON", callsign=_callsign(a.get("flight")),
                    alt_ft=None if ground else _num(alt), gs_kt=_num(a.get("gs", a.get("speed"))),
                    track_deg=_num(a.get("track")),
                    vs_fpm=_num(a.get("baro_rate", a.get("geom_rate", a.get("vert_rate")))),
                    lat=_num(a.get("lat")), lon=_num(a.get("lon")),
                    squawk=str(a.get("squawk")).strip() if a.get("squawk") is not None else None,
                    emergency=emerg if emerg in EMERGENCY_TEXT else ("" if emerg else None),
                    on_ground=True if ground else (False if alt is not None else None),
                    category=str(a.get("category"))[:2] if a.get("category") else None)
        if m.lat is not None:
            sp = _num(a.get("seen_pos"))
            if sp is not None and sp > DROP_S:
                m.lat = m.lon = None             # konum çok eski: kullanılmaz
            else:
                m.pos_t = base - max(sp if sp is not None else seen, 0.0)
        out.append(_sanitize(m))
    return out


# ------------------------------------------------------------------ iz birleştirme
class Tracker:
    """ICAO adresine göre izleri tutar. Alıcı iş parçacığı `update`, arayüz `snapshot` çağırır (kilitli)."""

    def __init__(self, max_tracks: int = MAX_TRACKS, drop_s: float = DROP_S):
        self.max_tracks = max_tracks
        self.drop_s = drop_s
        self.tracks: dict[str, AdsbTrack] = {}
        self.lock = threading.Lock()
        self.messages = 0
        self.rejected_positions = 0
        self.dropped_capacity = 0
        self.last_t = 0.0

    def clear(self) -> None:
        with self.lock:
            self.tracks.clear()
            self.messages = self.rejected_positions = self.dropped_capacity = 0
            self.last_t = 0.0

    def update_many(self, msgs: Iterable[Optional[Message]]) -> None:
        for m in msgs:
            if m is not None:
                self.update(m)

    def update(self, m: Message) -> None:
        with self.lock:
            tr = self.tracks.get(m.icao)
            if tr is None:
                if len(self.tracks) >= self.max_tracks:
                    self.dropped_capacity += 1
                    return
                tr = self.tracks[m.icao] = AdsbTrack(m.icao, m.t, m.t)
            elif m.t < tr.last_t - self.drop_s:
                return                           # çok eski (sırası karışmış) mesaj
            self.messages += 1
            self.last_t = max(self.last_t, m.t)
            tr.messages += 1
            tr.last_t = max(tr.last_t, m.t)
            if m.callsign:
                tr.callsign = m.callsign
            if m.alt_ft is not None:
                tr.alt_ft = m.alt_ft
            if m.on_ground is not None:
                tr.on_ground = m.on_ground
            if m.gs_kt is not None:
                tr.gs_kt = m.gs_kt
            if m.track_deg is not None:
                tr.track_deg = m.track_deg
            if m.vs_fpm is not None:
                tr.vs_fpm = m.vs_fpm
            if m.squawk is not None:
                tr.squawk = m.squawk
            if m.emergency is not None:
                tr.emergency = m.emergency
            if m.category:
                tr.category = m.category
            if m.lat is not None and m.lon is not None:
                self._position(tr, m.lat, m.lon, m.pos_t if m.pos_t is not None else m.t)

    def _position(self, tr: AdsbTrack, lat: float, lon: float, pt: float) -> None:
        if tr.has_position:
            if pt <= tr.pos_t:
                return                           # daha yeni konum zaten var
            d = haversine_nm((tr.lat, tr.lon), (lat, lon))
            dt = pt - tr.pos_t
            if d > JUMP_MIN_NM and d / max(dt, 0.5) * 3600 > MAX_SPEED_KT:
                tr.rejected += 1
                self.rejected_positions += 1
                tr._jump_run += 1
                if tr._jump_run < JUMP_ACCEPT_AFTER:
                    return
            if tr.gs_kt is None and dt >= 1.0 and d > 0:     # hız mesajı yoksa (ör. yalnızca konum) türet
                tr.gs_kt = d / dt * 3600
                tr.track_deg = initial_bearing((tr.lat, tr.lon), (lat, lon))
        tr.lat, tr.lon, tr.pos_t = lat, lon, pt
        tr.positions += 1
        tr._jump_run = 0

    def prune(self, now: float) -> int:
        with self.lock:
            old = [k for k, tr in self.tracks.items() if now - tr.last_t > self.drop_s]
            for k in old:
                del self.tracks[k]
            return len(old)

    def snapshot(self, now: float) -> list[AdsbTrack]:
        """Konumu bilinen ve silinme süresini aşmamış izlerin kopyaları."""
        self.prune(now)
        with self.lock:
            return [replace(tr) for tr in self.tracks.values() if tr.has_position and tr.pos_age(now) <= self.drop_s]


# ------------------------------------------------------------------ kayıt dosyası
REC_HEADER = "# GOKVATAN gözetim kaydı v1 — satır: zaman(epoch sn)<TAB>SBS|JSON<TAB>ham veri"


def format_record(t: float, kind: str, payload: str) -> str:
    payload = payload.replace("\r", "").replace("\n", " ")
    return f"{t:.3f}\t{kind}\t{payload}\n"


def read_records(lines: Iterable[str]) -> Iterator[tuple[float, str, str]]:
    """Kayıt satırları → (zaman, tür, ham veri). Doğrudan alıcıdan alınmış düz SBS satırlarını da okur
    (ör. `nc alici 30003 > kayit.txt`); bu durumda zaman, satırdaki üretim zamanıdır."""
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line or line.startswith("#"):
            continue
        if line.startswith("MSG,"):
            if len(line) > MAX_LINE:
                continue
            p = line.split(",")
            t = _sbs_time(p[6], p[7]) if len(p) > 7 else None
            if t is not None:
                yield t, "SBS", line
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3 or parts[1] not in ("SBS", "JSON"):
            continue
        t = _num(parts[0])
        if t is not None:
            yield t, parts[1], parts[2]


def messages_from_record(t: float, kind: str, payload: str) -> list[Message]:
    if kind == "SBS":
        m = parse_sbs(payload, t)
        return [m] if m else []
    try:
        return parse_json(json.loads(payload), t)
    except (ValueError, RecursionError):
        return []


# ------------------------------------------------------------------ SBS üretimi (sınama ve örnek kayıt)
def sbs_line(mtype: int, icao: str, t: float, *, callsign: str = "", alt_ft: Optional[float] = None,
             gs_kt: Optional[float] = None, track_deg: Optional[float] = None, lat: Optional[float] = None,
             lon: Optional[float] = None, vs_fpm: Optional[float] = None, squawk: str = "",
             on_ground: Optional[bool] = None) -> str:
    """Tek bir SBS-1 satırı üretir (dump1090 biçimi)."""
    d = time.gmtime(t)
    date = time.strftime("%Y/%m/%d", d)
    clock = time.strftime("%H:%M:%S", d) + f".{int((t % 1) * 1000):03d}"

    def f(v, fmt):
        return "" if v is None else format(v, fmt)
    gnd = "" if on_ground is None else ("-1" if on_ground else "0")
    emerg = "-1" if squawk in EMERGENCY_SQUAWK else ("0" if squawk else "")
    fields = ["MSG", str(mtype), "1", "1", icao, "1", date, clock, date, clock, callsign,
              f(alt_ft, ".0f"), f(gs_kt, ".0f"), f(track_deg, ".0f"), f(lat, ".5f"), f(lon, ".5f"),
              f(vs_fpm, ".0f"), squawk, "0" if squawk else "", emerg, "0" if squawk else "", gnd]
    return ",".join(fields)
