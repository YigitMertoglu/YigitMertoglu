"""İstemci koruması: program özeti, kurcalama işaretleri, sunucuda sürüm ve özet denetimi."""
import sys
import types

import pytest

from cockpit_ai import client_guard as cg
from cockpit_ai import integrity, threats
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.server import ServerDB, ServerThread
from cockpit_ai.server.clientcheck import ClientPolicy
from cockpit_ai.store import RemoteStore
from gokvatan import __version__

ADMIN = ("1001", "Ayşe Yılmaz", "admin", "482915")
OWN = "a" * 64


def test_digest_and_version_helpers():
    files = {"main.py": "1", "cockpit_ai/x.py": "2", "cockpit_ai/server/app.py": "3"}
    d = cg.digest_of(files)
    assert len(d) == 64 and d == cg.digest_of({k: v for k, v in files.items() if "server" not in k})
    assert d != cg.digest_of(dict(files, **{"main.py": "9"}))
    assert cg.digest_of({}) == "" and cg.digest_of({"cockpit_ai/server/a.py": "1"}) == ""
    assert cg.parse_version("5.1.0") > cg.parse_version("5.0.12") and cg.parse_version("") == (0, 0, 0)
    assert cg.parse_version("5.1") == (5, 1, 0) and cg.parse_version("5.1.0rc2") == (5, 1, 0)
    info = cg.client_info()
    assert info["version"] == __version__ and len(info["digest"]) == 64


def test_tamper_signs(monkeypatch, tmp_path):
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.setattr(sys, "gettrace", lambda: None)
    assert not [s for s in cg.tamper_signs() if not s.startswith("debugger")]
    monkeypatch.setenv("PYTHONSTARTUP", "/tmp/x.py")
    monkeypatch.setitem(sys.modules, "avionics", types.SimpleNamespace(__file__=str(tmp_path / "avionics/__init__.py")))
    signs = cg.tamper_signs()
    assert "env:PYTHONSTARTUP" in signs and "foreign_module:avionics" in signs
    assert cg.describe("env:PYTHONSTARTUP") == "Python kod yükleme ortam değişkeni tanımlı (PYTHONSTARTUP)"
    monkeypatch.setattr(sys, "gettrace", lambda: (lambda *a: None))
    assert "debugger" in cg.tamper_signs()


def test_baseline_deviation_is_a_sign(tmp_path):
    root = tmp_path / "kurulum"
    (root / "gokvatan").mkdir(parents=True)
    (root / "main.py").write_text("print(1)\n")
    (root / "gokvatan" / "a.py").write_text("x = 1\n")
    integrity.save_baseline("4401", root=root)
    (root / "gokvatan" / "a.py").write_text("x = 2\n")
    assert "baseline" in cg.tamper_signs(root)


def test_policy_judgement(monkeypatch):
    monkeypatch.setenv("GOKVATAN_CLIENT_DIGESTS", "b" * 64 + ", kisa")
    pol = ClientPolicy.from_env(own_digest=OWN)
    assert pol.approved == {OWN: __version__, "b" * 64: ""}
    assert pol.judge({"version": __version__, "digest": OWN}).status == "approved"
    assert pol.judge({"version": "4.9.0", "digest": "b" * 64}).status == "approved"
    v = pol.judge({"version": __version__, "digest": "c" * 64})
    assert v.status == "tampered" and v.record and not pol.blocks(v)
    assert pol.judge({"version": "9.9.9", "digest": "c" * 64}).status == "unknown"
    assert pol.judge(None).status == "unknown"
    pol.mode = "enforce"
    assert pol.blocks(pol.judge({"version": __version__, "digest": "c" * 64}))
    assert not pol.blocks(pol.judge({"version": __version__, "digest": OWN}))
    pol.min_version = "99.0"
    v = pol.judge({"version": __version__, "digest": OWN})
    assert v.status == "outdated" and pol.blocks(v) and "99.0" in v.reason
    off = ClientPolicy(mode="off")
    assert off.judge({"version": "1", "digest": "c" * 64}).status == "off"
    assert not off.judge({"version": "1", "digest": "", "signs": []}).record
    monkeypatch.setenv("GOKVATAN_CLIENT_CHECK", "sert")
    with pytest.raises(ValueError):
        ClientPolicy.from_env(own_digest=OWN)


@pytest.fixture
def srv(tmp_path):
    started = []

    def start(policy):
        db = ServerDB(tmp_path / f"srv{len(started)}" / "gv.db")
        t = ServerThread(db, clients=policy).start()
        started.append((t, db))
        rs = RemoteStore(t.url, db.add_station("OPS-01"), cache_dir=tmp_path / f"c{len(started)}")
        acc = AccountStore(store=rs)
        acc.create(ADMIN[0], ADMIN[1], "admin", ADMIN[3], by="first-run")
        return db, rs, acc
    yield start
    for t, db in started:
        t.stop()
        db.close()


def _client(monkeypatch, **kw):
    info = {"version": __version__, "digest": cg.build_digest(), "signs": [], "hardening": []}
    info.update(kw)
    monkeypatch.setattr(cg, "client_info", lambda: dict(info))


def _events(db, name):
    return [r for r in db.all_rows("audit") if r["event"] == name]


