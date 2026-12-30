"""Emniyet ve karar destek araçları.

Her araç bağımsız bir çerçevedir (ttk.Frame); hem Emniyet Merkezi penceresinde
sekme olarak hem de rol çalışma alanlarında doğrudan kullanılır.
"""
from __future__ import annotations

import threading
import tkinter as tk
import tkinter.messagebox as mb
from datetime import datetime, timedelta
from tkinter import ttk
from typing import Optional

from avionics import airports as avair
from avionics import birdstrike as avbird
from avionics import diversion as avdiv
from avionics import fatigue as avftl
from avionics import fuel as avfuel
from avionics import geo as avgeo
from avionics import health as avhealth
from avionics import weather as avwx
from cockpit_ai import notify

from .. import notam, passenger
from ..config import BIRD_ROUTES, PHASE_TEXT
from . import theme as T

NOTE = "Hesaplamalar ICAO/EASA kurallarının sadeleştirilmiş modelleridir; nihai karar yetkili personele aittir."


def _airport_choices() -> list[str]:
    return [f"{a.icao}  {a.iata}  {a.name}" for a in avair.AIRPORTS]


def _ap_from_choice(text: str) -> Optional[avair.Airport]:
    return avair.find(text.split()[0]) if text.strip() else None


def _choice_for(iata: str) -> str:
    a = avair.find(iata)
    return f"{a.icao}  {a.iata}  {a.name}" if a else ""


class _Tool(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(12, 10))
        self.app = app

    @property
    def ops(self):
        return self.app.ops

    def form(self) -> ttk.Frame:
        fr = ttk.Frame(self)
        fr.pack(fill="x")
        return fr

    @staticmethod
    def field(parent, row, col, label, widget, span=1):
        ttk.Label(parent, text=label, style="Muted.TLabel").grid(row=row, column=col, sticky="w", padx=(0 if col == 0 else 18, 8), pady=3)
        widget.grid(row=row, column=col + 1, columnspan=span, sticky="w", pady=3)
        return widget

    @staticmethod
    def entry(parent, value="", width=10) -> ttk.Entry:
        e = ttk.Entry(parent, width=width)
        e.insert(0, value)
        return e

    @staticmethod
    def combo(parent, values, value="", width=34) -> ttk.Combobox:
        c = ttk.Combobox(parent, values=values, width=width, state="readonly")
        c.set(value)
        return c

    def refresh(self) -> None:   # canlı araçlar override eder
        pass


