"""Kalıcı personel hesapları — sicil no + PIN ile giriş.

Güvenlik:
  * PIN'ler asla düz metin saklanmaz: PBKDF2-HMAC-SHA256, hesap başına
    rastgele 16 baytlık tuz, 200.000 iterasyon.
  * Karşılaştırma sabit zamanlıdır (hmac.compare_digest) — zamanlama saldırısı yok.
  * Hatalı deneme sınırı, kilit süresi, PIN ömrü ve istasyon kısıtı güvenlik
    politikasından (policy.py) okunur; varsayılan 5 deneme / 5 dakika kilit.
  * Her olay, giriş yapılan istasyon adıyla birlikte denetim kaydına yazılır.
  * PIN en az 6 hane; 123456 / 111111 gibi zayıf PIN'ler reddedilir.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import paths
from .audit import AuditLog
from .permissions import ROLES, Actor
from .policy import DEFAULT_LOCK_SECONDS, DEFAULT_MAX_FAILED, SecurityPolicy, this_station

ITERATIONS = 200_000
MAX_FAILED = DEFAULT_MAX_FAILED
LOCK_SECONDS = DEFAULT_LOCK_SECONDS
_lock = threading.Lock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class AccountError(ValueError):
    pass


def _hash_pin(pin: str, salt: bytes, iterations: int = ITERATIONS) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations).hex()


def validate_pin(pin: str) -> None:
    if not pin.isdigit() or not (6 <= len(pin) <= 12):
        raise AccountError("PIN 6-12 haneli ve yalnızca rakam olmalı.")
    if len(set(pin)) == 1:
        raise AccountError("PIN tek bir rakamın tekrarı olamaz.")
    seq = "01234567890"
    if pin in seq or pin in seq[::-1]:
        raise AccountError("Ardışık PIN (123456 vb.) kullanılamaz.")


@dataclass
class Account:
    staff_id: str
    full_name: str
    role: str
    salt: str
    pin_hash: str
    iterations: int = ITERATIONS
    active: bool = True
    failed: int = 0
    locked_until: float = 0.0
    created: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    last_login: str = ""
    must_change_pin: bool = False
    pin_changed: str = ""

    def actor(self) -> Actor:
        return Actor(self.staff_id, self.full_name, self.role)


class AccountStore:
    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None,
                 policy: Optional[SecurityPolicy] = None):
        self.path = path or paths.accounts_file()
        self.audit = audit or AuditLog()
        self._policy = policy
        self.accounts: dict[str, Account] = {}
        self._load()

    def policy(self) -> SecurityPolicy:
        return self._policy or SecurityPolicy.load()

    def reload(self) -> None:
        self.accounts.clear()
        self._load()

    # ------------------------------------------------------------ dosya
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            raw = {}
        known = set(Account.__dataclass_fields__)
        for d in raw.get("accounts", []):
            a = Account(**{k: v for k, v in d.items() if k in known})
            self.accounts[a.staff_id] = a

    def _save(self) -> None:
        # atomik yazma: yarım dosya kalmaz, dosya yalnızca sahibine okunur
        paths.write_json_atomic(self.path, {"accounts": [asdict(a) for a in self.accounts.values()]})

    # ------------------------------------------------------------ işlemler
    @property
    def empty(self) -> bool:
        return not self.accounts

    def create(self, staff_id: str, full_name: str, role: str, pin: str, by: str = "system",
               must_change_pin: bool = False) -> Account:
        staff_id = staff_id.strip()
        full_name = full_name.strip()
        if not staff_id.isalnum() or not (3 <= len(staff_id) <= 16):
            raise AccountError("Sicil no 3-16 karakter, harf/rakam olmalı.")
        if not full_name:
            raise AccountError("Ad soyad boş olamaz.")
        if role not in ROLES:
            raise AccountError(f"Geçersiz rol: {role}")
        validate_pin(pin)
        with _lock:
            if staff_id in self.accounts:
                raise AccountError("Bu sicil no zaten kayıtlı.")
            salt = secrets.token_bytes(16)
            acc = Account(staff_id, full_name, role, salt.hex(), _hash_pin(pin, salt), must_change_pin=must_change_pin,
                          pin_changed=_now())
            self.accounts[staff_id] = acc
            self._save()
        self.audit.write(by, "ACCOUNT_CREATE", {"staff_id": staff_id, "role": role})
        return acc

    def authenticate(self, staff_id: str, pin: str, purpose: str = "login") -> Actor:
        """purpose: login (oturum açma), unlock (ekran kilidi), pin_change (PIN doğrulama)."""
        staff_id = staff_id.strip()
        pol = self.policy()
        host = this_station()
        ctx = {"host": host} if purpose == "login" else {"host": host, "purpose": purpose}
        with _lock:
            acc = self.accounts.get(staff_id)
            now = time.time()
            if purpose == "login" and not pol.station_allowed(host):
                self.audit.write(staff_id or "?", "LOGIN_FAIL", dict(ctx, reason="workstation"))
                raise AccountError(f"Bu istasyondan ({host}) oturum açma yetkisi tanımlı değil. "
                                   "Bilgi güvenliği birimine başvurun.")
            if acc is None:
                # Var olmayan hesapta da aynı maliyeti öde (kullanıcı adı keşfini zorlaştırır)
                _hash_pin(pin, b"\x00" * 16)
                self.audit.write(staff_id or "?", "LOGIN_FAIL", dict(ctx, reason="unknown"))
                raise AccountError("Sicil no veya PIN hatalı.")
            if not acc.active:
                self.audit.write(staff_id, "LOGIN_FAIL", dict(ctx, reason="disabled"))
                raise AccountError("Hesap devre dışı. Sistem yöneticisine başvurun.")
            if acc.locked_until > now:
                kalan = int(acc.locked_until - now)
                self.audit.write(staff_id, "LOGIN_FAIL", dict(ctx, reason="locked"))
                raise AccountError(f"Hesap kilitli. {kalan // 60} dk {kalan % 60} sn sonra tekrar deneyin.")
            ok = hmac.compare_digest(_hash_pin(pin, bytes.fromhex(acc.salt), acc.iterations), acc.pin_hash)
            if not ok:
                acc.failed += 1
                if acc.failed >= pol.max_failed:
                    acc.locked_until = now + pol.lock_seconds
                    acc.failed = 0
                    self._save()
                    self.audit.write(staff_id, "ACCOUNT_LOCKED", dict(ctx, seconds=pol.lock_seconds))
                    raise AccountError(f"{pol.max_failed} hatalı deneme: hesap {pol.lock_seconds // 60} dk kilitlendi.")
                self._save()
                self.audit.write(staff_id, "LOGIN_FAIL", dict(ctx, reason="pin", attempt=acc.failed))
                raise AccountError(f"Sicil no veya PIN hatalı. Kalan deneme: {pol.max_failed - acc.failed}")
            acc.failed = 0
            acc.locked_until = 0.0
            if purpose == "login":
                acc.last_login = datetime.now().isoformat(timespec="seconds")
                if pol.pin_max_age_days and not acc.must_change_pin and \
                        self.pin_age_days(acc) > pol.pin_max_age_days:
                    acc.must_change_pin = True
                    self.audit.write(staff_id, "PIN_EXPIRED", {"days": self.pin_age_days(acc)})
            self._save()
        event = {"login": "LOGIN_OK", "unlock": "SESSION_UNLOCK"}.get(purpose, "PIN_VERIFY")
        self.audit.write(staff_id, event, dict(ctx, role=acc.role) if purpose == "login" else ctx)
        return acc.actor()

    @staticmethod
    def pin_age_days(acc: Account) -> int:
        ref = acc.pin_changed or acc.created
        try:
            return (datetime.now() - datetime.fromisoformat(ref)).days
        except ValueError:
            return 0

    def change_pin(self, staff_id: str, old_pin: str, new_pin: str) -> None:
        if old_pin == new_pin:
            raise AccountError("Yeni PIN mevcut PIN ile aynı olamaz.")
        self.authenticate(staff_id, old_pin, purpose="pin_change")
        self.reset_pin(staff_id, new_pin, by=staff_id)
        self.accounts[staff_id].must_change_pin = False
        self._save()

    def reset_pin(self, staff_id: str, new_pin: str, by: str) -> None:
        validate_pin(new_pin)
        with _lock:
            acc = self._get(staff_id)
            salt = secrets.token_bytes(16)
            acc.salt, acc.pin_hash, acc.iterations = salt.hex(), _hash_pin(new_pin, salt), ITERATIONS
            acc.failed, acc.locked_until = 0, 0.0
            acc.must_change_pin = by != staff_id
            acc.pin_changed = _now()
            self._save()
        self.audit.write(by, "PIN_RESET", {"staff_id": staff_id})

    def set_active(self, staff_id: str, active: bool, by: str) -> None:
        with _lock:
            acc = self._get(staff_id)
            if not active and acc.role == "admin" and self._active_admins() <= 1:
                raise AccountError("Son aktif yönetici devre dışı bırakılamaz.")
            acc.active = active
            self._save()
        self.audit.write(by, "ACCOUNT_ENABLE" if active else "ACCOUNT_DISABLE", {"staff_id": staff_id})

    def unlock(self, staff_id: str, by: str) -> None:
        with _lock:
            acc = self._get(staff_id)
            acc.failed, acc.locked_until = 0, 0.0
            self._save()
        self.audit.write(by, "ACCOUNT_UNLOCK", {"staff_id": staff_id})

    def set_role(self, staff_id: str, role: str, by: str) -> None:
        if role not in ROLES:
            raise AccountError(f"Geçersiz rol: {role}")
        with _lock:
            acc = self._get(staff_id)
            if acc.role == "admin" and role != "admin" and self._active_admins() <= 1:
                raise AccountError("Son yöneticinin rolü değiştirilemez.")
            old, acc.role = acc.role, role
            self._save()
        self.audit.write(by, "ROLE_CHANGE", {"staff_id": staff_id, "from": old, "to": role})

    def delete(self, staff_id: str, by: str) -> None:
        with _lock:
            acc = self._get(staff_id)
            if acc.role == "admin" and self._active_admins() <= 1:
                raise AccountError("Son yönetici silinemez.")
            del self.accounts[staff_id]
            self._save()
        self.audit.write(by, "ACCOUNT_DELETE", {"staff_id": staff_id})

    def list(self) -> list[Account]:
        return sorted(self.accounts.values(), key=lambda a: a.staff_id)

    # ------------------------------------------------------------ yardımcı
    def _get(self, staff_id: str) -> Account:
        acc = self.accounts.get(staff_id)
        if acc is None:
            raise AccountError("Hesap bulunamadı.")
        return acc

    def is_locked(self, staff_id: str) -> bool:
        acc = self.accounts.get(staff_id)
        return bool(acc and acc.locked_until > time.time())

    def _active_admins(self) -> int:
        return sum(1 for a in self.accounts.values() if a.role == "admin" and a.active)
