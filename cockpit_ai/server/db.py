"""Sunucu veritabanı katmanı: PostgreSQL (üretim) veya SQLite (tek makine, deneme).

Tablolar:
  gv_meta       şema sürümü
  gv_docs       belgeler (hesaplar, oturumlar, politika, bildirim kuralları); sürüm numaralı
  gv_logs       hash zincirli kayıtlar; her kaydın JSON metni hash'iyle birlikte saklanır
  gv_log_heads  her kaydın son sıra no ve özeti (ekleme sırasında satır kilidiyle sıralanır)
  gv_stations   istasyon anahtarları (yalnızca SHA-256 özeti)
  gv_tokens     kullanıcı jetonları (yalnızca SHA-256 özeti), istasyona ve oturuma bağlı

Kayıt ekleme bir işlem (transaction) içinde yapılır: zincir başı satırı kilitlenir (PostgreSQL'de
SELECT … FOR UPDATE), yeni kayıt önceki özetle zincirlenir, baş güncellenir. Birden fazla sunucu
süreci aynı veritabanına yazsa da zincir bozulmaz.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

from sqlalchemy import (Column, Float, Integer, MetaData, String, Table, Text, create_engine, delete, event,
                        func, insert, select, update)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .. import paths
from ..store import DOCS, GENESIS, LOGS, LocalStore, _Base, Conflict, chain, verify_rows

SCHEMA_VERSION = 1
TOKEN_SPOOL_DAYS = 7          # çevrimdışı kuyruktan gelen kayıtta oturum bu süre içinde aranır

md = MetaData()
t_meta = Table("gv_meta", md,
               Column("key", String(40), primary_key=True),
               Column("value", Text, nullable=False))
t_docs = Table("gv_docs", md,
               Column("name", String(40), primary_key=True),
               Column("data", Text, nullable=False),
               Column("version", Integer, nullable=False),
               Column("updated", String(32)),
               Column("updated_by", String(40)))
t_logs = Table("gv_logs", md,
               Column("log", String(20), primary_key=True),
               Column("seq", Integer, primary_key=True, autoincrement=False),
               Column("ts", String(32)),
               Column("event", String(80)),
               Column("actor", String(40), index=True),
               Column("by_user", String(40), index=True),
               Column("station", String(40)),
               Column("rec", Text, nullable=False))
t_heads = Table("gv_log_heads", md,
                Column("log", String(20), primary_key=True),
                Column("seq", Integer, nullable=False),
                Column("hash", String(64), nullable=False))
t_stations = Table("gv_stations", md,
                   Column("name", String(40), primary_key=True),
                   Column("key_hash", String(64), nullable=False, unique=True),
                   Column("created", String(32)),
                   Column("last_seen", String(32)),
                   Column("note", String(200)))
t_tokens = Table("gv_tokens", md,
                 Column("token_hash", String(64), primary_key=True),
                 Column("staff_id", String(40), nullable=False, index=True),
                 Column("station", String(40), nullable=False),
                 Column("sid", String(16), index=True),
                 Column("created", Float, nullable=False),
                 Column("last_seen", Float, nullable=False),
                 Column("closed", Float),
                 Column("reason", String(40)))


class DocConflict(Exception):
    pass


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize_url(target: Union[str, Path]) -> str:
    """Dosya yolu → SQLite; postgresql:// → psycopg 3 sürücüsü."""
    s = str(target)
    if "://" not in s:
        p = Path(s).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{p}"
    if s.startswith("postgresql://") or s.startswith("postgres://"):
        return "postgresql+psycopg://" + s.split("://", 1)[1]
    return s


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _rec):           # pragma: no cover - sürücü bağlantısı
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=FULL")
            cur.close()
        return eng
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)


def describe_url(url: str) -> str:
    """Parolasız gösterim (komut satırı ve sağlık ekranı için)."""
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        cred, host = rest.rsplit("@", 1)
        return f"{scheme}://{cred.split(':', 1)[0]}:***@{host}"
    return url


