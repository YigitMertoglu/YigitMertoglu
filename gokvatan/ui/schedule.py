"""Uçuş tarifesi modülü: geliş / gidiş tablosu, son değişiklikler, tarife kaynağı ayarı ve sütun eşlemesi."""
from __future__ import annotations

import threading
import time
import tkinter as tk
import tkinter.filedialog as fd
import tkinter.messagebox as mb
from datetime import datetime
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai import notify
from cockpit_ai.audit import AuditLog
from cockpit_ai.policy import this_station

from .. import schedule as S
from ..config import CATEGORIES
from . import theme as T

REFRESH_MS = 3000
SPANS = ["2 saat önce – 6 saat sonra", "Bugün", "Tümü"]
DIRECTIONS = ["Gidiş", "Geliş", "Tümü"]
STATES = ["Tümü", "Rötarlı", "İptal ve divert", "Tamamlanmamış"]


class ScheduleCenter(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(12, 0, 12, 12))
        self.app = app
        self._drawn: tuple = ()
        self._job = None
        actor = app.actor
        self.can_config = actor.can("admin.users") or actor.can("security.manage")

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 8))
        self.lbl_state = ttk.Label(top, text="", style="Value.TLabel", wraplength=760, justify="left")
        self.lbl_state.pack(side="left")
        if self.can_config:
            ttk.Button(top, text="Tarife kaynağı…", command=app.schedule_settings).pack(side="right")
        self.b_now = ttk.Button(top, text="Şimdi yenile", command=self._now)
        self.b_now.pack(side="right", padx=(0, 6))

        self.empty = ttk.Frame(self, padding=(0, 30))
        ttk.Label(self.empty, text="Uçuş tarifesi bağlı değil", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.empty, wraplength=760, justify="left", style="Muted.TLabel", text=(
            "Program şu an yerleşik örnek uçuşları gösteriyor. Havalimanı işletme veri tabanından (AODB) ya da tarife "
            "programından dışa aktarılan bir CSV / JSON dosyası veya bir servis adresi tanımlandığında örnek uçuşların "
            "yerine gerçek uçuşlar gelir; kapı, park yeri, rötar ve iptaller kendiliğinden güncellenir.\n\n"
            + ("Kaynağı sağ üstteki “Tarife kaynağı…” düğmesinden tanımlayın." if self.can_config else
               "Kaynağı sistem yöneticisi tanımlar."))).pack(anchor="w", pady=(8, 0))

        self.main = ttk.Frame(self)
        bar = ttk.Frame(self.main)
        bar.pack(fill="x", pady=(0, 8))
        home_dir = "Tümü" if actor.role in ("ops", "admin") else "Gidiş"
        self.c_dir = self._combo(bar, "Yön", DIRECTIONS, home_dir, 8)
        self.c_span = self._combo(bar, "Zaman", SPANS, SPANS[0], 26)
        self.c_state = self._combo(bar, "Durum", STATES, STATES[0], 16)
        ttk.Label(bar, text="Ara", style="Muted.TLabel").pack(side="left")
        self.e_q = ttk.Entry(bar, width=16)
        self.e_q.pack(side="left", padx=(6, 10))
        self.e_q.bind("<KeyRelease>", lambda _e: self.fill(True))
        self.lbl_n = ttk.Label(bar, text="", style="Muted.TLabel")
        self.lbl_n.pack(side="left")

        # Alt bölüm önce yerleşir: küçük ekranda tablo daralır, ayrıntı ve düğmeler görünür kalır
        bottom = ttk.Frame(self.main)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        right = ttk.Frame(bottom)
        right.pack(side="right", fill="both", expand=True, padx=(10, 0))
        T.section(right, "Son değişiklikler").pack(fill="x", pady=(0, 4))
        self.ch = T.tree(right, [("t", "Saat", 56, "center"), ("x", "Değişiklik", 360, "w")], 7, ui_font=True)
        self.ch.holder.pack(fill="both", expand=True)
        left = ttk.Frame(bottom)
        left.pack(side="left", fill="both", expand=True)
        T.section(left, "Seçili uçuş").pack(fill="x", pady=(0, 4))
        self.txt = T.text_box(left, height=8)
        self.txt.pack(fill="both", expand=True)
        acts = ttk.Frame(left)
        acts.pack(fill="x", pady=(6, 0))
        self.b_map = self.b_pax = None
        if app.has_permission("radar.view"):
            self.b_map = ttk.Button(acts, text="Haritada göster", command=self.on_map)
            self.b_map.pack(side="left", padx=(0, 6))
        if app.has_permission("ground.ops"):
            self.b_pax = ttk.Button(acts, text="Yolcu haklarını değerlendir", command=self.on_pax)
            self.b_pax.pack(side="left", padx=(0, 6))
        ttk.Button(acts, text="Dışa aktar (CSV)", command=self.on_export).pack(side="left")

        self.tv = T.tree(self.main, [("t", "Planlanan", 78, "center"), ("n", "Güncel", 66, "center"),
                                     ("f", "Uçuş", 84, "w"), ("d", "Yön", 60, "center"), ("p", "Meydan", 230, "w"),
                                     ("a", "Tip", 66, "center"), ("g", "Kapı", 58, "center"),
                                     ("s", "Park", 58, "center"), ("b", "Bant", 50, "center"),
                                     ("r", "Rötar", 60, "e"), ("st", "Durum", 130, "w")], 12)
        self.tv.holder.pack(fill="both", expand=True)
        for c in ("f", "st"):
            self.tv.column(c, stretch=False)
        self.tv.tag_configure("late", foreground=T.CAUTION)
        self.tv.tag_configure("off", foreground=T.WARNING)
        self.tv.bind("<<TreeviewSelect>>", lambda _e: self.show())
        if self.b_map is not None:
            self.tv.bind("<Double-1>", lambda _e: self.on_map())
        self._mode = None
        self.fill(True)
        self._job = self.after(REFRESH_MS, self._loop)

    def _combo(self, bar, label, values, value, width) -> ttk.Combobox:
        ttk.Label(bar, text=label, style="Muted.TLabel").pack(side="left")
        c = ttk.Combobox(bar, state="readonly", values=values, width=width)
        c.set(value)
        c.pack(side="left", padx=(6, 14))
        c.bind("<<ComboboxSelected>>", lambda _e: self.fill(True))
        return c

    # ------------------------------------------------------------ yenileme
    def _loop(self) -> None:
        if not self.winfo_exists():
            return
        if self.winfo_ismapped():
            self.fill()
        self._job = self.after(REFRESH_MS, self._loop)

    def on_show(self) -> None:
        self.fill(True)

    def select(self, sub: str) -> None:
        if sub == "delayed":
            self.c_dir.set("Tümü")
            self.c_state.set("Rötarlı")
            self.fill(True)

    def _now(self) -> None:
        feed = self.app.ops.schedule
        if feed is not None:
            feed.refresh_now()
            self.lbl_state.configure(text="Tarife alınıyor…", foreground=T.MUTED)

    def fill(self, force: bool = False) -> None:
        feed = self.app.ops.schedule
        ok, text = self.app.schedule_status()
        if ok and feed is not None:
            text += f"   Saatler: {S.ZONES_TZ[feed.cfg['tz']][0]}"
        self.lbl_state.configure(text=text, foreground=T.TEXT if ok else T.WARNING)
        self.b_now.state(["!disabled"] if feed is not None else ["disabled"])
        mode = feed is not None
        if mode != self._mode:
            self._mode = mode
            (self.empty if mode else self.main).pack_forget()
            (self.main if mode else self.empty).pack(fill="both", expand=True)
        if feed is None:
            self._drawn = ()
            return
        now = time.time()
        stamp = (id(feed), feed.version, int(now // 60))
        if not force and stamp == self._drawn:
            return
        self._drawn = stamp
        rows = self._rows(feed, now)
        keep = self.tv.selection()
        ytop = self.tv.yview()[0]
        self.tv.delete(*self.tv.get_children())
        near = None
        for k, vals, tag, t in rows:
            self.tv.insert("", "end", iid=k, values=vals, tags=(tag,) if tag else ())
            if near is None and t >= now - 900:
                near = k
        if keep and self.tv.exists(keep[0]):
            self.tv.selection_set(keep[0])
            self.tv.yview_moveto(ytop)
        elif near:
            self.tv.see(near)
        late = sum(1 for r in rows if r[2] == "late")
        off = sum(1 for r in rows if r[2] == "off")
        self.lbl_n.configure(text=f"{len(rows)} uçuş, {late} rötarlı, {off} iptal")
        self.ch.delete(*self.ch.get_children())
        for c in list(reversed(feed.changes))[:100]:
            tag = {"CANCELLED": "off", "DIVERTED": "off", "DELAY": "late"}.get(c.kind, "")
            self.ch.insert("", "end", values=(datetime.fromtimestamp(c.t, feed.tz).strftime("%H:%M"), c.text),
                           tags=(tag,) if tag else ())
        self.ch.tag_configure("late", foreground=T.CAUTION)
        self.ch.tag_configure("off", foreground=T.WARNING)
        self.show()

    def _rows(self, feed, now: float) -> list:
        want, span, state = self.c_dir.get(), self.c_span.get(), self.c_state.get()
        q = S.norm(self.e_q.get())
        today = datetime.fromtimestamp(now, feed.tz).date()
        out = []
        for k, e in feed.entries.items():
            dep = e.is_departure(feed.home)
            if want != "Tümü" and dep != (want == "Gidiş"):
                continue
            plan, cur = e.time_at(feed.home)
            if span == SPANS[0] and not (now - 7200 <= max(plan, cur) and min(plan, cur) <= now + 6 * 3600):
                continue
            pd = datetime.fromtimestamp(plan, feed.tz)
            if span == SPANS[1] and pd.date() != today:
                continue
            ph = S.phase(e, now, feed.home, feed.reports)
            st = S.status_text(e, now, feed.home, feed.reports)
            off = e.status in ("CANCELLED", "DIVERTED")
            late = not off and (e.delay(feed.home) >= S.DELAY_MIN or st == S.STATUS_LABEL["DELAYED"])
            done = ph == "ARRIVED" or dep and ph == "AIRBORNE"
            if state == STATES[1] and not late or state == STATES[2] and not off or state == STATES[3] and (done or off):
                continue
            other = e.dest if dep else e.origin
            if q and not any(q in S.norm(x) for x in (e.flight, e.callsign, e.airline, S.place_label(other), other,
                                                      e.gate, e.stand, e.reg)):
                continue
            cd = datetime.fromtimestamp(cur, feed.tz)
            dl = e.delay(feed.home)
            vals = (f"{pd:%H:%M}" if pd.date() == today else f"{pd:%d.%m %H:%M}",
                    f"{cd:%H:%M}" if abs(cur - plan) >= 60 else "", e.flight, "Gidiş" if dep else "Geliş",
                    S.place_label(other), e.acft or "—", e.gate or "—", e.stand or "—", e.belt or "—",
                    f"{dl} dk" if dl >= 1 and not off else "", st)
            out.append((k, vals, "off" if off else "dim" if done else "late" if late else "", plan))
        out.sort(key=lambda r: (r[3], r[0]))
        return out

    # ------------------------------------------------------------ seçili uçuş
    def _entry(self):
        feed, s = self.app.ops.schedule, self.tv.selection()
        return (feed, s[0], feed.entries.get(s[0])) if feed is not None and s else (feed, None, None)

    def show(self) -> None:
        feed, key, e = self._entry()
        ops = self.app.ops
        f = ops.data.get(key) if key else None
        if self.b_map is not None:
            on_map = key is not None and any(x.ident == key for x in ops.traffic())
            self.b_map.state(["!disabled"] if on_map else ["disabled"])
        if self.b_pax is not None:
            self.b_pax.state(["!disabled"] if e is not None else ["disabled"])
        if e is None:
            T.write_lines(self.txt, [("Listeden bir uçuş seçin.", "muted")])
            return

        def hm(t):
            return datetime.fromtimestamp(t, feed.tz).strftime("%d.%m %H:%M") if t else "—"
        ap = " (hesaplanan)"
        lines = [(f"{e.flight}   {S.place_label(e.origin)} → {S.place_label(e.dest)}", "h"),
                 f"Kalkış       planlanan {hm(e.std)}{ap if e.std_calc else ''}   tahmini {hm(e.etd)}   "
                 f"gerçekleşen {hm(e.atd)}",
                 f"Varış        planlanan {hm(e.sta)}{ap if e.sta_calc else ''}   tahmini {hm(e.eta)}   "
                 f"gerçekleşen {hm(e.ata)}",
                 f"Hava aracı   {e.acft or '—'}   tescil {e.reg or '—'}   {CATEGORIES.get(e.kind, e.kind)}"
                 + (f"   {e.airline}" if e.airline else ""),
                 f"Çağrı işareti {e.callsign}   terminal {e.terminal or '—'}   kapı {e.gate or '—'}   "
                 f"park {e.stand or '—'}   bant {e.belt or '—'}",
                 f"Durum        {S.status_text(e, time.time(), feed.home, feed.reports)}"
                 + (f"   (kaynakta: {e.status_raw})" if e.status_raw else "")]
        if e.remark:
            lines.append(f"Açıklama     {e.remark}")
        if f is not None and f.incident:
            lines.append((f"Olay         {f.incident}", "warn"))
        T.write_lines(self.txt, lines)

    def on_map(self) -> None:
        _feed, key, _e = self._entry()
        if key and any(x.ident == key for x in self.app.ops.traffic()):
            self.app.open_module("console")
            self.app.select(key)
            self.app._center_selected()

    def on_pax(self) -> None:
        feed, _key, e = self._entry()
        if e is None:
            return
        self.app.open_module("ground")
        page = self.app.pages.get("ground")
        if page is not None:
            page.prefill(e, e.delay(feed.home))

    def on_export(self) -> None:
        def done(path, n):
            self.app.ops.oplog.write("TARİFE", "TARIFE", {"islem": "dışa aktarma", "satir": n,
                                                          "operator": self.app.actor_id})
            mb.showinfo("Dışa aktarıldı", f"{n} satır kaydedildi:\n{path}", parent=self)
        T.export_tree(self.tv, self, f"ucus_tarifesi_{datetime.now():%Y%m%d_%H%M}.csv", done)


# ===================================================================== sütun eşlemesi
class MappingDialog(T.Dialog):
    AUTO = "(otomatik)"

    def __init__(self, parent, report: S.Report, mapping: dict, on_save: Callable[[dict], None]):
        super().__init__(parent, "Sütun eşlemesi", "Kaynaktaki sütunların hangi bilgiye karşılık geldiği. Tanınan "
                         "sütunlar kendiliğinden eşlenir; yalnızca yanlış ya da boş olanları seçin.", size="820x620",
                         modal=True)
        self.on_save = on_save
        self.c: dict[str, ttk.Combobox] = {}
        half = (len(S.FIELDS) + 1) // 2
        for i, (f, label) in enumerate(S.FIELDS.items()):
            r, col = i % half, (i // half) * 2
            auto = report.used.get(f, "") if f not in mapping else ""
            ttk.Label(self.body, text=label, style="Muted.TLabel").grid(row=r, column=col, sticky="w",
                                                                       padx=(0 if col == 0 else 20, 10), pady=3)
            first = f"{self.AUTO} {auto}".strip()
            c = ttk.Combobox(self.body, state="readonly", values=[first] + report.columns, width=30)
            c.set(mapping.get(f) if mapping.get(f) in report.columns else first)
            c.grid(row=r, column=col + 1, sticky="ew", pady=3)
            self.c[f] = c
        self.body.columnconfigure(1, weight=1)
        self.body.columnconfigure(3, weight=1)
        ttk.Label(self.body, style="Muted.TLabel", wraplength=760, justify="left", text=(
            "En az uçuş numarası, bir planlanan saat ve yön (ya da kalkış / varış meydanı) gerekir.")).grid(
            row=half, column=0, columnspan=4, sticky="w", pady=(12, 0))
        self.add_button("İptal", self.close)
        self.add_button("Tamam", self._ok, "primary")
        self.show()

    def _ok(self) -> None:
        m = {f: c.get() for f, c in self.c.items() if not c.get().startswith(self.AUTO)}
        self.close()
        self.on_save(m)


# ===================================================================== kaynak ayarı
class ScheduleSourceDialog(T.Dialog):
    def __init__(self, parent: tk.Misc, actor_id: str, apply: Callable[[dict], str]):
        super().__init__(parent, "Tarife kaynağı", "Uçuş tarifesinin nereden alınacağını belirler. Kaydedildiğinde "
                         "hemen uygulanır; yerleşik örnek uçuşların yerine tarifedeki uçuşlar gelir.",
                         size="800x680", modal=True)
        self.actor_id, self.apply = actor_id, apply
        cfg = S.load_config()
        self.managed = bool(cfg.get("managed"))
        self.mapping = dict(cfg["mapping"])
        self.report: Optional[S.Report] = None
        b = self.body
        b.columnconfigure(1, weight=1)
        T.section(b, "Kaynak").grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.src = tk.StringVar(value=cfg["source"])
        self.radios = []
        for i, (key, label) in enumerate(S.SOURCES.items()):
            r = ttk.Radiobutton(b, text=label, value=key, variable=self.src, command=self._sync)
            r.grid(row=1 + i, column=0, columnspan=3, sticky="w", pady=1)
            self.radios.append(r)

        T.section(b, "Bağlantı").grid(row=4, column=0, columnspan=3, sticky="ew", pady=(12, 6))
        self.e = {k: ttk.Entry(b) for k in ("home", "file", "url", "header", "token")}
        self.e["token"].configure(show="•")
        for k, w in self.e.items():
            w.insert(0, cfg[k] if not (k == "token" and self.managed) else "")
        T.form_grid(b, [("Meydan (IATA / ICAO)", self.e["home"]), ("Tarife dosyası", self.e["file"]),
                        ("Servis adresi", self.e["url"]), ("Anahtar başlığı (isteğe bağlı)", self.e["header"]),
                        ("Erişim anahtarı", self.e["token"])], start_row=5, label_width=26)
        self.e["home"].configure(width=8)
        self.e["home"].grid_configure(sticky="w")
        self.btn_file = ttk.Button(b, text="Seç…", command=self._pick)
        self.btn_file.grid(row=6, column=2, padx=(6, 0))
        opt = ttk.Frame(b)
        opt.grid(row=11, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.tz_names = {v[0]: k for k, v in S.ZONES_TZ.items()}
        self.c_tz = self._opt(opt, "Kaynaktaki saatler", list(self.tz_names), S.ZONES_TZ[cfg["tz"]][0], 22)
        self.c_int = self._opt(opt, "Sorma aralığı (sn)", ["15", "30", "60", "120", "300", "600"],
                               str(cfg["interval"]), 6)
        self.ages = {"Denetleme": 0, "30 dakika": 30, "1 saat": 60, "6 saat": 360, "24 saat": 1440, "7 gün": 10080}
        age = next((k for k, v in self.ages.items() if v == cfg["max_age_min"]), f"{cfg['max_age_min']} dk")
        self.ages.setdefault(age, cfg["max_age_min"])
        opt = ttk.Frame(b)
        opt.grid(row=12, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.c_age = self._opt(opt, "Dosya yenilenmezse uyar", list(self.ages), age, 11)

        T.section(b, "Sınama").grid(row=13, column=0, columnspan=3, sticky="ew", pady=(12, 6))
        bar = ttk.Frame(b)
        bar.grid(row=14, column=0, columnspan=3, sticky="ew")
        self.btn_test = ttk.Button(bar, text="Kaynağı sına", command=self._test)
        self.btn_test.pack(side="left")
        self.btn_map = ttk.Button(bar, text="Sütun eşlemesi…", command=self._map)
        self.btn_map.pack(side="left", padx=(6, 0))
        self.btn_sample = ttk.Button(bar, text="Örnek dosya oluştur…", command=self._sample)
        self.btn_sample.pack(side="left", padx=(6, 0))
        self.lbl = ttk.Label(b, text="", style="Muted.TLabel", wraplength=740, justify="left")
        self.lbl.grid(row=15, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.out = T.text_box(b, height=4)
        self.out.grid(row=16, column=0, columnspan=3, sticky="nsew", pady=(6, 0))
        b.rowconfigure(16, weight=1)
        if self.managed:
            ttk.Label(b, text="Ayar bilgi işlem birimi tarafından belirlenmiş "
                              f"({cfg.get('managed_file', '')}); buradan değiştirilemez.", style="Caution.TLabel",
                      wraplength=740, justify="left").grid(row=17, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.add_button("Kapat" if self.managed else "İptal", self.close)
        if not self.managed:
            self.add_button("Kaydet ve uygula", self._save, "primary")
        self._sync()
        self.show()

    @staticmethod
    def _opt(parent, label, values, value, width) -> ttk.Combobox:
        ttk.Label(parent, text=label, style="Muted.TLabel").pack(side="left")
        c = ttk.Combobox(parent, state="readonly", values=values, width=width)
        c.set(value)
        c.pack(side="left", padx=(6, 14))
        return c

    def _values(self) -> dict:
        if self.managed:
            return S.load_config()
        return S._clean({"source": self.src.get(), **{k: w.get() for k, w in self.e.items()},
                         "tz": self.tz_names[self.c_tz.get()], "interval": self.c_int.get(),
                         "max_age_min": self.ages[self.c_age.get()], "mapping": self.mapping})

    def _sync(self) -> None:
        s, free = self.src.get(), not self.managed
        on = {self.e["home"]: s != "off", self.e["file"]: s == "file", self.btn_file: s == "file",
              self.btn_sample: s == "file",
              self.e["url"]: s == "http", self.e["header"]: s == "http", self.e["token"]: s == "http"}
        for w, enabled in on.items():
            w.configure(state="normal" if enabled and free else "disabled")
        for w, enabled in ((self.c_tz, s != "off"), (self.c_int, s == "http"), (self.c_age, s == "file")):
            w.configure(state="readonly" if enabled and free else "disabled")
        self.btn_test.configure(state="normal" if s != "off" else "disabled")
        self.btn_map.configure(state="normal" if self.report is not None and self.report.columns and free else "disabled")
        for r in self.radios:
            r.configure(state="normal" if free else "disabled")

    def _pick(self) -> None:
        p = fd.askopenfilename(parent=self, title="Tarife dosyası",
                               filetypes=[("Tarife", "*.csv *.json *.txt"), ("Tüm dosyalar", "*.*")])
        if p:
            self.e["file"].delete(0, "end")
            self.e["file"].insert(0, p)

    def _sample(self) -> None:
        """Bağlantıyı denemek için uydurma uçuşlardan örnek dosya; dosya biçimini de gösterir."""
        p = fd.asksaveasfilename(parent=self, title="Örnek tarife dosyası", defaultextension=".csv",
                                 initialfile="ornek_tarife.csv", filetypes=[("CSV", "*.csv")])
        if not p:
            return
        if not self.e["home"].get().strip():
            self.e["home"].insert(0, "ESB")
        try:
            S.write_sample(p, self.e["home"].get())
        except (S.ScheduleError, OSError) as ex:
            self.lbl.configure(text=f"Dosya yazılamadı: {ex}", foreground=T.WARNING)
            return
        self.e["file"].delete(0, "end")
        self.e["file"].insert(0, p)
        self._test()

    def _test(self) -> None:
        cfg = self._values()
        self.btn_test.configure(state="disabled")
        self.lbl.configure(text="Okunuyor…", foreground=T.MUTED)

        def work():
            res = S.probe(cfg)
            try:
                self.after(0, lambda: self._show(cfg, *res))
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=work, daemon=True).start()

    def _show(self, cfg: dict, ok: bool, text: str, rep: Optional[S.Report], entries: dict) -> None:
        if not self.winfo_exists():
            return
        self.report = rep
        self.lbl.configure(text=text, foreground=T.OK if ok else T.WARNING)
        lines: list = []
        hp = S.place(cfg["home"])
        if entries and hp:
            tz = S.ZONES_TZ[cfg["tz"]][1]
            now = time.time()
            near = sorted(entries.values(), key=lambda e: abs(e.time_at(hp.iata)[0] - now))[:4]
            lines.append(("Şu ana en yakın uçuşlar (saatleri ve meydanları denetleyin)", "h"))
            for e in sorted(near, key=lambda e: e.time_at(hp.iata)[0]):
                t = datetime.fromtimestamp(e.time_at(hp.iata)[0], tz)
                lines.append(f"{t:%d.%m %H:%M}  {e.flight:<8} {e.origin}–{e.dest}  "
                             f"{S.status_text(e, now, hp.iata, S.has_reports(entries.values()))}")
        if rep:
            if rep.errors:
                lines.append((f"Atlanan satırlar ({rep.n_errors})", "h"))
                lines += [(f"satır {n}: {t}", "warn") for n, t in rep.errors[:8]]
            if rep.unknown_status:
                lines.append((f"Tanınmayan durum metinleri: {', '.join(rep.unknown_status)}", "muted"))
            used = set(rep.used.values())
            rest = [c for c in rep.columns if c not in used]
            if rest:
                lines.append((f"Kullanılmayan sütunlar: {', '.join(rest[:20])}", "muted"))
        T.write_lines(self.out, lines)
        self._sync()

    def _map(self) -> None:
        if self.report is not None:
            def done(m):
                self.mapping = m
                self._test()
            MappingDialog(self, self.report, self.mapping, done)

    def _save(self) -> None:
        cfg = self._values()
        err = S.validate(cfg)
        if err:
            self.lbl.configure(text=err, foreground=T.WARNING)
            return
        old = S.load_config()
        try:
            cfg = S.save_config(cfg)
        except (S.ConfigManaged, OSError) as ex:
            self.lbl.configure(text=str(ex), foreground=T.WARNING)
            return
        where = S.target_text(cfg)
        AuditLog().write(self.actor_id, "SCHEDULE_SOURCE", {
            "host": this_station(), "source": cfg["source"], "home": cfg["home"], "target": where,
            "key": "tanımlı" if cfg["token"] else "yok", "previous": old.get("source", "off")})
        if (cfg["source"], where) != (old.get("source"), S.target_text(old)):
            notify.post("station", f"{this_station()}:schedule:{cfg['source']}:{where}",
                        f"Tarife kaynağı değişti: {this_station()}",
                        f"İstasyon : {this_station()}\nÖnceki   : {S.SOURCES.get(old.get('source'), '?')}\n"
                        f"Yeni     : {S.SOURCES[cfg['source']]} {where}\nDeğiştiren: {self.actor_id}",
                        actor=self.actor_id)
        problem = self.apply(cfg)
        if problem:
            mb.showwarning("Tarife kaynağı", problem, parent=self)
        self.close()
