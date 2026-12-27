"""NOTAM içe aktarma ve kullanımı.

GÖKVATAN NOTAM üretmez: NOTAM'lar AIS (Türkiye'de DHMİ NOTAM ofisi, Avrupa'da EAD) tarafından
yayımlanır. Program yayımlanmış NOTAM'ları ICAO biçimindeki metinden içe aktarır, çözümler ve
kullanır:

  * Q satırında koordinat / yarıçap ve alt / üst limit bulunan saha NOTAM'ları (kısıtlı, tehlikeli,
    yasak saha, tatbikat, atış, İHA, paraşüt vb.) haritaya çizilir; trafik izleme, rota önerisi ve
    rota denetimi bu sahaları da hesaba katar. Günlük çalışma saati (D alanı) uygulanır.
  * Meydan ve pist kapanışları divert (acil durum meydanı) önerisine yansır; kapanan meydana
    seyreden uçuş için uyarı üretilir.
  * Uçuş brifingi: kalkış / varış meydanı ve rota koridorundaki NOTAM'lar, PDF olarak.
  * Vardiya devri özetinde yeni ve süresi dolmak üzere olan NOTAM'lar.

İçe aktarma yolları: metni yapıştırma, .txt dosyası seçme ve **NOTAM gelen klasörü**
(``GOKVATAN/notam_gelen``). AIS ile kurulacak otomatik aktarım bu klasöre dosya bıraktığında
program dosyayı kendiliğinden içe aktarır ve ``islenen`` alt klasörüne taşır.

NOTAMN (yeni), NOTAMR (değiştiren) ve NOTAMC (iptal eden) desteklenir. Tüm işlemler hash zincirli
"notam" kaydına eklenir; güncel liste bu kayıttan türetilir. Saatler UTC'dir.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Optional

from avionics import airports as avair
from avionics.airspace import Zone
from avionics.geo import haversine_nm, segment_distance_nm
from cockpit_ai import paths
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor, require

from . import config

EV_ADD = "NOTAM_EKLE"
EV_CANCEL = "NOTAM_IPTAL"

SOURCES = {"paste": "Metin (yapıştırma)", "file": "Dosya", "inbox": "NOTAM gelen klasörü"}

# Q kodu 2.–3. harf: konu (ICAO Doc 8126 kısaltılmış liste)
SUBJECTS = {
    "AA": "Asgari irtifa", "AC": "Kontrol bölgesi (CTR)", "AE": "Kontrol sahası (CTA)", "AF": "Uçuş bilgi bölgesi (FIR)",
    "AH": "Üst kontrol sahası", "AT": "Terminal kontrol sahası (TMA)", "AR": "ATS rotası", "AN": "RNAV rotası",
    "CA": "Hava-yer telsiz", "CR": "Radar", "CS": "Gözetim radarı (SSR)",
    "FA": "Meydan", "FF": "Yangın ve kurtarma", "FU": "Yakıt ikmali", "FH": "Helikopter pisti",
    "IC": "ILS", "ID": "ILS DME", "IG": "Süzülüş yolu (GP)", "IL": "Yön verici (LOC)", "IM": "Orta işaretleyici",
    "LA": "Yaklaşma ışıkları", "LR": "Pist ışıkları", "LX": "Taksi yolu ışıkları", "LB": "Meydan bikını",
    "MA": "Hareket sahası", "MR": "Pist", "MX": "Taksi yolu", "MN": "Apron", "MP": "Park pozisyonu", "MS": "Stopway",
    "NB": "NDB", "ND": "DME", "NV": "VOR", "NM": "VOR/DME", "NT": "VORTAC",
    "OB": "Engel", "OL": "Engel ışıkları",
    "PA": "Standart varış (STAR)", "PD": "Standart kalkış (SID)", "PI": "Aletli yaklaşma usulü", "PH": "Bekleme usulü",
    "RA": "Hava sahası rezervasyonu", "RD": "Tehlikeli saha", "RM": "Askerî faaliyet sahası", "RP": "Yasak saha",
    "RR": "Kısıtlı saha", "RT": "Geçici kısıtlı saha",
    "SA": "ATIS", "SE": "Uçuş bilgi hizmeti", "SL": "Akım kontrol merkezi", "ST": "Kule (TWR)", "SP": "Yaklaşma kontrol",
    "WA": "Hava gösterisi", "WB": "Akrobasi uçuşu", "WE": "Tatbikat", "WF": "Havada yakıt ikmali", "WG": "Planör uçuşu",
    "WJ": "Hedef / pankart çekme", "WL": "Serbest balon", "WM": "Füze, top veya roket atışı", "WP": "Paraşüt atlayışı",
    "WR": "Radyoaktif madde", "WS": "Gaz yakma / tahliye", "WT": "Toplu uçak hareketi", "WU": "İnsansız hava aracı",
    "WV": "Kol uçuşu", "WW": "Volkanik faaliyet", "WZ": "Model uçak",
}
# Q kodu 4.–5. harf: durum
CONDITIONS = {
    "AS": "hizmet dışı", "AU": "kullanılamaz", "AW": "tamamen geri çekildi", "AH": "çalışma saatleri değişti",
    "AL": "sınırlamalarla faal", "AP": "önceden izne tabi", "AR": "talep üzerine faal", "CA": "faal",
    "CC": "tamamlandı", "CD": "devreden çıkarıldı", "CH": "değişti", "CL": "yeniden açıldı", "CN": "iptal edildi",
    "CS": "kuruldu", "HW": "çalışma var", "HX": "kuşlar yoğun", "LC": "kapalı", "LT": "sınırlı", "LP": "yasak",
    "LR": "kullanım sınırlı", "LW": "yapılacak", "LL": "kısa mesafede kullanılabilir", "XX": "",
}
AREA_SUBJECTS = {"RA", "RD", "RM", "RP", "RR", "RT"}           # + W ile başlayan tüm uyarılar
CLOSED = {"LC", "AU", "LP"}
UNSERVICEABLE = {"AS", "AU"}


class NotamError(ValueError):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ------------------------------------------------------------------ çözümleme
HEAD_RE = re.compile(r"\(?\s*([A-Z])(\d{4})/(\d{2})\s+NOTAM([NRC])(?:\s+([A-Z]\d{4}/\d{2}))?", re.M)
Q_RE = re.compile(r"^\s*([A-Z]{4})\s*/\s*Q([A-Z]{4})\s*/\s*([IVK]{1,2})?\s*/\s*([NBOMK]{1,3})?\s*/\s*([AEWK]{1,2})?"
                  r"\s*/\s*(\d{3})\s*/\s*(\d{3})\s*/\s*(\d{4})([NS])(\d{5})([EW])(\d{3})?")


def split(text: str) -> list[str]:
    """Birden fazla NOTAM içeren metni NOTAM'lara ayırır."""
    text = (text or "").replace("\r", "")
    starts = [m.start() for m in HEAD_RE.finditer(text)]
    out = []
    for i, s in enumerate(starts):
        chunk = text[s:starts[i + 1] if i + 1 < len(starts) else len(text)].strip()
        if chunk:
            out.append(chunk)
    return out


