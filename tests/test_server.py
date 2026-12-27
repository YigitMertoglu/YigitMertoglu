"""Merkezi sunucu (API v2): sunucu tarafı kimlik doğrulama, oturum, yetki, kayıt sahipliği, çevrimdışı çalışma.

Varsayılan veritabanı SQLite'tır. GOKVATAN_TEST_PG ortam değişkeni bir PostgreSQL adresi verirse
(ör. postgresql://kullanici:parola@127.0.0.1:5432/gokvatan_test) aynı testler PostgreSQL ile de çalışır.
"""
import json
import os
import threading
import time

import pytest

from cockpit_ai import store as st
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.policy import SecurityPolicy
from cockpit_ai.server import ServerDB, ServerThread
from cockpit_ai.sessions import SessionRegistry
from cockpit_ai.store import (Forbidden, LocalStore, LoginRequired, Offline, Rejected, RemoteStore, SessionLost,
                              verify_rows)

PG = os.environ.get("GOKVATAN_TEST_PG", "")
BACKENDS = ["sqlite"] + (["postgresql"] if PG else [])

ADMIN = ("1001", "Ayşe Yılmaz", "admin", "482915")
ATC = ("2201", "Mert Kaya", "atc", "602915")
CYBER = ("4401", "Deniz Ak", "cybersecurity", "739164")
GROUND = ("5501", "Ece Tan", "ground", "284719")


@pytest.fixture(params=BACKENDS)
def server(request, tmp_path):
    db = ServerDB(PG if request.param == "postgresql" else tmp_path / "srv" / "gokvatan.db")
    if request.param == "postgresql":
        db.reset()
    srv = ServerThread(db).start()
    yield db, srv.url
    srv.stop()
    db.close()


def _station(tmp_path, db, url, name) -> RemoteStore:
    return RemoteStore(url, db.add_station(name), cache_dir=tmp_path / f"cache-{name}")


def _setup(tmp_path, db, url, *people):
    """İlk yöneticiyi kurar ve verilen personeli oluşturur; (istasyon deposu, hesap deposu) döndürür."""
    rs = _station(tmp_path, db, url, "OPS-01")
    acc = AccountStore(store=rs)
    assert acc.empty
    acc.create(ADMIN[0], ADMIN[1], "admin", ADMIN[3], by="first-run")
    acc.authenticate(ADMIN[0], ADMIN[3])
    for sid, name, role, pin in people:
        acc.create(sid, name, role, pin, by=ADMIN[0], must_change_pin=False)
    return rs, acc


def _login(tmp_path, db, url, station, who) -> tuple[RemoteStore, AccountStore]:
    rs = _station(tmp_path, db, url, station)
    acc = AccountStore(store=rs)
    acc.authenticate(who[0], who[3])
    return rs, acc


# ================================================================= temel
def test_health_and_bad_station_key(server, tmp_path):
    db, url = server
    rs = RemoteStore(url, "yanlis", cache_dir=tmp_path / "c")
    assert rs.ping()                                  # sağlık kontrolü anahtarsız
    acc = AccountStore(store=rs)
    assert acc.unavailable and not acc.empty and rs.status()["denied"]
    with pytest.raises(AccountError):
        acc.authenticate("1001", "482915")
    assert rs.append("audit", {"actor": "system", "event": "X"})["pending"]   # kayıt kaybolmaz, kuyrukta bekler
    assert db.count("audit") == 0


def test_bootstrap_login_and_sanitized_accounts(server, tmp_path):
    db, url = server
    rs, acc = _setup(tmp_path, db, url, ATC)
    with pytest.raises(AccountError):                 # ikinci ilk kurulum yapılamaz
        AccountStore(store=_station(tmp_path, db, url, "OPS-02")).create("9", "X", "admin", "739164", by="first-run")
    assert rs.token and rs.staff == ADMIN[0]
    assert set(acc.accounts) == {ADMIN[0], ATC[0]}
    assert all(a.pin_hash == "" and a.salt == "" for a in acc.accounts.values())   # PIN özeti istemciye gelmez
    cache = (rs.cache / "docs" / "accounts.json").read_text("utf-8")
    assert "pin_hash" not in cache and "salt" not in cache
    rows = db.all_rows("audit")
    ok = [r for r in rows if r["event"] == "LOGIN_OK"]
    assert ok and ok[0]["station"] == "OPS-01" and ok[0]["details"]["host"] == "OPS-01"
    created = [r for r in rows if r["event"] == "ACCOUNT_CREATE" and r["details"]["staff_id"] == ATC[0]]
    assert created[0]["by"] == ADMIN[0]               # sunucu, işlemi yapanı kendisi ekler


def test_lockout_is_server_side(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC)
    rs = _station(tmp_path, db, url, "TWR-01")
    acc = AccountStore(store=rs)
    for _ in range(5):
        with pytest.raises(AccountError):
            acc.authenticate(ATC[0], "000001")
    with pytest.raises(AccountError, match="kilitli"):
        acc.authenticate(ATC[0], ATC[3])              # doğru PIN de reddedilir
    events = [(r["event"], r.get("station")) for r in db.all_rows("audit") if r.get("actor") == ATC[0]]
    assert ("ACCOUNT_LOCKED", "TWR-01") in events
    other = AccountStore(store=_station(tmp_path, db, url, "TWR-02"))
    with pytest.raises(AccountError, match="kilitli"):  # kilit başka istasyondan da geçerli
        other.authenticate(ATC[0], ATC[3])


