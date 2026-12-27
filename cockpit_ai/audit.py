"""Kurcalanmaya dayanıklı (tamper-evident) denetim kaydı.

Her kayıt bir öncekinin SHA-256 özetini içerir (hash zinciri). Dosyada
geriye dönük tek bir satır bile değiştirilir/silinirse verify() zincirin
kırıldığı ilk kaydı bildirir. Havacılıkta (ICAO Annex 17 / siber güvenlik
yönergeleri) erişim kayıtlarının bütünlüğü denetlenebilir olmalıdır.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from .store import GENESIS, LocalStore, digest, get_store, verify_rows

_digest = digest           # geriye dönük uyumluluk
__all__ = ["AuditLog", "GENESIS"]


class AuditLog:
    """Denetim kaydı. path verilirse o dosya, verilmezse istasyon deposu (yerel / sunucu) kullanılır."""

    def __init__(self, path: Optional[Path] = None, log: str = "audit", store=None):
        self.log = log
        self.store = LocalStore(log_paths={log: path}) if path else (store or get_store())
        self.path = self.store.log_path(log) if isinstance(self.store, LocalStore) else None

    def write(self, actor: str, event: str, details: Optional[dict] = None) -> dict:
        body = {"ts": datetime.now().isoformat(timespec="seconds"), "actor": actor, "event": event,
                "details": details or {}}
        return self.store.append(self.log, body)

    def read(self, limit: Optional[int] = None) -> list[dict]:
        rows = self.store.read(self.log)
        return rows[-limit:] if limit else rows

    def verify(self) -> tuple[bool, Optional[int], int]:
        """(bütün mü, ilk bozuk kayıt no (1'den), toplam kayıt). Merkezi sunucu modunda zinciri sunucu doğrular
        (personel yetkisine göre kayıtların yalnızca bir kısmını görebilir)."""
        if hasattr(self.store, "verify_log"):
            from .store import StoreError
            try:
                return self.store.verify_log(self.log)
            except StoreError:
                pass
        return verify_rows(self.read())

    def export_csv(self, out: Path, rows: Optional[list] = None) -> int:
        """Kayıtları CSV'ye aktarır (Excel uyumlu UTF-8 BOM, ';' ayraç)."""
        import csv
        rows = self.read() if rows is None else rows
        with Path(out).open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["zaman", "kullanici", "olay", "ayrinti", "hash"])
            for r in rows:
                d = r.get("details") or {}
                w.writerow([r.get("ts", ""), r.get("actor", ""), r.get("event", ""),
                            ", ".join(f"{k}={v}" for k, v in d.items()) if isinstance(d, dict) else d,
                            r.get("hash", "")])
        return len(rows)

    def security_summary(self, last: int = 500) -> dict:
        rows = self.read(last)
        failed: dict[str, int] = {}
        locks = 0
        for r in rows:
            if r.get("event") == "LOGIN_FAIL":
                failed[r.get("actor", "?")] = failed.get(r.get("actor", "?"), 0) + 1
            if r.get("event") == "ACCOUNT_LOCKED":
                locks += 1
        ok, bad, total = self.verify()
        return {"chain_ok": ok, "first_bad": bad, "records": total, "failed_logins": failed, "lockouts": locks}
