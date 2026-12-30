"""Uçuş planı, rota seçenekleri, uçuş operasyon kaydı, firma bilgileri ve hakkında pencereleri."""
from __future__ import annotations

import threading
import time
import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Optional

from avionics import airports as avair
from avionics import geo as avgeo
from avionics.airspace import check_route
from cockpit_ai import notify

from .. import __version__
from ..config import BUILTIN_FLIGHT_IDS, CATEGORIES, PHASE_TEXT, STATUS_TEXT, ZONES, type_code
from ..models import Flight, airport_validation_message, describe_record
from . import theme as T


def _airport_values() -> list[str]:
    return [f"{a.iata}  {a.icao}  {a.name}" for a in avair.AIRPORTS]


# ================================================================= uçuş planı
class FlightPlanDialog(T.Dialog):
    """Yeni uçuş planı / plan düzenleme."""

    def __init__(self, app, flight: Optional[Flight] = None, on_saved=None):
        super().__init__(app.root, "Uçuş planını düzenle" if flight else "Yeni uçuş planı",
                         "Plan kaydedilmeden önce servis tavanı, menzil ve kısıtlı saha kontrolünden geçirilir.",
                         size="760x660")
        self.app, self.flight, self.on_saved = app, flight, on_saved
        self._picking: Optional[str] = None
        b = self.body
        b.columnconfigure(1, weight=1)
        b.columnconfigure(3, weight=1)

        T.section(b, "Kimlik").grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        self.e_ident = ttk.Entry(b, width=14)
        self.e_call = ttk.Entry(b, width=20)
        self.kind = ttk.Combobox(b, state="readonly", values=list(CATEGORIES.values()), width=18)
        self.kind.set(CATEGORIES["passenger"])
        self.models = list(app.ops.data.models)
        self.model = ttk.Combobox(b, state="readonly", values=self.models, width=26)
        if self.models:
            self.model.set(self.models[0])
        self._grid(b, 1, [("Uçuş no", self.e_ident), ("Çağrı işareti", self.e_call)])
        self._grid(b, 2, [("Kategori", self.kind), ("Hava aracı", self.model)])

        T.section(b, "Güzergâh").grid(row=3, column=0, columnspan=4, sticky="ew", pady=(12, 6))
        self.org = ttk.Combobox(b, values=_airport_values(), width=30)
        self.dst = ttk.Combobox(b, values=_airport_values(), width=30)
        self.org.bind("<<ComboboxSelected>>", lambda _e: self._airport_selected("start"))
        self.dst.bind("<<ComboboxSelected>>", lambda _e: self._airport_selected("end"))
        self.e_fl = ttk.Entry(b, width=8)
        self._grid(b, 4, [("Kalkış", self.org), ("Varış", self.dst)])
        ttk.Label(b, text="Seyir irtifası (ft)", style="Muted.TLabel").grid(row=5, column=0, sticky="w", padx=(0, 10), pady=3)
        self.e_fl.grid(row=5, column=1, sticky="w", pady=3)

        self.pos = {}
        for r, (key, label) in enumerate((("start", "Başlangıç konumu"), ("end", "Hedef konumu")), start=6):
            ttk.Label(b, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            fr = ttk.Frame(b)
            fr.grid(row=r, column=1, columnspan=3, sticky="w", pady=3)
            la, lo = ttk.Entry(fr, width=11), ttk.Entry(fr, width=11)
            ttk.Label(fr, text="Enlem", style="Muted.TLabel").pack(side="left")
            la.pack(side="left", padx=(4, 10))
            ttk.Label(fr, text="Boylam", style="Muted.TLabel").pack(side="left")
            lo.pack(side="left", padx=(4, 10))
            btn = ttk.Button(fr, text="Haritadan seç", command=lambda k=key: self._pick(k))
            btn.pack(side="left")
            self.pos[key] = (la, lo, btn)

        T.section(b, "Rota noktaları").grid(row=8, column=0, columnspan=4, sticky="ew", pady=(12, 6))
        rf = ttk.Frame(b)
        rf.grid(row=9, column=0, columnspan=4, sticky="nsew")
        b.rowconfigure(9, weight=1)
        self.route = T.text_box(rf, 8, wrap="none")
        self.route.pack(side="left", fill="both", expand=True)
        side = ttk.Frame(rf)
        side.pack(side="left", fill="y", padx=(10, 0))
        self.btn_suggest = ttk.Button(side, text="Rota öner…", command=self._suggest, width=16)
        self.btn_suggest.pack(fill="x")
        ttk.Button(side, text="Doğrudan rota", command=self._direct, width=16).pack(fill="x", pady=(6, 0))
        ttk.Label(side, text="Her satır:\nenlem, boylam", style="Muted.TLabel", justify="left").pack(anchor="w", pady=(12, 0))
        self.status = ttk.Label(b, text="", style="Muted.TLabel")
        self.status.grid(row=10, column=0, columnspan=4, sticky="w", pady=(6, 0))

        self.add_button("İptal", self.close)
        self.add_button("Kaydet", self._save, "primary")
        if flight:
            self._fill(flight)
            self.e_ident.configure(state="disabled")
        self.show()

    @staticmethod
    def _grid(parent, row, pairs):
        for i, (label, w) in enumerate(pairs):
            ttk.Label(parent, text=label, style="Muted.TLabel").grid(row=row, column=i * 2, sticky="w",
                                                                    padx=(0 if i == 0 else 18, 10), pady=3)
            w.grid(row=row, column=i * 2 + 1, sticky="w", pady=3)

    # -------------------------------------------------------- yardımcılar
    @staticmethod
    def _set(e: ttk.Entry, v) -> None:
        state = str(e.cget("state"))
        e.configure(state="normal")
        e.delete(0, "end")
        e.insert(0, str(v))
        e.configure(state=state)

    def _airport_selected(self, which: str) -> None:
        ap = avair.find((self.org if which == "start" else self.dst).get().split()[0])
        if ap:
            la, lo, _ = self.pos[which]
            self._set(la, f"{ap.lat:.4f}")
            self._set(lo, f"{ap.lon:.4f}")

    def _pick(self, which: str) -> None:
        if hasattr(self.app, "open_module"):
            self.app.open_module("console")       # harita görünür olmalı
        if self.app.scope is None:
            return
        self._picking = which
        self.status.configure(text="Ana penceredeki haritada konumu işaretleyin.")
        self.app.scope.start_pick(self._picked)

    def _picked(self, lat: float, lon: float) -> None:
        if not self.winfo_exists() or not self._picking:
            return
        la, lo, _ = self.pos[self._picking]
        self._set(la, f"{lat:.4f}")
        self._set(lo, f"{lon:.4f}")
        self._picking = None
        self.status.configure(text="")
        self.lift()
        self.focus_force()

    def close(self) -> None:
        if self._picking and self.app.scope is not None:
            self.app.scope.cancel_pick()
        super().close()

    def _point(self, which: str) -> tuple[float, float]:
        la, lo, _ = self.pos[which]
        return float(la.get().replace(",", ".")), float(lo.get().replace(",", "."))

    def _kind_key(self) -> str:
        return next((k for k, v in CATEGORIES.items() if v == self.kind.get()), "passenger")

    def _direct(self) -> None:
        try:
            a, b = self._point("start"), self._point("end")
        except ValueError:
            mb.showwarning("Eksik bilgi", "Başlangıç ve hedef konumlarını girin.", parent=self)
            return
        self._set_route([a, b])

    def _set_route(self, pts) -> None:
        self.route.configure(state="normal")
        self.route.delete("1.0", "end")
        for la, lo in pts:
            self.route.insert("end", f"{la:.4f}, {lo:.4f}\n")

    def _suggest(self) -> None:
        try:
            a, b = self._point("start"), self._point("end")
        except ValueError:
            mb.showwarning("Eksik bilgi", "Önce başlangıç ve hedef konumlarını girin.", parent=self)
            return
        m = self.app.ops.data.get_model(self.model.get())
        try:
            alt = float(self.e_fl.get())
        except ValueError:
            alt = (m.alt_ft * 0.85) if m else 30_000
        tas = float(m.speed_kt) if m else 450.0
        self.btn_suggest.configure(state="disabled")
        self.status.configure(text="Rota hesaplanıyor: saha kısıtları, kuş koridorları ve seyir seviyesi rüzgarı…")

        def work():
            try:
                res, err = self.app.ops.route_planner.suggest(a, b, alt, tas), None
            except Exception as ex:
                res, err = None, str(ex)
            self.after(0, lambda: self._suggested(res, err))
        threading.Thread(target=work, daemon=True).start()

    def _suggested(self, res, err) -> None:
        if not self.winfo_exists():
            return
        self.btn_suggest.configure(state="normal")
        self.status.configure(text="")
        if err or not res:
            mb.showwarning("Rota hesaplanamadı", err or "Uygun rota bulunamadı.", parent=self)
            return
        RouteOptionsDialog(self, res, self._set_route)

    def _fill(self, f: Flight) -> None:
        self._set(self.e_ident, f.ident)
        self._set(self.e_call, f.callsign)
        self.kind.set(CATEGORIES.get(f.kind, f.kind))
        if f.model in self.models:
            self.model.set(f.model)
        for combo, code in ((self.org, f.origin), (self.dst, f.dest)):
            ap = avair.find(code)
            combo.set(f"{ap.iata}  {ap.icao}  {ap.name}" if ap else code)
        self._set(self.e_fl, f.altitude)
        self._set(self.pos["start"][0], f"{f.lat:.4f}")
        self._set(self.pos["start"][1], f"{f.lon:.4f}")
        if f.route:
            self._set(self.pos["end"][0], f.route[-1][0])
            self._set(self.pos["end"][1], f.route[-1][1])
        self._set_route(f.route)

    def _save(self) -> None:
        data = self.app.ops.data
        ident = self.e_ident.get().strip().upper()
        cs = self.e_call.get().strip().upper()
        org = self.org.get().split()[0].upper() if self.org.get().strip() else ""
        dst = self.dst.get().split()[0].upper() if self.dst.get().strip() else ""
        errors = [x for x in (airport_validation_message(org), airport_validation_message(dst)) if x]
        if not ident or not cs:
            errors.insert(0, "Uçuş no ve çağrı işareti zorunludur.")
        if not self.flight and data.get(ident):
            errors.append(f"{ident} numaralı uçuş zaten kayıtlı.")
        route = []
        try:
            for ln in self.route.get("1.0", "end").splitlines():
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    la, lo = ln.replace(";", ",").split(",")[:2]
                    route.append((float(la), float(lo)))
            lat, lon = self._point("start")
            alt = int(float(self.e_fl.get()))
        except ValueError:
            errors.append("Konum, irtifa ve rota noktaları sayısal olmalıdır.")
            lat = lon = alt = 0
        if len(route) < 2:
            errors.append("En az iki rota noktası gereklidir.")
        if errors:
            mb.showerror("Plan kaydedilemedi", "\n".join(errors), parent=self)
            return
        m = data.get_model(self.model.get())
        if m and alt > m.alt_ft:
            mb.showerror("Performans sınırı", f"{m.name} servis tavanı {m.alt_ft:,} ft; {alt:,} ft planlanamaz.", parent=self)
            return
        rc = check_route(route, ZONES, alt)
        dist = avgeo.route_length_nm(route)
        warns = list(rc.infringements) + list(rc.near_misses)
        if m and dist > m.range_nm:
            warns.append(f"Rota uzunluğu {dist:,.0f} NM, menzil {m.range_nm:,} NM'yi aşıyor.")
        if warns and not mb.askyesno("Plan uyarıları", "\n".join(f"- {w}" for w in warns) + "\n\nPlan yine de kaydedilsin mi?",
                                     parent=self):
            return
        f = Flight(ident, self._kind_key(), self.model.get(), cs, lat, lon, 0.0, m.speed_kt if m else 0, alt, org, dst, route)
        if self.flight:
            f.status, f.incident, f.last_report = self.flight.status, self.flight.incident, self.flight.last_report
            data.update(f)
            self.app.ops.sim.reset(f.ident)
            self.app.ops.oplog.write(f.ident, "PLAN_DEGISTI", {"operator": self.app.actor_id})
        else:
            data.add(f)
            self.app.ops.oplog.write(f.ident, "PLAN_EKLENDI", {"operator": self.app.actor_id})
        if self.on_saved:
            self.on_saved(f)
        self.close()


class RouteOptionsDialog(T.Dialog):
    def __init__(self, parent: FlightPlanDialog, results: list, on_select):
        src = results[0].get("source", "") if results else ""
        super().__init__(parent, "Rota seçenekleri",
                         f"A* havacılık rotalayıcısı · kısıtlı sahalar, kuş göç koridorları ve rüzgar ({src}) dikkate alındı.",
                         size="820x400", modal=True)
        self.results, self.on_select = results, on_select
        self.tv = T.tree(self.body, [("n", "Seçenek", 70, "w"), ("d", "Mesafe NM", 80, "e"), ("t", "Süre dk", 70, "e"),
                                     ("s", "Puan", 60, "e"), ("b", "Kuş riski", 80, "w"), ("w", "Rüzgar kt", 70, "e"),
                                     ("notes", "Değerlendirme", 380, "w")], 6, ui_font=True)
        self.tv.holder.pack(fill="both", expand=True)
        for i, r in enumerate(results[:3]):
            self.tv.insert("", "end", iid=str(i), values=(
                ["Önerilen", "Alternatif 1", "Alternatif 2"][i], f"{r['length_nm']:.0f}", f"{r.get('est_time_min', 0):.0f}",
                f"{r['score']:.0f}", r.get("bird_level", "—"), f"{r.get('wind_kt', 0):.0f}", "; ".join(r["notes"])))
        if results:
            self.tv.selection_set("0")
        self.tv.bind("<Double-1>", lambda _e: self._use())
        self.add_button("İptal", self.close)
        self.add_button("Rotayı uygula", self._use, "primary")
        self.show()

    def _use(self) -> None:
        sel = self.tv.selection()
        if sel:
            self.on_select(self.results[int(sel[0])]["route"])
        self.close()


# ================================================================= operasyon kaydı
class OperationsWindow(T.Dialog):
    """Uçuş durum kaydı: rötar, tamamlama, acil iniş/aktarım ve rapor."""

    INCIDENTS = ["Normal operasyon", "Teknik arıza", "Kabin / medikal durum", "Güvenlik prosedürü",
                 "Operasyonel rötar", "Meteorolojik koşullar"]
    TRANSFERS = ["Gerekmedi", "Kara yolu", "Deniz yolu", "Kara + deniz yolu", "Alternatif uçuş"]
    SEVERITY = ["Bilgi", "Düşük", "Orta", "Yüksek", "Kritik"]

    def __init__(self, app, flight: Optional[Flight] = None):
        super().__init__(app.root, "Uçuş operasyon kaydı",
                         "Durum değişikliği operasyon kaydına işlenir ve imzaya hazır PDF rapor üretilir.", size="1120x720")
        self.app = app
        self.sel: Optional[str] = flight.ident if flight else None
        pw = ttk.Panedwindow(self.body, orient="horizontal")
        pw.pack(fill="both", expand=True)
        left = ttk.Frame(pw)
        right = ttk.Frame(pw, padding=(12, 0, 0, 0))
        pw.add(left, weight=1)
        pw.add(right, weight=3)

        T.section(left, "Uçuşlar").pack(fill="x", pady=(0, 4))
        self.tv = T.tree(left, [("id", "Uçuş", 70, "w"), ("r", "Rota", 80, "w"), ("st", "Durum", 90, "w"),
                                ("src", "Kaynak", 70, "w")], 20)
        self.tv.holder.pack(fill="both", expand=True)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self._on_select())

        T.section(right, "Uçuş bilgisi").pack(fill="x", pady=(0, 4))
        self.info = T.text_box(right, 9)
        self.info.pack(fill="x")

        T.section(right, "Olay bilgisi").pack(fill="x", pady=(12, 4))
        form = ttk.Frame(right)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        self.v = {k: tk.StringVar() for k in ("incident", "severity", "landing", "delay", "transfer", "cause",
                                              "pax", "captain", "ops")}
        self.v["incident"].set(self.INCIDENTS[0])
        self.v["severity"].set("Bilgi")
        self.v["transfer"].set(self.TRANSFERS[0])
        self.v["delay"].set("0")

        def cb(key, values):
            return ttk.Combobox(form, textvariable=self.v[key], values=values, state="readonly")

        def en(key):
            return ttk.Entry(form, textvariable=self.v[key])
        rows = [("Olay türü", cb("incident", self.INCIDENTS), "Öncelik", cb("severity", self.SEVERITY)),
                ("İniş meydanı", en("landing"), "Rötar (dk)", en("delay")),
                ("Aktarım", cb("transfer", self.TRANSFERS), "Neden", en("cause"))]
        for r, (l1, w1, l2, w2) in enumerate(rows):
            ttk.Label(form, text=l1, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            w1.grid(row=r, column=1, sticky="ew", pady=3)
            ttk.Label(form, text=l2, style="Muted.TLabel").grid(row=r, column=2, sticky="w", padx=(18, 10), pady=3)
            w2.grid(row=r, column=3, sticky="ew", pady=3)
        for r, (label, key) in enumerate((("Yolcu işlemleri", "pax"), ("Kaptan notu", "captain"), ("Operasyon notu", "ops")), start=3):
            ttk.Label(form, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            en(key).grid(row=r, column=1, columnspan=3, sticky="ew", pady=3)

        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(12, 0))
        ttk.Button(bar, text="Rötar kaydet", command=lambda: self._event("DELAY")).pack(side="left")
        ttk.Button(bar, text="Uçuş tamamlandı", command=lambda: self._event("COMPLETED")).pack(side="left", padx=6)
        ttk.Button(bar, text="Yalnızca rapor", command=lambda: self._event("REPORT_ONLY")).pack(side="left")
        ttk.Button(bar, text="Acil iniş / aktarım", style="Danger.TButton",
                   command=lambda: self._event("EMERGENCY")).pack(side="right")
        from ..printing import PrintSettings
        self.auto_print = tk.BooleanVar(value=PrintSettings.load().auto)
        ttk.Checkbutton(right, text="Raporu yazıcıya gönder (ağ, yoksa USB)", variable=self.auto_print).pack(
            anchor="w", pady=(8, 0))

        T.section(right, "Son operasyon kayıtları").pack(fill="x", pady=(12, 4))
        self.log = T.tree(right, [("ts", "Zaman", 150, "e"), ("id", "Uçuş", 110, "w"), ("a", "İşlem", 130, "w"),
                                  ("d", "Ayrıntı", 300, "w")], 6)
        self.log.holder.pack(fill="both", expand=True)

        self.add_button("Kapat", self.close)
        self.show()
        self._refresh()

    def _current(self) -> Optional[Flight]:
        return self.app.ops.data.get(self.sel) if self.sel else None

    def _on_select(self) -> None:
        s = self.tv.selection()
        if s and s[0] != self.sel:
            self.sel = s[0]
            f = self._current()
            if f:
                self.v["landing"].set(f.dest)
            self._render()

    def _refresh(self) -> None:
        if not self.winfo_exists():
            return
        flights = self.app.ops.data.flights
        existing = set(self.tv.get_children())
        for f in flights:
            vals = (f.ident, f"{f.origin}–{f.dest}", STATUS_TEXT.get(f.status, f.status),
                    "Tarife" if f.schedule is not None else
                    "Sistem" if f.ident in BUILTIN_FLIGHT_IDS else "Kullanıcı")
            if f.ident in existing:
                self.tv.item(f.ident, values=vals)
            else:
                self.tv.insert("", "end", iid=f.ident, values=vals)
        for iid in existing - {f.ident for f in flights}:
            self.tv.delete(iid)
        if not self.sel and flights:
            self.sel = flights[0].ident
        if self.sel and self.tv.exists(self.sel) and self.tv.selection() != (self.sel,):
            self.tv.selection_set(self.sel)
            self.tv.see(self.sel)
            f = self._current()
            if f and not self.v["landing"].get():
                self.v["landing"].set(f.dest)
        self._render()
        self.after(2000, self._refresh)

    def _render(self) -> None:
        f = self._current()
        ops = self.app.ops
        if not f:
            T.write_lines(self.info, [("Kayıtlı uçuş yok.", "muted")])
        else:
            m = ops.data.get_model(f.model)
            st = ops.sim.state.get(f.ident)
            eta = ops.sim.eta_minutes(f.ident)
            T.write_lines(self.info, [
                (f"{f.ident}   {f.callsign}   {f.origin} → {f.dest}", "h"),
                f"Hava aracı      {f.model} ({type_code(f.model)})   {CATEGORIES.get(f.kind, f.kind)}",
                f"Durum           {STATUS_TEXT.get(f.status, f.status)}   faz: {PHASE_TEXT.get(st.phase, st.phase) if st else '—'}",
                f"Konum           {T.dms(f.lat, 'NS')}  {T.dms(f.lon, 'EW')}"
                + ("  (tarifeden tahmini)" if f.ident in ops.est else "") if f.schedule is None or f.ident in ops.est
                else "Konum           —",
                f"Seviye / sürat  FL{int(st.alt if st else f.altitude) // 100:03d}  /  GS {st.gs_kt:.0f} kt" if st else
                f"Seviye          FL{f.altitude // 100:03d}",
                f"Kalan / ETA     {st.remaining_nm:.0f} NM  /  {eta:.0f} dk (sim.)" if st and eta is not None else "Kalan / ETA     —",
                f"Yakıt (FOB)     {st.fob_kg:,.0f} kg   yakılan {st.burned_kg:,.0f} kg" if st else "Yakıt           —",
                f"Performans      {m.speed_kt} kt, tavan {m.alt_ft:,} ft, {m.fuel_kgh:,} kg/sa" if m else "Performans      —",
                f"Son rapor       {f.last_report or '—'}",
                (f"Olay            {f.incident}", "warn") if f.incident else ("Olay            —", ""),
            ])
        self.log.delete(*self.log.get_children())
        for rec in reversed(ops.oplog.tail(30)):
            self.log.insert("", "end", values=describe_record(rec))

    def _event(self, kind: str) -> None:
        f = self._current()
        if not f:
            mb.showwarning("Uçuş seçilmedi", "Listeden bir uçuş seçin.", parent=self)
            return
        try:
            delay = int(self.v["delay"].get() or 0)
        except ValueError:
            mb.showerror("Geçersiz değer", "Rötar süresi dakika olarak sayı girilmelidir.", parent=self)
            return
        titles = {"DELAY": "rötar kaydı", "COMPLETED": "uçuş tamamlama", "EMERGENCY": "acil iniş / aktarım",
                  "REPORT_ONLY": "rapor"}
        if kind != "REPORT_ONLY" and not mb.askyesno("Onay", f"{f.ident} için {titles[kind]} işlemi yapılsın mı?", parent=self):
            return
        now = datetime.now().strftime("%H:%M:%S")
        resolution = {"COMPLETED": "Uçuş tamamlandı", "REPORT_ONLY": "Ara rapor",
                      "EMERGENCY": "Acil iniş sonrası yolcu aktarım planı uygulandı",
                      "DELAY": f"{delay} dk rötar kaydı oluşturuldu"}[kind]
        operation = {
            "report_title": "Uçuş Tamamlama ve Olay Raporu" if kind != "REPORT_ONLY" else "Uçuş Operasyon Raporu",
            "incident_type": self.v["incident"].get(), "severity": self.v["severity"].get(),
            "landing_site": self.v["landing"].get().strip().upper() or f.dest, "delay_min": delay,
            "transfer_mode": self.v["transfer"].get(), "cause": self.v["cause"].get(),
            "passenger_action": self.v["pax"].get(), "captain_note": self.v["captain"].get(),
            "ops_note": self.v["ops"].get(), "resolution": resolution,
            "timeline": [[now, f"{titles[kind].capitalize()} işlemi {self.app.actor_id} tarafından onaylandı."]],
        }
        if kind == "EMERGENCY":
            f.status = "EMERGENCY_LANDED"
            self.app.ops.oplog.write(f.ident, "ACIL_DURUM", {
                "type": operation["incident_type"], "severity": operation["severity"],
                "landing": operation["landing_site"], "operator": self.app.actor_id})
            notify.post("emergency", f"{f.ident}:{operation['incident_type']}",
                        f"{f.ident} {f.callsign} acil durum: {operation['incident_type']}",
                        f"Uçuş     : {f.ident} {f.callsign} ({f.model})\nRota     : {f.origin} – {f.dest}\n"
                        f"Olay     : {operation['incident_type']}  (önem: {operation['severity']})\n"
                        f"İniş     : {operation['landing_site']}\nBildiren : {self.app.actor.full_name} "
                        f"({self.app.actor_id})\nNot      : {operation['ops_note'] or operation['captain_note'] or '—'}",
                        f.ident, self.app.actor_id)
        elif kind == "DELAY":
            f.status = "DELAYED"
        elif kind == "COMPLETED":
            f.status, f.completed_at = "COMPLETED", time.time()
        if kind != "REPORT_ONLY":
            f.incident = f"{operation['incident_type']} — {resolution}"
        self.app.ops.data.update(f)
        self.app.make_report(f, operation, auto_print=self.auto_print.get(), parent=self)
        self._render()


# ================================================================= firma
class CompanyDialog(T.Dialog):
    FIELDS = [("Firma adı", "name"), ("Alt başlık", "slogan"), ("Adres", "address"), ("Telefon", "phone"),
              ("E-posta", "email"), ("Web sitesi", "website"), ("Vergi dairesi", "tax_office"), ("Vergi no", "tax_no")]

    def __init__(self, app):
        super().__init__(app.root, "Kurum bilgileri", "Raporların sayfa başlığında ve künyesinde kullanılır.",
                         size="560x420", modal=True)
        self.app = app
        self.body.columnconfigure(1, weight=1)
        self.e = {}
        for r, (label, key) in enumerate(self.FIELDS):
            ttk.Label(self.body, text=label, style="Muted.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=3)
            e = ttk.Entry(self.body)
            e.insert(0, app.ops.data.company.get(key, ""))
            e.grid(row=r, column=1, sticky="ew", pady=3)
            self.e[key] = e
        self.add_button("İptal", self.close)
        self.add_button("Kaydet", self._save, "primary")
        self.show()

    def _save(self) -> None:
        self.app.ops.data.update_company({k: e.get().strip() for k, e in self.e.items()})
        self.app.ops.oplog.write("-", "KURUM_BILGISI", {"operator": self.app.actor_id})
        self.close()


# ================================================================= hakkında
class AboutDialog(T.Dialog):
    TEAM = [("Yazılım ekibi lideri", "Yiğit MERTOĞLU"),
            ("Yazılım ekibi", "Yiğit MERTOĞLU, Rüzgar ŞENTABAKLAR, Hüseyin AKKOÇ"),
            ("Proje koordinatörü", "Ayşen Mercan DUYAR"),
            ("Tanıtım ve sunum", "Mete KARACA")]
    SOURCES = [("Harita", "Natural Earth 1:10m (kamu malı), çevrimdışı"),
               ("METAR", "NOAA aviationweather.gov"),
               ("Yüksek irtifa rüzgarı", "Open-Meteo basınç seviyesi tahmini"),
               ("Meydan verisi", "AIP Türkiye özetleri, OurAirports (yaklaşık değerler)")]

    def __init__(self, app):
        super().__init__(app.root, "GÖKVATAN hakkında", f"Uçuş Operasyon ve Emniyet Karar Destek Sistemi — sürüm {__version__}",
                         size="620x560", modal=True, resizable=False)
        b = self.body
        b.columnconfigure(1, weight=1)
        r = 0
        from .intro import gokvatan_logo, logo
        gv, lg = gokvatan_logo(b, 64, slogan=True, bg=T.BG), logo(b, 34, bg=T.BG)
        if gv is not None:
            gv.grid(row=r, column=0, columnspan=2, sticky="w", pady=(0, 10))
            r += 1
        if lg is not None:
            ttk.Label(b, text="Geliştiren", style="Muted.TLabel").grid(row=r, column=0, sticky="w", pady=(0, 10))
            lg.grid(row=r, column=1, sticky="w", pady=(0, 10))
            r += 1
        for title, rows in (("Proje ekibi", self.TEAM), ("Veri kaynakları", self.SOURCES)):
            T.section(b, title).grid(row=r, column=0, columnspan=2, sticky="ew", pady=(0 if r <= 2 else 12, 4))
            r += 1
            for k, v in rows:
                ttk.Label(b, text=k, style="Muted.TLabel").grid(row=r, column=0, sticky="nw", padx=(0, 14), pady=2)
                ttk.Label(b, text=v, wraplength=400, justify="left").grid(row=r, column=1, sticky="w", pady=2)
                r += 1
        ttk.Label(b, text="Bu yazılım karar destek amaçlıdır. Operasyonel kararlar yürürlükteki AIP, NOTAM ve "
                          "kurum prosedürlerine göre yetkili personel tarafından verilir.",
                  style="Muted.TLabel", wraplength=560, justify="left").grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.add_button("Kapat", self.close, "primary")
        self.show()


class ShortcutsDialog(T.Dialog):
    KEYS = [("Ctrl+1 … 9", "Modüller arasında geçiş"), ("Ctrl+L", "Ekranı kilitle"), ("Ctrl+G", "Görüşme kaydı ekle"),
            ("Ctrl+N", "Yeni uçuş planı"), ("Ctrl+E", "Seçili uçuş planını düzenle"), ("Ctrl+R", "Seçili uçuş için rapor"),
            ("F2", "Operasyon asistanı"), ("F3", "Emniyet araçları"), ("F4", "Uçuş operasyon kaydı"),
            ("Home", "Haritayı bölgeye sığdır"), ("+ / −", "Yakınlaştır / uzaklaştır"), ("Esc", "Seçimi / konum seçimini iptal et"),
            ("F11", "Tam ekran"), ("Sol tık", "İz seç"), ("Çift tık", "İzi ortala"), ("Sağ tık", "İz işlemleri menüsü"),
            ("Sürükle / tekerlek", "Kaydır / yakınlaştır")]

    def __init__(self, app):
        super().__init__(app.root, "Klavye ve fare kısayolları", size="460x560", modal=True, resizable=False)
        for r, (k, v) in enumerate(self.KEYS):
            ttk.Label(self.body, text=k, style="Value.TLabel", width=18).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Label(self.body, text=v).grid(row=r, column=1, sticky="w", pady=2)
        self.add_button("Kapat", self.close, "primary")
        self.show()
