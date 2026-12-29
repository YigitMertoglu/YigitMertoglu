"""GÖKVATAN kurulum sihirbazı (İleri / Geri / Son).

Windows'ta KURULUM.cmd, Linux'ta kurulum.sh ile yönetici yetkisiyle açılır. Seçimlere göre deploy/ altındaki
kurulum betiğini (install-client / install-server) çalıştırır ve ilerlemeyi betiğin "[adım/toplam] açıklama"
satırlarından izler. Program dosyalarını kopyalayan ve güncelleyen motor gokvatan.kurulum.motor'dur; sihirbaz
yalnızca arayüzdür: aynı kurulum komut satırından da (betiklerle) yapılabilir.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from ..ui import theme
from . import motor

SRC = Path(__file__).resolve().parents[2]
WINDOWS = sys.platform.startswith("win")
STEP_RE = re.compile(r"^\[(\d+)/(\d+)\]\s*(.*)$")
FILES_RE = re.compile(r"Dosyalar hazırlanıyor:\s*(\d+)/(\d+)")
ENV_ESTIMATE = {"istasyon": 90 * 1024 * 1024, "sunucu": 160 * 1024 * 1024}   # sanal ortam ve bağımlılıklar
W, H = 820, 560
LABEL_W = 20                            # form satırı etiket genişliği (karakter)


# ------------------------------------------------------------------ seçimler ve komut
@dataclass
class Plan:
    kind: str = "istasyon"              # istasyon | sunucu
    target: str = ""
    connection: str = "bagimsiz"        # bagimsiz | sunucu
    url: str = ""
    key: str = ""
    ca: str = ""
    desktop: bool = True
    auto_update: bool = True
    database: str = "sqlite"            # sqlite | postgresql
    db_url: str = ""
    cert: str = ""
    cert_key: str = ""
    nssm: str = ""
    start_service: bool = True


@dataclass
class Existing:
    version: str = ""
    layout: str = ""                    # surumlu | tek_klasor | ""

    def text(self) -> str:
        if not self.version:
            return "kurulu değil"
        return f"GÖKVATAN {self.version} kurulu" + (" (eski yerleşim)" if self.layout == "tek_klasor" else "")


def default_target(kind: str, windows: bool = WINDOWS) -> str:
    if windows:
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        return str(base / ("GOKVATAN" if kind == "istasyon" else "GOKVATAN-Sunucu"))
    return "/opt/gokvatan" if kind == "istasyon" else "/opt/gokvatan-sunucu"


def detect(target: Path) -> Existing:
    """Hedef klasörde kurulu sürüm: sürümlü yerleşim (5.5+) veya tek klasör (app, 5.4 ve öncesi / sunucu)."""
    try:
        cur = motor.Install(target).current()
        if cur.get("surum"):
            return Existing(str(cur["surum"]), "surumlu")
    except (OSError, ValueError):
        pass
    legacy = target / motor.LEGACY_APP
    if (legacy / "gokvatan" / "__init__.py").is_file():
        return Existing(motor.version_of(legacy), "tek_klasor")
    return Existing()


def free_space(path: Path) -> Optional[int]:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def is_admin() -> bool:
    if WINDOWS:
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return os.geteuid() == 0


def python_for_scripts() -> str:
    """Betiklerin sanal ortamı kuracağı Python: sihirbazı çalıştıran yorumlayıcı (pythonw yerine python)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def build_command(plan: Plan, src: Path = SRC, windows: bool = WINDOWS, python: str = "") -> list[str]:
    python = python or python_for_scripts()
    station = plan.kind == "istasyon"
    if windows:
        script = src / "deploy" / "windows" / ("install-client.ps1" if station else "install-server.ps1")
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
               "-InstallDir", plan.target, "-Python", python]
        if station:
            if plan.connection == "sunucu":
                cmd += ["-Server", plan.url.rstrip("/"), "-Key", plan.key]
                cmd += ["-Ca", plan.ca] if plan.ca else []
                cmd += ["-AutoUpdate"] if plan.auto_update else []
            cmd += [] if plan.desktop else ["-NoDesktopShortcut"]
        else:
            cmd += ["-Nssm", plan.nssm] if plan.nssm else []
            cmd += ["-DbUrl", plan.db_url] if plan.database == "postgresql" else []
            cmd += ["-Cert", plan.cert, "-KeyFile", plan.cert_key] if plan.cert else []
            cmd += ["-Start"] if plan.start_service else []
        return cmd
    script = src / "deploy" / "linux" / ("install-client.sh" if station else "install-server.sh")
    cmd = ["bash", str(script), "--prefix", plan.target, "--python", python]
    if station:
        if plan.connection == "sunucu":
            cmd += ["--server", plan.url.rstrip("/"), "--key", plan.key]
            cmd += ["--ca", plan.ca] if plan.ca else []
            cmd += ["--auto-update"] if plan.auto_update else []
    else:
        cmd += ["--db-url", plan.db_url] if plan.database == "postgresql" else []
        cmd += ["--cert", plan.cert, "--key", plan.cert_key] if plan.cert else []
        cmd += ["--start"] if plan.start_service else []
    return cmd


def masked(cmd: list[str]) -> str:
    """Günlükte gösterilecek komut: istasyon anahtarı ve veritabanı parolası gizlenir.

    Windows istasyon betiğinde -Key, Linux istasyon betiğinde (--server ile birlikte) --key istasyon anahtarıdır;
    Linux sunucu betiğindeki --key ise TLS anahtar dosyasının yoludur ve gizlenmez."""
    secret = {"-Key"} | ({"--key"} if "--server" in cmd else set())
    out = []
    for i, a in enumerate(cmd):
        if i and cmd[i - 1] in secret:
            out.append("****")
        else:
            out.append(re.sub(r"://([^:/@]+):[^@]+@", r"://\1:****@", a))
    return " ".join(f'"{a}"' if " " in a else a for a in out)


