"""Köprü (localhost API) güvenlik duvarı.

Köprü zaten yalnızca 127.0.0.1'e bağlanır ve token ister; bu katman ek
olarak şunları uygular (yapılandırma Güvenlik Operasyon Merkezi'nden):
  * IP izin listesi
  * uç nokta bazında aç / kapat
  * IP başına dakikalık istek sınırı (kayan pencere)
  * acil kilit (lockdown): /api/health dışındaki tüm istekler reddedilir
Yapılandırma her istekte dosya değişim zamanına bakılarak yeniden okunur;
servisi yeniden başlatmak gerekmez.
"""
from __future__ import annotations

import ipaddress
import json
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from . import paths

HEALTH = "/api/health"
ENDPOINTS: dict[str, str] = {
    "/api/health": "Servis durumu",
    "/api/flights": "Canlı uçuş listesi",
    "/api/advisories": "TCAS / STCA tavsiyeleri",
    "/api/airports": "Meydan veritabanı",
    "/api/metar": "METAR çözümleme",
    "/api/fuel-plan": "Yakıt planı",
    "/api/diversion": "Divert değerlendirmesi",
    "/api/route": "Rota önerisi",
    "/api/ftl": "Ekip görev süresi",
}


class FirewallError(ValueError):
    pass


@dataclass
class FirewallConfig:
    enabled: bool = True
    lockdown: bool = False
    allow_ips: list = field(default_factory=lambda: ["127.0.0.1", "::1"])
    rate_per_min: int = 120
    endpoints: dict = field(default_factory=lambda: {p: True for p in ENDPOINTS})

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "FirewallConfig":
        path = path or paths.firewall_file()
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        cfg = cls()
        cfg.enabled = bool(raw.get("enabled", True))
        cfg.lockdown = bool(raw.get("lockdown", False))
        cfg.allow_ips = [str(x) for x in raw.get("allow_ips", cfg.allow_ips)]
        cfg.rate_per_min = int(raw.get("rate_per_min", cfg.rate_per_min))
        ep = raw.get("endpoints", {})
        cfg.endpoints = {p: bool(ep.get(p, True)) for p in ENDPOINTS}
        try:
            cfg.validate()
        except FirewallError:
            return cls()
        return cfg

    def validate(self) -> None:
        if not 10 <= int(self.rate_per_min) <= 6000:
            raise FirewallError("Dakikalık istek sınırı 10–6000 aralığında olmalı.")
        clean = []
        for ip in self.allow_ips:
            ip = str(ip).strip()
            if not ip:
                continue
            try:
                ipaddress.ip_network(ip, strict=False)
            except ValueError:
                raise FirewallError(f"Geçersiz IP / ağ: {ip}") from None
            if ip not in clean:
                clean.append(ip)
        if not clean:
            raise FirewallError("İzin listesi boş olamaz (en az 127.0.0.1).")
        self.allow_ips = clean
        self.endpoints[HEALTH] = True        # sağlık kontrolü her zaman açık

    def save(self, by: str, audit=None, path: Optional[Path] = None) -> dict:
        self.validate()
        path = path or paths.firewall_file()
        old = asdict(FirewallConfig.load(path))
        new = asdict(self)
        diff = {k: f"{old[k]} -> {new[k]}" for k in new if old[k] != new[k]}
        paths.write_json_atomic(path, new)
        if audit is not None and diff:
            audit.write(by, "FIREWALL_CHANGE", diff)
        return diff

    def ip_allowed(self, ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        for net in self.allow_ips:
            try:
                if addr in ipaddress.ip_network(net, strict=False):
                    return True
            except ValueError:
                continue
        return False


class Firewall:
    """İstek bazında karar verir: (izin, gerekçe, HTTP kodu)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or paths.firewall_file()
        self._mtime = None
        self.cfg = FirewallConfig()
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _reload(self) -> None:
        try:
            m = self.path.stat().st_mtime
        except OSError:
            m = None
        if m != self._mtime:
            self._mtime = m
            self.cfg = FirewallConfig.load(self.path)

    def check(self, ip: str, path: str, now: Optional[float] = None) -> tuple[bool, str, int]:
        self._reload()
        cfg = self.cfg
        if not cfg.enabled:
            return True, "", 200
        if not cfg.ip_allowed(ip):
            return False, "ip", 403
        if cfg.lockdown and path != HEALTH:
            return False, "lockdown", 503
        if path in cfg.endpoints and not cfg.endpoints[path]:
            return False, "endpoint", 403
        now = time.time() if now is None else now
        with self._lock:
            q = self._hits[ip]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= cfg.rate_per_min:
                return False, "rate", 429
            q.append(now)
        return True, "", 200


DENY_TEXT = {"ip": "IP izin listesinde değil", "lockdown": "Acil kilit etkin", "endpoint": "Uç nokta kapalı",
             "rate": "İstek sınırı aşıldı", "token": "Geçersiz / eksik token"}
