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
    mode = "server"
    RETRY_S = 10            # çevrimdışıyken sunucunun yoklanma aralığı (sn)

    def __init__(self, url: str, key: str, ca: str = "", cache_dir: Optional[Path] = None, timeout: float = 4.0):
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.cache = Path(cache_dir) if cache_dir else paths.station_cache_dir()
        (self.cache / "docs").mkdir(parents=True, exist_ok=True)
        self.spool = self.cache / "gonderilecek.jsonl"
        self._ctx = None
        if self.url.startswith("https"):
            self._ctx = ssl.create_default_context(cafile=ca or None)
        self._offline_until = 0.0
        self.last_error = ""
        self._rows: dict[str, list] = {}
        self._lock = threading.RLock()
        self._sync_started = False
        self.denied = False         # sunucu bu istasyonun anahtarını reddetti

    # ------------------------------------------------------------ http
    def _req(self, method: str, path: str, body=None):
        if time.time() < self._offline_until:
            raise Offline(self.last_error or "Sunucu çevrimdışı")
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-Station-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                out = json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as ex:
            try:
                msg = json.loads(ex.read().decode("utf-8")).get("error", "")
            except Exception:
                msg = ""
            if ex.code == 409:
                raise Conflict(msg) from None
            if ex.code in (401, 403):
                self.denied = True
                self.last_error = "İstasyon anahtarı sunucuda tanımlı değil veya iptal edilmiş"
                raise StoreError(self.last_error) from None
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

    @property
    def online(self) -> bool:
        return time.time() >= self._offline_until and not self.last_error

    def ping(self) -> bool:
        self._offline_until = 0.0
        try:
            return bool(self._req("GET", "/v1/health").get("ok"))
        except StoreError:
            return False

    # ------------------------------------------------------------ belgeler
    def _cache_doc(self, name: str) -> Path:
        return self.cache / "docs" / f"{name}.json"

    def get(self, name: str) -> tuple[Optional[dict], str]:
        try:
            out = self._req("GET", f"/v1/doc/{name}")
        except StoreError:
            try:
                return json.loads(self._cache_doc(name).read_text("utf-8")), "cevrimdisi"
            except (OSError, json.JSONDecodeError):
                return None, "cevrimdisi"
        if out.get("data") is not None:
            paths.write_json_atomic(self._cache_doc(name), out["data"])
        return out.get("data"), str(out.get("version", ""))

    def put(self, name: str, data: dict, ver: str) -> str:
        if ver == "cevrimdisi":
            raise Offline(self.last_error or "Sunucu çevrimdışı")
        out = self._req("PUT", f"/v1/doc/{name}", {"data": data, "version": ver})
        paths.write_json_atomic(self._cache_doc(name), data)
        return str(out["version"])

    # ------------------------------------------------------------ kayıtlar
    def append(self, log: str, body: dict) -> dict:
        with self._lock:
            if not self._spooled():
                try:
                    return self._req("POST", f"/v1/log/{log}", body)
                except (Offline, StoreError):
                    pass
            with self.spool.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"log": log, "body": body}, ensure_ascii=False, default=str) + "\n")
            self._start_sync()
            return dict(body, prev="", hash="", pending=True)

    def _spooled(self) -> list[dict]:
        return _read_jsonl(self.spool) if self.spool.exists() else []

    def flush(self) -> int:
        """Kuyruktaki kayıtları sırasıyla gönderir; gönderilen sayısını döndürür."""
        with self._lock:
            items = self._spooled()
            sent = 0
            for it in items:
                try:
                    self._req("POST", f"/v1/log/{it['log']}", it["body"])
                except StoreError:
                    break
                sent += 1
            if sent:
                rest = items[sent:]
                tmp = self.spool.with_suffix(".tmp")
                tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rest), "utf-8")
                tmp.replace(self.spool)
            return sent

    def read(self, log: str) -> list[dict]:
        with self._lock:
            rows = self._rows.setdefault(log, [])
            try:
                new = self._req("GET", f"/v1/log/{log}?after={len(rows)}")
                rows.extend(new)
            except StoreError:
                pass
            pending = [dict(it["body"], prev="", hash="", pending=True) for it in self._spooled() if it.get("log") == log]
            return list(rows) + pending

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
                "error": self.last_error, "denied": self.denied}


# ================================================================= seçim
def load_station_config() -> dict:
    try:
        cfg = json.loads(paths.station_file().read_text("utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_station_config(cfg: dict) -> None:
    paths.write_json_atomic(paths.station_file(), cfg)
    reset_store()


_store = None
_store_key = None


def get_store():
    """Bu istasyonun deposu (station.json'a göre yerel veya sunucu)."""
    global _store, _store_key
    try:
        mtime = paths.station_file().stat().st_mtime
    except OSError:
        mtime = None
    key = (str(paths.data_root()), mtime)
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
