"""Yazdırma arayüzü: uygulama içi bildirim kutusu (sağ alt) ve yazıcı ayarları penceresi."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai.audit import AuditLog

from .. import printing as P
from ..reporting import open_file
from . import theme as T


class Toast(tk.Frame):
    """Sağ altta beliren bildirim: renkli şerit, başlık, metin, işlem düğmeleri."""

    def __init__(self, stack: "ToastStack", title: str, text: str, color: str, detail: str = "",
                 actions: tuple = (), timeout_ms: int = 0):
        super().__init__(stack.root, bg=T.PANEL, highlightthickness=1, highlightbackground=T.BORDER)
        self.stack = stack
        tk.Frame(self, bg=color, width=4).pack(side="left", fill="y")
        body = tk.Frame(self, bg=T.PANEL)
        body.pack(side="left", fill="both", expand=True, padx=(12, 10), pady=(9, 8))
        top = tk.Frame(body, bg=T.PANEL)
        top.pack(fill="x")
        tk.Label(top, text=title, bg=T.PANEL, fg=color, font=T.FONTS["ui_b"], anchor="w").pack(side="left")
        x = tk.Label(top, text="Kapat", bg=T.PANEL, fg=T.MUTED, font=T.FONTS["small"], cursor="hand2")
        x.pack(side="right")
        x.bind("<Button-1>", lambda _e: self.dismiss())
        tk.Label(body, text=text, bg=T.PANEL, fg=T.TEXT, font=T.FONTS["ui"], anchor="w", justify="left",
                 wraplength=380).pack(fill="x", pady=(3, 0))
        if detail:
            tk.Label(body, text=detail, bg=T.PANEL, fg=T.MUTED, font=T.FONTS["mono_s"], anchor="w", justify="left",
                     wraplength=380).pack(fill="x", pady=(3, 0))
        if actions:
            bar = tk.Frame(body, bg=T.PANEL)
            bar.pack(fill="x", pady=(8, 0))
            for label, fn in actions:
                ttk.Button(bar, text=label, style="Tool.TButton",
                           command=lambda f=fn: (f(), self.dismiss())).pack(side="left", padx=(0, 6))
        if timeout_ms:
            self.after(timeout_ms, self.dismiss)

    def dismiss(self) -> None:
        if self.winfo_exists():
            self.stack.remove(self)


class ToastStack:
    """Pencerenin sağ alt köşesinde üst üste dizilen bildirimler (en fazla 4)."""

    WIDTH = 430

    def __init__(self, root: tk.Misc):
        self.root = root
        self.items: list[Toast] = []

    def show(self, title: str, text: str, color: str = T.INFO, detail: str = "", actions: tuple = (),
             timeout_ms: int = 0) -> Toast:
        t = Toast(self, title, text, color, detail, actions, timeout_ms)
        self.items.append(t)
        while len(self.items) > 4:
            self.remove(self.items[0])
        self.layout()
        return t

    def remove(self, t: Toast) -> None:
        if t in self.items:
            self.items.remove(t)
        try:
            t.destroy()
        except tk.TclError:
            pass
        self.layout()

    def layout(self) -> None:
        y = -34                         # durum çubuğunun üstü
        for t in reversed(self.items):
            t.place(relx=1.0, rely=1.0, x=-16, y=y, anchor="se", width=self.WIDTH)
            t.lift()
            t.update_idletasks()
            y -= t.winfo_reqheight() + 8

    def clear(self) -> None:
        for t in list(self.items):
            self.remove(t)


def show_print_result(app, res: P.PrintResult, title: str, retry: Optional[Callable] = None) -> None:
    path = res.path
    acts = [("Belgeyi aç", lambda: open_file(path)), ("Klasörü aç", lambda: open_file(path.parent))]
    if res.ok:
        app.toasts.show("Yazıcıya gönderildi", f"{title}: {res.message}", T.OK, path.name,
                        tuple(acts[:1]), timeout_ms=12000)
    elif res.disabled:
        acts.insert(0, ("Şimdi yazdır", retry or (lambda: None)))
        app.toasts.show("Belge kaydedildi", f"{title}: otomatik yazdırma kapalı.", T.INFO, str(path),
                        tuple(acts), timeout_ms=15000)
    else:
        if retry:
            acts.insert(0, ("Yeniden dene", retry))
        app.toasts.show("Yazdırılamadı", f"{title}: {res.message}", T.CAUTION, str(path), tuple(acts))


def deliver(app, pdf: Path, title: str, force: bool = False, skip: bool = False) -> None:
    """PDF'i arka planda yazdırır (ağ → USB), sonucu uygulama içinde bildirir ve denetim kaydına yazar."""
    pdf = Path(pdf)
    if skip:
        app.toasts.show("Belge kaydedildi", f"{title}: yazdırılmadı (seçiminiz).", T.INFO, str(pdf),
                        (("Şimdi yazdır", lambda: deliver(app, pdf, title, force=True)),
                         ("Belgeyi aç", lambda: open_file(pdf))), timeout_ms=15000)
        return
    actor_id = app.actor.staff_id if app.actor else "system"

    def work():
        try:
            res = P.print_document(pdf, title, force=force)
        except Exception as ex:                      # yazdırma hatası belgeyi kaybettirmemeli
            res = P.PrintResult(False, pdf, message=f"Yazdırma hatası: {ex}. Belge dosya olarak kaydedildi.")
        try:
            AuditLog().write(actor_id, "PRINT", {"doc": pdf.name, "ok": res.ok, "printer": res.printer,
                                                 "kind": res.kind_text if res.ok else "",
                                                 "auto": not force})
        except Exception:
            pass

        def ui():
            if app.actor is not None:
                show_print_result(app, res, title, retry=lambda: deliver(app, pdf, title, force=True))
        try:
            app.root.after(0, ui)
        except (RuntimeError, tk.TclError):
            pass
    threading.Thread(target=work, daemon=True).start()


