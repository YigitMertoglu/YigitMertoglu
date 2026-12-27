"""Emniyet Yönetim Sistemi modülü.

Sekmeler: Olay bildir (herkes), Bildirimlerim ve faaliyetlerim (herkes),
Olay kayıtları, Faaliyetler, Risk ve göstergeler (Emniyet Yöneticisi).
"""
from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as mb
from collections import Counter
from datetime import date, datetime, timedelta
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai.accounts import AccountStore
from cockpit_ai.permissions import AuthorizationError, role_label

from .. import sms as S
from . import theme as T
from .safety import _airport_choices

TOL_COLOR = {"intolerable": "#8c3434", "tolerable": "#8a6b26", "acceptable": "#2f6b3e"}
TOL_TEXT_COLOR = {"intolerable": T.WARNING, "tolerable": T.CAUTION, "acceptable": T.OK}
STATUS_FILTERS = ["Açık olaylar", "Tümü", "Yeni", "Değerlendirildi", "Faaliyet açık", "Kapanışa hazır",
                  "Kapatıldı", "Kapsam dışı"]
RISK_FILTERS = ["Tüm riskler", "Kabul edilemez", "Tolere edilebilir", "Kabul edilebilir", "Değerlendirilmedi"]


def _tag_tree(tv: ttk.Treeview) -> None:
    for k, c in TOL_TEXT_COLOR.items():
        tv.tag_configure(k, foreground=c)
    tv.tag_configure("late", foreground=T.WARNING)
    tv.tag_configure("done", foreground=T.MUTED)


def _risk_cell(rep: dict) -> tuple[str, str]:
    cur = S.current_risk(rep)
    if not cur:
        return "—", ""
    return f"{cur['index']}  {S.TOL[cur['tolerability']][0]}", cur["tolerability"]


def _err(parent, title: str, ex: Exception) -> None:
    mb.showerror(title, str(ex), parent=parent)