def _fields(body: str) -> dict[str, str]:
    """Q) A) B) C) D) E) F) G) alanlarını sırasıyla ayırır."""
    out, pos = {}, 0
    order = "QABCDEFG"
    found = []
    for k in order:
        m = re.compile(rf"(?:^|\s){k}\)\s*").search(body, pos)
        if m:
            found.append((k, m.start(), m.end()))
            pos = m.end()
    for i, (k, _s, e) in enumerate(found):
        end = found[i + 1][1] if i + 1 < len(found) else len(body)
        out[k] = body[e:end].strip()
    return out


def _dt(text: str, what: str) -> datetime:
    m = re.match(r"(\d{10})", text.strip())
    if not m:
        raise NotamError(f"{what} alanı YYAAGGSSDD biçiminde olmalıdır (ör. 2612270600).")
    try:
        return datetime.strptime(m.group(1), "%y%m%d%H%M")
    except ValueError:
        raise NotamError(f"{what} alanındaki tarih geçersiz: {m.group(1)}") from None


def _limit(text: str) -> Optional[int]:
    """F / G alanı: SFC, GND, UNL, FL250, 5000FT AMSL → ft."""
    t = (text or "").upper().replace(" ", "")
    if not t:
        return None
    if t.startswith(("SFC", "GND")):
        return 0
    if t.startswith("UNL"):
        return 99_999
    m = re.match(r"FL(\d{2,3})", t)
    if m:
        return int(m.group(1)) * 100
    m = re.match(r"(\d+)(FT|M)", t)
    if m:
        v = int(m.group(1))
        return v if m.group(2) == "FT" else round(v * 3.281)
    return None


