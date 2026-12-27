"""Giriş hız sınırı: istasyon ve ağ adresi başına hatalı deneme sayacı.

Hesap başına kilitleme (politika: max_failed) tek bir sicile yönelik denemeyi durdurur. Buradaki sınır,
bir istasyondan veya ağ adresinden çok sayıda farklı sicile PIN denenmesini (sicil taraması) ve geçersiz
istasyon anahtarı denemelerini durdurur. Yalnızca hatalı denemeler sayılır; sınır aşılınca o kaynak
belirlenen süre boyunca 429 yanıtı alır ve sunucu bunu denetim kaydına bir kez yazar.

Sayaçlar sunucu sürecinin belleğindedir (yeniden başlatmada sıfırlanır). Birden fazla sunucu süreci
çalıştırılıyorsa her biri ayrı sayar; sınır süreç sayısıyla çarpılmış olur.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Rule:
    limit: int          # pencere içinde bu kadar hatalı deneme …
    window: int         # … saniye içinde olursa
    block: int          # kaynak bu kadar saniye engellenir

    @classmethod
    def parse(cls, text: str, default: "Rule") -> "Rule":
        """'10/300/300' → limit/pencere/engel (sn). Hatalı değerde varsayılan kullanılır."""
        try:
            a, b, c = (int(x) for x in text.split("/"))
            if a > 0 and b > 0 and c > 0:
                return cls(a, b, c)
        except (ValueError, AttributeError):
            pass
        return default


DEFAULT_STATION = Rule(10, 300, 300)     # bir istasyondan 5 dk'da 10 hatalı PIN → 5 dk engel
DEFAULT_ADDRESS = Rule(20, 300, 600)     # bir ağ adresinden 5 dk'da 20 hatalı PIN → 10 dk engel
DEFAULT_KEY = Rule(20, 300, 900)         # bir ağ adresinden 5 dk'da 20 geçersiz istasyon anahtarı → 15 dk engel


@dataclass(frozen=True)
class Limits:
    station: Rule = DEFAULT_STATION
    address: Rule = DEFAULT_ADDRESS
    key: Rule = DEFAULT_KEY

    @classmethod
    def from_env(cls) -> "Limits":
        e = os.environ.get
        return cls(Rule.parse(e("GOKVATAN_LIMIT_STATION", ""), DEFAULT_STATION),
                   Rule.parse(e("GOKVATAN_LIMIT_ADDRESS", ""), DEFAULT_ADDRESS),
                   Rule.parse(e("GOKVATAN_LIMIT_KEY", ""), DEFAULT_KEY))


class FailureLimiter:
    """Kayan pencerede hatalı deneme sayar; sınır aşılınca anahtarı bir süre engeller."""

    MAX_KEYS = 50_000                     # bellek sınırı (sahte adres seli için)

    def __init__(self, rule: Rule, clock=time.monotonic):
        self.rule = rule
        self.clock = clock
        self._fails: dict[str, deque] = {}
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str) -> int:
        """Engelliyse kalan saniye (en az 1), değilse 0."""
        if not key:
            return 0
        with self._lock:
            left = self._until.get(key, 0.0) - self.clock()
            if left <= 0:
                self._until.pop(key, None)
                return 0
            return int(left) + 1

    def fail(self, key: str) -> bool:
        """Hatalı denemeyi sayar. Bu deneme engeli başlattıysa True."""
        if not key:
            return False
        now = self.clock()
        with self._lock:
            if len(self._fails) >= self.MAX_KEYS:
                self._gc(now)
            q = self._fails.setdefault(key, deque())
            q.append(now)
            while q and q[0] <= now - self.rule.window:
                q.popleft()
            if len(q) >= self.rule.limit and self._until.get(key, 0.0) <= now:
                self._until[key] = now + self.rule.block
                q.clear()
                return True
            return False

    def blocked(self) -> list[tuple[str, int]]:
        """Şu an engelli anahtarlar ve kalan saniye (durum ekranı için)."""
        now = self.clock()
        with self._lock:
            return sorted(((k, int(u - now) + 1) for k, u in self._until.items() if u > now), key=lambda x: -x[1])

    def _gc(self, now: float) -> None:
        for k in [k for k, q in self._fails.items() if not q or q[-1] <= now - self.rule.window]:
            del self._fails[k]
        for k in [k for k, u in self._until.items() if u <= now]:
            del self._until[k]
        if len(self._fails) >= self.MAX_KEYS:            # hâlâ doluysa en eskileri bırak
            for k in list(self._fails)[: len(self._fails) // 2]:
                del self._fails[k]


class LoginGuard:
    """Sunucudaki üç sınır: istasyon başına PIN, adres başına PIN, adres başına istasyon anahtarı."""

    def __init__(self, limits: Optional[Limits] = None, clock=time.monotonic):
        self.limits = limits or Limits.from_env()
        self.station = FailureLimiter(self.limits.station, clock)
        self.address = FailureLimiter(self.limits.address, clock)
        self.key = FailureLimiter(self.limits.key, clock)

    def pin_blocked(self, station: str, address: str) -> tuple[int, str]:
        """(kalan sn, kapsam). Engel yoksa (0, "")."""
        s = self.station.retry_after(station)
        if s:
            return s, "station"
        a = self.address.retry_after(address)
        return (a, "address") if a else (0, "")

    def pin_failed(self, station: str, address: str) -> list[str]:
        """Hatalı PIN denemesini sayar; yeni başlayan engellerin kapsamlarını döndürür."""
        out = []
        if self.station.fail(station):
            out.append("station")
        if self.address.fail(address):
            out.append("address")
        return out


    def blocked(self) -> list[dict]:
        return [{"scope": scope, "source": k, "seconds": s}
                for scope, lim in (("station", self.station), ("address", self.address), ("key", self.key))
                for k, s in lim.blocked()]


def wait_text(seconds: int) -> str:
    return f"{max(1, (seconds + 59) // 60)} dakika"
