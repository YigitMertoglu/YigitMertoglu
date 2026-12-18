"""CockpitAI Tkinter arayüzleri: güvenli giriş ve asistan penceresi."""
from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
from tkinter import ttk
from typing import Callable, Optional

from .accounts import AccountError, AccountStore
from .engine import CockpitEngine
from .permissions import ROLES, Actor

BG, BG2, FG, MUT, ACC, OK, RED = "#071728", "#0d2035", "#eaf7ff", "#7daec8", "#24c7ff", "#65f2b0", "#ff5372"
FONT = "Segoe UI"


def _entry(parent, show: str = "") -> tk.Entry:
    return tk.Entry(parent, bg="#102f4c", fg=FG, insertbackground=FG, relief="flat", bd=6,
                    font=(FONT, 12), show=show)


class CockpitLogin(tk.Toplevel):
    """Sicil no + PIN ile giriş. Hiç hesap yoksa ilk yönetici kurulum formu açılır.

    on_success(actor) başarılı girişte, on_cancel() pencere kapatıldığında çağrılır."""

    def __init__(self, parent: tk.Misc, on_success: Callable[[Actor], None], on_cancel: Callable[[], None],
                 store: Optional[AccountStore] = None, required_permission: Optional[str] = None):
        super().__init__(parent)
        self.store = store or AccountStore()
        self.on_success, self.on_cancel = on_success, on_cancel
        self.required_permission = required_permission
        self.title("GÖKVATAN Güvenli Erişim")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        try:
            self.transient(parent)
        except tk.TclError:
            pass
        self._done = False
        if self.store.empty:
            self._build_setup()
        else:
            self._build_login()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.lift()
        self.focus_force()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- giriş
    def _header(self, title: str, sub: str) -> None:
        tk.Label(self, text="GÖKVATAN", bg=BG, fg=FG, font=(FONT, 22, "bold")).pack(padx=40, pady=(24, 0))
        tk.Label(self, text=title, bg=BG, fg=ACC, font=(FONT, 12, "bold")).pack()
        tk.Label(self, text=sub, bg=BG, fg=MUT, font=(FONT, 9), wraplength=360, justify="center").pack(pady=(4, 14))

    def _build_login(self) -> None:
        self._header("Güvenli Personel Girişi", "Sicil numaranız ve kişisel erişim PIN'iniz ile giriş yapın.")
        f = tk.Frame(self, bg=BG)
        f.pack(padx=40, fill="x")
        tk.Label(f, text="Sicil No", bg=BG, fg=MUT, font=(FONT, 9, "bold")).pack(anchor="w")
        self.e_id = _entry(f)
        self.e_id.pack(fill="x", pady=(2, 10))
        tk.Label(f, text="PIN", bg=BG, fg=MUT, font=(FONT, 9, "bold")).pack(anchor="w")
        self.e_pin = _entry(f, show="●")
        self.e_pin.pack(fill="x", pady=(2, 6))
        self.msg = tk.Label(f, text="", bg=BG, fg=RED, font=(FONT, 9), wraplength=340, justify="left")
        self.msg.pack(anchor="w", pady=(0, 6))
        self.btn = tk.Button(f, text="Giriş Yap", command=self._login, bg="#1aa8df", fg="white",
                             activebackground=ACC, font=(FONT, 11, "bold"), relief="flat", pady=8, cursor="hand2")
        self.btn.pack(fill="x")
        tk.Button(f, text="Çıkış", command=self._cancel, bg=BG2, fg=MUT, relief="flat",
                  font=(FONT, 9), cursor="hand2").pack(fill="x", pady=(6, 24))
        self.e_id.focus_set()
        self.e_id.bind("<Return>", lambda _: self.e_pin.focus_set())
        self.e_pin.bind("<Return>", lambda _: self._login())

    def _login(self) -> None:
        sid, pin = self.e_id.get().strip(), self.e_pin.get()
        if not sid or not pin:
            self.msg.configure(text="Sicil no ve PIN zorunlu.")
            return
        self.btn.configure(state="disabled", text="Doğrulanıyor...")

        def work():
            try:
                actor = self.store.authenticate(sid, pin)
                err = None
            except AccountError as ex:
                actor, err = None, str(ex)
            self.after(0, lambda: self._after_login(actor, err))

        threading.Thread(target=work, daemon=True).start()   # PBKDF2 arayüzü dondurmasın

    def _after_login(self, actor: Optional[Actor], err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        self.btn.configure(state="normal", text="Giriş Yap")
        self.e_pin.delete(0, "end")
        if err or actor is None:
            self.msg.configure(text=err or "Giriş başarısız.")
            return
        if self.required_permission and not actor.can(self.required_permission):
            self.msg.configure(text=f"{actor.role_label} rolü bu uygulamaya erişemez.")
            return
        acc = self.store.accounts.get(actor.staff_id)
        if acc and acc.must_change_pin:
            mb.showinfo("PIN Değişikliği", "Yönetici tarafından atanan PIN'inizi değiştirmeniz gerekiyor.", parent=self)
            PinChangeDialog(self, self.store, actor.staff_id)
        self._finish(actor)

    def _finish(self, actor: Actor) -> None:
        self._done = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        self.on_success(actor)

    def _cancel(self) -> None:
        if self._done:
            return
        self._done = True
        self.destroy()
        self.on_cancel()

    # ---------------------------------------------------------------- ilk kurulum
    def _build_setup(self) -> None:
        self._header("İlk Kurulum — Sistem Yöneticisi",
                     "Kayıtlı personel yok. İlk yönetici hesabını oluşturun. Diğer personeli "
                     "'admin_app.py' yönetim panelinden ekleyebilirsiniz.")
        f = tk.Frame(self, bg=BG)
        f.pack(padx=40, fill="x")
        self.s = {}
        for key, label, show in [("id", "Sicil No", ""), ("name", "Ad Soyad", ""),
                                 ("pin", "PIN (6-12 hane)", "●"), ("pin2", "PIN (tekrar)", "●")]:
            tk.Label(f, text=label, bg=BG, fg=MUT, font=(FONT, 9, "bold")).pack(anchor="w")
            e = _entry(f, show)
            e.pack(fill="x", pady=(2, 8))
            self.s[key] = e
        self.msg = tk.Label(f, text="", bg=BG, fg=RED, font=(FONT, 9), wraplength=340, justify="left")
        self.msg.pack(anchor="w")
        tk.Button(f, text="Yöneticiyi Oluştur ve Giriş Yap", command=self._create_first_admin, bg="#1aa8df", fg="white",
                  font=(FONT, 11, "bold"), relief="flat", pady=8, cursor="hand2").pack(fill="x", pady=(6, 24))
        self.s["id"].focus_set()

    def _create_first_admin(self) -> None:
        v = {k: e.get().strip() for k, e in self.s.items()}
        if v["pin"] != v["pin2"]:
            self.msg.configure(text="PIN'ler eşleşmiyor.")
            return
        try:
            self.store.create(v["id"], v["name"], "admin", v["pin"], by="first-run")
            actor = self.store.authenticate(v["id"], v["pin"])
        except AccountError as ex:
            self.msg.configure(text=str(ex))
            return
        self._finish(actor)


class PinChangeDialog(tk.Toplevel):
    def __init__(self, parent, store: AccountStore, staff_id: str):
        super().__init__(parent)
        self.store, self.staff_id = store, staff_id
        self.title("PIN Değiştir")
        self.configure(bg=BG)
        self.resizable(False, False)
        f = tk.Frame(self, bg=BG)
        f.pack(padx=30, pady=20)
        self.e = {}
        for key, label in [("old", "Mevcut PIN"), ("new", "Yeni PIN"), ("new2", "Yeni PIN (tekrar)")]:
            tk.Label(f, text=label, bg=BG, fg=MUT, font=(FONT, 9, "bold")).pack(anchor="w")
            self.e[key] = _entry(f, "●")
            self.e[key].pack(fill="x", pady=(2, 8))
        self.msg = tk.Label(f, text="", bg=BG, fg=RED, font=(FONT, 9))
        self.msg.pack(anchor="w")
        tk.Button(f, text="Kaydet", command=self._save, bg="#1aa8df", fg="white", relief="flat",
                  font=(FONT, 10, "bold"), pady=6).pack(fill="x")
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.wait_window(self)

    def _save(self) -> None:
        v = {k: e.get() for k, e in self.e.items()}
        if v["new"] != v["new2"]:
            self.msg.configure(text="Yeni PIN'ler eşleşmiyor.")
            return
        try:
            self.store.change_pin(self.staff_id, v["old"], v["new"])
        except AccountError as ex:
            self.msg.configure(text=str(ex))
            return
        self.destroy()


class CockpitAIWindow(tk.Toplevel):
    """Rol farkındalıklı CockpitAI sohbet penceresi."""

    def __init__(self, parent: tk.Misc, actor: Actor, context=None):
        super().__init__(parent)
        self.actor = actor
        self.engine = CockpitEngine(actor, context)
        self.history: list[dict] = []
        self.title(f"CockpitAI — {actor.role_label}")
        self.geometry("820x640")
        self.minsize(640, 480)
        self.configure(bg=BG)
        self._build()
        self._append("system", f"Merhaba {actor.full_name}. Backend kontrol ediliyor...")
        threading.Thread(target=self._detect, daemon=True).start()

    def _build(self) -> None:
        top = tk.Frame(self, bg=BG2, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="CockpitAI", bg=BG2, fg=ACC, font=(FONT, 14, "bold")).pack(side="left", padx=14)
        tk.Label(top, text=f"{self.actor.full_name} · {self.actor.role_label}", bg=BG2, fg=FG,
                 font=(FONT, 9)).pack(side="left")
        self.status = tk.Label(top, text="", bg=BG2, fg=MUT, font=(FONT, 8))
        self.status.pack(side="right", padx=14)

        mid = tk.Frame(self, bg=BG)
        mid.pack(fill="both", expand=True, padx=12, pady=(8, 4))
        sb = tk.Scrollbar(mid)
        self.chat = tk.Text(mid, bg=BG2, fg=FG, font=("Consolas", 10), wrap="word", relief="flat",
                            state="disabled", yscrollcommand=sb.set, padx=10, pady=8)
        sb.config(command=self.chat.yview)
        self.chat.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.chat.tag_config("user", foreground="#ffdd44", font=(FONT, 10, "bold"))
        self.chat.tag_config("ai", foreground=FG)
        self.chat.tag_config("system", foreground=MUT, font=(FONT, 9, "italic"))

        quick = tk.Frame(self, bg=BG)
        quick.pack(fill="x", padx=12)
        for q in self._quick_items():
            tk.Button(quick, text=q, command=lambda s=q: self._send(s), bg=BG2, fg=ACC, relief="flat",
                      font=(FONT, 8), cursor="hand2", padx=6).pack(side="left", padx=2, pady=4)

        bot = tk.Frame(self, bg=BG2, pady=8)
        bot.pack(fill="x", padx=12, pady=(0, 10))
        self.inp = tk.Entry(bot, bg="#102030", fg=FG, insertbackground=FG, font=(FONT, 11), relief="flat", bd=6)
        self.inp.pack(side="left", fill="x", expand=True)
        self.inp.bind("<Return>", lambda _: self._send())
        tk.Button(bot, text="Gönder ▶", command=self._send, bg=ACC, fg="#000", font=(FONT, 10, "bold"),
                  relief="flat", padx=12).pack(side="left", padx=(8, 0))
        self.inp.focus_set()

    def _quick_items(self) -> list[str]:
        a = self.actor
        items = ["yardım"]
        if a.can("radar.view"):
            items.append("aktif uçuşlar")
        if a.can("safety.view"):
            items += ["tcas", "metar LTFM"]
        if a.can("maintenance.view"):
            items += ["motor TC-JRA", "mel"]
        if a.can("ground.ops"):
            items.append("rötar tazminatı")
        if a.can("audit.view"):
            items.append("denetim")
        return items

    def _detect(self) -> None:
        b = self.engine.detect_backend()
        txt = f"Backend: {b}" if b != "builtin" else "Backend: yerleşik uzman motoru (Ollama bulunamadı)"
        self.after(0, lambda: (self.status.configure(text=txt, fg=OK if b != "builtin" else MUT),
                               self._append("system", self.engine.help())))

    def _send(self, text: Optional[str] = None) -> None:
        text = (text if text is not None else self.inp.get()).strip()
        if not text:
            return
        self.inp.delete(0, "end")
        self._append("user", f"▸ {text}")
        self._append("system", "⏳ hesaplanıyor...")

        def work():
            reply = self.engine.answer(text, self.history)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            self.after(0, lambda: self._replace_wait(reply))

        threading.Thread(target=work, daemon=True).start()

    def _append(self, tag: str, text: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", text + "\n\n", tag)
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _replace_wait(self, reply: str) -> None:
        if not self.winfo_exists():
            return
        self.chat.configure(state="normal")
        idx = self.chat.search("⏳ hesaplanıyor...", "end", backwards=True)
        if idx:
            self.chat.delete(idx, f"{idx} lineend +2c")
        self.chat.configure(state="disabled")
        self._append("ai", reply)
