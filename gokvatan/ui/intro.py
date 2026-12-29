"""Açılış ekranı: Quinta Software animasyonu (tam ekran, tıklama / tuşla geçilir) ve ayar penceresi."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai.audit import AuditLog

from .. import intro as I
from .. import marka as M
from ..config import IS_WINDOWS
from . import theme as T


class IntroSplash(tk.Toplevel):
    """Videoyu ekran ortasında oynatır; bitince, tıklanınca veya tuşa basılınca on_done() çağrılır.
    Herhangi bir hata animasyonu atlar; programın açılmasını hiçbir koşulda engellemez."""

    def __init__(self, root: tk.Misc, on_done: Callable[[], None], sound: bool = True):
        super().__init__(root)
        self.on_done = on_done
        self._finished = False
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=I.BACKGROUND, cursor="hand2")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.vw, self.vh = I.fit((1280, 720), (int(sw * 0.62), int(sh * 0.62)))
        self.canvas = tk.Canvas(self, width=sw, height=sh, bg=I.BACKGROUND, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.img_id = self.canvas.create_image(sw // 2, sh // 2, anchor="center")
        self.canvas.create_text(sw // 2, sh - 38, text="Geçmek için tıklayın veya bir tuşa basın",
                                fill="#9aa3ab", font=T.FONTS.get("small", ("Segoe UI", 9)))
        for seq in ("<Button-1>", "<Key>"):
            self.bind(seq, lambda _e: self.finish())
        self.frames: list = []                 # (PIL görüntüsü, süre ms)
        self.times: list = []                  # karenin başladığı ms
        self._photo = None
        self._shown = -1
        self._stop = threading.Event()
        self._decoded = False
        self.sound = I.Sound() if sound else None
        threading.Thread(target=self._decode, daemon=True).start()
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass
        self._t0: Optional[float] = None
        self.after(30, self._wait_start)
        self.after(int(I.MAX_SECONDS * 1000), self.finish)

    # ------------------------------------------------------------ çözme (arka plan)
    def _decode(self) -> None:
        def add(fr, dur):
            self.times.append(self.times[-1] + self.frames[-1][1] if self.frames else 0)
            self.frames.append((fr, dur))
        try:
            I.load_frames(size=(self.vw, self.vh), on_frame=add, stop=self._stop)
        except Exception:
            self._stop.set()
        self._decoded = True

    # ------------------------------------------------------------ oynatma
    def _wait_start(self) -> None:
        if self._finished:
            return
        if self._stop.is_set() and not self.frames:          # dosya açılamadı
            self.finish()
            return
        if len(self.frames) >= 12 or (self._decoded and self.frames):
            self._t0 = time.perf_counter()
            if self.sound:
                self.sound.play()
            self._tick()
        else:
            self.after(20, self._wait_start)

    def _tick(self) -> None:
        if self._finished or not self.winfo_exists():
            return
        try:
            from PIL import ImageTk
            ms = (time.perf_counter() - self._t0) * 1000
            n = len(self.frames)
            idx = self._shown
            while idx + 1 < n and self.times[idx + 1] <= ms:
                idx += 1
            if idx != self._shown and idx >= 0:
                self._photo = ImageTk.PhotoImage(self.frames[idx][0], master=self)
                self.canvas.itemconfigure(self.img_id, image=self._photo)
                self._shown = idx
            total = self.times[-1] + self.frames[-1][1] if self.frames else 0
            if self._decoded and ms >= total + 250:          # son kare kısa bir süre ekranda kalır
                self.finish()
                return
        except Exception:
            self.finish()
            return
        self.after(8, self._tick)

    def finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._stop.set()
        if self.sound:
            self.sound.stop()
        try:
            self.destroy()
        except tk.TclError:
            pass
        self.on_done()


def play(root: tk.Misc, on_done: Callable[[], None], force: bool = False) -> None:
    """Ayar açıksa animasyonu oynatır, değilse on_done() hemen çağrılır."""
    if not force and not I.should_play():
        on_done()
        return
    try:
        IntroSplash(root, on_done, sound=I.IntroSettings.load().sound)
    except Exception:
        on_done()


def logo(parent: tk.Misc, height: int = 40, dark: bool = True, bg: Optional[str] = None) -> Optional[tk.Label]:
    """Koyu (veya açık) zemine uygun Quinta Software logosu; dosya yoksa None."""
    return _image_label(parent, I.LOGO_DARK if dark else I.LOGO_LIGHT, height, bg)


def gokvatan_logo(parent: tk.Misc, height: int = 40, slogan: bool = False,
                  bg: Optional[str] = None) -> Optional[tk.Label]:
    """Koyu zemine uygun GÖKVATAN logosu (slogan=True: altında "Uçuş Emniyet Sistemleri"); dosya yoksa None."""
    return _image_label(parent, M.LOGO_KOYU if slogan else M.ISIM_KOYU, height, bg)


def set_window_icon(root: tk.Tk) -> None:
    """Bütün pencerelerin başlık ve görev çubuğu simgesi. Hata programın açılmasını engellemez."""
    if IS_WINDOWS:
        try:                       # görev çubuğunda Python simgesi yerine programınki gösterilsin
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("QuintaSoftware.GOKVATAN")
        except Exception:
            pass
    try:
        root._gv_icons = [tk.PhotoImage(master=root, file=str(p)) for p in (M.SIMGE, M.SIMGE_32)]  # type: ignore
        root.iconphoto(True, *root._gv_icons)                                                      # type: ignore
    except tk.TclError:
        pass


def _image_label(parent: tk.Misc, path, height: int, bg: Optional[str]) -> Optional[tk.Label]:
    try:
        from PIL import Image, ImageTk
        im = Image.open(path)
        im = im.resize((max(1, int(im.width * height / im.height)), height), Image.LANCZOS)
        ph = ImageTk.PhotoImage(im, master=parent)
    except Exception:
        return None
    if bg is None:
        bg = parent.cget("bg") if isinstance(parent, (tk.Frame, tk.Tk, tk.Toplevel)) else T.BG
    lbl = tk.Label(parent, image=ph, bg=bg, bd=0)
    lbl.image = ph                     # type: ignore[attr-defined]
    return lbl


class IntroSettingsDialog(T.Dialog):
    def __init__(self, app):
        super().__init__(app.root, "Açılış animasyonu",
                         "Program açılırken giriş ekranından önce gösterilen Quinta Software animasyonu. "
                         "Ayar bu istasyona özeldir.", size="560x250", modal=True, resizable=False)
        self.app = app
        st = I.IntroSettings.load()
        self.v_on = tk.BooleanVar(value=st.enabled)
        self.v_snd = tk.BooleanVar(value=st.sound)
        ttk.Checkbutton(self.body, text="Açılışta animasyonu göster", variable=self.v_on).pack(anchor="w")
        ttk.Checkbutton(self.body, text="Animasyon sesini çal", variable=self.v_snd).pack(anchor="w", pady=(6, 0))
        ttk.Label(self.body, text="Animasyon tıklama veya herhangi bir tuşla geçilebilir. Komut satırından "
                                  "'python main.py --animasyonsuz' ile tek seferlik kapatılabilir.",
                  style="Muted.TLabel", wraplength=520, justify="left").pack(anchor="w", pady=(12, 0))
        self.add_button("Kaydet", self.save, "primary")
        self.add_button("Vazgeç", self.close)
        self.add_button("Şimdi oynat", self.preview, side="left")
        self.show()

    def preview(self) -> None:
        IntroSplash(self.app.root, lambda: None, sound=self.v_snd.get())

    def save(self) -> None:
        st = I.IntroSettings(self.v_on.get(), self.v_snd.get())
        st.save()
        AuditLog().write(self.app.actor.staff_id, "INTRO_SETTINGS", {"enabled": st.enabled, "sound": st.sound})
        self.close()
