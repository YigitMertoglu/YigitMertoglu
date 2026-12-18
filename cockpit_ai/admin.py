"""GÖKVATAN Personel Yönetim Paneli.

GUI:  python admin_app.py
CLI:  python admin_app.py --list
      python admin_app.py --create 1001 "Ayşe Yılmaz" captain
      python admin_app.py --verify-audit
Yalnızca 'admin.users' iznine sahip (Sistem Yöneticisi) hesaplar GUI'ye girebilir.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime

from .accounts import AccountError, AccountStore
from .audit import AuditLog
from .permissions import ROLES, Actor


# ------------------------------------------------------------------ CLI
def _cli(args) -> int:
    store = AccountStore()
    if args.list:
        print(f"{'SİCİL':<10}{'AD SOYAD':<26}{'ROL':<24}{'DURUM':<10}SON GİRİŞ")
        for a in store.list():
            durum = "aktif" if a.active else "pasif"
            if a.locked_until > datetime.now().timestamp():
                durum = "kilitli"
            print(f"{a.staff_id:<10}{a.full_name:<26}{ROLES[a.role][0]:<24}{durum:<10}{a.last_login or '-'}")
        return 0
    if args.verify_audit:
        ok, bad, total = AuditLog().verify()
        print(f"Denetim kaydı: {total} kayıt — " + ("BÜTÜN" if ok else f"KIRIK (ilk bozuk kayıt #{bad})"))
        return 0 if ok else 2
    if args.create:
        sid, name, role = args.create
        if not store.empty:
            # Mevcut sistemde hesap açmak için yönetici doğrulaması şart
            admin_id = input("Yönetici sicil no: ").strip()
            try:
                actor = store.authenticate(admin_id, getpass.getpass("Yönetici PIN: "))
            except AccountError as ex:
                print(f"HATA: {ex}")
                return 1
            if not actor.can("admin.users"):
                print("HATA: Bu işlem için Sistem Yöneticisi yetkisi gerekir.")
                return 1
            by = actor.staff_id
        else:
            by = "cli-first-run"
            if role != "admin":
                role = "admin"
                print("İlk hesap olduğu için rol 'admin' olarak ayarlandı.")
        pin = getpass.getpass(f"{sid} için PIN (6-12 hane): ")
        if pin != getpass.getpass("PIN (tekrar): "):
            print("HATA: PIN'ler eşleşmiyor.")
            return 1
        try:
            store.create(sid, name, role, pin, by=by, must_change_pin=by != "cli-first-run")
        except AccountError as ex:
            print(f"HATA: {ex}")
            return 1
        print(f"Hesap oluşturuldu: {sid} ({ROLES[role][0]})")
        return 0
    return -1


# ------------------------------------------------------------------ GUI
def _gui() -> None:
    import tkinter as tk
    import tkinter.messagebox as mb
    from tkinter import ttk

    from gokvatan.ui import theme as T
    from gokvatan.ui.safety import AuditTool

    from .ui import CockpitLogin

    root = tk.Tk()
    T.setup(root)
    root.title("GÖKVATAN — Personel ve erişim yönetimi")
    root.geometry("1040x640")
    root.minsize(900, 520)
    root.configure(bg=T.BG)
    root.withdraw()
    store = AccountStore()

    class AccountForm(T.Dialog):
        """Yeni personel / rol değişikliği / geçici PIN formu."""

        def __init__(self, title, fields, on_ok):
            super().__init__(root, title, modal=True, resizable=False)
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

        def _ok(self):
            vals = {}
            for k, w in self.w.items():
                if isinstance(w, ttk.Combobox):
                    vals[k] = list(ROLES)[w.current()]
                else:
                    vals[k] = w.get().strip()
            try:
                self.on_ok(vals)
            except AccountError as ex:
                self.msg.configure(text=str(ex))
                return
            self.close()

    def build(actor: Actor) -> None:
        root.deiconify()
        root.title(f"GÖKVATAN — Personel ve erişim yönetimi   ·   {actor.staff_id} {actor.full_name}")
        head = ttk.Frame(root, style="Panel.TFrame", padding=(14, 9))
        head.pack(fill="x")
        ttk.Label(head, text="Personel ve erişim yönetimi", style="PanelTitle.TLabel").pack(side="left")
        ttk.Label(head, text=f"{actor.staff_id}  {actor.full_name}  ·  {actor.role_label}",
                  style="PanelMuted.TLabel").pack(side="right")
        tk.Frame(root, height=1, bg=T.BORDER).pack(fill="x")
        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="Hesaplar")
        tv = T.tree(tab, [("sicil", "Sicil", 90, "w"), ("ad", "Ad soyad", 220, "w"), ("rol", "Rol", 200, "w"),
                          ("durum", "Durum", 90, "w"), ("son", "Son giriş", 170, "w")], 18, ui_font=True)
        tv.holder.pack(fill="both", expand=True, side="left")

        def refresh() -> None:
            tv.delete(*tv.get_children())
            now = datetime.now().timestamp()
            for a in store.list():
                durum = "Kilitli" if a.locked_until > now else ("Aktif" if a.active else "Pasif")
                tag = "RA" if durum == "Kilitli" else ("dim" if durum == "Pasif" else "")
                tv.insert("", "end", iid=a.staff_id, values=(a.staff_id, a.full_name, ROLES[a.role][0], durum,
                                                             (a.last_login or "—").replace("T", " ")), tags=(tag,))

        def sel():
            s = tv.selection()
            if not s:
                mb.showwarning("Seçim yok", "Listeden bir hesap seçin.", parent=root)
                return None
            return s[0]

        def guarded(fn):
            def inner():
                try:
                    fn()
                except AccountError as ex:
                    mb.showerror("İşlem reddedildi", str(ex), parent=root)
                refresh()
            return inner

        by = actor.staff_id

        def add() -> None:
            def ok(v):
                if v["pin"] != v["pin2"]:
                    raise AccountError("PIN'ler eşleşmiyor.")
                store.create(v["sid"], v["name"], v["role"], v["pin"], by=by, must_change_pin=True)
                refresh()
            AccountForm("Yeni personel", [("sid", "Sicil numarası", ""), ("name", "Ad soyad", ""), ("role", "Rol", "role"),
                                          ("pin", "Geçici PIN", "pin"), ("pin2", "Geçici PIN (tekrar)", "pin")], ok)

        def reset() -> None:
            sid = sel()
            if sid:
                def ok(v):
                    store.reset_pin(sid, v["pin"], by=by)
                    refresh()
                AccountForm(f"Geçici PIN — {sid}", [("pin", "Yeni geçici PIN", "pin")], ok)

        def role() -> None:
            sid = sel()
            if sid:
                def ok(v):
                    store.set_role(sid, v["role"], by=by)
                    refresh()
                AccountForm(f"Rol değiştir — {sid}", [("role", "Yeni rol", "role")], ok)

        @guarded
        def toggle() -> None:
            sid = sel()
            if sid:
                store.set_active(sid, not store.accounts[sid].active, by=by)

        @guarded
        def unlock() -> None:
            sid = sel()
            if sid:
                store.unlock(sid, by=by)

        @guarded
        def delete() -> None:
            sid = sel()
            if sid and mb.askyesno("Hesabı sil", f"{sid} hesabı kalıcı olarak silinsin mi?", parent=root):
                store.delete(sid, by=by)

        side = ttk.Frame(tab, padding=(12, 0, 0, 0))
        side.pack(side="right", fill="y")
        ttk.Button(side, text="Yeni personel…", style="Primary.TButton", command=add, width=20).pack(fill="x")
        ttk.Separator(side).pack(fill="x", pady=10)
        for txt, cmd in [("Geçici PIN ata…", reset), ("Rol değiştir…", role), ("Aktif / pasif", toggle),
                         ("Kilidi kaldır", unlock)]:
            ttk.Button(side, text=txt, command=cmd).pack(fill="x", pady=2)
        ttk.Separator(side).pack(fill="x", pady=10)
        ttk.Button(side, text="Hesabı sil", style="Danger.TButton", command=delete).pack(fill="x")
        refresh()

        app_like = type("AdminCtx", (), {"ops": None, "actor": actor})()
        nb.add(AuditTool(nb, app_like), text="Denetim kaydı")

    CockpitLogin(root, build, root.destroy, store=store, required_permission="admin.users",
                 subtitle="Personel ve erişim yönetimi")
    root.mainloop()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="GÖKVATAN personel yönetimi")
    ap.add_argument("--list", action="store_true", help="Hesapları listele")
    ap.add_argument("--create", nargs=3, metavar=("SICIL", "AD_SOYAD", "ROL"),
                    help=f"Hesap oluştur. Roller: {', '.join(ROLES)}")
    ap.add_argument("--verify-audit", action="store_true", help="Denetim kaydı hash zincirini doğrula")
    args = ap.parse_args(argv)
    rc = _cli(args)
    if rc >= 0:
        sys.exit(rc)
    _gui()
