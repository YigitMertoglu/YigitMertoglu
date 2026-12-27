"""Otomatik yazdırma: ağ yazıcısı → USB yazıcı → yalnızca dosya.

Program bir PDF ürettiğinde (uçuş raporu, vardiya devir tutanağı, emniyet raporu, NOTAM brifingi)
belge önce **ağa bağlı** bir yazıcıya, ağ yazıcısı yoksa veya erişilemiyorsa **USB ile bağlı** bir
yazıcıya gönderilir. İkisi de yoksa belge yalnızca diske kaydedilir ve uygulama içinde
"yazdırılamadı" bilgisi verilir.

Yazıcılar işletim sisteminin yazıcı listesinden bulunur:
  * Windows: ``Win32_Printer`` (PowerShell) — bağlantı noktası adı ile tür belirlenir
    (``IP_``, ``WSD``, ``http``, ``\\\\sunucu\\`` → ağ; ``USB`` → USB). PDF/XPS/OneNote/Faks gibi
    sanal yazıcılar dikkate alınmaz.
  * Linux / macOS: CUPS ``lpstat -v`` / ``lpstat -p`` — aygıt adresinden tür belirlenir
    (``ipp://``, ``socket://``, ``lpd://``, ``dnssd://`` → ağ; ``usb://`` → USB).

Her deneme ``yazdirma_kayitlari.txt`` dosyasına yazılır.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .config import IS_WINDOWS, dirs

NETWORK, USB, OTHER = "ag", "usb", "diger"
KIND_TEXT = {NETWORK: "ağ", USB: "USB", OTHER: "diğer"}

VIRTUAL = re.compile(r"pdf|xps|onenote|fax|faks|send to|gönder|nul:|portprompt|file:", re.I)

Runner = Callable[[list, float], "subprocess.CompletedProcess"]


def _run(cmd: list, timeout: float = 15.0) -> subprocess.CompletedProcess:
    kw = {}
    if IS_WINDOWS:
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)


@dataclass
class Printer:
    name: str
    kind: str                 # NETWORK | USB | OTHER
    address: str = ""         # bağlantı noktası / aygıt adresi
    online: bool = True
    default: bool = False
    detail: str = ""

    @property
    def kind_text(self) -> str:
        return KIND_TEXT.get(self.kind, self.kind)


@dataclass
class PrintResult:
    ok: bool
    path: Path
    printer: str = ""
    kind: str = ""
    message: str = ""
    tried: list = field(default_factory=list)      # [(yazıcı, tür, hata)]
    disabled: bool = False                          # otomatik yazdırma kapalı

    @property
    def kind_text(self) -> str:
        return KIND_TEXT.get(self.kind, self.kind)


# ---------------------------------------------------------------- sınıflandırma
def classify_port(port: str, name: str = "") -> str:
    """Windows bağlantı noktası veya CUPS aygıt adresinden yazıcı türü."""
    p = (port or "").strip().lower()
    if not p or VIRTUAL.search(name or "") or VIRTUAL.search(p):
        return OTHER
    if p.startswith("usb") or p.startswith("usb://") or "usb" in p.split(":")[0]:
        return USB
    if (p.startswith(("ip_", "wsd", "http", "ipp", "ipps", "socket", "lpd", "dnssd", "smb", "\\\\", "tcp"))
            or re.match(r"^\d{1,3}(\.\d{1,3}){3}", p)):
        return NETWORK
    return OTHER


def parse_lpstat(dev_out: str, status_out: str = "", default_out: str = "") -> list[Printer]:
    """``lpstat -v``, ``lpstat -p`` ve ``lpstat -d`` çıktısından yazıcı listesi."""
    disabled = set()
    for line in status_out.splitlines():
        m = re.match(r"(?:printer|yazıcı)\s+(\S+)\s+(.*)", line.strip(), re.I)
        if m and re.search(r"disabled|devre dışı|kapalı", m.group(2), re.I):
            disabled.add(m.group(1))
    m = re.search(r":\s*(\S+)\s*$", default_out.strip())
    default = m.group(1) if m else ""
    out = []
    for line in dev_out.splitlines():
        m = re.match(r"device for\s+([^:]+):\s*(\S+)", line.strip(), re.I)
        if not m:
            continue
        name, uri = m.group(1).strip(), m.group(2)
        out.append(Printer(name, classify_port(uri, name), uri, name not in disabled, name == default,
                           "devre dışı" if name in disabled else ""))
    return out


def parse_windows(js: str) -> list[Printer]:
    """``Win32_Printer | ConvertTo-Json`` çıktısından yazıcı listesi."""
    js = (js or "").strip()
    if not js:
        return []
    data = json.loads(js)
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        name = str(d.get("Name") or "")
        port = str(d.get("PortName") or "")
        kind = classify_port(port, name)
        if kind == OTHER and d.get("Network") and not VIRTUAL.search(name):
            kind = NETWORK                     # \\sunucu\yazıcı biçimindeki paylaşılan yazıcı
        offline = bool(d.get("WorkOffline"))
        out.append(Printer(name, kind, port, not offline, bool(d.get("Default")),
                           "çevrimdışı" if offline else ""))
    return out


def discover(runner: Runner = _run) -> list[Printer]:
    """İşletim sisteminin tanıdığı yazıcılar (sanal yazıcılar dahil; tür OTHER)."""
    try:
        if IS_WINDOWS:
            ps = ("Get-CimInstance Win32_Printer | Select-Object Name,PortName,Default,WorkOffline,Network"
                  " | ConvertTo-Json -Compress")
            r = runner(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], 20)
            return parse_windows(r.stdout) if r.returncode == 0 else []
        if not shutil.which("lpstat"):
            return []
        v = runner(["lpstat", "-v"], 10)
        p = runner(["lpstat", "-p"], 10)
        d = runner(["lpstat", "-d"], 10)
        return parse_lpstat(v.stdout or "", p.stdout or "", d.stdout or "")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def order(printers: list[Printer], prefer: str = "") -> list[Printer]:
    """Deneme sırası: (tercih edilen) → ağ yazıcıları → USB yazıcılar. Varsayılan ve çevrimiçi öne alınır."""
    usable = [p for p in printers if p.kind in (NETWORK, USB)]
    rank = {NETWORK: 0, USB: 1}
    usable.sort(key=lambda p: (p.name != prefer, rank[p.kind], not p.online, not p.default, p.name))
    return usable


# ---------------------------------------------------------------- ayarlar
@dataclass
class PrintSettings:
    auto: bool = True             # PDF üretildiğinde otomatik yazdır
    prefer: str = ""              # tercih edilen yazıcı (boş: otomatik seçim)
    copies: int = 1

    @staticmethod
    def path() -> Path:
        return dirs().config / "yazdirma.json"

    @classmethod
    def load(cls) -> "PrintSettings":
        try:
            d = json.loads(cls.path().read_text(encoding="utf-8"))
            return cls(bool(d.get("auto", True)), str(d.get("prefer", "")), max(1, min(5, int(d.get("copies", 1)))))
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- gönderim
def _sumatra() -> Optional[str]:
    import os
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("LOCALAPPDATA", "")):
        for sub in ("SumatraPDF\\SumatraPDF.exe",):
            c = Path(base) / sub if base else None
            if c and c.exists():
                return str(c)
    return shutil.which("SumatraPDF")


def send(pdf: Path, printer: Printer, copies: int = 1, runner: Runner = _run) -> tuple[bool, str]:
    """PDF'i belirtilen yazıcıya gönderir. (başarılı, hata/ayrıntı)"""
    try:
        if IS_WINDOWS:
            sp = _sumatra()
            if sp:
                cmd = [sp, "-print-to", printer.name, "-print-settings", f"{copies}x", "-silent", str(pdf)]
            else:
                ps = (f"Start-Process -FilePath '{str(pdf)}' -Verb PrintTo "
                      f"-ArgumentList '\"{printer.name}\"' -WindowStyle Hidden")
                cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps]
        else:
            cmd = ["lp", "-d", printer.name, "-n", str(copies), "-t", pdf.stem, str(pdf)]
        r = runner(cmd, 30)
        if r.returncode == 0:
            return True, (r.stdout or "").strip()
        return False, ((r.stderr or r.stdout or "").strip() or f"çıkış kodu {r.returncode}")[:200]
    except (OSError, subprocess.SubprocessError) as ex:
        return False, str(ex)[:200]


