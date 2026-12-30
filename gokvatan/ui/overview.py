"""Genel bakış: girişten sonra açılan, role göre şekillenen başlangıç sayfası.

Rolün erişebildiği modüller, role ilişkin göstergeler, son olaylar ve
kullanıcının kendi son giriş bilgisi (yetkisiz kullanım fark edilsin diye).
"""
from __future__ import annotations

import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk

from cockpit_ai import threats
from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CommsLog
from cockpit_ai.firewall import FirewallConfig
from cockpit_ai.permissions import role_label
from cockpit_ai.policy import SecurityPolicy
from cockpit_ai.sessions import SessionRegistry

from .. import handover, notam, sms
from .. import printing as gprint
from ..models import describe_record, is_emergency
from ..schedule import DELAY_MIN
from . import theme as T
from .records import FAIL_REASON, LOGIN_EVENTS

REFRESH_MS = 10_000
DAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım",
          "Aralık")
SEC_EVENTS = {"LOGIN_FAIL", "ACCOUNT_LOCKED", "SESSION_REVOKED", "POLICY_CHANGE", "FIREWALL_CHANGE", "ROLE_CHANGE",
              "ACCOUNT_CREATE", "ACCOUNT_DELETE", "ACCOUNT_DISABLE", "INCIDENT_SUSPEND", "BRIDGE_TOKEN_ROTATED",
              "INTEGRITY_BASELINE", "BRIDGE_DENIED", "STATION_CONFIG", "HANDOVER_SIGNED",
              "NOTIFY_RULES_CHANGE", "SMTP_CONFIG"}
SEC_TEXT = {"STATION_CONFIG": "İstasyon veri deposu değişti", "NOTIFY_RULES_CHANGE": "Bildirim kuralları değişti",
            "SMTP_CONFIG": "E-posta sunucusu ayarı değişti", "HANDOVER_SIGNED": "Vardiya devredildi",
            "POLICY_CHANGE": "Erişim politikası değişti", "FIREWALL_CHANGE": "Güvenlik duvarı kuralları değişti",
            "ROLE_CHANGE": "Rol değişikliği", "ACCOUNT_CREATE": "Yeni personel hesabı", "ACCOUNT_DELETE": "Hesap silindi",
            "ACCOUNT_DISABLE": "Hesap pasif", "INCIDENT_SUSPEND": "Hesap askıya alındı",
            "BRIDGE_TOKEN_ROTATED": "Köprü token'ı yenilendi", "INTEGRITY_BASELINE": "Bütünlük taban çizgisi alındı",
            "BRIDGE_DENIED": "Köprü isteği reddedildi"}


def _ts(s: str):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


class ModuleCard(tk.Frame):
    def __init__(self, parent, title: str, desc: str, command):
        super().__init__(parent, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER, cursor="hand2")
        inner = tk.Frame(self, bg=T.PANEL)
        inner.pack(fill="both", expand=True, padx=14, pady=10)
        t = tk.Label(inner, text=title, bg=T.PANEL, fg="#ffffff", font=T.FONTS["title"], anchor="w")
        t.pack(fill="x")
        d = tk.Label(inner, text=desc, bg=T.PANEL, fg=T.MUTED, font=T.FONTS["ui"], anchor="w", justify="left",
                     wraplength=300)
        d.pack(fill="x", pady=(2, 0))
        for w in (self, inner, t, d):
            w.bind("<Button-1>", lambda _e: command())
        self.bind("<Enter>", lambda _e: self.configure(highlightbackground=T.PRIMARY_HI))
        self.bind("<Leave>", lambda _e: self.configure(highlightbackground=T.BORDER))


