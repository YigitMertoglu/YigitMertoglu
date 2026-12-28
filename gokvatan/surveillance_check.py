"""Gözetim kaydı doğrulama aracı.

Bir ADS-B kaydını (GÖKVATAN'ın kendi kayıt biçimi veya düz SBS-1 / BaseStation satırları) operasyon motorundan, ekranda
olacağı gibi kaydın kendi saatiyle geçirir ve rapor üretir. Rapor; verinin niteliğini (mesaj, iz, konum sıklığı,
reddedilen konum, kesinti), planlarla eşleşmeyi ve sistemin verdiği her uyarıyı (başlangıç zamanı, süresi, ilgili
izler) listeler.

QC koşulu K-1 (gerçek gözetim verisiyle doğrulama) için kullanılır: gerçek alıcıdan alınmış bir kayıt bu araçtan
geçirilir ve uyarı listesi, aynı zaman aralığının kurum kayıtlarıyla (ATC olay kaydı, STCA günlüğü) karşılaştırılır.
Araç uyarıların doğru olup olmadığına kendisi karar vermez; karşılaştırmayı yapacak kişiye eksiksiz liste verir.

    python -m gokvatan.surveillance_check KAYIT [--md rapor.md] [--csv uyarilar.csv] [--adim 1]
"""
from __future__ import annotations

import argparse
import csv
import io
import statistics
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from avionics import adsb

from . import __version__, traffic
from .models import DataMgr, OperationLog
from .ops import ALERT_TEXT, ALERT_TEXT_LIVE, OpsEngine

GAP_MIN_S = traffic.FEED_TIMEOUT_S


class _Clock(traffic.Source):
    """Kayıttan beslenen, iş parçacığı olmayan kaynak: saat kaydın saatidir."""
    kind = "replay"

    def __init__(self, label: str):
        super().__init__(None)
        self.now = 0.0
        self.label = label

    def clock(self) -> float:
        return self.now

    def describe(self) -> str:
        return self.label

    def _run(self) -> None:
        self._stop.wait()


@dataclass
class AlertRow:
    key: str
    level: str
    ident: str
    first_t: float
    last_t: float
    text: str

    @property
    def title(self) -> str:
        return ALERT_TEXT_LIVE.get(self.level) or ALERT_TEXT.get(self.level, self.level)

    @property
    def duration_s(self) -> float:
        return self.last_t - self.first_t