class ServerDB:
    def __init__(self, target: Union[str, Path, None] = None):
        self.url = normalize_url(target or (paths.server_dir() / "gokvatan.db"))
        self.engine = make_engine(self.url)
        self.backend = "postgresql" if self.url.startswith("postgresql") else "sqlite"
        self._wlock = threading.RLock()       # aynı süreçteki yazmaları sıraya koyar (SQLite tek yazıcı)
        md.create_all(self.engine)
        with self.engine.begin() as c:
            if c.execute(select(t_meta.c.value).where(t_meta.c.key == "schema")).first() is None:
                c.execute(insert(t_meta).values(key="schema", value=str(SCHEMA_VERSION)))
        for log in LOGS:
            self._ensure_head(log)

    def has_v4_data(self) -> bool:
        """Aynı SQLite dosyasında aktarılmamış 4.x sunucu tabloları var mı?"""
        if self.backend != "sqlite":
            return False
        from sqlalchemy import inspect
        names = set(inspect(self.engine).get_table_names())
        return {"docs", "logs", "stations"} <= names and self.get_doc("accounts")[0] is None

    def describe(self) -> str:
        return describe_url(self.url)

    def ping(self) -> bool:
        """Veritabanı yanıt veriyor mu (sağlık denetimi)."""
        try:
            with self.engine.connect() as c:
                c.execute(select(1)).scalar()
            return True
        except Exception:
            return False

    def get_meta(self, key: str) -> Optional[str]:
        with self.engine.connect() as c:
            return c.execute(select(t_meta.c.value).where(t_meta.c.key == key)).scalar()

    def set_meta(self, key: str, value: str) -> None:
        with self._wlock, self.engine.begin() as c:
            if c.execute(update(t_meta).where(t_meta.c.key == key).values(value=value)).rowcount == 0:
                c.execute(insert(t_meta).values(key=key, value=value))

    def close(self) -> None:
        self.engine.dispose()

    def reset(self) -> None:
        """Yalnızca testler için: tüm verileri siler."""
        with self.engine.begin() as c:
            for t in (t_logs, t_heads, t_docs, t_stations, t_tokens):
                c.execute(delete(t))
            c.execute(delete(t_meta).where(t_meta.c.key != "schema"))
        for log in LOGS:
            self._ensure_head(log)

    # ------------------------------------------------------------ belgeler
    def get_doc(self, name: str) -> tuple[Optional[dict], int]:
        with self.engine.connect() as c:
            row = c.execute(select(t_docs.c.data, t_docs.c.version).where(t_docs.c.name == name)).first()
        return (json.loads(row[0]), int(row[1])) if row else (None, 0)

    def put_doc(self, name: str, data: dict, version, by: str = "") -> int:
        try:
            ver = int(version or 0)
        except (TypeError, ValueError):
            raise DocConflict(name) from None
        text = json.dumps(data, ensure_ascii=False)
        with self._wlock:
            try:
                with self.engine.begin() as c:
                    if ver == 0:
                        c.execute(insert(t_docs).values(name=name, data=text, version=1, updated=_now_iso(),
                                                        updated_by=by))
                        return 1
                    n = c.execute(update(t_docs).where(t_docs.c.name == name, t_docs.c.version == ver)
                                  .values(data=text, version=ver + 1, updated=_now_iso(), updated_by=by)).rowcount
                    if n != 1:
                        raise DocConflict(name)
                    return ver + 1
            except IntegrityError:
                raise DocConflict(name) from None

    # ------------------------------------------------------------ kayıtlar
    def _ensure_head(self, log: str) -> None:
        try:
            with self.engine.begin() as c:
                if c.execute(select(t_heads.c.seq).where(t_heads.c.log == log)).first() is None:
                    c.execute(insert(t_heads).values(log=log, seq=0, hash=GENESIS))
        except IntegrityError:          # başka süreç aynı anda oluşturdu
            pass

    def append(self, log: str, body: dict) -> dict:
        """Kaydı zincire ekler. body içindeki prev / hash yok sayılır; zinciri sunucu hesaplar."""
        body = {k: v for k, v in body.items() if k not in ("prev", "hash", "pending")}
        body = json.loads(json.dumps(body, ensure_ascii=False, default=str))      # JSON'a dönüşebilir olsun
        with self._wlock:
            for _ in range(5):
                try:
                    with self.engine.begin() as c:
                        row = c.execute(select(t_heads.c.seq, t_heads.c.hash).where(t_heads.c.log == log)
                                        .with_for_update()).first()
                        if row is None:
                            raise LookupError(log)
                        seq, prev = int(row[0]), row[1]
                        rec = chain(prev, body)
                        c.execute(insert(t_logs).values(
                            log=log, seq=seq + 1, ts=str(rec.get("ts") or rec.get("timestamp") or "")[:32],
                            event=str(rec.get("event") or rec.get("action") or "")[:80],
                            actor=str(rec.get("actor") or "")[:40], by_user=str(rec.get("by") or "")[:40],
                            station=str(rec.get("station") or "")[:40],
                            rec=json.dumps(rec, ensure_ascii=False)))
                        c.execute(update(t_heads).where(t_heads.c.log == log).values(seq=seq + 1, hash=rec["hash"]))
                        return rec
                except LookupError:
                    self._ensure_head(log)
                except IntegrityError:
                    time.sleep(0.01)
        raise RuntimeError(f"'{log}' kaydına yazılamadı (eşzamanlı yazma).")

    def read(self, log: str, after: int = 0, limit: Optional[int] = 5000,
             own: Optional[str] = None) -> tuple[list[dict], int]:
        """(kayıtlar, imleç). own verilirse yalnızca o personelin (actor veya by) kayıtları döner;
        imleç yine de zincir başına ilerler, böylece istemci bir sonraki sorguda yalnızca yenilere bakar."""
        after = max(0, int(after))
        with self.engine.connect() as c:
            head = int(c.execute(select(t_heads.c.seq).where(t_heads.c.log == log)).scalar() or 0)
            q = select(t_logs.c.seq, t_logs.c.rec).where(t_logs.c.log == log, t_logs.c.seq > after,
                                                         t_logs.c.seq <= head)
            if own is not None:
                q = q.where((t_logs.c.actor == own) | (t_logs.c.by_user == own))
            q = q.order_by(t_logs.c.seq)
            if limit:
                q = q.limit(limit)
            rows = c.execute(q).fetchall()
        nxt = int(rows[-1][0]) if (limit and len(rows) == limit) else max(head, after)
        return [json.loads(r[1]) for r in rows], nxt

    def all_rows(self, log: str) -> list[dict]:
        return self.read(log, 0, None)[0]

    def count(self, log: str) -> int:
        with self.engine.connect() as c:
            return int(c.execute(select(func.count()).select_from(t_logs).where(t_logs.c.log == log)).scalar() or 0)

    def verify(self, log: str) -> tuple[bool, Optional[int], int]:
        """Zinciri baştan sona doğrular; ayrıca zincir başının son kayıtla uyuştuğunu denetler."""
        rows = self.all_rows(log)
        ok, bad, total = verify_rows(rows)
        if ok:
            with self.engine.connect() as c:
                head = c.execute(select(t_heads.c.seq, t_heads.c.hash).where(t_heads.c.log == log)).first()
            last = rows[-1]["hash"] if rows else GENESIS
            if head is not None and (int(head[0]) != len(rows) or head[1] != last):
                return False, len(rows) + 1 if int(head[0]) > len(rows) else len(rows), total   # sondan silinmiş
        return ok, bad, total

    # ------------------------------------------------------------ istasyonlar
    def add_station(self, name: str, note: str = "") -> str:
        if not name or len(name) > 40 or not all(c.isalnum() or c in "-_." for c in name):
            raise ValueError("İstasyon adı 1–40 karakter, harf/rakam/-_. olmalı.")
        key = secrets.token_urlsafe(32)
        with self._wlock, self.engine.begin() as c:
            c.execute(delete(t_stations).where(t_stations.c.name == name))
            c.execute(insert(t_stations).values(name=name, key_hash=_sha(key), created=_now_iso(), note=note[:200]))
        return key

    def remove_station(self, name: str) -> bool:
        with self._wlock, self.engine.begin() as c:
            n = c.execute(delete(t_stations).where(t_stations.c.name == name)).rowcount
            c.execute(update(t_tokens).where(t_tokens.c.station == name, t_tokens.c.closed.is_(None))
                      .values(closed=time.time(), reason="station_removed"))
        return n > 0

    def stations(self) -> list[tuple]:
        with self.engine.connect() as c:
            return [tuple(r) for r in c.execute(select(t_stations.c.name, t_stations.c.created, t_stations.c.last_seen)
                                                .order_by(t_stations.c.name)).fetchall()]

    def station_for(self, key: str) -> Optional[str]:
        if not key or len(key) > 200:
            return None
        h = _sha(key)
        with self.engine.connect() as c:
            row = c.execute(select(t_stations.c.name, t_stations.c.last_seen).where(t_stations.c.key_hash == h)).first()
        if row is None:
            return None
        now = _now_iso()
        if (row[1] or "")[:16] != now[:16]:        # dakikada bir güncelle (her istekte yazma yapma)
            with self._wlock, self.engine.begin() as c:
                c.execute(update(t_stations).where(t_stations.c.name == row[0]).values(last_seen=now))
        return row[0]

    # ------------------------------------------------------------ jetonlar
    def create_token(self, staff_id: str, station: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._wlock, self.engine.begin() as c:
            c.execute(insert(t_tokens).values(token_hash=_sha(token), staff_id=staff_id, station=station,
                                              created=now, last_seen=now))
        return token

    def token(self, token: str) -> Optional[dict]:
        if not token or len(token) > 200:
            return None
        with self.engine.connect() as c:
            row = c.execute(select(t_tokens).where(t_tokens.c.token_hash == _sha(token))).first()
        return dict(row._mapping) if row else None

    def bind_token(self, token: str, sid: str) -> None:
        with self._wlock, self.engine.begin() as c:
            c.execute(update(t_tokens).where(t_tokens.c.token_hash == _sha(token)).values(sid=sid))

    def touch_token(self, token: str) -> None:
        with self._wlock, self.engine.begin() as c:
            c.execute(update(t_tokens).where(t_tokens.c.token_hash == _sha(token)).values(last_seen=time.time()))

    def close_token(self, token: str, reason: str) -> None:
        with self._wlock, self.engine.begin() as c:
            c.execute(update(t_tokens).where(t_tokens.c.token_hash == _sha(token), t_tokens.c.closed.is_(None))
                      .values(closed=time.time(), reason=reason[:40]))

    def close_tokens(self, *, sid: Optional[str] = None, staff_id: Optional[str] = None, reason: str) -> int:
        q = update(t_tokens).where(t_tokens.c.closed.is_(None))
        if sid is not None:
            q = q.where(t_tokens.c.sid == sid)
        if staff_id is not None:
            q = q.where(t_tokens.c.staff_id == staff_id)
        with self._wlock, self.engine.begin() as c:
            return c.execute(q.values(closed=time.time(), reason=reason[:40])).rowcount

    def session_known(self, sid: str, staff_id: str, station: str) -> bool:
        """Çevrimdışı kuyruktan gelen kayıt: bu oturum bu istasyonda bu personele ait miydi?"""
        if not sid:
            return False
        limit = time.time() - TOKEN_SPOOL_DAYS * 86400
        with self.engine.connect() as c:
            return c.execute(select(t_tokens.c.token_hash).where(
                t_tokens.c.sid == sid, t_tokens.c.staff_id == staff_id, t_tokens.c.station == station,
                t_tokens.c.created >= limit)).first() is not None

    # ------------------------------------------------------------ geçiş
    def import_local(self, store: Optional[LocalStore] = None) -> dict:
        """Tek istasyonlu kurulumdan geçiş: yerel belgeleri ve kayıtları (boş) sunucuya aktarır.
        Kayıtlar yeniden zincirlenir; özgün zincirin bütünlüğü aktarmadan önce denetlenir."""
        store = store or LocalStore()
        out = {}
        for name in DOCS:
            data, _ = store.get(name)
            if data is not None and self.get_doc(name)[0] is None and name != "sessions":
                self.put_doc(name, data, 0, by="import")
                out[name] = "aktarıldı"
        for log in LOGS:
            if self.count(log):
                continue
            rows = [r for r in store.read(log) if r.get("event") != "BOZUK_SATIR"]
            if not rows:
                continue
            ok, bad, _n = verify_rows(rows)
            for r in rows:
                body = {k: v for k, v in r.items() if k not in ("prev", "hash")}
                body.setdefault("imported", True)
                self.append(log, body)
            out[log] = f"{len(rows)} kayıt" + ("" if ok else f" (özgün zincir {bad}. kayıtta bozuk)")
        return out

    def import_v4(self, path: Union[str, Path]) -> dict:
        """4.x sunucusundan geçiş: belgeler, kayıtlar ve istasyonlar (anahtarlar değişmez; özetleri aynıdır).
        Yalnızca boş belge / kayıt / istasyon adı aktarılır; açık oturumlar aktarılmaz."""
        src = _V4Reader(path)
        try:
            out = self.import_local(src)                     # type: ignore[arg-type]
            have = {s[0] for s in self.stations()}
            moved = []
            with self._wlock, self.engine.begin() as c:
                for name, key_hash, created in src.stations():
                    if name in have:
                        continue
                    c.execute(insert(t_stations).values(name=name, key_hash=key_hash, created=created,
                                                        note="4.x sunucusundan aktarıldı"))
                    moved.append(name)
            if moved:
                out["istasyonlar"] = ", ".join(moved)
        finally:
            src.close()
        return out


class _V4Reader:
    """4.x sunucusunun SQLite veritabanını (docs / logs / stations tabloları) yalnızca okur."""

    def __init__(self, path: Union[str, Path]):
        import sqlite3
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"Dosya bulunamadı: {path}")
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        names = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"docs", "logs", "stations"} <= names:
            self.con.close()
            raise ValueError("Bu dosya bir 4.x GÖKVATAN sunucu veritabanı değil.")

    def get(self, name: str):
        row = self.con.execute("SELECT data, version FROM docs WHERE name=?", (name,)).fetchone()
        return (json.loads(row[0]), str(row[1])) if row else (None, "0")

    def read(self, log: str) -> list[dict]:
        return [json.loads(r[0]) for r in self.con.execute("SELECT rec FROM logs WHERE log=? ORDER BY seq", (log,))]

    def stations(self) -> list[tuple[str, str, str]]:
        return [tuple(r) for r in self.con.execute("SELECT name, key_hash, created FROM stations ORDER BY name")]

    def close(self) -> None:
        self.con.close()


class ServerStore(_Base):
    """Sunucu içinde alan mantığının (hesap, oturum, politika, bildirim) kullandığı depo.
    İstemcideki LocalStore / RemoteStore ile aynı arayüz; veriler veritabanında."""

    mode = "db"

    def __init__(self, db: ServerDB, station: str = "", user: str = ""):
        self.db = db
        self.station = station
        self.user = user

    def get(self, name: str) -> tuple[Optional[dict], str]:
        data, ver = self.db.get_doc(name)
        return data, str(ver)

    def put(self, name: str, data: dict, ver: str) -> str:
        try:
            return str(self.db.put_doc(name, data, ver, by=self.user or self.station))
        except DocConflict:
            raise Conflict(name) from None

    def append(self, log: str, body: dict) -> dict:
        anonymous = log in ("sms", "notify") and body.get("actor") == "anonim"
        if not anonymous:
            if self.station:
                body = dict(body, station=self.station)
            if self.user and "by" not in body:
                body = dict(body, by=self.user)
        return self.db.append(log, body)

    def read(self, log: str) -> list[dict]:
        return self.db.all_rows(log)

    def status(self) -> dict:
        return {"mode": self.mode, "online": True, "pending": 0, "url": self.db.describe(), "error": "",
                "denied": False}
