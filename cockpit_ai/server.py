"""GÖKVATAN merkezi sunucusu — istasyonların ortak veri deposu.

Havalimanı iç ağında tek bir bilgisayarda çalışır; operasyon konsolları bu
sunucuya bağlanarak aynı hesapları, oturumları, güvenlik politikasını ve
kayıtları (denetim, görüşme, operasyon, vardiya devri) paylaşır.

Güvenlik:
  * Her istasyonun kendine ait anahtarı vardır (sunucuda yalnızca SHA-256 özeti
    tutulur). Çalınan / emekliye ayrılan istasyonun anahtarı tek başına iptal edilir.
  * Kayıtların hash zincirini sunucu hesaplar ve her kayda gönderen istasyonun
    adını ekler; istasyonlar zinciri bozamaz.
  * --cert/--key verilirse HTTPS (TLS) ile çalışır. Üretimde TLS kullanılmalıdır.
  * İstek gövdesi 2 MB ile sınırlıdır; belge ve kayıt adları sabit listeden seçilir.

Kullanım:
  python gokvatan_server.py --add-station OPS-01         # anahtar üretir (bir kez gösterilir)
  python gokvatan_server.py --import-local                # bu bilgisayardaki yerel verileri aktarır
  python gokvatan_server.py --host 0.0.0.0 --port 8790 [--cert sunucu.crt --key sunucu.key]
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import sqlite3
import ssl
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

from . import paths
from .store import DOCS, GENESIS, LOGS, LocalStore, chain

MAX_BODY = 2 * 1024 * 1024
DEFAULT_PORT = 8790


class ServerDB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS docs (name TEXT PRIMARY KEY, data TEXT NOT NULL, version INTEGER NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS logs (log TEXT NOT NULL, seq INTEGER NOT NULL, rec TEXT NOT NULL,"
                        " PRIMARY KEY (log, seq))")
        self.db.execute("CREATE TABLE IF NOT EXISTS stations (name TEXT PRIMARY KEY, key_hash TEXT NOT NULL,"
                        " created TEXT NOT NULL, last_seen TEXT)")
        self.lock = threading.RLock()

    # ------------------------------------------------------------ belgeler
    def get_doc(self, name: str) -> tuple[Optional[dict], int]:
        with self.lock:
            row = self.db.execute("SELECT data, version FROM docs WHERE name=?", (name,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else (None, 0)

    def put_doc(self, name: str, data: dict, version) -> int:
        with self.lock:
            _, cur = self.get_doc(name)
            if str(cur) != str(version or 0):
                raise ValueError("conflict")
            self.db.execute("INSERT INTO docs(name, data, version) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE "
                            "SET data=excluded.data, version=excluded.version",
                            (name, json.dumps(data, ensure_ascii=False), cur + 1))
            return cur + 1

    # ------------------------------------------------------------ kayıtlar
    def append(self, log: str, body: dict, station: str = "") -> dict:
        with self.lock:
            row = self.db.execute("SELECT seq, rec FROM logs WHERE log=? ORDER BY seq DESC LIMIT 1", (log,)).fetchone()
            seq, prev = (row[0], json.loads(row[1])["hash"]) if row else (0, GENESIS)
            if station and not (log == "sms" and body.get("actor") == "anonim"):   # anonim emniyet bildirimi
                body = dict(body, station=station)
            rec = chain(prev, body)
            self.db.execute("INSERT INTO logs(log, seq, rec) VALUES(?,?,?)",
                            (log, seq + 1, json.dumps(rec, ensure_ascii=False, default=str)))
            return rec

    def read(self, log: str, after: int = 0, limit: int = 5000) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT rec FROM logs WHERE log=? AND seq>? ORDER BY seq LIMIT ?",
                                   (log, after, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def count(self, log: str) -> int:
        return self.db.execute("SELECT COUNT(*) FROM logs WHERE log=?", (log,)).fetchone()[0]

    # ------------------------------------------------------------ istasyonlar
    def add_station(self, name: str) -> str:
        if not name or len(name) > 40 or not all(c.isalnum() or c in "-_." for c in name):
            raise ValueError("İstasyon adı 1–40 karakter, harf/rakam/-_. olmalı.")
        key = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO stations(name, key_hash, created) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE "
                        "SET key_hash=excluded.key_hash, created=excluded.created",
                        (name, hashlib.sha256(key.encode()).hexdigest(), datetime.now().isoformat(timespec="seconds")))
        return key

    def remove_station(self, name: str) -> bool:
        return self.db.execute("DELETE FROM stations WHERE name=?", (name,)).rowcount > 0

    def stations(self) -> list[tuple]:
        return self.db.execute("SELECT name, created, last_seen FROM stations ORDER BY name").fetchall()

    def station_for(self, key: str) -> Optional[str]:
        if not key:
            return None
        h = hashlib.sha256(key.encode()).hexdigest()
        with self.lock:
            rows = self.db.execute("SELECT name, key_hash FROM stations").fetchall()
        for name, kh in rows:
            if hmac.compare_digest(h, kh):
                with self.lock:
                    self.db.execute("UPDATE stations SET last_seen=? WHERE name=?",
                                    (datetime.now().isoformat(timespec="seconds"), name))
                return name
        return None

    def import_local(self, store: Optional[LocalStore] = None) -> dict:
        """Tek istasyonlu kurulumdan geçiş: yerel belgeleri ve kayıtları aktarır (boş sunucuya)."""
        store = store or LocalStore()
        out = {}
        for name in DOCS:
            data, _ = store.get(name)
            if data is not None and self.get_doc(name)[0] is None:
                self.put_doc(name, data, 0)
                out[name] = "aktarıldı"
        for log in LOGS:
            if self.count(log):
                continue
            rows = [r for r in store.read(log) if r.get("event") != "BOZUK_SATIR"]
            for r in rows:
                body = {k: v for k, v in r.items() if k not in ("prev", "hash")}
                self.append(log, body)
            if rows:
                out[log] = f"{len(rows)} kayıt"
        return out


class Handler(BaseHTTPRequestHandler):
    db: ServerDB = None  # type: ignore[assignment]
    server_version = "GOKVATAN-Server/4.3"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _station(self) -> Optional[str]:
        st = self.db.station_for(self.headers.get("X-Station-Key", ""))
        if st is None:
            self._send(401, {"error": "İstasyon anahtarı geçersiz"})
        return st

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self._send(413, {"error": "İstek çok büyük"})
            return None
        try:
            return json.loads(self.rfile.read(n).decode("utf-8") or "null")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"error": "Geçersiz JSON"})
            return None

    def _route(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        return parts if len(parts) == 3 and parts[0] == "v1" else parts

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/v1/health":
            return self._send(200, {"ok": True, "time": datetime.now().isoformat(timespec="seconds")})
        if self._station() is None:
            return
        p = self._route()
        if len(p) == 3 and p[1] == "doc" and p[2] in DOCS:
            data, ver = self.db.get_doc(p[2])
            return self._send(200, {"data": data, "version": ver})
        if len(p) == 3 and p[1] == "log" and p[2] in LOGS:
            q = parse_qs(url.query)
            try:
                after = max(0, int(q.get("after", ["0"])[0]))
            except ValueError:
                return self._send(400, {"error": "after"})
            return self._send(200, self.db.read(p[2], after))
        return self._send(404, {"error": "Bulunamadı"})

    def do_PUT(self):
        st = self._station()
        if st is None:
            return
        p = self._route()
        if not (len(p) == 3 and p[1] == "doc" and p[2] in DOCS):
            return self._send(404, {"error": "Bulunamadı"})
        body = self._body()
        if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
            return self._send(400, {"error": "data alanı gerekli"}) if body is not None else None
        try:
            ver = self.db.put_doc(p[2], body["data"], body.get("version") or 0)
        except ValueError:
            return self._send(409, {"error": "Belge başka bir istasyonda değiştirildi"})
        return self._send(200, {"version": ver})

    def do_POST(self):
        st = self._station()
        if st is None:
            return
        p = self._route()
        if not (len(p) == 3 and p[1] == "log" and p[2] in LOGS):
            return self._send(404, {"error": "Bulunamadı"})
        body = self._body()
        if not isinstance(body, dict):
            return self._send(400, {"error": "Kayıt nesne olmalı"}) if body is not None else None
        body = {k: v for k, v in body.items() if k not in ("prev", "hash", "station", "pending")}
        return self._send(200, self.db.append(p[2], body, st))


def make_server(host: str = "0.0.0.0", port: int = DEFAULT_PORT, db: Optional[ServerDB] = None,
                cert: str = "", key: str = "") -> ThreadingHTTPServer:
    db = db or ServerDB(paths.server_dir() / "gokvatan.db")
    srv = ThreadingHTTPServer((host, port), type("BoundHandler", (Handler,), {"db": db}))
    if cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key or None)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    return srv


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="GÖKVATAN merkezi sunucusu")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--db", help="Veritabanı dosyası (varsayılan: GOKVATAN/sunucu/gokvatan.db)")
    ap.add_argument("--cert", default="", help="TLS sertifikası (PEM)")
    ap.add_argument("--key", default="", help="TLS özel anahtarı (PEM)")
    ap.add_argument("--add-station", metavar="AD", help="İstasyon tanımla / anahtarını yenile")
    ap.add_argument("--remove-station", metavar="AD", help="İstasyon anahtarını iptal et")
    ap.add_argument("--list-stations", action="store_true")
    ap.add_argument("--import-local", action="store_true", help="Bu bilgisayardaki yerel verileri sunucuya aktar")
    a = ap.parse_args(argv)
    db = ServerDB(Path(a.db) if a.db else paths.server_dir() / "gokvatan.db")
    if a.add_station:
        key = db.add_station(a.add_station)
        print(f"İstasyon: {a.add_station}\nAnahtar : {key}\n\nBu anahtar yalnızca şimdi gösterilir. İstasyonda "
              "Dosya > İstasyon ve sunucu bağlantısı ekranına girin.")
        return
    if a.remove_station:
        print("İptal edildi." if db.remove_station(a.remove_station) else "İstasyon bulunamadı.")
        return
    if a.list_stations:
        for name, created, seen in db.stations():
            print(f"{name:<20} tanımlandı {created}   son bağlantı {seen or '—'}")
        return
    if a.import_local:
        res = db.import_local()
        print("\n".join(f"{k}: {v}" for k, v in res.items()) or "Aktarılacak veri yok (sunucu dolu veya yerel veri yok).")
        return
    srv = make_server(a.host, a.port, db, a.cert, a.key)
    scheme = "https" if a.cert else "http"
    print(f"GÖKVATAN sunucusu: {scheme}://{a.host}:{a.port}   ({len(db.stations())} istasyon tanımlı)")
    if not a.cert:
        print("UYARI: TLS kapalı. Üretimde --cert ve --key ile çalıştırın.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