class ScriptRun:
    """Kurulum betiğini arka planda çalıştırır; satırlar ve çıkış kodu kuyrukla arayüze aktarılır."""

    def __init__(self, cmd: list[str], cwd: Path = SRC):
        self.cmd, self.cwd = cmd, cwd
        self.events: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.proc: Optional[subprocess.Popen] = None

    def start(self) -> "ScriptRun":
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if WINDOWS else 0
        try:
            self.proc = subprocess.Popen(self.cmd, cwd=self.cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, creationflags=flags)
        except OSError as ex:
            self.events.put(("line", f"HATA: kurulum betiği başlatılamadı: {ex}"))
            self.events.put(("exit", 127))
            return
        assert self.proc.stdout is not None
        for raw in self.proc.stdout:
            self.events.put(("line", raw.decode("utf-8", errors="replace").rstrip("\r\n")))
        self.events.put(("exit", self.proc.wait()))


# ------------------------------------------------------------------ sayfalar
class Page:
    title = ""
    subtitle = ""
    step = ""                            # sol listedeki ad

    def __init__(self, wiz: "Wizard"):
        self.wiz = wiz
        self.frame = ttk.Frame(wiz.body)
        self.build(self.frame)

    def build(self, f: ttk.Frame) -> None:
        pass

    def applies(self) -> bool:
        return True

    def on_show(self) -> None:
        pass

    def validate(self) -> str:
        """Boş değilse sayfadan ilerlenmez; metin sayfanın altında gösterilir."""
        return ""

    def next_label(self) -> str:
        return "İleri >"


def _note(parent, text: str, style: str = "Muted.TLabel", wrap: int = 520, **pack) -> ttk.Label:
    lbl = ttk.Label(parent, text=text, style=style, wraplength=wrap, justify="left")
    lbl.pack(anchor="w", **({"pady": (0, 8)} | pack))
    return lbl


def _kv(parent, rows: list[tuple[str, str]], width: int = 22) -> ttk.Frame:
    fr = ttk.Frame(parent)
    for i, (k, v) in enumerate(rows):
        ttk.Label(fr, text=k, style="Muted.TLabel", width=width).grid(row=i, column=0, sticky="nw", pady=2)
        ttk.Label(fr, text=v, wraplength=380, justify="left").grid(row=i, column=1, sticky="nw", pady=2)
    fr.pack(anchor="w", fill="x")
    return fr


def _path_row(parent, var: tk.StringVar, label: str, kind: str = "file", types=None) -> ttk.Frame:
    fr = ttk.Frame(parent)
    ttk.Label(fr, text=label, width=LABEL_W).pack(side="left")
    ttk.Entry(fr, textvariable=var, width=28).pack(side="left", fill="x", expand=True)

    def browse():
        if kind == "dir":
            p = filedialog.askdirectory(parent=parent, initialdir=var.get() or None, mustexist=False)
        else:
            p = filedialog.askopenfilename(parent=parent, filetypes=types or [("Tüm dosyalar", "*")])
        if p:
            var.set(str(Path(p)))
    ttk.Button(fr, text="Gözat...", command=browse).pack(side="left", padx=(6, 0))
    fr.pack(anchor="w", fill="x", pady=3)
    return fr


class WelcomePage(Page):
    title = "GÖKVATAN kurulum sihirbazı"
    subtitle = "Uçuş Operasyon ve Emniyet Sistemi"
    step = "Hoş geldiniz"

    def build(self, f):
        _note(f, "Bu sihirbaz GÖKVATAN'ı bu bilgisayara kurar veya kurulu sürümü günceller. Her adımda seçiminizi "
                 "yapıp İleri'ye basın; kurulum Özet adımında onay verdiğinizde başlar.", style="TLabel")
        self.info = ttk.Frame(f)
        self.info.pack(anchor="w", fill="x", pady=(6, 10))
        _note(f, "Güncellemede yalnızca değişen dosyalar kopyalanır; değişmeyen dosyalar diskte yeniden yer tutmaz. "
                 "Etkin sürüm ve geri dönüş için bir önceki sürüm saklanır. Personel verileri (rapor, ayar, önbellek) "
                 "kurulumdan etkilenmez.")
        _note(f, "Devam etmeden önce açık GÖKVATAN pencerelerinin kapatılması önerilir.")
        self.admin = ttk.Frame(f)
        self.admin.pack(anchor="w", fill="x", pady=(4, 0))

    def on_show(self):
        for w in self.info.winfo_children() + self.admin.winfo_children():
            w.destroy()
        w = self.wiz
        st = detect(Path(default_target("istasyon")))
        sv = detect(Path(default_target("sunucu")))
        rows = [("Kurulacak sürüm", w.version),
                ("İstasyon", st.text() + (f"  ({default_target('istasyon')})" if st.version else "")),
                ("Merkezi sunucu", sv.text() + (f"  ({default_target('sunucu')})" if sv.version else "")),
                ("Python", f"{sys.version.split()[0]}  ({python_for_scripts()})")]
        _kv(self.info, rows, width=18)
        if not w.admin:
            ttk.Label(self.admin, text="Kurulum yönetici yetkisi gerektirir. Sihirbazı yönetici olarak yeniden "
                      "başlatın.", style="Caution.TLabel", wraplength=520, justify="left").pack(anchor="w")
            ttk.Button(self.admin, text="Yönetici olarak yeniden başlat", command=w.relaunch_elevated).pack(
                anchor="w", pady=(6, 0))

    def validate(self):
        return "" if self.wiz.admin else "Kurulum için yönetici yetkisi gerekiyor."


class KindPage(Page):
    title = "Kurulum türü"
    subtitle = "Bu bilgisayarın görevi"
    step = "Kurulum türü"

    def build(self, f):
        self.var = tk.StringVar(value=self.wiz.plan.kind)
        for value, label, desc in (
                ("istasyon", "İstasyon", "Personel bilgisayarı. Tek başına (bağımsız) çalışabilir ya da kurumun "
                 "merkezi sunucusuna bağlanır. Çoğu bilgisayar için doğru seçim budur."),
                ("sunucu", "Merkezi sunucu", "Kurumun ortak veritabanı, oturum ve yetki sunucusu. İstasyonlara "
                 "güncelleme de dağıtır. Genellikle tek bir bilgisayara kurulur; hizmet olarak çalışır.")):
            ttk.Radiobutton(f, text=label, value=value, variable=self.var,
                            command=self._changed).pack(anchor="w", pady=(10, 0))
            ttk.Label(f, text=desc, style="Muted.TLabel", wraplength=500, justify="left").pack(anchor="w", padx=(26, 0))

    def _changed(self):
        p = self.wiz.plan
        if p.kind != self.var.get():
            p.kind = self.var.get()
            p.target = default_target(p.kind)
            self.wiz.refresh_steps()