def _schedule(text: str) -> Optional[tuple[dtime, dtime]]:
    """D alanından basit günlük pencere: 'DAILY 0600-1800', '0600-1800', 'H24' (yok sayılır)."""
    t = (text or "").upper()
    m = re.search(r"\b(\d{4})\s*-\s*(\d{4})\b", t)
    if not m or "H24" in t:
        return None
    try:
        a = dtime(int(m.group(1)[:2]) % 24, int(m.group(1)[2:]) % 60)
        b = dtime(int(m.group(2)[:2]) % 24, int(m.group(2)[2:]) % 60)
    except ValueError:
        return None
    return a, b


@dataclass
class Notam:
    id: str                       # A1234/26
    kind: str                     # N | R | C
    ref: str = ""                 # NOTAMR / NOTAMC'nin atıf yaptığı NOTAM
    fir: str = ""
    qcode: str = ""               # QRTCA
    traffic: str = ""
    purpose: str = ""
    scope: str = ""
    lower_ft: int = 0
    upper_ft: int = 99_999
    lat: Optional[float] = None
    lon: Optional[float] = None
    radius_nm: Optional[float] = None
    locations: list = field(default_factory=list)
    start: str = ""               # ISO, UTC
    end: str = ""                 # ISO, UTC; boş = PERM
    est: bool = False
    schedule: str = ""            # D alanı
    text: str = ""                # E alanı
    lower_text: str = ""
    upper_text: str = ""
    raw: str = ""

    # -- türetilen bilgiler
    @property
    def subject(self) -> str:
        return self.qcode[1:3] if len(self.qcode) == 5 else ""

    @property
    def condition(self) -> str:
        return self.qcode[3:5] if len(self.qcode) == 5 else ""

    @property
    def start_dt(self) -> Optional[datetime]:
        return datetime.fromisoformat(self.start) if self.start else None

    @property
    def end_dt(self) -> Optional[datetime]:
        return datetime.fromisoformat(self.end) if self.end else None

    @property
    def is_area(self) -> bool:
        return (self.radius_nm is not None and self.lat is not None and self.radius_nm < 999
                and (self.subject in AREA_SUBJECTS or self.subject.startswith("W"))
                and self.condition not in ("CN", "AW", "CC", "CD"))

    @property
    def location(self) -> str:
        return " ".join(self.locations) or self.fir

    def subject_text(self) -> str:
        s = SUBJECTS.get(self.subject, self.subject or "—")
        c = CONDITIONS.get(self.condition, self.condition.lower())
        return f"{s} {c}".strip()

    def limits_text(self) -> str:
        def f(v: int) -> str:
            if v <= 0:
                return "SFC"
            if v >= 99_999:
                return "UNL"
            return f"FL{v // 100:03d}"
        return f"{f(self.lower_ft)}–{f(self.upper_ft)}"

    def period_text(self) -> str:
        s = self.start_dt.strftime("%d.%m.%Y %H:%M") if self.start_dt else "—"
        e = (self.end_dt.strftime("%d.%m.%Y %H:%M") + (" (tahmini)" if self.est else "")) if self.end_dt else "PERM"
        return f"{s} – {e} UTC"

    def runways(self) -> list[str]:
        """E metninden pist tanımları (RWY 16L/34R → ['16L', '34R'])."""
        out = []
        for m in re.finditer(r"\bRWY\s*(\d{2}[LRC]?)(?:\s*/\s*(\d{2}[LRC]?))?", self.text.upper()):
            out += [g for g in m.groups() if g]
        return out

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Notam":
        keys = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in keys})


