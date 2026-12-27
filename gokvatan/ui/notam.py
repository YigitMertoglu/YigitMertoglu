"""NOTAM modülü: yürürlükteki NOTAM'lar, içe aktarma, uçuş öncesi bilgi bülteni."""
from __future__ import annotations

import tkinter as tk
import tkinter.filedialog as fd
import tkinter.messagebox as mb
from tkinter import ttk
from typing import Optional

from cockpit_ai import paths

from .. import notam as N
from ..reporting import open_file
from . import theme as T
from .sms import TextDialog

STATE_TAG = {"active": "", "pending": "pend", "expired": "dim", "cancelled": "dim", "replaced": "dim"}
GROUPS = ["Tümü", "Saha ve uyarı", "Meydan ve pist", "Seyrüsefer / ILS", "Diğer"]

SAMPLE = """(A2381/26 NOTAMN
Q) LTAA/QRTCA/IV/BO/W/000/250/3927N03306E025
A) LTAA B) 2612270600 C) 2612281800
D) DAILY 0600-1800
E) TEMPORARY RESTRICTED AREA ACTIVATED DUE TO MILITARY EXERCISE.
F) SFC G) FL250)"""


def group_of(n: N.Notam) -> str:
    if n.is_area or n.subject.startswith(("R", "W")):
        return GROUPS[1]
    if n.subject[:1] in ("F", "M", "L"):
        return GROUPS[2]
    if n.subject[:1] in ("I", "N"):
        return GROUPS[3]
    return GROUPS[4]


def detail_lines(rec: N.Record) -> list:
    n = rec.notam
    head = f"{n.id}  ·  NOTAM{n.kind}" + (f" {n.ref}" if n.ref else "")
    lines = [(head, "h"),
             f"Durum     : {N.STATE_TEXT[rec.state()]}"
             + (f" ({rec.cancelled}{' — ' + rec.cancel_note if rec.cancel_note else ''})" if rec.cancelled else "")
             + (f" → {rec.replaced_by}" if rec.replaced_by else ""),
             f"Yer       : {n.location}   FIR {n.fir or '—'}",
             f"Konu      : {n.subject_text()}   ({n.qcode or 'Q kodu yok'})",
             f"Geçerlilik: {n.period_text()}"]
    if n.schedule:
        lines.append(f"Saatler   : {n.schedule}")
    lines.append(f"Limit     : {n.limits_text()}")
    if n.lat is not None:
        lines.append(f"Merkez    : {T.dms(n.lat, 'NS')} {T.dms(n.lon, 'EW')}"
                     + (f"   yarıçap {n.radius_nm:.0f} NM" if n.radius_nm is not None else ""))
    eff = []
    if n.is_area and rec.state() in ("active", "pending"):
        eff.append("Haritada saha olarak gösterilir; trafik izleme ve rota önerisinde dikkate alınır.")
    if n.subject == "FA" and n.condition in N.CLOSED:
        eff.append("Meydan divert listesinden çıkarılır; bu meydana seyreden uçuşlar için uyarı üretilir.")
    if n.subject == "MR" and n.condition in N.CLOSED:
        eff.append(f"Pist {'/'.join(n.runways()) or ''} divert hesabında kullanılmaz.")
    if n.subject in ("IC", "IG", "IL", "ID") and n.condition in N.UNSERVICEABLE:
        eff.append("Divert listesinde not olarak gösterilir.")
    if eff and rec.state() in ("active", "pending"):
        lines += ["", ("GÖKVATAN'DA ETKİSİ", "h")] + [f"• {e}" for e in eff]
    lines += ["", ("METİN (E)", "h"), n.text or "—", "", ("ÖZGÜN NOTAM", "h")]
    lines += [(ln, "muted") for ln in n.raw.splitlines()]
    lines += ["", (f"İçe aktaran: {rec.by} · {N.SOURCES.get(rec.source, rec.source)} · {rec.ts[:16].replace('T', ' ')}",
                   "muted")]
    return lines