# ================================================================= yetki
def test_documents_guarded_on_server(server, tmp_path):
    db, url = server
    rs, _ = _setup(tmp_path, db, url, ATC, CYBER)
    with pytest.raises(Forbidden):                    # hesap belgesi genel uçtan yazılamaz (yönetici bile)
        rs.put("accounts", {"accounts": []}, "1")
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    data, ver = trs.get("policy")
    with pytest.raises(Forbidden):
        trs.put("policy", {"max_failed": 9}, ver)
    crs, _ = _login(tmp_path, db, url, "SOC-01", CYBER)
    with pytest.raises(Rejected):
        crs.put("policy", {"max_failed": 99}, ver)    # sunucu doğrular
    crs.put("policy", {"max_failed": 4}, ver)
    ch = [r for r in db.all_rows("audit") if r["event"] == "POLICY_CHANGE"]
    assert ch and ch[-1]["by"] == CYBER[0] and ch[-1]["details"]["max_failed"] == "5 -> 4"
    pre = RemoteStore(url, db.add_station("KIOSK-01"), cache_dir=tmp_path / "k")
    assert pre.get("policy")[0]["max_failed"] == 4    # giriş ekranı politikayı oturum açmadan okur
    assert pre.get("notify") == (None, "cevrimdisi") or pre.get("notify")[0] is None


def test_records_cannot_be_forged(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC, GROUND)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    with pytest.raises(Forbidden):                    # başkası adına denetim kaydı
        trs.append("audit", {"actor": ADMIN[0], "event": "ROLE_CHANGE"})
    rec = trs.append("comms", {"actor": ATC[0], "event": "GORUSME", "details": {"subject": "x"},
                               "by": ADMIN[0], "station": "SAHTE", "hash": "sahte", "prev": "sahte"})
    assert rec["by"] == ATC[0] and rec["station"] == "TWR-01" and rec["prev"] != "sahte"
    grs, _ = _login(tmp_path, db, url, "APR-01", GROUND)
    with pytest.raises(Forbidden):                    # yer hizmetleri NOTAM yazamaz
        grs.append("notam", {"actor": GROUND[0], "event": "NOTAM_EKLE"})
    with pytest.raises(Forbidden):                    # ... ve okuyamaz
        grs.call("GET", "/v2/log/notam")
    assert grs.read("notam") == []
    assert verify_rows(db.all_rows("comms"))[0]


def test_read_scope_own_vs_all(server, tmp_path):
    db, url = server
    ars, _ = _setup(tmp_path, db, url, ATC, CYBER)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    AuditLog(store=trs).write(ATC[0], "TEST_KENDI", {})
    AuditLog(store=ars).write(ADMIN[0], "TEST_YONETICI", {})
    mine = AuditLog(store=trs).read()
    assert mine and all(r.get("actor") == ATC[0] or r.get("by") == ATC[0] for r in mine)
    assert "TEST_YONETICI" not in [r["event"] for r in mine]
    crs, _ = _login(tmp_path, db, url, "SOC-01", CYBER)
    assert {"TEST_KENDI", "TEST_YONETICI"} <= {r["event"] for r in AuditLog(store=crs).read()}
    ok, bad, total = AuditLog(store=trs).verify()     # zincir sunucuda doğrulanır
    assert ok and total == db.count("audit")


def test_role_change_applies_immediately(server, tmp_path):
    db, url = server
    _, adm = _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    assert trs.call("GET", "/v2/log/notam")["scope"] == "all"
    adm.set_role(ATC[0], "ground", by=ADMIN[0])
    with pytest.raises(Forbidden):                    # yeniden giriş gerekmeden yeni rol geçerli
        trs.call("GET", "/v2/log/notam")


def test_disabled_account_loses_access(server, tmp_path):
    db, url = server
    _, adm = _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    adm.set_active(ATC[0], False, by=ADMIN[0])
    with pytest.raises(SessionLost) as ei:
        trs.call("GET", "/v2/log/oplog")
    assert ei.value.reason == "disabled"


def test_token_bound_to_station(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    thief = RemoteStore(url, db.add_station("OPS-07"), cache_dir=tmp_path / "t")
    thief.token = trs.token                           # jeton başka bir istasyona taşınırsa geçersiz
    with pytest.raises(SessionLost) as ei:
        thief.call("GET", "/v2/accounts")
    assert ei.value.reason == "station"


def test_document_version_conflict(server, tmp_path):
    """İki istasyon aynı sürüm üzerine yazamaz; update() çakışmada yeniden okuyup iki değişikliği de korur."""
    from dataclasses import asdict
    db, url = server
    ars, _ = _setup(tmp_path, db, url)
    brs, _ = _login(tmp_path, db, url, "OPS-02", ADMIN)
    base = asdict(SecurityPolicy())
    ars.update("policy", lambda d: dict(base, **(d or {})))
    data, ver = ars.get("policy")
    ars.put("policy", dict(data, idle_lock_minutes=11), ver)
    with pytest.raises(st.Conflict):                       # OPS-02 eski sürümü tutuyor
        brs.put("policy", dict(data, idle_lock_minutes=12), ver)
    brs.update("policy", lambda d: dict(d, session_max_hours=10))
    final, _ = ars.get("policy")
    assert final["idle_lock_minutes"] == 11 and final["session_max_hours"] == 10


def test_token_expires_even_without_session(server, tmp_path):
    """Oturuma bağlanmamış jeton da azami oturum süresinden sonra reddedilir (tehdit modeli G2-S3)."""
    from sqlalchemy import update
    from cockpit_ai.server.db import t_tokens
    db, url = server
    _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)      # giriş yapıldı, session/open çağrılmadı
    assert trs.call("GET", "/v2/accounts")
    hours = SecurityPolicy().session_max_hours
    with db.engine.begin() as c:                          # jeton azami süreden 1 dk daha eski
        c.execute(update(t_tokens).values(created=time.time() - hours * 3600 - 60))
    with pytest.raises(SessionLost) as ei:
        trs.call("GET", "/v2/accounts")
    assert ei.value.reason == "expired"
    fresh, _ = _login(tmp_path, db, url, "TWR-02", ATC)    # yeni giriş etkilenmez
    assert fresh.call("GET", "/v2/accounts")