def parse(text: str) -> Notam:
    text = (text or "").strip()
    m = HEAD_RE.search(text)
    if not m:
        raise NotamError("NOTAM başlığı bulunamadı (ör. 'A1234/26 NOTAMN').")
    nid = f"{m.group(1)}{m.group(2)}/{m.group(3)}"
    kind, ref = m.group(4), m.group(5) or ""
    if kind in "RC" and not ref:
        raise NotamError(f"{nid}: NOTAM{kind} için değiştirilen / iptal edilen NOTAM numarası yazılmalıdır.")
    body = text[m.end():].rstrip().rstrip(")")
    f = _fields(body)
    if "A" not in f or "B" not in f or ("E" not in f and kind != "C"):
        raise NotamError(f"{nid}: A), B) ve E) alanları zorunludur.")
    n = Notam(nid, kind, ref, raw=text)
    q = f.get("Q", "")
    qm = Q_RE.match(q)
    if qm:
        n.fir, n.qcode = qm.group(1), "Q" + qm.group(2)
        n.traffic, n.purpose, n.scope = qm.group(3) or "", qm.group(4) or "", qm.group(5) or ""
        n.lower_ft, n.upper_ft = int(qm.group(6)) * 100, int(qm.group(7)) * 100
        if n.upper_ft >= 99_900:
            n.upper_ft = 99_999
        la, lo = qm.group(8), qm.group(10)
        n.lat = (int(la[:2]) + int(la[2:]) / 60) * (1 if qm.group(9) == "N" else -1)
        n.lon = (int(lo[:3]) + int(lo[3:]) / 60) * (1 if qm.group(11) == "E" else -1)
        if qm.group(12):
            n.radius_nm = float(int(qm.group(12)))
    elif q:
        qc = re.search(r"Q([A-Z]{4})", q)
        n.qcode = "Q" + qc.group(1) if qc else ""
        n.fir = q[:4] if re.match(r"[A-Z]{4}", q) else ""
    n.locations = re.findall(r"\b[A-Z]{4}\b", f["A"])[:8]
    n.start = _dt(f["B"], "B)").isoformat()
    c = f.get("C", "").upper()
    if c and not c.startswith("PERM"):
        end = _dt(c, "C)")
        if end <= datetime.fromisoformat(n.start):
            raise NotamError(f"{nid}: bitiş (C) başlangıçtan (B) sonra olmalıdır.")
        n.end, n.est = end.isoformat(), "EST" in c
    n.schedule = f.get("D", "")
    n.text = re.sub(r"\s+", " ", f.get("E", "")).strip()
    n.lower_text, n.upper_text = f.get("F", "").strip(), f.get("G", "").strip()
    lo, hi = _limit(n.lower_text), _limit(n.upper_text)
    if lo is not None:
        n.lower_ft = lo
    if hi is not None:
        n.upper_ft = hi
    return n


# ------------------------------------------------------------------ kayıt ve durum
def _log() -> AuditLog:
    return AuditLog(log="notam")


@dataclass
class Record:
    notam: Notam
    ts: str                         # içe aktarma zamanı (yerel)
    by: str
    source: str
    cancelled: str = ""             # iptal eden NOTAM no veya "elle"
    cancel_ts: str = ""
    cancel_note: str = ""
    replaced_by: str = ""

    @property
    def id(self) -> str:
        return self.notam.id

    def state(self, now: Optional[datetime] = None) -> str:
        now = now or utcnow()
        if self.replaced_by:
            return "replaced"
        if self.cancelled:
            return "cancelled"
        s, e = self.notam.start_dt, self.notam.end_dt
        if e and e <= now:
            return "expired"
        if s and s > now:
            return "pending"
        return "active"


STATE_TEXT = {"active": "Yürürlükte", "pending": "Başlamadı", "expired": "Süresi doldu",
              "cancelled": "İptal edildi", "replaced": "Değiştirildi"}


def snapshot(rows: Optional[list] = None) -> dict[str, Record]:
    recs: dict[str, Record] = {}
    for r in (rows if rows is not None else _log().read()):
        ev, d = r.get("event"), r.get("details") or {}
        if ev == EV_ADD:
            n = Notam.from_dict(d.get("notam") or {})
            rec = Record(n, r.get("ts", ""), d.get("by_name", r.get("actor", "")), d.get("source", ""))
            if n.kind == "R" and n.ref in recs:
                recs[n.ref].replaced_by = n.id
            recs[n.id] = rec
        elif ev == EV_CANCEL:
            rec = recs.get(d.get("id", ""))
            if rec and not rec.cancelled:
                rec.cancelled, rec.cancel_ts = d.get("by_notam") or "elle", r.get("ts", "")
                rec.cancel_note = d.get("note", "")
    return recs


