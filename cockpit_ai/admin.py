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
    from tkinter import ttk

    from gokvatan.ui import theme as T
    from gokvatan.ui.safety import AuditTool

    from .admin_gui import PermissionMatrix, PersonnelPanel
    from .sessions import SessionRegistry
    from .ui import CockpitLogin

    root = tk.Tk()
    T.setup(root)
    root.title("GÖKVATAN — Personel ve erişim yönetimi")
    root.geometry("1180x680")
    root.minsize(960, 560)
    root.configure(bg=T.BG)
    root.withdraw()
    store = AccountStore()
    state = {}

    def close():
        if state.get("sid"):
            SessionRegistry().close(state["sid"], "app_close")
        root.destroy()

    def build(actor: Actor) -> None:
        state["sid"] = SessionRegistry().open(actor, app="Personel yönetimi")
        root.protocol("WM_DELETE_WINDOW", close)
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
        PersonnelPanel(tab, actor, store).pack(fill="both", expand=True)
        nb.add(tab, text="Hesaplar")
        tab = ttk.Frame(nb, padding=10)
        PermissionMatrix(tab).pack(fill="both", expand=True)
        nb.add(tab, text="Rol ve yetki matrisi")
        app_like = type("AdminCtx", (), {"ops": None, "actor": actor, "root": root})()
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