class PrinterDialog(T.Dialog):
    """İstasyon yazıcı ayarları: bulunan yazıcılar, deneme sırası, otomatik yazdırma."""

    def __init__(self, app):
        super().__init__(app.root, "Yazıcı ayarları",
                         "PDF belgeleri oluşturulduğunda önce ağ yazıcısına, yoksa USB yazıcıya gönderilir; "
                         "ikisi de yoksa belge kaydedilir ve bildirim gösterilir. Ayar bu istasyona özeldir.",
                         size="820x560", modal=True)
        self.app = app
        self.settings = P.PrintSettings.load()
        self.printers: list[P.Printer] = []
        b = self.body
        T.section(b, "Bulunan yazıcılar").pack(fill="x")
        self.tv = T.tree(b, [("name", "Yazıcı", 230, "w"), ("kind", "Bağlantı", 80, "w"), ("state", "Durum", 90, "w"),
                             ("order", "Sıra", 50, "center"), ("port", "Bağlantı noktası / adres", 260, "w")],
                         height=8, ui_font=True)
        self.tv.holder.pack(fill="both", expand=True, pady=(6, 10))
        self.tv.tag_configure("off", foreground=T.DIM)
        T.section(b, "Ayarlar").pack(fill="x", pady=(4, 6))
        f = ttk.Frame(b)
        f.pack(fill="x")
        self.auto = tk.BooleanVar(value=self.settings.auto)
        ttk.Checkbutton(f, text="PDF belgesi oluşturulduğunda otomatik yazdır", variable=self.auto).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.prefer = ttk.Combobox(f, state="readonly", width=40)
        self.copies = ttk.Spinbox(f, from_=1, to=5, width=5)
        self.copies.set(str(self.settings.copies))
        T.form_grid(f, [("Tercih edilen yazıcı", self.prefer), ("Kopya sayısı", self.copies)], start_row=1,
                    label_width=20)
        self.copies.grid_configure(sticky="w")
        self.lbl = ttk.Label(b, text="Yazıcılar aranıyor…", style="Muted.TLabel", wraplength=760, justify="left")
        self.lbl.pack(fill="x", pady=(10, 0))
        self.add_button("Kaydet", self.save, "primary")
        self.add_button("Vazgeç", self.close)
        self.add_button("Yenile", self.refresh, side="left")
        self.add_button("Deneme sayfası yazdır", self.test_page, side="left")
        self.show()
        self.refresh()

    def refresh(self) -> None:
        self.lbl.configure(text="Yazıcılar aranıyor…")

        def work():
            found = P.discover()
            self.after(0, lambda: self._fill(found))
        threading.Thread(target=work, daemon=True).start()

    def _fill(self, found: list) -> None:
        if not self.winfo_exists():
            return
        self.printers = found
        self.app.printers = found
        order = {p.name: i for i, p in enumerate(P.order(found, self.settings.prefer), 1)}
        self.tv.delete(*self.tv.get_children())
        for p in found:
            usable = p.kind in (P.NETWORK, P.USB)
            state = ("çevrimiçi" if p.online else (p.detail or "çevrimdışı")) if usable else "kullanılmaz"
            self.tv.insert("", "end", values=(p.name + ("  (varsayılan)" if p.default else ""),
                                              p.kind_text, state, order.get(p.name, "—"), p.address),
                           tags=() if usable else ("off",))
        names = [p.name for p in found if p.kind in (P.NETWORK, P.USB)]
        self.prefer.configure(values=["Otomatik (ağ → USB)"] + names)
        self.prefer.set(self.settings.prefer if self.settings.prefer in names else "Otomatik (ağ → USB)")
        net = sum(1 for p in found if p.kind == P.NETWORK)
        usb = sum(1 for p in found if p.kind == P.USB)
        if net or usb:
            self.lbl.configure(foreground=T.MUTED, text=f"{net} ağ yazıcısı, {usb} USB yazıcı bulundu. Belgeler 'Sıra' sütunundaki "
                                    "sırayla denenir; gönderilemeyen yazıcı atlanır. PDF / XPS gibi sanal "
                                    "yazıcılar kullanılmaz.")
        else:
            self.lbl.configure(text="Ağa veya USB ile bağlı yazıcı bulunamadı. Belgeler rapor klasörüne kaydedilir "
                                    "ve her seferinde 'Yazdırılamadı' bildirimi gösterilir. Yazıcı işletim sistemine "
                                    "eklendiğinde 'Yenile' ile listelenir.")
            self.lbl.configure(foreground=T.CAUTION)

    def _collect(self) -> P.PrintSettings:
        pref = self.prefer.get()
        try:
            copies = max(1, min(5, int(self.copies.get())))
        except ValueError:
            copies = 1
        return P.PrintSettings(self.auto.get(), "" if pref.startswith("Otomatik") else pref, copies)

    def save(self) -> None:
        st = self._collect()
        st.save()
        AuditLog().write(self.app.actor.staff_id, "PRINT_SETTINGS",
                         {"auto": st.auto, "prefer": st.prefer, "copies": st.copies})
        self.app.update_printer_status()
        self.close()

    def test_page(self) -> None:
        from datetime import datetime

        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        from ..config import dirs
        from ..marka import pdf_isim
        from ..reporting import FlightReport
        fn, fnb = FlightReport._font()
        out = dirs().reports / f"GV-YAZICI-DENEME-{datetime.now():%y%m%d%H%M%S}.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        c = canvas.Canvas(str(out), pagesize=A4)
        w, h = A4
        pdf_isim(c, 60, h - 72, 26)
        c.setFont(fnb, 16)
        c.drawString(60, h - 98, "Yazıcı deneme sayfası")
        c.setFont(fn, 10)
        for i, line in enumerate((f"İstasyon: {self.app.station}", f"Tarih: {datetime.now():%d.%m.%Y %H:%M}",
                                  f"Personel: {self.app.actor.full_name}",
                                  "Bu sayfa okunaklı çıktıysa yazıcı kullanıma hazırdır.")):
            c.drawString(60, h - 125 - i * 16, line)
        c.showPage()
        c.save()
        st = self._collect()

        def work():
            res = P.print_document(out, "Yazıcı deneme sayfası", settings=st, printers=self.printers or None,
                                   force=True)
            self.app.root.after(0, lambda: show_print_result(self.app, res, "Deneme sayfası"))
        threading.Thread(target=work, daemon=True).start()