# ----------------------------------------------------------------- yakıt
class FuelTool(_Tool):
    title = "Yakıt planı"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        f = self.form()
        names = list(self.ops.data.models)
        self.model = self.field(f, 0, 0, "Hava aracı", self.combo(f, names, "Airbus A321neo" if "Airbus A321neo" in names else (names[0] if names else ""), 30))
        self.org = self.field(f, 1, 0, "Kalkış", self.combo(f, _airport_choices(), _choice_for("ESB"), 30))
        self.dst = self.field(f, 2, 0, "Varış", self.combo(f, _airport_choices(), _choice_for("IST"), 30))
        self.alt = self.field(f, 0, 2, "Seyir irtifası (ft)", self.entry(f, ""))
        self.hw = self.field(f, 1, 2, "Ort. karşı rüzgar (kt)", self.entry(f, "0"))
        self.extra = self.field(f, 2, 2, "Ek yakıt (kg)", self.entry(f, "0"))
        ttk.Button(f, text="Hesapla", style="Primary.TButton", command=self.run).grid(row=0, column=4, padx=(18, 0), sticky="w")
        ttk.Label(f, text="Boş irtifa: tipe göre optimum.  Kuyruk rüzgarı için eksi değer.", style="Muted.TLabel").grid(
            row=3, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self.out = T.text_box(self, 11)
        self.out.pack(fill="x", pady=(8, 10))
        T.section(self, "Uçuş içi yakıt izleme — ICAO Annex 6 MINIMUM / MAYDAY FUEL").pack(fill="x", pady=(0, 4))
        self.tv = T.tree(self, [("id", "Uçuş", 80, "w"), ("model", "Tip", 140, "w"), ("faz", "Faz", 80, "w"),
                                ("fob", "FOB kg", 80, "e"), ("dest", "Varışa kg", 80, "e"), ("land", "İnişte kg", 80, "e"),
                                ("res", "Final rez. kg", 90, "e"), ("st", "Değerlendirme", 360, "w")], 7)
        self.tv.holder.pack(fill="both", expand=True)

    def run(self) -> None:
        m = self.ops.data.get_model(self.model.get())
        a, b = _ap_from_choice(self.org.get()), _ap_from_choice(self.dst.get())
        if not (m and a and b):
            mb.showwarning("Eksik bilgi", "Hava aracı, kalkış ve varış meydanını seçin.", parent=self)
            return
        try:
            alt = float(self.alt.get()) if self.alt.get().strip() else None
            hw, extra = float(self.hw.get() or 0), float(self.extra.get() or 0)
        except ValueError:
            mb.showerror("Geçersiz değer", "Sayısal alanları kontrol edin.", parent=self)
            return
        perf = avfuel.AircraftPerf.from_model(m)
        dist = avgeo.haversine_nm(a.pos, b.pos)
        need = avair.required_runway_m(m.mtype, m.category)
        alt_ap = min((x for x in avair.AIRPORTS if x.icao != b.icao and x.longest_rwy_m >= need),
                     key=lambda x: avgeo.haversine_nm(x.pos, b.pos), default=None)
        alt_nm = avgeo.haversine_nm(b.pos, alt_ap.pos) if alt_ap else 100
        p = avfuel.plan(perf, dist, alt, hw, alt_nm, extra)
        lines = [(f"{m.name}   {a.icao} → {b.icao}   {dist:.0f} NM   yedek: "
                  f"{alt_ap.icao if alt_ap else '—'} ({alt_nm:.0f} NM)   final rezerv {perf.reserve_min} dk", "h"), ""]
        lines += [f"  {k:<20}{v}" for k, v in p.as_rows()]
        lines += [("", "")] + [(f"  UYARI  {w}", "warn") for w in p.warnings]
        lines.append(("  SONUÇ  Plan uygulanabilir" if p.feasible else "  SONUÇ  Yakıt kapasitesi yetersiz",
                      "ok" if p.feasible else "bad"))
        T.write_lines(self.out, lines)

    def refresh(self) -> None:
        tv = self.tv
        tv.delete(*tv.get_children())
        for f in self.ops.data.flights:
            fs, st = self.ops.fuel_status.get(f.ident), self.ops.sim.state.get(f.ident)
            if not fs or not st:
                continue
            tv.insert("", "end", values=(f.ident, f.model, PHASE_TEXT.get(st.phase, st.phase), f"{fs.fob_kg:,}",
                                         f"{fs.burn_to_dest_kg:,}", f"{fs.landing_fuel_kg:,}", f"{fs.final_reserve_kg:,}",
                                         fs.message), tags=(fs.level,))


# ----------------------------------------------------------------- METAR
class MetarTool(_Tool):
    title = "METAR ve pist rüzgarı"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        f = self.form()
        self.ap = self.field(f, 0, 0, "Meydan", self.combo(f, _airport_choices(), _choice_for("ESB"), 34))
        self.xw = self.field(f, 0, 2, "Azami yan rüzgar (kt)", self.entry(f, "33", 6))
        ttk.Button(f, text="Güncel METAR al", command=self.fetch).grid(row=0, column=4, padx=(18, 0))
        T.section(self, "Ham METAR").pack(fill="x", pady=(10, 4))
        self.raw = tk.Text(self, height=2, bg=T.FIELD, fg="#ffffff", insertbackground=T.TEXT, relief="flat",
                           highlightthickness=1, highlightbackground=T.BORDER, font=T.FONTS["mono_l"], padx=8, pady=4)
        self.raw.pack(fill="x")
        self.raw.insert("1.0", "LTAC 181350Z 21018G30KT 6000 -SHRA BKN025 SCT040CB 09/04 Q1012 TEMPO 3000 TSRA")
        ttk.Button(self, text="Çözümle", style="Primary.TButton", command=self.run).pack(anchor="w", pady=6)
        self.out = T.text_box(self, 7)
        self.out.pack(fill="x")
        T.section(self, "Pist rüzgar bileşenleri").pack(fill="x", pady=(10, 4))
        self.tv = T.tree(self, [("rwy", "Pist", 60, "w"), ("hdg", "Manyetik baş", 100, "e"), ("hw", "Karşı kt", 90, "e"),
                                ("xw", "Yan kt", 90, "e"), ("gx", "Hamlede yan kt", 110, "e"), ("ok", "Durum", 140, "w")], 8)
        self.tv.holder.pack(fill="both", expand=True)

    def fetch(self) -> None:
        ap = _ap_from_choice(self.ap.get())
        if not ap:
            return
        self.raw.delete("1.0", "end")
        self.raw.insert("1.0", f"{ap.icao} için METAR isteniyor…")

        def work():
            raw = avwx.fetch_metar(ap.icao)
            self.after(0, lambda: self._ready(ap, raw))
        threading.Thread(target=work, daemon=True).start()

    def _ready(self, ap, raw) -> None:
        if not self.winfo_exists():
            return
        self.raw.delete("1.0", "end")
        if not raw:
            self.raw.insert("1.0", f"{ap.icao} ")
            mb.showwarning("METAR alınamadı", "aviationweather.gov servisine ulaşılamadı. "
                           "METAR metnini elle girip Çözümle'ye basabilirsiniz.", parent=self)
            return
        self.raw.insert("1.0", raw)
        self.run()

    def run(self) -> None:
        raw = self.raw.get("1.0", "end").strip()
        m = avwx.parse_metar(raw)
        ap = avair.find(m.station) or _ap_from_choice(self.ap.get())
        try:
            xw = float(self.xw.get())
        except ValueError:
            xw = 33.0
        tag = {"VFR": "ok", "MVFR": "warn", "IFR": "bad", "LIFR": "bad"}[m.category]
        lines = [(m.describe(), "h"),
                 (f"Uçuş kategorisi {m.category}   tavan {m.ceiling_ft or '—'} ft   görüş {m.visibility_m} m", tag)]
        if ap and m.qnh_hpa and m.temp_c is not None:
            da = avwx.density_altitude_ft(ap.elev_ft, m.qnh_hpa, m.temp_c)
            lines.append((f"Yoğunluk irtifası {da:,.0f} ft (meydan {ap.elev_ft:,} ft)", "warn" if da - ap.elev_ft > 2000 else ""))
        lines += [(f"UYARI  {h}", "warn") for h in m.has_hazard]
        if m.trend:
            lines.append(f"Trend  {m.trend}")
        T.write_lines(self.out, lines)
        self.tv.delete(*self.tv.get_children())
        if ap:
            for r in avwx.runway_winds(m, ap.runway_headings(), xw):
                self.tv.insert("", "end", values=(r.runway, f"{r.heading:03.0f}°", f"{r.headwind:+.0f}",
                                                  f"{r.crosswind:+.0f}", f"{r.gust_crosswind:.0f}",
                                                  "Limit içinde" if r.within_limit else "LİMİT DIŞI"),
                               tags=("NORMAL" if r.within_limit else "RA",))


# ----------------------------------------------------------------- divert
class DivertTool(_Tool):
    title = "Acil durum / divert"

    def __init__(self, parent, app, flight=None):
        super().__init__(parent, app)
        f = self.form()
        ids = [x.ident for x in self.ops.traffic()]
        self.flight = self.field(f, 0, 0, "Uçuş", self.combo(f, ids, flight.ident if flight else (ids[0] if ids else ""), 12))
        self.kind = self.field(f, 0, 2, "Acil durum", self.combo(f, list(avdiv.URGENCY), "Motor arızası", 26))
        self.mil = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Askeri meydanları dahil et", variable=self.mil).grid(row=0, column=4, padx=(18, 0))
        ttk.Button(f, text="Alternatifleri hesapla", style="Primary.TButton", command=self.run).grid(row=0, column=5, padx=(12, 0))
        self.info = ttk.Label(self, text="", style="Value.TLabel")
        self.info.pack(anchor="w", pady=(10, 4))
        self.tv = T.tree(self, [("ap", "Meydan", 190, "w"), ("icao", "ICAO", 60, "w"), ("d", "Mesafe NM", 80, "e"),
                                ("brg", "Kerteriz", 70, "e"), ("eta", "ETA dk", 60, "e"), ("sc", "Puan", 50, "e"),
                                ("ok", "Ulaşılır", 70, "w"), ("n", "Notlar", 400, "w")], 10)
        self.tv.holder.pack(fill="both", expand=True)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(8, 0))
        ttk.Button(bar, text="Seçili meydana divert uygula", style="Danger.TButton", command=self.apply).pack(side="left")
        ttk.Label(bar, text="MAYDAY / PAN PAN — transponder 7700. Son karar kaptana aittir.", style="Muted.TLabel").pack(side="left", padx=12)
        self._opts = []
        if flight is not None:
            self.after(50, self.run)

    def run(self) -> None:
        f = self.ops.get(self.flight.get())
        if not f:
            return
        m = self.ops.data.get_model(f.model)
        st = self.ops.state(f.ident)
        req = avair.required_runway_m(m.mtype if m else "", f.kind)
        gs = st.gs_kt if st and st.gs_kt else (m.speed_kt if m else 300)
        fob = getattr(st, "fob_kg", None)            # gözetim verisinde yakıt yoktur
        perf = avfuel.AircraftPerf.from_model(m) if m else None
        metars = {i: avwx.parse_metar(r) for i, r in self.ops.metar_cache.items() if r}
        self._opts = avdiv.advise((f.lat, f.lon), gs, req, self.kind.get(), fob, m.fuel_kgh if m else None,
                                  perf.reserve_min if perf else 30, metars,
                                  allow_military=self.mil.get() or f.kind == "military",
                                  candidates=notam.apply_closures(avair.AIRPORTS))
        cl = notam.current_closures()
        for o in self._opts:
            c = cl.get(o.airport.icao)
            if c:
                o.notes.extend(c.notes)
        fob_txt = f"FOB {fob:,.0f} kg" if fob is not None else "FOB —"
        shut = [c.icao for c in cl.values() if c.closed]
        self.info.configure(text=f"{f.ident}  {T.dms(f.lat, 'NS')} {T.dms(f.lon, 'EW')}  FL{f.altitude // 100:03d}  "
                                 f"GS {gs:.0f} kt  ·  gerekli pist ≥{req} m  ·  {fob_txt}"
                                 + (f"  ·  NOTAM ile kapalı: {', '.join(shut)}" if shut else "")
                                 + ("  ·  KONUM TAHMİNİ (tarifeden), ATC'den doğrulayın"
                                    if getattr(st, "estimated", False) else ""))
        self.tv.delete(*self.tv.get_children())
        for i, o in enumerate(self._opts):
            self.tv.insert("", "end", iid=str(i), values=(o.airport.name, o.airport.icao, f"{o.distance_nm:.0f}",
                                                          f"{o.bearing:03.0f}°", f"{o.eta_min:.0f}", f"{o.score:.0f}",
                                                          "Evet" if o.reachable else "Hayır", "; ".join(o.notes)),
                           tags=("NORMAL" if o.reachable else "RA",))

    def apply(self) -> None:
        sel = self.tv.selection()
        track = self.ops.get(self.flight.get())
        if not sel or not track:
            mb.showwarning("Seçim yok", "Listeden bir alternatif meydan seçin.", parent=self)
            return
        f = track.plan if getattr(track, "live", False) else track
        if f is None:
            mb.showinfo("Uçuş planı yok", f"{track.ident} için kayıtlı uçuş planı yok; alternatif listesi bilgi "
                                          "amaçlıdır. Divert kaydı için önce uçuş planı oluşturun.", parent=self)
            return
        if not self.app.require("flights.manage"):
            return
        o = self._opts[int(sel[0])]
        if not mb.askyesno("Divert onayı", f"{f.ident} için yeni varış {o.airport.icao} ({o.airport.name}).\n"
                           f"Mesafe {o.distance_nm:.0f} NM, tahmini {o.eta_min:.0f} dk.\n\nUygulansın mı?", parent=self):
            return
        old = f.dest
        f.route = [(round(track.lat, 4), round(track.lon, 4)), (o.airport.lat, o.airport.lon)]
        f.dest = o.airport.iata
        f.incident = f"DIVERT {old}→{o.airport.iata}: {self.kind.get()}"
        self.ops.sim.reset(f.ident)
        self.ops.data.update(f)
        self.ops.oplog.write(f.ident, "DIVERT", {"from": old, "to": o.airport.icao, "reason": self.kind.get(),
                                                 "eta_min": o.eta_min, "operator": self.app.actor_id})
        notify.post("divert", f"{f.ident}:{o.airport.icao}", f"{f.ident} divert: {old} → {o.airport.icao}",
                    f"Uçuş     : {f.ident} {f.callsign} ({f.model})\nEski varış: {old}\n"
                    f"Yeni varış: {o.airport.icao} {o.airport.name}\nGerekçe  : {self.kind.get()}\n"
                    f"Mesafe   : {o.distance_nm:.0f} NM, tahmini {o.eta_min:.0f} dk\n"
                    f"Karar    : {self.app.actor.full_name} ({self.app.actor_id})", f.ident, self.app.actor_id)
        self.app.on_data_changed()
        mb.showinfo("Divert uygulandı", f"{f.ident} yeni varış: {o.airport.icao}. Operasyon kaydı oluşturuldu.", parent=self)