# ===================================================================== liste
class ListTab(ttk.Frame):
    def __init__(self, parent, center: "NotamCenter"):
        super().__init__(parent, padding=10)
        self.center, self.app = center, center.app
        self.recs: dict = {}
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Yer", style="Muted.TLabel").pack(side="left")
        self.c_loc = ttk.Combobox(bar, state="readonly", width=10, values=["Tümü"])
        self.c_loc.set("Tümü")
        self.c_loc.pack(side="left", padx=(6, 14))
        ttk.Label(bar, text="Tür", style="Muted.TLabel").pack(side="left")
        self.c_grp = ttk.Combobox(bar, state="readonly", width=18, values=GROUPS)
        self.c_grp.set(GROUPS[0])
        self.c_grp.pack(side="left", padx=(6, 14))
        ttk.Label(bar, text="Durum", style="Muted.TLabel").pack(side="left")
        self.c_state = ttk.Combobox(bar, state="readonly", width=24,
                                    values=["Yürürlükte ve başlayacak", "Yalnızca yürürlükte", "Tümü (geçmiş dahil)"])
        self.c_state.set("Yürürlükte ve başlayacak")
        self.c_state.pack(side="left", padx=(6, 14))
        ttk.Label(bar, text="Ara", style="Muted.TLabel").pack(side="left")
        self.e_q = ttk.Entry(bar, width=18)
        self.e_q.pack(side="left", padx=(6, 10))
        self.lbl_n = ttk.Label(bar, text="", style="Muted.TLabel")
        self.lbl_n.pack(side="left")
        ttk.Button(bar, text="Yenile", command=self.load).pack(side="right")
        for w in (self.c_loc, self.c_grp, self.c_state):
            w.bind("<<ComboboxSelected>>", lambda _e: self.fill())
        self.e_q.bind("<KeyRelease>", lambda _e: self.fill())

        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True)
        top = ttk.Frame(pw)
        side = ttk.Frame(top, padding=(10, 0, 0, 0))
        side.pack(side="right", fill="y")
        self.tv = T.tree(top, [("id", "NOTAM", 92, "center"), ("loc", "Yer", 56, "center"),
                               ("subj", "Konu", 250, "w"), ("from", "Başlangıç", 104, "center"),
                               ("to", "Bitiş (UTC)", 128, "center"), ("lim", "Limit", 96, "center"),
                               ("state", "Durum", 96, "center"), ("text", "Metin", 240, "w")], height=11)
        self.tv.holder.pack(side="left", fill="both", expand=True)
        self.tv.tag_configure("pend", foreground=T.INFO)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.show())
        self.b_map = ttk.Button(side, text="Haritada göster", command=self.on_map, width=22)
        self.b_map.pack(fill="x", pady=(0, 6))
        self.b_cancel = ttk.Button(side, text="Elle iptal et…", command=self.on_cancel, width=22)
        if self.app.actor.can("notam.manage"):
            self.b_cancel.pack(fill="x", pady=(0, 6))
        self.summary = tk.Label(side, text="", bg=T.BG, fg=T.MUTED, font=T.FONTS["small"], justify="left",
                                anchor="nw", wraplength=170)
        self.summary.pack(fill="x", pady=(14, 0))
        pw.add(top, weight=3)
        bottom = ttk.Frame(pw)
        self.txt = T.text_box(bottom, height=12)
        self.txt.pack(fill="both", expand=True, pady=(8, 0))
        pw.add(bottom, weight=2)

    def load(self) -> None:
        try:
            self.recs = N.snapshot()
        except Exception as ex:
            mb.showerror("NOTAM", str(ex), parent=self)
            return
        locs = sorted({loc for r in self.recs.values() for loc in r.notam.locations})
        self.c_loc.configure(values=["Tümü"] + locs)
        self.fill()

    def _visible(self) -> list:
        mode = self.c_state.get()
        loc, grp = self.c_loc.get(), self.c_grp.get()
        q = self.e_q.get().strip().upper()
        out = []
        for r in N.records(self.app.actor, self.recs):
            n, st = r.notam, r.state()
            if n.kind == "C" and not mode.startswith("Tümü"):
                continue
            if mode.startswith("Yürürlükte ve") and st not in ("active", "pending"):
                continue
            if mode.startswith("Yalnızca") and st != "active":
                continue
            if loc != "Tümü" and loc not in n.locations:
                continue
            if grp != GROUPS[0] and group_of(n) != grp:
                continue
            if q and q not in (n.id + " " + n.text + " " + n.location + " " + n.subject_text()).upper():
                continue
            out.append(r)
        return out

    def fill(self) -> None:
        sel = self.tv.selection()
        self.tv.delete(*self.tv.get_children())
        rows = self._visible()
        for r in rows:
            n, st = r.notam, r.state()
            s, e = n.start_dt, n.end_dt
            self.tv.insert("", "end", iid=n.id, values=(
                n.id, n.location[:9], n.subject_text() if n.kind != "C" else f"İptal: {n.ref}",
                s.strftime("%d.%m %H:%M") if s else "—",
                (e.strftime("%d.%m %H:%M") + (" EST" if n.est else "")) if e else "PERM",
                n.limits_text() if n.kind != "C" else "", N.STATE_TEXT[st], n.text[:120]),
                tags=(STATE_TAG.get(st, ""),) if STATE_TAG.get(st) else ())
        self.lbl_n.configure(text=f"{len(rows)} NOTAM")
        if sel and self.tv.exists(sel[0]):
            self.tv.selection_set(sel[0])
        self.show()
        act = [r for r in self.recs.values() if r.state() == "active" and r.notam.kind != "C"]
        zones = sum(1 for r in act if r.notam.is_area)
        cl = N.current_closures()
        shut = [c.icao for c in cl.values() if c.closed]
        rws = [f"{c.icao} {'/'.join(sorted(c.runways))}" for c in cl.values() if c.runways]
        text = f"Yürürlükte: {len(act)}\nHaritada saha: {zones}"
        if shut:
            text += "\nKapalı meydan: " + ", ".join(shut)
        if rws:
            text += "\nKapalı pist: " + "; ".join(rws)
        self.summary.configure(text=text)

    def _sel(self) -> Optional[N.Record]:
        s = self.tv.selection()
        return self.recs.get(s[0]) if s else None

    def show(self) -> None:
        r = self._sel()
        area = bool(r and r.notam.is_area)
        self.b_map.configure(state="normal" if area and self.app.actor.can("radar.view") else "disabled")
        self.b_cancel.configure(state="normal" if r and r.state() in ("active", "pending") and r.notam.kind != "C"
                                else "disabled")
        T.write_lines(self.txt, detail_lines(r) if r else
                      [("NOTAM seçin.", "muted"), "",
                       ("Yürürlükteki saha NOTAM'ları haritada mor renkli daire olarak gösterilir. Meydan ve pist "
                        "kapanışları divert hesabına, uçuş öncesi bilgi bülteni ise 'Uçuş brifingi' sekmesine "
                        "yansır.", "muted")])

    def on_map(self) -> None:
        r = self._sel()
        if not r or not r.notam.is_area:
            return
        self.app.open_module("console")
        if self.app.scope is not None:
            self.app.scope.center_on(r.notam.lat, r.notam.lon, max(80.0, (r.notam.radius_nm or 20) * 5))

    def on_cancel(self) -> None:
        r = self._sel()
        if not r:
            return

        def ok(text):
            N.cancel(self.app.actor, r.id, text)
            N.apply()
            self.center.refresh()
        TextDialog(self, "NOTAM'ı elle iptal et", f"{r.id} · {r.notam.location} · {r.notam.subject_text()}",
                   "İptal gerekçesi (ör. NOTAM ofisi telefonla bildirdi, NOTAMC bekleniyor):", "İptal et", ok,
                   "danger", "İptal hash zincirli NOTAM kaydına eklenir; NOTAMC geldiğinde ayrıca işlenir.")