class FolderPage(Page):
    title = "Kurulum klasörü"
    subtitle = "Program dosyalarının yeri"
    step = "Klasör"

    def build(self, f):
        self.var = tk.StringVar()
        self.var.trace_add("write", lambda *_: self._update())
        _note(f, "Program bu klasöre kurulur. Yalnızca yöneticiler değiştirebilir; personel yalnızca okuyup "
                 "çalıştırabilir.", style="TLabel")
        _path_row(f, self.var, "Klasör", kind="dir")
        self.state = ttk.Frame(f)
        self.state.pack(anchor="w", fill="x", pady=(12, 0))

    def on_show(self):
        p = self.wiz.plan
        if not p.target:
            p.target = default_target(p.kind)
        self.var.set(p.target)

    def _update(self):
        for w in self.state.winfo_children():
            w.destroy()
        raw = self.var.get().strip()
        if not raw:
            return
        target = Path(raw)
        ex = detect(target)
        size = self.wiz.program_size
        if ex.version:
            op = f"{ex.version} -> {self.wiz.version} güncelleme"
            if ex.layout == "tek_klasor":
                op += " (eski tek klasörlü yerleşim sürümlü yerleşime taşınır)"
            need = f"en çok {motor.human(size)} (yalnızca değişen dosyalar)"
        else:
            op = f"yeni kurulum ({self.wiz.version})"
            need = f"yaklaşık {motor.human(size + ENV_ESTIMATE[self.wiz.plan.kind])} (program ve Python ortamı)"
        free = free_space(target)
        _kv(self.state, [("Bu klasörde", ex.text()), ("İşlem", op), ("Gerekli alan", need),
                         ("Boş alan", motor.human(free) if free is not None else "bilinmiyor")], width=16)

    def validate(self):
        raw = self.var.get().strip()
        if not raw:
            return "Kurulum klasörü seçilmeli."
        target = Path(raw)
        if not target.is_absolute():
            return "Klasör tam yol olarak yazılmalı."
        try:
            target.resolve().relative_to(SRC.resolve())
            return "Kurulum klasörü, kurulum dosyalarının bulunduğu klasörün içinde olamaz."
        except ValueError:
            pass
        if target.exists() and not target.is_dir():
            return "Bu yolda bir dosya var; klasör seçilmeli."
        if target.is_dir() and any(target.iterdir()) and not detect(target).version and not (target / "venv").is_dir():
            return "Klasör boş değil ve GÖKVATAN kurulumu içermiyor; boş veya yeni bir klasör seçilmeli."
        free = free_space(target)
        if free is not None and free < self.wiz.program_size + motor.SPACE_MARGIN:
            return "Diskte yeterli boş alan yok."
        self.wiz.plan.target = str(target)
        return ""


class ConnectionPage(Page):
    title = "Bağlantı"
    subtitle = "İstasyonun çalışma biçimi"
    step = "Bağlantı"

    def build(self, f):
        p = self.wiz.plan
        self.mode = tk.StringVar(value=p.connection)
        self.url, self.key, self.ca = tk.StringVar(value=p.url), tk.StringVar(value=p.key), tk.StringVar(value=p.ca)
        ttk.Radiobutton(f, text="Bağımsız", value="bagimsiz", variable=self.mode,
                        command=self._mode).pack(anchor="w", pady=(4, 0))
        ttk.Label(f, text="Veriler yalnızca bu bilgisayarda tutulur (tek bilgisayarlı kullanım, eğitim, deneme).",
                  style="Muted.TLabel").pack(anchor="w", padx=(26, 0))
        ttk.Radiobutton(f, text="Merkezi sunucuya bağlı", value="sunucu", variable=self.mode,
                        command=self._mode).pack(anchor="w", pady=(10, 0))
        ttk.Label(f, text="Kimlik doğrulama, yetki ve kayıtlar kurumun sunucusundadır. Adres ve istasyon anahtarı "
                  "sistem yöneticisinden alınır.", style="Muted.TLabel", wraplength=500,
                  justify="left").pack(anchor="w", padx=(26, 0))
        self.form = ttk.Frame(f, padding=(26, 8, 0, 0))
        self.form.pack(anchor="w", fill="x")
        row = ttk.Frame(self.form)
        ttk.Label(row, text="Sunucu adresi", width=LABEL_W).pack(side="left")
        self.e_url = ttk.Entry(row, textvariable=self.url, width=28)
        self.e_url.pack(side="left", fill="x", expand=True)
        row.pack(anchor="w", fill="x", pady=3)
        row = ttk.Frame(self.form)
        ttk.Label(row, text="İstasyon anahtarı", width=LABEL_W).pack(side="left")
        self.e_key = ttk.Entry(row, textvariable=self.key, width=28, show="•")
        self.e_key.pack(side="left", fill="x", expand=True)
        self.show = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Göster", variable=self.show,
                        command=lambda: self.e_key.configure(show="" if self.show.get() else "•")).pack(
            side="left", padx=(6, 0))
        row.pack(anchor="w", fill="x", pady=3)
        _path_row(self.form, self.ca, "Kök sertifika (seçmeli)",
                  types=[("Sertifika", "*.crt *.pem *.cer"), ("Tüm dosyalar", "*")])
        row = ttk.Frame(self.form)
        self.btn_test = ttk.Button(row, text="Bağlantıyı sına", command=self._test)
        self.btn_test.pack(side="left")
        self.result = ttk.Label(row, text="", foreground=theme.MUTED, wraplength=380, justify="left")
        self.result.pack(side="left", padx=(10, 0))
        row.pack(anchor="w", fill="x", pady=(8, 0))
        self._mode()

    def applies(self):
        return self.wiz.plan.kind == "istasyon"

    def _mode(self):
        on = self.mode.get() == "sunucu"
        for child in self.form.winfo_children():
            for w in [child] + list(child.winfo_children()):
                try:
                    w.configure(state="normal" if on else "disabled")
                except tk.TclError:
                    pass

    def _check(self) -> str:
        url, key, ca = self.url.get().strip(), self.key.get().strip(), self.ca.get().strip()
        if not re.match(r"^https?://[^\s/]+", url):
            return "Sunucu adresi http:// veya https:// ile başlamalı (ör. https://gv-sunucu.ornek-havalimani.local:8790)."
        if len(key) < 20:
            return "İstasyon anahtarı eksik veya kısa (sunucuda --add-station ile üretilir)."
        if ca and not Path(ca).is_file():
            return "Kök sertifika dosyası bulunamadı."
        return ""

    def _test(self):
        err = self._check()
        if err:
            self.result.configure(text=err, foreground=theme.CAUTION)
            return
        self.result.configure(text="Sınanıyor...", foreground=theme.MUTED)
        self.btn_test.configure(state="disabled")
        url, key, ca = self.url.get().strip(), self.key.get().strip(), self.ca.get().strip()
        out: "queue.Queue[tuple[bool, str]]" = queue.Queue()

        def work():
            from .kaynak import ServerSource
            try:
                m = ServerSource(url, key, ca, timeout=8).manifest()
                out.put((True, f"Bağlantı kuruldu. Sunucudaki sürüm {m.version} ({len(m.files)} dosya)."))
            except motor.UpdateError as ex:
                out.put((False, str(ex)))
        threading.Thread(target=work, daemon=True).start()
        self.wiz.poll(out, self._tested)

    def _tested(self, item):
        ok, text = item
        self.btn_test.configure(state="normal")
        self.result.configure(text=text, foreground=theme.OK if ok else theme.CAUTION)

    def validate(self):
        p = self.wiz.plan
        p.connection = self.mode.get()
        if p.connection == "sunucu":
            err = self._check()
            if err:
                return err
            p.url, p.key, p.ca = self.url.get().strip().rstrip("/"), self.key.get().strip(), self.ca.get().strip()
        return ""


