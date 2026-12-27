"""Kayıt merkezi: personel girişleri, acil durum, görüşme, operasyon, asistan ve denetim kayıtları.

Her sekme ilgili izne bağlıdır; Sistem Yöneticisi tüm sekmeleri görür.
Dışa aktarımlar denetim kaydına yazılır.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime, timedelta
from tkinter import ttk
from typing import Optional

from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CHANNELS, DIRECTIONS, PRIORITIES, CommsError, CommsLog
from cockpit_ai.permissions import role_label
from cockpit_ai.sessions import REASON_TEXT

from ..models import describe_record, is_emergency
from . import safety
from . import theme as T

PERIODS = [("Son 24 saat", 1), ("Son 7 gün", 7), ("Son 30 gün", 30), ("Tümü", 0)]

LOGIN_EVENTS = {
    "LOGIN_OK": "Giriş", "LOGIN_FAIL": "Başarısız giriş", "ACCOUNT_LOCKED": "Hesap kilitlendi", "LOGOUT": "Çıkış",
    "SESSION_REVOKED": "Oturum sonlandırıldı", "SESSION_LOCK": "Ekran kilitlendi", "SESSION_UNLOCK": "Kilit açıldı",
    "PIN_EXPIRED": "PIN süresi doldu",
}
FAIL_REASON = {"unknown": "Kayıtsız sicil numarası", "disabled": "Hesap pasif", "locked": "Hesap kilitliyken deneme",
               "pin": "Hatalı PIN", "workstation": "Yetkisiz istasyon"}


def _parse(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None


class _RecordTab(ttk.Frame):
    """Ortak filtre çubuğu + tablo + dışa aktarma."""
    name = "kayit"
    columns: list = []

    def __init__(self, parent, app):
        super().__init__(parent, padding=(10, 10))
        self.app = app
        self.bar = ttk.Frame(self)
        self.bar.pack(fill="x", pady=(0, 8))
        ttk.Label(self.bar, text="Dönem", style="Muted.TLabel").pack(side="left")
        self.period = ttk.Combobox(self.bar, state="readonly", width=12, values=[p[0] for p in PERIODS])
        self.period.current(self.default_period)
        self.period.pack(side="left", padx=(6, 14))
        self.period.bind("<<ComboboxSelected>>", lambda _e: self.load())
        self.build_filters(self.bar)
        ttk.Label(self.bar, text="Ara", style="Muted.TLabel").pack(side="left")
        self.q = tk.StringVar()
        ttk.Entry(self.bar, textvariable=self.q, width=self.search_width).pack(side="left", padx=(6, 0))
        self.q.trace_add("write", lambda *_: self.load())
        ttk.Button(self.bar, text="Dışa aktar (CSV)", command=self.export).pack(side="right")
        ttk.Button(self.bar, text="Yenile", command=self.load).pack(side="right", padx=(0, 6))
        self.summary = ttk.Label(self, text="", style="Muted.TLabel")
        self.summary.pack(anchor="w", pady=(0, 6))
        self.tv = T.tree(self, self.columns, 16)
        self.tv.holder.pack(fill="both", expand=True)
        self.build_below()
        self.load()

    default_period = 1
    search_width = 18

    def build_filters(self, bar) -> None:
        pass

    def build_below(self) -> None:
        pass

    def since(self) -> Optional[datetime]:
        days = PERIODS[self.period.current()][1]
        return datetime.now() - timedelta(days=days) if days else None

    def rows(self) -> list[tuple]:
        """[(değerler, etiket[, nesne])] — en yeni üstte."""
        return []

    def load(self) -> None:
        tv = self.tv
        tv.delete(*tv.get_children())
        q = self.q.get().strip().lower()
        n = 0
        self.objs = {}
        for item in self.rows():
            vals, tag = item[0], item[1]
            if q and not any(q in str(v).lower() for v in vals):
                continue
            iid = tv.insert("", "end", values=vals, tags=(tag,) if tag else ())
            if len(item) > 2:
                self.objs[iid] = item[2]
            n += 1
        self.after_load(n)

    def after_load(self, n: int) -> None:
        pass

    def export(self) -> None:
        def done(path, n):
            AuditLog().write(self.app.actor_id, "RECORDS_EXPORT", {"kayit": self.name, "satir": n})
            mb.showinfo("Dışa aktarıldı", f"{n} satır kaydedildi:\n{path}", parent=self)
        T.export_tree(self.tv, self, f"{self.name}_{datetime.now():%Y%m%d_%H%M}.csv", done)


# ---------------------------------------------------------------- personel girişleri
class LoginsTab(_RecordTab):
    name = "personel_girisleri"
    columns = [("ts", "Zaman", 150, "w"), ("sid", "Sicil", 70, "w"), ("ad", "Ad soyad", 170, "w"),
               ("ev", "Olay", 140, "w"), ("host", "İstasyon", 130, "w"), ("d", "Ayrıntı", 380, "w")]
    TYPES = [("Tüm olaylar", None), ("Başarılı giriş", {"LOGIN_OK"}), ("Başarısız giriş", {"LOGIN_FAIL", "ACCOUNT_LOCKED"}),
             ("Çıkış ve sonlandırma", {"LOGOUT", "SESSION_REVOKED"}), ("Ekran kilidi", {"SESSION_LOCK", "SESSION_UNLOCK"})]

    def build_filters(self, bar) -> None:
        ttk.Label(bar, text="Olay", style="Muted.TLabel").pack(side="left")
        self.kind = ttk.Combobox(bar, state="readonly", width=20, values=[t[0] for t in self.TYPES])
        self.kind.current(0)
        self.kind.pack(side="left", padx=(6, 14))
        self.kind.bind("<<ComboboxSelected>>", lambda _e: self.load())

    def rows(self):
        store = AccountStore()
        names = {a.staff_id: a.full_name for a in store.list()}
        since = self.since()
        want = self.TYPES[self.kind.current()][1]
        self.stats = {"ok": 0, "fail": 0, "lock": 0}
        out = []
        for r in reversed(AuditLog().read()):
            ev = r.get("event", "")
            if ev not in LOGIN_EVENTS:
                continue
            t = _parse(r.get("ts", ""))
            if since and (t is None or t < since):
                continue
            d = r.get("details") or {}
            sid = r.get("actor", "")
            if ev == "LOGIN_OK":
                self.stats["ok"] += 1
                det, tag = f"Rol: {role_label(d.get('role', ''))}", ""
            elif ev == "LOGIN_FAIL":
                self.stats["fail"] += 1
                det = FAIL_REASON.get(d.get("reason"), d.get("reason", ""))
                if d.get("attempt"):
                    det += f" ({d['attempt']}. deneme)"
                if d.get("purpose") == "unlock":
                    det += " — ekran kilidi"
                tag = "TA"
            elif ev == "ACCOUNT_LOCKED":
                self.stats["lock"] += 1
                det, tag = f"{int(d.get('seconds', 0)) // 60} dk kilit", "RA"
            elif ev == "LOGOUT":
                det = f"{REASON_TEXT.get(d.get('reason'), d.get('reason', ''))} — oturum {d.get('minutes', 0)} dk"
                tag = "RA" if d.get("reason") in ("revoked", "account_locked") else ""
            elif ev == "SESSION_REVOKED":
                det, tag = f"{sid} tarafından: {d.get('reason', '')}", "TA"
                sid = d.get("staff_id", sid)
            elif ev == "SESSION_LOCK":
                det, tag = "İşlem yapılmadığı için" if d.get("reason") == "idle" else "Kullanıcı kilitledi", "dim"
            else:
                det, tag = ", ".join(f"{k}: {v}" for k, v in d.items() if k != "host"), "dim"
            if want and ev not in want:
                continue
            out.append(((r.get("ts", "").replace("T", " "), sid, names.get(sid, "— kayıtsız —"), LOGIN_EVENTS[ev],
                         d.get("host", ""), det), tag))
        return out

    def after_load(self, n: int) -> None:
        s = self.stats
        self.summary.configure(text=f"{PERIODS[self.period.current()][0]}:  {s['ok']} başarılı giriş   ·   "
                                    f"{s['fail']} başarısız deneme   ·   {s['lock']} hesap kilitleme   ·   {n} satır gösteriliyor")


# ---------------------------------------------------------------- acil durum
class EmergencyTab(_RecordTab):
    name = "acil_durum_kayitlari"
    default_period = 2
    columns = [("ts", "Zaman", 140, "w"), ("id", "Uçuş", 90, "w"), ("tur", "Tür", 150, "w"),
               ("d", "Ayrıntı", 520, "w"), ("src", "Kaynak", 120, "w")]
    TYPES = [("Tümü", None), ("Acil durum bildirimi", "ACIL_DURUM"), ("Divert", "DIVERT"), ("TCAS RA", "TCAS_RA"),
             ("Yakıt / ayrım uyarısı", "UYARI"), ("Acil öncelikli görüşme", "GORUSME")]

    def build_filters(self, bar) -> None:
        ttk.Label(bar, text="Tür", style="Muted.TLabel").pack(side="left")
        self.kind = ttk.Combobox(bar, state="readonly", width=22, values=[t[0] for t in self.TYPES])
        self.kind.current(0)
        self.kind.pack(side="left", padx=(6, 14))
        self.kind.bind("<<ComboboxSelected>>", lambda _e: self.load())
        if self.app.has_permission("sms.report"):
            ttk.Button(bar, text="Emniyet bildirimi oluştur…", command=self.to_sms).pack(side="right", padx=(6, 0))

    SMS_CATEGORY = (("TCAS", "TCAS RA"), ("Ayrım", "Ayrım kaybı / hava sahası ihlali"),
                    ("FUEL", "Yakıt (yakıt acil durumu, ikmal)"), ("Yakıt", "Yakıt (yakıt acil durumu, ikmal)"),
                    ("görüşme", "İletişim / telsiz"), ("Divert", "Diğer"))

    def to_sms(self) -> None:
        """Seçili acil durum kaydından ön doldurulmuş emniyet olay bildirimi."""
        sel = self.tv.selection()
        if not sel:
            mb.showinfo("Emniyet bildirimi", "Önce bir acil durum kaydı seçin.", parent=self)
            return
        ts, fid, label, det, _src = self.tv.item(sel[0], "values")
        cat = next((c for key, c in self.SMS_CATEGORY if key.lower() in str(label).lower()), "Diğer")
        flight = "" if fid in ("—", "-") else fid
        self.app.open_module("sms", "report")
        page = self.app.pages.get("sms")
        if page is not None and hasattr(page, "prefill"):
            page.prefill(cat, flight, f"{label} — {flight}".strip(" —")[:120],
                         f"Kaynak kayıt: {label} ({ts})\n{det}\n\n", when=str(ts))

    def rows(self):
        since = self.since()
        want = self.TYPES[self.kind.current()][1]
        items = []
        if self.app.ops is not None:
            for rec in self.app.ops.oplog.tail(0):
                if not is_emergency(rec):
                    continue
                t = _parse(rec.get("timestamp", ""))
                if since and (t is None or t < since):
                    continue
                act = rec.get("action")
                if want and act != want:
                    continue
                ts, fid, label, det = describe_record(rec)
                lv = (rec.get("details") or {}).get("level")
                if act == "UYARI":
                    label = {"MAYDAY_FUEL": "MAYDAY FUEL", "MINIMUM_FUEL": "MINIMUM FUEL", "LOSS": "Ayrım kaybı",
                             "RA": "TCAS RA uyarısı"}.get(lv, label)
                tag = "MINIMUM_FUEL" if lv == "MINIMUM_FUEL" else ("RA" if act != "DIVERT" else "TA")
                op = (rec.get("details") or {}).get("operator", "")
                items.append((rec.get("timestamp", ""), (ts, fid, label, det, f"Operasyon {op}".strip()), tag))
        if self.app.has_permission("comms.log") and want in (None, "GORUSME"):
            for r in CommsLog().entries(self.app.actor):
                d = r.get("details") or {}
                if d.get("priority") != "Acil":
                    continue
                t = _parse(r.get("ts", ""))
                if since and (t is None or t < since):
                    continue
                items.append((r.get("ts", ""), (r.get("ts", "").replace("T", " "), d.get("flight", "") or "—",
                                                "Acil görüşme", f"{d.get('channel')} · {d.get('party')}: {d.get('subject')}",
                                                f"Görüşme {r.get('actor', '')}"), "RA"))
        items.sort(key=lambda x: x[0], reverse=True)
        return [(vals, tag) for _ts, vals, tag in items]

    def after_load(self, n: int) -> None:
        self.summary.configure(text=f"{PERIODS[self.period.current()][0]}: {n} acil durum kaydı. Kaynaklar: acil durum "
                                    "bildirimleri, divert kararları, TCAS RA, yakıt acil durumları ve acil öncelikli görüşmeler.")


# ---------------------------------------------------------------- görüşme kayıtları
class CommsEntryDialog(T.Dialog):
    def __init__(self, app, on_saved, flight: str = ""):
        super().__init__(app.root, "Yeni görüşme kaydı",
                         "Kayıt zamanı ve kaydeden personel otomatik eklenir. Kayıtlar hash zinciriyle korunur; "
                         "sonradan değiştirilemez veya silinemez.", modal=True, size="620x520")
        self.app, self.on_saved = app, on_saved
        b = self.body
        b.columnconfigure(1, weight=1)
        b.columnconfigure(3, weight=1)
        self.channel = ttk.Combobox(b, state="readonly", values=CHANNELS, width=18)
        self.channel.current(0)
        self.direction = ttk.Combobox(b, state="readonly", values=DIRECTIONS, width=18)
        self.direction.current(0)
        self.priority = ttk.Combobox(b, state="readonly", values=PRIORITIES, width=18)
        self.priority.current(0)
        idents = [f.ident for f in app.ops.data.flights] if app.ops is not None and app.has_permission("radar.view") else []
        self.flight = ttk.Combobox(b, values=idents, width=18)
        self.flight.set(flight)
        self.party = ttk.Entry(b)
        self.subject = ttk.Entry(b)
        rows = [("Kanal", self.channel, "Yön", self.direction), ("Öncelik", self.priority, "Uçuş (ops.)", self.flight)]
        for r, (l1, w1, l2, w2) in enumerate(rows):
            ttk.Label(b, text=l1, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            w1.grid(row=r, column=1, sticky="ew", pady=3)
            ttk.Label(b, text=l2, style="Muted.TLabel").grid(row=r, column=2, sticky="w", padx=(16, 10), pady=3)
            w2.grid(row=r, column=3, sticky="ew", pady=3)
        ttk.Label(b, text="Karşı taraf", style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=3)
        self.party.grid(row=2, column=1, columnspan=3, sticky="ew", pady=3)
        ttk.Label(b, text="Konu", style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=3)
        self.subject.grid(row=3, column=1, columnspan=3, sticky="ew", pady=3)
        ttk.Label(b, text="Görüşme özeti", style="Muted.TLabel").grid(row=4, column=0, sticky="nw", pady=3)
        self.summary = T.text_box(b, height=10)
        self.summary.grid(row=4, column=1, columnspan=3, sticky="nsew", pady=3)
        b.rowconfigure(4, weight=1)
        self.msg = ttk.Label(b, text="", foreground=T.WARNING)
        self.msg.grid(row=5, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(self.buttons, text=f"Kaydeden: {app.actor.staff_id} {app.actor.full_name}",
                  style="PanelMuted.TLabel").pack(side="left")
        self.add_button("İptal", self.close)
        self.add_button("Kaydet", self._save, "primary")
        self.show()
        self.party.focus_set()

    def _save(self) -> None:
        try:
            CommsLog().record(self.app.actor, self.channel.get(), self.direction.get(), self.party.get(),
                              self.subject.get(), self.summary.get("1.0", "end"), self.flight.get(), self.priority.get())
        except CommsError as ex:
            self.msg.configure(text=str(ex))
            return
        self.close()
        self.on_saved()


class CommsTab(_RecordTab):
    name = "gorusme_kayitlari"
    default_period = 1
    search_width = 12
    columns = [("ts", "Zaman", 150, "w"), ("ch", "Kanal", 110, "w"), ("dir", "Yön", 130, "w"),
               ("party", "Karşı taraf", 150, "w"), ("id", "Uçuş", 70, "w"), ("sub", "Konu", 240, "w"),
               ("pr", "Öncelik", 80, "w"), ("by", "Kaydeden", 150, "w")]

    def build_filters(self, bar) -> None:
        ttk.Button(bar, text="Yeni görüşme kaydı…", style="Primary.TButton",
                   command=lambda: CommsEntryDialog(self.app, self.load)).pack(side="left", padx=(0, 14))
        self.own = tk.BooleanVar(value=False)
        if self.app.has_permission("records.comms"):
            ttk.Checkbutton(bar, text="Yalnızca benim kayıtlarım", variable=self.own,
                            command=self.load).pack(side="left", padx=(0, 14))
        ttk.Label(bar, text="Kanal", style="Muted.TLabel").pack(side="left")
        self.channel = ttk.Combobox(bar, state="readonly", width=14, values=("Tümü",) + CHANNELS)
        self.channel.current(0)
        self.channel.pack(side="left", padx=(6, 14))
        self.channel.bind("<<ComboboxSelected>>", lambda _e: self.load())

    def build_below(self) -> None:
        self.tv.configure(height=12)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self._detail())
        T.section(self, "Görüşme özeti").pack(fill="x", pady=(10, 4))
        self.detail = T.text_box(self, height=6)
        self.detail.pack(fill="x")
        self.detail.configure(state="disabled")
        self.chain = ttk.Label(self, text="", style="Muted.TLabel")
        self.chain.pack(anchor="w", pady=(6, 0))

    def rows(self):
        log = CommsLog()
        since = self.since()
        ch = self.channel.current()
        out = []
        for r in reversed(log.entries(self.app.actor, only_own=self.own.get())):
            t = _parse(r.get("ts", ""))
            if since and (t is None or t < since):
                continue
            d = r.get("details") or {}
            if ch > 0 and d.get("channel") != CHANNELS[ch - 1]:
                continue
            tag = {"Acil": "RA", "Öncelikli": "TA"}.get(d.get("priority"), "")
            vals = (r.get("ts", "").replace("T", " "), d.get("channel"), d.get("direction"), d.get("party"),
                    d.get("flight") or "—", d.get("subject"), d.get("priority"), f"{r.get('actor')} {d.get('name', '')}")
            out.append((vals, tag, r))
        self._chain = log.verify()
        return out

    def _detail(self) -> None:
        s = self.tv.selection()
        r = self.objs.get(s[0]) if s else None
        lines = []
        if r:
            d = r["details"]
            lines = [(f"{d['subject']}", "h"),
                     (f"{r['ts'].replace('T', ' ')}  ·  {d['channel']}  ·  {d['direction']}  ·  {d['party']}"
                      f"{'  ·  ' + d['flight'] if d.get('flight') else ''}  ·  {d['priority']}", "muted"),
                     "", d["summary"], "",
                     (f"Kaydeden {r['actor']} {d.get('name', '')} ({role_label(d.get('role', ''))})   ·   "
                      f"kayıt özeti {r['hash'][:16]}", "muted")]
        T.write_lines(self.detail, lines)

    def after_load(self, n: int) -> None:
        scope = "tüm personel" if self.app.has_permission("records.comms") and not self.own.get() else "yalnızca kendi kayıtlarınız"
        self.summary.configure(text=f"{PERIODS[self.period.current()][0]}: {n} görüşme kaydı ({scope}).")
        ok, bad, total = self._chain
        self.chain.configure(text=("Görüşme kaydı hash zinciri BÜTÜN" if ok else
                                   f"Görüşme kaydı hash zinciri KIRIK — ilk bozuk kayıt #{bad}") + f"   ·   toplam {total} kayıt",
                             foreground=T.OK if ok else T.WARNING)
        if hasattr(self, "detail"):
            self._detail()


# ---------------------------------------------------------------- operasyon kaydı
class OpsLogTab(_RecordTab):
    name = "operasyon_kaydi"
    columns = [("ts", "Zaman", 140, "w"), ("id", "Uçuş", 90, "w"), ("a", "İşlem", 140, "w"), ("d", "Ayrıntı", 640, "w")]

    def rows(self):
        since = self.since()
        out = []
        if self.app.ops is None:
            return out
        for rec in reversed(self.app.ops.oplog.tail(0)):
            t = _parse(rec.get("timestamp", ""))
            if since and (t is None or t < since):
                continue
            tag = "RA" if is_emergency(rec) else ""
            out.append((describe_record(rec), tag))
        return out

    def after_load(self, n: int) -> None:
        self.summary.configure(text=f"{PERIODS[self.period.current()][0]}: {n} operasyon olayı.")


# ---------------------------------------------------------------- asistan sorguları
class AiTab(_RecordTab):
    name = "asistan_sorgulari"
    default_period = 2
    columns = [("ts", "Zaman", 140, "w"), ("sid", "Sicil", 80, "w"), ("ad", "Ad soyad", 180, "w"),
               ("rol", "Rol", 180, "w"), ("n", "Sorgu uzunluğu", 110, "e")]

    def rows(self):
        names = {a.staff_id: a.full_name for a in AccountStore().list()}
        since = self.since()
        out = []
        for r in reversed(AuditLog().read()):
            if r.get("event") != "AI_QUERY":
                continue
            t = _parse(r.get("ts", ""))
            if since and (t is None or t < since):
                continue
            d = r.get("details") or {}
            out.append(((r.get("ts", "").replace("T", " "), r.get("actor"), names.get(r.get("actor"), "—"),
                         role_label(d.get("role", "")), f"{d.get('chars', 0)} karakter"), ""))
        return out

    def after_load(self, n: int) -> None:
        self.summary.configure(text=f"{PERIODS[self.period.current()][0]}: {n} sorgu. Gizlilik gereği sorgu metni "
                                    "kaydedilmez; yalnızca kim, ne zaman ve hangi rolle sorguladığı tutulur.")


# ---------------------------------------------------------------- merkez
class RecordsCenter(ttk.Frame):
    TABS = [("logins", "Personel girişleri", "records.logins", LoginsTab),
            ("emergency", "Acil durum kayıtları", "records.emergency", EmergencyTab),
            ("comms", "Görüşme kayıtları", "comms.log", CommsTab),
            ("ops", "Operasyon kaydı", "records.ops", OpsLogTab),
            ("ai", "Asistan sorguları", "records.ai", AiTab),
            ("audit", "Denetim kaydı", "audit.view", None)]

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tabs: dict[str, ttk.Frame] = {}
        for key, title, perm, cls in self.TABS:
            if not app.has_permission(perm):
                continue
            w = cls(self.nb, app) if cls else safety.AuditTool(self.nb, app)
            if cls is None:
                w.configure(padding=10)
            self.nb.add(w, text=title)
            self.tabs[key] = w

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def on_show(self) -> None:
        cur = self.nb.select()
        for w in self.tabs.values():
            if str(w) == cur and hasattr(w, "load"):
                w.load()
