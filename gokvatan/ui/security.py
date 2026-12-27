"""Güvenlik Operasyon Merkezi (SOC).

Siber güvenlik sorumlusu ve Sistem Yöneticisi içindir:
  Durum            — güvenlik göstergeleri ve tehdit bulguları
  Oturumlar        — açık oturumlar, uzaktan sonlandırma, hesap kilidi / askıya alma
  Güvenlik duvarı  — localhost köprüsü: IP izin listesi, uç noktalar, istek sınırı, acil kilit, token
  Erişim politikası— hatalı giriş sınırı, kilit, PIN ömrü, ekran kilidi, istasyon kısıtı
  Bütünlük         — program dosyaları SHA-256 taban çizgisi, kayıt zincirleri
  Yetki matrisi    — rol × izin
Değişiklik yapan her işlem 'security.manage' (veya ilgili özel izin) ister ve denetim kaydına yazılır.
"""
from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
import tkinter.simpledialog as sd
from datetime import datetime
from tkinter import ttk

from cockpit_ai import bridge, client_guard, integrity, threats
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.admin_gui import PermissionMatrix, run_with_cosign
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CommsLog
from cockpit_ai.firewall import DENY_TEXT, ENDPOINTS, FirewallConfig, FirewallError
from cockpit_ai.permissions import role_label
from cockpit_ai.policy import LIMITS, PolicyError, SecurityPolicy, this_station
from cockpit_ai.sessions import SessionRegistry
from cockpit_ai.store import StoreError, get_store

from .. import handover
from . import theme as T
from .station import status_text as station_status

SEV_TAG = {"KRİTİK": "RA", "YÜKSEK": "RA", "ORTA": "TA", "DÜŞÜK": "LOW", "BİLGİ": "dim"}