class ServerPage(Page):
    title = "Sunucu ayarları"
    subtitle = "Veritabanı, şifreli bağlantı ve hizmet"
    step = "Sunucu ayarları"

    def build(self, f):
        p = self.wiz.plan
        self.db = tk.StringVar(value=p.database)
        self.db_url = tk.StringVar(value=p.db_url)
        self.cert, self.cert_key = tk.StringVar(value=p.cert), tk.StringVar(value=p.cert_key)
        self.nssm = tk.StringVar(value=p.nssm)
        self.start = tk.BooleanVar(value=p.start_service)
        theme.section(f, "VERİTABANI").pack(fill="x", pady=(0, 4))
        ttk.Radiobutton(f, text="Yerleşik (SQLite) — tek sunucu, küçük kurulum", value="sqlite",
                        variable=self.db).pack(anchor="w")
        row = ttk.Frame(f)
        ttk.Radiobutton(row, text="PostgreSQL", value="postgresql", variable=self.db).pack(side="left")
        ttk.Entry(row, textvariable=self.db_url, width=52).pack(side="left", padx=(12, 0), fill="x", expand=True)
        row.pack(anchor="w", fill="x", pady=(2, 0))
        theme.section(f, "ŞİFRELİ BAĞLANTI (TLS)").pack(fill="x", pady=(12, 4))
        _path_row(f, self.cert, "Sertifika (.crt)", types=[("Sertifika", "*.crt *.pem"), ("Tüm dosyalar", "*")])
        _path_row(f, self.cert_key, "Özel anahtar (.key)", types=[("Anahtar", "*.key *.pem"), ("Tüm dosyalar", "*")])
        _note(f, "Boş bırakılırsa sunucu şifrelenmemiş (http) çalışır; yalnızca kapalı test ağı için uygundur.",
              pady=(2, 0))
        theme.section(f, "HİZMET").pack(fill="x", pady=(10, 4))
        if WINDOWS:
            _path_row(f, self.nssm, "NSSM (nssm.exe)", types=[("NSSM", "nssm.exe"), ("Program", "*.exe")])
        ttk.Checkbutton(f, text="Kurulumdan sonra hizmeti başlat", variable=self.start).pack(anchor="w", pady=(4, 0))

    def applies(self):
        return self.wiz.plan.kind == "sunucu"

    def on_show(self):
        if WINDOWS and not self.nssm.get():
            found = Path(self.wiz.plan.target) / "nssm.exe"
            self.nssm.set(str(found) if found.is_file() else (shutil.which("nssm") or ""))

    def validate(self):
        p = self.wiz.plan
        p.database, p.db_url = self.db.get(), self.db_url.get().strip()
        if p.database == "postgresql" and not p.db_url.startswith(("postgresql://", "postgresql+psycopg://")):
            return "PostgreSQL adresi postgresql://kullanici:parola@sunucu:5432/veritabani biçiminde olmalı."
        p.cert, p.cert_key = self.cert.get().strip(), self.cert_key.get().strip()
        if bool(p.cert) != bool(p.cert_key):
            return "Sertifika ve özel anahtar birlikte verilmeli."
        for path in (p.cert, p.cert_key):
            if path and not Path(path).is_file():
                return f"Dosya bulunamadı: {path}"
        p.nssm = self.nssm.get().strip()
        if WINDOWS and not Path(p.nssm or "-").is_file():
            return "Windows hizmeti için nssm.exe gerekli (nssm.cc adresinden indirilir)."
        p.start_service = self.start.get()
        return ""


