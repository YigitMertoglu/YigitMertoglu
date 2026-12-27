"""İstasyon ve merkezi sunucu bağlantısı ayarı.

Bir istasyon iki şekilde çalışır:
  * Yerel mod     — hesaplar, oturumlar ve kayıtlar yalnızca bu bilgisayarda tutulur.
  * Merkezi sunucu — tüm istasyonlar aynı hesapları, oturumları, güvenlik politikasını
                     ve kayıtları paylaşır (gokvatan_server.py).

Ayar yalnızca Sistem Yöneticisi veya bilgi güvenliği birimi tarafından, ya da
bilgisayarda yerel olarak `python main.py --istasyon` ile değiştirilebilir.
"""
from __future__ import annotations

import tempfile
import threading
import tkinter as tk
import tkinter.filedialog as fd
import tkinter.messagebox as mb
from tkinter import ttk
from typing import Callable, Optional

from cockpit_ai.audit import AuditLog
from cockpit_ai.policy import this_station
from cockpit_ai.store import RemoteStore, StoreError, get_store, load_station_config, save_station_config

from . import theme as T


def status_text(store=None) -> tuple[str, str]:
    """Başlık şeridi ve göstergeler için (metin, renk)."""
    st = (store or get_store()).status()
    if st["mode"] != "server":
        if load_station_config().get("mode") == "invalid":
            return "İstasyon ayarı okunamadı", T.WARNING
        return "Yerel mod", T.MUTED
    if st.get("denied"):
        return "Sunucu: anahtar reddedildi", T.WARNING
    if st.get("session_lost") in ("revoked", "expired", "disabled"):
        return "Sunucu: oturum sonlandırıldı", T.WARNING
    if st.get("user") and not getattr(store or get_store(), "token", "x"):
        return "Sunucu: çevrimdışı oturum", T.CAUTION
    if not st["online"]:
        pend = f" — {st['pending']} kayıt bekliyor" if st["pending"] else ""
        return f"Sunucu: çevrimdışı{pend}", T.CAUTION
    if st["pending"]:
        return f"Sunucu: eşitleniyor ({st['pending']})", T.CAUTION
    return "Sunucu: bağlı", T.OK


def check_connection(url: str, key: str, ca: str = "") -> tuple[bool, str]:
    """Sunucuya ulaşılabiliyor mu ve anahtar kabul ediliyor mu?"""
    with tempfile.TemporaryDirectory() as tmp:
        rs = RemoteStore(url, key, ca, cache_dir=tmp, timeout=4)
        if not rs.ping():
            return False, rs.last_error or "Sunucuya ulaşılamıyor."
        try:
            info = rs.call("GET", "/v2/status")
        except StoreError as ex:
            return False, f"Sunucuya ulaşıldı, fakat {ex}".replace("fakat İstasyon", "fakat istasyon")
    name = info.get("station", "")
    extra = "" if info.get("has_accounts") else " Sunucuda henüz hesap yok; ilk girişte sistem yöneticisi tanımlanır."
    from cockpit_ai.client_guard import parse_version
    from gokvatan import __version__
    need = str((info.get("client") or {}).get("min_version") or "")
    if need and parse_version(__version__) < parse_version(need):
        return False, (f"Sunucuya ulaşıldı ve istasyon anahtarı kabul edildi, fakat bu bilgisayardaki program "
                       f"sürümü ({__version__}) eski: sunucu en az {need} istiyor. Program güncellenmeden oturum "
                       "açılamaz.")
    return True, f"Bağlantı kuruldu; istasyon anahtarı kabul edildi (sunucudaki istasyon adı: {name}).{extra}"