# ----------------------------------------------------------------- trafik
class TrafficTool(_Tool):
    title = "Trafik (STCA / TCAS)"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        ttk.Label(self, text="Ayırma minimumu 5 NM yatay / 1000 ft dikey (ICAO Doc 4444). "
                             "TA/RA eşikleri TCAS II v7.1 duyarlılık seviyelerine göredir.", style="Muted.TLabel").pack(anchor="w")
        self.summary = ttk.Label(self, text="", style="Value.TLabel")
        self.summary.pack(anchor="w", pady=(8, 4))
        self.tv = T.tree(self, [("lv", "Seviye", 70, "w"), ("a", "Uçak A", 80, "w"), ("b", "Uçak B", 80, "w"),
                                ("r", "Menzil NM", 80, "e"), ("t", "CPA sn", 60, "e"), ("h", "CPA NM", 60, "e"),
                                ("v", "Dikey CPA ft", 90, "e"), ("ma", "Manevra A", 150, "w"), ("mb", "Manevra B", 150, "w")], 14)
        self.tv.holder.pack(fill="both", expand=True)

    def refresh(self) -> None:
        adv = self.ops.advisories
        self.tv.delete(*self.tv.get_children())
        live = self.ops.is_live                # gözetim verisinde hava aracının TCAS tavsiyesi bilinmez
        for a in adv:
            self.tv.insert("", "end", values=(a.level, a.a, a.b, f"{a.range_nm:.1f}", f"{a.t_cpa_s:.0f}", f"{a.hmd_nm:.1f}",
                                              f"{a.vsep_cpa_ft:+.0f}", "—" if live else a.action_a or "",
                                              "—" if live else a.action_b or ""), tags=(a.level,))
        n_ra = sum(1 for a in adv if a.level in ("RA", "LOSS"))
        self.summary.configure(text=f"{len(adv)} trafik bilgisi, {n_ra} RA / ayrım kaybı" if adv else "Çatışma yok",
                               foreground=T.WARNING if n_ra else (T.CAUTION if adv else T.OK))