@dataclass
class Report:
    path: str
    synthetic: bool = False
    lines: int = 0
    records: int = 0
    unreadable_lines: int = 0
    invalid_records: int = 0
    messages: int = 0
    t_first: Optional[float] = None
    t_last: Optional[float] = None
    aircraft: int = 0
    with_callsign: int = 0
    with_position: int = 0
    correlated: int = 0
    pos_rate_median: Optional[float] = None
    rejected_positions: int = 0
    dropped_capacity: int = 0
    max_tracks: int = 0
    gaps: list = field(default_factory=list)            # (başlangıç, süre sn)
    alerts: list = field(default_factory=list)          # AlertRow
    emergencies: list = field(default_factory=list)     # (ilk zaman, icao, çağrı işareti, kod, tür)

    @property
    def duration_s(self) -> float:
        return (self.t_last - self.t_first) if self.t_first is not None and self.t_last is not None else 0.0

    # -------------------------------------------------------------- çıktı
    def to_markdown(self) -> str:
        z = _stamp
        out = ["# Gözetim kaydı doğrulama raporu", "",
               f"- Kayıt: `{self.path}`",
               f"- Araç: GÖKVATAN {__version__} `gokvatan.surveillance_check`",
               f"- Üretim: {datetime.now(timezone.utc):%d.%m.%Y %H:%M}Z", ""]
        if self.synthetic:
            out += ["> **SENTETİK KAYIT.** Bu kayıt dahili simülasyondan üretilmiştir; gerçek trafik değildir. "
                    "Veri yolunu sınar, QC K-1 kapanışı için kanıt değildir.", ""]
        out += ["## Veri", "", "| Ölçü | Değer |", "|---|---|",
                f"| Zaman aralığı | {z(self.t_first)} – {z(self.t_last)} ({_dur(self.duration_s)}) |",
                f"| Satır / kayıt | {self.lines} / {self.records} |",
                f"| Okunamayan satır | {self.unreadable_lines} |",
                f"| Geçerli mesaj içermeyen kayıt | {self.invalid_records} |",
                f"| Geçerli mesaj | {self.messages} ({self.messages / self.duration_s:.1f}/sn) |" if self.duration_s
                else f"| Geçerli mesaj | {self.messages} |",
                f"| Hava aracı (ICAO adresi) | {self.aircraft} |",
                f"| Çağrı işareti bildiren | {self.with_callsign} |",
                f"| Konum bildiren | {self.with_position} |",
                f"| Uçuş planıyla eşleşen | {self.correlated} |",
                f"| Aynı anda en çok iz | {self.max_tracks} |",
                f"| Konum sıklığı (iz başına, ortanca) | "
                f"{f'{self.pos_rate_median:.2f}/sn' if self.pos_rate_median is not None else '—'} |",
                f"| Reddedilen konum (fiziksel olarak imkânsız sıçrama) | {self.rejected_positions} |",
                f"| Kapasite nedeniyle alınmayan iz | {self.dropped_capacity} |", ""]
        out += [f"## Veri kesintileri (≥ {GAP_MIN_S:.0f} sn)", ""]
        if self.gaps:
            out += ["| Başlangıç | Süre |", "|---|---|"] + [f"| {z(t)} | {_dur(d)} |" for t, d in self.gaps]
        else:
            out.append("Kesinti yok.")
        out += ["", "## Acil durum kodları", ""]
        if self.emergencies:
            out += ["| İlk görülme | ICAO | Çağrı işareti | SSR | Durum |", "|---|---|---|---|---|"]
            out += [f"| {z(t)} | {icao} | {cs or '—'} | {sq or '—'} | {adsb.EMERGENCY_TEXT.get(kind, kind)} |"
                    for t, icao, cs, sq, kind in self.emergencies]
        else:
            out.append("Acil durum kodu yok.")
        counts = Counter(a.title for a in self.alerts)
        out += ["", "## Uyarılar", ""]
        if self.alerts:
            out.append("Türlere göre: " + ", ".join(f"{k} {v}" for k, v in counts.most_common()) + ".")
            out += ["", "| Başlangıç | Süre | Uyarı | İz | Açıklama |", "|---|---|---|---|---|"]
            out += [f"| {z(a.first_t)} | {_dur(a.duration_s)} | {a.title} | {a.ident} | {a.text.replace('|', '/')} |"
                    for a in self.alerts]
        else:
            out.append("Uyarı yok.")
        out += ["", "## Karşılaştırma için", "",
                "1. Uyarı listesini aynı zaman aralığının kurum kayıtlarıyla (ATC olay kaydı, STCA günlüğü, "
                "acil durum kayıtları) satır satır karşılaştırın.",
                "2. Kurum kaydında olup burada olmayan her olay (kaçırılan uyarı) ve burada olup kurumda karşılığı "
                "olmayan her uyarı (yersiz uyarı) ayrı ayrı not edilmelidir.",
                "3. GÖKVATAN STCA'sı meydan çevresinde (6 NM, meydan rakımı + 2.500 ft altı) tarama yapmaz; bu "
                "hacimdeki olaylar karşılaştırma dışında tutulmalıdır.",
                "4. Kesinti tablosundaki aralıklarda sistem 'GÖZETİM VERİSİ YOK' uyarısı vermiştir; bu aralıklar "
                "alıcı tarafı sorunudur."]
        return "\n".join(out) + "\n"

    def alerts_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["baslangic_utc", "bitis_utc", "sure_sn", "tur", "uyari", "iz", "aciklama"])
        for a in self.alerts:
            w.writerow([_stamp(a.first_t), _stamp(a.last_t), f"{a.duration_s:.0f}", a.level, a.title, a.ident, a.text])
        return buf.getvalue()


def _stamp(t: Optional[float]) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d.%m.%Y %H:%M:%SZ") if t is not None else "—"


def _dur(s: float) -> str:
    s = int(round(s))
    return f"{s // 3600} sa {s % 3600 // 60:02d} dk" if s >= 3600 else (f"{s // 60} dk {s % 60:02d} sn" if s >= 60
                                                                       else f"{s} sn")