# ===================================================================== içe aktarma
class ImportTab(ttk.Frame):
    def __init__(self, parent, center: "NotamCenter"):
        super().__init__(parent, padding=10)
        self.center, self.app = center, center.app
        self.source = "paste"
        right = ttk.Frame(self, padding=(14, 0, 0, 0), width=360)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        left = ttk.Frame(self)
        left.pack(side="left", fill="both", expand=True)

        T.section(left, "NOTAM metni (ICAO biçimi)").pack(fill="x")
        self.txt = T.text_box(left, height=12, wrap="none")
        self.txt.pack(fill="both", expand=True, pady=(6, 6))
        self.txt.bind("<<Modified>>", self._modified)
        bar = ttk.Frame(left)
        bar.pack(fill="x")
        ttk.Button(bar, text="Dosyadan…", command=self.from_file).pack(side="left")
        ttk.Button(bar, text="Temizle", command=self.clear).pack(side="left", padx=6)
        ttk.Button(bar, text="Çözümle", command=self.preview).pack(side="left")
        self.b_save = ttk.Button(bar, text="İçe aktar", style="Primary.TButton", command=self.save, state="disabled")
        self.b_save.pack(side="right")
        self.lbl = ttk.Label(left, text="", style="Muted.TLabel", wraplength=760, justify="left")
        self.lbl.pack(fill="x", pady=(8, 4))
        T.section(left, "Ön izleme").pack(fill="x", pady=(4, 0))
        self.tv = T.tree(left, [("id", "NOTAM", 88, "center"), ("type", "Tür", 70, "center"),
                                ("loc", "Yer", 52, "center"), ("subj", "Konu", 200, "w"),
                                ("per", "Geçerlilik (UTC)", 170, "center"), ("lim", "Limit", 90, "center"),
                                ("res", "Sonuç", 150, "w")], height=7)
        self.tv.holder.pack(fill="both", expand=True, pady=(6, 0))
        self.tv.tag_configure("err", foreground=T.WARNING)

        T.section(right, "Otomatik aktarım").pack(fill="x")
        inbox = paths.notam_inbox()
        tk.Label(right, text="AIS'ten gelen NOTAM dosyaları (.txt) bu klasöre bırakıldığında program dakikada bir "
                             "denetler, içe aktarır ve dosyayı 'islenen' alt klasörüne taşır. Okunamayan dosyalar "
                             "'hatali' klasörüne alınır.", bg=T.BG, fg=T.TEXT, font=T.FONTS["ui"], justify="left",
                 wraplength=340, anchor="w").pack(fill="x", pady=(6, 4))
        tk.Label(right, text=str(inbox), bg=T.FIELD, fg=T.MUTED, font=T.FONTS["mono_s"], justify="left",
                 wraplength=340, anchor="w", padx=6, pady=4).pack(fill="x")
        ttk.Button(right, text="Klasörü aç", command=lambda: (inbox.mkdir(parents=True, exist_ok=True),
                                                             open_file(inbox))).pack(anchor="w", pady=(6, 14))
        T.section(right, "Desteklenen biçim").pack(fill="x")
        tk.Label(right, text="NOTAMN (yeni), NOTAMR (değiştiren) ve NOTAMC (iptal eden). Q satırındaki koordinat, "
                             "yarıçap ve FL limitleri ile A), B), C), D), E), F), G) alanları okunur. Aynı NOTAM "
                             "ikinci kez aktarılmaz. Saatler UTC'dir.", bg=T.BG, fg=T.MUTED, font=T.FONTS["small"],
                 justify="left", wraplength=340, anchor="w").pack(fill="x", pady=(6, 6))
        ttk.Button(right, text="Örnek metni yapıştır", command=lambda: (self.clear(), self.txt.insert("1.0", SAMPLE),
                                                                       self.preview())).pack(anchor="w")
        self._ok: list = []

    def _modified(self, _e=None) -> None:
        if self.txt.edit_modified():
            self.b_save.configure(state="disabled")
            self.txt.edit_modified(False)

    def clear(self) -> None:
        self.txt.delete("1.0", "end")
        self.tv.delete(*self.tv.get_children())
        self.lbl.configure(text="")
        self.source = "paste"

    def from_file(self) -> None:
        p = fd.askopenfilename(parent=self, title="NOTAM dosyası", filetypes=[("Metin", "*.txt"), ("Tümü", "*.*")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as ex:
            mb.showerror("NOTAM", str(ex), parent=self)
            return
        self.clear()
        self.txt.insert("1.0", text)
        self.source = "file"
        self.preview()

    def preview(self) -> None:
        text = self.txt.get("1.0", "end")
        ok, bad = N.preview(text)
        known = N.snapshot()
        self.tv.delete(*self.tv.get_children())
        for n in ok:
            res = "Zaten kayıtlı" if n.id in known else {"N": "Eklenecek", "R": f"{n.ref} yerine geçecek",
                                                         "C": f"{n.ref} iptal edilecek"}[n.kind]
            s, e = n.start_dt, n.end_dt
            per = f"{s:%d.%m %H:%M} – " + (f"{e:%d.%m %H:%M}" + (" EST" if n.est else "") if e else "PERM")
            self.tv.insert("", "end", values=(n.id, f"NOTAM{n.kind}", n.location[:9],
                                              n.subject_text() if n.kind != "C" else "İptal",
                                              per, n.limits_text() if n.kind != "C" else "", res),
                           tags=("dim",) if n.id in known else ())
        for head, err in bad:
            self.tv.insert("", "end", values=(head.split()[0][:12] if head.split() else "?", "", "", err, "", "",
                                              "Okunamadı"), tags=("err",))
        new = [n for n in ok if n.id not in known]
        self._ok = new
        self.lbl.configure(text=f"{len(ok)} NOTAM çözümlendi, {len(new)} yeni"
                                + (f", {len(bad)} parça okunamadı (kırmızı)" if bad else "") + "."
                           if ok or bad else "Çözümlenecek metin yok.")
        self.b_save.configure(state="normal" if new else "disabled")
        self.txt.edit_modified(False)

    def save(self) -> None:
        try:
            res = N.import_text(self.app.actor, self.txt.get("1.0", "end"), self.source)
            counts = N.apply()
        except Exception as ex:
            mb.showerror("NOTAM", str(ex), parent=self)
            return
        self.app.toasts.show("NOTAM içe aktarıldı", res.summary() + ".", T.OK,
                             f"{counts[0]} saha NOTAM'ı haritada, {counts[1]} meydanda kapanış / arıza",
                             timeout_ms=12000)
        if self.app.scope is not None:
            self.app.scope.draw_static()
        self.clear()
        self.center.refresh()
        self.center.select("list")


# ===================================================================== brifing
class BriefingTab(ttk.Frame):
    def __init__(self, parent, center: "NotamCenter"):
        super().__init__(parent, padding=10)
        self.center, self.app = center, center.app
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="Uçuş", style="Muted.TLabel").pack(side="left")
        self.c_flt = ttk.Combobox(bar, state="readonly", width=46)
        self.c_flt.pack(side="left", padx=(6, 10))
        self.c_flt.bind("<<ComboboxSelected>>", lambda _e: self.build())
        ttk.Button(bar, text="Bülteni yazdır (PDF)", style="Primary.TButton", command=self.pdf).pack(side="right")
        self.txt = T.text_box(self, height=20)
        self.txt.pack(fill="both", expand=True)

    def load(self) -> None:
        fl = self.app.ops.data.flights
        self.c_flt.configure(values=[f"{f.ident}  {f.callsign}  {f.origin} → {f.dest}" for f in fl])
        if fl and not self.c_flt.get():
            self.c_flt.current(0)
        self.build()

    def _flight(self):
        v = self.c_flt.get().split()
        return self.app.ops.data.get(v[0]) if v else None

    def build(self) -> None:
        f = self._flight()
        if f is None:
            T.write_lines(self.txt, [("Uçuş seçin.", "muted")])
            return
        b = N.briefing(self.app.actor, f)
        name = lambda a, c: f"{a.icao} {a.name}" if a else c
        lines = [(f"UÇUŞ ÖNCESİ BİLGİ BÜLTENİ  ·  {f.ident} {f.callsign}", "h"),
                 f"{name(b.origin, f.origin)}  →  {name(b.dest, f.dest)}",
                 (f"Bülten {b.generated:%d.%m.%Y %H:%M} UTC · yürürlükte ve 12 saat içinde başlayacak NOTAM'lar · "
                  "rota koridoru ±25 NM", "muted"), ""]
        for title, items in ((f"KALKIŞ MEYDANI ({b.origin.icao if b.origin else f.origin})", b.dep),
                             (f"VARIŞ MEYDANI ({b.dest.icao if b.dest else f.dest})", b.arr),
                             ("ROTA ÜZERİ (SAHA / UYARI)", b.enroute), ("FIR GENELİ", b.fir)):
            lines.append((f"{title}  —  {len(items)}", "h"))
            if not items:
                lines += [("  Yürürlükte NOTAM yok.", "muted"), ""]
                continue
            for n in items:
                crit = (n.subject in ("FA", "MR") and n.condition in N.CLOSED) or n.subject in ("RP", "RD", "WM")
                lines.append((f"  {n.id}  {n.location}  {n.subject_text()}", "bad" if crit else "warn"))
                lines.append(f"      {n.period_text()}" + (f"  ·  {n.schedule}" if n.schedule else "")
                             + f"  ·  {n.limits_text()}")
                lines.append(f"      {n.text}")
            lines.append("")
        T.write_lines(self.txt, lines)

    def pdf(self) -> None:
        f = self._flight()
        if f is None:
            return
        try:
            p = N.briefing_pdf(self.app.actor, f, company=self.app.ops.data.company)
        except Exception as ex:
            mb.showerror("Uçuş brifingi", f"PDF oluşturulamadı: {ex}", parent=self)
            return
        self.app.deliver_pdf(p, f"NOTAM bülteni {f.ident}")


# ===================================================================== modül
class NotamCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tabs: dict[str, ttk.Frame] = {}
        self.list = ListTab(self.nb, self)
        self._add("list", self.list, "Yürürlükteki NOTAM'lar")
        self.imp: Optional[ImportTab] = None
        if app.actor.can("notam.manage"):
            self.imp = ImportTab(self.nb, self)
            self._add("import", self.imp, "İçe aktar")
        self.brief = BriefingTab(self.nb, self)
        self._add("brief", self.brief, "Uçuş brifingi")
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._changed())

    def _add(self, key, w, text) -> None:
        self.tabs[key] = w
        self.nb.add(w, text=text)

    def _changed(self) -> None:
        cur = self.nb.select()
        if cur == str(self.brief):
            self.brief.load()

    def select(self, key: str) -> None:
        if key in self.tabs:
            self.nb.select(self.tabs[key])

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        self.list.load()
        if self.nb.select() == str(self.brief):
            self.brief.load()
