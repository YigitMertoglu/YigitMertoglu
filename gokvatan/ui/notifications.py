"""Bildirimler modülü: gelen bildirimler ve onay; (yönetici) bildirim kuralları ve e-posta sunucusu."""
from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Optional

from cockpit_ai import notify as N
from cockpit_ai.accounts import AccountStore
from cockpit_ai.permissions import ROLES, role_label

from . import theme as T

LEVEL_TAG = {"ACİL": "RA", "UYARI": "TA", "BİLGİ": ""}
ROLE_SHORT = {"admin": "Yönetici", "ops": "Harekât", "captain": "Kaptan", "atc": "Kule", "technical": "Teknik",
              "ground": "Yer hiz.", "cybersecurity": "Siber", "safety": "Emniyet"}


def _fmt(iso: str, full: bool = False) -> str:
    try:
        d = datetime.fromisoformat(str(iso)[:19])
    except ValueError:
        return "—"
    return d.strftime("%d.%m.%Y %H:%M:%S" if full else "%d.%m %H:%M")


def _send_text(n: dict) -> str:
    if n.get("pending"):
        return "Kuyrukta"
    sends = [s for s in n.get("sends", []) if not s.get("escalated")]
    if not sends:
        return "Bekliyor"
    s = sends[-1]
    return f"Gönderildi ({s.get('to', 0)})" if s.get("ok") else "Gönderilemedi"


# ================================================================= gelen
class InboxTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=10)
        self.app = app
        self.objs: dict[str, dict] = {}
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Göster", style="Muted.TLabel").pack(side="left")
        self.mode = ttk.Combobox(bar, state="readonly", width=20,
                                 values=["Onay bekleyenler", "Son 24 saat", "Son 7 gün", "Son 30 gün"])
        self.mode.current(1)
        self.mode.pack(side="left", padx=(6, 14))
        self.mode.bind("<<ComboboxSelected>>", lambda _e: self.load())
        self.summary = ttk.Label(bar, text="", style="Muted.TLabel")
        self.summary.pack(side="left")
        self.btn_ack = ttk.Button(bar, text="Gördüm, onaylıyorum", style="Primary.TButton", command=self.ack)
        self.btn_ack.pack(side="right")
        ttk.Button(bar, text="Yenile", command=self.load).pack(side="right", padx=(0, 6))
        self.tv = T.tree(self, [("ts", "Zaman", 92, "w"), ("lvl", "Düzey", 56, "w"), ("cat", "Olay türü", 270, "w"),
                                ("sub", "Konu", 280, "w"), ("to", "Alıcı roller", 160, "w"),
                                ("mail", "E-posta", 110, "w"), ("ack", "Onay", 190, "w")], 12, ui_font=True)
        self.tv.holder.pack(fill="x")
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.show())
        self.tv.bind("<Double-1>", lambda _e: self.ack())
        self.detail = T.text_box(self, height=12)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

    def load(self) -> None:
        actor = self.app.actor
        m = self.mode.current()
        items = N.unacknowledged(actor, 72) if m == 0 else N.notifications(actor, (24, 24 * 7, 24 * 30)[m - 1])
        keep = self.tv.selection()
        self.tv.delete(*self.tv.get_children())
        self.objs.clear()
        for n in items:
            if n["acks"]:
                a = n["acks"][0]
                ack = f"{a['name'] or a['staff_id']} {_fmt(a['ts'])[6:]}"
            elif n["level"] == "BİLGİ":
                ack = "Gerekmez"
            else:
                ack = "BEKLİYOR" + ("  · üst kademeye iletildi" if n.get("escalated") else "")
            tag = LEVEL_TAG.get(n["level"], "") if not n["acks"] else "dim"
            iid = self.tv.insert("", "end", iid=n["id"], tags=(tag,) if tag else (), values=(
                _fmt(n["ts"]), n["level"], N.category_title(n["category"]), n["subject"],
                N.roles_text(n.get("roles", [])), _send_text(n), ack))
            self.objs[iid] = n
        for iid in keep:
            if self.tv.exists(iid):
                self.tv.selection_set(iid)
        waiting = sum(1 for n in items if not n["acks"] and n["level"] != "BİLGİ")
        scope = "tüm bildirimler" if actor.can("notify.manage") else "size ve rolünüze gelenler"
        self.summary.configure(text=f"{len(items)} bildirim · {waiting} onay bekliyor · {scope}")
        if not self.tv.selection():
            T.write_lines(self.detail, [("Ayrıntı için bir bildirim seçin. Onaylamak için çift tıklayın.", "muted")])

    def _sel(self) -> Optional[dict]:
        s = self.tv.selection()
        return self.objs.get(s[0]) if s else None

    def show(self) -> None:
        n = self._sel()
        if not n:
            return
        lines = [(f"{n['level']} — {n['subject']}", "h"),
                 f"Olay türü : {N.category_title(n['category'])}",
                 f"Zaman     : {_fmt(n['ts'], True)}   istasyon {n.get('host', '')}",
                 f"Referans  : {n['id']}   kayıt {n.get('ref_hash') or 'kuyrukta'}",
                 f"Alıcılar  : {N.roles_text(n.get('roles', []))}  ({len(n.get('staff', []))} personel, "
                 f"{n.get('mail_to', 0)} e-posta adresi)", "", ("AYRINTI", "h"), *n.get("body", "").splitlines(), "",
                 ("E-POSTA GÖNDERİMİ", "h")]
        for s in n.get("sends", []):
            pre = "Üst kademe" if s.get("escalated") else "İlk ileti"
            lines.append((f"{_fmt(s['ts'], True)}  {pre}: " + (f"{s.get('to')} alıcıya gönderildi" if s.get("ok")
                          else f"gönderilemedi — {s.get('error', '')}"), "" if s.get("ok") else "warn"))
        if not n.get("sends"):
            lines.append(("Henüz gönderim kaydı yok.", "muted"))
        lines += ["", ("ONAY", "h")]
        for a in n["acks"]:
            lines.append((f"{_fmt(a['ts'], True)}  {a['name']} ({a['staff_id']}, {role_label(a['role'])})", "ok"))
        if not n["acks"]:
            lines.append(("Onaylanmadı." if n["level"] != "BİLGİ" else "Bilgi bildirimi; onay gerekmez.",
                          "bad" if n["level"] == "ACİL" else "muted"))
        esc = n.get("escalated")
        if esc:
            lines += ["", (f"{_fmt(esc['ts'], True)}  {esc.get('minutes')} dk içinde onaylanmadığı için "
                           f"{N.roles_text(esc.get('roles', []))} rolüne iletildi.", "warn")]
        T.write_lines(self.detail, lines)

    def ack(self) -> None:
        n = self._sel()
        if not n:
            mb.showwarning("Seçim yok", "Onaylamak için bir bildirim seçin.", parent=self)
            return
        try:
            N.acknowledge(self.app.actor, n["id"])
        except N.NotifyError as ex:
            mb.showerror("Onay", str(ex), parent=self)
            return
        self.load()
        if self.tv.exists(n["id"]):
            self.tv.selection_set(n["id"])
            self.show()
        self.app._last_badge = 0.0


