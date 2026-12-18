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
        print(f"Denetim kaydı: {total} kayıt — " + ("BÜTÜN ✔" if ok else f"KIRIK ✖ (ilk bozuk kayıt #{bad})"))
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
    import tkinter.simpledialog as sd
    from tkinter import ttk

    from .ui import ACC, BG, BG2, FG, FONT, MUT, CockpitLogin

    root = tk.Tk()
    root.title("GÖKVATAN Personel Yönetimi")
    root.geometry("980x620")
    root.configure(bg=BG)
    root.withdraw()
    store = AccountStore()
    audit = AuditLog()
    state: dict = {"actor": None}

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Treeview", background=BG2, fieldbackground=BG2, foreground=FG, rowheight=26, font=(FONT, 10))
    style.configure("Treeview.Heading", background="#123653", foreground=FG, font=(FONT, 10, "bold"))
    style.configure("TNotebook", background=BG)
    style.configure("TNotebook.Tab", background=BG2, foreground=FG, padding=(14, 6))
    style.map("TNotebook.Tab", background=[("selected", "#1670a8")])

    def build(actor: Actor) -> None:
        state["actor"] = actor
        root.deiconify()
        root.title(f"GÖKVATAN Personel Yönetimi — {actor.full_name}")
        head = tk.Frame(root, bg=BG2, pady=10)
        head.pack(fill="x")
        tk.Label(head, text="PERSONEL VE ERİŞİM YÖNETİMİ", bg=BG2, fg=ACC, font=(FONT, 14, "bold")).pack(side="left", padx=16)
        tk.Label(head, text=f"{actor.full_name} · {actor.role_label}", bg=BG2, fg=MUT, font=(FONT, 9)).pack(side="right", padx=16)

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=12, pady=12)

        # --- Hesaplar sekmesi
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="Hesaplar")
        cols = ("sicil", "ad", "rol", "durum", "son")
        tv = ttk.Treeview(tab, columns=cols, show="headings", selectmode="browse")
        for c, t, w in zip(cols, ("Sicil", "Ad Soyad", "Rol", "Durum", "Son Giriş"), (90, 220, 200, 90, 170)):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        tv.pack(fill="both", expand=True, side="left", padx=(0, 8), pady=4)

        def refresh() -> None:
            tv.delete(*tv.get_children())
            now = datetime.now().timestamp()
            for a in store.list():
                durum = "kilitli" if a.locked_until > now else ("aktif" if a.active else "pasif")
                tv.insert("", "end", iid=a.staff_id, values=(a.staff_id, a.full_name, ROLES[a.role][0], durum, a.last_login or "-"))

        def sel() -> str | None:
            s = tv.selection()
            if not s:
                mb.showwarning("Seçim", "Önce bir hesap seçin.", parent=root)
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

        @guarded
        def add() -> None:
            sid = sd.askstring("Yeni Personel", "Sicil no:", parent=root)
            if not sid:
                return
            name = sd.askstring("Yeni Personel", "Ad soyad:", parent=root)
            if not name:
                return
            keys = list(ROLES)
            role_txt = "\n".join(f"{i + 1}) {ROLES[k][0]}" for i, k in enumerate(keys))
            idx = sd.askinteger("Rol", f"Rol numarası:\n{role_txt}", parent=root, minvalue=1, maxvalue=len(keys))
            if not idx:
                return
            pin = sd.askstring("Geçici PIN", "Geçici PIN (ilk girişte değiştirilecek):", show="●", parent=root)
            if not pin:
                return
            store.create(sid, name, keys[idx - 1], pin, by=by, must_change_pin=True)

        @guarded
        def reset() -> None:
            sid = sel()
            if sid:
                pin = sd.askstring("PIN Sıfırla", f"{sid} için yeni geçici PIN:", show="●", parent=root)
                if pin:
                    store.reset_pin(sid, pin, by=by)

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
        def role() -> None:
            sid = sel()
            if not sid:
                return
            keys = list(ROLES)
            role_txt = "\n".join(f"{i + 1}) {ROLES[k][0]}" for i, k in enumerate(keys))
            idx = sd.askinteger("Rol Değiştir", f"Yeni rol:\n{role_txt}", parent=root, minvalue=1, maxvalue=len(keys))
            if idx:
                store.set_role(sid, keys[idx - 1], by=by)

        @guarded
        def delete() -> None:
            sid = sel()
            if sid and mb.askyesno("Sil", f"{sid} kalıcı olarak silinsin mi?", parent=root):
                store.delete(sid, by=by)

        side = tk.Frame(tab, bg=BG)
        side.pack(side="right", fill="y", pady=4)
        for txt, cmd in [("＋ Personel Ekle", add), ("PIN Sıfırla", reset), ("Rol Değiştir", role),
                         ("Aktif / Pasif", toggle), ("Kilidi Aç", unlock), ("Sil", delete)]:
            tk.Button(side, text=txt, command=cmd, bg="#1670a8" if txt.startswith("＋") else BG2, fg=FG,
                      relief="flat", font=(FONT, 10), width=18, pady=6, cursor="hand2").pack(pady=3)
        refresh()

        # --- Denetim sekmesi
        tab2 = tk.Frame(nb, bg=BG)
        nb.add(tab2, text="Denetim Kaydı")
        bar = tk.Frame(tab2, bg=BG)
        bar.pack(fill="x", pady=4)
        status = tk.Label(bar, text="", bg=BG, fg=FG, font=(FONT, 10, "bold"))
        status.pack(side="left", padx=6)
        txt = tk.Text(tab2, bg=BG2, fg=FG, font=("Consolas", 9), relief="flat")
        txt.pack(fill="both", expand=True)

        def load_audit() -> None:
            ok, bad, total = audit.verify()
            status.configure(text=f"Hash zinciri: {'BÜTÜN ✔' if ok else f'KIRIK ✖ (kayıt #{bad})'} · {total} kayıt",
                             fg="#65f2b0" if ok else "#ff5372")
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            for r in reversed(audit.read(400)):
                txt.insert("end", f"{r.get('ts', '')}  {r.get('actor', ''):<12} {r.get('event', ''):<16} {r.get('details', '')}\n")
            txt.configure(state="disabled")

        tk.Button(bar, text="Yenile / Doğrula", command=load_audit, bg="#1670a8", fg=FG, relief="flat",
                  font=(FONT, 9), padx=10).pack(side="right", padx=6)
        load_audit()

    CockpitLogin(root, build, root.destroy, store=store, required_permission="admin.users")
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