class OptionsPage(Page):
    title = "Seçenekler"
    subtitle = "Kısayollar ve güncelleme"
    step = "Seçenekler"

    def build(self, f):
        p = self.wiz.plan
        self.desktop = tk.BooleanVar(value=p.desktop)
        self.auto = tk.BooleanVar(value=p.auto_update)
        theme.section(f, "KISAYOLLAR").pack(fill="x", pady=(0, 4))
        if WINDOWS:
            _note(f, "Başlat menüsüne GÖKVATAN kısayolu eklenir.", style="TLabel", pady=(0, 2))
            ttk.Checkbutton(f, text="Ortak masaüstüne de kısayol koy", variable=self.desktop).pack(anchor="w")
        else:
            _note(f, "Uygulama menüsüne GÖKVATAN eklenir; komut satırından 'gokvatan' ile de açılır.", style="TLabel")
        theme.section(f, "GÜNCELLEME").pack(fill="x", pady=(14, 4))
        self.chk_auto = ttk.Checkbutton(f, text="Merkezi sunucudan otomatik güncelle", variable=self.auto)
        self.chk_auto.pack(anchor="w")
        self.auto_note = _note(f, "", pady=(2, 8))
        _note(f, "Disk kullanımı: Her güncellemede yalnızca değişen dosyalar indirilir ve kopyalanır; değişmeyen "
                 "dosyalar önceki sürümle paylaşılır (sabit bağlantı). Etkin sürüm ve geri dönüş için bir önceki "
                 "sürüm saklanır, daha eskileri kendiliğinden silinir. Bağımlılıklar yalnızca listeleri "
                 "değiştiğinde kurulur.")

    def applies(self):
        return self.wiz.plan.kind == "istasyon"

    def on_show(self):
        server = self.wiz.plan.connection == "sunucu"
        self.chk_auto.configure(state="normal" if server else "disabled")
        if server:
            when = "zamanlanmış görevle" if WINDOWS else "systemd zamanlayıcısıyla"
            self.auto_note.configure(text=f"Sunucudaki yeni sürüm {when} açılıştan 3 dakika sonra ve her gün 03:30'da "
                                          "denetlenir. Açık program etkilenmez; yeni sürüm program yeniden "
                                          "açıldığında başlar.")
        else:
            self.auto.set(False)
            self.auto_note.configure(text="Yalnızca merkezi sunucuya bağlı istasyonda kullanılabilir. Bağımsız "
                                          "istasyon, yeni sürümün kurulum dosyalarıyla güncellenir.")

    def validate(self):
        self.wiz.plan.desktop, self.wiz.plan.auto_update = self.desktop.get(), self.auto.get()
        return ""


class SummaryPage(Page):
    title = "Özet"
    subtitle = "Kurulum bu seçimlerle yapılacak"
    step = "Özet"

    def build(self, f):
        self.box = ttk.Frame(f)
        self.box.pack(anchor="w", fill="x")
        _note(f, "Kur'a basıldığında kurulum başlar. Kurulum yarıda kalırsa etkin sürüm değişmez; yeni sürüm "
                 "ancak tümüyle hazırlanıp doğrulandıktan sonra etkinleşir.", pady=(14, 0))

    def on_show(self):
        for w in self.box.winfo_children():
            w.destroy()
        p, w = self.wiz.plan, self.wiz
        ex = detect(Path(p.target))
        op = f"{ex.version} -> {w.version} güncelleme" if ex.version else f"Yeni kurulum ({w.version})"
        rows = [("Kurulum türü", "İstasyon" if p.kind == "istasyon" else "Merkezi sunucu"),
                ("Klasör", p.target), ("İşlem", op)]
        if p.kind == "istasyon":
            if p.connection == "sunucu":
                rows += [("Bağlantı", f"Merkezi sunucu: {p.url}"),
                         ("İstasyon anahtarı", "•" * 8 + p.key[-4:]),
                         ("Kök sertifika", p.ca or "sistem sertifikaları")]
            else:
                rows.append(("Bağlantı", "Bağımsız"))
            if WINDOWS:
                rows.append(("Kısayol", "Başlat menüsü" + (" ve ortak masaüstü" if p.desktop else "")))
            rows.append(("Otomatik güncelleme", "Açık (merkezi sunucudan)" if p.auto_update else "Kapalı"))
        else:
            rows += [("Veritabanı", "PostgreSQL" if p.database == "postgresql" else "Yerleşik (SQLite)"),
                     ("TLS", p.cert or "yok (http)"),
                     ("Hizmet", "kurulumdan sonra başlatılır" if p.start_service else "elle başlatılacak")]
        _kv(self.box, rows, width=20)

    def next_label(self):
        return "Kur"


class InstallPage(Page):
    title = "Kuruluyor"
    subtitle = "Lütfen bekleyin"
    step = "Kurulum"

    def build(self, f):
        self.stage = ttk.Label(f, text="", style="TLabel")
        self.stage.pack(anchor="w")
        self.bar = ttk.Progressbar(f, mode="determinate", maximum=1000, length=560)
        self.bar.pack(anchor="w", fill="x", pady=(8, 4))
        self.last = ttk.Label(f, text="", style="Muted.TLabel", wraplength=560)
        self.last.pack(anchor="w")
        bar = ttk.Frame(f)
        bar.pack(anchor="w", fill="x", pady=(10, 4))
        self.btn_log = ttk.Button(bar, text="Ayrıntıları göster", command=self.toggle_log)
        self.btn_log.pack(side="left")
        self.btn_save = ttk.Button(bar, text="Günlüğü kaydet...", command=self.save_log)
        self.log_frame = ttk.Frame(f)
        self.log = theme.text_box(self.log_frame, height=12, wrap="char")
        self.log.configure(font=theme.FONTS["mono_s"])
        sb = ttk.Scrollbar(self.log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set, state="disabled")
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lines: list[str] = []
        self.step_n, self.step_total, self.sub = 0, 0, 0.0

    def toggle_log(self, show: Optional[bool] = None):
        visible = bool(self.log_frame.winfo_ismapped())
        show = (not visible) if show is None else show
        if show and not visible:
            self.log_frame.pack(anchor="w", fill="both", expand=True)
        elif not show and visible:
            self.log_frame.pack_forget()
        self.btn_log.configure(text="Ayrıntıları gizle" if show else "Ayrıntıları göster")

    def save_log(self):
        p = filedialog.asksaveasfilename(parent=self.frame, defaultextension=".txt",
                                         initialfile="gokvatan_kurulum_gunlugu.txt",
                                         filetypes=[("Metin", "*.txt")])
        if p:
            Path(p).write_text("\n".join(self.lines) + "\n", encoding="utf-8")

    def reset(self):
        self.lines.clear()
        self.step_n, self.step_total, self.sub = 0, 0, 0.0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.bar.configure(value=0, mode="determinate")
        self.stage.configure(text="Hazırlanıyor")
        self.last.configure(text="")
        self.btn_save.pack_forget()

    def add_line(self, line: str):
        self.lines.append(line)
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        m = STEP_RE.match(line.strip())
        if m:
            self.step_n, self.step_total, self.sub = int(m.group(1)), int(m.group(2)), 0.0
            self.stage.configure(text=f"Adım {self.step_n} / {self.step_total}: {m.group(3)}")
        else:
            fm = FILES_RE.search(line)
            if fm and int(fm.group(2)):
                self.sub = int(fm.group(1)) / int(fm.group(2))
            if line.strip():
                self.last.configure(text=line.strip()[:140])
        if self.step_total:
            self.bar.configure(value=1000 * (self.step_n - 1 + 0.9 * self.sub) / self.step_total)
        elif self.bar.cget("mode") == "determinate":       # betik adım satırı yazmıyor: belirsiz ilerleme
            self.bar.configure(mode="indeterminate")
            self.bar.start(15)

    def finish(self, ok: bool):
        self.bar.stop()
        self.bar.configure(mode="determinate", value=1000 if ok else self.bar.cget("value"))
        self.btn_save.pack(side="left", padx=(6, 0))


