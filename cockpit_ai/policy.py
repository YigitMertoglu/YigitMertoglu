"""Erişim güvenliği politikası.

Siber güvenlik sorumlusu (security.manage) tarafından Güvenlik Operasyon
Merkezi'nden yönetilir; her değişiklik eski/yeni değerleriyle denetim
kaydına yazılır. Hesap deposu her girişte politikayı yeniden okur, böylece
değişiklik tüm istasyonlarda bir sonraki girişte geçerli olur.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import socket
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Optional

from . import paths

DEFAULT_MAX_FAILED = 5
DEFAULT_LOCK_SECONDS = 300


class PolicyError(ValueError):
    pass


# alan → (alt sınır, üst sınır, açıklama)
LIMITS: dict[str, tuple[int, int, str]] = {
    "max_failed": (3, 10, "Hesap kilitlenmeden önce izin verilen hatalı PIN denemesi"),
    "lock_seconds": (60, 3600, "Kilitleme süresi (saniye)"),
    "pin_max_age_days": (0, 365, "PIN geçerlilik süresi (gün, 0 = sınırsız)"),
    "idle_lock_minutes": (0, 120, "İşlem yapılmadığında ekran kilidi (dakika, 0 = kapalı)"),
    "session_max_hours": (1, 24, "Azami oturum süresi (saat)"),
    "off_hours_start": (0, 23, "Mesai dışı başlangıç saati"),
    "off_hours_end": (0, 23, "Mesai dışı bitiş saati"),
    "offline_login_hours": (0, 72, "Sunucuya ulaşılamazken çevrimdışı giriş (son çevrimiçi girişten saat, 0 = kapalı)"),
}


_ctx_station: contextvars.ContextVar = contextvars.ContextVar("gv_station", default="")
_process_station = ""


def set_process_station(name: str) -> None:
    """Merkezi sunucu süreci: istek bağlamı dışındaki kayıtlarda istasyon adı (ör. SUNUCU)."""
    global _process_station
    _process_station = name


@contextlib.contextmanager
def station_context(name: str):
    """Sunucu tarafı: istek, sunucuda tanımlı istasyon adıyla işlenir (istemcinin bildirdiği bilgisayar adı değil)."""
    token = _ctx_station.set(name)
    try:
        yield
    finally:
        _ctx_station.reset(token)


def this_station() -> str:
    ctx = _ctx_station.get() or _process_station
    if ctx:
        return ctx
    try:
        return socket.gethostname() or "?"
    except OSError:
        return "?"


@dataclass
class SecurityPolicy:
    max_failed: int = DEFAULT_MAX_FAILED
    lock_seconds: int = DEFAULT_LOCK_SECONDS
    pin_max_age_days: int = 180
    idle_lock_minutes: int = 10
    session_max_hours: int = 12
    off_hours_start: int = 22
    off_hours_end: int = 6
    offline_login_hours: int = 12
    workstation_allowlist: list = field(default_factory=list)

    # ------------------------------------------------------------ dosya
    @classmethod
    def load(cls, path: Optional[Path] = None, store=None) -> "SecurityPolicy":
        """path verilmezse istasyon deposundan (yerel / merkezi sunucu) okunur; store verilirse ondan."""
        if path:
            try:
                raw = json.loads(Path(path).read_text("utf-8"))
            except (OSError, json.JSONDecodeError):
                raw = None
        else:
            from .store import get_store
            try:
                raw = (store or get_store()).get("policy")[0]
            except Exception:
                raw = None
        if not isinstance(raw, dict):
            return cls()
        known = {f.name for f in fields(cls)}
        pol = cls(**{k: v for k, v in raw.items() if k in known})
        try:
            pol.validate()
        except PolicyError:
            return cls()          # bozuk/elle değiştirilmiş kayıt: güvenli varsayılanlar
        return pol

    def validate(self) -> None:
        for name, (lo, hi, label) in LIMITS.items():
            v = getattr(self, name)
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise PolicyError(f"{label}: {lo}–{hi} aralığında tam sayı olmalı.")
        clean = []
        for h in self.workstation_allowlist:
            h = str(h).strip()
            if not h:
                continue
            if len(h) > 63 or not all(c.isalnum() or c in "-_." for c in h):
                raise PolicyError(f"Geçersiz istasyon adı: {h}")
            if h.lower() not in (c.lower() for c in clean):
                clean.append(h)
        self.workstation_allowlist = clean

    def save(self, by: str, audit=None, path: Optional[Path] = None) -> dict:
        """Kaydeder ve değişen alanları {alan: [eski, yeni]} olarak döndürür."""
        self.validate()
        old = SecurityPolicy.load(path)
        diff = {k: [getattr(old, k), v] for k, v in asdict(self).items() if getattr(old, k) != v}
        if path:
            paths.write_json_atomic(Path(path), asdict(self))
        else:
            from .store import Offline, StoreError, get_store
            try:
                get_store().update("policy", lambda _old: asdict(self))
            except Offline:
                raise PolicyError("Merkezi sunucuya ulaşılamıyor; politika bağlantı gelince değiştirilebilir.") from None
            except StoreError as ex:
                raise PolicyError(str(ex)) from None
            if getattr(get_store(), "api", 0) >= 2:
                audit = None          # sunucu modunda değişikliği sunucu kaydeder (POLICY_CHANGE)
        if audit is not None and diff:
            audit.write(by, "POLICY_CHANGE", {k: f"{a} -> {b}" for k, (a, b) in diff.items()})
        return diff

    # ------------------------------------------------------------ kurallar
    def station_allowed(self, host: str) -> bool:
        if not self.workstation_allowlist:
            return True
        return host.lower() in (h.lower() for h in self.workstation_allowlist)

    def is_off_hours(self, hour: int) -> bool:
        a, b = self.off_hours_start, self.off_hours_end
        if a == b:
            return False
        return (a <= hour or hour < b) if a > b else (a <= hour < b)
