"""Veri deposu: tek istasyonda yerel dosyalar veya merkezi GÖKVATAN sunucusu.

İki tür veri vardır:
  * Belge (doc): hesaplar, açık oturumlar, güvenlik politikası. Sürüm numaralı,
    iyimser eşzamanlılık: yazarken okunan sürüm verilir; arada başka istasyon
    yazdıysa Conflict döner ve işlem yeniden okunarak tekrarlanır.
  * Kayıt (log): denetim, görüşme, operasyon, vardiya devri. Yalnızca ekleme;
    her kayıt bir öncekinin SHA-256 özetini taşır (hash zinciri). Sunucu
    modunda zinciri sunucu hesaplar ve kayda gönderen istasyonun adını ekler.

İstasyon config/station.json ile sunucuya bağlanır. Sunucuya ulaşılamazsa:
  * belgeler son bilinen kopyadan okunur (giriş yapılabilir), değişiklik yapılamaz;
  * kayıtlar yerel kuyruğa yazılır ve bağlantı gelince sırasıyla sunucuya gönderilir.
"""
from __future__ import annotations

import contextlib
import contextvars
import copy
import hashlib
import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import paths

GENESIS = "0" * 64
DOCS: dict[str, Callable[[], Path]] = {
    "accounts": paths.accounts_file, "sessions": paths.sessions_file, "policy": paths.policy_file,
    "notify": paths.notify_rules_file}
LOGS: dict[str, Callable[[], Path]] = {
    "audit": paths.audit_file, "comms": paths.comms_file, "oplog": paths.oplog_file, "handover": paths.handover_file,
    "notify": paths.notify_file, "sms": paths.sms_file,
    "notam": paths.notam_file}


class StoreError(Exception):
    pass


class Conflict(StoreError):
    """Belge, okunduktan sonra başka bir istasyon tarafından değiştirildi."""


class Offline(StoreError):
    """Merkezi sunucuya ulaşılamıyor."""


class StationDenied(StoreError):
    """İstasyon anahtarı sunucuda tanımlı değil veya iptal edilmiş."""


class SessionLost(StoreError):
    """Personel oturumu sunucuda sonlandırılmış / süresi dolmuş (reason: revoked, expired, closed …)."""

    def __init__(self, msg: str, reason: str = ""):
        super().__init__(msg)
        self.reason = reason


class LoginRequired(StoreError):
    """Bu işlem için oturum açılmış olmalı."""


class CosignNeeded(StoreError):
    """Sunucu: işlem dört göz ilkesi gereği ikinci yetkilinin onayını bekliyor (HTTP 428)."""


class CredentialsError(StoreError):
    """Sicil no / PIN sunucuda doğrulanamadı (mesaj kullanıcıya gösterilir)."""


class Rejected(StoreError):
    """Sunucu isteği geçersiz buldu (mesaj kullanıcıya gösterilir)."""


class Forbidden(StoreError):
    """Sunucu, personelin rolünün bu işlem için yetkisi olmadığını bildirdi."""


class ClientRejected(StoreError):
    """Sunucu bu istemciyi kabul etmedi: sürüm eski (HTTP 426) veya program onaylı değil (HTTP 403 'client')."""


def digest(prev: str, body: dict) -> str:
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()


def chain(prev: str, body: dict) -> dict:
    body = dict(body, prev=prev)
    return dict(body, hash=digest(prev, body))