class Overview(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        a = app.actor
        hour = datetime.now().hour
        greet = "Günaydın" if 5 <= hour < 12 else ("İyi günler" if hour < 18 else "İyi akşamlar")
        now = datetime.now()
        day = f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]} {now.year}"
        head = T.page_header(self, f"{greet}, {a.full_name}",
                             f"{a.role_label}   ·   Sicil {a.staff_id}   ·   {day}")
        head.pack(fill="x")
        self.notice = ttk.Label(self, text=self._last_login_text(), style="Muted.TLabel")
        self.notice.pack(anchor="w", padx=16, pady=(0, 10))

        self.tile_row = ttk.Frame(self)
        self.tile_row.pack(fill="x", padx=16)
        self.tiles: dict[str, T.Tile] = {}
        self._build_tiles()

        cols = ttk.Frame(self)
        cols.pack(fill="both", expand=True, padx=16, pady=(14, 16))
        left = ttk.Frame(cols)
        left.pack(side="left", fill="both", expand=True, padx=(0, 16))
        right = ttk.Frame(cols, width=560)
        right.pack(side="left", fill="both", expand=True)

        T.section(left, "Erişiminiz olan modüller").pack(fill="x", pady=(0, 8))
        grid = ttk.Frame(left)
        grid.pack(fill="x")
        mods = [m for m in app.modules if m.key != "overview"]
        for i, m in enumerate(mods):
            c = ModuleCard(grid, m.title, m.desc, lambda k=m.key: app.open_module(k))
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, 8), pady=(0, 8))
        grid.columnconfigure(0, weight=1, uniform="m")
        grid.columnconfigure(1, weight=1, uniform="m")
        ttk.Label(left, text="Modüller sicil numaranıza tanımlı rolün izinlerine göre listelenir. Ek erişim için "
                             "Sistem Yöneticisi'ne başvurun.", style="Muted.TLabel", wraplength=620,
                  justify="left").pack(anchor="w", pady=(4, 0))

        T.section(right, "Son olaylar").pack(fill="x", pady=(0, 8))
        self.feed = T.tree(right, [("t", "Zaman", 110, "w"), ("src", "Kaynak", 90, "w"), ("e", "Olay", 360, "w")], 14,
                           ui_font=True)
        self.feed.holder.pack(fill="both", expand=True)
        self._job = None
        self.refresh()

    # ------------------------------------------------------------ bilgi
    def _last_login_text(self) -> str:
        sid = self.app.actor.staff_id
        rows = AuditLog().read()
        oks = [i for i, r in enumerate(rows) if r.get("event") == "LOGIN_OK" and r.get("actor") == sid]
        if len(oks) < 2:
            return "Sisteme ilk girişiniz kayıt altına alındı."
        prev, cur = oks[-2], oks[-1]
        p = rows[prev]
        fails = sum(1 for r in rows[prev + 1:cur] if r.get("event") == "LOGIN_FAIL" and r.get("actor") == sid)
        t = _ts(p.get("ts", ""))
        txt = f"Önceki başarılı girişiniz: {t:%d.%m.%Y %H:%M}" if t else "Önceki giriş: —"
        host = (p.get("details") or {}).get("host")
        if host:
            txt += f"  ({host})"
        txt += f"   ·   Bu girişten önce {fails} başarısız deneme" if fails else "   ·   Arada başarısız deneme yok"
        if fails:
            txt += " — size ait değilse bilgi güvenliği birimine bildirin."
        return txt

    def _build_tiles(self) -> None:
        app = self.app
        can = app.has_permission
        spec = []
        if can("radar.view"):
            spec += [("flights", "Aktif uçuş", "console"), ("alerts", "Aktif uyarı", "console")]
        if can("schedule.view"):
            spec.append(("sched", "Uçuş tarifesi", "schedule"))
        if can("records.emergency"):
            spec.append(("emerg", "Acil durum (24 s)", "records:emergency"))
        if can("ground.ops"):
            spec.append(("delayed", "Rötarlı uçuş", "ground"))
        if can("comms.log"):
            spec.append(("comms", "Görüşme kaydı (bugün)", "records:comms"))
        if can("records.logins"):
            spec.append(("logins", "Personel girişi (24 s)", "records:logins"))
        if can("security.view"):
            spec += [("threat", "Yüksek önem bulgu", "security:status"), ("sessions", "Açık oturum", "security:sessions"),
                     ("fw", "Köprü güvenlik duvarı", "security:firewall")]
        if can("audit.view"):
            spec.append(("chain", "Denetim kaydı zinciri", "records:audit" if can("records.logins") else None))
        if can("admin.users"):
            spec.append(("staff", "Personel", "personnel"))
        if can("shift.handover"):
            spec.append(("handover", "Son vardiya devri", "handover:new"))
        if can("notam.view"):
            spec.append(("notam", "Yürürlükte NOTAM", "notam:list"))
        if can("sms.manage"):
            spec.append(("sms", "Açık emniyet olayı", "sms:cases"))
        elif can("sms.report"):
            spec.append(("sms", "Emniyet faaliyetim", "sms:mine"))
        spec.append(("printer", "Yazıcı", "@printer"))
        spec.append(("session", "Oturumunuz", None))
        per_row = 5
        for i, (key, title, target) in enumerate(spec):
            cmd = (lambda t=target: self._go(t)) if target else None
            tile = T.Tile(self.tile_row, title, cmd, width=206)
            tile.grid(row=i // per_row, column=i % per_row, padx=(0, 10), pady=(0, 10), sticky="w")
            self.tiles[key] = tile

    def _go(self, target: str) -> None:
        if target == "@printer":
            from .printing import PrinterDialog
            PrinterDialog(self.app)
            return
        key, _, sub = target.partition(":")
        self.app.open_module(key, sub or None)

    # ------------------------------------------------------------ yenileme
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        if not self.winfo_exists():
            return
        try:
            self._update()
        finally:
            self._job = self.after(REFRESH_MS, self.refresh)

    def _update(self) -> None:
        app, t = self.app, self.tiles
        ops = app.ops
        now = datetime.now()
        day = now - timedelta(hours=24)
        audit = AuditLog()
        rows = audit.read()
        if "flights" in t:
            if ops.is_live:
                act = [f for f in ops.traffic() if f.phase != "GROUND"]
                warn = sum(1 for f in act if ops.worst_level(f.ident))
                t["flights"].set(str(len(act)), f"{warn} uyarılı · gözetim · {sum(1 for f in act if f.plan)} planlı")
            else:
                act = [f for f in ops.data.flights if f.status == "ACTIVE" and
                       not (ops.sim.state.get(f.ident) and ops.sim.state[f.ident].phase == "LANDED")]
                warn = sum(1 for f in act if ops.worst_level(f.ident))
                t["flights"].set(str(len(act)), f"{warn} uyarılı · toplam {len(ops.data.flights)} plan")
            n = len(ops.alerts)
            worst = ops.sorted_alerts()[0].level if n else None
            t["alerts"].set(str(n), ops.sorted_alerts()[0].title if n else "uyarı yok",
                            T.LEVEL_COLORS.get(worst, T.TEXT) if n else T.OK)
        if "sched" in t:
            feed, (ok, _text) = ops.schedule, app.schedule_status()
            if feed is None:
                t["sched"].set("—", "kaynak tanımlı değil" if ok else "ayar geçersiz", T.MUTED if ok else T.WARNING)
            else:
                today = datetime.now(feed.tz).date()
                day_e = [e for e in feed.entries.values()
                         if datetime.fromtimestamp(e.time_at(feed.home)[0], feed.tz).date() == today]
                late = sum(1 for e in day_e if e.status != "CANCELLED" and e.delay(feed.home) >= DELAY_MIN)
                cnl = sum(1 for e in day_e if e.status == "CANCELLED")
                t["sched"].set(str(len(day_e)), f"bugün · {late} rötarlı · {cnl} iptal" if ok else "güncel değil",
                               T.TEXT if ok else T.WARNING, None if ok else T.WARNING)
        oprows = ops.oplog.tail(0) if ops is not None else []
        if "emerg" in t:
            em = [r for r in oprows if is_emergency(r) and (_ts(r.get("timestamp", "")) or now) >= day]
            t["emerg"].set(str(len(em)), "divert, TCAS RA, yakıt, bildirim", T.WARNING if em else T.TEXT)
        if "delayed" in t:
            d = [f for f in ops.data.flights if f.status == "DELAYED"]
            t["delayed"].set(str(len(d)), "yolcu hakları değerlendirmesi", T.CAUTION if d else T.TEXT)
        comms = []
        if "comms" in t:
            comms = CommsLog().entries(app.actor)
            today = [r for r in comms if r.get("ts", "").startswith(f"{now:%Y-%m-%d}")]
            urgent = sum(1 for r in today if (r.get("details") or {}).get("priority") == "Acil")
            scope = "tüm personel" if app.has_permission("records.comms") else "kendi kayıtlarınız"
            t["comms"].set(str(len(today)), f"{urgent} acil · {scope}", T.TEXT, T.WARNING if urgent else None)
        if "logins" in t:
            ok = sum(1 for r in rows if r.get("event") == "LOGIN_OK" and (_ts(r.get("ts")) or now) >= day)
            bad = sum(1 for r in rows if r.get("event") == "LOGIN_FAIL" and (_ts(r.get("ts")) or now) >= day)
            t["logins"].set(str(ok), f"{bad} başarısız deneme", T.TEXT, T.CAUTION if bad else None)
        chain = audit.verify() if ("chain" in t or "threat" in t) else (True, None, len(rows))
        if "threat" in t:
            found = threats.analyze(rows, SecurityPolicy.load(), chain_ok=chain[0], first_bad=chain[1])
            high = sum(1 for f in found if f.severity in ("KRİTİK", "YÜKSEK"))
            t["threat"].set(str(high), f"toplam {len(found)} bulgu · 24 s", T.WARNING if high else T.OK)
            act = SessionRegistry().active()
            t["sessions"].set(str(len(act)), f"{len({s['host'] for s in act})} istasyon")
            fw = FirewallConfig.load()
            if not fw.enabled:
                t["fw"].set("DEVRE DIŞI", "yalnızca token", T.CAUTION)
            elif fw.lockdown:
                t["fw"].set("ACİL KİLİT", "harici erişim kapalı", T.WARNING)
            else:
                t["fw"].set("ETKİN", f"{len(fw.allow_ips)} izinli adres · {fw.rate_per_min}/dk", T.OK)
        if "chain" in t:
            ok, bad, total = chain
            t["chain"].set("BÜTÜN" if ok else "KIRIK", f"{total} kayıt" if ok else f"ilk bozuk kayıt #{bad}",
                           T.OK if ok else T.WARNING)
        if "staff" in t:
            store = AccountStore()
            accs = store.list()
            locked = sum(1 for a in accs if store.is_locked(a.staff_id))
            pas = sum(1 for a in accs if not a.active)
            t["staff"].set(str(len(accs)), f"{locked} kilitli · {pas} pasif", T.TEXT, T.WARNING if locked else None)
        if "handover" in t:
            last = handover.last_record(None if app.has_permission("records.handover") else app.actor.role)
            if last:
                hrs = (now - (_ts(last.get("ts")) or now)).total_seconds() / 3600
                t["handover"].set(_ts(last.get("ts")).strftime("%H:%M") if _ts(last.get("ts")) else "—",
                                  f"{last.get('from_name', '')} → {last.get('to_name', '')}"[:34],
                                  T.TEXT, T.CAUTION if hrs > 12 else None)
            else:
                t["handover"].set("—", "bu rol için devir kaydı yok")
        if "sms" in t:
            snap = sms.snapshot()
            if app.has_permission("sms.manage"):
                open_ = [r for r in snap.reports.values() if r["state"] == "open"]
                new = sum(1 for r in open_ if not r["assessments"])
                intol = sum(1 for r in open_ if (sms.current_risk(r) or {}).get("tolerability") == "intolerable")
                late = sum(1 for a in snap.actions.values() if sms.is_overdue(a))
                parts = [f"{n} {w}" for n, w in ((intol, "kabul edilemez"), (late, "gecikmiş"), (new, "yeni")) if n]
                t["sms"].set(str(len(open_)), " · ".join(parts[:2]) or "tümü değerlendirildi",
                             T.TEXT, T.WARNING if intol or late else (T.CAUTION if new else None))
            else:
                mine = [a for a in sms.my_actions(app.actor, snap) if a["status"] == "open"]
                late = sum(1 for a in mine if sms.is_overdue(a))
                t["sms"].set(str(len(mine)), f"açık faaliyet · {late} gecikmiş" if mine else "atanmış faaliyet yok",
                             T.TEXT, T.WARNING if late else None)
        nrecs = None
        if "notam" in t:
            nrecs = notam.snapshot()
            act = [r for r in nrecs.values() if r.state() == "active" and r.notam.kind != "C"]
            cl = notam.current_closures()
            shut = sorted(c.icao for c in cl.values() if c.closed)
            zones = sum(1 for r in act if r.notam.is_area)
            t["notam"].set(str(len(act)), (f"kapalı meydan: {', '.join(shut)}"[:34] if shut else
                                           f"{zones} saha haritada"), T.TEXT, T.CAUTION if shut else None)
        if "printer" in t:
            st = gprint.PrintSettings.load()
            o = gprint.order(app.printers, st.prefer)
            if not st.auto:
                t["printer"].set("KAPALI", "otomatik yazdırma kapalı", T.MUTED)
            elif o:
                t["printer"].set(o[0].kind_text.upper() if o[0].kind == gprint.USB else "AĞ", o[0].name[:30], T.OK)
            else:
                t["printer"].set("YOK", "belgeler yalnızca kaydedilir", T.CAUTION)
        mins = int((now.timestamp() - app.session_started) // 60)
        t["session"].set(f"{mins // 60:02d}:{mins % 60:02d}", f"oturum {app.session_id} · {app.station}")
        self._feed(rows, oprows, comms, nrecs)

    def _feed(self, rows, oprows, comms, nrecs=None) -> None:
        app = self.app
        items = []
        if app.has_permission("records.logins") or app.has_permission("security.view"):
            for r in rows[-400:]:
                ev = r.get("event", "")
                d = r.get("details") or {}
                if ev in SEC_EVENTS:
                    if ev == "LOGIN_FAIL":
                        txt = f"{r.get('actor')}: başarısız giriş — {FAIL_REASON.get(d.get('reason'), d.get('reason'))}"
                    elif ev == "ACCOUNT_LOCKED":
                        txt = f"{r.get('actor')}: hesap kilitlendi"
                    elif ev == "SESSION_REVOKED":
                        txt = f"{d.get('staff_id')}: oturum sonlandırıldı ({r.get('actor')})"
                    elif ev == "HANDOVER_SIGNED":
                        txt = f"Vardiya devri: {r.get('actor')} → {d.get('to')} ({role_label(d.get('role', ''))})"
                    elif ev == "STATION_CONFIG":
                        txt = f"{d.get('host')}: veri deposu {d.get('mode')} olarak değiştirildi ({r.get('actor')})"
                    else:
                        txt = f"{SEC_TEXT.get(ev, ev)} — {r.get('actor')}" + (f" → {d['staff_id']}" if d.get("staff_id") else "")
                    tag = "RA" if ev in ("ACCOUNT_LOCKED", "INCIDENT_SUSPEND") else ("TA" if ev in ("LOGIN_FAIL", "BRIDGE_DENIED") else "")
                    items.append((r.get("ts", ""), "Güvenlik", txt, tag))
                elif ev == "LOGIN_OK" and app.has_permission("records.logins"):
                    items.append((r.get("ts", ""), "Giriş", f"{r.get('actor')}: {LOGIN_EVENTS[ev].lower()} "
                                                           f"({d.get('host', '')})", "dim"))
        if app.has_permission("radar.view") or app.has_permission("records.emergency"):
            for rec in oprows[-300:]:
                if is_emergency(rec) or rec.get("action") in ("PLAN_EKLENDI", "PLAN_DEGISTI", "RAPOR"):
                    ts, fid, label, det = describe_record(rec)
                    items.append((rec.get("timestamp", ""), "Operasyon", f"{fid} {label}: {det}",
                                  "RA" if is_emergency(rec) else ""))
        for r in comms[-50:]:
            d = r.get("details") or {}
            items.append((r.get("ts", ""), "Görüşme", f"{d.get('channel')} · {d.get('party')}: {d.get('subject')}",
                          "RA" if d.get("priority") == "Acil" else ""))
        if app.has_permission("sms.manage"):
            snap = sms.snapshot()
            recent = (datetime.now() - timedelta(days=14)).isoformat()
            for rep in [r for r in snap.reports.values() if r.get("ts", "") >= recent][-10:]:
                cur = sms.current_risk(rep)
                risk = f" · risk {cur['index']}" if cur else " · değerlendirme bekliyor"
                items.append((rep.get("ts", ""), "Emniyet", f"{rep['id']} {rep.get('title', '')}{risk}",
                              "RA" if cur and cur["tolerability"] == "intolerable" else ("TA" if not cur else "")))
        if nrecs:
            recent = (datetime.now() - timedelta(hours=24)).isoformat()
            for r in [r for r in nrecs.values() if r.ts >= recent][-10:]:
                n = r.notam
                txt = f"{n.id} {n.location}: " + (f"{n.ref} iptal edildi" if n.kind == "C" else n.subject_text())
                crit = n.subject in ("FA", "MR") and n.condition in notam.CLOSED
                items.append((r.ts, "NOTAM", txt, "TA" if crit else ""))
        if not items:
            for r in rows[-200:]:
                if r.get("actor") == app.actor.staff_id and r.get("event") in LOGIN_EVENTS:
                    items.append((r.get("ts", ""), "Oturum", LOGIN_EVENTS[r["event"]], "dim"))
        items.sort(key=lambda x: x[0], reverse=True)
        tv = self.feed
        tv.delete(*tv.get_children())
        for ts, src, txt, tag in items[:40]:
            t = _ts(ts)
            tv.insert("", "end", values=(t.strftime("%d.%m %H:%M") if t else ts, src, txt), tags=(tag,) if tag else ())
