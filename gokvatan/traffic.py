"""Trafik kaynağı: simülasyon veya gerçek gözetim verisi.

Kaynaklar
  * sim     — dahili uçuş simülasyonu (eğitim ve tanıtım; varsayılan).
  * sbs     — ADS-B alıcısının SBS-1 / BaseStation çıktısı (TCP, ör. dump1090 / readsb, 30003. kapı).
  * json    — ADS-B alıcısının aircraft.json çıktısı (HTTP, ör. http://alici:8080/data/aircraft.json).
  * replay  — daha önce kaydedilmiş gözetim verisini kayıttan oynatma (doğrulama ve eğitim).

Program alıcıya yalnızca bağlanıp okur; alıcıya hiçbir şey göndermez. Alıcıdan gelen her satır isteğe bağlı
olarak kayıt dosyasına yazılır (`gozetim_kayitlari/`); bu dosya sonradan kayıttan oynatılabilir ve
`python -m gokvatan.surveillance_check` ile uyarı doğrulama raporuna dönüştürülebilir.

Ayar istasyona aittir: `config/trafik.json`; bilgisayar geneli `trafik.json` (istasyon ayarıyla aynı klasörde)
varsa o geçerlidir ve uygulamadan değiştirilemez. Kaynak seçimi Sistem Yöneticisi / bilgi güvenliği yetkisi ister.

Veri kesilirse bu bir uyarıdır, sessizce eski görüntü gösterilmez: FEED_TIMEOUT_S boyunca mesaj gelmezse kaynak
"veri yok" durumuna geçer ve operasyon motoru en üst öncelikli GÖZETİM VERİSİ YOK uyarısını üretir.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from avionics import adsb
from cockpit_ai import paths

from . import __version__

SOURCES = {"sim": "Simülasyon", "sbs": "ADS-B alıcısı (SBS, TCP)", "json": "ADS-B alıcısı (aircraft.json, HTTP)",
           "replay": "Kayıttan oynatma"}
DEFAULTS = {"source": "sim", "host": "127.0.0.1", "port": 30003,
            "url": "http://127.0.0.1:8080/data/aircraft.json", "file": "", "speed": 1.0, "loop": False,
            "record": False}
FEED_TIMEOUT_S = 10.0          # bu süre (kaynak saatiyle) veri gelmezse "veri yok"
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_BUFFER = 64 * 1024
RECORD_ROTATE_BYTES = 256 * 1024 * 1024
USER_AGENT = f"GOKVATAN/{__version__}"


class ConfigManaged(PermissionError):
    pass


# ------------------------------------------------------------------ ayar
def _clean(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    if not isinstance(cfg, dict):
        return out
    src = str(cfg.get("source", "sim"))
    out["source"] = src if src in SOURCES else "sim"
    out["host"] = str(cfg.get("host", DEFAULTS["host"])).strip()[:253] or DEFAULTS["host"]
    try:
        port = int(cfg.get("port", DEFAULTS["port"]))
    except (TypeError, ValueError):
        port = DEFAULTS["port"]
    out["port"] = port if 1 <= port <= 65535 else DEFAULTS["port"]
    out["url"] = str(cfg.get("url", DEFAULTS["url"])).strip()[:2000]
    out["file"] = str(cfg.get("file", "")).strip()
    try:
        out["speed"] = min(max(float(cfg.get("speed", 1.0)), 0.25), 60.0)
    except (TypeError, ValueError):
        out["speed"] = 1.0
    out["loop"] = bool(cfg.get("loop", False))
    out["record"] = bool(cfg.get("record", False))
    return out


def load_config() -> dict:
    machine = paths.machine_traffic_file()
    if machine.is_file():
        try:
            return dict(_clean(json.loads(machine.read_text("utf-8"))), managed=True, managed_file=str(machine))
        except (OSError, ValueError):
            return dict(DEFAULTS, managed=True, managed_file=str(machine), invalid=True)
    try:
        return _clean(json.loads(paths.traffic_file().read_text("utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_config(cfg: dict) -> dict:
    if paths.machine_traffic_file().is_file():
        raise ConfigManaged(f"Trafik kaynağı bu bilgisayarda bilgi işlem birimi tarafından belirlenmiş "
                            f"({paths.machine_traffic_file()}); uygulamadan değiştirilemez.")
    clean = _clean(cfg)
    paths.write_json_atomic(paths.traffic_file(), clean)
    return clean


def validate(cfg: dict) -> Optional[str]:
    """Kaydetmeden önce denetim; hata metni veya None."""
    src = cfg.get("source")
    if src == "sbs" and not str(cfg.get("host", "")).strip():
        return "Alıcı adresi boş."
    if src == "json":
        u = urllib.parse.urlparse(str(cfg.get("url", "")))
        if u.scheme not in ("http", "https") or not u.netloc:
            return "Adres http:// veya https:// ile başlamalı (ör. http://192.168.1.20:8080/data/aircraft.json)."
    if src == "replay" and not Path(str(cfg.get("file", ""))).is_file():
        return "Kayıt dosyası bulunamadı."
    return None


# ------------------------------------------------------------------ kayıt
class Recorder:
    """Alıcıdan gelen ham veriyi zaman damgasıyla dosyaya yazar (avionics.adsb.format_record biçimi)."""

    def __init__(self, folder: Optional[Path] = None, rotate_bytes: int = RECORD_ROTATE_BYTES):
        self.folder = Path(folder) if folder else paths.surveillance_dir()
        self.rotate_bytes = rotate_bytes
        self.lock = threading.Lock()
        self.fh = None
        self.path: Optional[Path] = None
        self.bytes = 0
        self.lines = 0
        self.error = ""

    def _open(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = self.folder / f"gozetim-{stamp}.log"
        n = 1
        while path.exists():
            n += 1
            path = self.folder / f"gozetim-{stamp}-{n}.log"
        self.fh = open(path, "w", encoding="utf-8", newline="\n")
        self.fh.write(adsb.REC_HEADER + "\n")
        self.path, self.bytes = path, 0

    def write(self, t: float, kind: str, payload: str) -> None:
        with self.lock:
            if self.error:
                return
            try:
                if self.fh is None or self.bytes >= self.rotate_bytes:
                    self.close_file()
                    self._open()
                rec = adsb.format_record(t, kind, payload)
                self.fh.write(rec)
                self.bytes += len(rec)
                self.lines += 1
            except OSError as ex:
                self.error = f"kayıt yazılamadı: {ex}"

    def flush(self) -> None:
        with self.lock:
            if self.fh is not None:
                try:
                    self.fh.flush()
                except OSError:
                    pass

    def close_file(self) -> None:
        if self.fh is not None:
            try:
                self.fh.close()
            except OSError:
                pass
            self.fh = None

    def close(self) -> None:
        with self.lock:
            self.close_file()


# ------------------------------------------------------------------ kaynaklar
@dataclass
class SourceStatus:
    ok: bool
    text: str          # durum çubuğu metni
    detail: str = ""


class Source:
    """Arka planda veri okuyan kaynak. Arayüz iş parçacığı yalnızca tracker.snapshot / status çağırır."""
    kind = ""

    def __init__(self, recorder: Optional[Recorder] = None):
        self.tracker = adsb.Tracker()
        self.recorder = recorder
        self.connected = False
        self.error = ""
        self.finished = False
        self.last_data_t = 0.0          # son verinin kaynak saatiyle zamanı
        self.started_t = 0.0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # kaynak saati: canlı kaynakta duvar saati; kayıttan oynatmada kaydın saati
    def clock(self) -> float:
        return time.time()

    def start(self) -> "Source":
        self.started_t = self.clock()
        self._thread = threading.Thread(target=self._run_safe, name=f"trafik-{self.kind}", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._interrupt()
        if self._thread is not None:
            self._thread.join(timeout=3)
        if self.recorder is not None:
            self.recorder.close()

    def _interrupt(self) -> None:
        pass

    def _run_safe(self) -> None:
        try:
            self._run()
        except Exception as ex:               # beklenmeyen hata: kaynak durur, durum çubuğunda görünür
            self.error = f"beklenmeyen hata: {ex}"
            self.connected = False

    def _run(self) -> None:
        raise NotImplementedError

    def _feed(self, t: float, kind: str, payload: str, msgs) -> None:
        if self.recorder is not None:
            self.recorder.write(t, kind, payload)
        self.tracker.update_many(msgs)
        self.last_data_t = t

    def data_age(self) -> float:
        now = self.clock()
        ref = self.last_data_t or self.started_t
        return max(0.0, now - ref)

    def stale(self) -> bool:
        return not self.finished and self.data_age() > FEED_TIMEOUT_S

    def describe(self) -> str:
        return SOURCES.get(self.kind, self.kind)

    def status(self) -> SourceStatus:
        n = len(self.tracker.tracks)
        rec = ""
        if self.recorder is not None:
            rec = "  ·  KAYIT HATASI" if self.recorder.error else "  ·  kayıt açık"
        if self.stale():
            why = f": {self.error}" if self.error and not self.connected else ""
            return SourceStatus(False, f"{self.describe()}  ·  VERİ YOK {self.data_age():.0f} sn{why}{rec}",
                                self.error)
        return SourceStatus(True, f"{self.describe()}  ·  {n} iz  ·  son veri {self.data_age():.1f} sn"
                            .replace(".", ",") + rec)


class SbsSource(Source):
    kind = "sbs"

    def __init__(self, host: str, port: int, recorder: Optional[Recorder] = None):
        super().__init__(recorder)
        self.host, self.port = host, int(port)
        self._sock: Optional[socket.socket] = None

    def describe(self) -> str:
        return f"ADS-B {self.host}:{self.port}"

    def _interrupt(self) -> None:
        s = self._sock
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    def _run(self) -> None:
        backoff = 2.0
        while not self._stop.is_set():
            try:
                with socket.create_connection((self.host, self.port), timeout=5) as sock:
                    self._sock = sock
                    sock.settimeout(1.0)
                    self.connected, self.error, backoff = True, "", 2.0
                    buf = b""
                    while not self._stop.is_set():
                        try:
                            chunk = sock.recv(65536)
                        except socket.timeout:
                            continue
                        if not chunk:
                            raise ConnectionError("alıcı bağlantıyı kapattı")
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        if len(buf) > MAX_BUFFER:          # satır sonu gelmeyen veri: at
                            buf = b""
                        t = time.time()
                        for raw in lines:
                            line = raw.decode("ascii", "replace").strip()
                            if line:
                                m = adsb.parse_sbs(line, t)
                                self._feed(t, "SBS", line, [m])
            except (OSError, ConnectionError) as ex:
                if self._stop.is_set():
                    break
                self.connected = False
                self.error = str(ex) or ex.__class__.__name__
            finally:
                self._sock = None
                if self.recorder is not None:
                    self.recorder.flush()
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 30.0)


class JsonSource(Source):
    kind = "json"

    def __init__(self, url: str, interval: float = 1.0, recorder: Optional[Recorder] = None):
        super().__init__(recorder)
        self.url, self.interval = url, interval

    def describe(self) -> str:
        u = urllib.parse.urlparse(self.url)
        return f"ADS-B {u.netloc}"

    def _run(self) -> None:
        if urllib.parse.urlparse(self.url).scheme not in ("http", "https"):
            self.error = "adres http:// veya https:// ile başlamalı"
            return
        n = 0
        while not self._stop.is_set():
            t = time.time()
            try:
                req = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=3) as r:
                    body = r.read(MAX_JSON_BYTES + 1)
                if len(body) > MAX_JSON_BYTES:
                    raise ValueError("yanıt çok büyük")
                doc = json.loads(body)
                msgs = adsb.parse_json(doc, t)
                self._feed(t, "JSON", json.dumps(doc, separators=(",", ":"), ensure_ascii=True), msgs)
                self.connected, self.error = True, ""
            except (OSError, ValueError) as ex:
                self.connected = False
                self.error = str(ex) or ex.__class__.__name__
            n += 1
            if self.recorder is not None and n % 10 == 0:
                self.recorder.flush()
            self._stop.wait(max(0.2, self.interval - (time.time() - t)))


class ReplaySource(Source):
    """Kayıt dosyasını kaydın kendi zamanlamasıyla (× hız) oynatır. Kaynak saati kaydın saatidir: uyarılar,
    izlerin yaşı ve veri kesintileri kayıttaki gibi görünür."""
    kind = "replay"

    def __init__(self, path, speed: float = 1.0, loop: bool = False):
        super().__init__(None)
        self.path = Path(path)
        self.speed = speed
        self.loop = loop
        self.t0_file: Optional[float] = None
        self.t_end: Optional[float] = None
        self._t0_wall = time.time()
        self._t_virtual = 0.0
        self.records = 0
        self._lock = threading.Lock()
        self._first = self._peek_first()

    def _peek_first(self) -> Optional[float]:
        try:
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for t, _k, _p in adsb.read_records(fh):
                    return t
        except OSError as ex:
            self.error = str(ex)
        return None

    def describe(self) -> str:
        return f"Kayıttan oynatma ×{self.speed:g}"

    def clock(self) -> float:
        with self._lock:
            if self.t0_file is None:
                return self._first or time.time()
            if self.finished and self.t_end is not None:
                return self.t_end                   # kayıt bitti: son görüntü yerinde kalır
            return self.t0_file + (time.time() - self._t0_wall) * self.speed

    def set_speed(self, speed: float) -> None:
        with self._lock:
            if self.t0_file is not None:
                now_v = self.t0_file + (time.time() - self._t0_wall) * self.speed
                self.t0_file, self._t0_wall = now_v, time.time()
            self.speed = min(max(float(speed), 0.25), 60.0)

    def start(self) -> "Source":
        with self._lock:
            self.t0_file = self._first
            self._t0_wall = time.time()
        return super().start()

    def stale(self) -> bool:
        return not self.finished and self.t0_file is not None and self.data_age() > FEED_TIMEOUT_S

    def _run(self) -> None:
        if self._first is None:
            self.error = self.error or "kayıtta okunabilir veri yok"
            self.finished = True
            return
        while not self._stop.is_set():
            self.connected = True
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for t, kind, payload in adsb.read_records(fh):
                    while not self._stop.is_set():
                        wait = (t - self.clock()) / max(self.speed, 0.01)
                        if wait <= 0:
                            break
                        self._stop.wait(min(wait, 0.2))
                    if self._stop.is_set():
                        return
                    self._feed(t, kind, payload, adsb.messages_from_record(t, kind, payload))
                    self.records += 1
                    self.t_end = t
            if not self.loop:
                self.finished = True
                self.connected = False
                return
            self.tracker.clear()
            with self._lock:
                self.t0_file, self._t0_wall = self._first, time.time()

    def status(self) -> SourceStatus:
        stamp = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%d.%m.%Y %H:%M:%SZ")
        if self.error and not self.records:
            return SourceStatus(False, f"{self.describe()}  ·  {self.error}", self.error)
        if self.finished:
            return SourceStatus(True, f"{self.describe()}  ·  kayıt bitti ({stamp})")
        st = super().status()
        return SourceStatus(st.ok, f"{st.text}  ·  kayıt saati {stamp}", st.detail)


def make_source(cfg: dict) -> Optional[Source]:
    """Ayara göre kaynak (başlatılmamış). Simülasyon için None."""
    src = cfg.get("source", "sim")
    rec = Recorder() if cfg.get("record") and src in ("sbs", "json") else None
    if src == "sbs":
        return SbsSource(cfg["host"], cfg["port"], rec)
    if src == "json":
        return JsonSource(cfg["url"], 1.0, rec)
    if src == "replay":
        return ReplaySource(cfg["file"], cfg.get("speed", 1.0), cfg.get("loop", False))
    return None


# ------------------------------------------------------------------ örnek kayıt (simülasyondan)
def write_synthetic_recording(path, flights, models, duration_s: float = 600.0, step_s: float = 1.0,
                              t0: Optional[float] = None, extra=None) -> int:
    """Dahili simülasyonu SBS-1 kaydı olarak yazar: alıcının vereceği mesaj türleri ve sıklığıyla (kimlik 5 sn,
    konum ve hız her saniye, SSR kodu 10 sn). Sentetik veridir; gerçek trafik değildir — boru hattını (alıcı,
    kayıt, oynatma, uyarılar) sınamak ve tanıtmak içindir. `extra(t, i) -> [satır]` ek satır üretebilir.
    Döner: yazılan satır sayısı."""
    import copy

    from avionics.sim import Simulator
    flights = copy.deepcopy(list(flights))          # simülasyon uçuş nesnelerini yürütür; asılları değişmesin
    sim = Simulator(time_scale=1.0, loop=False)
    t0 = t0 if t0 is not None else time.time()
    addr = {f.ident: f"{0x4B0000 + i * 0x1F3:06X}" for i, f in enumerate(flights)}
    squawk = {f.ident: f"{0o4100 + i * 7:04o}" for i, f in enumerate(flights)}
    lines = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(adsb.REC_HEADER + "  (SENTETİK: dahili simülasyondan üretildi, gerçek trafik değildir)\n")
        steps = int(duration_s / step_s)
        for i in range(steps):
            t = t0 + i * step_s
            for f in flights:
                m = models.get(f.model)
                sim.step(f, m, step_s, t, None)
                st = sim.state.get(f.ident)
                if not st or st.phase == "LANDED":
                    continue
                hexid, cs = addr[f.ident], adsb.callsign_key(f.callsign)
                out = []
                if i % 5 == 0:
                    out.append(adsb.sbs_line(1, hexid, t, callsign=cs))
                out.append(adsb.sbs_line(3, hexid, t, alt_ft=st.alt, lat=f.lat, lon=f.lon, on_ground=False))
                out.append(adsb.sbs_line(4, hexid, t, gs_kt=st.gs_kt, track_deg=sim.ground_track(f),
                                         vs_fpm=st.vs_fpm))
                if i % 10 == 0:
                    out.append(adsb.sbs_line(6, hexid, t, alt_ft=st.alt, squawk=squawk[f.ident]))
                for line in out:
                    fh.write(adsb.format_record(t, "SBS", line))
                    lines += 1
            if extra is not None:
                for line in extra(t, i) or ():
                    fh.write(adsb.format_record(t, "SBS", line))
                    lines += 1
    return lines


def main(argv=None) -> int:
    """`python -m gokvatan.traffic --ornek-kayit DOSYA [--sure SN]`: alıcısı olmayan istasyonda kayıttan oynatmayı
    denemek için dahili uçuşlardan SENTETİK bir SBS-1 kaydı üretir."""
    import argparse

    from .models import DataMgr
    ap = argparse.ArgumentParser(prog="python -m gokvatan.traffic",
                                 description="Trafik kaynağı yardımcıları.")
    ap.add_argument("--ornek-kayit", metavar="DOSYA", required=True,
                    help="dahili uçuşlardan sentetik SBS-1 kaydı üret (gerçek trafik değildir)")
    ap.add_argument("--sure", type=float, default=600.0, help="kayıt süresi, sn (varsayılan 600)")
    a = ap.parse_args(argv)
    d = DataMgr()
    n = write_synthetic_recording(a.ornek_kayit, d.flights, d.models, duration_s=max(10.0, min(a.sure, 6 * 3600)))
    print(f"{a.ornek_kayit}: {n} satır (SENTETİK). Dosya → Trafik kaynağı → Kayıttan oynatma ile açılabilir.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