@dataclass
class ImportResult:
    added: list = field(default_factory=list)
    replaced: list = field(default_factory=list)       # (yeni, eski)
    cancelled: list = field(default_factory=list)      # (iptal eden, iptal edilen)
    duplicates: list = field(default_factory=list)
    errors: list = field(default_factory=list)          # (parça başı, hata)

    def summary(self) -> str:
        parts = []
        if self.added:
            parts.append(f"{len(self.added)} NOTAM eklendi")
        if self.replaced:
            parts.append(f"{len(self.replaced)} NOTAM değiştirildi")
        if self.cancelled:
            parts.append(f"{len(self.cancelled)} NOTAM iptal edildi")
        if self.duplicates:
            parts.append(f"{len(self.duplicates)} NOTAM zaten kayıtlı")
        if self.errors:
            parts.append(f"{len(self.errors)} parça okunamadı")
        return ", ".join(parts) or "İçe aktarılacak NOTAM bulunamadı"


def preview(text: str) -> tuple[list[Notam], list[tuple[str, str]]]:
    """Kaydetmeden çözümleme (içe aktarma ekranındaki ön izleme)."""
    ok, bad = [], []
    for chunk in split(text):
        try:
            ok.append(parse(chunk))
        except NotamError as ex:
            bad.append((chunk.splitlines()[0][:60], str(ex)))
    if not ok and not bad and (text or "").strip():
        bad.append(((text or "").strip().splitlines()[0][:60], "NOTAM başlığı bulunamadı (ör. 'A1234/26 NOTAMN')."))
    return ok, bad


def import_text(actor: Actor, text: str, source: str = "paste") -> ImportResult:
    require(actor, "notam.manage")
    res = ImportResult()
    notams, res.errors = preview(text)
    recs = snapshot()
    log = _log()
    for n in notams:
        if n.id in recs:
            res.duplicates.append(n.id)
            continue
        details = {"notam": n.to_dict(), "source": source, "by_name": actor.full_name}
        log.write(actor.staff_id, EV_ADD, details)
        rec = Record(n, "", actor.full_name, source)
        if n.kind == "C":
            if n.ref in recs:
                log.write(actor.staff_id, EV_CANCEL, {"id": n.ref, "by_notam": n.id, "by_name": actor.full_name})
            res.cancelled.append((n.id, n.ref))
        elif n.kind == "R":
            res.replaced.append((n.id, n.ref))
        else:
            res.added.append(n.id)
        recs[n.id] = rec
    if res.added or res.replaced or res.cancelled:
        AuditLog().write(actor.staff_id, "NOTAM_IMPORT", {"source": source, "added": len(res.added),
                                                          "replaced": len(res.replaced),
                                                          "cancelled": len(res.cancelled)})
    return res


def cancel(actor: Actor, nid: str, note: str) -> None:
    """Elle iptal (ör. NOTAM ofisi iptali telefonla bildirdi, NOTAMC henüz gelmedi). Gerekçe zorunlu."""
    require(actor, "notam.manage")
    note = (note or "").strip()
    if not note:
        raise NotamError("İptal gerekçesi yazılmalıdır.")
    rec = snapshot().get(nid)
    if rec is None:
        raise NotamError(f"{nid} bulunamadı.")
    if rec.state() in ("cancelled", "replaced", "expired"):
        raise NotamError(f"{nid} zaten {STATE_TEXT[rec.state()].lower()}.")
    _log().write(actor.staff_id, EV_CANCEL, {"id": nid, "note": note[:300], "by_name": actor.full_name})
    AuditLog().write(actor.staff_id, "NOTAM_CANCEL", {"id": nid})