# ===================================================================== çizimler
class RiskMatrix(tk.Canvas):
    """ICAO 5x5 risk matrisi. counts verilirse hücrelerde sayı gösterir; on_pick verilirse seçilebilir."""
    CW, CH, LW, TH = 92, 40, 150, 40

    def __init__(self, parent, on_pick: Optional[Callable[[int, str], None]] = None):
        w = self.LW + self.CW * 5 + 2
        h = self.TH + self.CH * 5 + 2
        super().__init__(parent, width=w, height=h, bg=T.BG, highlightthickness=0)
        self.on_pick = on_pick
        self.counts: Counter = Counter()
        self.selected: Optional[str] = None
        self.bind("<Button-1>", self._click)
        if on_pick:
            self.configure(cursor="hand2")
        self.draw()

    def set(self, counts: Optional[Counter] = None, selected: Optional[str] = None) -> None:
        self.counts = counts or Counter()
        self.selected = selected
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        f, fb, fs = T.FONTS["small"], T.FONTS["small_b"], T.FONTS["mono_b"]
        self.create_text(self.LW - 10, self.TH / 2, text="OLASILIK  \\  ŞİDDET", fill=T.MUTED, font=fb, anchor="e")
        for j, (s, (sl, _)) in enumerate(S.SEVERITY.items()):
            x = self.LW + j * self.CW
            self.create_text(x + self.CW / 2, self.TH / 2 - 7, text=s, fill=T.TEXT, font=fb)
            self.create_text(x + self.CW / 2, self.TH / 2 + 8, text=sl, fill=T.MUTED, font=f)
        for i, (p, (pl, _)) in enumerate(S.PROBABILITY.items()):
            y = self.TH + i * self.CH
            self.create_text(self.LW - 10, y + self.CH / 2, text=f"{p}  {pl}", fill=T.TEXT, font=f, anchor="e")
            for j, s in enumerate(S.SEVERITY):
                x = self.LW + j * self.CW
                idx = f"{p}{s}"
                tol = S.tolerability(idx)
                sel = idx == self.selected
                self.create_rectangle(x + 1, y + 1, x + self.CW - 1, y + self.CH - 1, fill=TOL_COLOR[tol],
                                      outline="#ffffff" if sel else T.BG, width=3 if sel else 1)
                n = self.counts.get(idx, 0)
                self.create_text(x + 10, y + self.CH / 2, text=idx, fill="#e9ecee", font=fs, anchor="w")
                if n:
                    self.create_text(x + self.CW - 10, y + self.CH / 2, text=str(n), fill="#ffffff",
                                     font=(T.FONTS["big"][0], 13, "bold"), anchor="e")

    def _click(self, ev) -> None:
        if not self.on_pick:
            return
        j = int((ev.x - self.LW) // self.CW)
        i = int((ev.y - self.TH) // self.CH)
        if 0 <= i < 5 and 0 <= j < 5 and ev.x >= self.LW and ev.y >= self.TH:
            p, s = list(S.PROBABILITY)[i], list(S.SEVERITY)[j]
            self.selected = f"{p}{s}"
            self.draw()
            self.on_pick(p, s)


class MonthBars(tk.Canvas):
    def __init__(self, parent, height: int = 170):
        super().__init__(parent, height=height, bg=T.FIELD, highlightthickness=1, highlightbackground=T.BORDER)
        self.data: list = []
        self.bind("<Configure>", lambda _e: self.draw())

    def set(self, data: list) -> None:
        self.data = data
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        if not self.data:
            return
        w, h = max(self.winfo_width(), 200), max(self.winfo_height(), 100)
        top = max([n for *_x, n in self.data] + [1])
        left, base = 14, h - 30
        bw = (w - left * 2) / len(self.data)
        self.create_line(left, base, w - left, base, fill=T.BORDER)
        for i, (_k, label, n) in enumerate(self.data):
            x = left + i * bw
            bh = (base - 22) * n / top
            if n:
                self.create_rectangle(x + bw * 0.2, base - bh, x + bw * 0.8, base, fill=T.PRIMARY, outline="")
                self.create_text(x + bw / 2, base - bh - 8, text=str(n), fill=T.TEXT, font=T.FONTS["small_b"])
            mon, yr = label.split()
            self.create_text(x + bw / 2, base + 10, text=mon, fill=T.MUTED, font=T.FONTS["small"])
            if i == 0 or mon == "Oca":
                self.create_text(x + bw / 2, base + 23, text=f"20{yr}", fill=T.DIM, font=T.FONTS["small"])


# ===================================================================== iletişim pencereleri
class TextDialog(T.Dialog):
    """Tek metin alanlı onay penceresi (not, kapanış, gerekçe, tamamlama)."""

    def __init__(self, parent, title: str, subtitle: str, label: str, button: str,
                 on_ok: Callable[[str], None], kind: str = "primary", info: str = ""):
        super().__init__(parent, title, subtitle, size="620x330", modal=True)
        ttk.Label(self.body, text=label, style="Muted.TLabel").pack(anchor="w")
        self.txt = T.text_box(self.body, height=7)
        self.txt.configure(font=T.FONTS["ui"])
        self.txt.pack(fill="both", expand=True, pady=(4, 0))
        self.msg = ttk.Label(self.body, text=info, style="Muted.TLabel", wraplength=580, justify="left")
        self.msg.pack(anchor="w", pady=(6, 0))
        self.on_ok = on_ok
        self.add_button("Vazgeç", self.close)
        self.add_button(button, self._ok, kind)
        self.show()
        self.txt.focus_set()

    def _ok(self) -> None:
        try:
            self.on_ok(self.txt.get("1.0", "end").strip())
        except (S.SmsError, AuthorizationError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return
        self.close()


class AssessDialog(T.Dialog):
    def __init__(self, parent, app, rep: dict, stage: str, on_done: Callable[[], None]):
        title = "Artık risk değerlendirmesi" if stage == "residual" else "Risk değerlendirmesi"
        super().__init__(parent, title, f"{rep['id']} · {rep.get('title', '')}", size="980x560", modal=True)
        self.app, self.rep, self.stage, self.on_done = app, rep, stage, on_done
        self.p: Optional[int] = None
        self.s: Optional[str] = None
        prev = S.latest(rep, stage) or (S.latest(rep, "initial") if stage == "residual" else None)
        body = self.body
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        T.section(left, "Olasılık × şiddet (hücre seçin)").pack(fill="x", pady=(0, 6))
        self.matrix = RiskMatrix(left, self._pick)
        self.matrix.pack(anchor="w")
        self.lbl = tk.Label(left, text="Hücre seçilmedi.", bg=T.BG, fg=T.MUTED, font=T.FONTS["ui_b"], anchor="w",
                            justify="left", wraplength=600)
        self.lbl.pack(fill="x", pady=(8, 0))
        self.lbl_def = ttk.Label(left, text="", style="Muted.TLabel", wraplength=600, justify="left")
        self.lbl_def.pack(fill="x", pady=(2, 0))

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(16, 0))
        T.section(right, "Tehlike tanımı").pack(fill="x", pady=(0, 6))
        self.e_hazard = T.text_box(right, height=4)
        self.e_hazard.configure(font=T.FONTS["ui"])
        self.e_hazard.pack(fill="x")
        T.section(right, "Katkıda bulunan etkenler").pack(fill="x", pady=(10, 6))
        self.e_factors = T.text_box(right, height=6)
        self.e_factors.configure(font=T.FONTS["ui"])
        self.e_factors.pack(fill="both", expand=True)
        note = ("Faaliyetler tamamlandıktan sonra kalan riski değerlendirin. Kabul edilemez kalan risk ile olay "
                "kapatılamaz." if stage == "residual" else
                "En olası en kötü sonucu esas alın (ICAO Doc 9859). Kabul edilemez risk ACİL bildirim üretir.")
        self.msg = ttk.Label(right, text=note, style="Muted.TLabel", wraplength=330, justify="left")
        self.msg.pack(anchor="w", pady=(8, 0))
        if prev:
            self.e_hazard.insert("1.0", prev.get("hazard", ""))
            self.e_factors.insert("1.0", prev.get("factors", ""))
            if stage == prev.get("stage", "initial"):
                self._pick(prev["probability"], prev["severity"])
                self.matrix.set(selected=prev["index"])
        self.add_button("Vazgeç", self.close)
        self.add_button("Değerlendirmeyi kaydet", self._save, "primary")
        self.show()

    def _pick(self, p: int, s: str) -> None:
        self.p, self.s = p, s
        idx = f"{p}{s}"
        tol = S.tolerability(idx)
        self.lbl.configure(text=f"{idx}  —  {S.PROBABILITY[p][0]} / {S.SEVERITY[s][0]}  —  {S.TOL[tol][0]}",
                           fg=TOL_TEXT_COLOR[tol])
        self.lbl_def.configure(text=f"Olasılık: {S.PROBABILITY[p][1]}.  Şiddet: {S.SEVERITY[s][1]}.  {S.TOL[tol][1]}")

    def _save(self) -> None:
        if self.p is None:
            self.msg.configure(text="Matristen bir hücre seçin.", foreground=T.WARNING)
            return
        try:
            S.assess(self.app.actor, self.rep["id"], self.p, self.s, self.stage,
                     self.e_hazard.get("1.0", "end"), self.e_factors.get("1.0", "end"))
        except (S.SmsError, AuthorizationError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return
        self.close()
        self.on_done()


class ActionDialog(T.Dialog):
    def __init__(self, parent, app, rep: dict, on_done: Callable[[], None]):
        super().__init__(parent, "Faaliyet ata", f"{rep['id']} · {rep.get('title', '')}", size="640x420", modal=True)
        self.app, self.rep, self.on_done = app, rep, on_done
        b = self.body
        b.columnconfigure(1, weight=1)
        accs = [a for a in AccountStore().list() if a.active and a.actor().can("sms.report")]
        self.people = {f"{a.staff_id}  {a.full_name}  ({role_label(a.role)})": a.staff_id for a in accs}
        self.c_kind = ttk.Combobox(b, values=["Düzeltici", "Önleyici"], state="readonly", width=14)
        self.c_kind.set("Düzeltici")
        self.c_owner = ttk.Combobox(b, values=list(self.people), state="readonly", width=46)
        self.e_due = ttk.Entry(b, width=14)
        self.e_due.insert(0, f"{date.today() + timedelta(days=14):%d.%m.%Y}")
        self.txt = T.text_box(b, height=7)
        self.txt.configure(font=T.FONTS["ui"])
        T.form_grid(b, [("Tür", self.c_kind), ("Sorumlu personel", self.c_owner), ("Son tarih (GG.AA.YYYY)", self.e_due)],
                    label_width=22)
        for w in (self.c_kind, self.e_due):
            w.grid_configure(sticky="w")
        ttk.Label(b, text="Faaliyet tanımı", style="Muted.TLabel").grid(row=3, column=0, sticky="nw", pady=(6, 0))
        self.txt.grid(row=3, column=1, sticky="nsew", pady=(6, 0))
        b.rowconfigure(3, weight=1)
        self.msg = ttk.Label(b, text="Sorumlu, faaliyeti kendi ekranından tamamlandı olarak bildirir; son tarih "
                                     "geçerse ilgili rollere bildirim gider.", style="Muted.TLabel", wraplength=600,
                             justify="left")
        self.msg.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.add_button("Vazgeç", self.close)
        self.add_button("Faaliyeti ata", self._save, "primary")
        self.show()

    def _save(self) -> None:
        try:
            owner = self.people.get(self.c_owner.get())
            if not owner:
                raise S.SmsError("Sorumlu personel seçin.")
            S.add_action(self.app.actor, self.rep["id"], self.txt.get("1.0", "end"), owner,
                         S.parse_date(self.e_due.get()), self.c_kind.get())
        except (S.SmsError, AuthorizationError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return
        self.close()
        self.on_done()


# ===================================================================== sekmeler
class ReportTab(ttk.Frame):
    def __init__(self, parent, app, center):
        super().__init__(parent, padding=12)
        self.app, self.center = app, center
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)
        form = ttk.Frame(self)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        form.columnconfigure(1, weight=1)
        T.section(form, "Olay bilgisi").grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.e_when = ttk.Entry(form, width=18)
        self.c_where = ttk.Combobox(form, values=_airport_choices(), width=48)
        self.c_cat = ttk.Combobox(form, values=S.CATEGORIES, state="readonly", width=48)
        self.c_flight = ttk.Combobox(form, width=14)
        self.e_title = ttk.Entry(form)
        rows = [("Olay zamanı", self.e_when), ("Yer", self.c_where),
                ("Kategori", self.c_cat), ("İlgili uçuş", self.c_flight), ("Kısa başlık", self.e_title)]
        T.form_grid(form, rows, start_row=1, label_width=16)
        for w in (self.e_when, self.c_flight):
            w.grid_configure(sticky="w")
        ttk.Label(form, text="Ne oldu?", style="Muted.TLabel").grid(row=6, column=0, sticky="nw", pady=(6, 0))
        self.t_desc = T.text_box(form, height=8)
        self.t_desc.configure(font=T.FONTS["ui"])
        self.t_desc.grid(row=6, column=1, sticky="nsew", pady=(6, 0))
        ttk.Label(form, text="Alınan ilk önlem", style="Muted.TLabel").grid(row=7, column=0, sticky="nw", pady=(6, 0))
        self.t_imm = T.text_box(form, height=3)
        self.t_imm.configure(font=T.FONTS["ui"])
        self.t_imm.grid(row=7, column=1, sticky="ew", pady=(6, 0))
        form.rowconfigure(6, weight=1)
        self.v_anon = tk.BooleanVar(value=False)
        ttk.Checkbutton(form, text="Anonim bildir — adım, rolüm ve istasyonum kayda yazılmasın",
                        variable=self.v_anon).grid(row=8, column=1, sticky="w", pady=(10, 0))
        bar = ttk.Frame(form)
        bar.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.msg = ttk.Label(bar, text="", style="Muted.TLabel", wraplength=560, justify="left")
        self.msg.pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Bildirimi gönder", style="Primary.TButton", command=self.submit).pack(side="right")
        ttk.Button(bar, text="Temizle", command=self.clear).pack(side="right", padx=(0, 6))

        info = ttk.Frame(self)
        info.grid(row=0, column=1, sticky="nsew")
        T.section(info, "Neyi bildirmeliyim?").pack(fill="x", pady=(0, 6))
        txt = T.text_box(info, height=22)
        txt.configure(font=T.FONTS["ui"])
        txt.tag_configure("h", font=T.FONTS["ui_b"])
        T.write_lines(txt, [
            ("Zorunlu ve gönüllü bildirim", "h"),
            "Emniyeti etkileyen veya etkileyebilecek her olayı ve tehlikeyi",
            "bildirin: olmuş bir olay, kıl payı atlatılmış bir durum (near miss)",
            "veya henüz olay yaratmamış bir tehlike.", "",
            ("Örnekler", "h"),
            "• Pist ihlali, izinsiz araç / kişi",
            "• TCAS RA, ayrım kaybı, yanlış seviye",
            "• Kuş çarpması, FOD, apron hasarı",
            "• Arızalı stop-bar, ILS, ışıklandırma",
            "• Yorgunluk, iş yükü, prosedür eksikliği", "",
            ("Yer alanı", "h"),
            "Meydanı listeden seçin veya pist, apron, taksi yolu, park",
            "yeri ya da hava sahası sektörünü yazın.", "",
            ("Sonra ne olur?", "h"),
            "Emniyet Yöneticisi bildirimi risk matrisiyle değerlendirir,",
            "gerekirse düzeltici faaliyet atar. Durumu bildirim numarasıyla",
            "'Bildirimlerim ve faaliyetlerim' sekmesinden izleyebilirsiniz.",
        ])
        txt.pack(fill="x")
        ttk.Label(info, text=S.JUST_CULTURE, style="Muted.TLabel", wraplength=420, justify="left").pack(
            anchor="w", pady=(8, 0))
        self.clear()

    def on_show(self) -> None:
        idents = [f.ident for f in self.app.ops.data.flights] if self.app.ops else []
        self.c_flight.configure(values=[""] + idents)

    def clear(self) -> None:
        self.e_when.delete(0, "end")
        self.e_when.insert(0, f"{datetime.now():%d.%m.%Y %H:%M}")
        for w in (self.e_title,):
            w.delete(0, "end")
        self.c_where.set("")
        self.c_cat.set("")
        self.c_flight.set("")
        for t in (self.t_desc, self.t_imm):
            t.delete("1.0", "end")
        self.v_anon.set(False)

    def prefill(self, category: str = "", flight: str = "", title: str = "", text: str = "", where: str = "",
                when: str = "") -> None:
        self.clear()
        try:
            t = S.parse_dt(when.replace(" ", "T")[:16])
            self.e_when.delete(0, "end")
            self.e_when.insert(0, f"{t:%d.%m.%Y %H:%M}")
        except S.SmsError:
            pass
        if category in S.CATEGORIES:
            self.c_cat.set(category)
        self.c_flight.set(flight)
        self.c_where.set(where)
        self.e_title.insert(0, title)
        self.t_desc.insert("1.0", text)

    def submit(self) -> None:
        try:
            rep = S.submit(self.app.actor, S.parse_dt(self.e_when.get()), self.c_where.get(), self.c_cat.get(),
                           self.e_title.get(), self.t_desc.get("1.0", "end"), self.t_imm.get("1.0", "end"),
                           self.c_flight.get(), self.v_anon.get())
        except (S.SmsError, AuthorizationError) as ex:
            self.msg.configure(text=str(ex), foreground=T.WARNING)
            return
        anon = rep["anonymous"]
        self.clear()
        self.msg.configure(text=f"Bildirim {rep['id']} alındı.", foreground=T.OK)
        mb.showinfo("Emniyet bildirimi",
                    f"Bildiriminiz {rep['id']} numarasıyla kaydedildi ve Emniyet Yöneticisi'ne iletildi."
                    + ("\n\nAnonim bildirim kimliğinizle ilişkilendirilmez. Durumu izlemek için bu numarayı not edin."
                       if anon else ""), parent=self)
        self.center.refresh()


class MineTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=12)
        self.app = app
        self.acts: dict[str, dict] = {}
        T.section(self, "Bildirimlerim").pack(fill="x", pady=(0, 6))
        self.tv_rep = T.tree(self, [("id", "Bildirim no", 140, "w"), ("ts", "Alındı", 130, "w"),
                                    ("cat", "Kategori", 260, "w"), ("t", "Başlık", 380, "w"),
                                    ("st", "Durum", 130, "w")], 6, ui_font=True)
        self.tv_rep.holder.pack(fill="x")
        T.section(self, "Bana atanan faaliyetler").pack(fill="x", pady=(14, 6))
        self.tv_act = T.tree(self, [("id", "Faaliyet", 160, "w"), ("k", "Tür", 80, "w"), ("t", "Faaliyet", 520, "w"),
                                    ("due", "Son tarih", 100, "w"), ("st", "Durum", 120, "w")], 6, ui_font=True)
        _tag_tree(self.tv_act)
        self.tv_act.holder.pack(fill="x")
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="Tamamlandı olarak bildir…", style="Primary.TButton", command=self.complete).pack(side="right")
        self.lbl_act = ttk.Label(bar, text="", style="Muted.TLabel")
        self.lbl_act.pack(side="left")

        T.section(self, "Bildirim numarasıyla durum sorgula (anonim bildirimler dahil)").pack(fill="x", pady=(16, 6))
        q = ttk.Frame(self)
        q.pack(fill="x")
        self.e_q = ttk.Entry(q, width=22)
        self.e_q.pack(side="left")
        self.e_q.bind("<Return>", lambda _e: self.lookup())
        ttk.Button(q, text="Sorgula", command=self.lookup).pack(side="left", padx=(6, 0))
        self.lbl_q = ttk.Label(q, text="Örnek: EYS-2612-7F3A", style="Muted.TLabel")
        self.lbl_q.pack(side="left", padx=(12, 0))

    def load(self, snap: S.Snapshot) -> None:
        a = self.app.actor
        tv = self.tv_rep
        tv.delete(*tv.get_children())
        for r in [x for x in S.reports(a, snap) if x.get("reporter_id") == a.staff_id and not x.get("anonymous")]:
            tv.insert("", "end", values=(r["id"], S.fmt_dt(r["ts"]), r.get("category", ""), r.get("title", ""),
                                         S.STATUS_TEXT[S.status(snap, r)]))
        tv = self.tv_act
        tv.delete(*tv.get_children())
        self.acts.clear()
        n_open = n_late = 0
        for x in S.my_actions(a, snap):
            late = S.is_overdue(x)
            n_open += x["status"] == "open"
            n_late += late
            st = S.ACTION_TEXT[x["status"]] + (" — gecikmiş" if late else "")
            iid = tv.insert("", "end", values=(x["id"], x.get("kind", ""), x.get("text", ""), S.fmt_date(x.get("due")), st),
                            tags=("late",) if late else (("done",) if x["status"] != "open" else ()))
            self.acts[iid] = x
        self.lbl_act.configure(text=f"{n_open} açık faaliyet" + (f" · {n_late} gecikmiş" if n_late else ""),
                               foreground=T.WARNING if n_late else T.MUTED)

    def complete(self) -> None:
        sel = self.tv_act.selection()
        x = self.acts.get(sel[0]) if sel else None
        if not x or x["status"] != "open":
            mb.showinfo("Faaliyet", "Açık bir faaliyet seçin.", parent=self)
            return
        TextDialog(self, "Faaliyeti tamamla", f"{x['id']} · {x.get('text', '')[:90]}",
                   "Yapılan işi ve sonucunu yazın (kanıt, belge no, test sonucu):", "Tamamlandı olarak bildir",
                   lambda note: (S.set_action(self.app.actor, x["id"], "done", note), self.master_center.refresh()))

    def lookup(self) -> None:
        try:
            r = S.lookup(self.app.actor, self.e_q.get())
        except (S.SmsError, AuthorizationError) as ex:
            self.lbl_q.configure(text=str(ex), foreground=T.WARNING)
            return
        txt = f"{r['id']} · {r['category']} · alındı {S.fmt_dt(r['received'])} · durum: {r['status']}"
        if r["actions"]:
            txt += f" · faaliyet {r['actions_done']}/{r['actions']} tamamlandı"
        self.lbl_q.configure(text=txt, foreground=T.TEXT)


class CasesTab(ttk.Frame):
    def __init__(self, parent, app, center):
        super().__init__(parent, padding=12)
        self.app, self.center = app, center
        self.objs: dict[str, dict] = {}
        self.snap: Optional[S.Snapshot] = None
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        self.c_st = ttk.Combobox(bar, values=STATUS_FILTERS, state="readonly", width=16)
        self.c_st.set(STATUS_FILTERS[0])
        self.c_risk = ttk.Combobox(bar, values=RISK_FILTERS, state="readonly", width=18)
        self.c_risk.set(RISK_FILTERS[0])
        self.e_q = ttk.Entry(bar, width=24)
        for lbl, w in (("Durum", self.c_st), ("Risk", self.c_risk), ("Ara", self.e_q)):
            ttk.Label(bar, text=lbl, style="Muted.TLabel").pack(side="left", padx=(0, 6))
            w.pack(side="left", padx=(0, 14))
        for w in (self.c_st, self.c_risk):
            w.bind("<<ComboboxSelected>>", lambda _e: self.fill())
        self.e_q.bind("<KeyRelease>", lambda _e: self.fill())
        self.lbl = ttk.Label(bar, text="", style="Muted.TLabel")
        self.lbl.pack(side="left")
        ttk.Button(bar, text="Yenile", command=center.refresh).pack(side="right")

        top = ttk.Frame(self)
        top.pack(fill="x")
        side = ttk.Frame(top, width=200)
        side.pack(side="right", fill="y", padx=(10, 0))
        self.tv = T.tree(top, [("id", "Bildirim no", 130, "w"), ("ts", "Alındı", 120, "w"),
                               ("cat", "Kategori", 230, "w"), ("t", "Başlık", 330, "w"),
                               ("risk", "Risk", 170, "w"), ("st", "Durum", 120, "w")], 11, ui_font=True)
        _tag_tree(self.tv)
        self.tv.holder.pack(side="left", fill="x", expand=True)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.show())
        self.btns: dict[str, ttk.Button] = {}
        for key, text, cmd, style in (
                ("assess", "Risk değerlendir…", lambda: self._assess("initial"), "Primary.TButton"),
                ("action", "Faaliyet ata…", self._action, "TButton"),
                ("note", "İnceleme notu…", self._note, "TButton"),
                ("residual", "Artık risk…", lambda: self._assess("residual"), "TButton"),
                ("close", "Olayı kapat…", self._close, "TButton"),
                ("reject", "Kapsam dışı…", self._reject, "TButton"),
                ("reopen", "Yeniden aç…", self._reopen, "TButton"),
                ("pdf", "İnceleme raporu (PDF)", self._pdf, "TButton")):
            b = ttk.Button(side, text=text, command=cmd, style=style, width=22)
            b.pack(fill="x", pady=(0, 6) if key != "pdf" else (12, 0))
            self.btns[key] = b
        self.detail = T.text_box(self, height=14)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))
        self._buttons(None)

    def load(self, snap: S.Snapshot) -> None:
        self.snap = snap
        self.fill()

    def fill(self) -> None:
        if self.snap is None:
            return
        snap, tv = self.snap, self.tv
        keep = self._sel_id()
        tv.delete(*tv.get_children())
        self.objs.clear()
        stf, rf, q = self.c_st.get(), self.c_risk.get(), self.e_q.get().strip().lower()
        rows = S.reports(self.app.actor, snap)
        shown = 0
        for r in rows:
            st = S.status(snap, r)
            if stf == "Açık olaylar" and r["state"] != "open":
                continue
            if stf not in ("Açık olaylar", "Tümü") and S.STATUS_TEXT[st] != stf:
                continue
            risk, tol = _risk_cell(r)
            if rf != "Tüm riskler" and ((rf == "Değerlendirilmedi" and tol) or
                                         (rf != "Değerlendirilmedi" and (not tol or S.TOL[tol][0] != rf))):
                continue
            if q and q not in " ".join(str(r.get(k, "")) for k in ("id", "title", "category", "location", "flight",
                                                                      "description")).lower():
                continue
            iid = tv.insert("", "end", iid=r["id"], values=(r["id"], S.fmt_dt(r["ts"]), r.get("category", ""),
                                                            r.get("title", ""), risk, S.STATUS_TEXT[st]),
                            tags=(tol,) if tol and r["state"] == "open" else (("done",) if r["state"] != "open" else ()))
            self.objs[iid] = r
            shown += 1
        self.lbl.configure(text=f"{shown} / {len(rows)} olay")
        if keep and keep in self.objs:
            tv.selection_set(keep)
            tv.see(keep)
        else:
            T.write_lines(self.detail, [("Ayrıntı ve işlemler için bir olay seçin.", "muted")])
            self._buttons(None)

    def _sel_id(self) -> Optional[str]:
        s = self.tv.selection()
        return s[0] if s else None

    def _sel(self) -> Optional[dict]:
        rid = self._sel_id()
        return self.snap.reports.get(rid) if (rid and self.snap) else None

    def select_report(self, rid: str) -> None:
        self.c_st.set("Tümü")
        self.c_risk.set(RISK_FILTERS[0])
        self.e_q.delete(0, "end")
        self.fill()
        if rid in self.objs:
            self.tv.selection_set(rid)
            self.tv.see(rid)

    def _buttons(self, rep: Optional[dict]) -> None:
        st = S.status(self.snap, rep) if (rep and self.snap) else None
        is_open = bool(rep) and rep["state"] == "open"
        has_init = bool(rep) and S.latest(rep, "initial") is not None
        state = {
            "assess": is_open, "action": is_open and has_init, "note": bool(rep), "residual": is_open and has_init,
            "close": st == S.ST_READY, "reject": is_open and st != S.ST_ACTION, "reopen": bool(rep) and not is_open,
            "pdf": bool(rep)}
        for k, b in self.btns.items():
            b.state(["!disabled"] if state[k] else ["disabled"])
        if rep is not None:
            self.btns["assess"].configure(text="Riski yeniden değerlendir…" if has_init else "Risk değerlendir…")

    def show(self) -> None:
        rep = self._sel()
        self._buttons(rep)
        if not rep:
            return
        snap = self.snap
        st = S.status(snap, rep)
        lines = [(f"{rep['id']}  ·  {rep.get('title', '')}", "h"),
                 f"Durum      : {S.STATUS_TEXT[st]}",
                 f"Kategori   : {rep.get('category', '')}",
                 f"Olay zamanı: {S.fmt_dt(rep.get('occurred'))}      Alındı: {S.fmt_dt(rep['ts'])}",
                 f"Yer        : {rep.get('location', '')}      Uçuş: {rep.get('flight') or '—'}",
                 "Bildiren   : " + ("Anonim (kimlik bilgisi tutulmaz)" if rep.get("anonymous") else
                                    f"{rep.get('reporter_name', '')} ({role_label(rep.get('reporter_role', ''))}, "
                                    f"{rep.get('host', '')})"),
                 "", ("OLAY", "h"), *rep.get("description", "").splitlines()]
        if rep.get("immediate"):
            lines += ["", ("ALINAN İLK ÖNLEM", "h"), *rep["immediate"].splitlines()]
        lines += ["", ("RİSK", "h")]
        for stage, label in (("initial", "İlk risk"), ("residual", "Artık risk")):
            a = S.latest(rep, stage)
            if a:
                tag = {"intolerable": "bad", "tolerable": "warn", "acceptable": "ok"}[a["tolerability"]]
                lines.append((f"{label:<11}: {a['index']} — {S.PROBABILITY[a['probability']][0]} / "
                              f"{S.SEVERITY[a['severity']][0]} — {S.TOL[a['tolerability']][0]}   "
                              f"({a.get('by_name', '')}, {S.fmt_dt(a.get('ts'))})", tag))
                if a.get("hazard"):
                    lines.append(f"             Tehlike: {a['hazard']}")
                if a.get("factors"):
                    lines.append(f"             Etkenler: {a['factors']}")
        if not rep["assessments"]:
            lines.append(("Henüz değerlendirilmedi.", "muted"))
        acts = S.report_actions(snap, rep)
        lines += ["", (f"FAALİYETLER ({len(acts)})", "h")]
        for x in acts:
            late = S.is_overdue(x)
            tag = "bad" if late else ("muted" if x["status"] != "open" else "")
            lines.append((f"{x['id'].split('-')[-1]:<4} {x.get('kind', ''):<10} {x.get('owner_name', ''):<18} "
                          f"son {S.fmt_date(x.get('due'))}  {S.ACTION_TEXT[x['status']]}{' — GECİKMİŞ' if late else ''}", tag))
            lines.append(f"     {x.get('text', '')}")
            if x.get("done_note"):
                lines.append((f"     Sonuç: {x['done_note']} ({x.get('done_by', '')}, {S.fmt_dt(x.get('done_ts'))})",
                              "muted"))
        if not acts:
            lines.append(("Faaliyet yok.", "muted"))
        if rep["notes"]:
            lines += ["", ("İNCELEME NOTLARI", "h")]
            for t, who, text in rep["notes"]:
                lines += [(f"{S.fmt_dt(t)}  {who}", "muted"), *text.splitlines()]
        bl = S.close_blockers(snap, rep)
        if rep["state"] == "open":
            lines += ["", ("KAPANIŞ", "h")]
            lines += [(f"• {b}", "warn") for b in bl] or [("Olay kapatılmaya hazır.", "ok")]
        elif rep.get("close_note"):
            lines += ["", ("KAPANIŞ", "h"), f"{S.fmt_dt(rep['closed_ts'])}: {rep['close_note']}"]
        lines += ["", ("TARİHÇE", "h")] + [(f"{S.fmt_dt(t)}  {what}" + (f"  — {who}" if who else ""), "muted")
                                          for t, what, who in rep["history"]]
        T.write_lines(self.detail, lines)

    # --------------------------------------------------- işlemler
    def _run(self, fn) -> None:
        try:
            fn()
        except (S.SmsError, AuthorizationError) as ex:
            _err(self, "Emniyet yönetimi", ex)
            return
        self.center.refresh()

    def _assess(self, stage: str) -> None:
        rep = self._sel()
        if rep:
            AssessDialog(self, self.app, rep, stage, self.center.refresh)

    def _action(self) -> None:
        rep = self._sel()
        if rep:
            ActionDialog(self, self.app, rep, self.center.refresh)

    def _text(self, title, label, button, fn, kind="primary", info=""):
        rep = self._sel()
        if rep:
            TextDialog(self, title, f"{rep['id']} · {rep.get('title', '')}", label, button,
                       lambda txt: (fn(self.app.actor, rep["id"], txt), self.center.refresh()), kind, info)

    def _note(self) -> None:
        self._text("İnceleme notu", "Not (görüşme, kayıt incelemesi, bulgu):", "Notu ekle", S.add_note)

    def _close(self) -> None:
        self._text("Olayı kapat", "Kapanış özeti (sonuç ve alınan önlemler):", "Olayı kapat", S.close,
                   info="Kapatılan olay değiştirilemez; gerekirse gerekçeyle yeniden açılır.")

    def _reject(self) -> None:
        self._text("Kapsam dışı", "Gerekçe (ör. mükerrer bildirim, emniyetle ilgisiz):", "Kapsam dışı bırak", S.reject,
                   "danger")

    def _reopen(self) -> None:
        self._text("Olayı yeniden aç", "Yeniden açma gerekçesi:", "Yeniden aç", S.reopen)

    def _pdf(self) -> None:
        rep = self._sel()
        if not rep:
            return
        try:
            self.app.deliver_pdf(S.make_report_pdf(self.app.actor, rep["id"], company=self.app.ops.data.company),
                                 f"Olay inceleme raporu {rep['id']}")
        except Exception as ex:
            _err(self, "İnceleme raporu", ex)


