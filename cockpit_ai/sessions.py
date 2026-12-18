"""Açık oturum kaydı.

Her istasyondaki oturum bir kimlikle kaydedilir ve uygulama 15 sn'de bir
"heartbeat" gönderir. Siber güvenlik sorumlusu (session.revoke) bir oturumu
uzaktan sonlandırabilir; ilgili istasyon bir sonraki heartbeat'te oturumu
kapatır. Azami oturum süresi güvenlik politikasından okunur.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Optional

from . import paths
from .audit import AuditLog
from .permissions import Actor
from .policy import SecurityPolicy, this_station

STALE_SECONDS = 90          # bu süre heartbeat gelmeyen oturum "yanıt vermiyor" sayılır
PRUNE_SECONDS = 12 * 3600   # yanıt vermeyen oturum kaydı bu süreden sonra temizlenir
_lock = threading.Lock()

REASON_TEXT = {"logout": "Kullanıcı çıkışı", "app_close": "Uygulama kapatıldı", "revoked": "Uzaktan sonlandırıldı",
               "expired": "Oturum süresi doldu", "account_locked": "Hesap kilitlendi"}


class SessionRegistry:
    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None):
        self.path = path or paths.sessions_file()
        self.audit = audit or AuditLog()

    # ------------------------------------------------------------ dosya
    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write(self, data: dict) -> None:
        paths.write_json_atomic(self.path, data)

    # ------------------------------------------------------------ işlemler
    def open(self, actor: Actor, app: str = "Operasyon konsolu") -> str:
        sid = secrets.token_hex(6).upper()
        now = time.time()
        with _lock:
            data = self._read()
            data = {k: v for k, v in data.items() if now - v.get("last_seen", 0) < PRUNE_SECONDS}
            data[sid] = {"sid": sid, "staff_id": actor.staff_id, "full_name": actor.full_name, "role": actor.role,
                         "host": this_station(), "pid": os.getpid(), "app": app, "started": now, "last_seen": now,
                         "revoked": False, "revoked_by": "", "reason": ""}
            self._write(data)
        self.audit.write(actor.staff_id, "SESSION_OPEN", {"session": sid, "host": this_station(), "app": app})
        return sid

    def heartbeat(self, sid: str, policy: Optional[SecurityPolicy] = None) -> str:
        """'ok' | 'revoked' | 'expired' | 'unknown'"""
        policy = policy or SecurityPolicy.load()
        now = time.time()
        with _lock:
            data = self._read()
            s = data.get(sid)
            if s is None:
                return "unknown"
            if s.get("revoked"):
                return "revoked"
            if now - s.get("started", now) > policy.session_max_hours * 3600:
                return "expired"
            s["last_seen"] = now
            self._write(data)
        return "ok"

    def get(self, sid: str) -> Optional[dict]:
        return self._read().get(sid)

    def close(self, sid: str, reason: str = "logout") -> None:
        with _lock:
            data = self._read()
            s = data.pop(sid, None)
            if s is None:
                return
            self._write(data)
        dur = int((time.time() - s.get("started", time.time())) / 60)
        self.audit.write(s["staff_id"], "LOGOUT", {"session": sid, "host": s.get("host", ""), "reason": reason,
                                                   "minutes": dur})

    def revoke(self, sid: str, by: str, reason: str) -> bool:
        with _lock:
            data = self._read()
            s = data.get(sid)
            if s is None or s.get("revoked"):
                return False
            s.update(revoked=True, revoked_by=by, reason=reason.strip()[:200])
            self._write(data)
        self.audit.write(by, "SESSION_REVOKED", {"session": sid, "staff_id": s["staff_id"], "host": s.get("host", ""),
                                                 "reason": reason.strip()[:200]})
        return True

    def revoke_user(self, staff_id: str, by: str, reason: str) -> int:
        return sum(self.revoke(s["sid"], by, reason) for s in self.list() if s["staff_id"] == staff_id)

    def list(self, include_stale: bool = True) -> list[dict]:
        now = time.time()
        out = []
        for s in self._read().values():
            s = dict(s)
            s["stale"] = now - s.get("last_seen", 0) > STALE_SECONDS
            if include_stale or not s["stale"]:
                out.append(s)
        return sorted(out, key=lambda s: s.get("started", 0))

    def active(self) -> list[dict]:
        return [s for s in self.list(include_stale=False) if not s.get("revoked")]