def scan_inbox(actor: Actor, inbox: Optional[Path] = None) -> Optional[ImportResult]:
    """Gelen klasöründeki .txt dosyalarını içe aktarır, 'islenen' (hatalıysa 'hatali') klasörüne taşır."""
    if not actor.can("notam.manage"):
        return None
    inbox = inbox or paths.notam_inbox()
    files = sorted(inbox.glob("*.txt")) if inbox.is_dir() else []
    if not files:
        return None
    total = ImportResult()
    for fp in files:
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        r = import_text(actor, text, "inbox")
        for k in ("added", "replaced", "cancelled", "duplicates", "errors"):
            getattr(total, k).extend(getattr(r, k))
        dest = inbox / ("hatali" if r.errors and not (r.added or r.replaced or r.cancelled or r.duplicates)
                        else "islenen")
        dest.mkdir(exist_ok=True)
        try:
            shutil.move(str(fp), str(dest / f"{datetime.now():%Y%m%d_%H%M%S}_{fp.name}"))
        except OSError:
            pass
    return total


# ------------------------------------------------------------------ sorgular
def records(viewer: Actor, recs: Optional[dict] = None) -> list[Record]:
    require(viewer, "notam.view")
    recs = recs if recs is not None else snapshot()
    return sorted(recs.values(), key=lambda r: (r.notam.start or "", r.id), reverse=True)


def in_force(recs: Optional[dict] = None, now: Optional[datetime] = None, within_h: float = 0) -> list[Notam]:
    """Yürürlükteki (ve isteğe bağlı olarak `within_h` saat içinde başlayacak) NOTAM'lar; iptal edenler hariç."""
    now = now or utcnow()
    recs = recs if recs is not None else snapshot()
    out = []
    for r in recs.values():
        if r.notam.kind == "C":
            continue
        st = r.state(now)
        if st == "active" or (st == "pending" and within_h and r.notam.start_dt <= now + timedelta(hours=within_h)):
            out.append(r.notam)
    return out


class NotamZone(Zone):
    """NOTAM'dan türetilen saha: geçerlilik (B–C) ve günlük çalışma saati UTC olarak denetlenir."""

    def __init__(self, n: Notam):
        sch = _schedule(n.schedule)
        kind = "PROHIBITED" if n.subject == "RP" else ("DANGER" if n.subject == "RD" else
                                                         ("MILITARY" if n.subject in ("RM", "WM", "WE") else "NOTAM"))
        super().__init__(n.id, n.lat, n.lon, n.radius_nm, n.lower_ft, n.upper_ft, kind,
                         sch[0] if sch else None, sch[1] if sch else None)
        self.notam = n

    def is_active(self, when: Optional[datetime] = None) -> bool:
        now = utcnow() if when is None else (when.astimezone(timezone.utc).replace(tzinfo=None)
                                              if when.tzinfo else when - _local_offset())
        s, e = self.notam.start_dt, self.notam.end_dt
        if (s and now < s) or (e and now >= e):
            return False
        if self.active_from is None or self.active_to is None:
            return True
        t = now.time()
        if self.active_from <= self.active_to:
            return self.active_from <= t <= self.active_to
        return t >= self.active_from or t <= self.active_to


def _local_offset() -> timedelta:
    return datetime.now().astimezone().utcoffset() or timedelta(0)


def zones(recs: Optional[dict] = None, now: Optional[datetime] = None) -> list[NotamZone]:
    """Haritaya çizilecek saha NOTAM'ları (yürürlükte veya 24 saat içinde başlayacak)."""
    return [NotamZone(n) for n in in_force(recs, now, within_h=24) if n.is_area]


@dataclass
class Closure:
    icao: str
    closed: bool = False
    runways: set = field(default_factory=set)
    notes: list = field(default_factory=list)


def closures(recs: Optional[dict] = None, now: Optional[datetime] = None) -> dict[str, Closure]:
    """Meydan / pist kapanışları ve seyrüsefer cihazı arızaları (yürürlükte olanlar)."""
    out: dict[str, Closure] = {}
    for n in in_force(recs, now):
        subj, cond = n.subject, n.condition
        for icao in n.locations:
            if subj == "FA" and cond in CLOSED:
                c = out.setdefault(icao, Closure(icao))
                c.closed = True
                c.notes.append(f"Meydan kapalı (NOTAM {n.id})")
            elif subj == "MR" and cond in CLOSED:
                rws = n.runways()
                c = out.setdefault(icao, Closure(icao))
                c.runways.update(rws)
                c.notes.append(f"Pist {'/'.join(rws) or ''} kapalı (NOTAM {n.id})".replace("Pist  ", "Pist "))
            elif subj in ("IC", "IG", "IL", "ID") and cond in UNSERVICEABLE:
                c = out.setdefault(icao, Closure(icao))
                rws = n.runways()
                c.notes.append(f"{SUBJECTS[subj]}{' RWY ' + '/'.join(rws) if rws else ''} hizmet dışı (NOTAM {n.id})")
    return out


