"""Sunucu tarafı istemci denetimi: en düşük sürüm, program özeti, kurcalama işaretleri.

Ortam değişkenleri:
  GOKVATAN_MIN_CLIENT     en düşük istemci sürümü (ör. 5.1.0). Daha eski istemci oturum açamaz (HTTP 426).
  GOKVATAN_CLIENT_CHECK   off | report (varsayılan) | enforce
                          report : tanınmayan veya değiştirilmiş istemci kayda geçer, oturum açılır
                          enforce: yalnızca onaylı program özetine sahip istemci oturum açabilir (HTTP 403)
  GOKVATAN_CLIENT_DIGESTS ek onaylı program özetleri (virgülle). Sunucunun kendi kurulumunun özeti her zaman
                          onaylıdır; farklı bir sürümün özeti istemcide `python main.py --client-digest` ile alınır.

Özet istemcinin kendi bildirimidir; ayrıntı ve sınırlar için cockpit_ai/client_guard.py.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

from ..client_guard import build_digest, describe, parse_version

MODES = ("off", "report", "enforce")


@dataclass
class ClientVerdict:
    status: str                      # approved | unknown | tampered | outdated | off
    version: str = ""
    digest: str = ""
    signs: list = field(default_factory=list)
    hardening: list = field(default_factory=list)
    reason: str = ""

    @property
    def record(self) -> bool:
        """Denetim kaydına yazılmalı mı (onaylı ve işaretsiz girişler kaydı şişirmesin)."""
        return self.status in ("unknown", "tampered", "outdated") or bool(self.signs)


@dataclass
class ClientPolicy:
    min_version: str = ""
    mode: str = "report"
    approved: dict = field(default_factory=dict)          # özet -> sürüm (bilinen sürümlerin özetleri)

    @classmethod
    def from_env(cls, own_digest: Optional[str] = None) -> "ClientPolicy":
        from gokvatan import __version__
        mode = os.environ.get("GOKVATAN_CLIENT_CHECK", "report").strip().lower() or "report"
        if mode not in MODES:
            raise ValueError(f"GOKVATAN_CLIENT_CHECK: {mode} geçersiz ({' | '.join(MODES)})")
        approved = {}
        own = build_digest() if own_digest is None else own_digest
        if own:
            approved[own] = __version__
        for d in os.environ.get("GOKVATAN_CLIENT_DIGESTS", "").replace(";", ",").split(","):
            d = d.strip().lower()
            if len(d) == 64:
                approved.setdefault(d, "")
        return cls(min_version=os.environ.get("GOKVATAN_MIN_CLIENT", "").strip(), mode=mode, approved=approved)

    def describe(self) -> str:
        parts = [f"istemci denetimi {self.mode}"]
        if self.min_version:
            parts.append(f"en düşük sürüm {self.min_version}")
        parts.append(f"{len(self.approved)} onaylı özet")
        return ", ".join(parts)

    def judge(self, info: Optional[dict]) -> ClientVerdict:
        info = info or {}
        ver = str(info.get("version", ""))[:20]
        dig = str(info.get("digest", "")).lower()[:64]
        signs = [str(s)[:60] for s in (info.get("signs") or [])][:10]
        hard = [str(s)[:40] for s in (info.get("hardening") or [])][:10]
        v = ClientVerdict("approved", ver, dig, signs, hard)
        if self.min_version and parse_version(ver) < parse_version(self.min_version):
            v.status = "outdated"
            v.reason = (f"Bu istasyondaki program sürümü ({ver or 'bilinmiyor'}) eski; merkezi sunucu en az "
                        f"{self.min_version} sürümünü istiyor. Bilgi işlem birimine başvurun.")
            return v
        if self.mode == "off":
            v.status = "off"
            return v
        if dig and dig in self.approved:
            return v
        known_versions = {x for x in self.approved.values() if x}
        if dig and ver in known_versions:
            v.status = "tampered"
            v.reason = (f"Bu istasyondaki program dosyaları {ver} sürümünün onaylı kurulumundan farklı. "
                        "Oturum açılamaz; bilgi güvenliği birimine başvurun.")
        else:
            v.status = "unknown"
            v.reason = (f"Bu istasyondaki program ({ver or 'sürüm bilinmiyor'}) merkezi sunucuda onaylı değil. "
                        "Oturum açılamaz; bilgi işlem birimine başvurun.")
        return v

    def blocks(self, v: ClientVerdict) -> bool:
        return v.status == "outdated" or (self.mode == "enforce" and v.status in ("unknown", "tampered"))


def event_details(v: ClientVerdict, station: str, staff_id: str, blocked: bool) -> dict:
    return {"status": v.status, "station": station, "staff_id": staff_id, "version": v.version,
            "digest": v.digest[:16], "signs": v.signs, "signs_text": [describe(s) for s in v.signs],
            "hardening": v.hardening, "blocked": blocked}
