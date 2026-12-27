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
import re
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .audit import AuditLog
from .store import (ClientRejected, Conflict, CosignNeeded, CredentialsError, Forbidden, LocalStore, LoginRequired,
                    Offline, Rejected, SessionLost, StationDenied, StoreError, get_store)
from .permissions import ROLES, Actor
from .policy import DEFAULT_LOCK_SECONDS, DEFAULT_MAX_FAILED, SecurityPolicy, this_station

ITERATIONS = 200_000
MAX_FAILED = DEFAULT_MAX_FAILED
LOCK_SECONDS = DEFAULT_LOCK_SECONDS
_lock = threading.RLock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class AccountError(ValueError):
    pass


class CosignRequired(AccountError):
    """Dört göz ilkesi: işlem ikinci yetkilinin onayını gerektirir (onay verilmedi)."""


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


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


def valid_email(addr: str) -> bool:
    return len(addr) <= 120 and bool(_EMAIL_RE.match(addr))


def mask_email(addr: str) -> str:
    """Kayıtlarda kişisel veri: a***@kurum.gov.tr"""
    if "@" not in addr:
        return ""
    user, dom = addr.split("@", 1)
    return f"{user[:1]}***@{dom}"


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
    email: str = ""             # olay bildirimleri için kurumsal e-posta (isteğe bağlı)

    def actor(self) -> Actor:
        return Actor(self.staff_id, self.full_name, self.role)


