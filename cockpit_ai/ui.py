"""CockpitAI arayüzleri: personel girişi, PIN değişikliği ve operasyon asistanı."""
from __future__ import annotations

import socket
import threading
import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Callable, Optional

from gokvatan.ui import theme as T

from .accounts import AccountError, AccountStore
from .engine import CockpitEngine
from .permissions import Actor


def _brand(parent, height: int) -> None:
    """GÖKVATAN logosu; görsel açılamazsa yazıyla."""
    lbl = None
    try:
        from gokvatan.ui.intro import gokvatan_logo
        lbl = gokvatan_logo(parent, height, bg=T.PANEL)
    except Exception:
        pass
    (lbl or ttk.Label(parent, text="GÖKVATAN", style="Panel.TLabel", font=T.FONTS["big"])).pack(anchor="w")


def _field(parent, label: str, show: str = "") -> ttk.Entry:
    ttk.Label(parent, text=label, style="Muted.TLabel").pack(anchor="w")
    e = ttk.Entry(parent, show=show, font=T.FONTS["mono_l"])
    e.pack(fill="x", pady=(2, 10), ipady=2)
    return e


class CockpitLogin(tk.Toplevel):
    """Sicil no + PIN ile giriş. Hiç hesap yoksa ilk sistem yöneticisi tanımlanır.

    on_success(actor) başarılı girişte, on_cancel() pencere kapatıldığında çağrılır."""

    def __init__(self, parent: tk.Misc, on_success: Callable[[Actor], None], on_cancel: Callable[[], None],
                 store: Optional[AccountStore] = None, required_permission: Optional[str] = None,
                 subtitle: str = "Uçuş Operasyon ve Emniyet Sistemi"):
        super().__init__(parent)
        T.setup(self)
        self.withdraw()
        self.store = store or AccountStore()
        self.on_success, self.on_cancel = on_success, on_cancel
        self.required_permission = required_permission
        self.title("GÖKVATAN — Oturum aç")
        self.configure(bg=T.BG)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        try:
            self.transient(parent)
        except tk.TclError:
            pass
        self._done = False

        head = ttk.Frame(self, style="Panel.TFrame", padding=(28, 16))
        head.pack(fill="x")
        _brand(head, 42)
        ttk.Label(head, text=subtitle, style="PanelMuted.TLabel").pack(anchor="w", pady=(8, 0))
        tk.Frame(self, height=1, bg=T.BORDER).pack(fill="x")
        self.body = ttk.Frame(self, padding=(28, 18, 28, 8))
        self.body.pack(fill="both")
        if self.store.empty:
            self._build_setup()
        else:
            self._build_login()
        tk.Frame(self, height=1, bg=T.BORDER).pack(fill="x")
        foot = ttk.Frame(self, style="Panel.TFrame", padding=(28, 8))
        foot.pack(fill="x")
        ttk.Label(foot, text="Bu sistem yalnızca yetkili personel içindir. Tüm erişimler kayıt altına alınır.",
                  style="PanelMuted.TLabel", wraplength=340, justify="left").pack(anchor="w")
        try:
            host = socket.gethostname()
        except OSError:
            host = "—"
        row = ttk.Frame(foot, style="Panel.TFrame")
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text=f"İstasyon {host}   ·   {datetime.now():%d.%m.%Y}", style="PanelMuted.TLabel",
                  font=T.FONTS["small"]).pack(side="left")
        try:                                   # geliştirici logosu (gokvatan paketi varsa)
            from gokvatan.ui.intro import logo
            lg = logo(row, 20, bg=T.PANEL)
            if lg is not None:
                lg.pack(side="right")
        except Exception:
            pass
        T.center(self)
        self.deiconify()
        self.lift()
        self.focus_force()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- giriş
    def _build_login(self) -> None:
        ttk.Label(self.body, text="Personel girişi", style="Title.TLabel").pack(anchor="w", pady=(0, 10))
        self.e_id = _field(self.body, "Sicil numarası")
        self.e_pin = _field(self.body, "PIN", show="•")
        self.msg = ttk.Label(self.body, text="", foreground=T.WARNING, wraplength=340, justify="left")
        self.msg.pack(anchor="w")
        if getattr(self.store, "unavailable", ""):
            self.msg.configure(text=self.store.unavailable + "\n\nİstasyon ayarı: python main.py --istasyon")
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=(8, 10))
        self.btn = ttk.Button(bar, text="Oturum aç", style="Primary.TButton", command=self._login)
        self.btn.pack(side="right")
        ttk.Button(bar, text="Kapat", command=self._cancel).pack(side="right", padx=(0, 6))
        self.e_id.focus_set()
        self.e_id.bind("<Return>", lambda _: self.e_pin.focus_set())
        self.e_pin.bind("<Return>", lambda _: self._login())

    def _login(self) -> None:
        sid, pin = self.e_id.get().strip(), self.e_pin.get()
        if not sid or not pin:
            self.msg.configure(text="Sicil numarası ve PIN girilmelidir.")
            return
        self.btn.configure(state="disabled", text="Doğrulanıyor…")
        host = self.master          # pencere geri çağrı sırasında kapanacağı için zamanlayıcı ana pencerede kurulur

        def work():
            try:
                actor, err = self.store.authenticate(sid, pin), None
            except AccountError as ex:
                actor, err = None, str(ex)
            host.after(0, lambda: self._after_login(actor, err))

        threading.Thread(target=work, daemon=True).start()   # PBKDF2 arayüzü dondurmasın

    def _after_login(self, actor: Optional[Actor], err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        self.btn.configure(state="normal", text="Oturum aç")
        self.e_pin.delete(0, "end")
        if err or actor is None:
            self.msg.configure(text=err or "Giriş başarısız.")
            return
        if self.required_permission and not actor.can(self.required_permission):
            self.msg.configure(text=f"{actor.role_label} rolünün bu uygulamaya erişim yetkisi yok.")
            return
        acc = self.store.accounts.get(actor.staff_id)
        if acc and acc.must_change_pin:
            mb.showinfo("PIN değişikliği gerekli", "Yönetici tarafından atanan geçici PIN'i değiştirmeniz gerekiyor.", parent=self)
            PinChangeDialog(self, self.store, actor.staff_id)
            if not self.winfo_exists():
                return
            if self.store.accounts[actor.staff_id].must_change_pin:
                self.msg.configure(text="PIN değiştirilmeden oturum açılamaz.")
                return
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
        ttk.Label(self.body, text="İlk kurulum — sistem yöneticisi", style="Title.TLabel").pack(anchor="w")
        where = "Merkezi sunucuda kayıtlı" if getattr(self.store, "remote", False) else "Kayıtlı"
        ttk.Label(self.body, text=f"{where} personel bulunmuyor. Sistem yöneticisi hesabını tanımlayın; diğer "
                                  "personel 'Personel ve erişim' modülünden sicil numarası ve rolüyle eklenir.", style="Muted.TLabel",
                  wraplength=340, justify="left").pack(anchor="w", pady=(2, 12))
        self.s = {"id": _field(self.body, "Sicil numarası"), "name": _field(self.body, "Ad soyad"),
                  "pin": _field(self.body, "PIN (6–12 hane)", "•"), "pin2": _field(self.body, "PIN (tekrar)", "•")}
        self.msg = ttk.Label(self.body, text="", foreground=T.WARNING, wraplength=340, justify="left")
        self.msg.pack(anchor="w")
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=(8, 10))
        ttk.Button(bar, text="Hesabı oluştur", style="Primary.TButton", command=self._create_first_admin).pack(side="right")
        ttk.Button(bar, text="Kapat", command=self._cancel).pack(side="right", padx=(0, 6))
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


