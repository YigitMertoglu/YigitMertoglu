"""Kalıcı personel hesapları — sicil no + PIN ile giriş.

Güvenlik:
  * PIN'ler asla düz metin saklanmaz: PBKDF2-HMAC-SHA256, hesap başına
    rastgele 16 baytlık tuz, 200.000 iterasyon.
  * Karşılaştırma sabit zamanlıdır (hmac.compare_digest) — zamanlama saldırısı yok.
  * 5 hatalı denemede hesap 5 dakika kilitlenir; her olay denetim kaydına yazılır.
  * PIN en az 6 hane; 123456 / 111111 gibi zayıf PIN'ler reddedilir.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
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

ITERATIONS = 200_000
MAX_FAILED = 5
LOCK_SECONDS = 300
_lock = threading.Lock()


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

    def actor(self) -> Actor:
        return Actor(self.staff_id, self.full_name, self.role)


class AccountStore:
    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None):
        self.path = path or paths.accounts_file()
        self.audit = audit or AuditLog()
        self.accounts: dict[str, Account] = {}
        self._load()

    # ------------------------------------------------------------ dosya
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            raw = {}
        for d in raw.get("accounts", []):
            a = Account(**d)
            self.accounts[a.staff_id] = a

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"accounts": [asdict(a) for a in self.accounts.values()]},
                                  ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, self.path)        # atomik yazma: yarım dosya kalmaz
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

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
            acc = Account(staff_id, full_name, role, salt.hex(), _hash_pin(pin, salt), must_change_pin=must_change_pin)
            self.accounts[staff_id] = acc
            self._save()
        self.audit.write(by, "ACCOUNT_CREATE", {"staff_id": staff_id, "role": role})
        return acc

    def authenticate(self, staff_id: str, pin: str) -> Actor:
        staff_id = staff_id.strip()
        with _lock:
            acc = self.accounts.get(staff_id)
            now = time.time()
            if acc is None:
                # Var olmayan hesapta da aynı maliyeti öde (kullanıcı adı keşfini zorlaştırır)
                _hash_pin(pin, b"\x00" * 16)
                self.audit.write(staff_id or "?", "LOGIN_FAIL", {"reason": "unknown"})
                raise AccountError("Sicil no veya PIN hatalı.")
            if not acc.active:
                self.audit.write(staff_id, "LOGIN_FAIL", {"reason": "disabled"})
                raise AccountError("Hesap devre dışı. Sistem yöneticisine başvurun.")
            if acc.locked_until > now:
                kalan = int(acc.locked_until - now)
                self.audit.write(staff_id, "LOGIN_FAIL", {"reason": "locked"})
                raise AccountError(f"Hesap kilitli. {kalan // 60} dk {kalan % 60} sn sonra tekrar deneyin.")
            ok = hmac.compare_digest(_hash_pin(pin, bytes.fromhex(acc.salt), acc.iterations), acc.pin_hash)
            if not ok:
                acc.failed += 1
                if acc.failed >= MAX_FAILED:
                    acc.locked_until = now + LOCK_SECONDS
                    acc.failed = 0
                    self._save()
                    self.audit.write(staff_id, "ACCOUNT_LOCKED", {"seconds": LOCK_SECONDS})
                    raise AccountError(f"{MAX_FAILED} hatalı deneme: hesap {LOCK_SECONDS // 60} dk kilitlendi.")
                self._save()
                self.audit.write(staff_id, "LOGIN_FAIL", {"reason": "pin", "attempt": acc.failed})
                raise AccountError(f"Sicil no veya PIN hatalı. Kalan deneme: {MAX_FAILED - acc.failed}")
            acc.failed = 0
            acc.locked_until = 0.0
            acc.last_login = datetime.now().isoformat(timespec="seconds")
            self._save()
        self.audit.write(staff_id, "LOGIN_OK", {"role": acc.role})
        return acc.actor()

    def change_pin(self, staff_id: str, old_pin: str, new_pin: str) -> None:
        self.authenticate(staff_id, old_pin)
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

    def _active_admins(self) -> int:
        return sum(1 for a in self.accounts.values() if a.role == "admin" and a.active)
