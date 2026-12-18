"""Kurcalanmaya dayanıklı (tamper-evident) denetim kaydı.

Her kayıt bir öncekinin SHA-256 özetini içerir (hash zinciri). Dosyada
geriye dönük tek bir satır bile değiştirilir/silinirse verify() zincirin
kırıldığı ilk kaydı bildirir. Havacılıkta (ICAO Annex 17 / siber güvenlik
yönergeleri) erişim kayıtlarının bütünlüğü denetlenebilir olmalıdır.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import paths

GENESIS = "0" * 64
_lock = threading.Lock()


def _digest(prev: str, body: dict) -> str:
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or paths.audit_file()

    def _last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        last = json.loads(line).get("hash", last)
                    except json.JSONDecodeError:
                        pass
        return last

    def write(self, actor: str, event: str, details: Optional[dict] = None) -> dict:
        with _lock:
            prev = self._last_hash()
            body = {"ts": datetime.now().isoformat(timespec="seconds"), "actor": actor,
                    "event": event, "details": details or {}, "prev": prev}
            rec = dict(body, hash=_digest(prev, body))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            return rec

    def read(self, limit: Optional[int] = None) -> list[dict]:
        if not self.path.exists():
            return []
        rows = []
        for line in self.path.read_text("utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    rows.append({"event": "BOZUK_SATIR", "raw": line})
        return rows[-limit:] if limit else rows

    def verify(self) -> tuple[bool, Optional[int], int]:
        """(bütün mü, ilk bozuk kayıt no (1'den), toplam kayıt)."""
        prev = GENESIS
        rows = self.read()
        for i, rec in enumerate(rows, 1):
            h = rec.get("hash")
            body = {k: v for k, v in rec.items() if k != "hash"}
            if body.get("prev") != prev or h != _digest(prev, body):
                return False, i, len(rows)
            prev = h
        return True, None, len(rows)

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