class ActionsTab(ttk.Frame):
    def __init__(self, parent, app, center):
        super().__init__(parent, padding=12)
        self.app, self.center = app, center
        self.objs: dict[str, dict] = {}
        self.snap: Optional[S.Snapshot] = None
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Göster", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.c_f = ttk.Combobox(bar, values=["Açık", "Gecikmiş", "Tümü"], state="readonly", width=12)
        self.c_f.set("Açık")
        self.c_f.pack(side="left")
        self.c_f.bind("<<ComboboxSelected>>", lambda _e: self.fill())
        self.lbl = ttk.Label(bar, text="", style="Muted.TLabel")
        self.lbl.pack(side="left", padx=(14, 0))
        ttk.Button(bar, text="Olaya git", command=self.goto).pack(side="right")
        ttk.Button(bar, text="İptal et…", command=self.cancel).pack(side="right", padx=(0, 6))
        ttk.Button(bar, text="Tamamlandı…", style="Primary.TButton", command=self.complete).pack(side="right", padx=(0, 6))
        self.tv = T.tree(self, [("id", "Faaliyet", 160, "w"), ("k", "Tür", 80, "w"), ("t", "Faaliyet", 430, "w"),
                                ("o", "Sorumlu", 200, "w"), ("due", "Son tarih", 95, "w"), ("st", "Durum", 150, "w")], 20,
                         ui_font=True)
        _tag_tree(self.tv)
        self.tv.holder.pack(fill="both", expand=True)
        self.tv.bind("<Double-1>", lambda _e: self.goto())

    def load(self, snap: S.Snapshot) -> None:
        self.snap = snap
        self.fill()

    def fill(self) -> None:
        if self.snap is None:
            return
        tv = self.tv
        tv.delete(*tv.get_children())
        self.objs.clear()
        f = self.c_f.get()
        rows = S.all_actions(self.app.actor, self.snap)
        late_n = 0
        for x in rows:
            late = S.is_overdue(x)
            late_n += late
            if (f == "Açık" and x["status"] != "open") or (f == "Gecikmiş" and not late):
                continue
            days = (date.today() - date.fromisoformat(x["due"])).days if late else 0
            st = S.ACTION_TEXT[x["status"]] + (f" — {days} gün gecikme" if late else "")
            iid = tv.insert("", "end", values=(x["id"], x.get("kind", ""), x.get("text", ""),
                                               f"{x.get('owner_name', '')} ({role_label(x.get('owner_role', ''))})",
                                               S.fmt_date(x.get("due")), st),
                            tags=("late",) if late else (("done",) if x["status"] != "open" else ()))
            self.objs[iid] = x
        self.lbl.configure(text=f"{len(self.objs)} faaliyet gösteriliyor · {late_n} gecikmiş",
                           foreground=T.WARNING if late_n else T.MUTED)

    def _sel(self) -> Optional[dict]:
        s = self.tv.selection()
        return self.objs.get(s[0]) if s else None

    def complete(self) -> None:
        x = self._sel()
        if x and x["status"] == "open":
            TextDialog(self, "Faaliyeti tamamla", f"{x['id']} · {x.get('text', '')[:90]}",
                       "Yapılan iş ve sonucu:", "Tamamlandı",
                       lambda note: (S.set_action(self.app.actor, x["id"], "done", note), self.center.refresh()))

    def cancel(self) -> None:
        x = self._sel()
        if x and x["status"] == "open":
            TextDialog(self, "Faaliyeti iptal et", f"{x['id']} · {x.get('text', '')[:90]}", "İptal gerekçesi:",
                       "İptal et", lambda note: (S.set_action(self.app.actor, x["id"], "cancelled", note),
                                                 self.center.refresh()), "danger")

    def goto(self) -> None:
        x = self._sel()
        if x:
            self.center.select("cases")
            self.center.cases.select_report(x["report"])


