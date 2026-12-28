"""Trafik kaynağı ayarı: simülasyon, ADS-B alıcısı (SBS / aircraft.json) veya kayıttan oynatma.

Değişiklik hemen uygulanır (yeniden başlatma gerekmez) ve bu bilgisayardaki ayar dosyasına yazılır. Bilgi işlem
birimi bilgisayar geneli bir ayar dosyası koyduysa (bkz. cockpit_ai.paths.machine_traffic_file) ekran salt okunurdur.
"""
from __future__ import annotations

import threading
import tkinter as tk
import tkinter.filedialog as fd
import tkinter.messagebox as mb
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai import notify, paths
from cockpit_ai.audit import AuditLog
from cockpit_ai.policy import this_station

from .. import traffic
from . import theme as T


def probe(cfg: dict, timeout: float = 4.0) -> tuple[bool, str]:
    """Kaynağı kısa süre dinler: bağlanabiliyor mu, veri geliyor mu? (Kaydetmeden önce sınama.)"""
    err = traffic.validate(cfg)
    if err:
        return False, err
    src = traffic.make_source(dict(cfg, record=False))
    if src is None:
        return True, "Simülasyon seçili; dış bağlantı yok."
    src.start()
    try:
        end = timeout
        step = 0.1
        while end > 0 and not src.tracker.messages and not src.finished:
            threading.Event().wait(step)
            end -= step
        n_msg, tracks = src.tracker.messages, len(src.tracker.tracks)
        if n_msg:
            return True, f"Veri geliyor: {timeout - end:.1f} sn içinde {n_msg} mesaj, {tracks} hava aracı."
        if src.error:
            return False, f"Veri alınamadı: {src.error}"
        if src.connected:
            return False, (f"Bağlantı kuruldu fakat {timeout:.0f} sn içinde geçerli mesaj gelmedi. Alıcının anteni "
                           "ve çıkış biçimi (SBS-1 / BaseStation, port 30003) denetlenmeli.")
        return False, "Bağlantı kurulamadı."
    finally:
        src.stop()