def verify_rows(rows: list[dict]) -> tuple[bool, Optional[int], int]:
    """(bütün mü, ilk bozuk kayıt no (1'den), doğrulanan kayıt). Kuyruktaki (henüz zincirlenmemiş) kayıtlar sayılmaz."""
    prev = GENESIS
    rows = [r for r in rows if not r.get("pending")]
    for i, rec in enumerate(rows, 1):
        h = rec.get("hash")
        body = {k: v for k, v in rec.items() if k != "hash"}
        if body.get("prev") != prev or h != digest(prev, body):
            return False, i, len(rows)
        prev = h
    return True, None, len(rows)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text("utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                rows.append({"event": "BOZUK_SATIR", "raw": line})
    return rows


def _last_hash(path: Path) -> str:
    """Dosyanın sonundan geriye doğru okuyarak son kaydın özetini bulur."""
    if not path.exists():
        return GENESIS
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        block = min(size, 65536)
        while True:
            fh.seek(size - block)
            lines = fh.read(block).splitlines()
            for line in reversed(lines if block == size else lines[1:]):
                if line.strip():
                    try:
                        return json.loads(line).get("hash") or GENESIS
                    except json.JSONDecodeError:
                        return GENESIS
            if block == size:
                return GENESIS
            block = min(size, block * 4)


class _Base:
    mode = "local"

    def update(self, name: str, fn: Callable[[dict], dict], default: Optional[dict] = None, tries: int = 6) -> dict:
        """Belgeyi oku → fn ile değiştir → aynı sürüm üzerine yaz; çakışmada yeniden dene."""
        for _ in range(tries):
            data, ver = self.get(name)
            new = fn(copy.deepcopy(data) if data is not None else copy.deepcopy(default or {}))
            try:
                self.put(name, new, ver)
                return new
            except Conflict:
                time.sleep(0.02)
        raise Conflict(f"'{name}' belgesi sürekli değişiyor; işlem tamamlanamadı.")

    def status(self) -> dict:
        return {"mode": self.mode, "online": True, "pending": 0, "url": "", "error": "", "denied": False}


# ================================================================= yerel
class LocalStore(_Base):
    mode = "local"
    _lock = threading.RLock()

    def __init__(self, doc_paths: Optional[dict] = None, log_paths: Optional[dict] = None):
        self._docs = dict(doc_paths or {})
        self._logs = dict(log_paths or {})

    def doc_path(self, name: str) -> Path:
        p = self._docs.get(name)
        return Path(p) if p else DOCS[name]()

    def log_path(self, name: str) -> Path:
        p = self._logs.get(name)
        return Path(p) if p else LOGS[name]()

    def get(self, name: str) -> tuple[Optional[dict], str]:
        p = self.doc_path(name)
        try:
            raw = p.read_bytes()
        except OSError:
            return None, ""
        ver = hashlib.sha256(raw).hexdigest()[:16]
        try:
            return json.loads(raw.decode("utf-8")), ver
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, ver

    def put(self, name: str, data: dict, ver: str) -> str:
        with self._lock:
            _, cur = self.get(name)
            if cur != ver:
                raise Conflict(name)
            p = self.doc_path(name)
            paths.write_json_atomic(p, data)
            return self.get(name)[1]

    def append(self, log: str, body: dict) -> dict:
        p = self.log_path(log)
        with self._lock:
            rec = chain(_last_hash(p), body)
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        return rec

    def read(self, log: str) -> list[dict]:
        return _read_jsonl(self.log_path(log))


# ================================================================= sunucu
class RemoteStore(_Base):
    """Merkezi sunucu istemcisi (API v2).

    İstasyon anahtarı (X-Station-Key) her istekte, personel jetonu (Authorization: Bearer) oturum
    açıldıktan sonra gönderilir. Sunucu kimlik doğrulamayı, yetkiyi ve kaydın kimin adına yazıldığını
    kendisi belirler; istemcinin bu konudaki bildirimlerine güvenmez.

    Sunucuya ulaşılamazsa belgeler son bilinen kopyadan okunur, kayıtlar yerel kuyruğa yazılır ve
    bağlantı gelince sırasıyla gönderilir (sunucu bunları "çevrimdışı" işaretiyle kabul eder)."""

    mode = "server"
    api = 2
    RETRY_S = 10            # çevrimdışıyken sunucunun yoklanma aralığı (sn)

    def __init__(self, url: str, key: str, ca: str = "", cache_dir: Optional[Path] = None, timeout: float = 4.0):
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.cache = Path(cache_dir) if cache_dir else paths.station_cache_dir()
        (self.cache / "docs").mkdir(parents=True, exist_ok=True)
        self.spool = self.cache / "gonderilecek.jsonl"
        self.dead = self.cache / "gonderilemedi.jsonl"
        self._ctx = None
        if self.url.startswith("https"):
            self._ctx = ssl.create_default_context(cafile=ca or None)
        self._offline_until = 0.0
        self.last_error = ""
        self._rows: dict[str, list] = {}
        self._cursor: dict[str, int] = {}
        self._lock = threading.RLock()
        self._sync_started = False
        self.denied = False         # sunucu bu istasyonun anahtarını reddetti
        self._sanitize_cache()
        self.token = ""             # personel jetonu (oturum açıkken)
        self.user: Optional[dict] = None
        self.sid = ""
        self.session_lost = ""      # sunucu oturumu sonlandırdıysa nedeni
        self.station_name = ""      # sunucuda tanımlı istasyon adı (girişte öğrenilir)

    def _sanitize_cache(self) -> None:
        """v4.x önbelleğinde hesapların PIN özetleri vardı; istemcide tutulmaz, temizlenir."""
        p = self._cache_doc("accounts")
        try:
            data = json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        accs = (data or {}).get("accounts", []) if isinstance(data, dict) else []
        if any("pin_hash" in a or "salt" in a for a in accs if isinstance(a, dict)):
            clean = {"accounts": [{k: v for k, v in a.items() if k not in ("salt", "pin_hash", "iterations")}
                                  for a in accs if isinstance(a, dict)]}
            paths.write_json_atomic(p, clean)

    # ------------------------------------------------------------ oturum
    def set_session(self, token: str, user: Optional[dict]) -> None:
        with self._lock:
            self.token, self.user, self.sid, self.session_lost = token, user, "", ""
            self._rows.clear()          # yeni personelin yetkisine göre kayıtlar baştan okunur
            self._cursor.clear()

    def clear_session(self) -> None:
        self.set_session("", None)

    @property
    def staff(self) -> str:
        return (self.user or {}).get("staff_id", "")

    # ------------------------------------------------------------ http
    def _req(self, method: str, path: str, body=None, user: bool = True, headers: Optional[dict] = None,
             timeout: Optional[float] = None):
        if time.time() < self._offline_until:
            raise Offline(self.last_error or "Sunucu çevrimdışı")
        data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8") if body is not None else None
        hdr = {"X-Station-Key": self.key, "Content-Type": "application/json"}
        if user and self.token:
            hdr["Authorization"] = f"Bearer {self.token}"
        hdr.update(headers or {})
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self._ctx) as r:
                out = json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as ex:
            try:
                err = json.loads(ex.read().decode("utf-8"))
            except Exception:
                err = {}
            msg, code = str(err.get("error", "") or f"Sunucu hatası {ex.code}"), str(err.get("code", ""))
            if ex.code == 409:
                raise Conflict(msg) from None
            if ex.code == 401 and code == "station":
                self.denied = True
                self.last_error = "İstasyon anahtarı sunucuda tanımlı değil veya iptal edilmiş"
                raise StationDenied(self.last_error) from None
            if ex.code == 401 and code.startswith("session:"):
                self.session_lost = code.split(":", 1)[1]
                raise SessionLost(msg, self.session_lost) from None
            if (ex.code == 401 and code == "credentials") or ex.code == 429:
                raise CredentialsError(msg) from None
            if ex.code == 428:
                raise CosignNeeded(msg) from None
            if ex.code == 426 or (ex.code == 403 and code == "client"):
                raise ClientRejected(msg) from None
            if ex.code == 401:
                raise LoginRequired(msg) from None
            if ex.code == 403:
                raise Forbidden(msg) from None
            if ex.code in (400, 404, 413, 422):
                raise Rejected(msg) from None
            raise StoreError(f"Sunucu hatası {ex.code}: {msg}") from None
        except (urllib.error.URLError, OSError, TimeoutError) as ex:
            self.last_error = f"Sunucuya ulaşılamıyor ({getattr(ex, 'reason', ex)})"
            # Arayüz iş parçacığı bir daha beklemesin: bağlantıyı arka plandaki eşitleme
            # iş parçacığı yoklar ve sunucu dönünce çevrimiçi duruma geçirir.
            self._offline_until = time.time() + 24 * 3600
            self._start_sync()
            raise Offline(self.last_error) from None
        self.last_error = ""
        self.denied = False
        return out

    def call(self, method: str, path: str, body=None, user: bool = True, timeout: Optional[float] = None):
        """Alan işlemleri (giriş, oturum, hesap) için doğrudan API çağrısı. timeout: uzun süren yönetim
        işlemleri (ör. tüm zincirlerin doğrulanması) için."""
        return self._req(method, path, body, user=user, timeout=timeout)

    @property
    def online(self) -> bool:
        return time.time() >= self._offline_until and not self.last_error

    def ping(self) -> bool:
        self._offline_until = 0.0
        try:
            out = self._req("GET", "/v2/health", user=False)
        except StoreError:
            return False
        if int(out.get("api", 0)) < self.api:
            self.last_error = "Sunucu sürümü bu istemciyle uyumlu değil (API v2 gerekli)"
            return False
        return bool(out.get("ok"))

    # ------------------------------------------------------------ kimlik
    def login(self, staff_id: str, pin: str) -> dict:
        from .client_guard import client_info
        out = self._req("POST", "/v2/auth/login", {"staff_id": staff_id, "pin": pin, "client": client_info()},
                        user=False)
        self.set_session(out["token"], out.get("actor"))
        self.station_name = str(out.get("station", ""))
        return out

    def logout(self, reason: str = "logout") -> None:
        try:
            if self.token:
                self._req("POST", "/v2/auth/logout", {"reason": reason})
        except StoreError:
            pass
        finally:
            self.clear_session()

    # ------------------------------------------------------------ belgeler
    def _cache_doc(self, name: str) -> Path:
        return self.cache / "docs" / f"{name}.json"

    def get(self, name: str) -> tuple[Optional[dict], str]:
        try:
            out = self._req("GET", f"/v2/doc/{name}")
        except Forbidden:
            return None, ""
        except StoreError:
            try:
                return json.loads(self._cache_doc(name).read_text("utf-8")), "cevrimdisi"
            except (OSError, json.JSONDecodeError):
                return None, "cevrimdisi"
        if out.get("data") is not None:
            paths.write_json_atomic(self._cache_doc(name), out["data"])
        return out.get("data"), str(out.get("version", ""))

    def put(self, name: str, data: dict, ver: str, cosign: Optional[dict] = None) -> str:
        if ver == "cevrimdisi":
            raise Offline(self.last_error or "Sunucu çevrimdışı")
        body = {"data": data, "version": ver or 0}
        if cosign:
            body["cosign"] = cosign
        out = self._req("PUT", f"/v2/doc/{name}", body)
        paths.write_json_atomic(self._cache_doc(name), data)
        return str(out["version"])

    # ------------------------------------------------------------ kayıtlar
    def append(self, log: str, body: dict) -> dict:
        with self._lock:
            offline_session = not self.token and bool(self.staff)     # çevrimdışı doğrulanmış oturum
            if not self._spooled() and not offline_session:
                try:
                    return self._req("POST", f"/v2/log/{log}", body)
                except (Forbidden, Rejected, LoginRequired):
                    raise                       # sunucu kabul etmeyecek: kuyruğa alınmaz, çağırana bildirilir
                except (Offline, SessionLost, StoreError):
                    pass
            claimed = self.staff
            if not claimed and body.get("actor") not in (None, "system", "bridge", "anonim"):
                claimed = str(body.get("actor"))            # oturum öncesi olay (ör. çevrimdışı hatalı giriş)
            item = {"log": log, "body": body, "user": claimed, "sid": self.sid}
            with self.spool.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
            self._start_sync()
            return dict(body, prev="", hash="", pending=True)

    def _spooled(self) -> list[dict]:
        return _read_jsonl(self.spool) if self.spool.exists() else []

    def flush(self) -> int:
        """Kuyruktaki kayıtları sırasıyla gönderir; gönderilen sayısını döndürür. Sunucunun kalıcı
        olarak reddettiği kayıt gonderilemedi.jsonl dosyasına alınır (kuyruk tıkanmaz)."""
        with self._lock:
            items = self._spooled()
            done = 0
            for it in items:
                hdr = {"X-Spool-User": it.get("user", ""), "X-Spool-Session": it.get("sid", "")} if it.get("user") else {}
                try:
                    self._req("POST", f"/v2/log/{it['log']}", it["body"], user=False, headers=hdr)
                except (Forbidden, Rejected, LoginRequired) as ex:
                    with self.dead.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(dict(it, error=str(ex)), ensure_ascii=False, default=str) + "\n")
                except StoreError:
                    break
                done += 1
            if done:
                rest = items[done:]
                tmp = self.spool.with_suffix(".tmp")
                tmp.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rest), "utf-8")
                tmp.replace(self.spool)
            return done

    def read(self, log: str) -> list[dict]:
        with self._lock:
            rows = self._rows.setdefault(log, [])
            try:
                out = self._req("GET", f"/v2/log/{log}?after={self._cursor.get(log, 0)}")
                rows.extend(out.get("rows", []))
                self._cursor[log] = int(out.get("next", self._cursor.get(log, 0)))
            except (Forbidden, LoginRequired):
                rows.clear()
                self._cursor.pop(log, None)
            except StoreError:
                pass
            pending = [dict(it["body"], prev="", hash="", pending=True) for it in self._spooled() if it.get("log") == log]
            return list(rows) + pending

    def verify_log(self, log: str) -> tuple[bool, Optional[int], int]:
        """Zincir doğrulaması sunucuda yapılır (istemci yetkisine göre kayıtların bir kısmını görebilir)."""
        out = self._req("GET", f"/v2/log/{log}/verify")
        return bool(out.get("ok")), out.get("first_bad"), int(out.get("total", 0))

    # ------------------------------------------------------------ eşitleme
    def _start_sync(self) -> None:
        if self._sync_started:
            return
        self._sync_started = True

        def loop():
            while True:
                time.sleep(self.RETRY_S)
                try:
                    if time.time() < self._offline_until and not self.ping():
                        continue
                    if self.spool.exists() and self._spooled():
                        self.flush()
                except Exception:       # eşitleme hiçbir koşulda uygulamayı durdurmamalı
                    pass

        threading.Thread(target=loop, daemon=True, name="gv-sync").start()

    def status(self) -> dict:
        return {"mode": self.mode, "online": self.online, "pending": len(self._spooled()), "url": self.url,
                "error": self.last_error, "denied": self.denied, "user": self.staff, "session_lost": self.session_lost}


