"""Merkezi sunucu: istasyon anahtarları, belge çakışması, zincirli kayıtlar, çevrimdışı kuyruk."""
import threading

import pytest

from cockpit_ai import store as st
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.server import ServerDB, make_server
from cockpit_ai.store import Conflict, LocalStore, Offline, RemoteStore, verify_rows


@pytest.fixture
def server(tmp_path):
    db = ServerDB(tmp_path / "srv" / "gokvatan.db")
    srv = make_server("127.0.0.1", 0, db)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    yield db, url
    srv.shutdown()
    srv.server_close()


def _remote(tmp_path, db, url, name):
    return RemoteStore(url, db.add_station(name), cache_dir=tmp_path / f"cache-{name}")


def test_bad_key_rejected(server, tmp_path):
    db, url = server
    rs = RemoteStore(url, "yanlis", cache_dir=tmp_path / "c")
    assert rs.ping()  # sağlık kontrolü anahtarsız
    data, ver = rs.get("accounts")
    assert data is None and ver == "cevrimdisi" and rs.status()["denied"]
    acc = AccountStore(store=rs)
    assert acc.unavailable and not acc.empty
    with pytest.raises(AccountError):
        acc.authenticate("1001", "482915")
    with pytest.raises(AccountError):
        acc.create("1001", "Yönetici", "admin", "482915")
    rec = rs.append("audit", {"event": "X"})        # reddedilen kayıt kaybolmaz, kuyrukta bekler
    assert rec["pending"] and db.count("audit") == 0


def test_doc_conflict_between_stations(server, tmp_path):
    db, url = server
    a, b = _remote(tmp_path, db, url, "OPS-01"), _remote(tmp_path, db, url, "OPS-02")
    data, ver = a.get("policy")
    assert data is None and ver == "0"
    v1 = a.put("policy", {"max_failed": 5}, ver)
    with pytest.raises(Conflict):
        b.put("policy", {"max_failed": 9}, ver)
    assert b.get("policy") == ({"max_failed": 5}, v1)


def test_chain_is_server_side_and_tagged(server, tmp_path):
    db, url = server
    a, b = _remote(tmp_path, db, url, "OPS-01"), _remote(tmp_path, db, url, "TWR-01")
    a.append("audit", {"event": "A", "hash": "sahte"})
    b.append("audit", {"event": "B"})
    rows = a.read("audit")
    assert [r["event"] for r in rows] == ["A", "B"]
    assert [r["station"] for r in rows] == ["OPS-01", "TWR-01"]
    assert verify_rows(rows) == (True, None, 2)
    a.append("audit", {"event": "C"})
    assert [r["event"] for r in a.read("audit")] == ["A", "B", "C"]  # artımlı okuma


def test_accounts_shared_across_stations(server, tmp_path):
    db, url = server
    a, b = _remote(tmp_path, db, url, "OPS-01"), _remote(tmp_path, db, url, "OPS-02")
    sa = AccountStore(store=a)
    sa.create("1001", "Yönetici", "admin", "482915")
    sb = AccountStore(store=b)
    actor = sb.authenticate("1001", "482915")
    assert actor.role == "admin"
    sa.create("2002", "Kule", "atc", "739164", by="1001")
    sb.reload()
    assert "2002" in sb.accounts
    events = [r["event"] for r in AuditLog(store=a).read()]
    assert "LOGIN_OK" in events


def test_offline_spool_and_flush(server, tmp_path):
    db, url = server
    a = _remote(tmp_path, db, url, "OPS-01")
    sa = AccountStore(store=a)
    sa.create("1001", "Yönetici", "admin", "482915")
    good = a.url
    a.url = "http://127.0.0.1:1"
    rec = a.append("oplog", {"action": "TEST", "flight_id": "TK1"})
    assert rec["pending"] and a.status()["pending"] == 1
    # çevrimdışı: önbellekteki hesapla giriş yapılabilir, hesap değişikliği yapılamaz
    assert sa.authenticate("1001", "482915").staff_id == "1001"
    with pytest.raises(AccountError):
        sa.set_active("1001", True, by="1001")
    assert a.read("oplog")[-1]["pending"] is True
    a.url = good
    assert a.ping()
    assert a.flush() >= 1 and a.status()["pending"] == 0
    rows = a.read("oplog")
    assert rows[-1]["action"] == "TEST" and not rows[-1].get("pending")
    assert verify_rows(a.read("audit"))[0]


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
    assert [r["event"] for r in db.read("audit")] == ["E1", "E2"]
    assert db.import_local(loc) == {}  # ikinci kez aktarılmaz


def test_offline_error_type(tmp_path):
    rs = RemoteStore("http://127.0.0.1:1", "k", cache_dir=tmp_path / "c", timeout=1)
    data, ver = rs.get("accounts")
    assert data is None and ver == "cevrimdisi"
    with pytest.raises(Offline):
        rs.put("accounts", {}, ver)


def test_anonymous_safety_report_not_tagged_with_station(server, tmp_path):
    db, url = server
    a = _remote(tmp_path, db, url, "APRON-01")
    a.append("sms", {"actor": "anonim", "event": "EYS_BILDIRIM", "details": {"id": "EYS-1"}})
    a.append("sms", {"actor": "2201", "event": "EYS_BILDIRIM", "details": {"id": "EYS-2"}})
    a.append("audit", {"actor": "anonim", "event": "X"})
    rows = db.read("sms")
    assert "station" not in rows[0] and rows[1]["station"] == "APRON-01"
    assert db.read("audit")[0]["station"] == "APRON-01"       # yalnızca emniyet bildirimi istisnadır
    assert verify_rows(rows)[0]
