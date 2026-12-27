"""Personel ve erişim yönetimi arayüz bileşenleri (gömülebilir).

Hem ana uygulamadaki "Personel ve erişim" modülü hem de bağımsız
admin_app.py aynı bileşenleri kullanır.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Callable, Optional

from gokvatan.ui import theme as T

from .accounts import AccountError, AccountStore, CosignRequired
from .policy import SecurityPolicy
from .permissions import PERMISSIONS, ROLES, Actor, require
from .sessions import SessionRegistry


class AccountForm(T.Dialog):
    """Yeni personel / rol değişikliği / geçici PIN formu."""

    def __init__(self, parent, title: str, fields: list, on_ok: Callable[[dict], None], subtitle: str = ""):
        super().__init__(parent, title, subtitle, modal=True, resizable=False)
        self.on_ok = on_ok
        self.w = {}
        self.body.columnconfigure(1, weight=1)
        for r, (key, label, kind) in enumerate(fields):
            ttk.Label(self.body, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=3)
            if kind == "role":
                w = ttk.Combobox(self.body, state="readonly", width=28, values=[ROLES[k][0] for k in ROLES])
                w.current(0)
            else:
                w = ttk.Entry(self.body, width=30, show="•" if kind == "pin" else "")
            w.grid(row=r, column=1, sticky="ew", pady=3)
            self.w[key] = w
        self.msg = ttk.Label(self.body, text="", foreground=T.WARNING, wraplength=360)
        self.msg.grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.add_button("İptal", self.close)
        self.add_button("Kaydet", self._ok, "primary")
        self.show()
        first = next(iter(self.w.values()))
        first.focus_set()

    def _ok(self):
        vals = {}
        for k, w in self.w.items():
            vals[k] = list(ROLES)[w.current()] if isinstance(w, ttk.Combobox) else w.get().strip()
        try:
            self.on_ok(vals)
        except AccountError as ex:
            self.msg.configure(text=str(ex))
            return
        self.close()


class CosignDialog(T.Dialog):
    """Dört göz ilkesi: ikinci yetkili sicil numarası ve PIN'i ile işlemi onaylar.

    PIN bu pencerede yalnızca işleme eklenir; doğrulamayı yerel modda istasyon, sunucu modunda sunucu yapar.
    """

    def __init__(self, parent, what: str, summary: str, note: str = ""):
        super().__init__(parent, "İkinci yetkili onayı",
                         f"{what} dört göz ilkesi gereği ikinci bir yetkilinin onayını gerektirir. Onaylayan "
                         "personel işlemi yapan kişiden farklı olmalı ve aynı yetkiye sahip olmalıdır.",
                         modal=True, resizable=False)
        self.result: Optional[dict] = None
        self._prev_grab = self.grab_current()
        ttk.Label(self.body, text="İşlem", style="Muted.TLabel").grid(row=0, column=0, sticky="nw", padx=(0, 12), pady=3)
        ttk.Label(self.body, text=summary, style="Value.TLabel", wraplength=340, justify="left").grid(
            row=0, column=1, sticky="w", pady=3)
        self.e_id = ttk.Entry(self.body, width=24)
        self.e_pin = ttk.Entry(self.body, width=24, show="•")
        for r, (label, w) in enumerate([("Onaylayan sicil no", self.e_id), ("PIN", self.e_pin)], start=1):
            ttk.Label(self.body, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=3)
            w.grid(row=r, column=1, sticky="w", pady=3)
        self.msg = ttk.Label(self.body, text=note, foreground=T.WARNING, wraplength=340)
        self.msg.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.add_button("Vazgeç", self.close)
        self.add_button("Onayla", self._ok, "primary")
        self.bind("<Return>", lambda _e: self._ok())
        self.show()
        self.e_id.focus_set()
        self.wait_window(self)

    def _ok(self) -> None:
        sid, pin = self.e_id.get().strip(), self.e_pin.get()
        if not sid or not pin:
            self.msg.configure(text="Sicil numarası ve PIN girilmelidir.")
            return
        self.result = {"staff_id": sid, "pin": pin}
        self.close()

    def close(self) -> None:
        prev = self._prev_grab
        super().close()
        if prev is not None:
            try:
                if prev.winfo_exists():
                    prev.grab_set()
            except tk.TclError:
                pass


def run_with_cosign(parent, what: str, summary: str, fn: Callable[[Optional[dict]], object]) -> bool:
    """fn(cosign) çalıştırır. Dört göz ilkesi açıksa önce ikinci yetkili onayı alınır; sunucu onay isterse
    (ilke bu arada açılmış olabilir) pencere yeniden açılır. Vazgeçilirse False."""
    cosign = None
    if SecurityPolicy.load().four_eyes:
        cosign = CosignDialog(parent, what, summary).result
        if cosign is None:
            return False
    try:
        fn(cosign)
        return True
    except CosignRequired as ex:
        cosign = CosignDialog(parent, what, summary, note=str(ex)).result
        if cosign is None:
            return False
        fn(cosign)
        return True


class PermissionMatrix(ttk.Frame):
    """Rol × izin tablosu (salt okunur)."""

    def __init__(self, parent):
        super().__init__(parent)
        roles = list(ROLES)
        short = {"admin": "Yönetici", "ops": "Harekât", "captain": "Kaptan", "atc": "Kule (ATC)",
                 "technical": "Teknik", "ground": "Yer hiz.", "cybersecurity": "Siber", "safety": "Emniyet"}
        cols = [("grp", "Grup", 76, "w"), ("perm", "İzin", 330, "w")] + \
               [(r, short.get(r, ROLES[r][0]), 84, "center") for r in roles]
        tv = T.tree(self, cols, 20, ui_font=True)
        tv.holder.pack(fill="both", expand=True)
        for perm, (grp, desc) in PERMISSIONS.items():
            tv.insert("", "end", values=[grp, desc] + ["●" if perm in ROLES[r][1] else "" for r in roles])
        ttk.Label(self, text="● izin tanımlı. Rol tanımları en az yetki ilkesine göre sabittir; personele rol "
                             "Personel ve erişim modülünden atanır.", style="Muted.TLabel").pack(anchor="w", pady=(6, 0))


class PersonnelPanel(ttk.Frame):
    """Hesap listesi ve yönetim işlemleri. 'admin.users' gerektirir."""

    def __init__(self, parent, actor: Actor, store: AccountStore = None, on_change: Callable = None):
        super().__init__(parent, padding=(0, 0))
        require(actor, "admin.users")
        self.actor, self.store = actor, store or AccountStore()
        self.sessions = SessionRegistry(audit=self.store.audit)
        self.on_change = on_change

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Ara", style="Muted.TLabel").pack(side="left")
        self.q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.q, width=24)
        e.pack(side="left", padx=(6, 14))
        self.q.trace_add("write", lambda *_: self.refresh())
        ttk.Label(bar, text="Rol", style="Muted.TLabel").pack(side="left")
        self.role_f = ttk.Combobox(bar, state="readonly", width=24, values=["Tümü"] + [ROLES[k][0] for k in ROLES])
        self.role_f.current(0)
        self.role_f.pack(side="left", padx=(6, 0))
        self.role_f.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        self.count = ttk.Label(bar, text="", style="Muted.TLabel")
        self.count.pack(side="right")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        side = ttk.Frame(body, padding=(12, 0, 0, 0))
        side.pack(side="right", fill="y")
        self.tv = T.tree(body, [("sicil", "Sicil", 70, "w"), ("ad", "Ad soyad", 170, "w"), ("rol", "Rol", 165, "w"),
                                ("durum", "Durum", 66, "w"), ("mail", "E-posta", 190, "w"), ("ot", "Oturum", 70, "w"),
                                ("son", "Son giriş", 130, "w"), ("pin", "PIN yaşı", 64, "e")], 18, ui_font=True)
        self.tv.holder.pack(fill="both", expand=True, side="left")
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self._show_perms())

        ttk.Button(side, text="Yeni personel…", style="Primary.TButton", command=self.add, width=24).pack(fill="x")
        ttk.Separator(side).pack(fill="x", pady=10)
        for txt, cmd in [("Geçici PIN ata…", self.reset), ("Rol değiştir…", self.role), ("E-posta adresi…", self.email),
                         ("Aktif / pasif", self.toggle),
                         ("Kilidi kaldır", self.unlock), ("Oturumlarını sonlandır", self.kill_sessions)]:
            ttk.Button(side, text=txt, command=cmd).pack(fill="x", pady=2)
        ttk.Separator(side).pack(fill="x", pady=10)
        ttk.Button(side, text="Hesabı sil", style="Danger.TButton", command=self.delete).pack(fill="x")
        T.section(side, "Rol yetkileri").pack(fill="x", pady=(16, 4))
        self.perms = tk.Text(side, width=26, height=14, bg=T.BG, fg=T.MUTED, relief="flat", wrap="word",
                             font=T.FONTS["small"], highlightthickness=0, state="disabled")
        self.perms.pack(fill="both", expand=True)
        self.refresh()

    # ------------------------------------------------------------ liste
    def refresh(self) -> None:
        self.store.reload()
        tv = self.tv
        keep = tv.selection()
        tv.delete(*tv.get_children())
        now = datetime.now().timestamp()
        q = self.q.get().strip().lower()
        rf = self.role_f.current()
        role_key = list(ROLES)[rf - 1] if rf > 0 else None
        open_s: dict[str, int] = {}
        for s in self.sessions.active():
            open_s[s["staff_id"]] = open_s.get(s["staff_id"], 0) + 1
        n = 0
        for a in self.store.list():
            if q and q not in a.staff_id.lower() and q not in a.full_name.lower():
                continue
            if role_key and a.role != role_key:
                continue
            durum = "Kilitli" if a.locked_until > now else ("Aktif" if a.active else "Pasif")
            tag = "RA" if durum == "Kilitli" else ("dim" if durum == "Pasif" else "")
            ot = f"{open_s[a.staff_id]} açık" if a.staff_id in open_s else "—"
            tv.insert("", "end", iid=a.staff_id, tags=(tag,), values=(
                a.staff_id, a.full_name, ROLES[a.role][0], durum, a.email or "—", ot, (a.last_login or "—").replace("T", " ")[:16],
                f"{self.store.pin_age_days(a)} g"))
            n += 1
        self.count.configure(text=f"{n} / {len(self.store.accounts)} hesap")
        for iid in keep:
            if tv.exists(iid):
                tv.selection_set(iid)
        self._show_perms()

    def _show_perms(self) -> None:
        s = self.tv.selection()
        lines = ""
        if s and s[0] in self.store.accounts:
            role = self.store.accounts[s[0]].role
            lines = ROLES[role][0] + "\n\n" + "\n".join(f"·  {PERMISSIONS[p][1]}" for p in PERMISSIONS if p in ROLES[role][1])
        self.perms.configure(state="normal")
        self.perms.delete("1.0", "end")
        self.perms.insert("end", lines or "Bir hesap seçin.")
        self.perms.configure(state="disabled")

    def _sel(self):
        s = self.tv.selection()
        if not s:
            mb.showwarning("Seçim yok", "Listeden bir hesap seçin.", parent=self)
            return None
        return s[0]

    def _done(self) -> None:
        self.refresh()
        if self.on_change:
            self.on_change()

    def _guard(self, fn) -> None:
        try:
            fn()
        except AccountError as ex:
            mb.showerror("İşlem reddedildi", str(ex), parent=self)
        self._done()

    # ------------------------------------------------------------ işlemler
    @property
    def by(self) -> str:
        return self.actor.staff_id

    def add(self) -> None:
        def ok(v):
            if v["pin"] != v["pin2"]:
                raise AccountError("PIN'ler eşleşmiyor.")
            from .accounts import valid_email
            if v["email"] and not valid_email(v["email"]):
                raise AccountError("Geçersiz e-posta adresi.")
            self.store.create(v["sid"], v["name"], v["role"], v["pin"], by=self.by, must_change_pin=True)
            if v["email"]:
                self.store.set_email(v["sid"], v["email"], by=self.by)
            self._done()
        AccountForm(self, "Yeni personel", [("sid", "Sicil numarası", ""), ("name", "Ad soyad", ""), ("role", "Rol", "role"),
                                            ("email", "E-posta (bildirimler için)", ""),
                                            ("pin", "Geçici PIN", "pin"), ("pin2", "Geçici PIN (tekrar)", "pin")], ok,
                    "Personel ilk girişte geçici PIN'i değiştirmek zorundadır.")

    def reset(self) -> None:
        sid = self._sel()
        if sid:
            def ok(v):
                self.store.reset_pin(sid, v["pin"], by=self.by)
                self._done()
            AccountForm(self, f"Geçici PIN — {sid}", [("pin", "Yeni geçici PIN", "pin")], ok)

    def role(self) -> None:
        sid = self._sel()
        if sid:
            def ok(v):
                acc = self.store.accounts.get(sid)
                summary = f"{sid} {acc.full_name if acc else ''}: {ROLES[acc.role][0] if acc else '?'} → " \
                          f"{ROLES[v['role']][0]}"
                if not run_with_cosign(form, "Rol değişikliği", summary,
                                       lambda c: self.store.set_role(sid, v["role"], by=self.by, cosign=c)):
                    raise AccountError("İkinci yetkili onayı verilmedi; rol değiştirilmedi.")
                self.sessions.revoke_user(sid, self.by, "Rol değişikliği: yeniden giriş gerekli")
                self._done()
            form = AccountForm(self, f"Rol değiştir — {sid}", [("role", "Yeni rol", "role")], ok,
                               "Personelin açık oturumları sonlandırılır; yeni yetkiler bir sonraki girişte geçerli olur.")

    def email(self) -> None:
        sid = self._sel()
        if sid:
            def ok(v):
                self.store.set_email(sid, v["email"], by=self.by)
                self._done()
            form = AccountForm(self, f"E-posta adresi — {sid}", [("email", "Kurumsal e-posta", "")], ok,
                               "Olay bildirimleri bu adrese gönderilir. Silmek için boş bırakın.")
            form.w["email"].insert(0, self.store.accounts[sid].email)

    def toggle(self) -> None:
        sid = self._sel()
        if not sid:
            return
        if sid == self.by:
            mb.showerror("İşlem reddedildi", "Kendi hesabınızı devre dışı bırakamazsınız.", parent=self)
            return

        def fn():
            active = not self.store.accounts[sid].active
            self.store.set_active(sid, active, by=self.by)
            if not active:
                self.sessions.revoke_user(sid, self.by, "Hesap devre dışı bırakıldı")
        self._guard(fn)

    def unlock(self) -> None:
        sid = self._sel()
        if sid:
            self._guard(lambda: self.store.unlock(sid, by=self.by))

    def kill_sessions(self) -> None:
        sid = self._sel()
        if not sid:
            return
        if sid == self.by:
            mb.showerror("İşlem reddedildi", "Kendi oturumunuzu buradan sonlandıramazsınız.", parent=self)
            return
        n = self.sessions.revoke_user(sid, self.by, "Yönetici tarafından sonlandırıldı")
        mb.showinfo("Oturumlar", f"{sid}: {n} oturum sonlandırıldı." if n else f"{sid} için açık oturum yok.", parent=self)
        self._done()

    def delete(self) -> None:
        sid = self._sel()
        if not sid:
            return
        if sid == self.by:
            mb.showerror("İşlem reddedildi", "Kendi hesabınızı silemezsiniz.", parent=self)
            return
        if mb.askyesno("Hesabı sil", f"{sid} hesabı kalıcı olarak silinsin mi?\n\nGeçmiş kayıtlar denetim için saklanır.",
                       parent=self):
            acc = self.store.accounts.get(sid)
            summary = f"{sid} {acc.full_name if acc else ''} ({ROLES[acc.role][0] if acc else '?'}) hesabının silinmesi"

            def fn():
                if run_with_cosign(self, "Hesap silme", summary,
                                   lambda c: self.store.delete(sid, by=self.by, cosign=c)):
                    self.sessions.revoke_user(sid, self.by, "Hesap silindi")
            self._guard(fn)