# ================================================================= seçim
def load_station_config() -> dict:
    """İstasyon ayarı. Bilgisayar geneli ayar varsa o geçerlidir (`managed` = True; kullanıcı değiştiremez)."""
    machine = paths.machine_station_file()
    if machine.is_file():
        try:
            cfg = json.loads(machine.read_text("utf-8"))
            if isinstance(cfg, dict):
                return dict(cfg, managed=True, managed_file=str(machine))
        except (OSError, json.JSONDecodeError):
            pass
        return {"mode": "invalid", "managed": True, "managed_file": str(machine)}
    try:
        cfg = json.loads(paths.station_file().read_text("utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


class StationManaged(PermissionError):
    """İstasyon ayarı bilgisayar genelinde (kurulum sırasında) belirlenmiş; uygulamadan değiştirilemez."""


def save_station_config(cfg: dict) -> None:
    if paths.machine_station_file().is_file():
        raise StationManaged(f"İstasyon ayarı bu bilgisayarda bilgi işlem birimi tarafından belirlenmiş "
                             f"({paths.machine_station_file()}); uygulamadan değiştirilemez.")
    paths.write_json_atomic(paths.station_file(), {k: v for k, v in cfg.items() if k not in ("managed", "managed_file")})
    reset_store()


_store = None
_store_key = None
# Sunucu tarafında her istek kendi veritabanı deposunu bu bağlam değişkeniyle verir; böylece hesap, oturum,
# politika ve bildirim mantığı istemcidekiyle aynı kodla, ama sunucunun veritabanı üzerinde çalışır.
_ctx_store: contextvars.ContextVar = contextvars.ContextVar("gv_store", default=None)
_process_store = None       # sunucu süreci: istek bağlamı dışında kalan alan kodu da sunucu veritabanını kullanır


def set_process_store(store) -> None:
    """Merkezi sunucu süreci başlarken çağrılır. Böylece bağlam dışında kalan bir çağrı bile istasyon ayarına
    (station.json) bakıp sunucunun kendisine bağlanmaya çalışmaz."""
    global _process_store
    _process_store = store


@contextlib.contextmanager
def use_store(store):
    token = _ctx_store.set(store)
    try:
        yield store
    finally:
        _ctx_store.reset(token)


def get_store():
    """Bu istasyonun deposu (station.json'a göre yerel veya sunucu). Sunucu içinde: isteğin veritabanı deposu."""
    global _store, _store_key
    ctx = _ctx_store.get()
    if ctx is not None:
        return ctx
    if _process_store is not None:
        return _process_store
    mtimes = []
    for f in (paths.machine_station_file(), paths.station_file()):
        try:
            mtimes.append(f.stat().st_mtime)
        except OSError:
            mtimes.append(None)
    key = (str(paths.data_root()), *mtimes)
    if _store is None or key != _store_key:
        cfg = load_station_config()
        if cfg.get("mode") == "server" and cfg.get("url") and cfg.get("key"):
            _store = RemoteStore(cfg["url"], cfg["key"], cfg.get("ca", ""))
            _store._start_sync()
        else:
            _store = LocalStore()
        _store_key = key
    return _store


def reset_store() -> None:
    global _store, _store_key
    _store, _store_key = None, None
