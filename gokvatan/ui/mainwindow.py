"""Ana pencere: rol tabanlı çalışma alanı.

Girişten sonra personel, sicil numarasına tanımlı rolün izin verdiği
modülleri sol gezinme çubuğunda görür. Sistem Yöneticisi "Genel bakış"
sayfasına, operasyon rolleri doğrudan kendi ana modüllerine düşer.
Operasyon motoru (simülasyon, TCAS, yakıt, hava sahası) hangi modül açık
olursa olsun arka planda çalışır.
"""
from __future__ import annotations

import threading
import time
import tkinter as tk
import tkinter.messagebox as mb
from dataclasses import dataclass
from datetime import datetime, timezone
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai import notify
from cockpit_ai import paths as cpaths
from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor, AuthorizationError, require
from cockpit_ai.policy import SecurityPolicy, this_station
from cockpit_ai.sessions import SessionRegistry
from cockpit_ai.ui import AssistantPanel, CockpitAIWindow, CockpitLogin, LockOverlay, PinChangeDialog

from .. import __version__, notam, schedule, traffic
from .. import printing as gprint
from ..kurulum.motor import staged_version
from ..config import CATEGORIES, IS_WINDOWS, PHASE_TEXT, STATUS_TEXT, ZONES, dirs, type_code
from ..models import Flight, describe_record
from ..ops import EMERG_TAG, OpsEngine
from ..reporting import FlightReport, open_file
from ..sound import AlertTone
from . import dialogs, safety, station, trafficsrc
from . import intro as uintro
from . import printing as uprint
from . import theme as T
from .scope import Scope

TICK_MS = 500
HEARTBEAT_S = 15
POLICY_RELOAD_S = 30
NOTIFY_CHECK_S = 30         # onaylanmayan bildirim yükseltme denetimi
BADGE_S = 10                # bildirim sayacı yenileme
SMS_CHECK_S = 900           # süresi geçen emniyet faaliyeti denetimi
UPDATE_CHECK_S = 60         # arka planda etkinleştirilen yeni sürüm denetimi
NOTAM_SYNC_S = 60           # NOTAM gelen klasörü + harita / divert yansıması
PRINTER_SCAN_S = 600        # yazıcı listesinin yenilenmesi
ALERT_NOTIFY = {"RA": "traffic", "LOSS": "traffic", "MAYDAY_FUEL": "fuel", "MINIMUM_FUEL": "fuel", "AIRSPACE": "airspace",
                "EMERG": "emergency", "SCHED": "schedule"}


@dataclass(frozen=True)
class Module:
    key: str
    group: str
    title: str
    desc: str
    perms: tuple            # herhangi biri yeterli; boş = herkes


MODULES = [
    Module("overview", "", "Genel bakış", "Rolünüze göre özet göstergeler, modüller ve son olaylar.", ()),
    Module("console", "OPERASYON", "Operasyon konsolu",
           "Radar görüntüsü, trafik listesi, aktif uyarılar ve uçuş işlemleri.", ("radar.view",)),
    Module("schedule", "OPERASYON", "Uçuş tarifesi",
           "Geliş ve gidiş uçuşları: saat, kapı, park yeri, rötar ve iptaller; tarife kaynağından kendiliğinden "
           "güncellenir.", ("schedule.view",)),
    Module("notam", "OPERASYON", "NOTAM",
           "AIS'ten gelen NOTAM'lar: içe aktarma, haritaya ve divert hesabına yansıma, uçuş öncesi bilgi bülteni.",
           ("notam.view",)),
    Module("safety", "OPERASYON", "Emniyet merkezi",
           "Yakıt planı, METAR, divert, TCAS / STCA, kuş riski ve ekip görev süresi.", ("safety.view",)),
    Module("technical", "OPERASYON", "Teknik ve bakım",
           "Motor durum izleme, trend analizi ve arıza ilk değerlendirmesi.", ("maintenance.view",)),
    Module("ground", "OPERASYON", "Yer hizmetleri",
           "Yolcu hakları, rötar ve iptal işlemleri (SHY-YOLCU).", ("ground.ops",)),
    Module("sms", "EMNİYET YÖNETİMİ", "Emniyet yönetim sistemi",
           "Emniyet olay bildirimi, risk değerlendirmesi, düzeltici faaliyetler ve performans göstergeleri.",
           ("sms.report",)),
    Module("records", "KAYIT VE GÖZETİM", "Kayıt merkezi",
           "Personel girişleri, acil durum, görüşme, operasyon ve denetim kayıtları.",
           ("comms.log", "records.logins", "records.emergency", "records.ops", "records.ai", "audit.view")),
    Module("notifications", "KAYIT VE GÖZETİM", "Bildirimler",
           "Size iletilen olay bildirimleri ve onay; e-posta bildirim kuralları ve sunucusu.", ()),
    Module("handover", "KAYIT VE GÖZETİM", "Vardiya devri",
           "Durum özeti, devreden notu ve devam eden işlerle PIN onaylı vardiya devir teslimi.", ("shift.handover",)),
    Module("security", "KAYIT VE GÖZETİM", "Güvenlik operasyon merkezi",
           "Tehdit analizi, oturumlar, köprü güvenlik duvarı, erişim politikası, bütünlük.", ("security.view",)),
    Module("personnel", "YÖNETİM", "Personel ve erişim",
           "Sicil numarası, rol ve PIN yönetimi; rol ve yetki matrisi.", ("admin.users",)),
    Module("assistant", "DESTEK", "Operasyon asistanı",
           "Rolünüze göre yetkilendirilmiş karar destek asistanı.", ("ai.use",)),
]
LANDING = {"atc": "console", "captain": "console", "ops": "console", "technical": "technical",
           "ground": "ground", "cybersecurity": "security", "safety": "sms"}


class NavItem(tk.Frame):
    """Sol gezinme çubuğu öğesi: vurgu çizgisi, başlık, isteğe bağlı sayaç."""

    def __init__(self, parent, title: str, command: Callable):
        super().__init__(parent, bg=T.PANEL, cursor="hand2")
        self.accent = tk.Frame(self, bg=T.PANEL, width=3)
        self.accent.pack(side="left", fill="y")
        self.lbl = tk.Label(self, text=title, bg=T.PANEL, fg=T.TEXT, font=T.FONTS["ui"], anchor="w", padx=14, pady=7)
        self.lbl.pack(side="left", fill="x", expand=True)
        self.badge = tk.Label(self, text="", bg=T.PANEL, fg=T.MUTED, font=T.FONTS["small_b"], padx=10)
        self.badge.pack(side="right")
        self.active = False
        for w in (self, self.lbl, self.badge):
            w.bind("<Button-1>", lambda _e: command())
            w.bind("<Enter>", lambda _e: self._paint(True))
            w.bind("<Leave>", lambda _e: self._paint(False))

    def _paint(self, hover: bool = False) -> None:
        bg = T.SELECT if self.active else (T.RAISED if hover else T.PANEL)
        for w in (self, self.lbl, self.badge):
            w.configure(bg=bg)
        self.accent.configure(bg=T.PRIMARY_HI if self.active else bg)
        self.lbl.configure(fg="#ffffff" if self.active else T.TEXT,
                           font=T.FONTS["ui_b"] if self.active else T.FONTS["ui"])

    def set_active(self, on: bool) -> None:
        self.active = on
        self._paint()

    def set_badge(self, text: str, color: str = T.MUTED) -> None:
        if self.badge.cget("text") != text or self.badge.cget("fg") != color:
            self.badge.configure(text=text, fg=color)