def _fmt_epoch(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%d.%m %H:%M:%S") if t else "—"


class _Tab(ttk.Frame):
    def __init__(self, parent, soc: "SecurityCenter"):
        super().__init__(parent, padding=12)
        self.soc = soc
        self.app = soc.app

    @property
    def manage(self) -> bool:
        return self.app.has_permission("security.manage")

    def readonly_note(self, parent) -> None:
        if not self.manage:
            ttk.Label(parent, text="Salt okunur: bu bölümde değişiklik için 'security.manage' izni gerekir.",
                      foreground=T.CAUTION).pack(anchor="w", pady=(0, 8))

    def refresh(self) -> None:
        pass


# ================================================================= durum
class StatusTab(_Tab):
    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        grid = ttk.Frame(self)
        grid.pack(fill="x")
        self.tiles = {}
        spec = [("chain", "Denetim kaydı zinciri", None), ("comms", "Görüşme kaydı zinciri", None),
                ("integrity", "Program bütünlüğü", "integrity"), ("fw", "Köprü güvenlik duvarı", "firewall"),
                ("sessions", "Açık oturum", "sessions"), ("fails", "Başarısız giriş (24 s)", None),
                ("locked", "Kilitli / askıda hesap", "sessions"), ("findings", "Yüksek önem bulgu", None),
                ("store", "Veri deposu", None), ("handover", "Son vardiya devri", None)]
        for i, (key, title, tab) in enumerate(spec):
            t = T.Tile(grid, title, command=(lambda k=tab: soc.select(k)) if tab else None, width=206)
            t.grid(row=i // 5, column=i % 5, padx=(0, 10), pady=(0, 10), sticky="w")
            self.tiles[key] = t
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(8, 4))
        ttk.Label(head, text="TEHDİT BULGULARI — SON 24 SAAT", style="Section.TLabel").pack(side="left")
        ttk.Button(head, text="Yeniden analiz et", command=self.refresh).pack(side="right")
        self.lbl_time = ttk.Label(head, text="", style="Muted.TLabel")
        self.lbl_time.pack(side="right", padx=10)
        self.tv = T.tree(self, [("sev", "Önem", 70, "w"), ("cat", "Kategori", 170, "w"), ("sub", "Konu", 130, "w"),
                                ("d", "Ayrıntı", 540, "w"), ("ts", "Zaman", 150, "e")], 12)
        self.tv.holder.pack(fill="both", expand=True)
        ttk.Label(self, text="Kurallar: kaba kuvvet (10 dk'da ≥3 hatalı PIN), sicil taraması, hesap kilitlenmesi, yetkisiz "
                             "istasyon, mesai dışı giriş, yeni istasyon, köprü erişim reddi, yetki yükseltme, yapılandırma "
                             "değişikliği, kayıt ve program bütünlüğü.", style="Muted.TLabel", wraplength=1000,
                  justify="left").pack(anchor="w", pady=(6, 0))

    def refresh(self) -> None:
        audit = AuditLog()
        rows = audit.read()
        ok, bad, total = audit.verify()
        pol = SecurityPolicy.load()
        found = threats.analyze(rows, pol, chain_ok=ok, first_bad=bad)
        self.tv.delete(*self.tv.get_children())
        for f in found:
            self.tv.insert("", "end", values=(f.severity, f.category, f.subject, f.detail, f.ts.replace("T", " ")),
                           tags=(SEV_TAG.get(f.severity, ""),))
        t = self.tiles
        t["chain"].set("BÜTÜN" if ok else "KIRIK", f"{total} kayıt" if ok else f"ilk bozuk kayıt #{bad}",
                       T.OK if ok else T.WARNING)
        cok, cbad, ctotal = CommsLog().verify()
        t["comms"].set("BÜTÜN" if cok else "KIRIK", f"{ctotal} kayıt", T.OK if cok else T.WARNING)
        rep = self.soc.integrity_report
        if rep is None:
            t["integrity"].set("—", "doğrulanmadı")
        elif not rep.has_baseline:
            t["integrity"].set("TABAN YOK", "taban çizgisi alınmalı", T.CAUTION)
        else:
            n = len(rep.modified) + len(rep.added) + len(rep.removed)
            t["integrity"].set("UYUMLU" if rep.ok else f"{n} SAPMA", f"{rep.total} dosya", T.OK if rep.ok else T.WARNING)
        fw = FirewallConfig.load()
        if not fw.enabled:
            t["fw"].set("DEVRE DIŞI", "yalnızca token denetimi", T.CAUTION)
        elif fw.lockdown:
            t["fw"].set("ACİL KİLİT", "yalnızca sağlık kontrolü", T.WARNING)
        else:
            run = self.soc.bridge_running
            t["fw"].set("ETKİN", f"servis {'çalışıyor' if run else 'kapalı'} · {fw.rate_per_min}/dk", T.OK)
        act = SessionRegistry().active()
        t["sessions"].set(str(len(act)), f"{len({s['host'] for s in act})} istasyon")
        since = datetime.now().timestamp() - 86400
        fails = [r for r in rows if r.get("event") == "LOGIN_FAIL" and _epoch(r) >= since]
        t["fails"].set(str(len(fails)), f"{len({r.get('actor') for r in fails})} farklı sicil",
                       T.CAUTION if fails else T.TEXT)
        store = AccountStore()
        locked = sum(1 for a in store.list() if store.is_locked(a.staff_id))
        susp = sum(1 for a in store.list() if not a.active)
        t["locked"].set(f"{locked} / {susp}", "kilitli / askıda", T.WARNING if locked else T.TEXT)
        high = sum(1 for f in found if f.severity in ("KRİTİK", "YÜKSEK"))
        t["findings"].set(str(high), f"toplam {len(found)} bulgu", T.WARNING if high else T.OK)
        text, color = station_status(store.store)
        st = store.store.status()
        sub = st["url"].split("//")[-1] if st["mode"] == "server" else "yalnızca bu istasyon"
        t["store"].set(text.replace("Sunucu: ", "").upper() if st["mode"] == "server" else "YEREL", sub,
                       color if st["mode"] == "server" else T.TEXT)
        last = handover.last_record()
        if last:
            t["handover"].set(last["ts"][11:16], f"{last.get('from_id', '')} → {last.get('to_id', '')}  ·  "
                                                 f"{last['ts'][8:10]}.{last['ts'][5:7]}  ·  {last.get('role', '')}")
        else:
            t["handover"].set("—", "kayıt yok")
        self.lbl_time.configure(text=f"Son analiz {datetime.now():%H:%M:%S}")


# ================================================================= sunucu durumu (yalnızca sunucu modunda)
def _age_text(hours) -> str:
    if hours is None:
        return "zamanı okunamadı"
    if hours < 1:
        return f"{max(1, round(hours * 60))} dakika önce"
    if hours < 48:
        return f"{round(hours)} saat önce"
    return f"{round(hours / 24)} gün önce"


SCOPE_TEXT = {"station": "İstasyon (PIN)", "address": "Ağ adresi (PIN)", "key": "Ağ adresi (anahtar)"}


class ServerTab(_Tab):
    """Merkezi sunucunun durumu: /v2/admin/status. Zincir doğrulaması isteğe bağlıdır (büyük veritabanında
    zaman alır) ve denetim kaydına yazılır."""

    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        self.busy = False
        grid = ttk.Frame(self)
        grid.pack(fill="x")
        self.tiles = {}
        spec = [("server", "Sunucu"), ("db", "Veritabanı"), ("chains", "Kayıt zincirleri"), ("sessions", "Açık oturum"),
                ("backup", "Son yedek"), ("blocked", "Engelli kaynak"), ("client", "İstemci denetimi"),
                ("logins", "Hatalı giriş (24 s)"), ("escal", "Üst kademeye iletme"), ("tls", "Bağlantı")]
        for i, (key, title) in enumerate(spec):
            t = T.Tile(grid, title, width=206)
            t.grid(row=i // 5, column=i % 5, padx=(0, 10), pady=(0, 10), sticky="w")
            self.tiles[key] = t
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(4, 4))
        self.lbl_warn = ttk.Label(head, text="", style="Caution.TLabel", wraplength=760, justify="left")
        self.lbl_warn.pack(side="left", anchor="w")
        self.btn_verify = ttk.Button(head, text="Zincirleri doğrula", command=lambda: self.load(verify=True))
        self.btn_verify.pack(side="right")
        ttk.Button(head, text="Yenile", command=self.load).pack(side="right", padx=(0, 6))
        self.lbl_time = ttk.Label(head, text="", style="Muted.TLabel")
        self.lbl_time.pack(side="right", padx=10)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1, uniform="c")
        body.columnconfigure(1, weight=1, uniform="c")
        body.rowconfigure(1, weight=1)
        ttk.Label(body, text="KAYITLAR", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(4, 4))
        ttk.Label(body, text="İSTASYONLAR", style="Section.TLabel").grid(row=0, column=1, sticky="w", padx=(12, 0),
                                                                     pady=(4, 4))
        self.tv_logs = T.tree(body, [("l", "Kayıt", 130, "w"), ("n", "Sayı", 70, "e"), ("t", "Son kayıt", 140, "w"),
                                     ("c", "Zincir", 120, "w")], 8)
        self.tv_logs.holder.grid(row=1, column=0, sticky="nsew")
        self.tv_st = T.tree(body, [("s", "İstasyon", 110, "w"), ("seen", "Son görülme", 140, "w"),
                                   ("o", "Açık oturum", 90, "e"), ("c", "Kayıt tarihi", 110, "w")], 8)
        self.tv_st.holder.grid(row=1, column=1, sticky="nsew", padx=(12, 0))
        ttk.Label(body, text="ŞU AN ENGELLİ KAYNAKLAR (GİRİŞ HIZ SINIRI)", style="Section.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        self.tv_blk = T.tree(body, [("sc", "Kapsam", 160, "w"), ("src", "Kaynak", 300, "w"), ("s", "Kalan", 90, "e")], 4)
        self.tv_blk.holder.grid(row=3, column=0, columnspan=2, sticky="nsew")
        ttk.Label(self, text="Engeller sunucu belleğinde tutulur; sunucu yeniden başlatılınca sıfırlanır. Yedek uyarısı "
                             "26 saatten eski yedekte verilir. Zincir doğrulaması tüm kayıtları baştan denetler ve "
                             "denetim kaydına yazılır.", style="Muted.TLabel", wraplength=1000,
                  justify="left").pack(anchor="w", pady=(6, 0))
        self.loaded = False

    def refresh(self) -> None:
        if not self.loaded:
            self.load()

    def load(self, verify: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        self.btn_verify.state(["disabled"])
        self.lbl_time.configure(text="Zincirler doğrulanıyor…" if verify else "Yükleniyor…")
        store = get_store()

        def work():
            try:
                st, err = store.call("GET", "/v2/admin/status" + ("?verify=true" if verify else ""),
                                     timeout=300 if verify else None), ""
            except StoreError as ex:
                st, err = None, str(ex)
            self.after(0, lambda: self.winfo_exists() and self._show(st, err))
        threading.Thread(target=work, daemon=True).start()

    def _show(self, st, err: str) -> None:
        self.busy = False
        self.loaded = True
        self.btn_verify.state(["!disabled"])
        if st is None:
            self.lbl_time.configure(text="")
            self.lbl_warn.configure(text=f"Sunucu durumu alınamadı: {err}")
            return
        t, srv = self.tiles, st.get("server", {})
        t["server"].set(srv.get("version", "—"), f"{srv.get('uptime_text', '')} çalışıyor")
        t["db"].set("ERİŞİLEBİLİR" if st["db"]["ok"] else "ERİŞİLEMİYOR",
                    {"postgresql": "PostgreSQL", "sqlite": "SQLite"}.get(st["db"]["backend"], st["db"]["backend"]),
                    T.OK if st["db"]["ok"] else T.WARNING)
        total = sum(x["count"] for x in st["logs"])
        if st.get("verified"):
            bad = [x for x in st["logs"] if not x.get("ok", True)]
            t["chains"].set("BÜTÜN" if not bad else f"{len(bad)} BOZUK", f"{total} kayıt, doğrulandı",
                            T.OK if not bad else T.WARNING)
        else:
            t["chains"].set("—", f"{total} kayıt, doğrulanmadı")
        t["sessions"].set(str(st["sessions"]["open"]), f"{st['sessions']['staff']} personel")
        b = st.get("backup")
        if b:
            t["backup"].set(b["ts"][11:16] + "  " + b["ts"][8:10] + "." + b["ts"][5:7],
                            _age_text(b.get("age_hours")), T.CAUTION if b.get("stale") else T.OK)
        else:
            t["backup"].set("YOK", "hiç alınmamış", T.WARNING)
        blk = st.get("blocked", [])
        t["blocked"].set(str(len(blk)), "giriş hız sınırı", T.CAUTION if blk else T.TEXT)
        mode = srv.get("client_check", "")
        t["client"].set({"enforce": "ZORUNLU", "report": "RAPOR", "off": "KAPALI"}.get(mode, mode.upper()),
                        f"en düşük sürüm {srv.get('min_client') or '—'}", T.OK if mode == "enforce" else T.TEXT)
        sec = st["security"]
        t["logins"].set(str(sec["failed_logins"]), f"{sec['rate_limit_blocks']} hız sınırı, {sec['locked_accounts']} kilit",
                        T.CAUTION if sec["failed_logins"] else T.TEXT)
        if srv.get("escalation_error"):
            t["escal"].set("HATA", srv["escalation_error"][:40], T.WARNING)
        elif srv.get("escalation_interval"):
            t["escal"].set("ETKİN", f"son denetim {srv.get('escalation_last', '')[11:16] or '—'}", T.OK)
        else:
            t["escal"].set("KAPALI", "bu sunucuda çalışmıyor")
        tls = srv.get("tls", True)
        t["tls"].set("TLS" if tls else "ŞİFRESİZ", "sunucu sertifikası" if tls else "yalnızca kapalı test ağı",
                     T.OK if tls else T.WARNING)
        self.tv_logs.delete(*self.tv_logs.get_children())
        for x in st["logs"]:
            chain = "—" if not st.get("verified") else ("Bütün" if x["ok"] else f"Bozuk (#{x['first_bad']})")
            self.tv_logs.insert("", "end", values=(x["label"], x["count"], x["last"].replace("T", " ") or "—", chain),
                                tags=(() if x.get("ok", True) else ("RA",)))
        self.tv_st.delete(*self.tv_st.get_children())
        for s in st["stations"]:
            self.tv_st.insert("", "end", values=(s["name"], s["last_seen"].replace("T", " ") or "hiç bağlanmadı",
                                                 s["sessions"], s["created"][:10]))
        self.tv_blk.delete(*self.tv_blk.get_children())
        for x in blk:
            self.tv_blk.insert("", "end", values=(SCOPE_TEXT.get(x["scope"], x["scope"]), x["source"],
                                                  f"{max(1, (x['seconds'] + 59) // 60)} dk"))
        self.lbl_warn.configure(text="  ".join(st.get("warnings", [])) or "Uyarı yok.")
        self.lbl_time.configure(text=f"{'Doğrulama' if st.get('verified') else 'Durum'} {datetime.now():%H:%M:%S}")


def _epoch(r: dict) -> float:
    try:
        return datetime.fromisoformat(r.get("ts", "")).timestamp()
    except ValueError:
        return 0.0


# ================================================================= oturumlar ve hesaplar
class SessionsTab(_Tab):
    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        T.section(self, "Açık oturumlar").pack(fill="x", pady=(0, 4))
        top = ttk.Frame(self)
        top.pack(fill="both", expand=True)
        side = ttk.Frame(top, padding=(12, 0, 0, 0))
        side.pack(side="right", fill="y")
        self.tv = T.tree(top, [("sid", "Oturum", 110, "w"), ("sicil", "Sicil", 56, "w"), ("ad", "Ad soyad", 120, "w"),
                               ("rol", "Rol", 130, "w"), ("host", "İstasyon", 90, "w"), ("app", "Uygulama", 110, "w"),
                               ("start", "Başlangıç", 96, "w"), ("seen", "Son etkinlik", 96, "w"),
                               ("st", "Durum", 120, "w")], 8, ui_font=True)
        self.tv.holder.pack(side="left", fill="both", expand=True)
        self.b_rev = ttk.Button(side, text="Oturumu sonlandır…", style="Danger.TButton", command=self.revoke, width=22)
        self.b_rev.pack(fill="x")
        ttk.Button(side, text="Yenile", command=self.refresh).pack(fill="x", pady=(6, 0))
        if not self.app.has_permission("session.revoke"):
            self.b_rev.state(["disabled"])

        T.section(self, "Hesap güvenlik durumu").pack(fill="x", pady=(14, 4))
        bot = ttk.Frame(self)
        bot.pack(fill="both", expand=True)
        side = ttk.Frame(bot, padding=(12, 0, 0, 0))
        side.pack(side="right", fill="y")
        self.acc = T.tree(bot, [("sicil", "Sicil", 70, "w"), ("ad", "Ad soyad", 170, "w"), ("rol", "Rol", 160, "w"),
                                ("st", "Durum", 90, "w"), ("fail", "Hatalı deneme", 120, "e"),
                                ("last", "Son giriş", 150, "w"), ("pin", "PIN yaşı", 80, "e")], 8, ui_font=True)
        self.acc.holder.pack(side="left", fill="both", expand=True)
        self.b_unlock = ttk.Button(side, text="Kilidi kaldır", command=self.unlock, width=22)
        self.b_unlock.pack(fill="x")
        self.b_susp = ttk.Button(side, text="Askıya al…", style="Danger.TButton", command=self.suspend)
        self.b_susp.pack(fill="x", pady=(6, 0))
        self.b_res = ttk.Button(side, text="Askıyı kaldır", command=self.resume)
        self.b_res.pack(fill="x", pady=(6, 0))
        ttk.Label(side, text="Askıya alma, olay müdahalesi\niçindir; hesap oluşturma, rol\nve PIN işlemleri Sistem\n"
                             "Yöneticisi'ndedir.", style="Muted.TLabel", font=T.FONTS["small"]).pack(anchor="w", pady=(12, 0))
        if not self.app.has_permission("accounts.unlock"):
            self.b_unlock.state(["disabled"])
        if not self.app.has_permission("accounts.suspend"):
            self.b_susp.state(["disabled"])
            self.b_res.state(["disabled"])

    def refresh(self) -> None:
        reg = SessionRegistry()
        tv = self.tv
        keep = tv.selection()
        tv.delete(*tv.get_children())
        for s in reg.list():
            if s.get("revoked"):
                st, tag = "Sonlandırılıyor", "TA"
            elif s.get("stale"):
                st, tag = "Yanıt vermiyor", "dim"
            else:
                st, tag = "Etkin", ""
            if s["sid"] == getattr(self.app, "session_id", None):
                st += " (bu oturum)"
            tv.insert("", "end", iid=s["sid"], tags=(tag,), values=(
                s["sid"], s["staff_id"], s.get("full_name", ""), role_label(s.get("role", "")), s.get("host", ""),
                s.get("app", ""), _fmt_epoch(s.get("started", 0)), _fmt_epoch(s.get("last_seen", 0)), st))
        for i in keep:
            if tv.exists(i):
                tv.selection_set(i)
        store = AccountStore()
        keep = self.acc.selection()
        self.acc.delete(*self.acc.get_children())
        for a in store.list():
            st = "Kilitli" if store.is_locked(a.staff_id) else ("Aktif" if a.active else "Askıda")
            tag = "RA" if st == "Kilitli" else ("TA" if st == "Askıda" else ("LOW" if a.failed else ""))
            self.acc.insert("", "end", iid=a.staff_id, tags=(tag,), values=(
                a.staff_id, a.full_name, role_label(a.role), st, a.failed or "—", (a.last_login or "—").replace("T", " "),
                f"{store.pin_age_days(a)} g"))
        for i in keep:
            if self.acc.exists(i):
                self.acc.selection_set(i)

    def revoke(self) -> None:
        s = self.tv.selection()
        if not s:
            mb.showwarning("Seçim yok", "Listeden bir oturum seçin.", parent=self)
            return
        if s[0] == getattr(self.app, "session_id", None):
            mb.showerror("İşlem reddedildi", "Kendi oturumunuzu buradan sonlandıramazsınız; 'Oturumu kapat' kullanın.",
                         parent=self)
            return
        reason = sd.askstring("Oturumu sonlandır", f"{s[0]} oturumu sonlandırılacak.\nGerekçe (denetim kaydına yazılır):",
                              parent=self)
        if not reason or not reason.strip():
            return
        SessionRegistry().revoke(s[0], self.app.actor_id, reason)
        self.refresh()

    def _acc_sel(self):
        s = self.acc.selection()
        if not s:
            mb.showwarning("Seçim yok", "Hesap listesinden bir hesap seçin.", parent=self)
            return None
        return s[0]

    def unlock(self) -> None:
        sid = self._acc_sel()
        if sid:
            AccountStore().unlock(sid, by=self.app.actor_id)
            self.refresh()

    def suspend(self) -> None:
        sid = self._acc_sel()
        if not sid:
            return
        store = AccountStore()
        if sid == self.app.actor_id:
            mb.showerror("İşlem reddedildi", "Kendi hesabınızı askıya alamazsınız.", parent=self)
            return
        if store.accounts[sid].role == "admin" and not self.app.has_permission("admin.users"):
            mb.showerror("İşlem reddedildi", "Sistem Yöneticisi hesabı yalnızca bir yönetici tarafından askıya alınabilir.",
                         parent=self)
            return
        reason = sd.askstring("Hesabı askıya al", f"{sid} hesabı askıya alınacak ve tüm oturumları sonlandırılacak.\n"
                                                  "Gerekçe (denetim kaydına yazılır):", parent=self)
        if not reason or not reason.strip():
            return
        try:
            store.set_active(sid, False, by=self.app.actor_id)
        except AccountError as ex:
            mb.showerror("İşlem reddedildi", str(ex), parent=self)
            return
        AuditLog().write(self.app.actor_id, "INCIDENT_SUSPEND", {"staff_id": sid, "reason": reason.strip()[:200]})
        SessionRegistry().revoke_user(sid, self.app.actor_id, f"Hesap askıya alındı: {reason.strip()[:120]}")
        self.refresh()

    def resume(self) -> None:
        sid = self._acc_sel()
        if sid:
            AccountStore().set_active(sid, True, by=self.app.actor_id)
            self.refresh()


# ================================================================= güvenlik duvarı
class FirewallTab(_Tab):
    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        self.readonly_note(self)
        cols = ttk.Frame(self)
        cols.pack(fill="both", expand=True)
        left = ttk.Frame(cols)
        left.pack(side="left", fill="y", padx=(0, 18))
        right = ttk.Frame(cols)
        right.pack(side="left", fill="both", expand=True)

        T.section(left, "Kurallar").pack(fill="x", pady=(0, 6))
        self.enabled = tk.BooleanVar()
        self.lockdown = tk.BooleanVar()
        ttk.Checkbutton(left, text="Güvenlik duvarı etkin", variable=self.enabled).pack(anchor="w")
        ttk.Checkbutton(left, text="Acil kilit (yalnızca /api/health yanıt verir)", variable=self.lockdown).pack(anchor="w")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="IP başına dakikalık istek sınırı", style="Muted.TLabel").pack(side="left")
        self.rate = ttk.Spinbox(row, from_=10, to=6000, increment=10, width=7)
        self.rate.pack(side="right")
        ttk.Label(left, text="İzin verilen IP / ağ (satır başına bir adet)", style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
        self.ips = T.text_box(left, height=4)
        self.ips.configure(width=36)
        self.ips.pack(fill="x")
        ttk.Label(left, text="Uç noktalar", style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
        self.ep = {}
        epf = ttk.Frame(left)
        epf.pack(fill="x")
        for r, (path, desc) in enumerate(ENDPOINTS.items()):
            v = tk.BooleanVar()
            cb = ttk.Checkbutton(epf, text=path, variable=v)
            cb.grid(row=r, column=0, sticky="w")
            ttk.Label(epf, text=desc, style="Muted.TLabel").grid(row=r, column=1, sticky="w", padx=(10, 0))
            if path == "/api/health":
                cb.state(["disabled"])
            self.ep[path] = v
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(12, 0))
        self.b_save = ttk.Button(bar, text="Kuralları kaydet", style="Primary.TButton", command=self.save)
        self.b_save.pack(side="right")
        ttk.Button(bar, text="Geri al", command=self.refresh).pack(side="right", padx=(0, 6))

        T.section(right, "Servis ve erişim anahtarı").pack(fill="x", pady=(0, 6))
        info = ttk.Frame(right)
        info.pack(fill="x")
        self.lbl_srv = ttk.Label(info, text="", style="Value.TLabel")
        self.lbl_srv.grid(row=0, column=0, sticky="w")
        self.lbl_fp = ttk.Label(info, text="", style="Value.TLabel")
        self.lbl_fp.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.b_rot = ttk.Button(info, text="Token yenile…", command=self.rotate)
        self.b_rot.grid(row=0, column=1, rowspan=2, sticky="e", padx=(20, 0))
        info.columnconfigure(0, weight=1)
        ttk.Label(right, text="Token yenilendiğinde çalışan servis yeni anahtarı hemen kullanır; harici EFB / tablet "
                              "istemcilerine yeni token dağıtılmalıdır.", style="Muted.TLabel", wraplength=560,
                  justify="left").pack(anchor="w", pady=(4, 0))
        T.section(right, "Reddedilen istekler").pack(fill="x", pady=(14, 4))
        self.tv = T.tree(right, [("ts", "Zaman", 140, "w"), ("ip", "IP", 110, "w"), ("path", "Uç nokta", 130, "w"),
                                 ("r", "Gerekçe", 220, "w")], 12)
        self.tv.holder.pack(fill="both", expand=True)
        if not self.manage:
            for b in (self.b_save, self.b_rot):
                b.state(["disabled"])

    def refresh(self) -> None:
        cfg = FirewallConfig.load()
        self.enabled.set(cfg.enabled)
        self.lockdown.set(cfg.lockdown)
        self.rate.set(cfg.rate_per_min)
        T.write_lines(self.ips, cfg.allow_ips)
        self.ips.configure(state="normal" if self.manage else "disabled")
        for p, v in self.ep.items():
            v.set(cfg.endpoints.get(p, True))
        run = self.soc.bridge_running
        self.lbl_srv.configure(text=f"Köprü servisi: {'çalışıyor' if run else 'kapalı'}  (127.0.0.1:{bridge.DEFAULT_PORT})",
                               foreground=T.OK if run else T.MUTED)
        self.lbl_fp.configure(text=f"Token parmak izi: {bridge.token_fingerprint()}")
        self.tv.delete(*self.tv.get_children())
        for r in reversed(AuditLog().read()):
            if r.get("event") == "BRIDGE_DENIED":
                d = r.get("details") or {}
                self.tv.insert("", "end", values=(r.get("ts", "").replace("T", " "), d.get("ip", "—"), d.get("path", ""),
                                                  DENY_TEXT.get(d.get("reason", "token"), d.get("reason", ""))),
                               tags=("TA",))
                if len(self.tv.get_children()) >= 300:
                    break

    def save(self) -> None:
        if not self.app.require("security.manage"):
            return
        try:
            rate = int(self.rate.get())
        except ValueError:
            mb.showerror("Geçersiz değer", "İstek sınırı tam sayı olmalı.", parent=self)
            return
        cfg = FirewallConfig(enabled=self.enabled.get(), lockdown=self.lockdown.get(),
                             allow_ips=self.ips.get("1.0", "end").split(), rate_per_min=rate,
                             endpoints={p: v.get() for p, v in self.ep.items()})
        if cfg.lockdown and not mb.askyesno("Acil kilit", "Acil kilit tüm harici entegrasyonları (EFB, tablet) durdurur. "
                                            "Devam edilsin mi?", parent=self):
            return
        try:
            diff = cfg.save(self.app.actor_id, AuditLog())
        except FirewallError as ex:
            mb.showerror("Kaydedilemedi", str(ex), parent=self)
            return
        mb.showinfo("Güvenlik duvarı", f"{len(diff)} ayar değişti; çalışan servis bir sonraki istekte uygular."
                    if diff else "Değişiklik yok.", parent=self)
        self.refresh()

    def rotate(self) -> None:
        if not self.app.require("security.manage"):
            return
        if mb.askyesno("Token yenile", "Köprü erişim token'ı yenilensin mi?\nMevcut token ile yapılan istekler reddedilecek.",
                       parent=self):
            bridge.rotate_token(self.app.actor_id)
            self.refresh()


# ================================================================= politika
class PolicyTab(_Tab):
    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        self.readonly_note(self)
        cols = ttk.Frame(self)
        cols.pack(fill="both", expand=True)
        form = ttk.Frame(cols)
        form.pack(side="left", fill="y", padx=(0, 24))
        T.section(form, "Kimlik doğrulama ve oturum").pack(fill="x", pady=(0, 6))
        grid = ttk.Frame(form)
        grid.pack(fill="x")
        self.sp = {}
        for r, (key, (lo, hi, label)) in enumerate(LIMITS.items()):
            ttk.Label(grid, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 14), pady=3)
            sp = ttk.Spinbox(grid, from_=lo, to=hi, width=7)
            sp.grid(row=r, column=1, sticky="e", pady=3)
            ttk.Label(grid, text=f"{lo}–{hi}", style="Muted.TLabel", font=T.FONTS["small"]).grid(row=r, column=2, sticky="w",
                                                                                                  padx=(8, 0))
            self.sp[key] = sp
        T.section(form, "Kritik işlemler").pack(fill="x", pady=(16, 6))
        self.v_four = tk.BooleanVar(value=False)
        self.cb_four = ttk.Checkbutton(form, text="Dört göz ilkesi: rol değişikliği, hesap silme ve politika değişikliği "
                                                  "ikinci yetkilinin onayıyla", variable=self.v_four)
        self.cb_four.pack(anchor="w")
        T.section(form, "İstasyon kısıtı").pack(fill="x", pady=(16, 6))
        ttk.Label(form, text="Oturum açılabilecek istasyonlar (boş = tüm istasyonlar).\nSatır başına bir bilgisayar adı.",
                  style="Muted.TLabel", justify="left").pack(anchor="w")
        self.hosts = T.text_box(form, height=5)
        self.hosts.configure(width=40)
        self.hosts.pack(fill="x", pady=(4, 4))
        row = ttk.Frame(form)
        row.pack(fill="x")
        ttk.Label(row, text=f"Bu istasyon: {this_station()}", style="Value.TLabel").pack(side="left")
        self.b_add = ttk.Button(row, text="Bu istasyonu ekle", command=self.add_this)
        self.b_add.pack(side="right")
        bar = ttk.Frame(form)
        bar.pack(fill="x", pady=(16, 0))
        self.b_save = ttk.Button(bar, text="Politikayı kaydet", style="Primary.TButton", command=self.save)
        self.b_save.pack(side="right")
        ttk.Button(bar, text="Geri al", command=self.refresh).pack(side="right", padx=(0, 6))

        notes = ttk.Frame(cols)
        notes.pack(side="left", fill="both", expand=True)
        T.section(notes, "Uygulama").pack(fill="x", pady=(0, 6))
        T.write_lines(t := T.text_box(notes, height=18), [
            ("Politika tüm istasyonlarda bir sonraki girişte geçerli olur.", "h"), "",
            "Hatalı deneme sınırı ve kilit süresi: sınır aşıldığında hesap belirtilen süre kilitlenir; kilidi "
            "siber güvenlik veya yönetici erken kaldırabilir.", "",
            "PIN geçerlilik süresi: süresi dolan PIN ile girişte yeni PIN belirlemek zorunludur.", "",
            "Ekran kilidi: belirtilen süre işlem yapılmazsa ekran kilitlenir; operasyon ve uyarılar arka planda "
            "çalışmaya devam eder, kilit PIN ile açılır.", "",
            "Azami oturum süresi: aşıldığında oturum kapatılır ve yeniden giriş istenir.", "",
            "Mesai dışı saatler: bu aralıktaki girişler tehdit analizinde işaretlenir.", "",
            "Dört göz ilkesi: açıkken rol değişikliği, hesap silme ve bu politikanın değiştirilmesi, aynı yetkiye "
            "sahip ikinci bir personelin sicil ve PIN onayıyla yapılır; onaylayan kayda geçer. Açmak için bu yetkiye "
            "sahip en az iki aktif personel gerekir.", "",
            "İstasyon kısıtı: listede olmayan bilgisayarlardan giriş reddedilir ve yüksek önem bulgusu üretilir.",
            ("Kendinizi dışarıda bırakmamak için, bu istasyon listede değilse kayıt reddedilir.", "warn")])
        t.pack(fill="both", expand=True)
        if not self.manage:
            for b in (self.b_save, self.b_add, self.cb_four):
                b.state(["disabled"])

    def refresh(self) -> None:
        pol = SecurityPolicy.load()
        for k, sp in self.sp.items():
            sp.set(getattr(pol, k))
        self.v_four.set(pol.four_eyes)
        T.write_lines(self.hosts, pol.workstation_allowlist)
        self.hosts.configure(state="normal" if self.manage else "disabled")

    def add_this(self) -> None:
        cur = self.hosts.get("1.0", "end").split()
        if this_station() not in cur:
            self.hosts.insert("end", this_station() + "\n")

    def save(self) -> None:
        if not self.app.require("security.manage"):
            return
        try:
            vals = {k: int(sp.get()) for k, sp in self.sp.items()}
        except ValueError:
            mb.showerror("Geçersiz değer", "Tüm alanlar tam sayı olmalı.", parent=self)
            return
        pol = SecurityPolicy(**vals, four_eyes=self.v_four.get(), workstation_allowlist=self.hosts.get("1.0", "end").split())
        try:
            pol.validate()
        except PolicyError as ex:
            mb.showerror("Kaydedilemedi", str(ex), parent=self)
            return
        if not pol.station_allowed(this_station()):
            mb.showerror("Kaydedilemedi", f"Bu istasyon ({this_station()}) izin listesinde değil. Kaydedilirse bu "
                                          "bilgisayardan giriş yapılamaz.", parent=self)
            return
        out: dict = {}
        old = SecurityPolicy.load()
        changed = [k for k in vars(pol) if getattr(pol, k) != getattr(old, k)]
        if not changed:
            mb.showinfo("Erişim politikası", "Değişiklik yok.", parent=self)
            return
        summary = "Erişim politikası: " + ", ".join(self._label(k) for k in changed)
        try:
            if not run_with_cosign(self, "Erişim politikası değişikliği", summary,
                                   lambda c: out.update(diff=pol.save(self.app.actor_id, AuditLog(), cosign=c))):
                return
        except (PolicyError, AccountError) as ex:
            mb.showerror("Kaydedilemedi", str(ex), parent=self)
            return
        diff = out.get("diff") or {}
        mb.showinfo("Erişim politikası", "Değişiklikler kaydedildi:\n\n" + "\n".join(
            f"{self._label(k)}: {self._fmt(a)} → {self._fmt(b)}" for k, (a, b) in diff.items())
            if diff else "Değişiklik yok.", parent=self)
        self.refresh()

    @staticmethod
    def _label(key: str) -> str:
        if key in LIMITS:
            return LIMITS[key][2]
        return {"four_eyes": "Dört göz ilkesi", "workstation_allowlist": "İstasyon izin listesi"}.get(key, key)

    @staticmethod
    def _fmt(v) -> str:
        if isinstance(v, bool):
            return "açık" if v else "kapalı"
        if isinstance(v, list):
            return ", ".join(v) or "—"
        return str(v)


# ================================================================= bütünlük
class IntegrityTab(_Tab):
    def __init__(self, parent, soc):
        super().__init__(parent, soc)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        self.lbl = ttk.Label(bar, text="", style="Value.TLabel")
        self.lbl.pack(side="left")
        self.b_base = ttk.Button(bar, text="Taban çizgisini güncelle…", command=self.baseline)
        self.b_base.pack(side="right")
        ttk.Button(bar, text="Doğrula", style="Primary.TButton", command=self.verify).pack(side="right", padx=(0, 6))
        self.sub = ttk.Label(self, text="", style="Muted.TLabel")
        self.sub.pack(anchor="w", pady=(0, 6))
        self.tv = T.tree(self, [("f", "Dosya", 520, "w"), ("st", "Durum", 160, "w")], 10)
        self.tv.holder.pack(fill="both", expand=True)
        T.section(self, "Kayıt zincirleri").pack(fill="x", pady=(12, 4))
        self.chains = ttk.Label(self, text="", style="Value.TLabel")
        self.chains.pack(anchor="w")
        T.section(self, "İstemci koruması").pack(fill="x", pady=(12, 4))
        self.client = ttk.Label(self, text="", style="Value.TLabel")
        self.client.pack(anchor="w")
        self.signs = ttk.Label(self, text="", style="Value.TLabel", justify="left")
        self.signs.pack(anchor="w", pady=(2, 0))
        ttk.Label(self, style="Muted.TLabel", wraplength=900, justify="left",
                  text="Merkezi sunucu modunda sürüm, program özeti ve işaretler oturum açarken sunucuya bildirilir; "
                       "sunucu eski veya onaysız programı reddedebilir. Kurulum klasörünün korunması işletim sistemi "
                       "uygulama denetimiyle yapılır (docs/ISTEMCI_KORUMASI.md).").pack(anchor="w", pady=(4, 0))
        if not self.manage:
            self.b_base.state(["disabled"])

    def refresh(self) -> None:
        rep = self.soc.integrity_report
        self.tv.delete(*self.tv.get_children())
        if rep is None:
            self.lbl.configure(text="Doğrulama yapılmadı", foreground=T.MUTED)
            self.sub.configure(text="")
        elif not rep.has_baseline:
            self.lbl.configure(text="Taban çizgisi bulunmuyor", foreground=T.CAUTION)
            self.sub.configure(text=f"{rep.total} program dosyası izleniyor. Onaylı kurulumdan sonra taban çizgisi alın.")
        else:
            n = len(rep.modified) + len(rep.added) + len(rep.removed)
            self.lbl.configure(text="Program dosyaları taban çizgisiyle uyumlu" if rep.ok else f"{n} dosyada sapma",
                               foreground=T.OK if rep.ok else T.WARNING)
            self.sub.configure(text=f"Taban çizgisi {rep.baseline_ts.replace('T', ' ')} — {rep.baseline_by}   ·   "
                                    f"{rep.total} dosya izleniyor")
            for f in rep.modified:
                self.tv.insert("", "end", values=(f, "Değiştirilmiş"), tags=("RA",))
            for f in rep.added:
                self.tv.insert("", "end", values=(f, "Taban çizgisinde yok"), tags=("TA",))
            for f in rep.removed:
                self.tv.insert("", "end", values=(f, "Silinmiş"), tags=("RA",))
        ok, bad, total = AuditLog().verify()
        cok, cbad, ctotal = CommsLog().verify()
        self.chains.configure(text=f"Denetim kaydı: {'BÜTÜN' if ok else f'KIRIK (#{bad})'} — {total} kayıt      "
                                   f"Görüşme kaydı: {'BÜTÜN' if cok else f'KIRIK (#{cbad})'} — {ctotal} kayıt",
                              foreground=T.OK if ok and cok else T.WARNING)
        info = client_guard.client_info()
        dig = info["digest"]
        self.client.configure(text=f"Sürüm {info['version']}   ·   program özeti "
                                   f"{dig[:12] + '…' + dig[-6:] if dig else 'hesaplanamadı'}   ·   {info['platform']}")
        lines = [f"Kurcalama işareti: {client_guard.describe(c)}" for c in info["signs"]]
        lines += [f"Sıkılaştırma önerisi: {client_guard.describe(c)}" for c in info["hardening"] if c != "source"]
        self.signs.configure(text="\n".join(lines) or "Kurcalama işareti yok.",
                             foreground=T.WARNING if info["signs"] else (T.CAUTION if lines else T.OK))

    def verify(self) -> None:
        self.soc.integrity_report = integrity.check(audit=AuditLog(), by=self.app.actor_id)
        self.soc.refresh()

    def baseline(self) -> None:
        if not self.app.require("security.manage"):
            return
        if mb.askyesno("Taban çizgisi", "Mevcut program dosyaları onaylı sürüm olarak kaydedilecek.\n"
                       "Yalnızca doğrulanmış bir kurulum veya güncellemeden sonra yapın. Devam edilsin mi?", parent=self):
            integrity.save_baseline(self.app.actor_id, AuditLog())
            self.verify()


# ================================================================= merkez
class SecurityCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.integrity_report = None
        self.bridge_running = False
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tabs: dict[str, _Tab] = {}
        for key, title, cls in [("status", "Durum", StatusTab), ("sessions", "Oturumlar ve hesaplar", SessionsTab),
                                ("firewall", "Köprü güvenlik duvarı", FirewallTab), ("policy", "Erişim politikası", PolicyTab),
                                ("integrity", "Program bütünlüğü", IntegrityTab)]:
            t = cls(self.nb, self)
            self.nb.add(t, text=title)
            self.tabs[key] = t
        if get_store().mode == "server":
            t = ServerTab(self.nb, self)
            self.nb.insert(1, t, text="Sunucu durumu")
            self.tabs["server"] = t
        mx = ttk.Frame(self.nb, padding=12)
        PermissionMatrix(mx).pack(fill="both", expand=True)
        self.nb.add(mx, text="Yetki matrisi")
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._refresh_current())
        self.integrity_report = integrity.check()
        self._probe()

    def _probe(self) -> None:
        def work():
            self.bridge_running = bridge.probe()
            self.after(0, lambda: self.winfo_exists() and self.refresh())
        threading.Thread(target=work, daemon=True).start()

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def _refresh_current(self) -> None:
        cur = self.nb.select()
        for t in self.tabs.values():
            if str(t) == cur:
                t.refresh()

    def refresh(self) -> None:
        for t in self.tabs.values():
            t.refresh()

    def on_show(self) -> None:
        self._probe()
