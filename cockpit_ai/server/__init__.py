"""GÖKVATAN merkezi sunucusu (FastAPI + PostgreSQL / SQLite).

  db.py     veritabanı katmanı ve sunucu içi depo (ServerStore)
  app.py    HTTP API v2: istasyon anahtarı, personel jetonu, giriş, oturum, hesap, belge, kayıt
  rules.py  sunucu tarafı yetki kuralları
  cli.py    komut satırı (gokvatan_server.py)
  updates.py istasyon güncellemesi: sunucunun kendi istasyon dosyaları (aynı sürüm) istasyonlara dağıtılır;
            istasyon yalnızca özeti farklı dosyaları alır. GOKVATAN_UPDATE=off ile kapatılır.

Sunucu bağımlılıkları yalnızca sunucu bilgisayarında gerekir: pip install -r requirements-server.txt
"""
from __future__ import annotations

import socket
import threading
import time

from .db import ServerDB, ServerStore


def main(argv=None) -> None:
    import os
    import sys

    from ..paths import utf8_stdio
    from .cli import main as _main
    utf8_stdio()
    try:
        _main(argv)
    except BrokenPipeError:            # çıktı erken kapanan bir boruya gidiyor (ör. `--verify | head`)
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)


class ServerThread:
    """Testler ve tek bilgisayarlı denemeler için: sunucuyu arka plan iş parçacığında çalıştırır."""

    def __init__(self, db: ServerDB, host: str = "127.0.0.1", port: int = 0, cert: str = "", key: str = "",
                 **app_kw):
        import uvicorn

        from .app import create_app
        self.db = db
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.port = self.sock.getsockname()[1]
        app_kw.setdefault("tls", bool(cert))
        cfg = uvicorn.Config(create_app(db, **app_kw), log_level="warning", ssl_certfile=cert or None, ssl_keyfile=key or None,
                             server_header=False)
        self.server = uvicorn.Server(cfg)
        self.url = f"{'https' if cert else 'http'}://{host}:{self.port}"
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)

    def start(self) -> "ServerThread":
        self.thread.start()
        end = time.time() + 10
        while not self.server.started and time.time() < end:
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
        try:
            self.sock.close()
        except OSError:
            pass


__all__ = ["ServerDB", "ServerStore", "ServerThread", "main"]
