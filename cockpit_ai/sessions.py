"""Açık oturum kaydı.

Her istasyondaki oturum bir kimlikle kaydedilir ve uygulama 15 sn'de bir
"heartbeat" gönderir. Siber güvenlik sorumlusu (session.revoke) bir oturumu
uzaktan sonlandırabilir; ilgili istasyon bir sonraki heartbeat'te oturumu
kapatır. Azami oturum süresi güvenlik politikasından okunur.
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from typing import Optional

from .audit import AuditLog
from .permissions import Actor
from .policy import SecurityPolicy, this_station
from .store import LocalStore, LoginRequired, Offline, SessionLost, StoreError, get_store

STALE_SECONDS = 90          # bu süre heartbeat gelmeyen oturum "yanıt vermiyor" sayılır
PRUNE_SECONDS = 12 * 3600   # yanıt vermeyen oturum kaydı bu süreden sonra temizlenir
_lock = threading.Lock()

REASON_TEXT = {"logout": "Kullanıcı çıkışı", "app_close": "Uygulama kapatıldı", "revoked": "Uzaktan sonlandırıldı",
               "expired": "Oturum süresi doldu", "account_locked": "Hesap kilitlendi"}


class SessionRegistry:
    """Açık oturumlar. Merkezi sunucu modunda tüm istasyonların oturumları tek listededir;
    sunucuya ulaşılamazsa oturum yerelde sürer (ağ kesintisi kullanıcıyı sistemden atmaz)."""

    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None):
        self.store = LocalStore(doc_paths={"sessions": path}) if path else get_store()
        self.audit = audit or AuditLog()

    @property
    def remote(self) -> bool:
        """Merkezi sunucu (API v2): oturumlar sunucuda açılır, yoklanır, kapatılır ve sonlandırılır."""
        return getattr(self.store, "api", 0) >= 2

    def _read(self) -> dict:
        data, _ = self.store.get("sessions")
        return data if isinstance(data, dict) else {}

    def _update(self, fn) -> bool:
        try:
            self.store.update("sessions", fn)
            return True
        except StoreError:
            return False

    # ------------------------------------------------------------ işlemler
    def open(self, actor: Actor, app: str = "Operasyon konsolu") -> str:
        if self.remote:
            return self._open_remote(actor, app)
        sid = secrets.token_hex(6).upper()
        now = time.time()
        entry = {"sid": sid, "staff_id": actor.staff_id, "full_name": actor.full_name, "role": actor.role,
                 "host": this_station(), "pid": os.getpid(), "app": app, "started": now, "last_seen": now,
                 "revoked": False, "revoked_by": "", "reason": ""}

        def fn(data):
            data = {k: v for k, v in data.items() if now - v.get("last_seen", 0) < PRUNE_SECONDS}
            data[sid] = entry
            return data
        with _lock:
            self._update(fn)
        self.audit.write(actor.staff_id, "SESSION_OPEN", {"session": sid, "host": this_station(), "app": app})
        return sid

    def heartbeat(self, sid: str, policy: Optional[SecurityPolicy] = None) -> str:
        """'ok' | 'revoked' | 'expired' | 'unknown' | 'offline'"""
        if self.remote:
            return self._heartbeat_remote(sid)
        policy = policy or SecurityPolicy.load()
        now = time.time()
        state = {"v": "unknown"}

        def fn(data):
            s = data.get(sid)
            if s is None:
                state["v"] = "unknown"
            elif s.get("revoked"):
                state["v"] = "revoked"
            elif now - s.get("started", now) > policy.session_max_hours * 3600:
                state["v"] = "expired"
            else:
                s["last_seen"] = now
                state["v"] = "ok"
            return data
        with _lock:
            if not self._update(fn):
                return "offline"
        return state["v"]

    def get(self, sid: str) -> Optional[dict]:
        if self.remote:
            return next((s for s in self.list() if s.get("sid") == sid), None)
        return self._read().get(sid)

    def close(self, sid: str, reason: str = "logout") -> None:
        if self.remote:
            if self.store.token:
                try:
                    self.store.call("POST", "/v2/session/close", {"reason": reason})
                except StoreError:
                    pass
            elif self.store.staff:           # çevrimdışı oturumun kapanışı (kuyruğa yazılır)
                self.audit.write(self.store.staff, "LOGOUT", {"session": sid, "reason": reason, "offline": True})
            self.store.clear_session()
            return
        found = {}

        def fn(data):
            s = data.pop(sid, None)
            if s:
                found.update(s)
            return data
        with _lock:
            self._update(fn)
        if not found:
            return
        dur = int((time.time() - found.get("started", time.time())) / 60)
        self.audit.write(found["staff_id"], "LOGOUT", {"session": sid, "host": found.get("host", ""), "reason": reason,
                                                       "minutes": dur})

    def revoke(self, sid: str, by: str, reason: str) -> bool:
        if self.remote:
            try:
                return bool(self.store.call("POST", f"/v2/sessions/{sid}/revoke", {"reason": reason}).get("ok"))
            except StoreError:
                return False
        found = {}

        def fn(data):
            s = data.get(sid)
            if s is not None and not s.get("revoked"):
                s.update(revoked=True, revoked_by=by, reason=reason.strip()[:200])
                found.update(s)
            return data
        with _lock:
            if not self._update(fn) or not found:
                return False
        self.audit.write(by, "SESSION_REVOKED", {"session": sid, "staff_id": found["staff_id"],
                                                 "host": found.get("host", ""), "reason": reason.strip()[:200]})
        return True

    def revoke_user(self, staff_id: str, by: str, reason: str) -> int:
        if self.remote:
            try:
                return int(self.store.call("POST", "/v2/sessions/revoke-user",
                                           {"staff_id": staff_id, "reason": reason}).get("count", 0))
            except StoreError:
                return 0
        return sum(self.revoke(s["sid"], by, reason) for s in self.list() if s["staff_id"] == staff_id)

    def list(self, include_stale: bool = True) -> list[dict]:
        if self.remote:
            try:
                items = self.store.call("GET", "/v2/sessions").get("sessions", [])
            except StoreError:
                items = []
            return [s for s in items if include_stale or not s.get("stale")]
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

    # ================================================================= merkezi sunucu (API v2)
    def _open_remote(self, actor: Actor, app: str) -> str:
        if self.store.token:
            try:
                sid = str(self.store.call("POST", "/v2/session/open", {"app": app})["sid"])
                self.store.sid = sid
                return sid
            except StoreError:
                pass
        # çevrimdışı oturum: yerel kimlik; olaylar kuyruğa yazılır ve sunucuya "doğrulanmamış" gider
        sid = "Y-" + secrets.token_hex(5).upper()
        self.audit.write(actor.staff_id, "SESSION_OPEN", {"session": sid, "host": this_station(), "app": app,
                                                          "offline": True})
        return sid

    def _heartbeat_remote(self, sid: str) -> str:
        if not self.store.token:
            return "offline"
        try:
            out = self.store.call("POST", "/v2/session/heartbeat")
        except SessionLost as ex:
            return ex.reason if ex.reason in ("revoked", "expired") else "unknown"
        except (Offline, LoginRequired, StoreError):
            return "offline"
        state = out.get("state", "unknown")
        if state in ("revoked", "expired"):
            self.store.session_lost = state
        return state