# ------------------------------------------------------------------ uygulamaya yansıtma
_BASE_ZONES = list(config.ZONES)
_BASE_TITLES = dict(config.ZONE_TITLES)
_CLOSURES: dict[str, Closure] = {}


def apply(recs: Optional[dict] = None) -> tuple[int, int]:
    """Saha NOTAM'larını ortak saha listesine (config.ZONES), kapanışları divert hesabına yansıtır."""
    global _CLOSURES
    recs = recs if recs is not None else snapshot()
    nz = zones(recs)
    config.ZONES[:] = _BASE_ZONES + nz
    config.ZONE_TITLES.clear()
    config.ZONE_TITLES.update(_BASE_TITLES)
    for z in nz:
        config.ZONE_TITLES[z.name] = SUBJECTS.get(z.notam.subject, "NOTAM sahası")
    _CLOSURES = closures(recs)
    return len(nz), len(_CLOSURES)


def current_closures() -> dict[str, Closure]:
    return _CLOSURES


def apply_closures(airports: list) -> list:
    """Divert hesabı için: kapalı meydanları çıkarır, kapalı pistleri listeden düşer."""
    out = []
    for ap in airports:
        c = _CLOSURES.get(ap.icao)
        if c is None:
            out.append(ap)
            continue
        if c.closed:
            continue
        if c.runways:
            from dataclasses import replace
            ap = replace(ap, runways=[r for r in ap.runways if r[0] not in c.runways])
            if not ap.runways:
                continue
        out.append(ap)
    return out


def flight_warnings(flights) -> dict[str, str]:
    """Varış meydanı NOTAM ile kapalı olan uçuşlar: {uçuş: metin}."""
    out = {}
    for f in flights:
        ap = avair.find(f.dest)
        c = _CLOSURES.get(ap.icao) if ap else None
        if c and c.closed and f.status not in ("COMPLETED", "CANCELLED"):
            out[f.ident] = f"Varış meydanı {ap.icao} kapalı — {c.notes[0]}"
    return out


# ------------------------------------------------------------------ uçuş brifingi
@dataclass
class Briefing:
    flight: str
    origin: Optional[object]
    dest: Optional[object]
    dep: list
    arr: list
    enroute: list
    fir: list
    generated: datetime


def briefing(viewer: Actor, flight, corridor_nm: float = 25.0, recs: Optional[dict] = None,
             now: Optional[datetime] = None, window_h: float = 12.0) -> Briefing:
    """Uçuş öncesi bilgi bülteni (PIB): kalkış, varış, rota koridoru ve FIR geneli NOTAM'lar."""
    require(viewer, "notam.view")
    now = now or utcnow()
    ns = in_force(recs, now, within_h=window_h)
    org, dst = avair.find(flight.origin), avair.find(flight.dest)
    route = [tuple(p) for p in (flight.route or [])]
    dep, arr, enr, fir = [], [], [], []
    for n in ns:
        if org and org.icao in n.locations:
            dep.append(n)
        elif dst and dst.icao in n.locations:
            arr.append(n)
        elif n.lat is not None and n.radius_nm is not None and n.radius_nm < 999 and len(route) >= 2 and any(
                segment_distance_nm((n.lat, n.lon), a, b) <= n.radius_nm + corridor_nm
                for a, b in zip(route, route[1:])):
            enr.append(n)
        elif n.lat is not None and n.radius_nm is not None and len(route) == 1 and n.radius_nm < 999 and \
                haversine_nm((n.lat, n.lon), route[0]) <= n.radius_nm + corridor_nm:
            enr.append(n)
        elif n.radius_nm is None or n.radius_nm >= 999:
            fir.append(n)
    key = (lambda n: (n.start, n.id))
    return Briefing(flight.ident, org, dst, sorted(dep, key=key), sorted(arr, key=key), sorted(enr, key=key),
                    sorted(fir, key=key), now)