class DashboardTab(ttk.Frame):
    def __init__(self, parent, app, center):
        super().__init__(parent, padding=12)
        self.app, self.center = app, center
        self.ind: Optional[dict] = None
        row = ttk.Frame(self)
        row.pack(fill="x")
        self.tiles: dict[str, T.Tile] = {}
        for i, (k, t, target) in enumerate((("open", "Açık olay", "cases"), ("new", "Değerlendirilmemiş", "cases"),
                                            ("intol", "Kabul edilemez risk", "cases"),
                                            ("late", "Gecikmiş faaliyet", "actions"),
                                            ("ontime", "10 gün hedefi", None), ("close", "Ort. kapanış", None))):
            tile = T.Tile(row, t, (lambda x=target: center.select(x)) if target else None, width=180)
            tile.grid(row=0, column=i, padx=(0, 10), sticky="w")
            self.tiles[k] = tile

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(14, 0))
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        head = ttk.Frame(left)
        head.pack(fill="x", pady=(0, 6))
        T.section(head, "Risk matrisi").pack(side="left", fill="x", expand=True)
        self.v_mode = tk.StringVar(value="open")
        sw = ttk.Frame(left)
        sw.pack(fill="x", pady=(0, 6))
        ttk.Radiobutton(sw, text="Açık olaylar — güncel risk", value="open", variable=self.v_mode,
                        command=self._matrix).pack(side="left")
        ttk.Radiobutton(sw, text="Dönemdeki olaylar — ilk risk", value="all", variable=self.v_mode,
                        command=self._matrix).pack(side="left", padx=(14, 0))
        self.matrix = RiskMatrix(left)
        self.matrix.pack(anchor="w")
        leg = ttk.Frame(left)
        leg.pack(fill="x", pady=(8, 0))
        for tol in ("intolerable", "tolerable", "acceptable"):
            tk.Frame(leg, bg=TOL_COLOR[tol], width=12, height=12).pack(side="left", padx=(0, 5))
            ttk.Label(leg, text=S.TOL[tol][0], style="Muted.TLabel").pack(side="left", padx=(0, 14))
        ttk.Label(left, text="Hücredeki sayı o risk düzeyindeki olay adedidir. Kaynak: ICAO Doc 9859 güvenlik riski "
                             "matrisi.", style="Muted.TLabel", wraplength=600, justify="left").pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(22, 0))
        head = ttk.Frame(right)
        head.pack(fill="x", pady=(0, 6))
        T.section(head, "Aylık bildirim sayısı (son 12 ay)").pack(side="left", fill="x", expand=True)
        self.bars = MonthBars(right, 176)
        self.bars.pack(fill="x")
        T.section(right, "Kategori dağılımı").pack(fill="x", pady=(12, 6))
        self.tv = T.tree(right, [("c", "Kategori", 330, "w"), ("n", "Bildirim", 80, "e"), ("p", "Pay", 70, "e")], 6,
                         ui_font=True)
        self.tv.holder.pack(fill="both", expand=True)
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(10, 0))
        ttk.Button(bar, text="Dönem raporu (PDF)", style="Primary.TButton", command=self.pdf).pack(side="right")
        self.c_months = ttk.Combobox(bar, values=["3 ay", "6 ay", "12 ay"], state="readonly", width=8)
        self.c_months.set("12 ay")
        self.c_months.pack(side="right", padx=(0, 6))
        ttk.Label(bar, text="Emniyet performans raporu", style="Muted.TLabel").pack(side="right", padx=(0, 8))

    def load(self, snap: S.Snapshot) -> None:
        ind = self.ind = S.indicators(self.app.actor, 12, snap=snap)
        t = self.tiles
        intol = sum(n for idx, n in ind["matrix_open"].items() if S.tolerability(idx) == "intolerable")
        t["open"].set(str(ind["open"]), f"dönemde toplam {ind['total']} bildirim")
        t["new"].set(str(ind["unassessed"]), "risk puanı bekliyor", T.TEXT,
                     T.CAUTION if ind["unassessed"] else None)
        t["intol"].set(str(intol), "açık olaylarda", T.WARNING if intol else T.OK)
        t["late"].set(str(ind["actions_overdue"]), f"{ind['actions_open']} açık faaliyet",
                      T.WARNING if ind["actions_overdue"] else T.OK)
        on, tot = ind["assessed_on_time"]
        t["ontime"].set(f"%{100 * on / tot:.0f}" if tot else "—", f"{on}/{tot} olay zamanında",
                        T.TEXT, (T.OK if on == tot else T.CAUTION) if tot else None)
        mc = ind["mean_close_days"]
        t["close"].set(f"{mc:.0f} gün" if mc is not None else "—", "bildirimden kapanışa")
        self._matrix()
        self.bars.set(ind["months"])
        self.tv.delete(*self.tv.get_children())
        for c, n in ind["by_category"]:
            self.tv.insert("", "end", values=(c, n, f"%{100 * n / ind['total']:.0f}"))

    def _matrix(self) -> None:
        if self.ind:
            self.matrix.set(self.ind["matrix_open" if self.v_mode.get() == "open" else "matrix_all"])

    def pdf(self) -> None:
        try:
            months = int(self.c_months.get().split()[0])
            self.app.deliver_pdf(S.make_period_pdf(self.app.actor, months, company=self.app.ops.data.company),
                                 f"Emniyet performans raporu ({months} ay)")
        except Exception as ex:
            _err(self, "Emniyet performans raporu", ex)