class DonePage(Page):
    title = "Kurulum tamamlandı"
    subtitle = ""
    step = "Tamamlandı"

    def build(self, f):
        self.box = ttk.Frame(f)
        self.box.pack(anchor="w", fill="both", expand=True)
        self.launch = tk.BooleanVar(value=True)
        self.ok = False
        self.result = ""
        self.error = ""
        self.tail: list[str] = []

    def on_show(self):
        for w in self.box.winfo_children():
            w.destroy()
        p, wiz = self.wiz.plan, self.wiz
        if not self.ok:
            self.wiz.set_title("Kurulum tamamlanamadı", "Etkin sürüm değiştirilmedi")
            ttk.Label(self.box, text=self.error or "Kurulum betiği hata ile sonlandı.", foreground=theme.WARNING,
                      wraplength=540, justify="left").pack(anchor="w")
            _note(self.box, "Günlüğün son satırları:", pady=(12, 4))
            t = theme.text_box(self.box, height=8, wrap="char")
            t.configure(font=theme.FONTS["mono_s"])
            t.insert("1.0", "\n".join(self.tail))
            t.configure(state="disabled")
            t.pack(anchor="w", fill="x")
            _note(self.box, "Geri dönüp ayarları düzeltebilir ve yeniden deneyebilirsiniz.", pady=(10, 6))
            ttk.Button(self.box, text="Tüm günlüğü göster", command=self.wiz.show_log).pack(anchor="w")
            return
        self.wiz.set_title("Kurulum tamamlandı", f"GÖKVATAN {wiz.version}")
        if self.result:
            ttk.Label(self.box, text=self.result, wraplength=540, justify="left").pack(anchor="w", pady=(0, 10))
        if p.kind == "istasyon":
            where = ("Başlat menüsünde" + (" ve masaüstünde" if p.desktop else "") + " GÖKVATAN kısayolu"
                     if WINDOWS else "Uygulama menüsünde GÖKVATAN; komut satırında: gokvatan")
            rows = [("Açılış", where), ("Klasör", p.target)]
            if p.connection == "sunucu":
                rows.append(("Güncelleme", "merkezi sunucudan otomatik" if p.auto_update else
                             "elle (kurulum dosyalarıyla)"))
            _kv(self.box, rows, width=14)
            _note(self.box, "Siber güvenlik sorumlusu ilk girişte: Güvenlik operasyon merkezi > Program bütünlüğü > "
                            "Taban çizgisini güncelle.", pady=(12, 8))
            ttk.Checkbutton(self.box, text="GÖKVATAN'ı şimdi başlat", variable=self.launch).pack(anchor="w")
        else:
            cmd = (str(Path(p.target) / "gokvatan-sunucu.cmd") if WINDOWS else "sudo gokvatan-sunucu")
            _kv(self.box, [("Klasör", p.target),
                           ("Hizmet", "çalışıyor" if p.start_service else "kurulu (başlatılmadı)")], width=14)
            _note(self.box, "Sıradaki adımlar (yönetici komut isteminde):", style="TLabel", pady=(12, 4))
            t = theme.text_box(self.box, height=4, wrap="none")
            t.insert("1.0", f'{cmd} --add-station OPS-01\n{cmd} --create-admin 1001 --name "Ad Soyad"\n'
                            f"{cmd} --status\n")
            t.configure(state="disabled", font=theme.FONTS["mono"])
            t.pack(anchor="w", fill="x")
            _note(self.box, "Her istasyon için üretilen anahtar, istasyon kurulumunda Bağlantı adımına girilir.",
                  pady=(6, 0))
            self.launch.set(False)

    def next_label(self):
        return "Son" if self.ok else "Kapat"


PAGES = (WelcomePage, KindPage, FolderPage, ConnectionPage, ServerPage, OptionsPage, SummaryPage, InstallPage,
         DonePage)


