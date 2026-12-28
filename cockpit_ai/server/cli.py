"""GÖKVATAN merkezi sunucusu — komut satırı.

Kullanım:
  python gokvatan_server.py                                     # SQLite: GOKVATAN/sunucu/gokvatan.db
  python gokvatan_server.py --db postgresql://kullanici:parola@db-sunucu:5432/gokvatan
  python gokvatan_server.py --cert sunucu.crt --key sunucu.key  # HTTPS (üretimde zorunlu)

  python gokvatan_server.py --add-station OPS-01         # istasyon anahtarı üretir (bir kez gösterilir)
  python gokvatan_server.py --remove-station OPS-01      # anahtarı iptal eder, açık jetonları kapatır
  python gokvatan_server.py --list-stations
  python gokvatan_server.py --create-admin 1001 --name "Ad Soyad"   # ilk sistem yöneticisi (PIN sorulur)
  python gokvatan_server.py --import-local               # bu bilgisayardaki yerel verileri aktarır
  python gokvatan_server.py --import-v4 eski/gokvatan.db # 4.x sunucusunun verilerini aktarır
  python gokvatan_server.py --verify                     # tüm kayıt zincirlerini doğrular
  python gokvatan_server.py --backup yedek.zip           # tutarlı yedek (sunucu çalışırken alınabilir)
  python gokvatan_server.py --check-backup yedek.zip     # yedeği geri yüklemeden denetler
  python gokvatan_server.py --db <yeni> --restore yedek.zip   # boş veritabanına geri yükler

Veritabanı adresi GOKVATAN_DB_URL ortam değişkeniyle de verilebilir (parola komut satırında görünmesin).
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from typing import Optional

from ..store import LOGS
from .db import ServerDB


def open_db(arg: Optional[str]) -> ServerDB:
    return ServerDB(arg or os.environ.get("GOKVATAN_DB_URL") or None)


def run(db: ServerDB, host: str, port: int, cert: str = "", key: str = "", api_docs: bool = False) -> None:
    import uvicorn

    from ..policy import set_process_station
    from ..store import set_process_store
    from .app import SERVER_STATION, create_app, system_event
    from .db import ServerStore
    set_process_store(ServerStore(db, SERVER_STATION))       # sunucu süreci hiçbir zaman istasyon ayarını kullanmaz
    set_process_station(SERVER_STATION)
    from .clientcheck import ClientPolicy
    try:
        clients = ClientPolicy.from_env()
    except ValueError as ex:
        sys.exit(f"HATA: {ex}")
    app = create_app(db, api_docs=api_docs, escalation_interval=60, clients=clients, tls=bool(cert))
    print(f"İstemci denetimi: {clients.describe()}")
    print(f"İstasyon güncellemesi: {app.state.updates.summary()}")
    system_event(db, "SERVER_START", {"db": db.backend, "tls": bool(cert), "port": port,
                                      "client_check": clients.mode, "min_client": clients.min_version})
    try:
        uvicorn.run(app, host=host, port=port, ssl_certfile=cert or None, ssl_keyfile=key or None,
                    log_level="info", server_header=False, proxy_headers=False)
    finally:
        system_event(db, "SERVER_STOP", {})


def healthcheck(port: int, tls: bool) -> int:
    """Yalnızca 127.0.0.1 üzerindeki kendi sunucusunu yoklar. Sertifika sunucu adına düzenlendiği için bu yerel
    yoklamada ad / zincir doğrulaması yapılmaz; dış istemciler her zaman doğrulamalı bağlanır."""
    import json
    import ssl
    import urllib.request
    url = f"{'https' if tls else 'http'}://127.0.0.1:{port}/v2/health"
    ctx = None
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(url, timeout=5, context=ctx) as r:
            ok = bool(json.loads(r.read().decode("utf-8")).get("ok"))
    except Exception as ex:
        print(f"Sağlıksız: {ex}")
        return 1
    print("Sağlıklı" if ok else "Sağlıksız")
    return 0 if ok else 1


def read_pin_line(stream) -> str:
    """Standart girdiden PIN satırı. Kabuklar boruya farklı kodlamalarla yazar (Windows PowerShell UTF-8 BOM'u
    veya UTF-16 gönderebilir); yalnızca rakamlar alınır."""
    raw = stream.readline(256)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", errors="ignore")
    else:
        text = raw.decode("utf-8-sig", errors="ignore")
    return "".join(c for c in text if c.isdigit() and c.isascii())


def load_env_file(path: str) -> int:
    """KEY=DEĞER satırlarını ortam değişkeni olarak yükler (# açıklama, boş satır ve tırnaklar desteklenir).
    Ortamda zaten tanımlı değişkenler korunur. Windows hizmeti gibi ortam değişkeninin kayıt defterinde
    okunabilir kalacağı durumlarda parolalar bu dosyada, yalnızca hizmet hesabının okuyabileceği izinlerle tutulur."""
    n = 0
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v
                n += 1
    return n


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    env_file = os.environ.get("GOKVATAN_ENV_FILE", "")
    if "--env-file" in argv:                  # varsayılanlar ortamdan okunduğu için ayrıştırmadan önce yüklenir
        i = argv.index("--env-file")
        if i + 1 >= len(argv):
            sys.exit("HATA: --env-file bir dosya yolu ister.")
        env_file = argv[i + 1]
        del argv[i:i + 2]
    if env_file:
        try:
            load_env_file(env_file)
        except OSError as ex:
            sys.exit(f"HATA: Ayar dosyası okunamadı: {ex}")
    ap = argparse.ArgumentParser(description="GÖKVATAN merkezi sunucusu",
                                 epilog="--env-file DOSYA: ayarları KEY=DEĞER dosyasından yükler (GOKVATAN_ENV_FILE).")
    ap.add_argument("--host", default=os.environ.get("GOKVATAN_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("GOKVATAN_PORT", "8790")))
    ap.add_argument("--db", help="Veritabanı: dosya yolu (SQLite) veya postgresql://… (varsayılan GOKVATAN_DB_URL)")
    ap.add_argument("--cert", default=os.environ.get("GOKVATAN_TLS_CERT", ""), help="TLS sertifikası (PEM)")
    ap.add_argument("--key", default=os.environ.get("GOKVATAN_TLS_KEY", ""), help="TLS özel anahtarı (PEM)")
    ap.add_argument("--api-docs", action="store_true", help="API belgesini /v2/docs adresinde yayınla")
    ap.add_argument("--add-station", metavar="AD", help="İstasyon tanımla / anahtarını yenile")
    ap.add_argument("--remove-station", metavar="AD", help="İstasyon anahtarını iptal et")
    ap.add_argument("--list-stations", action="store_true")
    ap.add_argument("--create-admin", metavar="SICIL", help="İlk sistem yöneticisini tanımla")
    ap.add_argument("--name", default="", help="--create-admin için ad soyad")
    ap.add_argument("--import-local", action="store_true", help="Bu bilgisayardaki yerel verileri sunucuya aktar")
    ap.add_argument("--import-v4", metavar="YOL", help="4.x sunucusunun SQLite veritabanını aktar")
    ap.add_argument("--verify", action="store_true", help="Tüm kayıt zincirlerini doğrula")
    ap.add_argument("--backup", metavar="DOSYA", help="Yedek al (zip)")
    ap.add_argument("--check-backup", metavar="DOSYA", help="Yedeği geri yüklemeden denetle")
    ap.add_argument("--restore", metavar="DOSYA", help="Yedeği boş veritabanına geri yükle")
    ap.add_argument("--pin-stdin", action="store_true",
                    help="--create-admin ile: PIN'i sormak yerine standart girdinin ilk satırından oku (otomatik kurulum)")
    ap.add_argument("--status", action="store_true",
                    help="Sunucu durumu: veritabanı, kayıt zincirleri, istasyonlar, oturumlar, son yedek, güvenlik olayları")
    ap.add_argument("--healthcheck", action="store_true",
                    help="Bu bilgisayarda çalışan sunucuyu yokla (konteyner / hizmet sağlık denetimi; çıkış kodu 0 = sağlıklı)")
    a = ap.parse_args(argv)
    if a.healthcheck:
        sys.exit(healthcheck(a.port, bool(a.cert)))
    db = open_db(a.db)

    if a.add_station:
        key = db.add_station(a.add_station)
        print(f"İstasyon: {a.add_station}\nAnahtar : {key}\n\nBu anahtar yalnızca şimdi gösterilir. İstasyonda "
              "Dosya > İstasyon ve sunucu bağlantısı ekranına girin.")
        return
    if a.remove_station:
        print("İptal edildi; istasyonun açık oturumları kapatıldı." if db.remove_station(a.remove_station)
              else "İstasyon bulunamadı.")
        return
    if a.list_stations:
        rows = db.stations()
        for name, created, seen in rows:
            print(f"{name:<20} tanımlandı {created}   son bağlantı {seen or '—'}")
        if not rows:
            print("Tanımlı istasyon yok.")
        return
    if a.create_admin:
        from ..accounts import AccountError, AccountStore
        from ..policy import station_context
        from ..store import use_store
        from .db import ServerStore
        name = a.name.strip() or input("Ad soyad: ").strip()
        if a.pin_stdin:                       # otomatik kurulum: PIN standart girdinin ilk satırından
            pin = read_pin_line(sys.stdin.buffer)
        else:
            pin = getpass.getpass("PIN (6-12 hane): ")
            if pin != getpass.getpass("PIN (tekrar): "):
                sys.exit("PIN'ler eşleşmiyor.")
        with use_store(ServerStore(db, "SUNUCU")), station_context("SUNUCU"):
            store = AccountStore()
            if not store.empty:
                sys.exit("Sunucuda hesap tanımlı. Yeni hesapları yönetim panelinden oluşturun.")
            try:
                store.create(a.create_admin, name, "admin", pin, by="cli-first-run")
            except AccountError as ex:
                sys.exit(str(ex))
        print(f"Sistem yöneticisi tanımlandı: {a.create_admin} {name}")
        return
    if a.import_local:
        res = db.import_local()
        print("\n".join(f"{k}: {v}" for k, v in res.items()) or "Aktarılacak veri yok (sunucu dolu veya yerel veri yok).")
        return
    if a.import_v4:
        try:
            res = db.import_v4(a.import_v4)
        except (OSError, ValueError) as ex:
            sys.exit(str(ex))
        print("\n".join(f"{k}: {v}" for k, v in res.items()) or "Aktarılacak veri yok (sunucu dolu veya kaynak boş).")
        return
    if a.status:
        from .status import collect, render
        st = collect(db, verify=True)
        print(render(st))
        sys.exit(1 if st["warnings"] and not st["db"]["ok"] else 0)
    if a.backup or a.check_backup or a.restore:
        from .backup import BackupError, check_file, create_backup, describe, restore_backup
        try:
            if a.backup:
                print(describe(create_backup(db, a.backup)))
                print(f"\nYedek yazıldı: {a.backup}\nDosya PIN özetleri içerir; şifreli ortamda saklayın.")
            elif a.check_backup:
                print(check_file(a.check_backup))
                print("\nYedek bütün: dosya özetleri ve kayıt zincirleri doğrulandı.")
            else:
                print(describe(restore_backup(db, a.restore)))
                print(f"\nGeri yüklendi: {db.describe()}\nPersonel yeniden giriş yapar; istasyon anahtarları "
                      "değişmez. E-posta sunucusu ayarını (config klasörü) ayrıca taşıyın.")
                from .app import system_event
                system_event(db, "SERVER_RESTORE", {"source": str(a.restore)[-120:]})
        except BackupError as ex:
            sys.exit(f"HATA: {ex}")
        return
    if a.verify:
        bad = 0
        for log in LOGS:
            ok, first, total = db.verify(log)
            bad += not ok
            print(f"{log:<10} {total:>7} kayıt   " + ("BÜTÜN" if ok else f"BOZUK — ilk bozuk kayıt {first}"))
        sys.exit(1 if bad else 0)

    print(f"GÖKVATAN sunucusu   veritabanı: {db.describe()}   istasyon: {len(db.stations())}")
    if db.has_v4_data():
        print("BİLGİ: Bu veritabanı dosyasında 4.x sunucusunun verileri var. Aktarmak için sunucuyu durdurup\n"
              f"      python gokvatan_server.py --db \"{db.url.split('///', 1)[-1]}\" --import-v4 \"{db.url.split('///', 1)[-1]}\"")
    if not a.cert:
        print("UYARI: TLS kapalı. Üretimde --cert ve --key ile çalıştırın (PIN'ler ağda şifresiz gider).")
    run(db, a.host, a.port, a.cert, a.key, a.api_docs)