def analyze(path, step_s: float = 1.0, data: Optional[DataMgr] = None) -> Report:
    """Kaydı baştan sona işler. data: planlarla eşleştirme için uçuş planları (varsayılan: bu istasyonunkiler)."""
    path = Path(path)
    rep = Report(str(path))
    tmp = tempfile.TemporaryDirectory()
    ops = OpsEngine(data or DataMgr(), OperationLog(Path(tmp.name) / "oplog.jsonl"))
    src = _Clock(f"Kayıt {path.name}")
    ops.set_source(src)
    seen: dict[str, AlertRow] = {}
    first_pos: dict[str, float] = {}
    last_pos: dict[str, float] = {}
    n_pos: Counter = Counter()
    icaos, calls, emerg_seen = set(), set(), set()
    correlated = set()
    prev_t: Optional[float] = None
    next_step: Optional[float] = None

    def step(at: float) -> None:
        src.now = at
        ops.step(step_s)
        rep.max_tracks = max(rep.max_tracks, len(ops.live))
        for lf in ops.live.values():
            if lf.plan is not None:
                correlated.add(lf.icao)
            if lf.emergency and (lf.icao, lf.emergency) not in emerg_seen:
                emerg_seen.add((lf.icao, lf.emergency))
                rep.emergencies.append((at, lf.icao, lf.callsign, lf.squawk, lf.emergency))
        for a in ops.alerts.values():
            row = seen.get(a.key)
            if row is None:
                seen[a.key] = AlertRow(a.key, a.level, a.ident, at, at, a.text)
            else:
                row.last_t = at

    def lines():
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i == 0 and "SENTETİK" in line:
                    rep.synthetic = True
                s = line.strip()
                if s and not s.startswith("#"):
                    rep.lines += 1
                    yield s
    try:
        for t, kind, payload in adsb.read_records(lines()):
            rep.records += 1
            if prev_t is not None and t - prev_t >= GAP_MIN_S:
                rep.gaps.append((prev_t, t - prev_t))
            if next_step is None:
                next_step = src.started_t = src.now = t          # kaynak saati kaydın ilk anından başlar
            if prev_t is not None and t - next_step > 2 * adsb.DROP_S:      # uzun kesinti: atla
                step(next_step + traffic.FEED_TIMEOUT_S + step_s)            # kesinti uyarısı görülsün
                step(next_step + adsb.DROP_S + step_s)
                next_step = t
            while next_step <= t:
                step(next_step)
                next_step += step_s
            msgs = adsb.messages_from_record(t, kind, payload)
            if not msgs:
                rep.invalid_records += 1
            for m in msgs:
                rep.messages += 1
                icaos.add(m.icao)
                if m.callsign:
                    calls.add(m.icao)
                if m.lat is not None:
                    pt = m.pos_t or m.t
                    first_pos.setdefault(m.icao, pt)
                    last_pos[m.icao] = pt
                    n_pos[m.icao] += 1
            src._feed(t, kind, payload, msgs)
            rep.t_first = t if rep.t_first is None else rep.t_first
            rep.t_last = t
            prev_t = t
        if next_step is not None:
            step(next_step)
        tr = src.tracker
        rep.unreadable_lines = rep.lines - rep.records
        rep.aircraft = len(icaos)
        rep.with_callsign = len(calls)
        rep.with_position = len(n_pos)
        rep.correlated = len(correlated)
        rep.rejected_positions = tr.rejected_positions
        rep.dropped_capacity = tr.dropped_capacity
        rates = [(n_pos[i] - 1) / (last_pos[i] - first_pos[i]) for i in n_pos
                 if n_pos[i] >= 10 and last_pos[i] - first_pos[i] > 0]
        rep.pos_rate_median = statistics.median(rates) if rates else None
        rep.alerts = sorted(seen.values(), key=lambda a: (a.first_t, a.key))
    finally:
        ops.set_source(None)
        tmp.cleanup()
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gokvatan.surveillance_check",
                                 description="ADS-B gözetim kaydını operasyon motorundan geçirip rapor üretir.")
    ap.add_argument("kayit", help="kayıt dosyası (GÖKVATAN kaydı veya düz SBS-1 satırları)")
    ap.add_argument("--md", help="Markdown raporu bu dosyaya yaz (verilmezse ekrana)")
    ap.add_argument("--csv", help="uyarı listesini CSV olarak bu dosyaya yaz")
    ap.add_argument("--adim", type=float, default=1.0, help="değerlendirme adımı, sn (varsayılan 1)")
    a = ap.parse_args(argv)
    p = Path(a.kayit)
    if not p.is_file():
        print(f"Kayıt bulunamadı: {p}", file=sys.stderr)
        return 2
    rep = analyze(p, max(0.2, min(a.adim, 10.0)))
    md = rep.to_markdown()
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
        print(f"Rapor: {a.md}")
    else:
        sys.stdout.write(md)
    if a.csv:
        Path(a.csv).write_text(rep.alerts_csv(), encoding="utf-8-sig", newline="")   # satır sonu csv modülünden (\r\n)
        print(f"Uyarı listesi: {a.csv}")
    if not rep.records:
        print("Kayıtta okunabilir veri yok.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