class MainWindow:
    def __init__(self):
        self.root = tk.Tk()
        T.setup(self.root)
        self.root.title(f"GÖKVATAN {__version__}")
        uintro.set_window_icon(self.root)
        self.root.configure(bg=T.BG)
        self.root.geometry("1440x860")
        self.root.minsize(1180, 700)
        try:
            if IS_WINDOWS:
                self.root.state("zoomed")
            else:
                self.root.attributes("-zoomed", True)
        except tk.TclError:
            pass
        self.ops = OpsEngine()
        self._traffic_problem = ""
        self._apply_traffic(traffic.load_config())
        self._schedule_problem = ""
        self._apply_schedule(schedule.load_config())
        self.report = FlightReport()
        self.toasts: Optional[uprint.ToastStack] = None
        self.printers: list = []
        self.tone = AlertTone()
        self.store = AccountStore()
        self.sessions = SessionRegistry()
        self.station = this_station()
        self.actor: Optional[Actor] = None
        self._reset_state()
        self._last_tick = time.time()
        self._tick_job = None
        self._show_idle()
        self.root.bind("<F11>", self._toggle_fullscreen)
        for seq in ("<KeyPress>", "<ButtonPress>", "<Motion>", "<MouseWheel>"):
            self.root.bind_all(seq, self._activity, add="+")
        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        threading.Thread(target=self.ops.load_weather, daemon=True).start()
        self.root.after(80, lambda: uintro.play(self.root, self._login))

    def _reset_state(self) -> None:
        self.scope: Optional[Scope] = None
        self.selected: Optional[str] = None
        self.tv = self.det = self.alerts_tv = self.log_tv = self.sb = self.nb = None
        self.lbl_utc = self.lbl_lt = self.lbl_link = None
        self.modules: list[Module] = []
        self.pages: dict[str, tk.Widget] = {}
        self.nav: dict[str, NavItem] = {}
        self.current: Optional[str] = None
        self.session_id: Optional[str] = None
        self.session_started = time.time()
        self.lock: Optional[LockOverlay] = None
        self._policy = SecurityPolicy()
        self._policy_at = 0.0
        self._last_input = time.time()
        self._last_hb = time.time()
        self._last_snapshot = 0.0
        self._link_online: Optional[bool] = None
        self._last_static = time.time()
        self._last_badge = 0.0
        self._last_notify_check = time.time()
        self._last_sms_check = time.time() - SMS_CHECK_S + 60       # ilk denetim açılıştan 1 dk sonra
        self._last_notam = time.time()
        self._last_printer_scan = time.time()
        self._last_update_check = 0.0
        self.staged_update = ""
        self.lbl_printer = None

    def _show_idle(self) -> None:
        self._idle = ttk.Frame(self.root)
        self._idle.pack(fill="both", expand=True)
        ttk.Label(self._idle, text=f"GÖKVATAN {__version__}  —  oturum açılmadı", style="Muted.TLabel").place(
            relx=0.5, rely=0.5, anchor="center")
        lg = uintro.logo(self._idle, 30, bg=T.BG)
        if lg is not None:
            lg.place(relx=0.5, rely=1.0, y=-28, anchor="s")

    def run(self) -> None:
        self.root.mainloop()

    # ------------------------------------------------------------ oturum
    def _login(self) -> None:
        self.store.reload()
        CockpitLogin(self.root, self._on_login, self.root.destroy, store=self.store)

    def _on_login(self, actor: Actor) -> None:
        self.actor = actor
        self.ops.operator = actor.staff_id
        self.session_id = self.sessions.open(actor)
        self.session_started = time.time()
        self._last_input = self._last_hb = time.time()
        self._policy = SecurityPolicy.load()
        self._policy_at = time.time()
        self.root.title(f"GÖKVATAN {__version__}  —  {actor.full_name} ({actor.role_label})")
        self._idle.destroy()
        self.modules = [m for m in MODULES if not m.perms or any(actor.can(p) for p in m.perms)]
        self._build_menu()
        self._build_shell()
        self.toasts = uprint.ToastStack(self.root)
        try:
            notam.apply()
        except Exception:
            pass
        threading.Thread(target=self._scan_printers, daemon=True).start()
        landing = LANDING.get(actor.role, "overview")
        self.open_module(landing if any(m.key == landing for m in self.modules) else "overview")
        self._tick_job = self.root.after(TICK_MS, self._tick)

    def _logout(self) -> None:
        if mb.askyesno("Oturumu kapat", "Oturum kapatılsın mı?", parent=self.root):
            self._end_session("logout")

    def _end_session(self, reason: str, message: str = "") -> None:
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        if self.session_id:
            self.sessions.close(self.session_id, reason)
        for w in self.root.winfo_children():
            w.destroy()
        self.root.configure(menu="")
        self.actor = None
        self._reset_state()
        self._show_idle()
        if message:
            mb.showwarning("Oturum kapatıldı", message, parent=self.root)
        self.root.after(50, self._login)

    def _quit(self) -> None:
        if self.actor is not None:
            if self.lock is not None:
                return          # kilitliyken pencere kapatılamaz; önce kilidi açın veya oturumu kapatın
            if not mb.askyesno("GÖKVATAN", "Uygulama kapatılsın mı? Oturumunuz sonlandırılacak.", parent=self.root):
                return
            if self.session_id:
                self.sessions.close(self.session_id, "app_close")
                self.session_id = None
        self.ops.stop()
        self.root.destroy()

    def _activity(self, _e=None) -> None:
        self._last_input = time.time()

    def lock_screen(self, reason: str = "manual") -> None:
        if self.actor is None or self.lock is not None:
            return
        AuditLog().write(self.actor.staff_id, "SESSION_LOCK", {"session": self.session_id, "reason": reason,
                                                               "host": self.station})
        self.lock = LockOverlay(self.root, self.store, self.actor, self._unlocked,
                                lambda r: self._end_session(r or "logout"), reason)

    def _unlocked(self) -> None:
        self.lock = None
        self._last_input = time.time()

    @property
    def actor_id(self) -> str:
        return self.actor.staff_id if self.actor else ""

    def has_permission(self, perm: str) -> bool:
        if not self.actor:
            return False
        try:
            require(self.actor, perm)
            return True
        except AuthorizationError:
            return False

    def require(self, perm: str) -> bool:
        if self.has_permission(perm):
            return True
        mb.showerror("Yetki yok", "Bu işlem için rolünüzün yetkisi bulunmuyor.", parent=self.root)
        return False

    def cockpit_context(self) -> dict:
        return self.ops.cockpit_context()

    # ------------------------------------------------------------ kabuk
    def _build_shell(self) -> None:
        a = self.actor
        head = tk.Frame(self.root, bg=T.PANEL)
        head.pack(fill="x")
        gv = uintro.gokvatan_logo(head, 24, bg=T.PANEL)
        if gv is not None:
            gv.pack(side="left", padx=16, pady=(6, 9))
        else:
            tk.Label(head, text="GÖKVATAN", bg=T.PANEL, fg="#ffffff", font=T.FONTS["title"], padx=16, pady=9).pack(side="left")
        tk.Frame(head, bg=T.BORDER, width=1).pack(side="left", fill="y", pady=8)
        self.lbl_module = tk.Label(head, text="", bg=T.PANEL, fg=T.TEXT, font=T.FONTS["title"], padx=14)
        self.lbl_module.pack(side="left")
        ttk.Button(head, text="Oturumu kapat", style="Tool.TButton", command=self._logout).pack(side="right", padx=(0, 10))
        ttk.Button(head, text="Kilitle", style="Tool.TButton", command=lambda: self.lock_screen("manual")).pack(side="right")
        tk.Frame(head, bg=T.BORDER, width=1).pack(side="right", fill="y", pady=8, padx=8)
        user = tk.Frame(head, bg=T.PANEL)
        user.pack(side="right", padx=(8, 0))
        tk.Label(user, text=f"{a.full_name}", bg=T.PANEL, fg=T.TEXT, font=T.FONTS["ui_b"], anchor="e").pack(anchor="e")
        tk.Label(user, text=f"{a.staff_id}  ·  {a.role_label}", bg=T.PANEL, fg=T.MUTED, font=T.FONTS["small"],
                 anchor="e").pack(anchor="e")
        tk.Frame(head, bg=T.BORDER, width=1).pack(side="right", fill="y", pady=8, padx=12)
        self.lbl_link = tk.Label(head, text="", bg=T.PANEL, fg=T.MUTED, font=T.FONTS["small"])
        self.lbl_link.pack(side="right")
        tk.Frame(head, bg=T.BORDER, width=1).pack(side="right", fill="y", pady=8, padx=12)
        self.lbl_lt = ttk.Label(head, text="", style="PanelMuted.TLabel", font=T.FONTS["mono"])
        self.lbl_lt.pack(side="right", padx=(10, 0))
        self.lbl_utc = ttk.Label(head, text="", style="Clock.TLabel")
        self.lbl_utc.pack(side="right")
        tk.Frame(self.root, height=1, bg=T.BORDER).pack(fill="x")

        body = tk.Frame(self.root, bg=T.BG)
        body.pack(fill="both", expand=True)
        nav = tk.Frame(body, bg=T.PANEL, width=232)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        tk.Frame(body, bg=T.BORDER, width=1).pack(side="left", fill="y")
        self.content = ttk.Frame(body)
        self.content.pack(side="left", fill="both", expand=True)

        group = None
        tk.Frame(nav, bg=T.PANEL, height=8).pack(fill="x")
        for i, m in enumerate(self.modules):
            if m.group != group and m.group:
                tk.Label(nav, text=m.group, bg=T.PANEL, fg=T.DIM, font=T.FONTS["small_b"], anchor="w",
                         padx=17).pack(fill="x", pady=(14, 3))
            group = m.group
            item = NavItem(nav, m.title, lambda k=m.key: self.open_module(k))
            item.pack(fill="x")
            self.nav[m.key] = item
            if i < 9:
                self.root.bind(f"<Control-Key-{i + 1}>", lambda _e, k=m.key: self.open_module(k))
        foot = tk.Frame(nav, bg=T.PANEL)
        foot.pack(side="bottom", fill="x", padx=17, pady=12)
        self.lbl_printer = tk.Label(foot, text="Yazıcı     aranıyor…", bg=T.PANEL, fg=T.DIM, font=T.FONTS["mono_s"],
                                    anchor="w", cursor="hand2")
        self.lbl_printer.pack(fill="x", pady=(0, 6))
        self.lbl_printer.bind("<Button-1>", lambda _e: uprint.PrinterDialog(self))
        srv_name = getattr(self.store.store, "station_name", "")
        st_text = f"{srv_name} ({self.station})" if srv_name and srv_name != self.station else self.station
        for txt in (f"İstasyon   {st_text}", f"Oturum     {self.session_id}",
                    f"Başlangıç  {datetime.now():%H:%M}", f"Sürüm      {__version__}"):
            tk.Label(foot, text=txt, bg=T.PANEL, fg=T.DIM, font=T.FONTS["mono_s"], anchor="w").pack(fill="x")
        tk.Frame(nav, bg=T.BORDER, height=1).pack(side="bottom", fill="x")

    def open_module(self, key: str, sub: Optional[str] = None) -> None:
        mod = next((m for m in self.modules if m.key == key), None)
        if mod is None or self.actor is None:
            return
        if key != self.current:
            if self.current in self.pages:
                self.pages[self.current].pack_forget()
            if key not in self.pages:
                self.pages[key] = self._build_page(mod)
            self.pages[key].pack(fill="both", expand=True)
            for k, item in self.nav.items():
                item.set_active(k == key)
            self.current = key
            self.lbl_module.configure(text=mod.title)
            page = self.pages[key]
            if hasattr(page, "on_show"):
                page.on_show()
        page = self.pages[key]
        if sub and hasattr(page, "select"):
            page.select(sub)

    def _build_page(self, mod: Module) -> tk.Widget:
        if mod.key == "console":
            page = ttk.Frame(self.content)
            self._build_console(page)
            return page
        if mod.key == "overview":
            from .overview import Overview
            return Overview(self.content, self)
        page = ttk.Frame(self.content)
        T.page_header(page, mod.title, mod.desc).pack(fill="x")
        if mod.key == "safety":
            inner = safety.SafetyPanel(page, self)
            inner.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            page.select = inner.select           # type: ignore[attr-defined]
        elif mod.key in ("technical", "ground"):
            cls = safety.EngineTool if mod.key == "technical" else safety.PassengerRightsTool
            tool = cls(page, self)
            tool.pack(fill="both", expand=True, padx=4)
            if mod.key == "ground":
                page.prefill = tool.prefill                              # type: ignore[attr-defined]
            page.after(150, lambda: tool.winfo_exists() and tool.run())   # örnek değerlendirmeyle aç
        elif mod.key == "records":
            from .records import RecordsCenter
            inner = RecordsCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
        elif mod.key == "notifications":
            from .notifications import NotificationsCenter
            inner = NotificationsCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
        elif mod.key == "handover":
            from .handover import HandoverCenter
            inner = HandoverCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
        elif mod.key == "schedule":
            from .schedule import ScheduleCenter
            inner = ScheduleCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
        elif mod.key == "notam":
            from .notam import NotamCenter
            inner = NotamCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
            page.refresh = inner.refresh                                 # type: ignore[attr-defined]
        elif mod.key == "sms":
            from .sms import SmsCenter
            inner = SmsCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
            page.prefill = inner.report.prefill                          # type: ignore[attr-defined]
        elif mod.key == "security":
            from .security import SecurityCenter
            inner = SecurityCenter(page, self)
            inner.pack(fill="both", expand=True)
            page.select, page.on_show = inner.select, inner.on_show      # type: ignore[attr-defined]
        elif mod.key == "personnel":
            from cockpit_ai.admin_gui import PermissionMatrix, PersonnelPanel
            nb = ttk.Notebook(page)
            nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            tab = ttk.Frame(nb, padding=10)
            panel = PersonnelPanel(tab, self.actor, self.store)
            panel.pack(fill="both", expand=True)
            nb.add(tab, text="Hesaplar")
            tab = ttk.Frame(nb, padding=10)
            PermissionMatrix(tab).pack(fill="both", expand=True)
            nb.add(tab, text="Rol ve yetki matrisi")
            page.on_show = panel.refresh                                  # type: ignore[attr-defined]
        elif mod.key == "assistant":
            box = ttk.Frame(page, padding=(12, 0, 12, 12))
            box.pack(fill="both", expand=True)
            AssistantPanel(box, self.actor, self.cockpit_context).pack(fill="both", expand=True)
        return page

    # ------------------------------------------------------------ menü
    def _build_menu(self) -> None:
        a = self.actor
        mbar = tk.Menu(self.root)
        radar = a.can("radar.view")
        manage = a.can("flights.manage")

        m = tk.Menu(mbar, tearoff=False)
        if radar:
            m.add_command(label="Seçili uçuş için rapor oluştur", accelerator="Ctrl+R", command=self._report_selected,
                          state="normal" if manage else "disabled")
            m.add_command(label="Rapor klasörünü aç", command=lambda: open_file(dirs().reports))
            m.add_separator()
            m.add_command(label="Kurum bilgileri…", command=lambda: dialogs.CompanyDialog(self),
                          state="normal" if manage else "disabled")
            m.add_separator()
        m.add_command(label="Yazıcı ayarları…", command=lambda: uprint.PrinterDialog(self))
        m.add_separator()
        if a.can("admin.users") or a.can("security.manage"):
            m.add_command(label="İstasyon ve sunucu bağlantısı…", command=self._station_settings)
            if radar:
                m.add_command(label="Trafik kaynağı…", command=self._traffic_settings)
            m.add_command(label="Tarife kaynağı…", command=self.schedule_settings)
            m.add_command(label="Açılış animasyonu…", command=lambda: uintro.IntroSettingsDialog(self))
            m.add_separator()
        m.add_command(label="PIN değiştir…", command=lambda: PinChangeDialog(self.root, self.store, a.staff_id))
        m.add_command(label="Ekranı kilitle", accelerator="Ctrl+L", command=lambda: self.lock_screen("manual"))
        m.add_command(label="Oturumu kapat", command=self._logout)
        m.add_separator()
        m.add_command(label="Çıkış", command=self._quit)
        mbar.add_cascade(label="Dosya", menu=m)

        m = tk.Menu(mbar, tearoff=False)
        group = None
        for i, mod in enumerate(self.modules):
            if mod.group != group and i:
                m.add_separator()
            group = mod.group
            m.add_command(label=mod.title, accelerator=f"Ctrl+{i + 1}" if i < 9 else "",
                          command=lambda k=mod.key: self.open_module(k))
        mbar.add_cascade(label="Modüller", menu=m)

        if radar:
            m = tk.Menu(mbar, tearoff=False)
            self.layer_vars = {}
            for key, label in (("zones", "Kısıtlı sahalar"), ("birds", "Kuş göç koridorları"), ("routes", "Planlanan rotalar"),
                               ("history", "İz geçmişi"), ("vectors", "Hız vektörü (2 dk)"), ("labels", "Tam veri blokları"),
                               ("grid", "Enlem / boylam ızgarası")):
                v = tk.BooleanVar(value=True)
                self.layer_vars[key] = v
                m.add_checkbutton(label=label, variable=v, command=lambda k=key: self._toggle_layer(k))
            m.add_separator()
            m.add_command(label="Bölgeyi sığdır", accelerator="Home", command=lambda: self.scope and self.scope.fit_region())
            m.add_command(label="Seçili uçuşu ortala", command=self._center_selected)
            m.add_command(label="Veri bloklarını otomatik yerleştir",
                          command=lambda: self.scope and self.scope.reset_labels())
            m.add_separator()
            self.sound_var = tk.BooleanVar(value=self.tone.enabled)
            m.add_checkbutton(label="Sesli uyarı", variable=self.sound_var,
                              command=lambda: setattr(self.tone, "enabled", self.sound_var.get()),
                              state="normal" if self.tone.available else "disabled")
            m.add_command(label="Tam ekran", accelerator="F11", command=self._toggle_fullscreen)
            mbar.add_cascade(label="Görünüm", menu=m)

            m = tk.Menu(mbar, tearoff=False)
            st = "normal" if manage else "disabled"
            m.add_command(label="Yeni uçuş planı…", accelerator="Ctrl+N", command=self._new_flight, state=st)
            m.add_command(label="Uçuş planını düzenle…", accelerator="Ctrl+E", command=self._edit_selected, state=st)
            m.add_command(label="Uçuşu kaldır…", command=self._delete_selected, state=st)
            m.add_separator()
            m.add_command(label="Uçuş operasyon kaydı…", accelerator="F4", command=self._open_operations)
            if a.can("comms.log"):
                m.add_command(label="Görüşme kaydı ekle…", accelerator="Ctrl+G", command=self._new_comms)
            if a.can("safety.view"):
                sub = tk.Menu(m, tearoff=False)
                for key, label in (("fuel", "Yakıt planı"), ("metar", "METAR ve pist rüzgarı"), ("divert", "Acil durum / divert"),
                                   ("traffic", "Trafik (STCA / TCAS)"), ("birds", "Kuş çarpma riski"), ("ftl", "Ekip görev süresi")):
                    sub.add_command(label=label, command=lambda k=key: self._open_safety(k))
                m.add_command(label="Emniyet merkezi", accelerator="F3", command=lambda: self._open_safety("fuel"))
                m.add_cascade(label="Emniyet araçları", menu=sub)
            if a.can("ai.use"):
                m.add_separator()
                m.add_command(label="Operasyon asistanı (pencere)…", accelerator="F2", command=self._open_assistant)
            mbar.add_cascade(label="Operasyon", menu=m)

        m = tk.Menu(mbar, tearoff=False)
        m.add_command(label="Kısayollar", command=lambda: dialogs.ShortcutsDialog(self))
        m.add_separator()
        m.add_command(label="GÖKVATAN hakkında", command=lambda: dialogs.AboutDialog(self))
        mbar.add_cascade(label="Yardım", menu=m)
        self.root.configure(menu=mbar)

        r = self.root
        con = self._console_key
        r.bind("<Control-l>", lambda _e: self.lock_screen("manual"))
        if a.can("comms.log"):
            r.bind("<Control-g>", lambda _e: self._new_comms())
        if radar:
            r.bind("<Control-n>", lambda _e: self._new_flight() if manage else None)
            r.bind("<Control-e>", lambda _e: self._edit_selected() if manage else None)
            r.bind("<Control-r>", lambda _e: self._report_selected() if manage else None)
            r.bind("<F3>", lambda _e: self._open_safety("fuel") if a.can("safety.view") else None)
            r.bind("<F4>", lambda _e: self._open_operations())
            r.bind("<Home>", con(lambda: self.scope.fit_region()))
            r.bind("<Escape>", con(self._escape))
            r.bind("<plus>", con(lambda: self._zoom(1.25)))
            r.bind("<KP_Add>", con(lambda: self._zoom(1.25)))
            r.bind("<minus>", con(lambda: self._zoom(0.8)))
            r.bind("<KP_Subtract>", con(lambda: self._zoom(0.8)))
        if a.can("ai.use"):
            r.bind("<F2>", lambda _e: self._open_assistant())

    def _console_key(self, fn: Callable) -> Callable:
        """Konsol kısayolları yalnızca konsol açıkken ve odak metin alanında değilken çalışır."""
        def handler(e):
            if self.current != "console" or self.scope is None or self.lock is not None:
                return None
            if isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
                return None
            fn()
            return "break"
        return handler

    # ------------------------------------------------------------ konsol
    def _build_console(self, parent) -> None:
        self._build_toolbar(parent)
        tk.Frame(parent, height=1, bg=T.BORDER).pack(fill="x")
        self._build_statusbar(parent)

        main = ttk.Panedwindow(parent, orient="horizontal")
        main.pack(fill="both", expand=True)
        left = ttk.Frame(main, padding=(8, 8, 6, 8))
        center = ttk.Panedwindow(main, orient="vertical")
        main.add(left, weight=0)
        main.add(center, weight=1)

        # Trafik listesi
        head = ttk.Frame(left)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="TRAFİK", style="Section.TLabel").pack(side="left")
        self.lbl_count = ttk.Label(head, text="", style="Muted.TLabel", font=T.FONTS["small"])
        self.lbl_count.pack(side="right")
        self.tv = T.tree(left, [("id", "Uçuş", 74, "w"), ("typ", "Tip", 44, "w"), ("rt", "Rota", 72, "w"),
                                ("fl", "FL", 36, "e"), ("gs", "GS", 36, "e"), ("ph", "Faz", 76, "w")], 16)
        self.tv.bind("<<TreeviewSelect>>", self._tree_select)
        self.tv.bind("<Double-1>", lambda _e: self._center_selected())

        # Seçili uçuş
        sec = T.section(left, "Seçili uçuş")
        det = ttk.Frame(left)
        self.det = {}
        rows = [("cs", "Çağrı işareti"), ("ac", "Hava aracı"), ("rt", "Rota"), ("st", "Durum / faz"),
                ("lv", "Seviye"), ("spd", "Yer sürati / dikey"), ("eta", "Kalan / ETA"), ("fuel", "Yakıt (FOB)"),
                ("fs", "Yakıt durumu"), ("tr", "Trafik"), ("as", "Hava sahası")]
        for r, (key, label) in enumerate(rows):
            ttk.Label(det, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=1)
            v = ttk.Label(det, text="—", style="Value.TLabel")
            v.grid(row=r, column=1, sticky="w", pady=1)
            self.det[key] = v
        btns = ttk.Frame(left)
        manage = self.actor.can("flights.manage")
        self.btn_edit = ttk.Button(btns, text="Planı düzenle", command=self._edit_selected,
                                   state="normal" if manage else "disabled")
        self.btn_ops = ttk.Button(btns, text="Operasyon kaydı", command=self._open_operations)
        self.btn_rpt = ttk.Button(btns, text="Rapor", command=self._report_selected, state="normal" if manage else "disabled")
        self.btn_emg = ttk.Button(btns, text="Acil durum / divert", style="Danger.TButton",
                                  command=lambda: self._open_safety_dialog("divert", self._sel_flight()),
                                  state="normal" if self.actor.can("safety.view") else "disabled")
        self.btn_edit.grid(row=0, column=0, sticky="ew", padx=(0, 3), pady=2)
        self.btn_ops.grid(row=0, column=1, sticky="ew", padx=(3, 0), pady=2)
        self.btn_rpt.grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=2)
        self.btn_emg.grid(row=1, column=1, sticky="ew", padx=(3, 0), pady=2)
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)
        # Yerleşim sırası: düğmeler ve ayrıntılar alttan yerleşir, trafik listesi kalan yükseklikte kalır. Pencere
        # kısa olduğunda (ör. 1366×768 ekran) önce liste kısalır; işlem düğmeleri her zaman görünür (QC A-1).
        btns.pack(side="bottom", fill="x", pady=(10, 0))
        det.pack(side="bottom", fill="x")
        sec.pack(side="bottom", fill="x", pady=(10, 4))
        self.tv.holder.pack(fill="both", expand=True)

        # Scope + uyarılar
        scope_holder = ttk.Frame(center)
        self.scope = Scope(scope_holder, self.ops, on_select=self.select, on_cursor=self._on_cursor,
                           on_context=self._context_menu, on_view=self._on_view)
        for k, v in getattr(self, "layer_vars", {}).items():
            self.scope.layers[k] = v.get()
        self.scope.pack(fill="both", expand=True)
        center.add(scope_holder, weight=5)
        bottom = ttk.Frame(center, padding=(6, 6, 8, 6))
        center.add(bottom, weight=1)
        self.nb = ttk.Notebook(bottom)
        self.nb.pack(fill="both", expand=True)
        af = ttk.Frame(self.nb)
        self.alerts_tv = T.tree(af, [("t", "Başlangıç", 80, "w"), ("lv", "Uyarı", 110, "w"), ("id", "Uçuş", 120, "w"),
                                     ("msg", "Açıklama", 600, "w")], 5)
        self.alerts_tv.holder.pack(fill="both", expand=True)
        self.alerts_tv.bind("<<TreeviewSelect>>", self._alert_select)
        self.nb.add(af, text="Aktif uyarılar")
        lf = ttk.Frame(self.nb)
        self.log_tv = T.tree(lf, [("t", "Zaman", 150, "w"), ("id", "Uçuş", 120, "w"), ("a", "İşlem", 150, "w"),
                                  ("d", "Ayrıntı", 560, "w")], 5)
        self.log_tv.holder.pack(fill="both", expand=True)
        self.nb.add(lf, text="Operasyon kaydı")
        self._refresh_log()

    def _build_toolbar(self, parent) -> None:
        bar = ttk.Frame(parent, style="Panel.TFrame", padding=(10, 5))
        bar.pack(fill="x")
        ttk.Label(bar, text="Gösterim", style="PanelMuted.TLabel").pack(side="left", padx=(0, 8))
        self.filter_var = tk.StringVar(value="all")
        for key, label in [("all", "Tümü")] + list(CATEGORIES.items()):
            ttk.Radiobutton(bar, text=label, value=key, variable=self.filter_var, style="Seg.Toolbutton",
                            command=self._apply_filter).pack(side="left", padx=(0, 1))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=12)
        if self.actor.can("flights.manage"):
            ttk.Button(bar, text="Yeni plan", style="Tool.TButton", command=self._new_flight).pack(side="left")
        ttk.Button(bar, text="Operasyon kaydı", style="Tool.TButton", command=self._open_operations).pack(side="left")
        if self.actor.can("comms.log"):
            ttk.Button(bar, text="Görüşme kaydı", style="Tool.TButton", command=self._new_comms).pack(side="left")
        if self.actor.can("safety.view"):
            ttk.Button(bar, text="Emniyet araçları", style="Tool.TButton",
                       command=lambda: self._open_safety_dialog("fuel")).pack(side="left")

    def _build_statusbar(self, parent) -> None:
        tk.Frame(parent, height=1, bg=T.BORDER).pack(side="bottom", fill="x")
        bar = ttk.Frame(parent, style="Panel.TFrame")
        bar.pack(side="bottom", fill="x")
        tk.Frame(parent, height=1, bg=T.BORDER).pack(side="bottom", fill="x")
        self.sb = {}
        for key in ("src", "metar", "wind", "zones", "alerts"):
            lbl = ttk.Label(bar, text="", style="Status.TLabel")
            lbl.pack(side="left")
            ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", pady=3)
            self.sb[key] = lbl
        self.sb["update"] = ttk.Label(bar, text="", style="StatusWarn.TLabel")
        self.sb["update"].pack(side="left")
        for key in ("range", "cursor"):
            lbl = ttk.Label(bar, text="", style="Status.TLabel", font=T.FONTS["mono_s"])
            lbl.pack(side="right")
            self.sb[key] = lbl
        self._refresh_src()

    def _check_staged_update(self) -> None:
        """Arka planda (otomatik güncelleme ya da kurulum) daha yeni bir sürüm etkinleştirildiyse bildirir."""
        try:
            ver = staged_version(cpaths.app_dir(), __version__)
        except (OSError, ValueError):
            ver = ""
        if ver and ver != self.staged_update:
            self.ops.oplog.write("SISTEM", "GUNCELLEME", {"surum": ver, "calisan": __version__})
        self.staged_update = ver
        if self.sb and "update" in self.sb:
            self.sb["update"].configure(
                text=f"Yeni sürüm {ver} kuruldu; program yeniden açıldığında başlar" if ver else "")

    def _refresh_src(self) -> None:
        ok, text = self.ops.source_status()
        if self._traffic_problem and not self.ops.is_live:
            ok, text = False, f"{text}  ·  {self._traffic_problem}"
        self.sb["src"].configure(text=text, style="Status.TLabel" if ok else "StatusBad.TLabel")

    # ------------------------------------------------------------ seçim
    def _sel_flight(self):
        """Seçili iz: simülasyonda uçuş planı (Flight), canlı kaynakta gözetim izi (ops.LiveFlight)."""
        return self.ops.get(self.selected) if self.selected else None

    def _sel_plan(self, quiet: bool = False) -> Optional[Flight]:
        """Seçili izin uçuş planı. Planla eşleşmeyen gözetim izinde None (ve bilgi mesajı)."""
        f = self._sel_flight()
        if f is None or not getattr(f, "live", False):
            return f
        if f.plan is None and not quiet:
            mb.showinfo("Uçuş planı yok", f"{f.ident} (ICAO {f.icao}) gözetim verisinden gelen bir iz; çağrı işareti "
                                          "kayıtlı bir uçuş planıyla eşleşmedi. Plan işlemleri için önce uçuş planı "
                                          "oluşturun.", parent=self.root)
        return f.plan

    def select(self, ident: Optional[str]) -> None:
        self.selected = ident
        if self.scope and self.scope.selected != ident:
            self.scope.selected = ident
            self.scope.draw_dynamic()
        if self.tv is not None:
            if ident and self.tv.exists(ident):
                if self.tv.selection() != (ident,):
                    self.tv.selection_set(ident)
                    self.tv.see(ident)
            elif self.tv.selection():
                self.tv.selection_remove(*self.tv.selection())
        self._update_details()

    def _tree_select(self, _e=None) -> None:
        s = self.tv.selection()
        ident = s[0] if s else None
        if ident != self.selected:
            self.select(ident)

    def _alert_select(self, _e=None) -> None:
        s = self.alerts_tv.selection()
        if s:
            a = self.ops.alerts.get(s[0])
            if a and self.ops.get(a.ident.split("/")[0]) is not None:
                ident = a.ident.split("/")[0]
                self.select(ident)
                f = self._sel_flight()
                if f:
                    self.scope.center_on(f.lat, f.lon)

    def _escape(self) -> None:
        if self.scope and self.scope.picking:
            self.scope.cancel_pick()
        else:
            self.select(None)

    def _center_selected(self) -> None:
        f = self._sel_flight()
        if f and self.scope:
            self.scope.center_on(f.lat, f.lon)

    def _zoom(self, factor: float) -> None:
        if self.scope:
            w, h = self.scope.wh
            self.scope.zoom_at(factor, w / 2, h / 2)

    def _toggle_layer(self, key: str) -> None:
        self.scope.layers[key] = self.layer_vars[key].get()
        self.scope.redraw()

    def _apply_filter(self) -> None:
        self.scope.filter = self.filter_var.get()
        self.scope.draw_dynamic()
        self._refresh_tree()

    def _context_menu(self, ident: str, x: int, y: int) -> None:
        f = self.ops.get(ident)
        if not f:
            return
        has_plan = not getattr(f, "live", False) or f.plan is not None
        manage = "normal" if self.actor.can("flights.manage") and has_plan else "disabled"
        m = tk.Menu(self.root, tearoff=False)
        m.add_command(label=f"{f.ident}  {f.callsign}" + (f"  ICAO {f.icao}" if getattr(f, "live", False) else ""),
                      state="disabled")
        m.add_separator()
        m.add_command(label="Ortala", command=self._center_selected)
        m.add_command(label="Planı düzenle…", command=self._edit_selected, state=manage)
        m.add_command(label="Operasyon kaydı…", command=self._open_operations,
                      state="normal" if has_plan else "disabled")
        m.add_command(label="Rapor oluştur", command=self._report_selected, state=manage)
        if self.actor.can("safety.view"):
            m.add_separator()
            m.add_command(label="Yakıt durumu…", command=lambda: self._open_safety_dialog("fuel"))
            m.add_command(label="Acil durum / divert…", command=lambda: self._open_safety_dialog("divert", f))
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    # ------------------------------------------------------------ işlemler
    def on_data_changed(self) -> None:
        if self.scope is not None and self.tv is not None:
            self.scope.draw_dynamic()
            self._refresh_tree()
            self._refresh_log()

    def _new_flight(self) -> None:
        if self.require("flights.manage"):
            dialogs.FlightPlanDialog(self, None, on_saved=lambda f: (self.on_data_changed(), self.select(f.ident)))

    def _edit_selected(self) -> None:
        if not self._sel_flight():
            mb.showinfo("Uçuş seçilmedi", "Önce trafik listesinden veya haritadan bir uçuş seçin.", parent=self.root)
            return
        f = self._sel_plan()
        if f and self._from_schedule(f, "düzenlenemez"):
            return
        if f and self.require("flights.manage"):
            dialogs.FlightPlanDialog(self, f, on_saved=lambda _f: self.on_data_changed())

    def _from_schedule(self, f: Flight, what: str) -> bool:
        """Tarifeden gelen uçuşun planı burada değiştirilemez; asıl kayıt kaynak sistemdedir."""
        if f.schedule is None:
            return False
        mb.showinfo("Tarife uçuşu", f"{f.ident} uçuş tarifesinden geliyor; planı burada {what}. Değişiklik tarifenin "
                    "alındığı sistemde yapılmalıdır.\n\nRötar, olay ve acil iniş kaydı için “Operasyon kaydı” kullanılır.",
                    parent=self.root)
        return True

    def _delete_selected(self) -> None:
        f = self._sel_plan() if self._sel_flight() else None
        if not f or not self.require("flights.manage") or self._from_schedule(f, "kaldırılamaz"):
            return
        if not mb.askyesno("Uçuşu kaldır", f"{f.ident} ({f.callsign}) kaldırılsın mı?\n\n"
                           "Kaldırmadan önce kapanış raporu oluşturulacak.", parent=self.root):
            return
        self.make_report(f, {"report_title": "Uçuş Kapanış Raporu", "resolution": "Uçuş kaydı sistemden kaldırıldı"},
                         ask_open=False)
        self.ops.data.remove(f.ident)
        self.ops.sim.state.pop(f.ident, None)
        self.ops.oplog.write(f.ident, "UCUS_KALDIRILDI", {"operator": self.actor_id})
        if self.tv is not None and self.tv.exists(f.ident):
            self.tv.delete(f.ident)
        self.select(None)
        self.on_data_changed()

    def _report_selected(self) -> None:
        if not self._sel_flight():
            mb.showinfo("Uçuş seçilmedi", "Rapor için bir uçuş seçin.", parent=self.root)
            return
        f = self._sel_plan()
        if f and self.require("flights.manage"):
            self.make_report(f, None)

    def make_report(self, f: Flight, operation: Optional[dict], auto_print: Optional[bool] = None, parent=None,
                    ask_open: bool = True):
        """Uçuş raporunu üretir ve yazdırır (ağ → USB). auto_print: None istasyon ayarı, True her durumda
        yazdır, False yalnızca kaydet."""
        parent = parent or self.root
        try:
            p = self.report.make(f, self.ops.data.get_model(f.model), self.ops.data.company, operation,
                                 None if self.ops.is_live else self.ops.sim.state.get(f.ident),
                                 operator=f"{self.actor_id} {self.actor.full_name}")
        except Exception as ex:
            self.ops.oplog.write(f.ident, "RAPOR_HATASI", {"error": str(ex)})
            mb.showerror("Rapor oluşturulamadı", str(ex), parent=parent)
            return None
        f.last_report = str(p)
        self.ops.data.update(f)
        self.ops.oplog.write(f.ident, "RAPOR", {"pdf": p.name, "operator": self.actor_id,
                                               "operation": (operation or {}).get("report_title", "")})
        self._refresh_log()
        title = (operation or {}).get("report_title") or "Uçuş operasyon raporu"
        self.deliver_pdf(p, f"{title} {f.ident}", force=auto_print is True, skip=auto_print is False)
        return p

    # ------------------------------------------------------------ yazdırma
    def deliver_pdf(self, path, title: str, force: bool = False, skip: bool = False) -> None:
        """Her PDF çıktısı buradan geçer: ağ → USB yazıcı, yoksa kaydet + uygulama içi bildirim."""
        uprint.deliver(self, path, title, force=force, skip=skip)

    def _scan_printers(self) -> None:
        try:
            found = gprint.discover()
        except Exception:
            found = []
        self.printers = found
        try:
            self.root.after(0, self.update_printer_status)
        except (RuntimeError, tk.TclError):
            pass

    def update_printer_status(self) -> None:
        lbl = self.lbl_printer
        if lbl is None or not lbl.winfo_exists():
            return
        st = gprint.PrintSettings.load()
        o = gprint.order(self.printers, st.prefer)
        if not st.auto:
            text, col = "Yazıcı     otomatik kapalı", T.DIM
        elif o:
            name = o[0].name if len(o[0].name) <= 11 else o[0].name[:10] + "…"
            text, col = f"Yazıcı     {name} · {o[0].kind_text}", T.MUTED
        else:
            text, col = "Yazıcı     bulunamadı", T.CAUTION
        lbl.configure(text=text, fg=col)

    # ------------------------------------------------------------ NOTAM
    def _notam_sync(self) -> None:
        actor = self.actor
        if actor is None:
            return
        res = None
        try:
            res = notam.scan_inbox(actor)
            counts = notam.apply()
        except Exception:
            return

        def ui():
            if self.actor is None:
                return
            if self.scope is not None:
                self.scope.draw_static()
            page = self.pages.get("notam")
            if page is not None and hasattr(page, "refresh"):
                page.refresh()
            if res is not None and (res.added or res.replaced or res.cancelled or res.errors):
                self.toasts.show("NOTAM gelen klasörü", res.summary() + ".",
                                 T.CAUTION if res.errors else T.INFO,
                                 f"{counts[0]} saha NOTAM'ı haritada, {counts[1]} meydanda kapanış / arıza",
                                 (("NOTAM listesi", lambda: self.open_module("notam", "list")),),
                                 timeout_ms=20000)
        try:
            self.root.after(0, ui)
        except (RuntimeError, tk.TclError):
            pass

    def _open_operations(self) -> None:
        dialogs.OperationsWindow(self, self._sel_plan(quiet=True))

    def _open_safety(self, tab: str, flight: Optional[Flight] = None) -> None:
        """Emniyet merkezi modülünü ilgili sekmede açar."""
        if self.require("safety.view"):
            self.open_module("safety", tab)

    def _open_safety_dialog(self, tab: str, flight: Optional[Flight] = None) -> None:
        """Konsoldan bağlamsal açılış: harita görünür kalır."""
        if self.require("safety.view"):
            safety.SafetyCenter(self, tab, flight)

    def _open_assistant(self) -> None:
        if self.require("ai.use"):
            CockpitAIWindow(self.root, self.actor, self.cockpit_context)

    def _new_comms(self) -> None:
        if self.require("comms.log"):
            from .records import CommsEntryDialog
            f = self._sel_plan(quiet=True) if self.current == "console" else None

            def saved():
                page = self.pages.get("records")
                if page is not None and hasattr(page, "on_show"):
                    page.on_show()
            CommsEntryDialog(self, saved, f.ident if f else "")

    def _toggle_fullscreen(self, _e=None) -> None:
        self.root.attributes("-fullscreen", not bool(self.root.attributes("-fullscreen")))

    # ------------------------------------------------------------ periyodik
    def _tick(self) -> None:
        now = time.time()
        dt = min(max(now - self._last_tick, 0.0), 2.0)
        self._last_tick = now
        try:
            self._clock()
            new = self.ops.step(dt, now)
            self._schedule_events()
            if new:
                worst = new[0].level
                if self.has_permission("radar.view"):
                    self.tone.play("warning" if worst in ("RA", "LOSS", "MAYDAY_FUEL", "EMERG", "FEED") else "caution")
                self.ops.oplog.write(new[0].ident, "UYARI", {"level": worst, "text": new[0].text})
                self._notify_alerts(new)
            if self.scope is not None and self.current == "console":
                if now - self._last_static > 60:
                    self._last_static = now
                    self.scope.draw_static()
                if not self.scope._drag:
                    self.scope.draw_dynamic()
                self._refresh_tree()
                self._update_details()
                self._refresh_alerts()
                self._refresh_status()
            self._badges()
            self._link_status()
            if now - self._last_update_check >= UPDATE_CHECK_S:
                self._last_update_check = now
                self._check_staged_update()
            if now - self._last_snapshot >= 2.0:
                self._last_snapshot = now
                self.ops.write_snapshot()
                if self.scope is not None and self.current == "console":
                    self._refresh_log()
            if self._security_checks(now):
                return              # oturum sonlandırıldı
        finally:
            if self.actor is not None:
                self._tick_job = self.root.after(TICK_MS, self._tick)

    def _security_checks(self, now: float) -> bool:
        """Politika, ekran kilidi ve oturum heartbeat'i. Oturum kapandıysa True."""
        if now - self._policy_at > POLICY_RELOAD_S:
            self._policy, self._policy_at = SecurityPolicy.load(), now
        idle = self._policy.idle_lock_minutes
        if idle and self.lock is None and now - self._last_input > idle * 60:
            self.lock_screen("idle")
        if now - self._last_hb >= HEARTBEAT_S and self.session_id:
            self._last_hb = now
            info = self.sessions.get(self.session_id) or {}
            state = self.sessions.heartbeat(self.session_id, self._policy)
            if state == "revoked":
                self._end_session("revoked", "Oturumunuz bilgi güvenliği birimi tarafından sonlandırıldı."
                                  + (f"\n\nGerekçe: {info.get('reason')}" if info.get("reason") else ""))
                return True
            if state == "expired":
                self._end_session("expired", f"Azami oturum süresi ({self._policy.session_max_hours} saat) doldu. "
                                             "Lütfen yeniden oturum açın.")
                return True
            if state == "unknown":
                self.session_id = self.sessions.open(self.actor)
        return False

    def _notify_alerts(self, alerts) -> None:
        flights = {f.ident: f for f in self.ops.traffic()}

        def line(f) -> str:
            if getattr(f, "live", False):
                plan = f"{f.model} {f.origin}–{f.dest}" if f.plan else "uçuş planı yok"
                return (f"İz       : {f.ident} {f.callsign} ICAO {f.icao} SSR {f.squawk or '—'} ({plan}), "
                        f"FL{f.altitude // 100:03d}, {T.dms(f.lat, 'NS')} {T.dms(f.lon, 'EW')} (ADS-B)")
            return f"Uçuş     : {f.ident} {f.callsign} ({f.model}) {f.origin}–{f.dest}, FL{f.altitude // 100:03d}"
        for a in alerts:
            cat = ALERT_NOTIFY.get(a.level)
            if not cat:
                continue
            idents = a.ident.split("/")
            info = "\n".join(line(f) for f in (flights.get(i) for i in idents) if f)
            notify.post(cat, f"{a.ident}:{a.level}", f"{a.ident} {a.title}",
                        f"Uyarı    : {a.title}\nAyrıntı  : {a.text}\n{info}\nKaynak   : operasyon konsolu ({self.station})",
                        a.ident, self.actor_id or "system")

    def _count_notifications(self) -> None:
        actor = self.actor
        if actor is None:
            return
        try:
            items = notify.unacknowledged(actor)
        except Exception:
            return
        crit = any(n["level"] == "ACİL" for n in items)

        def apply():
            item = self.nav.get("notifications")
            if item is not None and item.winfo_exists():
                item.set_badge(str(len(items)) if items else "", T.WARNING if crit else T.CAUTION)
        try:
            self.root.after(0, apply)
        except (RuntimeError, tk.TclError):
            pass

    def _count_sms(self) -> None:
        """EYS rozeti: yöneticide değerlendirilmeyi bekleyen olaylar, herkeste kendisine atanan açık faaliyetler."""
        actor = self.actor
        item = self.nav.get("sms")
        if actor is None or item is None:
            return
        from .. import sms
        try:
            snap = sms.snapshot()
            mine = [a for a in sms.my_actions(actor, snap) if a["status"] == "open"]
            late = any(sms.is_overdue(a) for a in mine)
            n = len(mine)
            if actor.can("sms.manage"):
                n += sum(1 for r in snap.reports.values() if r["state"] == "open" and not r["assessments"])
                late = late or any(sms.is_overdue(a) for a in snap.actions.values())
        except Exception:
            return

        def apply():
            if item.winfo_exists():
                item.set_badge(str(n) if n else "", T.WARNING if late else T.CAUTION)
        try:
            self.root.after(0, apply)
        except (RuntimeError, tk.TclError):
            pass

    def _sms_check(self) -> None:
        from .. import sms
        try:
            sms.check_overdue()
        except Exception:
            pass

    def _link_status(self) -> None:
        online = bool(getattr(self.store.store, "online", True))
        if self._link_online is False and online and self.actor is not None:
            self._on_reconnect()
        self._link_online = online
        if self.lbl_link is not None and self.lbl_link.winfo_exists():
            text, color = station.status_text(self.store.store)
            if self.lbl_link.cget("text") != text:
                self.lbl_link.configure(text=text, fg=color)

    def _on_reconnect(self) -> None:
        """Sunucu bağlantısı geri geldi: açık sayfa çevrimdışıyken eksik okunmuş olabilir, verisini yeniden oku.
        (Diğer sayfalar zaten açıldıkları anda yeniden okunur.) Yazılmakta olan form alanlarına dokunulmaz."""
        page = self.pages.get(self.current) if self.current else None
        fn = getattr(page, "refresh", None) or getattr(page, "on_show", None)
        if callable(fn):
            try:
                fn()
            except Exception:           # yenileme başarısızsa kullanıcı "Yenile" ile tekrar dener
                pass
        self._badges()

    def _station_settings(self) -> None:
        def saved():
            mb.showinfo("İstasyon ayarı", "Ayar kaydedildi. Yeni bağlantının kullanılması için uygulama kapatılacak; "
                                          "lütfen yeniden başlatın.", parent=self.root)
            if self.session_id:
                self.sessions.close(self.session_id, "app_close")
                self.session_id = None
            self.ops.stop()
            self.root.destroy()

        station.StationDialog(self.root, self.actor_id, on_saved=saved)

    # ------------------------------------------------------------ trafik kaynağı
    def _apply_traffic(self, cfg: dict) -> str:
        """Trafik kaynağını ayara göre değiştirir. Sorun varsa simülasyonda kalır ve sorunu döner."""
        problem = ""
        if cfg.get("invalid"):
            problem = f"Bilgisayar geneli trafik ayarı okunamadı ({cfg.get('managed_file')}); simülasyon kullanılıyor."
            src = None
        else:
            err = traffic.validate(cfg)
            if err:
                problem = f"Trafik kaynağı ayarı geçersiz: {err} Simülasyon kullanılıyor."
                src = None
            else:
                src = traffic.make_source(cfg)
        self.ops.set_source(src)
        self._traffic_problem = problem
        actor = getattr(self, "actor", None)
        if actor is not None:          # kişinin yaptığı değişiklik (açılışta ayarın okunması kayda yazılmaz)
            self.ops.oplog.write("GÖZETİM", "TRAFIK_KAYNAGI", {
                "source": src.kind if src is not None else "sim",
                "target": src.describe() if src is not None else "", "operator": actor.staff_id})
        if getattr(self, "scope", None) is not None and self.tv is not None:
            self.tv.delete(*self.tv.get_children())
            self.select(None)
            self.scope.draw_dynamic()
            self._refresh_status()
        return problem

    def _traffic_settings(self) -> None:
        if not (self.actor.can("admin.users") or self.actor.can("security.manage")):
            return self.require("security.manage")
        trafficsrc.TrafficSourceDialog(self.root, self.actor_id, self._apply_traffic)

    # ------------------------------------------------------------ uçuş tarifesi
    def _apply_schedule(self, cfg: dict) -> str:
        """Tarife kaynağını ayara göre bağlar. Sorun varsa tarife kapalı kalır ve sorun döner."""
        problem, feed = "", None
        if cfg.get("invalid"):
            problem = f"Bilgisayar geneli tarife ayarı okunamadı ({cfg.get('managed_file')}); tarife kapalı."
        elif cfg.get("source") != "off":
            err = schedule.validate(cfg)
            if err:
                problem = f"Tarife kaynağı ayarı geçersiz: {err} Tarife kapalı."
            else:
                feed = schedule.Feed(cfg).start()
        self.ops.set_schedule(feed)
        self._schedule_problem = problem
        actor = getattr(self, "actor", None)
        if actor is not None:
            self.ops.oplog.write("TARİFE", "TARIFE_KAYNAGI", {
                "source": cfg.get("source") if feed is not None else "off", "target": schedule.target_text(cfg),
                "operator": actor.staff_id})
            if self.scope is not None and self.tv is not None:
                self.tv.delete(*self.tv.get_children())
                self.select(None)
                self.scope.draw_dynamic()
                self._refresh_status()
        return problem

    def schedule_status(self) -> tuple[bool, str]:
        if self._schedule_problem:
            return False, self._schedule_problem
        if self.ops.schedule is None:
            return True, "Tarife kaynağı tanımlı değil"
        return self.ops.schedule.status()

    def schedule_settings(self) -> None:
        if not (self.actor.can("admin.users") or self.actor.can("security.manage")):
            return self.require("security.manage")
        from .schedule import ScheduleSourceDialog
        ScheduleSourceDialog(self.root, self.actor_id, self._schedule_saved)

    def _schedule_saved(self, cfg: dict) -> str:
        problem = self._apply_schedule(cfg)
        page = self.pages.get("schedule")
        if page is not None:
            page.on_show()
        return problem

    def _schedule_events(self) -> None:
        """Kaynaktan gelen iptal / divert: uygulama içi bilgi ve bildirim; diğer değişiklikler tarife sayfasında."""
        feed = self.ops.schedule
        if feed is None:
            return
        big = [c for c in feed.take_events() if c.kind in ("CANCELLED", "DIVERTED")]
        for c in big[:20]:
            self.ops.oplog.write(c.key, "TARIFE", {"değişiklik": c.text, "kaynak": "tarife"})
            notify.post("schedule", f"{c.key}:{c.kind}", c.text, f"{c.text}\nKaynak   : uçuş tarifesi", c.key)
        if big and self.toasts is not None and self.has_permission("schedule.view"):
            self.toasts.show("Uçuş tarifesi", big[0].text + ("." if len(big) == 1 else f" ve {len(big) - 1} uçuş daha."),
                             T.CAUTION, "İptal ve divertler", (("Tarifeyi aç", lambda: self.open_module("schedule")),),
                             timeout_ms=20000)

    def _badges(self) -> None:
        now = time.time()
        item = self.nav.get("schedule")
        if item is not None:
            n = sum(1 for f in self.ops.data.flights if f.schedule is not None and f.status in ("DELAYED", "CANCELLED"))
            ok = self.schedule_status()[0]
            item.set_badge(str(n) if n and ok else "" if ok else "!", T.CAUTION if ok else T.WARNING)
        item = self.nav.get("notifications")
        if item is not None and now - self._last_badge >= BADGE_S:
            self._last_badge = now
            threading.Thread(target=self._count_notifications, daemon=True).start()
            threading.Thread(target=self._count_sms, daemon=True).start()
        if now - self._last_sms_check >= SMS_CHECK_S:
            self._last_sms_check = now
            threading.Thread(target=self._sms_check, daemon=True).start()
        if now - self._last_notam >= NOTAM_SYNC_S:
            self._last_notam = now
            threading.Thread(target=self._notam_sync, daemon=True).start()
        if now - self._last_printer_scan >= PRINTER_SCAN_S:
            self._last_printer_scan = now
            threading.Thread(target=self._scan_printers, daemon=True).start()
        if now - self._last_notify_check >= NOTIFY_CHECK_S:
            self._last_notify_check = now
            notify.post_escalation_check()
        item = self.nav.get("console")
        if item is not None:
            n = len(self.ops.alerts)
            worst = self.ops.sorted_alerts()[0].level if n else None
            item.set_badge(str(n) if n else "", T.LEVEL_COLORS.get(worst, T.CAUTION) if n else T.MUTED)

    def _clock(self) -> None:
        now = datetime.now(timezone.utc)
        if self.lbl_utc is not None and self.lbl_utc.winfo_exists():
            self.lbl_utc.configure(text=f"{now:%H:%M:%S}Z")
        if self.lbl_lt is not None and self.lbl_lt.winfo_exists():
            self.lbl_lt.configure(text=f"Yerel {datetime.now():%H:%M}   {now:%d.%m.%Y}")

    def _refresh_tree(self) -> None:
        tv = self.tv
        flt = self.scope.filter
        shown = [f for f in self.ops.traffic() if flt == "all" or f.kind == flt]
        if self.ops.is_live:
            shown.sort(key=lambda f: (f.plan is None, f.ident))
        ids = {f.ident for f in shown}
        for iid in set(tv.get_children()) - ids:
            tv.delete(iid)
        for i, f in enumerate(shown):
            st = self.ops.state(f.ident)
            alt = st.alt if st else f.altitude
            gs = st.gs_kt if st and st.gs_kt else 0
            phase = STATUS_TEXT.get(f.status) if f.status != "ACTIVE" else (PHASE_TEXT.get(st.phase, st.phase) if st else "—")
            if getattr(f, "live", False):
                typ = type_code(f.model) if f.model else (f.category or "—")
                rt = f"{f.origin}-{f.dest}" if f.plan else (f"A{f.squawk}" if f.squawk else "—")
                fl = f"{int(alt) // 100:03d}" if f.alt_known else "—"
                if f.coasting:
                    phase = f"Son konum {min(f.pos_age, 999):.0f} sn"
            else:
                typ, rt, fl = type_code(f.model), f"{f.origin}-{f.dest}", f"{int(alt) // 100:03d}"
            vals = (f.ident, typ, rt, fl, f"{gs:.0f}" if gs else "—", phase)
            lv = self.ops.worst_level(f.ident)
            dim = (st and st.phase in ("LANDED", "GROUND")) or f.status != "ACTIVE" or getattr(f, "coasting", False)
            tags = (lv,) if lv else (("dim",) if dim else ())
            if tv.exists(f.ident):
                tv.item(f.ident, values=vals, tags=tags)
                if tv.index(f.ident) != i:
                    tv.move(f.ident, "", i)
            else:
                tv.insert("", i, iid=f.ident, values=vals, tags=tags)
        n_alert = sum(1 for f in shown if self.ops.worst_level(f.ident))
        extra = ""
        if self.ops.is_live:
            n_plan = sum(1 for f in shown if f.plan is not None)
            extra = f"  ·  {n_plan} planlı"
        elif self.ops.schedule is not None:
            extra = "  ·  konumlar tahmini"
        self.lbl_count.configure(text=f"{len(shown)} iz{extra}" + (f"  ·  {n_alert} uyarılı" if n_alert else ""))

    def _update_details(self) -> None:
        if not self.det:
            return
        f = self._sel_flight()
        d = self.det
        if not f:
            for v in d.values():
                v.configure(text="—", foreground=T.TEXT)
            for b in (self.btn_edit, self.btn_ops, self.btn_rpt, self.btn_emg):
                b.state(["disabled"])
            return
        live = getattr(f, "live", False)
        has_plan = not live or f.plan is not None
        for b, ok in ((self.btn_edit, self.actor.can("flights.manage") and has_plan),
                      (self.btn_rpt, self.actor.can("flights.manage") and has_plan),
                      (self.btn_ops, has_plan), (self.btn_emg, self.actor.can("safety.view"))):
            b.state(["!disabled"] if ok else ["disabled"])
        if live:
            return self._update_details_live(f)
        if f.schedule is not None:
            return self._update_details_schedule(f)
        ops = self.ops
        st = ops.sim.state.get(f.ident)
        fs = ops.fuel_status.get(f.ident)
        eta = ops.sim.eta_minutes(f.ident)
        adv = next((a for a in sorted(ops.advisories, key=lambda a: ("LOSS", "RA", "TA", "PROXIMATE").index(a.level))
                    if f.ident in (a.a, a.b)), None)
        def put(key, text, color=T.TEXT):
            d[key].configure(text=text, foreground=color)
        put("cs", f"{f.callsign}  ({f.ident})")
        put("ac", f"{type_code(f.model)}  {f.model}")
        put("rt", f"{f.origin} → {f.dest}   {CATEGORIES.get(f.kind, f.kind)}")
        status = STATUS_TEXT.get(f.status, f.status)
        put("st", f"{status} / {PHASE_TEXT.get(st.phase, st.phase)}" if st else status)
        if st:
            vs = st.vs_fpm
            put("lv", f"FL{int(st.alt) // 100:03d}  →  FL{int(st.cruise_alt) // 100:03d}" +
                (f"   RA {('TIRMAN' if st.ra_sense > 0 else 'ALÇAL')}" if st.ra_sense else ""),
                T.WARNING if st.ra_sense else T.TEXT)
            put("spd", f"{st.gs_kt:.0f} kt   {vs:+,.0f} ft/dk".replace(",", "."))
            put("eta", f"{st.remaining_nm:,.0f} NM   {eta:.0f} dk (sim.)".replace(",", ".") if eta is not None
                else f"{st.remaining_nm:,.0f} NM".replace(",", "."))
            put("fuel", f"{st.fob_kg:,.0f} kg   yakılan {st.burned_kg:,.0f} kg".replace(",", "."))
        else:
            for k in ("lv", "spd", "eta", "fuel"):
                put(k, "—")
        if fs:
            put("fs", {"NORMAL": "Normal", "LOW": "Düşük", "MINIMUM_FUEL": "MINIMUM FUEL",
                       "MAYDAY_FUEL": "MAYDAY FUEL"}.get(fs.level, fs.level), T.LEVEL_COLORS.get(fs.level, T.TEXT))
        else:
            put("fs", "—")
        if adv:
            other = adv.b if adv.a == f.ident else adv.a
            put("tr", f"{adv.level}  {other}  {adv.range_nm:.1f} NM  {adv.t_cpa_s:.0f} sn", T.LEVEL_COLORS.get(adv.level, T.TEXT))
        else:
            put("tr", "Çatışma yok", T.OK)
        zw = ops.zone_warn.get(f.ident)
        put("as", zw or "Temiz", T.CAUTION if zw else T.OK)

    def _update_details_schedule(self, f: Flight) -> None:
        """Tarife uçuşu, gözetim verisi yokken: konum ve seviye saatlerden hesaplanan tahmindir."""
        d, st, e = self.det, self.ops.est.get(f.ident), f.schedule
        feed = self.ops.schedule

        def put(key, text, color=T.TEXT):
            d[key].configure(text=text, foreground=color)

        def hm(t):
            return datetime.fromtimestamp(t, feed.tz).strftime("%H:%M") if feed else "—"
        put("cs", f"{f.callsign}  ({f.ident})")
        put("ac", f"{type_code(f.model)}  {f.model}" if f.model else "Tip tarifede yok")
        put("rt", f"{f.origin} → {f.dest}   {CATEGORIES.get(f.kind, f.kind)}")
        late = e.delay(feed.home) if feed else 0
        put("st", STATUS_TEXT.get(f.status, f.status) + (f"   rötar {late} dk" if late >= schedule.DELAY_MIN else ""),
            T.CAUTION if late >= schedule.DELAY_MIN else T.TEXT)
        put("lv", f"FL{int(st.alt) // 100:03d}   tahmini" if st else "—", T.MUTED)
        put("spd", f"{st.gs_kt:.0f} kt   tahmini" if st else "—", T.MUTED)
        put("eta", f"kalkış {hm(e.dep)}   varış {hm(e.arr)}")
        put("fuel", "Tarifede yok", T.MUTED)
        put("fs", "—", T.MUTED)
        put("tr", "Gözetim yok, taranmıyor", T.CAUTION)
        put("as", "Gözetim yok, taranmıyor", T.CAUTION)

    def _update_details_live(self, f) -> None:
        """Gözetim izi: değerler alıcıdan; plan varsa kimlik, tip ve rota plandan. Yakıt bilinmez."""
        d, ops = self.det, self.ops

        def put(key, text, color=T.TEXT):
            d[key].configure(text=text, foreground=color)
        put("cs", f"{f.callsign or '—'}  ({f.ident})   ICAO {f.icao}")
        put("ac", f"{type_code(f.model)}  {f.model}" if f.model else
            (f"Kategori {f.category}   (planı yok)" if f.category else "Tip bilinmiyor   (planı yok)"))
        put("rt", f"{f.origin} → {f.dest}   {CATEGORIES.get(f.kind, f.kind)}" if f.plan else
            "Uçuş planıyla eşleşmedi", T.TEXT if f.plan else T.CAUTION)
        sq = f"SSR {f.squawk}" if f.squawk else "SSR —"
        if f.emergency:
            put("st", f"{sq}   ACİL ({EMERG_TAG.get(f.emergency, 'EMRG')})", T.WARNING)
        else:
            put("st", f"{sq}   {PHASE_TEXT.get(f.phase, f.phase)}")
        put("lv", f"FL{int(f.alt) // 100:03d}   {f.alt:,.0f} ft".replace(",", ".") if f.alt_known else "—")
        put("spd", f"{f.gs_kt:.0f} kt   {f.track:03.0f}°   {f.vs_fpm:+,.0f} ft/dk".replace(",", "."))
        age = f"son konum {f.pos_age:.0f} sn önce"
        put("eta", age, T.CAUTION if f.coasting else T.MUTED)
        put("fuel", "Gözetim verisinde yok", T.MUTED)
        put("fs", "—", T.MUTED)
        adv = next((a for a in sorted(ops.advisories, key=lambda a: ("LOSS", "RA", "TA", "PROXIMATE").index(a.level))
                    if f.ident in (a.a, a.b)), None)
        if adv:
            other = adv.b if adv.a == f.ident else adv.a
            put("tr", f"STCA {adv.level}  {other}  {adv.range_nm:.1f} NM  {adv.t_cpa_s:.0f} sn",
                T.LEVEL_COLORS.get(adv.level, T.TEXT))
        else:
            put("tr", "Son konum: tarama dışı" if f.coasting else "Çatışma yok", T.CAUTION if f.coasting else T.OK)
        zw = ops.zone_warn.get(f.ident)
        put("as", zw or "Temiz", T.CAUTION if zw else T.OK)

    def _refresh_alerts(self) -> None:
        tv = self.alerts_tv
        alerts = self.ops.sorted_alerts()
        keys = {a.key for a in alerts}
        for iid in set(tv.get_children()) - keys:
            tv.delete(iid)
        for i, a in enumerate(alerts):
            vals = (datetime.fromtimestamp(a.since, timezone.utc).strftime("%H:%M:%SZ"), a.title, a.ident, a.text)
            if tv.exists(a.key):
                tv.item(a.key, values=vals, tags=(a.level,))
                if tv.index(a.key) != i:
                    tv.move(a.key, "", i)
            else:
                tv.insert("", i, iid=a.key, values=vals, tags=(a.level,))
        self.nb.tab(0, text=f"Aktif uyarılar ({len(alerts)})" if alerts else "Aktif uyarılar")

    def _refresh_log(self) -> None:
        if self.log_tv is None:
            return
        tv = self.log_tv
        tv.delete(*tv.get_children())
        for rec in reversed(self.ops.oplog.tail(60)):
            tv.insert("", "end", values=describe_record(rec))

    def _refresh_status(self) -> None:
        sb = self.sb
        ms = self.ops.metar_source
        sb["metar"].configure(text=f"METAR: {ms}", style="Status.TLabel" if "/" in ms else "StatusWarn.TLabel")
        ws = self.ops.wind_source
        sb["wind"].configure(text=f"Yüksek irtifa rüzgarı: {ws}",
                             style="Status.TLabel" if ws.startswith("FL") else "StatusWarn.TLabel")
        act = sum(1 for z in ZONES if z.is_active())
        nt = sum(1 for z in ZONES if isinstance(z, notam.NotamZone))
        sb["zones"].configure(text=f"Kısıtlı saha: {act} aktif / {len(ZONES)}" + (f"  (NOTAM {nt})" if nt else ""))
        n = len(self.ops.alerts)
        worst = self.ops.sorted_alerts()[0].level if n else None
        style = "StatusOk.TLabel" if not n else ("StatusBad.TLabel" if worst in ("RA", "LOSS", "MAYDAY_FUEL", "EMERG", "FEED")
                                                 else "StatusWarn.TLabel")
        sb["alerts"].configure(text=f"Uyarı: {n}" if n else "Uyarı yok", style=style)
        self._refresh_src()

    def _on_cursor(self, lat, lon) -> None:
        if lat is None:
            self.sb["cursor"].configure(text="")
        else:
            self.sb["cursor"].configure(text=f"{T.dms(lat, 'NS')}  {T.dms(lon, 'EW')}")

    def _on_view(self) -> None:
        if self.sb and self.scope:
            self.sb["range"].configure(text=f"Menzil {self.scope.range_nm:,.0f} NM".replace(",", "."))




def main() -> None:
    from cockpit_ai.store import load_station_config
    cfg = load_station_config()
    if cfg.get("mode") == "invalid":
        # Yönetilen istasyon ayarı bozuk: yerel moda düşüp verileri sunucudan ayırmak yerine açılmaz.
        root = tk.Tk()
        root.withdraw()
        mb.showerror("GÖKVATAN — istasyon ayarı",
                     f"Bu bilgisayarın istasyon ayarı okunamadı:\n{cfg.get('managed_file', '')}\n\n"
                     "Program, verilerin merkezi sunucudan ayrılmaması için açılmıyor. Bilgi işlem birimine başvurun.")
        root.destroy()
        return
    MainWindow().run()