# ===================================================================== modül
class SmsCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.report = ReportTab(self.nb, app, self)
        self.mine = MineTab(self.nb, app)
        self.mine.master_center = self                  # type: ignore[attr-defined]
        self.tabs: dict[str, ttk.Frame] = {"report": self.report, "mine": self.mine}
        manage = app.actor.can("sms.manage")
        if manage:
            self.cases = CasesTab(self.nb, app, self)
            self.actions = ActionsTab(self.nb, app, self)
            self.dash = DashboardTab(self.nb, app, self)
            self.tabs.update(cases=self.cases, actions=self.actions, dash=self.dash)
        titles = {"report": "Olay bildir", "mine": "Bildirimlerim ve faaliyetlerim", "cases": "Olay kayıtları",
                  "actions": "Faaliyetler", "dash": "Risk ve göstergeler"}
        order = ["cases", "actions", "dash", "report", "mine"] if manage else ["report", "mine"]
        for k in order:
            self.nb.add(self.tabs[k], text=titles[k])

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def on_show(self) -> None:
        self.report.on_show()
        self.refresh()

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        snap = S.snapshot()
        self.mine.load(snap)
        for k in ("cases", "actions", "dash"):
            if k in self.tabs:
                self.tabs[k].load(snap)       # type: ignore[attr-defined]
        if hasattr(self.app, "_count_sms"):
            self.app._count_sms()
