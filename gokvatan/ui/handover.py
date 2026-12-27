"""Vardiya devri modülü: yeni devir (otomatik durum özeti + not + devam eden işler +
devralanın PIN onayı) ve devir geçmişi."""
from __future__ import annotations

import threading
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Optional

from cockpit_ai.permissions import role_label

from .. import handover as H
from . import theme as T

LEVEL_TAG = {"WARNING": "LOSS", "CAUTION": "TA", "INFO": "NORMAL"}


def _fmt(iso: str) -> str:
    try:
        return datetime.fromisoformat(str(iso)[:19]).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return "—"


class NewHandoverTab(ttk.Frame):
    def __init__(self, parent, app, center):
        super().__init__(parent, padding=10)
        self.app, self.center = app, center
        self.snap: Optional[dict] = None
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(1, weight=1)

        head = ttk.Frame(self)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.lbl_period = ttk.Label(head, text="", style="Muted.TLabel")
        self.lbl_period.pack(side="left")
        ttk.Button(head, text="Özeti yenile", command=self.load).pack(side="right")

        left = ttk.Frame(self)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        T.section(left, "Durum özeti (otomatik)").pack(fill="x", pady=(0, 6))
        self.tv = T.tree(left, [("ts", "Zaman", 92, "w"), ("ref", "Referans", 110, "w"),
                                ("text", "Açıklama", 520, "w")], 18, ui_font=True)
        self.tv.tag_configure("sec", foreground="#ffffff", font=T.FONTS["ui_b"])
        self.tv.configure(show="tree headings")
        self.tv.column("#0", width=18, stretch=False)
        self.tv.holder.pack(fill="both", expand=True)
        ttk.Label(left, text="Özet, rolünüzün yetkili olduğu kaynaklardan bu rolün son devrinden (yoksa son 8 saatten) "
                             "bu yana derlenir ve devir kaydına olduğu gibi eklenir.",
                  style="Muted.TLabel", wraplength=700, justify="left").pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(self)
        right.grid(row=1, column=1, sticky="nsew")
        T.section(right, "Devreden notu").pack(fill="x", pady=(0, 6))
        self.notes = T.text_box(right, height=8)
        self.notes.configure(font=T.FONTS["ui"])
        self.notes.pack(fill="x")
        T.section(right, "Devam eden işler (her satır bir iş)").pack(fill="x", pady=(12, 6))
        self.tasks = T.text_box(right, height=6)
        self.tasks.configure(font=T.FONTS["ui"])
        self.tasks.pack(fill="x")
        T.section(right, "Devralan personel").pack(fill="x", pady=(12, 6))
        form = ttk.Frame(right)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.e_id = ttk.Entry(form, width=14)
        self.e_pin = ttk.Entry(form, width=14, show="•")
        T.form_grid(form, [("Sicil numarası", self.e_id), ("PIN", self.e_pin)], label_width=14)
        self.e_pin.bind("<Return>", lambda _e: self.submit())
        self.msg = ttk.Label(right, text="", foreground=T.WARNING, wraplength=420, justify="left")
        self.msg.pack(anchor="w", pady=(8, 0))
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(8, 0))
        self.btn = ttk.Button(bar, text="Vardiyayı devret", style="Primary.TButton", command=self.submit)
        self.btn.pack(side="right")
        ttk.Label(right, text=f"Devralan, {app.actor.role_label} rolünde olmalı ve kendi PIN'i ile onay vermelidir. "
                              "Onaylanan devir değiştirilemez; tutanak PDF olarak oluşturulur.",
                  style="Muted.TLabel", wraplength=420, justify="left").pack(anchor="w", pady=(10, 0))

    def load(self) -> None:
        self.snap = H.snapshot(self.app.actor, self.app.ops)
        tv = self.tv
        tv.delete(*tv.get_children())
        for key, (title, _p) in H.SECTIONS.items():
            rows = self.snap["sections"].get(key)
            if rows is None:
                continue
            node = tv.insert("", "end", text="", values=("", "", f"{title}  ({len(rows)})"), tags=("sec",), open=True)
            for r in rows:
                tv.insert(node, "end", values=(r["ts"], r["ref"], r["text"]), tags=(LEVEL_TAG.get(r["level"], ""),))
            if not rows:
                tv.insert(node, "end", values=("", "", "Kayıt yok"), tags=("dim",))
        self.lbl_period.configure(text=f"Kapsanan dönem: {_fmt(self.snap['since'])} – {_fmt(self.snap['until'])}   ·   "
                                       f"{self.app.actor.full_name} ({self.app.actor.role_label})")

    def submit(self) -> None:
        if self.snap is None:
            self.load()
        sid, pin = self.e_id.get().strip(), self.e_pin.get()
        if not sid or not pin:
            self.msg.configure(text="Devralan personelin sicil numarası ve PIN'i girilmelidir.")
            return
        notes = self.notes.get("1.0", "end").strip()
        tasks = self.tasks.get("1.0", "end").splitlines()
        self.btn.configure(state="disabled", text="Doğrulanıyor…")
        snap = self.snap

        def work():
            try:
                rec, err = H.sign(self.app.actor, sid, pin, snap, notes, tasks, accounts=self.app.store), None
            except (H.HandoverError, ValueError) as ex:
                rec, err = None, str(ex)
            self.after(0, lambda: self._done(rec, err))

        threading.Thread(target=work, daemon=True).start()     # PBKDF2 arayüzü dondurmasın

    def _done(self, rec: Optional[dict], err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        self.btn.configure(state="normal", text="Vardiyayı devret")
        self.e_pin.delete(0, "end")
        if err or rec is None:
            self.msg.configure(text=err or "Devir kaydedilemedi.")
            return
        self.msg.configure(text="")
        pdf = None
        try:
            pdf = H.make_pdf(rec, company=self.app.ops.data.company)
        except Exception as ex:          # PDF üretilemese de devir kaydı geçerlidir
            mb.showwarning("Tutanak", f"Devir kaydedildi, fakat PDF oluşturulamadı: {ex}", parent=self)
        for w in (self.notes, self.tasks):
            w.delete("1.0", "end")
        self.e_id.delete(0, "end")
        self.load()
        self.center.history.load()
        text = f"Vardiya {rec['to_name']} (sicil {rec['to_id']}) tarafından devralındı."
        if rec.get("pending"):
            text += "\n\nMerkezi sunucuya ulaşılamadığı için kayıt kuyruğa alındı; bağlantı gelince gönderilecek."
        if pdf is not None:
            self.app.deliver_pdf(pdf, "Vardiya devir tutanağı")
            text += "\n\nTutanak yazıcıya gönderiliyor (ağ, yoksa USB); sonuç sağ altta gösterilir."
        mb.showinfo("Vardiya devri", text, parent=self)
        if mb.askyesno("Oturum", "Vardiyanız devredildi. Oturumunuz kapatılsın mı?", parent=self):
            self.app._end_session("logout")


class HistoryTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=10)
        self.app = app
        self.objs: dict[str, dict] = {}
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        self.summary = ttk.Label(bar, text="", style="Muted.TLabel")
        self.summary.pack(side="left")
        ttk.Button(bar, text="Tutanağı aç", command=self.open_pdf).pack(side="right")
        ttk.Button(bar, text="Yenile", command=self.load).pack(side="right", padx=(0, 6))
        pane = ttk.Frame(self)
        pane.pack(fill="x")
        self.tv = T.tree(pane, [("ts", "Devir zamanı", 130, "w"), ("role", "Rol", 160, "w"),
                                ("from", "Devreden", 170, "w"), ("to", "Devralan", 170, "w"),
                                ("n", "Özet", 160, "w"), ("st", "İstasyon", 110, "w"), ("ref", "Kayıt", 110, "w")], 9,
                         ui_font=True)
        self.tv.holder.pack(fill="x")
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.show())
        self.tv.bind("<Double-1>", lambda _e: self.open_pdf())
        self.detail = T.text_box(self, height=14)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

    def load(self) -> None:
        rows = list(reversed(H.records(self.app.actor)))
        tv = self.tv
        tv.delete(*tv.get_children())
        self.objs.clear()
        for r in rows:
            c = r.get("counts") or {}
            n = f"{len(r.get('tasks') or [])} iş · {sum(c.values())} madde"
            iid = tv.insert("", "end", values=(_fmt(r.get("ts")), role_label(r.get("role", "")),
                                               f"{r.get('from_name', '')} ({r.get('from_id', '')})",
                                               f"{r.get('to_name', '')} ({r.get('to_id', '')})", n,
                                               r.get("station", ""), r.get("ref") or "kuyrukta"))
            self.objs[iid] = r
        scope = "tüm roller" if self.app.actor.can("records.handover") else self.app.actor.role_label
        self.summary.configure(text=f"{len(rows)} devir kaydı ({scope})")
        T.write_lines(self.detail, [("Ayrıntı için bir devir kaydı seçin.", "muted")])

    def _sel(self) -> Optional[dict]:
        s = self.tv.selection()
        return self.objs.get(s[0]) if s else None

    def show(self) -> None:
        r = self._sel()
        if not r:
            return
        lines = [(f"{role_label(r.get('role', ''))} — {_fmt(r.get('ts'))}", "h"),
                 f"Devreden : {r.get('from_name')} ({r.get('from_id')})",
                 f"Devralan : {r.get('to_name')} ({r.get('to_id')})  — PIN ile onaylandı",
                 f"Dönem    : {_fmt(r.get('since'))} – {_fmt(r.get('until'))}", "",
                 ("NOT", "h"), *(r.get("notes") or "—").splitlines(), "", ("DEVAM EDEN İŞLER", "h")]
        lines += [f"{i}. {t}" for i, t in enumerate(r.get("tasks") or [], 1)] or [("—", "muted")]
        for key, (title, _p) in H.SECTIONS.items():
            rows = (r.get("sections") or {}).get(key)
            if rows is None:
                continue
            lines += ["", (f"{title.upper()} ({len(rows)})", "h")]
            for x in rows:
                tag = {"WARNING": "bad", "CAUTION": "warn"}.get(x.get("level"), "")
                lines.append((f"{x.get('ts', ''):<12} {x.get('ref', ''):<12} {x.get('text', '')}", tag))
        T.write_lines(self.detail, lines)

    def open_pdf(self) -> None:
        r = self._sel()
        if not r:
            return
        try:
            self.app.deliver_pdf(H.make_pdf(r, company=self.app.ops.data.company), "Vardiya devir tutanağı")
        except Exception as ex:
            mb.showerror("Tutanak", f"PDF oluşturulamadı: {ex}", parent=self)


class HandoverCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.new = NewHandoverTab(self.nb, app, self)
        self.history = HistoryTab(self.nb, app)
        self.nb.add(self.new, text="Yeni devir")
        self.nb.add(self.history, text="Devir geçmişi")
        self.tabs = {"new": self.new, "history": self.history}

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def on_show(self) -> None:
        self.new.load()
        self.history.load()
