"""Ana operasyon konsolu."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime, timezone
from tkinter import ttk
from typing import Optional

from cockpit_ai.permissions import Actor, AuthorizationError, require
from cockpit_ai.ui import AssistantPanel, CockpitAIWindow, CockpitLogin, PinChangeDialog

from .. import __version__
from ..config import APP_DIR, CATEGORIES, IS_WINDOWS, PHASE_TEXT, STATUS_TEXT, ZONES, dirs, type_code
from ..models import Flight, describe_record
from ..ops import OpsEngine
from ..reporting import FlightReport, PrintDispatcher, open_file
from ..sound import AlertTone
from . import dialogs, safety
from . import theme as T
from .scope import Scope

TICK_MS = 500


class MainWindow:
    def __init__(self):
        self.root = tk.Tk()
        T.setup(self.root)
        self.root.title(f"GÖKVATAN {__version__}")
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
        self.report = FlightReport()
        self.printer = PrintDispatcher()
        self.tone = AlertTone()
        self.actor: Optional[Actor] = None
        self.scope: Optional[Scope] = None
        self.selected: Optional[str] = None
        self._last_tick = time.time()
        self._last_snapshot = 0.0
        self._last_static = time.time()
        self._alert_rows: set[str] = set()
        self._tick_job = None
        self._idle = ttk.Frame(self.root)
        self._idle.pack(fill="both", expand=True)
        ttk.Label(self._idle, text=f"GÖKVATAN {__version__}  —  oturum açılmadı", style="Muted.TLabel").place(
            relx=0.5, rely=0.5, anchor="center")
        self.root.bind("<F11>", self._toggle_fullscreen)
        threading.Thread(target=self.ops.load_weather, daemon=True).start()
        self.root.after(80, self._login)

    def run(self) -> None:
        self.root.mainloop()

    # ------------------------------------------------------------ oturum
    def _login(self) -> None:
        CockpitLogin(self.root, self._on_login, self.root.destroy)

    def _on_login(self, actor: Actor) -> None:
        self.actor = actor
        self.ops.operator = actor.staff_id
        self.root.title(f"GÖKVATAN {__version__}  —  {actor.full_name} ({actor.role_label})")
        self._idle.destroy()
        self._build_menu()
        if actor.can("radar.view"):
            self._build_console()
        else:
            self._build_workspace()
        self._tick_job = self.root.after(TICK_MS, self._tick)

    def _logout(self) -> None:
        if not mb.askyesno("Oturumu kapat", "Oturum kapatılsın mı?", parent=self.root):
            return
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
        for w in self.root.winfo_children():
            w.destroy()
        self.root.configure(menu="")
        self.actor, self.scope, self.selected = None, None, None
        self._idle = ttk.Frame(self.root)
        self._idle.pack(fill="both", expand=True)
        self.root.after(50, self._login)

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
            m.add_command(label="Kurum bilgileri…", command=lambda: dialogs.CompanyDialog(self),
                          state="normal" if manage else "disabled")
            m.add_separator()
        m.add_command(label="PIN değiştir…", command=lambda: PinChangeDialog(self.root, _store(), a.staff_id))
        m.add_command(label="Oturumu kapat", command=self._logout)
        m.add_separator()
        m.add_command(label="Çıkış", command=self.root.destroy)
        mbar.add_cascade(label="Dosya", menu=m)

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
            m.add_command(label="Bölgeyi sığdır", accelerator="Home", command=lambda: self.scope.fit_region())
            m.add_command(label="Seçili uçuşu ortala", command=self._center_selected)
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
            if a.can("safety.view"):
                sub = tk.Menu(m, tearoff=False)
                for key, label in (("fuel", "Yakıt planı"), ("metar", "METAR ve pist rüzgarı"), ("divert", "Acil durum / divert"),
                                   ("traffic", "Trafik (STCA / TCAS)"), ("birds", "Kuş çarpma riski"), ("ftl", "Ekip görev süresi")):
                    sub.add_command(label=label, command=lambda k=key: self._open_safety(k))
                m.add_command(label="Emniyet merkezi…", accelerator="F3", command=lambda: self._open_safety("fuel"))
                m.add_cascade(label="Emniyet araçları", menu=sub)
            if a.can("ai.use"):
                m.add_separator()
                m.add_command(label="Operasyon asistanı…", accelerator="F2", command=self._open_assistant)
            mbar.add_cascade(label="Operasyon", menu=m)

        if a.can("admin.users") or a.can("audit.view"):
            m = tk.Menu(mbar, tearoff=False)
            if a.can("admin.users"):
                m.add_command(label="Personel ve erişim yönetimi…", command=self._open_admin)
            if a.can("audit.view") and radar:
                m.add_command(label="Denetim kaydı…", command=self._open_audit)
            mbar.add_cascade(label="Yönetim", menu=m)

        m = tk.Menu(mbar, tearoff=False)
        m.add_command(label="Kısayollar", command=lambda: dialogs.ShortcutsDialog(self))
        m.add_separator()
        m.add_command(label="GÖKVATAN hakkında", command=lambda: dialogs.AboutDialog(self))
        mbar.add_cascade(label="Yardım", menu=m)
        self.root.configure(menu=mbar)

        r = self.root
        if radar:
            r.bind("<Control-n>", lambda _e: self._new_flight() if manage else None)
            r.bind("<Control-e>", lambda _e: self._edit_selected() if manage else None)
            r.bind("<Control-r>", lambda _e: self._report_selected() if manage else None)
            r.bind("<F3>", lambda _e: self._open_safety("fuel") if a.can("safety.view") else None)
            r.bind("<F4>", lambda _e: self._open_operations())
            r.bind("<Home>", lambda _e: self.scope.fit_region())
            r.bind("<Escape>", lambda _e: self._escape())
            r.bind("<plus>", lambda _e: self._zoom(1.25))
            r.bind("<KP_Add>", lambda _e: self._zoom(1.25))
            r.bind("<minus>", lambda _e: self._zoom(0.8))
            r.bind("<KP_Subtract>", lambda _e: self._zoom(0.8))
        if a.can("ai.use"):
            r.bind("<F2>", lambda _e: self._open_assistant())

    # ------------------------------------------------------------ konsol
    def _build_console(self) -> None:
        root = self.root
        self._build_toolbar()
        tk.Frame(root, height=1, bg=T.BORDER).pack(fill="x")
        self._build_statusbar()

        main = ttk.Panedwindow(root, orient="horizontal")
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
        self.tv.holder.pack(fill="both", expand=True)
        self.tv.bind("<<TreeviewSelect>>", self._tree_select)
        self.tv.bind("<Double-1>", lambda _e: self._center_selected())

        # Seçili uçuş
        T.section(left, "Seçili uçuş").pack(fill="x", pady=(10, 4))
        det = ttk.Frame(left)
        det.pack(fill="x")
        self.det: dict[str, ttk.Label] = {}
        rows = [("cs", "Çağrı işareti"), ("ac", "Hava aracı"), ("rt", "Rota"), ("st", "Durum / faz"),
                ("lv", "Seviye"), ("spd", "Yer sürati / dikey"), ("eta", "Kalan / ETA"), ("fuel", "Yakıt (FOB)"),
                ("fs", "Yakıt durumu"), ("tr", "Trafik"), ("as", "Hava sahası")]
        for r, (key, label) in enumerate(rows):
            ttk.Label(det, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=1)
            v = ttk.Label(det, text="—", style="Value.TLabel")
            v.grid(row=r, column=1, sticky="w", pady=1)
            self.det[key] = v
        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=(10, 0))
        manage = self.actor.can("flights.manage")
        self.btn_edit = ttk.Button(btns, text="Planı düzenle", command=self._edit_selected,
                                   state="normal" if manage else "disabled")
        self.btn_ops = ttk.Button(btns, text="Operasyon kaydı", command=self._open_operations)
        self.btn_rpt = ttk.Button(btns, text="Rapor", command=self._report_selected, state="normal" if manage else "disabled")
        self.btn_emg = ttk.Button(btns, text="Acil durum / divert", style="Danger.TButton",
                                  command=lambda: self._open_safety("divert", self._sel_flight()),
                                  state="normal" if self.actor.can("safety.view") else "disabled")
        self.btn_edit.grid(row=0, column=0, sticky="ew", padx=(0, 3), pady=2)
        self.btn_ops.grid(row=0, column=1, sticky="ew", padx=(3, 0), pady=2)
        self.btn_rpt.grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=2)
        self.btn_emg.grid(row=1, column=1, sticky="ew", padx=(3, 0), pady=2)
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)

        # Scope + uyarılar
        scope_holder = ttk.Frame(center)
        self.scope = Scope(scope_holder, self.ops, on_select=self.select, on_cursor=self._on_cursor,
                           on_context=self._context_menu, on_view=self._on_view)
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

    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self.root, style="Panel.TFrame", padding=(10, 5))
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
        if self.actor.can("safety.view"):
            ttk.Button(bar, text="Emniyet merkezi", style="Tool.TButton",
                       command=lambda: self._open_safety("fuel")).pack(side="left")
        if self.actor.can("ai.use"):
            ttk.Button(bar, text="Asistan", style="Tool.TButton", command=self._open_assistant).pack(side="left")

        ttk.Label(bar, text=f"{self.actor.staff_id}  {self.actor.full_name}  ·  {self.actor.role_label}",
                  style="PanelMuted.TLabel").pack(side="right", padx=(16, 0))
        self.lbl_lt = ttk.Label(bar, text="", style="PanelMuted.TLabel", font=T.FONTS["mono"])
        self.lbl_lt.pack(side="right", padx=(12, 0))
        self.lbl_utc = ttk.Label(bar, text="", style="Clock.TLabel")
        self.lbl_utc.pack(side="right")

    def _build_statusbar(self) -> None:
        tk.Frame(self.root, height=1, bg=T.BORDER).pack(side="bottom", fill="x")
        bar = ttk.Frame(self.root, style="Panel.TFrame")
        bar.pack(side="bottom", fill="x")
        tk.Frame(self.root, height=1, bg=T.BORDER).pack(side="bottom", fill="x")
        self.sb: dict[str, ttk.Label] = {}
        for key in ("src", "metar", "wind", "zones", "alerts"):
            lbl = ttk.Label(bar, text="", style="Status.TLabel")
            lbl.pack(side="left")
            ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", pady=3)
            self.sb[key] = lbl
        for key in ("range", "cursor"):
            lbl = ttk.Label(bar, text="", style="Status.TLabel", font=T.FONTS["mono_s"])
            lbl.pack(side="right")
            self.sb[key] = lbl
        self.sb["src"].configure(text=f"Trafik kaynağı: simülasyon ×{self.ops.sim.time_scale:.0f}")

    # ------------------------------------------------------------ rol çalışma alanı
    def _build_workspace(self) -> None:
        a = self.actor
        head = ttk.Frame(self.root, style="Panel.TFrame", padding=(14, 8))
        head.pack(fill="x")
        title = {"technical": "Teknik operasyon", "ground": "Yer hizmetleri operasyonu",
                 "cybersecurity": "Bilgi güvenliği operasyonu"}.get(a.role, a.role_label)
        ttk.Label(head, text=title, style="PanelTitle.TLabel").pack(side="left")
        ttk.Label(head, text=f"{a.staff_id}  {a.full_name}  ·  {a.role_label}", style="PanelMuted.TLabel").pack(side="right")
        self.lbl_utc = ttk.Label(head, text="", style="Clock.TLabel")
        self.lbl_utc.pack(side="right", padx=16)
        self.lbl_lt = None
        tk.Frame(self.root, height=1, bg=T.BORDER).pack(fill="x")
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        if a.can("maintenance.view"):
            nb.add(safety.EngineTool(nb, self), text="Motor durum izleme")
        if a.can("ground.ops"):
            nb.add(safety.PassengerRightsTool(nb, self), text="Yolcu hakları")
        if a.can("audit.view"):
            nb.add(safety.AuditTool(nb, self), text="Denetim kaydı")
        if a.can("ai.use"):
            nb.add(AssistantPanel(nb, a, self.cockpit_context), text="Operasyon asistanı")

    # ------------------------------------------------------------ seçim
    def _sel_flight(self) -> Optional[Flight]:
        return self.ops.data.get(self.selected) if self.selected else None

    def select(self, ident: Optional[str]) -> None:
        self.selected = ident
        if self.scope and self.scope.selected != ident:
            self.scope.selected = ident
            self.scope.draw_dynamic()
        if hasattr(self, "tv"):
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
            if a:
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
        f = self.ops.data.get(ident)
        if not f:
            return
        manage = "normal" if self.actor.can("flights.manage") else "disabled"
        m = tk.Menu(self.root, tearoff=False)
        m.add_command(label=f"{f.ident}  {f.callsign}", state="disabled")
        m.add_separator()
        m.add_command(label="Ortala", command=self._center_selected)
        m.add_command(label="Planı düzenle…", command=self._edit_selected, state=manage)
        m.add_command(label="Operasyon kaydı…", command=self._open_operations)
        m.add_command(label="Rapor oluştur", command=self._report_selected, state=manage)
        if self.actor.can("safety.view"):
            m.add_separator()
            m.add_command(label="Yakıt durumu…", command=lambda: self._open_safety("fuel"))
            m.add_command(label="Acil durum / divert…", command=lambda: self._open_safety("divert", f))
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    # ------------------------------------------------------------ işlemler
    def on_data_changed(self) -> None:
        if self.scope:
            self.scope.draw_dynamic()
            self._refresh_tree()
            self._refresh_log()

    def _new_flight(self) -> None:
        if self.require("flights.manage"):
            dialogs.FlightPlanDialog(self, None, on_saved=lambda f: (self.on_data_changed(), self.select(f.ident)))

    def _edit_selected(self) -> None:
        f = self._sel_flight()
        if not f:
            mb.showinfo("Uçuş seçilmedi", "Önce trafik listesinden veya haritadan bir uçuş seçin.", parent=self.root)
            return
        if self.require("flights.manage"):
            dialogs.FlightPlanDialog(self, f, on_saved=lambda _f: self.on_data_changed())

    def _delete_selected(self) -> None:
        f = self._sel_flight()
        if not f or not self.require("flights.manage"):
            return
        if not mb.askyesno("Uçuşu kaldır", f"{f.ident} ({f.callsign}) kaldırılsın mı?\n\n"
                           "Kaldırmadan önce kapanış raporu oluşturulacak.", parent=self.root):
            return
        self.make_report(f, {"report_title": "Uçuş Kapanış Raporu", "resolution": "Uçuş kaydı sistemden kaldırıldı"},
                         auto_print=False, ask_open=False)
        self.ops.data.remove(f.ident)
        self.ops.sim.state.pop(f.ident, None)
        self.ops.oplog.write(f.ident, "UCUS_KALDIRILDI", {"operator": self.actor_id})
        if self.tv.exists(f.ident):
            self.tv.delete(f.ident)
        self.select(None)
        self.on_data_changed()

    def _report_selected(self) -> None:
        f = self._sel_flight()
        if not f:
            mb.showinfo("Uçuş seçilmedi", "Rapor için bir uçuş seçin.", parent=self.root)
            return
        if self.require("flights.manage"):
            self.make_report(f, None, auto_print=False)

    def make_report(self, f: Flight, operation: Optional[dict], auto_print: bool = False, parent=None,
                    ask_open: bool = True):
        parent = parent or self.root
        try:
            p = self.report.make(f, self.ops.data.get_model(f.model), self.ops.data.company, operation,
                                 self.ops.sim.state.get(f.ident), operator=f"{self.actor_id} {self.actor.full_name}")
        except Exception as ex:
            self.ops.oplog.write(f.ident, "RAPOR_HATASI", {"error": str(ex)})
            mb.showerror("Rapor oluşturulamadı", str(ex), parent=parent)
            return None
        f.last_report = str(p)
        self.ops.data.update(f)
        self.ops.oplog.write(f.ident, "RAPOR", {"pdf": p.name, "operator": self.actor_id,
                                               "operation": (operation or {}).get("report_title", "")})
        msg = f"Rapor kaydedildi:\n{p}"
        if auto_print:
            ok, pmsg = self.printer.print_pdf(p, f.ident)
            self.ops.oplog.write(f.ident, "YAZDIRMA", {"ok": ok, "pdf": p.name})
            msg += "\n\nYazıcıya gönderildi." if ok else f"\n\nYazıcıya gönderilemedi: {pmsg}"
        self._refresh_log()
        if ask_open and mb.askyesno("Rapor", msg + "\n\nRapor açılsın mı?", parent=parent):
            open_file(p)
        return p

    def _open_operations(self) -> None:
        dialogs.OperationsWindow(self, self._sel_flight())

    def _open_safety(self, tab: str, flight: Optional[Flight] = None) -> None:
        if self.require("safety.view"):
            safety.SafetyCenter(self, tab, flight)

    def _open_assistant(self) -> None:
        if self.require("ai.use"):
            CockpitAIWindow(self.root, self.actor, self.cockpit_context)

    def _open_audit(self) -> None:
        d = T.Dialog(self.root, "Denetim kaydı", "Hash zincirli, değiştirilemez erişim kaydı.", size="1000x620")
        safety.AuditTool(d.body, self).pack(fill="both", expand=True)
        d.add_button("Kapat", d.close)
        d.show()

    def _open_admin(self) -> None:
        try:
            subprocess.Popen([sys.executable, str(APP_DIR / "admin_app.py")], cwd=str(APP_DIR))
        except OSError as ex:
            mb.showerror("Başlatılamadı", str(ex), parent=self.root)

    def _toggle_fullscreen(self, _e=None) -> None:
        self.root.attributes("-fullscreen", not bool(self.root.attributes("-fullscreen")))

    # ------------------------------------------------------------ periyodik
    def _tick(self) -> None:
        now = time.time()
        dt = min(max(now - self._last_tick, 0.0), 2.0)
        self._last_tick = now
        try:
            self._clock()
            if self.scope is not None:
                new = self.ops.step(dt, now)
                if new:
                    worst = new[0].level
                    self.tone.play("warning" if worst in ("RA", "LOSS", "MAYDAY_FUEL") else "caution")
                    self.ops.oplog.write(new[0].ident, "UYARI", {"level": worst, "text": new[0].text})
                if now - self._last_static > 60:
                    self._last_static = now
                    self.scope.draw_static()
                if not self.scope._drag:
                    self.scope.draw_dynamic()
                self._refresh_tree()
                self._update_details()
                self._refresh_alerts()
                self._refresh_status()
            if now - self._last_snapshot >= 2.0:
                self._last_snapshot = now
                self.ops.write_snapshot()
                if self.scope is not None:
                    self._refresh_log()
        finally:
            self._tick_job = self.root.after(TICK_MS, self._tick)

    def _clock(self) -> None:
        now = datetime.now(timezone.utc)
        if self.lbl_utc is not None and self.lbl_utc.winfo_exists():
            self.lbl_utc.configure(text=f"{now:%H:%M:%S}Z")
        if self.lbl_lt is not None and self.lbl_lt.winfo_exists():
            self.lbl_lt.configure(text=f"Yerel {datetime.now():%H:%M}   {now:%d.%m.%Y}")

    def _refresh_tree(self) -> None:
        tv = self.tv
        flt = self.scope.filter
        shown = [f for f in self.ops.data.flights if flt == "all" or f.kind == flt]
        ids = {f.ident for f in shown}
        for iid in set(tv.get_children()) - ids:
            tv.delete(iid)
        for i, f in enumerate(shown):
            st = self.ops.sim.state.get(f.ident)
            alt = st.alt if st else f.altitude
            gs = st.gs_kt if st and st.gs_kt else 0
            phase = STATUS_TEXT.get(f.status) if f.status != "ACTIVE" else (PHASE_TEXT.get(st.phase, st.phase) if st else "—")
            vals = (f.ident, type_code(f.model), f"{f.origin}-{f.dest}", f"{int(alt) // 100:03d}",
                    f"{gs:.0f}" if gs else "—", phase)
            lv = self.ops.worst_level(f.ident)
            tags = (lv,) if lv else (("dim",) if (st and st.phase == "LANDED") or f.status != "ACTIVE" else ())
            if tv.exists(f.ident):
                tv.item(f.ident, values=vals, tags=tags)
                if tv.index(f.ident) != i:
                    tv.move(f.ident, "", i)
            else:
                tv.insert("", i, iid=f.ident, values=vals, tags=tags)
        n_alert = sum(1 for f in shown if self.ops.worst_level(f.ident))
        self.lbl_count.configure(text=f"{len(shown)} iz" + (f"  ·  {n_alert} uyarılı" if n_alert else ""))

    def _update_details(self) -> None:
        if not hasattr(self, "det"):
            return
        f = self._sel_flight()
        d = self.det
        if not f:
            for v in d.values():
                v.configure(text="—", foreground=T.TEXT)
            for b in (self.btn_edit, self.btn_ops, self.btn_rpt, self.btn_emg):
                b.state(["disabled"])
            return
        if self.actor.can("flights.manage"):
            self.btn_edit.state(["!disabled"])
            self.btn_rpt.state(["!disabled"])
        self.btn_ops.state(["!disabled"])
        if self.actor.can("safety.view"):
            self.btn_emg.state(["!disabled"])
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
        if not hasattr(self, "log_tv"):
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
        sb["zones"].configure(text=f"Kısıtlı saha: {act} aktif / {len(ZONES)}")
        n = len(self.ops.alerts)
        worst = self.ops.sorted_alerts()[0].level if n else None
        style = "StatusOk.TLabel" if not n else ("StatusBad.TLabel" if worst in ("RA", "LOSS", "MAYDAY_FUEL") else "StatusWarn.TLabel")
        sb["alerts"].configure(text=f"Uyarı: {n}" if n else "Uyarı yok", style=style)

    def _on_cursor(self, lat, lon) -> None:
        if lat is None:
            self.sb["cursor"].configure(text="")
        else:
            self.sb["cursor"].configure(text=f"{T.dms(lat, 'NS')}  {T.dms(lon, 'EW')}")

    def _on_view(self) -> None:
        if hasattr(self, "sb") and self.scope:
            self.sb["range"].configure(text=f"Menzil {self.scope.range_nm:,.0f} NM".replace(",", "."))


def _store():
    from cockpit_ai.accounts import AccountStore
    return AccountStore()


def main() -> None:
    MainWindow().run()