# ----------------------------------------------------------------- kuş
class BirdTool(_Tool):
    title = "Kuş çarpma riski"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        ttk.Label(self, text=f"Mevsimsel göç seviyesi: {avbird.season_level()}.  Risk = irtifa × mevsim × günün saati × "
                             "göç koridoruna yakınlık.", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        self.tv = T.tree(self, [("id", "Uçuş", 80, "w"), ("alt", "İrtifa ft", 80, "e"), ("lv", "Risk", 90, "w"),
                                ("sc", "Skor", 60, "e"), ("c", "Koridor", 200, "w"), ("d", "Mesafe NM", 80, "e"),
                                ("adv", "Öneri", 420, "w")], 14)
        for lv, col in (("ÇOK YÜKSEK", T.WARNING), ("YÜKSEK", T.CAUTION), ("ORTA", "#cfc06a"), ("DÜŞÜK", T.TEXT)):
            self.tv.tag_configure(lv, foreground=col)
        self.tv.holder.pack(fill="both", expand=True)

    def refresh(self) -> None:
        self.tv.delete(*self.tv.get_children())
        for f in self.ops.traffic():
            alt = getattr(self.ops.est.get(f.ident), "alt", f.altitude)     # tarife uçuşu: tahmini seviye
            r = avbird.point_risk((f.lat, f.lon), alt, BIRD_ROUTES)
            self.tv.insert("", "end", values=(f.ident, f"{alt:,.0f}", r.level, f"{r.score:.2f}", r.corridor or "—",
                                              f"{r.corridor_nm:.0f}", r.advice), tags=(r.level,))


# ----------------------------------------------------------------- FTL
class FtlTool(_Tool):
    title = "Ekip görev süresi (FTL)"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        f = self.form()
        self.start = self.field(f, 0, 0, "Göreve başlama (SS:DD)", self.entry(f, "06:30", 8))
        self.sectors = self.field(f, 1, 0, "Sektör sayısı", self.entry(f, "4", 8))
        self.hours = self.field(f, 2, 0, "Planlanan FDP (saat)", self.entry(f, "11.5", 8))
        self.prev_end = self.field(f, 0, 2, "Önceki görev bitişi (dün)", self.entry(f, "20:00", 8))
        self.prev_len = self.field(f, 1, 2, "Önceki görev süresi (saat)", self.entry(f, "10", 8))
        self.d7 = self.field(f, 2, 2, "Son 7 gün görev (saat, dün hariç)", self.entry(f, "38", 8))
        self.home = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Ana üste dinlenme", variable=self.home).grid(row=3, column=1, sticky="w", pady=4)
        ttk.Button(f, text="EASA ORO.FTL kontrolü", style="Primary.TButton", command=self.run).grid(row=0, column=4, padx=(18, 0))
        self.out = T.text_box(self, 14)
        self.out.pack(fill="both", expand=True, pady=(10, 0))

    def run(self) -> None:
        try:
            hh, mm = map(int, self.start.get().split(":"))
            start = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            sectors = int(self.sectors.get())
            minutes = int(float(self.hours.get().replace(",", ".")) * 60)
            history = []
            if self.prev_end.get().strip():
                ph, pm = map(int, self.prev_end.get().split(":"))
                pend = (start - timedelta(days=1)).replace(hour=ph, minute=pm)
                if pend >= start:
                    pend -= timedelta(days=1)
                plen = float(self.prev_len.get().replace(",", "."))
                history.append(avftl.Duty(pend - timedelta(hours=plen), pend, int(plen * 40), 2))
            prior7 = float(self.d7.get().replace(",", ".") or 0)
            if prior7 > 0:
                s7 = start - timedelta(days=6)
                history.append(avftl.Duty(s7, s7 + timedelta(hours=prior7), int(prior7 * 40), 4))
        except (ValueError, IndexError):
            mb.showerror("Geçersiz değer", "Saatler SS:DD biçiminde, diğer alanlar sayı olmalıdır.", parent=self)
            return
        r = avftl.assess(start, minutes, sectors, history, self.home.get())
        tag = "ok" if r.risk == "DÜŞÜK" else ("warn" if r.risk in ("ORTA", "YÜKSEK") else "bad")
        T.write_lines(self.out, [
            ("EASA ORO.FTL — uçuş görev süresi değerlendirmesi", "h"), "",
            f"  Göreve başlama        {start:%H:%M}    sektör {sectors}",
            f"  Azami FDP (ORO.FTL.205) {r.max_fdp_min // 60}:{r.max_fdp_min % 60:02d}",
            f"  Planlanan FDP         {minutes // 60}:{minutes % 60:02d}   (%{minutes / r.max_fdp_min * 100:.0f} kullanım)",
            f"  WOCL (02–06) çakışma  {r.wocl_min} dk",
            f"  Kümülatif görev       7 gün {r.duty_7d_h} sa / 14 gün {r.duty_14d_h} sa / 28 gün {r.duty_28d_h} sa",
            f"  Asgari dinlenme       {r.min_rest_h:.1f} sa — {'sağlandı' if r.rest_before_ok else 'SAĞLANMADI'}",
            (f"  Yorgunluk riski       {r.risk}", tag), "",
        ] + [(f"  - {x}", "warn" if not r.fdp_ok else "") for x in r.findings])


# ----------------------------------------------------------------- motor
class EngineTool(_Tool):
    title = "Motor durum izleme"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        f = self.form()
        self.tail = self.field(f, 0, 0, "Tescil", self.entry(f, "TC-GVA", 10))
        self.scn = self.field(f, 0, 2, "Veri seti", self.combo(f, ["Normal yıpranma", "Hızlı EGT kaybı",
                                                                  "Kuş yutma (titreşim sıçraması)"], "Hızlı EGT kaybı", 30))
        ttk.Button(f, text="Trend analizi", style="Primary.TButton", command=self.run).grid(row=0, column=4, padx=(18, 0))
        ttk.Label(f, text="Örnek veri seti, ECTM (motor durum trend izleme) yöntemini göstermek için üretilmiştir.",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self.cv = tk.Canvas(self, height=230, bg=T.FIELD, highlightthickness=1, highlightbackground=T.BORDER)
        self.cv.pack(fill="x", pady=8)
        self.out = T.text_box(self, 9)
        self.out.pack(fill="both", expand=True)

    def run(self) -> None:
        tail = self.tail.get().strip().upper() or "TC-GVA"
        deg, ev = {"Normal yıpranma": (-3.0, None), "Hızlı EGT kaybı": (-15.0, None)}.get(self.scn.get(), (-5.0, 110))
        samples = avhealth.synthetic(tail, 150, deg, 40, ev, seed=sum(map(ord, tail)))
        r = avhealth.analyse(f"{tail} #1", samples)
        cv = self.cv
        cv.delete("all")
        cv.update_idletasks()
        W, H = max(cv.winfo_width(), 600), 230
        L, R, TP, B = 52, 16, 22, 28
        ys = [s.egt_margin_c for s in samples]
        lo, hi = min(min(ys), 10) - 2, max(ys) + 2
        X = lambda i: L + i * (W - L - R) / (len(samples) - 1)
        Y = lambda v: TP + (hi - v) * (H - TP - B) / (hi - lo)
        mono = T.FONTS["mono_s"]
        for k in range(5):
            v = lo + (hi - lo) * k / 4
            cv.create_line(L, Y(v), W - R, Y(v), fill="#20262b")
            cv.create_text(L - 6, Y(v), text=f"{v:.0f}", anchor="e", fill=T.MUTED, font=mono)
        for k in range(6):
            i = int((len(samples) - 1) * k / 5)
            cv.create_text(X(i), H - B + 6, text=str(samples[i].cycle), anchor="n", fill=T.MUTED, font=mono)
        cv.create_line(L, Y(15), W - R, Y(15), fill=T.WARNING, dash=(6, 4))
        cv.create_text(W - R, Y(15) - 3, text="Limit 15 °C", anchor="se", fill=T.WARNING, font=mono)
        pts = []
        for i, v in enumerate(ys):
            pts += [X(i), Y(v)]
        cv.create_line(*pts, fill=T.INFO, width=1)
        slope, icpt = avhealth.linear_fit([s.cycle for s in samples], ys)
        c0, c1 = samples[0].cycle, samples[-1].cycle
        cv.create_line(X(0), Y(slope * c0 + icpt), X(len(samples) - 1), Y(slope * c1 + icpt), fill=T.CAUTION, dash=(4, 3))
        cv.create_text(L, 6, text="EGT MARJI (°C)  /  ÇEVRİM", anchor="nw", fill=T.MUTED, font=T.FONTS["small_b"])
        tag = {"NORMAL": "ok", "İZLEMEDE": "warn"}.get(r.status, "bad")
        T.write_lines(self.out, [(f"{r.engine}   durum: {r.status}", tag), "",
                                 f"  EGT marjı eğilimi   {r.egt_slope_per_1000:+.1f} °C / 1000 çevrim",
                                 f"  Limite kalan        {r.cycles_to_limit if r.cycles_to_limit is not None else '—'} çevrim",
                                 f"  Son ölçüm           {ys[-1]:.1f} °C, titreşim {samples[-1].vib_ips:.2f} ips"]
                      + [(f"  BULGU  {a}", "warn") for a in (r.vib_anomalies + r.oil_findings)[:6]]
                      + ["", (f"  Öneri: {r.recommendation}", "h")])


# ----------------------------------------------------------------- yolcu hakları
class PassengerRightsTool(_Tool):
    title = "Yolcu hakları (SHY-YOLCU)"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        f = self.form()
        self.org = self.field(f, 0, 0, "Kalkış", self.combo(f, _airport_choices(), _choice_for("IST"), 30))
        self.dst = self.field(f, 1, 0, "Varış", self.combo(f, _airport_choices(), _choice_for("ESB"), 30))
        self.event = self.field(f, 2, 0, "Durum", self.combo(f, list(passenger.EVENTS), "Rötar", 20))
        self.delay = self.field(f, 0, 2, "Rötar / bekleme (dk)", self.entry(f, "150", 8))
        self.pax = self.field(f, 1, 2, "Etkilenen yolcu", self.entry(f, "180", 8))
        self.ext_km = self.field(f, 2, 2, "Dış hat mesafesi (km)", self.entry(f, "", 8))
        self.reroute = self.field(f, 3, 2, "Alternatif uçuşla gecikme (dk)", self.entry(f, "0", 8))
        self.domestic = tk.BooleanVar(value=True)
        self.extra = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="İç hat", variable=self.domestic).grid(row=3, column=1, sticky="w")
        ttk.Checkbutton(f, text="Olağanüstü hal (belgeli)", variable=self.extra).grid(row=4, column=1, sticky="w")
        ttk.Button(f, text="Değerlendir", style="Primary.TButton", command=self.run).grid(row=0, column=4, padx=(18, 0))
        ttk.Label(f, text="Dış hat mesafesi boş bırakılırsa meydanlar arası mesafe kullanılır.",
                  style="Muted.TLabel").grid(row=5, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self.out = T.text_box(self, 16)
        self.out.pack(fill="both", expand=True, pady=(10, 0))

    def prefill(self, e, delay_min: int) -> None:
        """Tarifeden seçilen uçuşla doldurur (gokvatan.schedule.Entry). Yurt dışı meydanda mesafe hesaplanır."""
        from .. import schedule
        a, b = schedule.place(e.origin), schedule.place(e.dest)
        self.org.set(_choice_for(e.origin))
        self.dst.set(_choice_for(e.dest))
        self.event.set("İptal" if e.status == "CANCELLED" else "Rötar")
        self.delay.delete(0, "end")
        self.delay.insert(0, str(max(delay_min, 0)))
        self.ext_km.delete(0, "end")
        if a and b and not (avair.find(e.origin) and avair.find(e.dest)):
            self.ext_km.insert(0, f"{avgeo.haversine_nm(a.pos, b.pos) * 1.852:.0f}")
        self.domestic.set(bool(a and b and a.icao.startswith("LT") and b.icao.startswith("LT")))
        self.run()

    def run(self) -> None:
        a, b = _ap_from_choice(self.org.get()), _ap_from_choice(self.dst.get())
        try:
            km = float(self.ext_km.get()) if self.ext_km.get().strip() else (
                avgeo.haversine_nm(a.pos, b.pos) * 1.852 if a and b else 0)
            r = passenger.assess(self.event.get(), km, self.domestic.get(), int(self.delay.get() or 0),
                                 int(self.pax.get() or 1), self.extra.get(), int(self.reroute.get() or 0))
        except ValueError:
            mb.showerror("Geçersiz değer", "Sayısal alanları kontrol edin.", parent=self)
            return
        lines = [(f"{self.event.get()}  ·  {r.distance_band}  ·  {km:.0f} km", "h"), "",
                 (f"  İkram yükümlülüğü    {'VAR' if r.care_due else 'yok'} (eşik {r.care_threshold_h:.0f} saat)",
                  "warn" if r.care_due else "ok"),
                 (f"  İade hakkı           {'VAR' if r.refund_right else 'yok'}", "warn" if r.refund_right else "ok"),
                 f"  Kişi başı tazminat   {r.compensation_eur} €",
                 (f"  Toplam tazminat      {r.total_eur:,} €".replace(",", "."), "h"), "",
                 ("  Yükümlülükler", "muted")]
        lines += [f"  - {o}" for o in r.obligations] or ["  - Yok"]
        lines += ["", ("  Notlar", "muted")] + [f"  - {n}" for n in r.notes]
        lines += ["", ("  Kaynak: SHY-YOLCU özeti. Uygulamadan önce güncel mevzuatı SHGM'den doğrulayın.", "muted")]
        T.write_lines(self.out, lines)


# ----------------------------------------------------------------- denetim
class AuditTool(_Tool):
    title = "Denetim kaydı"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        from cockpit_ai.audit import AuditLog
        self.audit = AuditLog()
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        self.status = ttk.Label(bar, text="", style="Value.TLabel")
        self.status.pack(side="left")
        ttk.Button(bar, text="Dışa aktar (CSV)", command=self.export).pack(side="right")
        ttk.Button(bar, text="Zinciri doğrula ve yenile", command=self.load).pack(side="right", padx=(0, 6))
        self.only_sec = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Yalnızca güvenlik olayları", variable=self.only_sec, command=self.load).pack(side="right", padx=12)
        self.summary = ttk.Label(self, text="", style="Muted.TLabel")
        self.summary.pack(anchor="w", pady=(6, 6))
        self.tv = T.tree(self, [("ts", "Zaman", 150, "w"), ("actor", "Kullanıcı", 90, "w"), ("ev", "Olay", 150, "w"),
                                ("d", "Ayrıntı", 520, "w")], 18)
        self.tv.holder.pack(fill="both", expand=True)
        self.load()

    SECURITY = {"LOGIN_FAIL", "ACCOUNT_LOCKED", "PIN_RESET", "ROLE_CHANGE", "ACCOUNT_DELETE", "ACCOUNT_DISABLE",
                "BRIDGE_DENIED", "ACCOUNT_UNLOCK", "BOZUK_SATIR", "POLICY_CHANGE", "FIREWALL_CHANGE",
                "SESSION_REVOKED", "BRIDGE_TOKEN_ROTATED", "INTEGRITY_BASELINE", "INTEGRITY_CHECK", "PIN_EXPIRED",
                "RECORDS_EXPORT"}

    def export(self) -> None:
        def done(path, n):
            self.audit.write(getattr(self.app, "actor_id", "") or self.app.actor.staff_id, "RECORDS_EXPORT",
                             {"kayit": "denetim", "satir": n})
            mb.showinfo("Dışa aktarıldı", f"{n} satır kaydedildi:\n{path}", parent=self)
        T.export_tree(self.tv, self, f"denetim_kaydi_{datetime.now():%Y%m%d_%H%M}.csv", done)

    def load(self) -> None:
        s = self.audit.security_summary()
        self.status.configure(text=("Hash zinciri BÜTÜN" if s["chain_ok"] else f"Hash zinciri KIRIK — ilk bozuk kayıt #{s['first_bad']}")
                              + f"   ·   {s['records']} kayıt",
                              foreground=T.OK if s["chain_ok"] else T.WARNING)
        failed = ", ".join(f"{k}: {v}" for k, v in sorted(s["failed_logins"].items(), key=lambda kv: -kv[1])[:6]) or "yok"
        self.summary.configure(text=f"Başarısız giriş denemeleri: {failed}   ·   Hesap kilitleme: {s['lockouts']}")
        self.tv.delete(*self.tv.get_children())
        for r in reversed(self.audit.read(1000)):
            ev = r.get("event", "")
            if self.only_sec.get() and ev not in self.SECURITY and "FAIL" not in ev and "LOCK" not in ev:
                continue
            tag = "RA" if ("FAIL" in ev or "LOCK" in ev or ev == "BOZUK_SATIR") else ""
            det = r.get("details") or r.get("raw", "")
            self.tv.insert("", "end", values=(r.get("ts", ""), r.get("actor", ""), ev,
                                              det if isinstance(det, str) else ", ".join(f"{k}={v}" for k, v in det.items())),
                           tags=(tag,))


# ----------------------------------------------------------------- pencere
class SafetyPanel(ttk.Frame):
    """Emniyet araçları sekmeleri (gömülebilir). Canlı araçlar 1,5 sn'de bir yenilenir."""

    def __init__(self, parent, app, tab: str = "fuel", flight=None):
        super().__init__(parent)
        self.app = app
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self.tools: dict[str, _Tool] = {}
        spec = [("fuel", FuelTool), ("metar", MetarTool), ("divert", DivertTool), ("traffic", TrafficTool),
                ("birds", BirdTool), ("ftl", FtlTool)]
        if app.has_permission("maintenance.view"):
            spec.append(("engine", EngineTool))
        for key, cls in spec:
            tool = cls(self.nb, app, flight) if cls is DivertTool else cls(self.nb, app)
            self.nb.add(tool, text=cls.title)
            self.tools[key] = tool
        if tab in self.tools:
            self.nb.select(self.tools[tab])
        self._live()

    def select(self, tab: str) -> None:
        if tab in self.tools:
            self.nb.select(self.tools[tab])

    def _live(self) -> None:
        if not self.winfo_exists():
            return
        for key in ("fuel", "traffic", "birds"):
            self.tools[key].refresh()
        self.after(1500, self._live)


class SafetyCenter(T.Dialog):
    """Emniyet merkezi ayrı pencerede (konsoldan bağlamsal açılış)."""

    def __init__(self, app, tab: str = "fuel", flight=None):
        super().__init__(app.root, "Emniyet Merkezi", NOTE, size="1180x760")
        self.panel = SafetyPanel(self.body, app, tab, flight)
        self.panel.pack(fill="both", expand=True)
        self.add_button("Kapat", self.close)
        self.show()