def log_line(text: str) -> None:
    try:
        p = dirs().logs / "yazdirma_kayitlari.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass


def print_document(pdf: Path, title: str = "", settings: Optional[PrintSettings] = None,
                   printers: Optional[list[Printer]] = None, runner: Runner = _run,
                   force: bool = False) -> PrintResult:
    """Belgeyi ağ → USB sırasıyla yazdırır; hiçbiri olmazsa yalnızca kaydedilmiş olarak döner."""
    pdf = Path(pdf)
    st = settings or PrintSettings.load()
    ts = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    if not st.auto and not force:
        return PrintResult(False, pdf, message="Otomatik yazdırma kapalı; belge kaydedildi.", disabled=True)
    found = discover(runner) if printers is None else printers
    cands = order(found, st.prefer)
    res = PrintResult(False, pdf)
    for p in cands:
        ok, info = send(pdf, p, st.copies, runner)
        if ok:
            res.ok, res.printer, res.kind = True, p.name, p.kind
            res.message = f"{p.name} yazıcısına gönderildi ({p.kind_text} bağlantısı)."
            if res.tried:
                res.message += " Önce denenen " + ", ".join(n for n, _k, _e in res.tried) + " yanıt vermedi."
            break
        res.tried.append((p.name, p.kind_text, info))
    if not res.ok:
        if not cands:
            res.message = "Ağa veya USB ile bağlı yazıcı bulunamadı. Belge dosya olarak kaydedildi."
        else:
            res.message = ("Yazıcılara gönderilemedi (" + "; ".join(f"{n}: {e}" for n, _k, e in res.tried)
                           + "). Belge dosya olarak kaydedildi.")
    log_line(f"{ts} | {title or pdf.stem} | {'GÖNDERİLDİ' if res.ok else 'YAZDIRILAMADI'} | "
             f"{res.printer or '-'} | {res.kind_text or '-'} | {pdf.name}"
             + ("" if res.ok else f" | {res.message}"))
    return res


def describe(printers: list[Printer]) -> str:
    """Durum çubuğu için kısa metin."""
    o = order(printers)
    if not o:
        return "Yazıcı yok"
    return f"Yazıcı: {o[0].name} ({o[0].kind_text})"