# ================================================================= kurallar
class RulesTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=10)
        self.app = app
        rules = N.load_rules()
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.v_on = tk.BooleanVar(value=rules["enabled"])
        ttk.Checkbutton(top, text="Olay bildirimi etkin", variable=self.v_on).grid(row=0, column=0, sticky="w")
        ttk.Label(top, text="Aynı olay tekrar bildirilmez (dk)", style="Muted.TLabel").grid(row=0, column=1, padx=(30, 6))
        self.v_dedupe = tk.StringVar(value=str(rules["dedupe_minutes"]))
        ttk.Spinbox(top, from_=1, to=240, width=5, textvariable=self.v_dedupe).grid(row=0, column=2)
        ttk.Label(top, text="Onaylanmazsa üst kademeye ilet (dk)", style="Muted.TLabel").grid(row=0, column=3, padx=(30, 6))
        self.v_esc = tk.StringVar(value=str(rules["escalation_minutes"]))
        ttk.Spinbox(top, from_=1, to=120, width=5, textvariable=self.v_esc).grid(row=0, column=4)
        ttk.Label(top, text="Üst kademe rolleri", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.v_esc_roles = {}
        box = ttk.Frame(top)
        box.grid(row=1, column=1, columnspan=5, sticky="w", padx=(30, 0), pady=(10, 0))
        for r in ROLES:
            v = tk.BooleanVar(value=r in rules["escalation_roles"])
            ttk.Checkbutton(box, text=ROLE_SHORT[r], variable=v).pack(side="left", padx=(0, 6))
            self.v_esc_roles[r] = v

        T.section(self, "Olay türleri ve alıcılar").pack(fill="x", pady=(16, 6))
        grid = ttk.Frame(self)
        grid.pack(fill="x")
        heads = ["Açık", "Olay türü", "Düzey"] + [ROLE_SHORT[r] for r in ROLES] + ["Yükselt", "Ek adresler (virgülle)", "Adresi olan"]
        for c, h in enumerate(heads):
            ttk.Label(grid, text=h, style="Section.TLabel").grid(row=0, column=c, sticky="w", padx=(0, 8), pady=(0, 4))
        grid.columnconfigure(len(heads) - 2, weight=1)
        self.rows: dict[str, dict] = {}
        for i, (cat, (title, lvl, _roles, _on)) in enumerate(N.CATEGORIES.items(), 1):
            r = rules["categories"][cat]
            row = {"enabled": tk.BooleanVar(value=r["enabled"]), "escalate": tk.BooleanVar(value=r["escalate"]),
                   "roles": {k: tk.BooleanVar(value=k in r["roles"]) for k in ROLES}}
            ttk.Checkbutton(grid, variable=row["enabled"]).grid(row=i, column=0, sticky="w")
            ttk.Label(grid, text=title).grid(row=i, column=1, sticky="w", padx=(0, 10), pady=3)
            ttk.Label(grid, text=lvl, foreground={"ACİL": T.WARNING, "UYARI": T.CAUTION}.get(lvl, T.MUTED)).grid(
                row=i, column=2, sticky="w", padx=(0, 10))
            for c, k in enumerate(ROLES, 3):
                ttk.Checkbutton(grid, variable=row["roles"][k], command=self._coverage).grid(row=i, column=c)
            ttk.Checkbutton(grid, variable=row["escalate"]).grid(row=i, column=3 + len(ROLES))
            e = ttk.Entry(grid)
            e.insert(0, ", ".join(r["emails"]))
            e.grid(row=i, column=4 + len(ROLES), sticky="ew", padx=(8, 8))
            row["emails"] = e
            lbl = ttk.Label(grid, text="", style="Muted.TLabel", width=12)
            lbl.grid(row=i, column=5 + len(ROLES), sticky="w")
            row["cov"] = lbl
            self.rows[cat] = row

        self.msg = ttk.Label(self, text="", foreground=T.WARNING, wraplength=1100, justify="left")
        self.msg.pack(anchor="w", pady=(10, 0))
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="Kaydet", style="Primary.TButton", command=self.save).pack(side="right")
        ttk.Button(bar, text="Geri al", command=self.reload).pack(side="right", padx=(0, 6))
        ttk.Label(self, text="Bildirim, işaretli rollerdeki aktif personelin Personel ve erişim modülünde tanımlı e-posta "
                             "adreslerine ve ek adreslere gönderilir; alıcılar birbirini görmez. Her bildirim programda "
                             "da Bildirimler ekranına düşer. ACİL düzeydeki bildirim süresinde onaylanmazsa üst kademe "
                             "rollerine iletilir. Kurallar tüm istasyonlar için ortaktır.",
                  style="Muted.TLabel", wraplength=1100, justify="left").pack(anchor="w", pady=(14, 0))
        self._coverage()

    def _coverage(self) -> None:
        try:
            accs = [a for a in AccountStore().list() if a.active]
        except Exception:
            return
        for row in self.rows.values():
            roles = [k for k, v in row["roles"].items() if v.get()]
            ppl = [a for a in accs if a.role in roles]
            have = sum(1 for a in ppl if a.email)
            row["cov"].configure(text=f"{have} / {len(ppl)} kişi" if ppl else "—",
                                 foreground=T.CAUTION if ppl and have < len(ppl) else T.MUTED)

    def _collect(self) -> dict:
        try:
            ded, esc = int(self.v_dedupe.get()), int(self.v_esc.get())
        except ValueError:
            ded, esc = -1, -1
        return {"enabled": self.v_on.get(), "dedupe_minutes": ded, "escalation_minutes": esc,
                "escalation_roles": [r for r, v in self.v_esc_roles.items() if v.get()],
                "categories": {cat: {"enabled": row["enabled"].get(), "escalate": row["escalate"].get(),
                                     "roles": [k for k, v in row["roles"].items() if v.get()],
                                     "emails": [x.strip() for x in row["emails"].get().replace(";", ",").split(",")]}
                               for cat, row in self.rows.items()}}

    def save(self) -> None:
        try:
            N.save_rules(self._collect(), self.app.actor)
        except (N.NotifyError, PermissionError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return
        self.msg.configure(text=f"Kurallar kaydedildi ({datetime.now():%H:%M:%S}).", foreground=T.OK)
        self._coverage()

    def reload(self) -> None:
        rules = N.load_rules()
        self.v_on.set(rules["enabled"])
        self.v_dedupe.set(str(rules["dedupe_minutes"]))
        self.v_esc.set(str(rules["escalation_minutes"]))
        for r, v in self.v_esc_roles.items():
            v.set(r in rules["escalation_roles"])
        for cat, row in self.rows.items():
            c = rules["categories"][cat]
            row["enabled"].set(c["enabled"])
            row["escalate"].set(c["escalate"])
            for k, v in row["roles"].items():
                v.set(k in c["roles"])
            row["emails"].delete(0, "end")
            row["emails"].insert(0, ", ".join(c["emails"]))
        self.msg.configure(text="")
        self._coverage()


# ================================================================= sunucu
class SmtpTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=10)
        self.app = app
        cfg = N.load_smtp()
        b = ttk.Frame(self)
        b.pack(fill="x")
        self.v_on = tk.BooleanVar(value=cfg["enabled"])
        ttk.Checkbutton(b, text="E-posta gönderimi etkin", variable=self.v_on).grid(row=0, column=0, columnspan=2,
                                                                                  sticky="w", pady=(0, 8))
        self.e_host, self.e_port, self.e_user = ttk.Entry(b, width=40), ttk.Entry(b, width=8), ttk.Entry(b, width=40)
        self.e_pw, self.e_sender, self.e_name = ttk.Entry(b, width=40, show="•"), ttk.Entry(b, width=40), ttk.Entry(b, width=40)
        self.sec = ttk.Combobox(b, state="readonly", width=34, values=list(N.SECURITY_MODES.values()))
        self.sec.current(list(N.SECURITY_MODES).index(cfg["security"]))
        self.sec.bind("<<ComboboxSelected>>", self._sec_changed)
        for e, v in ((self.e_host, cfg["host"]), (self.e_port, str(cfg["port"])), (self.e_user, cfg["user"]),
                     (self.e_sender, cfg["sender"]), (self.e_name, cfg["sender_name"])):
            e.insert(0, v)
        T.form_grid(b, [("Sunucu adresi", self.e_host), ("Port", self.e_port), ("Bağlantı güvenliği", self.sec),
                        ("Kullanıcı adı", self.e_user), ("Parola", self.e_pw), ("Gönderen adresi", self.e_sender),
                        ("Gönderen adı", self.e_name)], start_row=1, label_width=20)
        for w in (self.e_host, self.e_user, self.e_pw, self.e_sender, self.e_name, self.sec):
            w.grid_configure(sticky="w")
        self.e_port.grid_configure(sticky="w")
        self.lbl_pw = ttk.Label(b, text=self._pw_text(cfg), style="Muted.TLabel")
        self.lbl_pw.grid(row=5, column=2, sticky="w", padx=(10, 0))

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(10, 0))
        self.msg = ttk.Label(bar, text="", foreground=T.WARNING)
        self.msg.pack(side="left")
        ttk.Button(bar, text="Kaydet", style="Primary.TButton", command=self.save).pack(side="right")

        T.section(self, "Deneme iletisi").pack(fill="x", pady=(18, 6))
        tb = ttk.Frame(self)
        tb.pack(fill="x")
        ttk.Label(tb, text="Alıcı", style="Muted.TLabel").pack(side="left")
        self.e_test = ttk.Entry(tb, width=36)
        acc = AccountStore().accounts.get(app.actor.staff_id)
        self.e_test.insert(0, acc.email if acc else "")
        self.e_test.pack(side="left", padx=(8, 8))
        self.btn_test = ttk.Button(tb, text="Deneme iletisi gönder", command=self.test)
        self.btn_test.pack(side="left")
        self.lbl_test = ttk.Label(tb, text="", style="Muted.TLabel", wraplength=600)
        self.lbl_test.pack(side="left", padx=(10, 0))

        ttk.Label(self, text="Kurumun kendi e-posta sunucusu kullanılır (Exchange / Microsoft 365, Google Workspace veya "
                             "kurum içi SMTP); ek ücret veya anlaşma gerekmez. Bildirimler için ayrı bir hesap "
                             "(ör. gokvatan@kurum.gov.tr) açılması önerilir. Microsoft 365 için smtp.office365.com:587 "
                             "STARTTLS, Google için smtp.gmail.com:587 STARTTLS ve uygulama parolası kullanılır.\n\n"
                             + ("Merkezi sunucu modu: bu ayar sunucuda saklanır ve bildirimleri sunucu gönderir. Parola "
                                "sunucudan istasyonlara geri gönderilmez, istasyonda tutulmaz ve denetim kaydına "
                                "yazılmaz." if cfg.get("server") else
                                "Bu ayar parola içerdiği için yalnızca bu istasyonda saklanır (dosya yalnızca sahibine "
                                "okunur). Parola denetim kaydına yazılmaz."),
                  style="Muted.TLabel", wraplength=1000, justify="left").pack(anchor="w", pady=(18, 0))

    @staticmethod
    def _pw_text(cfg: dict) -> str:
        return ("Parola kayıtlı; değiştirmek için yazın." if cfg.get("password") or cfg.get("password_set") else
                "Sunucu kimlik doğrulama istiyorsa girin.")

    def _sec_changed(self, _e=None) -> None:
        mode = list(N.SECURITY_MODES)[self.sec.current()]
        port = {"starttls": "587", "ssl": "465", "none": "25"}[mode]
        if self.e_port.get().strip() in ("587", "465", "25", ""):
            self.e_port.delete(0, "end")
            self.e_port.insert(0, port)

    def _cfg(self) -> dict:
        return {"enabled": self.v_on.get(), "host": self.e_host.get(), "port": self.e_port.get(),
                "security": list(N.SECURITY_MODES)[self.sec.current()], "user": self.e_user.get(),
                "password": self.e_pw.get(), "sender": self.e_sender.get(), "sender_name": self.e_name.get().strip()}

    def save(self) -> bool:
        cfg = self._cfg()
        if cfg["security"] == "none" and cfg["enabled"] and not mb.askyesno(
                "Şifresiz bağlantı", "E-posta sunucusuna şifresiz bağlanılacak; parola ve bildirim içeriği ağda açık "
                                     "taşınır. Yalnızca kapalı iç ağ testinde kullanın. Devam edilsin mi?", parent=self):
            return False
        try:
            saved = N.save_smtp(cfg, self.app.actor)
        except (N.NotifyError, PermissionError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return False
        self.e_pw.delete(0, "end")
        self.lbl_pw.configure(text=self._pw_text(saved))
        self.msg.configure(text=f"Kaydedildi ({datetime.now():%H:%M:%S}).", foreground=T.OK)
        return True

    def test(self) -> None:
        if not self.save():
            return
        to = self.e_test.get().strip()
        self.btn_test.configure(state="disabled")
        self.lbl_test.configure(text="Gönderiliyor…", foreground=T.MUTED)

        def work():
            try:
                N.send_test(self.app.actor, to)
                res = (True, f"Deneme iletisi {to} adresine gönderildi. Gelen kutusunu (ve gereksiz klasörünü) "
                             "kontrol edin.")
            except N.NotifyError as ex:
                res = (False, str(ex))
            self.after(0, lambda: self._tested(*res))

        threading.Thread(target=work, daemon=True).start()

    def _tested(self, ok: bool, text: str) -> None:
        if self.winfo_exists():
            self.btn_test.configure(state="normal")
            self.lbl_test.configure(text=text, foreground=T.OK if ok else T.WARNING)


class NotificationsCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tabs: dict[str, ttk.Frame] = {"inbox": InboxTab(self.nb, app)}
        self.nb.add(self.tabs["inbox"], text="Gelen bildirimler")
        if app.has_permission("notify.manage"):
            self.tabs["rules"] = RulesTab(self.nb, app)
            self.tabs["smtp"] = SmtpTab(self.nb, app)
            self.nb.add(self.tabs["rules"], text="Bildirim kuralları")
            self.nb.add(self.tabs["smtp"], text="E-posta sunucusu")

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def on_show(self) -> None:
        self.tabs["inbox"].load()