def test_outdated_client_cannot_log_in(srv, monkeypatch):
    db, rs, acc = srv(ClientPolicy(min_version="99.0.0", approved={cg.build_digest(): __version__}))
    assert rs.call("GET", "/v2/status", user=False)["client"]["min_version"] == "99.0.0"
    with pytest.raises(AccountError, match="en az 99.0.0"):
        acc.authenticate(ADMIN[0], ADMIN[3])
    assert not rs.token and not acc.unavailable
    ev = _events(db, "CLIENT_INTEGRITY")
    assert len(ev) == 1 and ev[0]["details"]["status"] == "outdated" and ev[0]["details"]["blocked"]
    assert not _events(db, "LOGIN") and not _events(db, "LOGIN_FAIL")      # PIN denetimine ulaşmadı


def test_tampered_client_reported_then_enforced(srv, monkeypatch):
    db, rs, acc = srv(ClientPolicy(mode="report", approved={OWN: __version__}))
    _client(monkeypatch, digest="d" * 64)
    acc.authenticate(ADMIN[0], ADMIN[3])                        # report: kayda geçer, oturum açılır
    acc.authenticate(ADMIN[0], ADMIN[3])                        # aynı bulgu saatte bir kez yazılır
    ev = _events(db, "CLIENT_INTEGRITY")
    assert len(ev) == 1 and ev[0]["details"]["status"] == "tampered" and not ev[0]["details"]["blocked"]
    assert ev[0]["details"]["station"] == "OPS-01" and ev[0]["details"]["digest"] == "d" * 16
    note = [r for r in db.all_rows("notify") if r.get("event") == "BILDIRIM"]
    assert note and note[-1]["details"]["category"] == "integrity" and "OPS-01" in note[-1]["details"]["subject"]
    found = threats.analyze(db.all_rows("audit"))
    assert any(f.category == "İstemci programı değiştirilmiş" and f.severity == "YÜKSEK" for f in found)

    db2, rs2, acc2 = srv(ClientPolicy(mode="enforce", approved={OWN: __version__}))
    with pytest.raises(AccountError, match="onaylı kurulumundan farklı"):
        acc2.authenticate(ADMIN[0], ADMIN[3])
    _client(monkeypatch, version="9.9.9", digest="e" * 64)
    with pytest.raises(AccountError, match="onaylı değil"):
        acc2.authenticate(ADMIN[0], ADMIN[3])
    st = [e["details"]["status"] for e in _events(db2, "CLIENT_INTEGRITY")]
    assert st == ["tampered", "unknown"] and not _events(db2, "LOGIN")
    _client(monkeypatch, digest=OWN)
    acc2.authenticate(ADMIN[0], ADMIN[3])                       # onaylı özet: giriş açık


def test_tamper_signs_reach_the_audit_log(srv, monkeypatch):
    db, rs, acc = srv(ClientPolicy(approved={cg.build_digest(): __version__}))
    _client(monkeypatch)                                        # işaretsiz istemci (ölçüm aracı izleyici olarak
    acc.authenticate(ADMIN[0], ADMIN[3])                        # bağlıysa gerçek denetim "debugger" görür)
    assert not _events(db, "CLIENT_INTEGRITY")                  # onaylı ve işaretsiz giriş kaydı şişirmez
    _client(monkeypatch, signs=["env:PYTHONPATH", "debugger"], hardening=["elevated"])
    acc.authenticate(ADMIN[0], ADMIN[3])
    d = _events(db, "CLIENT_INTEGRITY")[-1]["details"]
    assert d["status"] == "approved" and d["signs"] == ["env:PYTHONPATH", "debugger"] and d["hardening"] == ["elevated"]
    f = [f for f in threats.analyze(db.all_rows("audit")) if f.category == "İstemcide kurcalama işareti"]
    assert f and "hata ayıklayıcı" in f[0].detail


def test_machine_wide_station_config(tmp_path, monkeypatch):
    import json as _json
    from cockpit_ai import paths, store as st
    machine = paths.machine_station_file()
    assert machine.parent.name == "makine" and not machine.exists()
    st.save_station_config({"mode": "local"})                  # yönetilmeyen: kullanıcı ayarı yazılır
    assert st.load_station_config() == {"mode": "local"}
    machine.parent.mkdir(parents=True)
    machine.write_text(_json.dumps({"mode": "server", "url": "https://gv.kurum.local:8790", "key": "k" * 43}))
    cfg = st.load_station_config()
    assert cfg["managed"] and cfg["url"] == "https://gv.kurum.local:8790" and cfg["managed_file"] == str(machine)
    with pytest.raises(st.StationManaged):
        st.save_station_config({"mode": "local"})
    monkeypatch.setattr(st.RemoteStore, "_start_sync", lambda self: None)     # arka plan bağlantısı kurulmasın
    st.reset_store()
    assert isinstance(st.get_store(), st.RemoteStore)          # bilgisayar ayarı kullanıcı ayarına baskın
    machine.write_text("{bozuk")
    assert st.load_station_config()["mode"] == "invalid"
    st.reset_store()
    assert isinstance(st.get_store(), st.LocalStore)


def test_python_e_flag_silences_env_signs(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/tmp/x")
    monkeypatch.setattr(cg.sys, "flags", types.SimpleNamespace(ignore_environment=1))
    assert not [s for s in cg.tamper_signs() if s.startswith("env:")]