# ------------------------------------------------------------------ pencere
class Wizard:
    def __init__(self, root: tk.Tk, runner: Callable[[list[str]], ScriptRun] = ScriptRun,
                 admin: Optional[bool] = None):
        self.root = root
        self.runner = runner
        self.admin = is_admin() if admin is None else admin
        self.version = motor.version_of(SRC) or "?"
        try:
            self.program_size = motor.build_manifest(SRC).total
        except motor.UpdateError:
            self.program_size = 3 * 1024 * 1024
        self.plan = Plan(target=default_target("istasyon"))
        self.run: Optional[ScriptRun] = None
        self.installing = False

        theme.setup(root)
        root.title(f"GÖKVATAN Kurulum {self.version}")
        root.configure(background=theme.BG)
        root.geometry(f"{W}x{H}")
        root.minsize(W, H)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.cancel)
        root.bind("<Escape>", lambda e: self.cancel())
        root.bind("<Return>", lambda e: self.next() if str(self.btn_next.cget("state")) != "disabled" else None)

        side = tk.Frame(root, background=theme.PANEL, width=220)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._logo = None
        try:
            varlik = SRC / "gokvatan" / "assets"             # Pillow henüz kurulu olmayabilir: hazır boyutlar
            self._logo = tk.PhotoImage(master=root, file=str(varlik / "gokvatan_koyu_176.png"))
            tk.Label(side, image=self._logo, background=theme.PANEL).pack(anchor="w", padx=20, pady=(26, 8))
            self._icons = [tk.PhotoImage(master=root, file=str(varlik / ad))
                           for ad in ("gokvatan_simge.png", "gokvatan_simge_32.png")]
            root.iconphoto(True, *self._icons)
        except tk.TclError:
            tk.Label(side, text="GÖKVATAN", background=theme.PANEL, foreground=theme.TEXT,
                     font=theme.FONTS["title"]).pack(anchor="w", padx=24, pady=(26, 0))
        tk.Label(side, text=f"Kurulum  ·  sürüm {self.version}", background=theme.PANEL, foreground=theme.MUTED,
                 font=theme.FONTS["small"]).pack(anchor="w", padx=24, pady=(0, 22))
        self.steps_box = tk.Frame(side, background=theme.PANEL)
        self.steps_box.pack(anchor="w", fill="x")
        tk.Label(side, text="Quinta Software Inc.", background=theme.PANEL, foreground=theme.DIM,
                 font=theme.FONTS["small"]).pack(side="bottom", anchor="w", padx=24, pady=14)

        main = ttk.Frame(root)
        main.pack(side="left", fill="both", expand=True)
        foot = tk.Frame(main, background=theme.PANEL)
        foot.pack(side="bottom", fill="x")
        tk.Frame(foot, background=theme.BORDER, height=1).pack(side="top", fill="x")
        btns = tk.Frame(foot, background=theme.PANEL)
        btns.pack(side="right", padx=20, pady=11)
        self.btn_back = ttk.Button(btns, text="< Geri", command=self.back, width=10)
        self.btn_next = ttk.Button(btns, text="İleri >", command=self.next, style="Primary.TButton", width=10)
        self.btn_cancel = ttk.Button(btns, text="İptal", command=self.cancel, width=10)
        self.btn_back.pack(side="left")
        self.btn_next.pack(side="left", padx=(6, 0))
        self.btn_cancel.pack(side="left", padx=(18, 0))
        self.error = ttk.Label(main, text="", foreground=theme.CAUTION, wraplength=540, justify="left",
                               padding=(28, 0, 28, 8))
        self.error.pack(side="bottom", fill="x")
        head = ttk.Frame(main, padding=(28, 24, 28, 6))
        head.pack(fill="x")
        self.h_title = ttk.Label(head, text="", style="Title.TLabel", font=theme.FONTS["big"])
        self.h_title.pack(anchor="w")
        self.h_sub = ttk.Label(head, text="", style="Muted.TLabel")
        self.h_sub.pack(anchor="w", pady=(2, 0))
        ttk.Separator(main).pack(fill="x", padx=28, pady=(8, 0))
        self.body = ttk.Frame(main, padding=(28, 14, 28, 6))
        self.body.pack(fill="both", expand=True)

        self.pages = [cls(self) for cls in PAGES]
        self.index = 0
        self.refresh_steps()
        self.show(0)

    # --------------------------------------------------- gezinme
    def active(self) -> list[Page]:
        return [p for p in self.pages if p.applies()]

    @property
    def page(self) -> Page:
        return self.pages[self.index]

    def page_of(self, cls) -> Page:
        return next(p for p in self.pages if isinstance(p, cls))

    def refresh_steps(self) -> None:
        for w in self.steps_box.winfo_children():
            w.destroy()
        act = self.active()
        cur = act.index(self.page) if self.page in act else 0
        for i, p in enumerate(act):
            row = tk.Frame(self.steps_box, background=theme.PANEL)
            row.pack(anchor="w", fill="x", pady=1)
            mark = tk.Frame(row, background=theme.PRIMARY_HI if i == cur else theme.PANEL, width=3, height=22)
            mark.pack(side="left", fill="y")
            color = "#ffffff" if i == cur else (theme.TEXT if i < cur else theme.DIM)
            font = theme.FONTS["ui_b"] if i == cur else theme.FONTS["ui"]
            tk.Label(row, text=p.step, background=theme.PANEL, foreground=color, font=font, anchor="w").pack(
                side="left", padx=(19, 0), pady=3)

    def set_title(self, title: str, subtitle: str = "") -> None:
        self.h_title.configure(text=title)
        self.h_sub.configure(text=subtitle)

    def show(self, index: int) -> None:
        self.page.frame.pack_forget()
        self.index = index
        page = self.page
        self.set_title(page.title, page.subtitle)
        self.error.configure(text="")
        page.frame.pack(fill="both", expand=True)
        page.on_show()
        self.refresh_steps()
        self._buttons()

    def _buttons(self) -> None:
        page = self.page
        act = self.active()
        first = act and page is act[0]
        install = isinstance(page, InstallPage)
        done = isinstance(page, DonePage)
        self.btn_back.configure(state="disabled" if first or install or (done and page.ok) else "normal")
        self.btn_next.configure(text=page.next_label(), state="disabled" if install else "normal")
        if done or install:
            self.btn_cancel.pack_forget()
        elif not self.btn_cancel.winfo_ismapped():
            self.btn_cancel.pack(side="left", padx=(18, 0))
        self.btn_cancel.configure(state="normal")

    def _step(self, delta: int) -> int:
        act = self.active()
        i = act.index(self.page) + delta
        return self.pages.index(act[max(0, min(i, len(act) - 1))])

    def next(self) -> None:
        page = self.page
        if isinstance(page, DonePage):
            self.finish()
            return
        err = page.validate()
        if err:
            self.error.configure(text=err)
            return
        if isinstance(page, SummaryPage):
            self.show(self._step(1))
            self.start_install()
            return
        self.show(self._step(1))

    def back(self) -> None:
        if isinstance(self.page, DonePage):                 # başarısız kurulumdan sonra: ayarlara (Özet) dön
            self.show(self.pages.index(self.page_of(SummaryPage)))
            return
        self.show(self._step(-1))

    def cancel(self) -> None:
        if self.installing:
            self.error.configure(text="Kurulum sürerken pencere kapatılamaz; adımlar tamamlanınca kapanabilir.")
            return
        if isinstance(self.page, DonePage):
            self.finish()
            return
        if messagebox.askyesno("Kurulumdan çık", "Kurulum tamamlanmadı. Sihirbazdan çıkılsın mı?",
                               parent=self.root, icon="question"):
            self.root.destroy()

    # --------------------------------------------------- kurulum
    def start_install(self) -> None:
        page: InstallPage = self.page_of(InstallPage)  # type: ignore[assignment]
        page.reset()
        cmd = build_command(self.plan)
        page.add_line("Komut: " + masked(cmd))
        self.installing = True
        self._buttons()
        self.run = self.runner(cmd).start()
        self._pump()

    def _pump(self) -> None:
        page: InstallPage = self.page_of(InstallPage)  # type: ignore[assignment]
        assert self.run is not None
        try:
            while True:
                kind, value = self.run.events.get_nowait()
                if kind == "line":
                    page.add_line(str(value))
                else:
                    self._installed(int(value))  # type: ignore[arg-type]
                    return
        except queue.Empty:
            pass
        self.root.after(80, self._pump)

    def _installed(self, code: int) -> None:
        inst: InstallPage = self.page_of(InstallPage)  # type: ignore[assignment]
        done: DonePage = self.page_of(DonePage)  # type: ignore[assignment]
        self.installing = False
        lines = inst.lines
        errors: list[str] = []
        for ln in lines:
            if ln.strip().startswith("HATA:"):
                e = re.sub(r"\s*\(ayrıntı yukarıda\)\.?", ".", ln.strip()[len("HATA:"):].strip())
                if e not in errors:
                    errors.append(e)
        results = [ln.strip()[len("SONUÇ:"):].strip() for ln in lines if ln.strip().startswith("SONUÇ:")]
        done.ok = code == 0
        done.result = results[-1] if results else ""
        done.error = "\n".join(errors[-3:]) if errors else (
            f"Kurulum betiği {code} çıkış koduyla sonlandı." if code else "")
        done.tail = [ln for ln in lines if ln.strip()][-8:]
        inst.finish(done.ok)
        self.show(self.pages.index(done))

    def show_log(self) -> None:
        inst: InstallPage = self.page_of(InstallPage)  # type: ignore[assignment]
        win = tk.Toplevel(self.root)
        win.title("Kurulum günlüğü")
        win.configure(background=theme.BG)
        t = theme.text_box(win, height=28, wrap="none")
        t.configure(font=theme.FONTS["mono_s"], width=110)
        t.insert("1.0", "\n".join(inst.lines))
        t.configure(state="disabled")
        t.pack(fill="both", expand=True, padx=10, pady=10)
        ttk.Button(win, text="Günlüğü kaydet...", command=inst.save_log).pack(anchor="e", padx=10, pady=(0, 10))

    def finish(self) -> None:
        done: DonePage = self.page_of(DonePage)  # type: ignore[assignment]
        if done.ok and done.launch.get() and self.plan.kind == "istasyon":
            launch_installed(self.plan)
        self.root.destroy()

    def poll(self, q: "queue.Queue", callback: Callable, every: int = 100) -> None:
        """Arka plan işinin sonucunu Tk döngüsünde teslim eder."""
        try:
            item = q.get_nowait()
        except queue.Empty:
            self.root.after(every, lambda: self.poll(q, callback, every))
            return
        callback(item)

    def relaunch_elevated(self) -> None:
        script = SRC / "kurulum.pyw"
        try:
            if WINDOWS:
                import ctypes
                rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, f'-E -s "{script}"',
                                                         str(SRC), 1)
                if rc <= 32:
                    raise OSError(f"ShellExecute {rc}")
            elif shutil.which("pkexec"):
                env = [f"{k}={os.environ[k]}" for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY") if k in os.environ]
                subprocess.Popen(["pkexec", "env", *env, sys.executable, "-E", "-s", str(script)])
            else:
                raise OSError("pkexec yok")
        except OSError:
            messagebox.showinfo("Yönetici yetkisi", "Sihirbaz yönetici olarak başlatılamadı. Elle başlatın:\n\n"
                                + (f'Yönetici komut isteminde: "{sys.executable}" "{script}"' if WINDOWS else
                                   f"sudo {sys.executable} {script}"), parent=self.root)
            return
        self.root.destroy()


def launch_installed(plan: Plan) -> None:
    """Kurulan programı yönetici olmayan kullanıcı hesabıyla açar (sihirbaz yönetici olarak çalışır)."""
    try:
        if WINDOWS:
            link = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / \
                "Microsoft/Windows/Start Menu/Programs/GOKVATAN.lnk"
            subprocess.Popen(["explorer.exe", str(link)])         # Gezgin'in (yükseltilmemiş) hesabıyla açılır
            return
        uid = os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID")
        if os.geteuid() == 0 and uid and shutil.which("runuser"):
            import pwd
            user = pwd.getpwuid(int(uid)).pw_name
            env = [f"{k}={os.environ[k]}" for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY") if k in os.environ]
            subprocess.Popen(["runuser", "-u", user, "--", "env", *env, "/usr/local/bin/gokvatan"],
                             start_new_session=True)
        elif os.geteuid() != 0:
            subprocess.Popen(["/usr/local/bin/gokvatan"], start_new_session=True)
    except (OSError, KeyError, ValueError):
        pass


def main() -> None:
    root = tk.Tk()
    Wizard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