class AccountStore:
    """Hesap deposu. Merkezi sunucu modunda tüm istasyonlar aynı hesapları kullanır;
    her değişiklik okunan sürüm üzerine yazılır, çakışmada işlem yeniden okunarak tekrarlanır."""

    def __init__(self, path: Optional[Path] = None, audit: Optional[AuditLog] = None,
                 policy: Optional[SecurityPolicy] = None, store=None):
        self.store = LocalStore(doc_paths={"accounts": path}) if path else (store or get_store())
        self.path = self.store.doc_path("accounts") if isinstance(self.store, LocalStore) else None
        self.audit = audit or AuditLog(store=store)
        self._policy = policy
        self._ver = ""
        self.accounts: dict[str, Account] = {}
        self._has_accounts = False
        self._load()

    @property
    def remote(self) -> bool:
        """Merkezi sunucu (API v2): doğrulama ve hesap işlemleri sunucuda yapılır."""
        return getattr(self.store, "api", 0) >= 2

    def policy(self) -> SecurityPolicy:
        return self._policy or SecurityPolicy.load(store=self.store)

    def reload(self) -> None:
        self._load()

    # ------------------------------------------------------------ depo
    def _load(self) -> None:
        if self.remote:
            return self._load_remote()
        raw, self._ver = self.store.get("accounts")
        st = self.store.status()
        if st.get("denied"):
            self.unavailable = ("Bu istasyonun merkezi sunucu anahtarı geçersiz veya iptal edilmiş. "
                                "Bilgi güvenliği birimine başvurun.")
            raw = None
        elif raw is None and self._ver == "cevrimdisi":
            self.unavailable = ("Merkezi sunucuya ulaşılamıyor ve bu istasyonda hesap bilgisi yok. "
                                "Ağ bağlantısını ve istasyon ayarını kontrol edin.")
        else:
            self.unavailable = ""
        known = set(Account.__dataclass_fields__)
        self.accounts = {}
        for d in (raw or {}).get("accounts", []):
            a = Account(**{k: v for k, v in d.items() if k in known})
            self.accounts[a.staff_id] = a

    def _save(self) -> None:
        self._ver = self.store.put("accounts", {"accounts": [asdict(a) for a in self.accounts.values()]}, self._ver)

    def _txn(self, fn):
        """Oku → değiştir → yaz. Başka istasyon araya girdiyse baştan tekrarlar."""
        with _lock:
            for _ in range(5):
                self._load()
                result = fn()
                try:
                    self._save()
                    return result
                except Conflict:
                    continue
                except StoreError:
                    self._load()
                    raise AccountError("Merkezi sunucuya ulaşılamıyor; hesap işlemleri bağlantı gelince yapılabilir.") from None
        raise AccountError("Hesaplar başka bir istasyonda aynı anda değiştiriliyor; tekrar deneyin.")

    # ------------------------------------------------------------ işlemler
    @property
    def empty(self) -> bool:
        """Hiç hesap tanımlı değil (ilk kurulum). Sunucuya ulaşılamıyorsa boş sayılmaz."""
        if self.remote:
            return not self._has_accounts and not self.accounts and not self.unavailable
        return not self.accounts and not self.unavailable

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
        if self.remote:
            if not self.store.token and by == "first-run":
                self._call("POST", "/v2/bootstrap", {"staff_id": staff_id, "full_name": full_name, "pin": pin})
            else:
                self._call("POST", "/v2/accounts", {"staff_id": staff_id, "full_name": full_name, "role": role,
                                                    "pin": pin, "must_change_pin": must_change_pin})
            self._load()
            return self.accounts.get(staff_id) or Account(staff_id, full_name, role, "", "")
        salt = secrets.token_bytes(16)
        pin_hash = _hash_pin(pin, salt)

        def fn():
            if staff_id in self.accounts:
                raise AccountError("Bu sicil no zaten kayıtlı.")
            acc = Account(staff_id, full_name, role, salt.hex(), pin_hash, must_change_pin=must_change_pin,
                          pin_changed=_now())
            self.accounts[staff_id] = acc
            return acc
        acc = self._txn(fn)
        self.audit.write(by, "ACCOUNT_CREATE", {"staff_id": staff_id, "role": role})
        return acc

    def authenticate(self, staff_id: str, pin: str, purpose: str = "login") -> Actor:
        """purpose: login (oturum açma), unlock (ekran kilidi), pin_change / handover (PIN doğrulama).

        Sunucu çevrimdışıysa son bilinen hesap kopyasıyla doğrulanır (hatalı deneme
        sayacı bağlantı gelene kadar güncellenemez, olaylar kuyruğa yazılır)."""
        staff_id = staff_id.strip()
        if self.remote:
            return self._authenticate_remote(staff_id, pin, purpose)
        pol = self.policy()
        host = this_station()
        ctx = {"host": host} if purpose == "login" else {"host": host, "purpose": purpose}
        if purpose == "login" and not pol.station_allowed(host):
            self.audit.write(staff_id or "?", "LOGIN_FAIL", dict(ctx, reason="workstation"))
            raise AccountError(f"Bu istasyondan ({host}) oturum açma yetkisi tanımlı değil. "
                               "Bilgi güvenliği birimine başvurun.")
        events: list = []
        err: Optional[str] = None
        actor: Optional[Actor] = None
        with _lock:
            for _ in range(5):
                self._load()
                if self.unavailable:
                    raise AccountError(self.unavailable)
                events, err, actor, dirty = [], None, None, False
                acc = self.accounts.get(staff_id)
                now = time.time()
                if acc is None:
                    # Var olmayan hesapta da aynı maliyeti öde (kullanıcı adı keşfini zorlaştırır)
                    _hash_pin(pin, b"\x00" * 16)
                    events.append((staff_id or "?", "LOGIN_FAIL", dict(ctx, reason="unknown")))
                    err = "Sicil no veya PIN hatalı."
                elif not acc.active:
                    events.append((staff_id, "LOGIN_FAIL", dict(ctx, reason="disabled")))
                    err = "Hesap devre dışı. Sistem yöneticisine başvurun."
                elif acc.locked_until > now:
                    kalan = int(acc.locked_until - now)
                    events.append((staff_id, "LOGIN_FAIL", dict(ctx, reason="locked")))
                    err = f"Hesap kilitli. {kalan // 60} dk {kalan % 60} sn sonra tekrar deneyin."
                elif not hmac.compare_digest(_hash_pin(pin, bytes.fromhex(acc.salt), acc.iterations), acc.pin_hash):
                    acc.failed += 1
                    dirty = True
                    if acc.failed >= pol.max_failed:
                        acc.locked_until = now + pol.lock_seconds
                        acc.failed = 0
                        events.append((staff_id, "ACCOUNT_LOCKED", dict(ctx, seconds=pol.lock_seconds)))
                        err = f"{pol.max_failed} hatalı deneme: hesap {pol.lock_seconds // 60} dk kilitlendi."
                    else:
                        events.append((staff_id, "LOGIN_FAIL", dict(ctx, reason="pin", attempt=acc.failed)))
                        err = f"Sicil no veya PIN hatalı. Kalan deneme: {pol.max_failed - acc.failed}"
                else:
                    if acc.failed or acc.locked_until:
                        acc.failed, acc.locked_until, dirty = 0, 0.0, True
                    if purpose == "login":
                        acc.last_login = _now()
                        dirty = True
                        if pol.pin_max_age_days and not acc.must_change_pin and \
                                self.pin_age_days(acc) > pol.pin_max_age_days:
                            acc.must_change_pin = True
                            events.append((staff_id, "PIN_EXPIRED", {"days": self.pin_age_days(acc)}))
                    event = {"login": "LOGIN_OK", "unlock": "SESSION_UNLOCK"}.get(purpose, "PIN_VERIFY")
                    events.append((staff_id, event, dict(ctx, role=acc.role) if purpose == "login" else ctx))
                    actor = acc.actor()
                if dirty:
                    try:
                        self._save()
                    except Conflict:
                        continue
                    except StoreError:
                        if actor is not None:
                            events.append((staff_id, "OFFLINE_AUTH", {"host": host}))
                break
        for ev in events:
            self.audit.write(*ev)
            if ev[1] == "ACCOUNT_LOCKED":
                from . import notify
                notify.post("account", staff_id, f"Hesap kilitlendi: sicil {staff_id} ({host})",
                            f"Sicil {staff_id} için ardışık hatalı PIN girişi nedeniyle hesap "
                            f"{pol.lock_seconds // 60} dakika kilitlendi.\nİstasyon: {host}\n"
                            "Girişim personele ait değilse Güvenlik operasyon merkezinden inceleyin.", staff_id)
        if err:
            raise AccountError(err)
        return actor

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
        validate_pin(new_pin)
        if self.remote:
            self._call("POST", "/v2/me/pin", {"old_pin": old_pin, "new_pin": new_pin})
            self._forget_offline(staff_id)
            self._load()
            return
        self.authenticate(staff_id, old_pin, purpose="pin_change")
        self.reset_pin(staff_id, new_pin, by=staff_id)

    def reset_pin(self, staff_id: str, new_pin: str, by: str) -> None:
        validate_pin(new_pin)
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/pin", {"pin": new_pin})
            self._forget_offline(staff_id)
            return self._load()
        salt = secrets.token_bytes(16)
        pin_hash = _hash_pin(new_pin, salt)

        def fn():
            acc = self._get(staff_id)
            acc.salt, acc.pin_hash, acc.iterations = salt.hex(), pin_hash, ITERATIONS
            acc.failed, acc.locked_until = 0, 0.0
            acc.must_change_pin = by != staff_id
            acc.pin_changed = _now()
        self._txn(fn)
        self.audit.write(by, "PIN_RESET", {"staff_id": staff_id})

    def set_active(self, staff_id: str, active: bool, by: str) -> None:
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/active", {"active": bool(active)})
            if not active:
                self._forget_offline(staff_id)
            return self._load()

        def fn():
            acc = self._get(staff_id)
            if not active and acc.role == "admin" and self._active_admins() <= 1:
                raise AccountError("Son aktif yönetici devre dışı bırakılamaz.")
            acc.active = active
        self._txn(fn)
        self.audit.write(by, "ACCOUNT_ENABLE" if active else "ACCOUNT_DISABLE", {"staff_id": staff_id})

    def unlock(self, staff_id: str, by: str) -> None:
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/unlock", {})
            return self._load()

        def fn():
            acc = self._get(staff_id)
            acc.failed, acc.locked_until = 0, 0.0
        self._txn(fn)
        self.audit.write(by, "ACCOUNT_UNLOCK", {"staff_id": staff_id})

    def check_cosign(self, cosign: Optional[dict], requester: str, perm: str, what: str,
                     policy: Optional[SecurityPolicy] = None) -> Optional[str]:
        """Dört göz ilkesi: ilke açıksa ikinci yetkiliyi (farklı kişi, aynı yetki, doğru PIN) doğrular ve
        sicilini döndürür; ilke kapalıysa None. Yerel modda istasyonda, sunucu modunda sunucuda çalışır."""
        pol = policy or self.policy()
        if not pol.four_eyes:
            return None
        sid = str((cosign or {}).get("staff_id", "")).strip()
        pin = str((cosign or {}).get("pin", ""))
        if not sid or not pin:
            raise CosignRequired(f"{what} dört göz ilkesi gereği ikinci bir yetkilinin onayını gerektirir.")
        if sid == requester:
            raise AccountError("Onay, işlemi yapan personelden farklı bir yetkili tarafından verilmelidir.")
        actor = self.authenticate(sid, pin, purpose="cosign")
        if not actor.can(perm):
            raise AccountError(f"{sid} sicilli personelin bu işlemi onaylama yetkisi yok.")
        return sid

    def set_role(self, staff_id: str, role: str, by: str, cosign: Optional[dict] = None) -> None:
        if role not in ROLES:
            raise AccountError(f"Geçersiz rol: {role}")
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/role", {"role": role, "cosign": cosign})
            self._forget_offline(staff_id)
            return self._load()
        self._get(staff_id)
        approved = self.check_cosign(cosign, by, "admin.users", "Rol değişikliği")

        def fn():
            acc = self._get(staff_id)
            if acc.role == "admin" and role != "admin" and self._active_admins() <= 1:
                raise AccountError("Son yöneticinin rolü değiştirilemez.")
            old, acc.role = acc.role, role
            return old
        old = self._txn(fn)
        details = {"staff_id": staff_id, "from": old, "to": role}
        if approved:
            details["approved_by"] = approved
        self.audit.write(by, "ROLE_CHANGE", details)

    def delete(self, staff_id: str, by: str, cosign: Optional[dict] = None) -> None:
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/delete", {"cosign": cosign})
            self._forget_offline(staff_id)
            return self._load()
        self._get(staff_id)
        approved = self.check_cosign(cosign, by, "admin.users", "Hesap silme")

        def fn():
            acc = self._get(staff_id)
            if acc.role == "admin" and self._active_admins() <= 1:
                raise AccountError("Son yönetici silinemez.")
            del self.accounts[staff_id]
        self._txn(fn)
        self.audit.write(by, "ACCOUNT_DELETE", dict({"staff_id": staff_id}, **({"approved_by": approved} if approved else {})))

    def set_email(self, staff_id: str, email: str, by: str) -> None:
        email = email.strip()
        if email and not valid_email(email):
            raise AccountError("Geçersiz e-posta adresi.")
        if self.remote:
            self._call("POST", f"/v2/accounts/{staff_id}/email", {"email": email})
            return self._load()

        def fn():
            self._get(staff_id).email = email
        self._txn(fn)
        self.audit.write(by, "ACCOUNT_EMAIL", {"staff_id": staff_id, "email": mask_email(email) or "silindi"})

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

    # ================================================================= merkezi sunucu (API v2)
    def _call(self, method: str, path: str, body=None) -> dict:
        try:
            return self.store.call(method, path, body)
        except Offline:
            raise AccountError("Merkezi sunucuya ulaşılamıyor; hesap işlemleri bağlantı gelince yapılabilir.") from None
        except StationDenied:
            raise AccountError("Bu istasyonun merkezi sunucu anahtarı geçersiz veya iptal edilmiş. "
                               "Bilgi güvenliği birimine başvurun.") from None
        except SessionLost:
            raise AccountError("Oturumunuz sunucuda sonlandırılmış; yeniden oturum açın.") from None
        except CosignNeeded as ex:
            raise CosignRequired(str(ex)) from None
        except (CredentialsError, Rejected, Forbidden, LoginRequired, Conflict) as ex:
            raise AccountError(str(ex)) from None
        except StoreError as ex:
            raise AccountError(f"Sunucu hatası: {ex}") from None

    def _load_remote(self) -> None:
        """Sunucudan hesap listesi (PIN özeti olmadan). Oturum açılmadıysa yalnızca 'hesap var mı' bilgisi."""
        self.unavailable = ""
        self.accounts = {}
        known = set(Account.__dataclass_fields__)
        try:
            if self.store.token or self.store.staff:
                data, self._ver = self.store.get("accounts")      # sunucuda temizlenmiş liste; çevrimdışıysa önbellek
                if self.store.denied:
                    raise StationDenied("")
                raw = (data or {}).get("accounts", [])
                for d in raw:
                    a = Account(**{"salt": "", "pin_hash": "", **{k: v for k, v in d.items() if k in known}})
                    self.accounts[a.staff_id] = a
                self._has_accounts = bool(raw) or self._ver == "cevrimdisi"
                if self._ver != "cevrimdisi" and raw:
                    self._prune_offline()
            else:
                st = self.store.call("GET", "/v2/status")
                self._has_accounts = bool(st.get("has_accounts"))
        except StationDenied:
            self.unavailable = ("Bu istasyonun merkezi sunucu anahtarı geçersiz veya iptal edilmiş. "
                                "Bilgi güvenliği birimine başvurun.")
        except (Offline, SessionLost, StoreError):
            self._has_accounts = True
            if not self._offline_creds():
                self.unavailable = ("Merkezi sunucuya ulaşılamıyor ve bu istasyonda çevrimdışı giriş bilgisi yok. "
                                    "Ağ bağlantısını ve istasyon ayarını kontrol edin.")

    def _authenticate_remote(self, staff_id: str, pin: str, purpose: str) -> Actor:
        if purpose == "login":
            try:
                out = self.store.login(staff_id, pin)
            except (CredentialsError, ClientRejected) as ex:
                raise AccountError(str(ex)) from None
            except Offline:
                return self._offline_auth(staff_id, pin, purpose)
            except StationDenied:
                raise AccountError("Bu istasyonun merkezi sunucu anahtarı geçersiz veya iptal edilmiş. "
                                   "Bilgi güvenliği birimine başvurun.") from None
            except StoreError as ex:
                raise AccountError(f"Sunucu hatası: {ex}") from None
            a = out["actor"]
            actor = Actor(a["staff_id"], a.get("full_name", ""), a.get("role", ""))
            self._remember_offline(actor, pin)
            self._load()
            return actor
        try:
            out = self.store.call("POST", "/v2/auth/verify", {"staff_id": staff_id, "pin": pin, "purpose": purpose})
        except Offline:
            if purpose == "unlock":             # ağ kesintisi ekran kilidindeki personeli dışarıda bırakmasın
                return self._offline_auth(staff_id, pin, purpose)
            raise AccountError("Merkezi sunucuya ulaşılamıyor; PIN doğrulanamadı.") from None
        except CredentialsError as ex:
            raise AccountError(str(ex)) from None
        except SessionLost:
            raise AccountError("Oturumunuz sunucuda sonlandırılmış; yeniden oturum açın.") from None
        except StoreError as ex:
            raise AccountError(str(ex)) from None
        a = out["actor"]
        return Actor(a["staff_id"], a.get("full_name", ""), a.get("role", ""))

    # ------------------------------------------------------------ çevrimdışı giriş
    # İstemcide PIN özeti tutulmaz. Yalnızca bu istasyonda çevrimiçi giriş yapmış personel için,
    # girişte bu istasyona özel rastgele tuzla üretilen bir doğrulayıcı saklanır. Politikadaki süre
    # (offline_login_hours) geçince kullanılamaz; hatalı denemede yerel kilit uygulanır.
    def _offline_path(self):
        return self.store.cache / "cevrimdisi_giris.json"

    def _offline_creds(self) -> dict:
        import json
        try:
            d = json.loads(self._offline_path().read_text("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _write_offline(self, creds: dict) -> None:
        from . import paths as _paths
        try:
            _paths.write_json_atomic(self._offline_path(), creds)
        except (OSError, AttributeError):
            pass

    def _remember_offline(self, actor: Actor, pin: str) -> None:
        if self.policy().offline_login_hours <= 0:
            return self._forget_offline(actor.staff_id)
        salt = secrets.token_bytes(16)
        creds = self._offline_creds()
        creds[actor.staff_id] = {"full_name": actor.full_name, "role": actor.role, "salt": salt.hex(),
                                 "hash": _hash_pin(pin, salt), "iterations": ITERATIONS, "at": time.time(),
                                 "failed": 0, "locked_until": 0.0}
        self._write_offline(creds)

    def _forget_offline(self, staff_id: str) -> None:
        creds = self._offline_creds()
        if creds.pop(staff_id, None) is not None:
            self._write_offline(creds)

    def _prune_offline(self) -> None:
        """Sunucuda artık olmayan / devre dışı / rolü değişen personelin doğrulayıcısı silinir."""
        creds = self._offline_creds()
        keep = {k: v for k, v in creds.items()
                if k in self.accounts and self.accounts[k].active and self.accounts[k].role == v.get("role")}
        if keep != creds:
            self._write_offline(keep)

    def _offline_auth(self, staff_id: str, pin: str, purpose: str) -> Actor:
        pol = self.policy()
        creds = self._offline_creds()
        c = creds.get(staff_id)
        hours = pol.offline_login_hours
        if hours <= 0:
            raise AccountError("Merkezi sunucuya ulaşılamıyor; çevrimdışı giriş politika gereği kapalı.")
        if c is None or time.time() - c.get("at", 0) > hours * 3600:
            raise AccountError("Merkezi sunucuya ulaşılamıyor. Çevrimdışı giriş yalnızca bu istasyonda son "
                               f"{hours} saat içinde oturum açmış personel için mümkündür.")
        now = time.time()
        if c.get("locked_until", 0) > now:
            raise AccountError("Çok sayıda hatalı deneme; çevrimdışı giriş geçici olarak kilitlendi.")
        if not hmac.compare_digest(_hash_pin(pin, bytes.fromhex(c["salt"]), int(c.get("iterations", ITERATIONS))),
                                   c["hash"]):
            c["failed"] = int(c.get("failed", 0)) + 1
            if c["failed"] >= pol.max_failed:
                c["failed"], c["locked_until"] = 0, now + pol.lock_seconds
            self._write_offline(creds)
            self.audit.write(staff_id, "LOGIN_FAIL", {"host": this_station(), "reason": "pin", "offline": True})
            raise AccountError("Sicil no veya PIN hatalı (çevrimdışı doğrulama).")
        c["failed"], c["locked_until"] = 0, 0.0
        self._write_offline(creds)
        if purpose == "login":          # çevrimdışı oturum: jeton yok, kayıtlar "doğrulanmamış" olarak gönderilir
            self.store.set_session("", {"staff_id": staff_id, "full_name": c.get("full_name", ""),
                                        "role": c.get("role", "")})
        self.audit.write(staff_id, "OFFLINE_AUTH", {"host": this_station(), "purpose": purpose})
        return Actor(staff_id, c.get("full_name", ""), c.get("role", ""))