class LockOverlay(tk.Frame):
    """Ekran kilidi: ana pencerenin üstünü kaplar, PIN ile açılır.

    Kilitliyken menü kaldırılır ve açık iletişim pencereleri gizlenir; operasyon
    ve uyarılar arka planda çalışmaya devam eder."""

    def __init__(self, root: tk.Tk, store: AccountStore, actor: Actor, on_unlock: Callable[[], None],
                 on_logout: Callable[[str], None], reason: str = "idle"):
        super().__init__(root, bg=T.BG)
        self.root, self.store, self.actor = root, store, actor
        self.on_unlock, self.on_logout = on_unlock, on_logout
        self._menu = root.cget("menu")
        root.configure(menu="")
        self._hidden = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel) and w.winfo_viewable()]
        for w in self._hidden:
            w.withdraw()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.lift()
        box = tk.Frame(self, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        box.place(relx=0.5, rely=0.42, anchor="center")
        inner = ttk.Frame(box, style="Panel.TFrame", padding=(32, 24))
        inner.pack()
        _brand(inner, 42)
        ttk.Label(inner, text="Oturum kilitli", style="PanelTitle.TLabel").pack(anchor="w", pady=(10, 0))
        why = "İşlem yapılmadığı için kilitlendi" if reason == "idle" else "Kullanıcı tarafından kilitlendi"
        ttk.Label(inner, text=f"{actor.staff_id}  {actor.full_name}  ·  {actor.role_label}", style="PanelMuted.TLabel").pack(anchor="w")
        ttk.Label(inner, text=f"{why}  ·  {datetime.now():%H:%M:%S}", style="PanelMuted.TLabel",
                  font=T.FONTS["small"]).pack(anchor="w", pady=(2, 14))
        ttk.Label(inner, text="PIN", style="PanelMuted.TLabel").pack(anchor="w")
        self.e = ttk.Entry(inner, show="•", font=T.FONTS["mono_l"], width=24)
        self.e.pack(fill="x", pady=(2, 6), ipady=2)
        self.msg = ttk.Label(inner, text="", style="Panel.TLabel", foreground=T.WARNING, wraplength=300)
        self.msg.pack(anchor="w")
        bar = ttk.Frame(inner, style="Panel.TFrame")
        bar.pack(fill="x", pady=(10, 0))
        self.btn = ttk.Button(bar, text="Kilidi aç", style="Primary.TButton", command=self._unlock)
        self.btn.pack(side="right")
        ttk.Button(bar, text="Oturumu kapat", command=lambda: self._finish(False, "logout")).pack(side="right", padx=(0, 6))
        ttk.Label(self, text="Operasyon ve uyarı izleme arka planda devam ediyor.", style="Muted.TLabel").place(
            relx=0.5, rely=0.96, anchor="center")
        self.e.bind("<Return>", lambda _e: self._unlock())
        self.e.focus_set()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _unlock(self) -> None:
        pin = self.e.get()
        self.e.delete(0, "end")
        if not pin:
            return
        self.btn.configure(state="disabled")
        host = self.root            # kilit ekranı geri çağrı sırasında kapanır; zamanlayıcı ana pencerede kurulur

        def work():
            try:
                self.store.reload()
                self.store.authenticate(self.actor.staff_id, pin, purpose="unlock")
                err = None
            except AccountError as ex:
                err = str(ex)
            host.after(0, lambda: self._done(err))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        self.btn.configure(state="normal")
        if err is None:
            self._finish(True)
            return
        acc = self.store.accounts.get(self.actor.staff_id)
        if acc is None or not acc.active or self.store.is_locked(self.actor.staff_id):
            mb.showerror("Oturum kapatıldı", err, parent=self.root)
            self._finish(False, "account_locked")
            return
        self.msg.configure(text=err)

    def _finish(self, unlocked: bool, reason: str = "") -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        if unlocked:
            self.root.configure(menu=self._menu)
            for w in self._hidden:
                if w.winfo_exists():
                    w.deiconify()
            self.on_unlock()
        else:
            self.on_logout(reason)


class PinChangeDialog(T.Dialog):
    def __init__(self, parent, store: AccountStore, staff_id: str):
        super().__init__(parent, "PIN değiştir", "6–12 hane; tekrar eden veya ardışık rakam dizileri kabul edilmez.",
                         modal=True, resizable=False)
        self.store, self.staff_id = store, staff_id
        self.e = {"old": _field(self.body, "Mevcut PIN", "•"), "new": _field(self.body, "Yeni PIN", "•"),
                  "new2": _field(self.body, "Yeni PIN (tekrar)", "•")}
        self.msg = ttk.Label(self.body, text="", foreground=T.WARNING, wraplength=320)
        self.msg.pack(anchor="w")
        self.add_button("İptal", self.close)
        self.add_button("Kaydet", self._save, "primary")
        self.show()
        self.e["old"].focus_set()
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
        self.close()


class AssistantPanel(ttk.Frame):
    """Rol farkındalıklı operasyon asistanı (gömülebilir çerçeve)."""

    def __init__(self, parent: tk.Misc, actor: Actor, context=None):
        super().__init__(parent)
        self.actor = actor
        self.engine = CockpitEngine(actor, context)
        self.history: list[dict] = []
        self._pending: Optional[str] = None

        bar = ttk.Frame(self, style="Panel.TFrame", padding=(10, 6))
        bar.pack(fill="x")
        ttk.Label(bar, text="Hızlı sorgu", style="PanelMuted.TLabel").pack(side="left", padx=(0, 8))
        for label, query in self._quick_items():
            ttk.Button(bar, text=label, style="Tool.TButton", command=lambda q=query: self.send(q)).pack(side="left")
        self.status = ttk.Label(bar, text="Motor kontrol ediliyor…", style="PanelMuted.TLabel")
        self.status.pack(side="right")
        tk.Frame(self, height=1, bg=T.BORDER).pack(fill="x")

        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True)
        self.chat = tk.Text(mid, bg=T.FIELD, fg=T.TEXT, font=T.FONTS["mono"], wrap="word", relief="flat",
                            state="disabled", padx=12, pady=10, highlightthickness=0, selectbackground=T.SELECT)
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.chat.yview)
        self.chat.configure(yscrollcommand=sb.set)
        self.chat.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.chat.tag_configure("meta", foreground=T.DIM, font=T.FONTS["small"])
        self.chat.tag_configure("user", foreground="#ffffff", font=T.FONTS["mono_b"])
        self.chat.tag_configure("reply", foreground=T.TEXT, lmargin1=12, lmargin2=12)
        self.chat.tag_configure("system", foreground=T.MUTED)

        tk.Frame(self, height=1, bg=T.BORDER).pack(fill="x")
        bot = ttk.Frame(self, style="Panel.TFrame", padding=(10, 8))
        bot.pack(fill="x")
        self.inp = ttk.Entry(bot, font=T.FONTS["mono"])
        self.inp.pack(side="left", fill="x", expand=True, ipady=2)
        self.inp.bind("<Return>", lambda _: self.send())
        ttk.Button(bot, text="Gönder", style="Primary.TButton", command=self.send).pack(side="left", padx=(8, 0))

        self._append("system", self.engine.help())
        threading.Thread(target=self._detect, daemon=True).start()

    def _quick_items(self) -> list[tuple[str, str]]:
        a = self.actor
        items = [("Yardım", "yardım")]
        if a.can("radar.view"):
            items.append(("Aktif uçuşlar", "aktif uçuşlar"))
        if a.can("safety.view"):
            items += [("Trafik", "tcas"), ("METAR LTFM", "metar LTFM")]
        if a.can("maintenance.view"):
            items += [("Motor trendi", "motor TC-JRA"), ("MEL", "mel")]
        if a.can("ground.ops"):
            items.append(("Yolcu hakları", "rötar tazminatı"))
        if a.can("audit.view"):
            items.append(("Denetim", "denetim"))
        return items

    def _detect(self) -> None:
        b = self.engine.detect_backend()
        txt = f"Dil modeli: {b}" if b != "builtin" else "Kural tabanlı motor (yerel dil modeli yok)"
        self.after(0, lambda: self.status.configure(text=txt) if self.winfo_exists() else None)

    def send(self, text: Optional[str] = None) -> None:
        text = (text if text is not None else self.inp.get()).strip()
        if not text or self._pending:
            return
        self.inp.delete(0, "end")
        self._append("user", text)
        self._pending = text
        self.status.configure(text="Hesaplanıyor…")

        def work():
            reply = self.engine.answer(text, self.history)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            self.after(0, lambda: self._reply(reply))

        threading.Thread(target=work, daemon=True).start()

    def _reply(self, reply: str) -> None:
        if not self.winfo_exists():
            return
        self._pending = None
        self.status.configure(text="Hazır")
        self._append("reply", reply)

    def _append(self, kind: str, text: str) -> None:
        self.chat.configure(state="normal")
        stamp = datetime.utcnow().strftime("%H:%M:%SZ")
        who = {"user": self.actor.staff_id, "reply": "ASİSTAN", "system": "SİSTEM"}[kind]
        self.chat.insert("end", f"{stamp}  {who}\n", "meta")
        self.chat.insert("end", text + "\n\n", kind)
        self.chat.configure(state="disabled")
        self.chat.see("end")


class CockpitAIWindow(T.Dialog):
    """Bağımsız pencerede operasyon asistanı."""

    def __init__(self, parent: tk.Misc, actor: Actor, context=None):
        super().__init__(parent, "Operasyon asistanı",
                         f"{actor.full_name} · {actor.role_label}   —   yanıtlar karar destek amaçlıdır; "
                         "yürürlükteki prosedürler esastır.", size="860x640")
        self.body.configure(padding=0)
        self.panel = AssistantPanel(self.body, actor, context)
        self.panel.pack(fill="both", expand=True)
        self.add_button("Kapat", self.close)
        self.show()
        self.panel.inp.focus_set()