class TrafficSourceDialog(T.Dialog):
    def __init__(self, parent: tk.Misc, actor_id: str, apply: Callable[[dict], Optional[str]]):
        super().__init__(parent, "Trafik kaynağı",
                         "Haritadaki trafiğin nereden geldiğini belirler. Değişiklik kaydedildiğinde hemen "
                         "uygulanır.", size="760x560", modal=True)
        self.actor_id, self.apply = actor_id, apply
        cfg = traffic.load_config()
        self.managed = bool(cfg.get("managed"))
        b = self.body
        b.columnconfigure(1, weight=1)

        T.section(b, "Kaynak").grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.src = tk.StringVar(value=cfg["source"])
        for i, (key, label) in enumerate(traffic.SOURCES.items()):
            ttk.Radiobutton(b, text=label, value=key, variable=self.src, command=self._sync).grid(
                row=1 + i, column=0, columnspan=3, sticky="w", pady=1)

        T.section(b, "Bağlantı").grid(row=5, column=0, columnspan=3, sticky="ew", pady=(14, 6))
        self.e_host, self.e_port = ttk.Entry(b), ttk.Entry(b, width=8)
        self.e_host.insert(0, cfg["host"])
        self.e_port.insert(0, str(cfg["port"]))
        self.e_url, self.e_file = ttk.Entry(b), ttk.Entry(b)
        self.e_url.insert(0, cfg["url"])
        self.e_file.insert(0, cfg["file"])
        T.form_grid(b, [("Alıcı adresi (SBS)", self.e_host), ("Port", self.e_port),
                        ("aircraft.json adresi", self.e_url), ("Kayıt dosyası", self.e_file)],
                    start_row=6, label_width=20)
        self.e_port.grid_configure(sticky="w")
        self.btn_file = ttk.Button(b, text="Seç…", command=self._pick)
        self.btn_file.grid(row=9, column=2, padx=(6, 0))

        opt = ttk.Frame(b)
        opt.grid(row=10, column=1, columnspan=2, sticky="w", pady=(6, 0))
        self.record = tk.BooleanVar(value=cfg["record"])
        self.c_record = ttk.Checkbutton(opt, text="Gelen veriyi kaydet", variable=self.record)
        self.c_record.pack(side="left")
        ttk.Label(opt, text="   Oynatma hızı ×", style="Muted.TLabel").pack(side="left")
        self.speed = tk.StringVar(value=f"{cfg['speed']:g}")
        self.c_speed = ttk.Combobox(opt, textvariable=self.speed, width=5, state="readonly",
                                    values=["0.5", "1", "2", "5", "10", "20", "60"])
        self.c_speed.pack(side="left")
        self.loop = tk.BooleanVar(value=cfg["loop"])
        self.c_loop = ttk.Checkbutton(opt, text="Sonunda başa dön", variable=self.loop)
        self.c_loop.pack(side="left", padx=(12, 0))

        T.section(b, "Sınama").grid(row=11, column=0, columnspan=3, sticky="ew", pady=(14, 6))
        bar = ttk.Frame(b)
        bar.grid(row=12, column=0, columnspan=3, sticky="ew")
        self.btn_test = ttk.Button(bar, text="Kaynağı sına", command=self._test)
        self.btn_test.pack(side="left")
        self.lbl = ttk.Label(bar, text="", style="Muted.TLabel", wraplength=520, justify="left")
        self.lbl.pack(side="left", padx=(10, 0))

        where = (f"Kayıtlar: {paths.surveillance_dir()}" if not self.managed else
                 f"Ayar bilgi işlem birimi tarafından belirlenmiş ({cfg.get('managed_file', '')}); buradan "
                 "değiştirilemez.")
        ttk.Label(b, text=where, style="Muted.TLabel" if not self.managed else "Caution.TLabel", wraplength=680,
                  justify="left").grid(row=13, column=0, columnspan=3, sticky="w", pady=(14, 0))
        ttk.Label(b, text="ADS-B ve Mod-S verisi kimlik doğrulamasızdır: konum ve kimlik hava aracının kendi "
                          "bildirimidir, yanıltılabilir. Bu ekran gözetim bilgisini gösterir; ayırma hizmetinde "
                          "kurumun onaylı gözetim sisteminin yerine geçmez.",
                  style="Muted.TLabel", wraplength=680, justify="left").grid(
            row=14, column=0, columnspan=3, sticky="w", pady=(6, 0))

        self.add_button("Kapat" if self.managed else "İptal", self.close)
        if not self.managed:
            self.add_button("Kaydet ve uygula", self._save, "primary")
        self._sync()
        self.show()

    def _values(self) -> dict:
        return traffic._clean({"source": self.src.get(), "host": self.e_host.get(), "port": self.e_port.get(),
                               "url": self.e_url.get(), "file": self.e_file.get(), "speed": self.speed.get(),
                               "loop": self.loop.get(), "record": self.record.get()})

    def _sync(self) -> None:
        s = self.src.get()
        on = {self.e_host: s == "sbs", self.e_port: s == "sbs", self.e_url: s == "json",
              self.e_file: s == "replay", self.btn_file: s == "replay", self.c_record: s in ("sbs", "json"),
              self.c_loop: s == "replay", self.btn_test: s != "sim"}
        for w, enabled in on.items():
            w.configure(state="normal" if enabled and not (self.managed and w is not self.btn_test) else "disabled")
        self.c_speed.configure(state="readonly" if s == "replay" and not self.managed else "disabled")
        if self.managed:
            for i in range(len(traffic.SOURCES)):
                for child in self.body.grid_slaves(row=1 + i):
                    child.configure(state="disabled")

    def _pick(self) -> None:
        p = fd.askopenfilename(parent=self, title="Gözetim kaydı", initialdir=str(paths.surveillance_dir()),
                               filetypes=[("Gözetim kaydı", "*.log *.txt *.sbs"), ("Tüm dosyalar", "*.*")])
        if p:
            self.e_file.delete(0, "end")
            self.e_file.insert(0, p)

    def _show(self, ok: bool, text: str) -> None:
        if self.winfo_exists():
            self.lbl.configure(text=text, foreground=T.OK if ok else T.WARNING)
            self.btn_test.configure(state="normal")

    def _test(self) -> None:
        cfg = self._values()
        self.btn_test.configure(state="disabled")
        self.lbl.configure(text="Dinleniyor…", foreground=T.MUTED)

        def work():
            res = probe(cfg)
            try:
                self.after(0, lambda: self._show(*res))
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=work, daemon=True).start()

    def _save(self) -> None:
        cfg = self._values()
        err = traffic.validate(cfg)
        if err:
            return self._show(False, err)
        old = traffic.load_config()
        try:
            cfg = traffic.save_config(cfg)
        except traffic.ConfigManaged as ex:
            return self._show(False, str(ex))
        where = {"sbs": f"{cfg['host']}:{cfg['port']}", "json": cfg["url"], "replay": cfg["file"]}.get(cfg["source"], "")
        AuditLog().write(self.actor_id, "TRAFFIC_SOURCE", {
            "host": this_station(), "source": cfg["source"], "target": where, "record": cfg["record"],
            "previous": old.get("source", "sim")})
        if cfg["source"] != old.get("source"):
            notify.post("station", f"{this_station()}:traffic:{cfg['source']}:{where}",
                        f"Trafik kaynağı değişti: {this_station()}",
                        f"İstasyon : {this_station()}\nÖnceki   : {traffic.SOURCES.get(old.get('source'), '?')}\n"
                        f"Yeni     : {traffic.SOURCES[cfg['source']]} {where}\nDeğiştiren: {self.actor_id}",
                        actor=self.actor_id)
        problem = self.apply(cfg)
        if problem:
            mb.showwarning("Trafik kaynağı", problem, parent=self)
        self.close()