def test_chunked_body_is_limited(server):
    """Parçalı aktarımda (Content-Length yok) gövde de 2 MB ile sınırlı (tehdit modeli G2-D2)."""
    import http.client
    from urllib.parse import urlparse
    _db, url = server
    u = urlparse(url)

    def post(total: int, path: str = "/v2/auth/login") -> tuple[int, dict]:
        def gen():
            yield b'{"staff_id": "1", "pin": "1", "x": "'
            for _ in range(total // 65536):
                yield b"a" * 65536
            yield b'"}'
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
        try:
            c.request("POST", path, body=gen(), encode_chunked=True,
                      headers={"Content-Type": "application/json"})
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            c.close()

    for path in ("/v2/auth/login", "/v2/log/audit"):     # FastAPI gövdesi ve uç noktanın kendi okuması
        status, body = post(3 * 1024 * 1024, path)
        assert status == 413 and body["code"] == "too_large", path
    status, body = post(64 * 1024)                       # sınırın altındaki parçalı istek işlenir
    assert status == 401 and body["code"] == "station"


def test_token_reuse_after_logout_or_account_removal(server, tmp_path):
    """Çıkıştan sonra jeton yeniden kullanılamaz; uydurma jeton ve silinen hesabın jetonu reddedilir."""
    db, url = server
    _, adm = _setup(tmp_path, db, url, ATC, CYBER)
    trs, _ = _login(tmp_path, db, url, "TWR-01", ATC)
    stolen = trs.token
    trs.logout()
    assert not trs.token
    thief = _station(tmp_path, db, url, "TWR-01b")
    thief.key = trs.key                                    # aynı istasyondan, çıkıştan sonra
    thief.token = stolen
    with pytest.raises(SessionLost) as ei:
        thief.call("GET", "/v2/accounts")
    assert ei.value.reason == "closed"
    thief.token = "uydurma-" + "x" * 40
    with pytest.raises(SessionLost) as ei:
        thief.call("GET", "/v2/accounts")
    assert ei.value.reason == "invalid"
    crs, _ = _login(tmp_path, db, url, "SOC-01", CYBER)
    adm.delete(CYBER[0], by=ADMIN[0])
    with pytest.raises(SessionLost) as ei:
        crs.call("GET", "/v2/accounts")
    assert ei.value.reason == "unknown_user"


def test_admin_unlock_reset_and_revoke_user_on_server(server, tmp_path):
    """Kilit açma, PIN sıfırlama ve personelin tüm oturumlarını sonlandırma sunucuda yetkiyle yapılır."""
    db, url = server
    ars, adm = _setup(tmp_path, db, url, ATC, CYBER)
    rs = _station(tmp_path, db, url, "TWR-01")
    tacc = AccountStore(store=rs)
    for _ in range(5):
        with pytest.raises(AccountError):
            tacc.authenticate(ATC[0], "000001")
    _, cacc = _login(tmp_path, db, url, "SOC-01", CYBER)
    with pytest.raises(AccountError):                       # siber güvenlik rolü PIN sıfırlayamaz
        cacc.reset_pin(ATC[0], "583926", by=CYBER[0])
    adm.unlock(ATC[0], by=ADMIN[0])
    assert tacc.authenticate(ATC[0], ATC[3]).staff_id == ATC[0]
    adm.reset_pin(ATC[0], "583926", by=ADMIN[0])
    with pytest.raises(AccountError):
        AccountStore(store=_station(tmp_path, db, url, "TWR-02")).authenticate(ATC[0], ATC[3])
    t1, a1 = _login(tmp_path, db, url, "TWR-03", (ATC[0], ATC[1], ATC[2], "583926"))
    reg = SessionRegistry()
    reg.store, reg.audit = t1, AuditLog(store=t1)
    reg.open(a1.accounts[ATC[0]].actor())
    areg = SessionRegistry()
    areg.store, areg.audit = ars, AuditLog(store=ars)
    assert areg.revoke_user(ATC[0], ADMIN[0], "Hesap incelemesi") >= 1
    with pytest.raises(SessionLost) as ei:
        t1.call("GET", "/v2/accounts")
    assert ei.value.reason == "revoked"


def test_spool_cannot_claim_another_actor(server, tmp_path):
    """Çevrimdışı kuyruktan gelen kayıt, kuyruğun sahibinden başka bir personel adına yazılamaz."""
    db, url = server
    _setup(tmp_path, db, url, ATC, CYBER)
    rs = _station(tmp_path, db, url, "TWR-01")
    with pytest.raises(Forbidden):
        rs._req("POST", "/v2/log/audit", {"actor": CYBER[0], "event": "X"}, user=False,
                headers={"X-Spool-User": ATC[0], "X-Spool-Session": ""})
    rec = rs._req("POST", "/v2/log/audit", {"actor": ATC[0], "event": "X"}, user=False,
                  headers={"X-Spool-User": ATC[0], "X-Spool-Session": ""})
    assert rec["offline"] is True and "by" not in rec and rec.get("unverified")


def test_station_only_and_login_required(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url)
    bridge = RemoteStore(url, db.add_station("BRIDGE-01"), cache_dir=tmp_path / "b")
    rec = bridge.append("audit", {"actor": "bridge", "event": "BRIDGE_START"})
    assert rec["station"] == "BRIDGE-01" and "by" not in rec
    with pytest.raises(LoginRequired):
        bridge.append("audit", {"actor": ADMIN[0], "event": "X"})
    with pytest.raises(LoginRequired):
        bridge.call("GET", "/v2/log/audit")


# ================================================================= oturumlar
def test_session_open_heartbeat_revoke(server, tmp_path):
    db, url = server
    ars, adm = _setup(tmp_path, db, url, ATC)
    trs, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    reg = SessionRegistry()
    reg.store, reg.audit = trs, AuditLog(store=trs)
    sid = reg.open(tacc.accounts[ATC[0]].actor())
    assert reg.heartbeat(sid) == "ok"
    assert [s["sid"] for s in reg.list()] == [sid]   # personel yalnızca kendi oturumunu görür
    areg = SessionRegistry()
    areg.store, areg.audit = ars, AuditLog(store=ars)
    assert sid in [s["sid"] for s in areg.list()]
    assert areg.revoke(sid, ADMIN[0], "Şüpheli erişim")
    with pytest.raises(SessionLost):
        trs.call("GET", "/v2/accounts")
    assert reg.heartbeat(sid) == "revoked"
    ev = [r for r in db.all_rows("audit") if r["event"] == "SESSION_REVOKED"]
    assert ev and ev[0]["by"] == ADMIN[0] and ev[0]["details"]["host"] == "TWR-01"
    reg.close(sid, "revoked")
    assert not trs.token


def test_verify_purposes(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC, ("2202", "Can Er", "atc", "915273"))
    trs, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    assert tacc.authenticate(ATC[0], ATC[3], purpose="unlock").staff_id == ATC[0]
    assert tacc.authenticate("2202", "915273", purpose="handover").staff_id == "2202"   # devralan doğrulanır
    with pytest.raises(AccountError):
        tacc.authenticate("2202", "915273", purpose="unlock")                         # başkasının kilidi açılamaz
    tacc.change_pin(ATC[0], ATC[3], "731846")
    with pytest.raises(AccountError):
        tacc.authenticate(ATC[0], ATC[3], purpose="unlock")
    assert tacc.authenticate(ATC[0], "731846", purpose="unlock")


# ================================================================= çevrimdışı
def test_offline_spool_marks_records(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC)
    trs, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    reg = SessionRegistry()
    reg.store, reg.audit = trs, AuditLog(store=trs)
    reg.open(tacc.accounts[ATC[0]].actor())
    good = trs.url
    trs.url = "http://127.0.0.1:1"
    rec = trs.append("oplog", {"timestamp": "t", "flight_id": "TK1", "action": "TEST"})
    assert rec["pending"] and trs.status()["pending"] == 1
    trs.url = good
    assert trs.ping() and trs.flush() == 1
    row = db.all_rows("oplog")[-1]
    assert row["offline"] is True and row["by"] == ATC[0] and row["station"] == "TWR-01"
    # sahte kuyruk kaydı: oturumu bilinmeyen personel adına → doğrulanmamış işaretlenir
    trs.spool.write_text(json.dumps({"log": "audit", "body": {"actor": ADMIN[0], "event": "SAHTE"},
                                     "user": ADMIN[0], "sid": "YOK"}) + "\n", "utf-8")
    assert trs.flush() == 1
    fake = db.all_rows("audit")[-1]
    assert fake["event"] == "SAHTE" and fake["unverified"] is True and "by" not in fake
    assert fake["claimed_by"] == ADMIN[0]


def test_offline_login_and_unlock(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC)
    rs = _station(tmp_path, db, url, "TWR-01")
    acc = AccountStore(store=rs)
    acc.authenticate(ATC[0], ATC[3])                  # çevrimiçi giriş: yerel doğrulayıcı oluşur
    creds = json.loads((rs.cache / "cevrimdisi_giris.json").read_text("utf-8"))
    assert ATC[0] in creds and ATC[3] not in json.dumps(creds)
    good = rs.url
    rs.url = "http://127.0.0.1:1"
    rs._offline_until = 0
    assert acc.authenticate(ATC[0], ATC[3], purpose="unlock").staff_id == ATC[0]
    rs.clear_session()
    off = AccountStore(store=rs)
    assert not off.unavailable
    with pytest.raises(AccountError):
        off.authenticate(ATC[0], "000001")
    actor = off.authenticate(ATC[0], ATC[3])
    assert actor.role == "atc" and rs.staff == ATC[0] and not rs.token
    with pytest.raises(AccountError, match="son"):    # bu istasyonda giriş yapmamış personel
        off.authenticate(ADMIN[0], ADMIN[3])
    rs.url = good
    assert rs.ping() and rs.flush() >= 2
    rows = [r for r in db.all_rows("audit") if r.get("offline")]
    assert {"OFFLINE_AUTH", "LOGIN_FAIL"} <= {r["event"] for r in rows}
    assert all(r.get("unverified") for r in rows if r["event"] == "OFFLINE_AUTH")


def test_offline_login_disabled_by_policy(server, tmp_path):
    db, url = server
    ars, _ = _setup(tmp_path, db, url, ATC)
    data, ver = ars.get("policy")
    ars.put("policy", dict(data or {}, offline_login_hours=0), ver or "0")
    rs = _station(tmp_path, db, url, "TWR-01")
    AccountStore(store=rs).authenticate(ATC[0], ATC[3])
    assert not (rs.cache / "cevrimdisi_giris.json").exists() or \
        ATC[0] not in json.loads((rs.cache / "cevrimdisi_giris.json").read_text("utf-8"))
    rs.url = "http://127.0.0.1:1"
    rs.clear_session()
    with pytest.raises(AccountError):
        AccountStore(store=rs).authenticate(ATC[0], ATC[3])


def test_offline_error_type(tmp_path):
    rs = RemoteStore("http://127.0.0.1:1", "k", cache_dir=tmp_path / "c", timeout=1)
    data, ver = rs.get("policy")
    assert data is None and ver == "cevrimdisi"
    with pytest.raises(Offline):
        rs.put("policy", {}, ver)


def test_old_cache_with_pin_hashes_is_sanitized(tmp_path):
    cache = tmp_path / "c"
    (cache / "docs").mkdir(parents=True)
    (cache / "docs" / "accounts.json").write_text(json.dumps({"accounts": [
        {"staff_id": "1001", "full_name": "A", "role": "admin", "salt": "aa", "pin_hash": "bb", "iterations": 1}]}))
    RemoteStore("http://127.0.0.1:1", "k", cache_dir=cache)
    data = json.loads((cache / "docs" / "accounts.json").read_text("utf-8"))
    assert data["accounts"][0]["staff_id"] == "1001" and "pin_hash" not in data["accounts"][0]


# ================================================================= kayıt bütünlüğü
def test_anonymous_safety_report(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "APRON-01", ATC)
    trs.append("sms", {"actor": "anonim", "event": "EYS_BILDIRIM", "details": {"id": "EYS-1"}})
    trs.append("sms", {"actor": ATC[0], "event": "EYS_BILDIRIM", "details": {"id": "EYS-2"}})
    rows = db.all_rows("sms")
    assert "station" not in rows[0] and "by" not in rows[0]
    assert rows[1]["station"] == "APRON-01" and rows[1]["by"] == ATC[0]


def test_concurrent_appends_keep_chain(server):
    db, _ = server
    def work(k):
        for i in range(20):
            db.append("oplog", {"flight_id": f"T{k}", "action": "A", "n": i})
    ts = [threading.Thread(target=work, args=(k,)) for k in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert db.count("oplog") == 100 and db.verify("oplog") == (True, None, 100)


def test_server_detects_tampering(server):
    db, _ = server
    for i in range(3):
        db.append("audit", {"actor": "system", "event": f"E{i}"})
    from sqlalchemy import delete, update
    from cockpit_ai.server.db import t_logs
    with db.engine.begin() as c:
        row = c.execute(t_logs.select().where(t_logs.c.log == "audit", t_logs.c.seq == 2)).first()
        rec = json.loads(row.rec)
        rec["event"] = "DEGISTI"
        c.execute(update(t_logs).where(t_logs.c.log == "audit", t_logs.c.seq == 2).values(rec=json.dumps(rec)))
    assert db.verify("audit")[:2] == (False, 2)
    with db.engine.begin() as c:
        c.execute(update(t_logs).where(t_logs.c.log == "audit", t_logs.c.seq == 2).values(rec=row.rec))
        c.execute(delete(t_logs).where(t_logs.c.log == "audit", t_logs.c.seq == 3))
    assert not db.verify("audit")[0]                  # sondan silme de yakalanır (zincir başı uyuşmaz)


# ================================================================= geçiş ve ayar
def test_get_store_follows_station_config(server, tmp_path):
    db, url = server
    assert isinstance(st.get_store(), LocalStore)
    st.save_station_config({"mode": "server", "url": url, "key": db.add_station("OPS-09")})
    s = st.get_store()
    assert isinstance(s, RemoteStore) and s.ping()
    st.save_station_config({"mode": "local"})
    assert isinstance(st.get_store(), LocalStore)


def test_import_local(server):
    db, _ = server
    loc = LocalStore()
    loc.put("policy", {"max_failed": 4}, loc.get("policy")[1])
    loc.append("audit", {"event": "E1"})
    loc.append("audit", {"event": "E2"})
    res = db.import_local(loc)
    assert res["policy"] == "aktarıldı" and res["audit"] == "2 kayıt"
    rows = db.all_rows("audit")
    assert [r["event"] for r in rows] == ["E1", "E2"] and rows[0]["imported"] is True
    assert db.import_local(loc) == {}                 # ikinci kez aktarılmaz


def test_server_context_does_not_leak(server, tmp_path):
    db, url = server
    _setup(tmp_path, db, url)
    assert isinstance(st.get_store(), LocalStore)      # sunucunun istek deposu test iş parçacığına sızmaz
    assert SecurityPolicy.load().max_failed == 5


def test_import_from_v4_server(tmp_path):
    import hashlib
    import sqlite3
    old = tmp_path / "eski.db"
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE docs (name TEXT PRIMARY KEY, data TEXT NOT NULL, version INTEGER NOT NULL)")
    con.execute("CREATE TABLE logs (log TEXT NOT NULL, seq INTEGER NOT NULL, rec TEXT NOT NULL, PRIMARY KEY (log, seq))")
    con.execute("CREATE TABLE stations (name TEXT PRIMARY KEY, key_hash TEXT NOT NULL, created TEXT NOT NULL, last_seen TEXT)")
    acc = {"accounts": [{"staff_id": "1001", "full_name": "A", "role": "admin", "salt": "aa", "pin_hash": "bb",
                         "iterations": 1}]}
    con.execute("INSERT INTO docs VALUES ('accounts', ?, 3)", (json.dumps(acc),))
    con.execute("INSERT INTO docs VALUES ('sessions', '{\"sessions\": []}', 9)")
    r1 = st.chain(st.GENESIS, {"event": "E1", "station": "OPS-01"})
    r2 = st.chain(r1["hash"], {"event": "E2", "station": "OPS-01"})
    con.execute("INSERT INTO logs VALUES ('audit', 1, ?)", (json.dumps(r1),))
    con.execute("INSERT INTO logs VALUES ('audit', 2, ?)", (json.dumps(r2),))
    con.execute("INSERT INTO stations VALUES ('OPS-01', ?, '2026-12-01T10:00:00', NULL)",
                (hashlib.sha256(b"eski-anahtar").hexdigest(),))
    con.commit()
    con.close()
    db = ServerDB(old)                                 # 4.x ile aynı dosya: yeni tablolar yanına kurulur
    assert db.has_v4_data()
    res = db.import_v4(old)
    assert res["accounts"] == "aktarıldı" and res["audit"] == "2 kayıt" and res["istasyonlar"] == "OPS-01"
    assert "sessions" not in res and not db.has_v4_data()
    assert db.station_for("eski-anahtar") == "OPS-01"  # istasyonlarda anahtar değiştirmek gerekmez
    assert [r["event"] for r in db.all_rows("audit")] == ["E1", "E2"] and db.verify("audit")[0]
    assert db.get_doc("accounts")[0]["accounts"][0]["pin_hash"] == "bb"   # PIN'ler korunur (sunucuda kalır)
    assert db.import_v4(old) == {}
    with pytest.raises(ValueError):
        db.import_v4(_not_v4(tmp_path))
    with pytest.raises(FileNotFoundError):
        db.import_v4(tmp_path / "yok.db")
    db.close()


def _not_v4(tmp_path):
    import sqlite3
    p = tmp_path / "baska.db"
    sqlite3.connect(p).execute("CREATE TABLE x (a)").connection.close()
    return p


# ================================================================= giriş hız sınırı
def test_failure_limiter_window_and_block():
    from cockpit_ai.server.limits import FailureLimiter, Rule
    now = [1000.0]
    lim = FailureLimiter(Rule(3, 60, 120), clock=lambda: now[0])
    assert not lim.fail("A") and not lim.fail("A")
    now[0] += 61                                       # pencere dışına düşen denemeler sayılmaz
    assert not lim.fail("A") and not lim.fail("A")
    assert lim.fail("A") and lim.retry_after("A") == 121
    assert lim.retry_after("B") == 0
    now[0] += 121
    assert lim.retry_after("A") == 0 and not lim.fail("A")
    from cockpit_ai.server.limits import Limits
    os.environ["GOKVATAN_LIMIT_STATION"] = "5/60/30"
    os.environ["GOKVATAN_LIMIT_KEY"] = "bozuk"
    try:
        L = Limits.from_env()
        assert L.station == Rule(5, 60, 30) and L.key.limit == 20
    finally:
        del os.environ["GOKVATAN_LIMIT_STATION"], os.environ["GOKVATAN_LIMIT_KEY"]


@pytest.fixture
def limited(tmp_path):
    from cockpit_ai.server.limits import Limits, Rule
    db = ServerDB(tmp_path / "srv" / "g.db")
    srv = ServerThread(db, limits=Limits(station=Rule(3, 60, 60), address=Rule(5, 60, 60), key=Rule(3, 60, 60))).start()
    yield db, srv.url
    srv.stop()
    db.close()


def test_admin_status_shows_blocks_and_requires_permission(limited, tmp_path):
    db, url = limited
    rs, _acc = _setup(tmp_path, db, url, ATC, CYBER)
    bad = AccountStore(store=_station(tmp_path, db, url, "TWR-01"))
    for sicil in ("9001", "9002", "9003"):
        with pytest.raises(AccountError):
            bad.authenticate(sicil, "482915")
    st_ = rs.call("GET", "/v2/admin/status")
    assert {"scope": "station", "source": "TWR-01"}.items() <= st_["blocked"][0].items()
    assert st_["security"]["rate_limit_blocks"] == 1 and st_["security"]["failed_logins"] >= 3
    assert any("hız sınırı" in w for w in st_["warnings"])
    assert st_["server"]["tls"] is False and any("TLS" in w for w in st_["warnings"])
    atc, _ = _login(tmp_path, db, url, "TWR-02", ATC)
    with pytest.raises(Forbidden):
        atc.call("GET", "/v2/admin/status")             # yalnızca security.manage
    soc, sacc = _login(tmp_path, db, url, "SOC-01", CYBER)
    reg = SessionRegistry()
    reg.store, reg.audit = soc, AuditLog(store=soc)
    reg.open(sacc.accounts[CYBER[0]].actor())
    after = soc.call("GET", "/v2/admin/status")
    assert after["sessions"] == {"open": 1, "staff": 1}
    assert next(x for x in after["stations"] if x["name"] == "SOC-01")["sessions"] == 1


def test_station_login_rate_limit(limited, tmp_path):
    db, url = limited
    _setup(tmp_path, db, url, ATC)
    rs = _station(tmp_path, db, url, "TWR-01")
    acc = AccountStore(store=rs)
    for sicil in ("9001", "9002", "9003"):              # sicil taraması: her seferinde farklı sicil
        with pytest.raises(AccountError):
            acc.authenticate(sicil, "482915")
    with pytest.raises(AccountError, match="Bu istasyondan"):
        acc.authenticate(ATC[0], ATC[3])                # doğru PIN de beklemek zorunda
    other = AccountStore(store=_station(tmp_path, db, url, "TWR-02"))
    assert other.authenticate(ATC[0], ATC[3]).staff_id == ATC[0]   # diğer istasyonlar etkilenmez
    ev = [r for r in db.all_rows("audit") if r["event"] == "LOGIN_RATE_LIMIT"]
    assert len(ev) == 1 and ev[0]["details"]["scope"] == "station" and ev[0]["details"]["station"] == "TWR-01"
    from cockpit_ai.threats import analyze
    found = [f for f in analyze(db.all_rows("audit")) if f.category == "Giriş hız sınırı"]
    assert found and found[0].severity == "YÜKSEK"


def test_address_and_station_key_rate_limit(limited, tmp_path):
    db, url = limited
    _setup(tmp_path, db, url, ATC)
    for st_name in ("A-01", "A-02", "A-03"):            # aynı adresten farklı istasyonlar: adres sınırı (5)
        acc = AccountStore(store=_station(tmp_path, db, url, st_name))
        for _ in range(2):
            with pytest.raises(AccountError):
                acc.authenticate("9009", "482915")
    with pytest.raises(AccountError, match="ağ adresinden"):
        AccountStore(store=_station(tmp_path, db, url, "A-04")).authenticate(ATC[0], ATC[3])
    bad = RemoteStore(url, "gecersiz", cache_dir=tmp_path / "bad")
    for _ in range(3):
        with pytest.raises(st.StationDenied):
            bad.call("GET", "/v2/status")
    with pytest.raises(st.CredentialsError, match="istasyon anahtarı"):
        bad.call("GET", "/v2/status")
    scopes = [r["details"]["scope"] for r in db.all_rows("audit") if r["event"] == "LOGIN_RATE_LIMIT"]
    assert scopes == ["address", "key"]


# ================================================================= e-posta bildirimi sunucuda
@pytest.fixture
def mails(monkeypatch):
    from cockpit_ai import notify
    sent = []
    monkeypatch.setattr(notify, "send_mail", lambda cfg, to, subject, body, timeout=15: sent.append(
        {"host": cfg.get("host"), "password": cfg.get("password"), "to": sorted(to), "subject": subject}))
    return sent


SMTP = {"enabled": True, "host": "smtp.kurum.gov.tr", "port": 587, "security": "starttls", "user": "gokvatan",
        "password": "gizli-parola", "sender": "gokvatan@kurum.gov.tr", "sender_name": "GÖKVATAN"}


def test_notifications_are_sent_by_server(server, tmp_path, mails):
    from cockpit_ai import notify
    db, url = server
    ars, adm = _setup(tmp_path, db, url, ATC, CYBER)
    adm.set_email(ATC[0], "mert.kaya@kurum.gov.tr", by=ADMIN[0])
    adm.set_email(CYBER[0], "deniz.ak@kurum.gov.tr", by=ADMIN[0])
    admin = adm.accounts[ADMIN[0]].actor()
    with st.use_store(ars):
        cfg = notify.save_smtp(SMTP, admin)
        assert cfg["server"] and cfg["password_set"] and "password" not in cfg
        assert notify.load_smtp()["password"] == ""              # parola istasyona geri gelmez
        notify.save_smtp(dict(SMTP, password=""), admin)         # boş parola: kayıtlı parola korunur
    ch = [r for r in db.all_rows("audit") if r["event"] == "SMTP_CONFIG"]
    assert ch and ch[-1]["by"] == ADMIN[0] and "gizli" not in json.dumps(ch)
    trs, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    with st.use_store(trs):
        assert notify.emit("traffic", "TK1:RA", "TK1 TCAS RA", "Ayrım kaybı") is None
        notify.wait_idle()
    n = [r for r in db.all_rows("notify") if r["event"] == notify.EVENT][-1]
    assert n["station"] == "TWR-01" and n["by"] == ATC[0] and n["details"]["requested_by"] == ATC[0]
    assert n["details"]["staff"] == [ATC[0]] and n["details"]["host"] == "TWR-01"
    assert mails[-1]["to"] == ["mert.kaya@kurum.gov.tr"] and mails[-1]["password"] == "gizli-parola"
    sent = [r for r in db.all_rows("notify") if r["event"] == notify.EV_SENT][-1]
    assert sent["details"]["ok"] is True and sent["station"] == "TWR-01"
    with st.use_store(trs):                                      # aynı olay tekrar gönderilmez (sunucuda)
        notify.emit("traffic", "TK1:RA", "TK1 TCAS RA", "Ayrım kaybı")
        notify.wait_idle()
    assert len(mails) == 1
    with pytest.raises(Forbidden):                               # sahte bildirim / gönderim kaydı
        trs.append("notify", {"actor": "system", "event": notify.EVENT, "details": {"id": "X"}})
    with st.use_store(trs):
        viewer = tacc.accounts[ATC[0]].actor()
        nid = notify.unacknowledged(viewer)[0]["id"]
        notify.acknowledge(viewer, nid)
        assert notify.notifications(viewer)[0]["acks"][0]["staff_id"] == ATC[0]
        with pytest.raises(PermissionError):
            notify.save_smtp(SMTP, viewer)


def test_offline_notification_request_and_escalation(server, tmp_path, mails):
    from datetime import datetime, timedelta
    from cockpit_ai import notify
    from cockpit_ai.server.app import escalation_tick
    db, url = server
    ars, adm = _setup(tmp_path, db, url, ATC)
    adm.set_email(ATC[0], "mert.kaya@kurum.gov.tr", by=ADMIN[0])
    adm.set_email(ADMIN[0], "ayse.yilmaz@kurum.gov.tr", by=ADMIN[0])
    with st.use_store(ars):
        notify.save_smtp(SMTP, adm.accounts[ADMIN[0]].actor())
    trs, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    reg = SessionRegistry()
    reg.store, reg.audit = trs, AuditLog(store=trs)
    reg.open(tacc.accounts[ATC[0]].actor())
    good, trs.url = trs.url, "http://127.0.0.1:1"
    with st.use_store(trs):
        notify.emit("fuel", "TK9", "TK9 MAYDAY FUEL", "Yakıt kritik")
        assert notify.escalate_due() == []                       # istasyon üst kademeye iletmez; sunucu iletir
    assert trs.status()["pending"] == 1 and not mails
    trs.url = good
    assert trs.ping() and trs.flush() == 1
    notify.wait_idle()
    n = [r for r in db.all_rows("notify") if r["event"] == notify.EVENT][-1]
    assert n["details"]["offline"] is True and n["by"] == ATC[0] and mails[-1]["to"] == ["mert.kaya@kurum.gov.tr"]
    later = datetime.now() + timedelta(minutes=10)
    assert escalation_tick(db, now=later) == [n["details"]["id"]]
    notify.wait_idle()
    assert mails[-1]["to"] == ["ayse.yilmaz@kurum.gov.tr"] and "ONAYLANMADI" in mails[-1]["subject"]
    esc = [r for r in db.all_rows("notify") if r["event"] == notify.EV_ESC][-1]
    assert esc["station"] == "SUNUCU" and escalation_tick(db, now=later) == []


def test_anonymous_safety_notification_stays_anonymous(server, tmp_path, mails):
    from cockpit_ai import notify
    db, url = server
    _setup(tmp_path, db, url, ATC)
    trs, _ = _login(tmp_path, db, url, "APRON-01", ATC)
    with st.use_store(trs):
        notify.emit("sms", "EYS-7", "Emniyet olay bildirimi EYS-7", "", actor="anonim")
        notify.wait_idle()
    n = [r for r in db.all_rows("notify") if r["event"] == notify.EVENT][-1]
    assert n["actor"] == "anonim" and "by" not in n and "station" not in n
    assert n["details"]["host"] == "" and "requested_by" not in n["details"]


def test_staff_emails_masked_for_non_admins(server, tmp_path):
    db, url = server
    _, adm = _setup(tmp_path, db, url, ATC, CYBER)
    adm.set_email(ATC[0], "mert.kaya@kurum.gov.tr", by=ADMIN[0])
    adm.set_email(CYBER[0], "deniz.ak@kurum.gov.tr", by=ADMIN[0])
    _, tacc = _login(tmp_path, db, url, "TWR-01", ATC)
    assert tacc.accounts[ATC[0]].email == "mert.kaya@kurum.gov.tr"          # kendi adresi
    assert tacc.accounts[CYBER[0]].email == "d***@kurum.gov.tr"              # başkasınınki maskeli
    _, a2 = _login(tmp_path, db, url, "OPS-02", ADMIN)
    assert a2.accounts[CYBER[0]].email == "deniz.ak@kurum.gov.tr"           # personel yönetimi yetkisi


def test_server_never_calls_itself_through_station_config(server, tmp_path):
    """Sunucu bilgisayarı aynı zamanda istasyon olarak sunucuya bağlıysa uçlar kendine istek atmamalı."""
    from cockpit_ai import notify
    db, url = server
    ars, adm = _setup(tmp_path, db, url)
    st.save_station_config({"mode": "server", "url": url, "key": db.add_station("SRV-KONSOL")})
    try:
        with st.use_store(ars):
            notify.save_smtp(SMTP, adm.accounts[ADMIN[0]].actor())
            assert notify.load_smtp()["host"] == "smtp.kurum.gov.tr"
    finally:
        st.save_station_config({"mode": "local"})


def test_process_store_fallback(tmp_path):
    from cockpit_ai.policy import set_process_station, this_station
    from cockpit_ai.server.db import ServerStore
    db = ServerDB(tmp_path / "p.db")
    st.set_process_store(ServerStore(db, "SUNUCU"))
    set_process_station("SUNUCU")
    try:
        assert isinstance(st.get_store(), ServerStore) and this_station() == "SUNUCU"
        with st.use_store(LocalStore()):
            assert isinstance(st.get_store(), LocalStore)        # istek bağlamı önceliklidir
    finally:
        st.set_process_store(None)
        set_process_station("")
    assert isinstance(st.get_store(), LocalStore)
    db.close()


# ================================================================= dört göz ilkesi (sunucuda)
def test_four_eyes_enforced_on_server(server, tmp_path):
    from cockpit_ai.accounts import CosignRequired
    db, url = server
    A2 = ("1002", "Burak Şen", "admin", "915273")
    ars, adm = _setup(tmp_path, db, url, A2, ATC, CYBER)
    data, ver = ars.get("policy")
    with st.use_store(ars):
        SecurityPolicy(four_eyes=True).save(ADMIN[0])
    assert ars.get("policy")[0]["four_eyes"] is True
    with pytest.raises(CosignRequired):
        adm.set_role(ATC[0], "admin", by=ADMIN[0])
    with pytest.raises(AccountError, match="farklı"):
        adm.set_role(ATC[0], "admin", by=ADMIN[0], cosign={"staff_id": ADMIN[0], "pin": ADMIN[3]})
    adm.set_role(ATC[0], "ground", by=ADMIN[0], cosign={"staff_id": A2[0], "pin": A2[3]})
    ev = [r for r in db.all_rows("audit") if r["event"] == "ROLE_CHANGE"][-1]
    assert ev["by"] == ADMIN[0] and ev["details"]["approved_by"] == A2[0] and ev["station"] == "OPS-01"
    with pytest.raises(CosignRequired):
        adm.delete(ATC[0], by=ADMIN[0])
    with pytest.raises(st.CosignNeeded):                 # eski uç da ilkeyi atlayamaz (HTTP 428)
        adm.store.call("DELETE", f"/v2/accounts/{ATC[0]}")
    adm.delete(ATC[0], by=ADMIN[0], cosign={"staff_id": A2[0], "pin": A2[3]})
    assert ATC[0] not in AccountStore(store=ars).accounts
    crs, _ = _login(tmp_path, db, url, "SOC-01", CYBER)
    data, ver = crs.get("policy")
    with pytest.raises(st.CosignNeeded):                 # genel belge ucu da onaysız politika yazmaz
        crs.put("policy", dict(data, max_failed=4), ver)
    with st.use_store(crs):
        with pytest.raises(CosignRequired):
            SecurityPolicy(**dict(data, max_failed=4)).save(CYBER[0])
        SecurityPolicy(**dict(data, max_failed=4)).save(CYBER[0], cosign={"staff_id": ADMIN[0], "pin": ADMIN[3]})
    ch = [r for r in db.all_rows("audit") if r["event"] == "POLICY_CHANGE"][-1]
    assert ch["by"] == CYBER[0] and ch["details"]["approved_by"] == ADMIN[0]


# ================================================================= işletme
def test_health_reports_database_and_cli_healthcheck(server, monkeypatch):
    from cockpit_ai.server.cli import healthcheck
    db, url = server
    port = int(url.rsplit(":", 1)[1])
    assert healthcheck(port, False) == 0
    monkeypatch.setattr(db, "ping", lambda: False)
    rs = RemoteStore(url, "x", cache_dir=None)
    assert not rs.ping()                               # veritabanı yoksa sunucu sağlıksız bildirir (503)
    assert healthcheck(port, False) == 1
    assert healthcheck(1, False) == 1                  # çalışmayan sunucu


def test_admin_status_and_cli_status(server, tmp_path, capsys):
    from cockpit_ai.server.backup import create_backup
    from cockpit_ai.server.cli import main as cli_main
    from cockpit_ai.server.status import collect, render
    db, url = server
    rs, acc = _setup(tmp_path, db, url, ATC)
    st_ = rs.call("GET", "/v2/admin/status")
    assert st_["db"]["ok"] and not st_["verified"] and st_["backup"] is None
    assert any("yedeği hiç" in w for w in st_["warnings"])
    assert {s["name"] for s in st_["stations"]} == {"OPS-01"} and st_["stations"][0]["last_seen"]
    audit = next(x for x in st_["logs"] if x["name"] == "audit")
    assert audit["count"] <= db.count("audit") and "ok" not in audit
    assert st_["server"]["version"] and st_["server"]["uptime_s"] >= 0 and st_["blocked"] == []
    # doğrulama: tüm zincirler, denetim kaydına yazılır
    v = rs.call("GET", "/v2/admin/status?verify=true", timeout=60)
    assert v["verified"] and all(x["ok"] for x in v["logs"])
    assert [r for r in db.all_rows("audit") if r["event"] == "SERVER_VERIFY"][-1]["details"]["ok"] is True
    # yedekten sonra uyarı kalkar
    create_backup(db, tmp_path / "y.zip")
    after = collect(db)
    assert after["backup"] and after["backup"]["age_hours"] < 1 and not after["backup"]["stale"]
    assert not any("yedek" in w.lower() for w in after["warnings"])
    text = render(collect(db, verify=True))
    assert "BÜTÜN" in text and "OPS-01" in text and "Son yedek" in text
    if db.backend == "sqlite":                          # komut satırı: --status
        with pytest.raises(SystemExit) as ex:
            cli_main(["--db", str(db.engine.url.database), "--status"])
        assert ex.value.code == 0 and "GÖKVATAN sunucu durumu" in capsys.readouterr().out
