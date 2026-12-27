"""İstemci koruması (kullanıcı kipi): program özeti ve kurcalama işaretleri.

Merkezi sunucu modunda istemci, oturum açarken sürümünü, program özetini (kurulu program dosyalarının
SHA-256 özetlerinden türetilen tek bir özet) ve aşağıdaki işaretleri sunucuya bildirir. Sunucu en düşük
istemci sürümünü uygular, özeti bilinen sürümlerle karşılaştırır ve sapmaları denetim kaydına yazar.

Sınırlar — açıkça:
  * Bu denetimler istemcinin KENDİ bildirimine dayanır. Bilinçli olarak değiştirilmiş bir istemci yanlış
    özet bildirebilir. Amaç kaza eseri değişen, eski kalan veya özensizce kurcalanan kurulumları yakalamak ve
    iz bırakmaktır; kararlı bir saldırgana karşı koruma bu modülün işi değildir.
  * Asıl güvenlik sınırı sunucudur: yetki, kayıt sahipliği ve kayıt zinciri sunucuda uygulanır; istemci
    değiştirilse bile yetkisi olmayan işlemi yapamaz.
  * İstemci bilgisayarının korunması işletim sistemi araçlarıyla yapılır: uygulama denetimi (Windows
    AppLocker / WDAC, Linux SELinux / AppArmor / fapolicyd), yalnızca okunur kurulum klasörü, yönetici
    olmayan kullanıcı hesapları. Çekirdek sürücüsü yazılmaz (bkz. docs/ISTEMCI_KORUMASI.md).
"""
from __future__ import annotations

import hashlib
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import integrity, paths

CLIENT_EXCLUDE = ("cockpit_ai/server/",)          # istemcinin çalıştırmadığı sunucu kodu özete girmez
INJECT_ENV = ("PYTHONPATH", "PYTHONSTARTUP", "PYTHONINSPECT", "PYTHONHOME", "PYTHONBREAKPOINT")
OWN_PACKAGES = ("gokvatan", "cockpit_ai", "avionics")

SIGN_TEXT = {
    "debugger": "Programa hata ayıklayıcı / izleyici bağlı",
    "env": "Python kod yükleme ortam değişkeni tanımlı",
    "foreign_module": "Program modülü kurulum klasörü dışından yüklenmiş",
    "baseline": "Program dosyaları onaylı taban çizgisinden farklı",
}
HARDENING_TEXT = {
    "install_writable": "Kurulum klasörü bu kullanıcı tarafından yazılabilir",
    "elevated": "Program yönetici (yükseltilmiş) haklarla çalışıyor",
    "source": "Program kaynak koddan çalışıyor (paketlenmiş kurulum değil)",
}


def digest_of(files: dict[str, str]) -> str:
    """Dosya özetlerinden tek bir program özeti. Dosya yoksa boş metin (bilinmiyor)."""
    items = sorted((k, v) for k, v in files.items() if not k.startswith(CLIENT_EXCLUDE))
    if not items:
        return ""
    h = hashlib.sha256()
    for k, v in items:
        h.update(f"{k}\0{v}\n".encode("utf-8"))
    return h.hexdigest()


@lru_cache(maxsize=4)
def build_digest(root: Optional[str] = None) -> str:
    """Kurulu programın özeti (süreç başına bir kez hesaplanır)."""
    return digest_of(integrity.scan(Path(root) if root else None))


def _elevated() -> bool:
    try:
        if os.name == "nt":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())       # type: ignore[attr-defined]
        return os.geteuid() == 0
    except Exception:
        return False


def tamper_signs(root: Optional[Path] = None) -> list[str]:
    """Kurcalama işaretleri (kod biçiminde, ör. 'env:PYTHONPATH')."""
    root = (root or paths.app_dir()).resolve()
    out: list[str] = []
    if sys.gettrace() is not None or _monitoring_active():
        out.append("debugger")
    if not sys.flags.ignore_environment:          # `python -E` ile başlatıldıysa bu değişkenler etkisizdir
        out += [f"env:{name}" for name in INJECT_ENV if os.environ.get(name)]
    for name in OWN_PACKAGES:
        mod = sys.modules.get(name)
        f = getattr(mod, "__file__", None)
        if f:
            try:
                Path(f).resolve().relative_to(root)
            except ValueError:
                out.append(f"foreign_module:{name}")
    base = integrity.load_baseline()
    if base.get("files") and build_digest(str(root)) != digest_of(base["files"]):
        out.append("baseline")
    return out


def _monitoring_active() -> bool:
    """Python 3.12+ sys.monitoring üzerinden bağlanan hata ayıklayıcı (ör. debugpy)."""
    mon = getattr(sys, "monitoring", None)
    try:
        return mon is not None and mon.get_tool(mon.DEBUGGER_ID) is not None
    except Exception:
        return False


def hardening(root: Optional[Path] = None) -> list[str]:
    """Kurulum sıkılaştırma eksikleri (kurcalama değil; işletim sistemi yapılandırması önerisi)."""
    root = root or paths.app_dir()
    out = []
    if os.access(root, os.W_OK):
        out.append("install_writable")
    if _elevated():
        out.append("elevated")
    if not getattr(sys, "frozen", False):
        out.append("source")
    return out


def describe(code: str) -> str:
    kind, _, arg = code.partition(":")
    text = SIGN_TEXT.get(kind) or HARDENING_TEXT.get(kind) or code
    return f"{text} ({arg})" if arg else text


def client_info() -> dict:
    """Oturum açarken sunucuya gönderilen bilgi."""
    from gokvatan import __version__
    import platform
    return {"version": __version__, "digest": build_digest(), "signs": tamper_signs(),
            "hardening": hardening(), "platform": f"{platform.system()} {platform.release()}"[:60],
            "python": platform.python_version()}


def parse_version(v: str) -> tuple:
    out = []
    for part in str(v or "").strip().split("."):
        num = ""
        for ch in part:                      # baştaki rakamlar: "0rc2" -> 0
            if not ch.isdigit():
                break
            num += ch
        out.append(int(num) if num else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])