def briefing_pdf(viewer: Actor, flight, out_dir: Optional[Path] = None, company: Optional[dict] = None,
                 now: Optional[datetime] = None) -> Path:
    from reportlab.platypus import Spacer

    from .sms import _pdf
    b = briefing(viewer, flight, now=now)
    doc_no = f"GV-PIB-{flight.ident}-{b.generated:%y%m%d%H%M}"

    def section(P, grid, cm, title, items):
        st = [P(title, "h")]
        if not items:
            return st + [P("Bu bölüm için yürürlükte NOTAM yok.", "m")]
        rows = [[n.id, f"{n.location}\n{n.subject_text()}", f"{n.period_text()}"
                 + (f"\n{n.schedule}" if n.schedule else "") + f"\n{n.limits_text()}", n.text] for n in items]
        return st + [grid(["NOTAM", "Yer / konu", "Geçerlilik / limit", "Metin"], rows,
                          [2.0 * cm, 3.6 * cm, 3.8 * cm, 7.6 * cm])]

    def story(P, kv, grid, matrix, cm):
        ap = lambda a, code: f"{a.icao} {a.name}" if a else code
        st = [P("UÇUŞ ÖNCESİ BİLGİ BÜLTENİ (NOTAM)", "t"), Spacer(1, 4),
              P(f"{flight.ident} · {flight.callsign} · {ap(b.origin, flight.origin)} → {ap(b.dest, flight.dest)}", "m"),
              P("Bülten zamanı " + b.generated.strftime("%d.%m.%Y %H:%M UTC")
                + " · Kapsam: yürürlükte ve 12 saat içinde başlayacak NOTAM'lar, rota koridoru ±25 NM", "m")]
        st += section(P, grid, cm, f"1. KALKIŞ MEYDANI ({b.origin.icao if b.origin else flight.origin})", b.dep)
        st += section(P, grid, cm, f"2. VARIŞ MEYDANI ({b.dest.icao if b.dest else flight.dest})", b.arr)
        st += section(P, grid, cm, "3. ROTA ÜZERİ (SAHA / UYARI)", b.enroute)
        st += section(P, grid, cm, "4. FIR GENELİ", b.fir)
        st += [Spacer(1, 8), P("NOTAM'lar AIS tarafından yayımlanır; bu bülten GÖKVATAN'a içe aktarılmış NOTAM'lardan "
                               "derlenmiştir. Uçuş öncesinde resmî AIS bülteni ile karşılaştırınız.", "m")]
        return st

    return _pdf("Uçuş öncesi bilgi bülteni", doc_no, story, out_dir, company,
                footer="NOTAM uçuş brifingi · Hash zincirli NOTAM kaydından üretilmiştir.")


def handover_lines(since: datetime, now: Optional[datetime] = None, recs: Optional[dict] = None) -> list[tuple]:
    """Vardiya devri: devirden bu yana içe aktarılan ve 8 saat içinde süresi dolacak NOTAM'lar.
    (saat, NOTAM no, metin, seviye) listesi; `since` yerel saattir."""
    now_u = utcnow() if now is None else now
    recs = recs if recs is not None else snapshot()
    out = []
    for r in sorted(recs.values(), key=lambda r: r.ts):
        try:
            t = datetime.fromisoformat(r.ts[:19])
        except ValueError:
            continue
        if t < since:
            continue
        n = r.notam
        if n.kind == "C":
            out.append((t.strftime("%H:%M"), n.id, f"{n.ref} iptal edildi", "INFO"))
        else:
            crit = (n.subject in ("FA", "MR") and n.condition in CLOSED) or n.subject in ("RP", "RD", "WM")
            out.append((t.strftime("%H:%M"), n.id, f"Yeni: {n.location} {n.subject_text()} — {n.period_text()}",
                        "CAUTION" if crit else "INFO"))
    for n in in_force(recs, now_u):
        e = n.end_dt
        if e and e <= now_u + timedelta(hours=8):
            out.append(("", n.id, f"Süresi doluyor: {n.location} {n.subject_text()} — {e:%d.%m %H:%M} UTC", "INFO"))
    return out