class StationDialog(T.Dialog):
    def __init__(self, parent: tk.Misc, actor_id: str = "yerel", on_saved: Optional[Callable] = None):
        super().__init__(parent, "İstasyon ve sunucu bağlantısı",
                         "Bu istasyonun verilerini nerede tuttuğunu belirler. Değişiklik, uygulama yeniden "
                         "başlatıldığında geçerli olur.", size="720x500", modal=True)
        self.actor_id, self.on_saved = actor_id, on_saved
        cfg = load_station_config()
        b = self.body
        b.columnconfigure(1, weight=1)

        T.section(b, "Çalışma şekli").grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.mode = tk.StringVar(value="server" if cfg.get("mode") == "server" else "local")
        ttk.Radiobutton(b, text="Yerel mod — veriler yalnızca bu bilgisayarda", variable=self.mode, value="local",
                        command=self._sync).grid(row=1, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Radiobutton(b, text="Merkezi sunucu — tüm istasyonlar ortak hesap, oturum ve kayıt kullanır",
                        variable=self.mode, value="server", command=self._sync).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=2)

        T.section(b, "Sunucu").grid(row=3, column=0, columnspan=3, sticky="ew", pady=(14, 6))
        self.e_url = ttk.Entry(b)
        self.e_url.insert(0, cfg.get("url", "") or "https://")
        self.e_key = ttk.Entry(b, show="•")
        self.e_key.insert(0, cfg.get("key", ""))
        self.e_ca = ttk.Entry(b)
        self.e_ca.insert(0, cfg.get("ca", ""))
        T.form_grid(b, [("Sunucu adresi", self.e_url), ("İstasyon anahtarı", self.e_key),
                        ("Kök sertifika (CA)", self.e_ca)], start_row=4, label_width=18)
        self.btn_ca = ttk.Button(b, text="Seç…", command=self._pick_ca)
        self.btn_ca.grid(row=6, column=2, padx=(6, 0))
        self.managed = bool(cfg.get("managed"))
        where = (f"Bu istasyon: {this_station()}" if not self.managed else
                 f"Bu istasyon: {this_station()}   ·   ayar bilgi işlem birimi tarafından belirlenmiş "
                 f"({cfg.get('managed_file', '')}); buradan değiştirilemez")
        ttk.Label(b, text=where, style="Muted.TLabel" if not self.managed else "Caution.TLabel",
                  wraplength=520, justify="left").grid(row=7, column=1, columnspan=2, sticky="w", pady=(2, 0))

        T.section(b, "Bağlantı denetimi").grid(row=8, column=0, columnspan=3, sticky="ew", pady=(14, 6))
        bar = ttk.Frame(b)
        bar.grid(row=9, column=0, columnspan=3, sticky="ew")
        self.btn_test = ttk.Button(bar, text="Bağlantıyı sına", command=self._test)
        self.btn_test.pack(side="left")
        self.lbl = ttk.Label(bar, text="", style="Muted.TLabel", wraplength=470, justify="left")
        self.lbl.pack(side="left", padx=(10, 0))
        ttk.Label(b, text="Anahtar sunucuda 'gokvatan_server.py --add-station <istasyon adı>' komutuyla üretilir. "
                          "Bu istasyondaki mevcut yerel kayıtlar sunucuya otomatik taşınmaz; ilk kurulumda sunucu "
                          "bilgisayarında '--import-local' ile aktarılır.",
                  style="Muted.TLabel", wraplength=600, justify="left").grid(
            row=10, column=0, columnspan=3, sticky="w", pady=(14, 0))

        self.add_button("Kapat" if self.managed else "İptal", self.close)
        if not self.managed:
            self.add_button("Kaydet", self._save, "primary")
        self._sync()
        self.show()

    def _values(self) -> tuple[str, str, str]:
        return self.e_url.get().strip().rstrip("/"), self.e_key.get().strip(), self.e_ca.get().strip()

    def _sync(self) -> None:
        st = "normal" if self.mode.get() == "server" else "disabled"
        for w in (self.e_url, self.e_key, self.e_ca, self.btn_ca, self.btn_test):
            w.configure(state=st)
        if self.managed:                 # yönetilen ayar: yalnızca bağlantı sınanabilir
            for w in (self.e_url, self.e_key, self.e_ca, self.btn_ca):
                w.configure(state="disabled")
            for child in self.body.grid_slaves(row=1) + self.body.grid_slaves(row=2):
                child.configure(state="disabled")

    def _pick_ca(self) -> None:
        p = fd.askopenfilename(parent=self, title="Kök sertifika", filetypes=[("PEM sertifika", "*.pem *.crt"),
                                                                              ("Tüm dosyalar", "*.*")])
        if p:
            self.e_ca.delete(0, "end")
            self.e_ca.insert(0, p)

    def _validate(self) -> Optional[str]:
        url, key, _ca = self._values()
        if not url.startswith(("http://", "https://")) or len(url) < 10:
            return "Sunucu adresi http:// veya https:// ile başlamalıdır (ör. https://ops-sunucu:8790)."
        if len(key) < 20:
            return "İstasyon anahtarı eksik görünüyor."
        return None

    def _show(self, ok: bool, text: str) -> None:
        if self.winfo_exists():
            self.lbl.configure(text=text, foreground=T.OK if ok else T.WARNING)
            self.btn_test.configure(state="normal")

    def _test(self) -> None:
        err = self._validate()
        if err:
            return self._show(False, err)
        self.btn_test.configure(state="disabled")
        self.lbl.configure(text="Sınanıyor…", foreground=T.MUTED)
        url, key, ca = self._values()

        def work():
            res = check_connection(url, key, ca)
            self.after(0, lambda: self._show(*res))

        threading.Thread(target=work, daemon=True).start()

    def _save(self) -> None:
        if self.mode.get() == "local":
            cfg = {"mode": "local"}
        else:
            err = self._validate()
            if err:
                return self._show(False, err)
            url, key, ca = self._values()
            if url.startswith("http://") and not mb.askyesno(
                    "Şifrelenmemiş bağlantı",
                    "Sunucu adresi TLS (https) kullanmıyor; kayıtlar ağda şifrelenmeden taşınır. "
                    "Yalnızca kapalı test ağında kullanın. Devam edilsin mi?", parent=self):
                return
            cfg = {"mode": "server", "url": url, "key": key, "ca": ca}
        old = load_station_config()
        AuditLog().write(self.actor_id, "STATION_CONFIG", {
            "host": this_station(), "mode": cfg["mode"], "url": cfg.get("url", ""),
            "previous": old.get("mode", "local"), "previous_url": old.get("url", "")})
        save_station_config(cfg)
        from cockpit_ai import notify
        notify.post("station", f"{this_station()}:{cfg['mode']}:{cfg.get('url', '')}",
                    f"İstasyon veri deposu değişti: {this_station()}",
                    f"İstasyon : {this_station()}\nÖnceki   : {old.get('mode', 'local')} {old.get('url', '')}\n"
                    f"Yeni     : {cfg['mode']} {cfg.get('url', '')}\nDeğiştiren: {self.actor_id}", actor=self.actor_id)
        self.close()
        if self.on_saved:
            self.on_saved()


def standalone() -> None:
    """`python main.py --istasyon`: oturum açmadan (bilgisayarda yerel yetkiyle) ayar ekranı."""
    root = tk.Tk()
    T.setup(root)
    root.withdraw()
    saved = []
    dlg = StationDialog(root, "yerel-yonetici", on_saved=lambda: saved.append(True))
    root.wait_window(dlg)
    if saved:
        mb.showinfo("İstasyon ayarı", "Ayar kaydedildi. GÖKVATAN'ı yeniden başlatın.", parent=root)
    root.destroy()
