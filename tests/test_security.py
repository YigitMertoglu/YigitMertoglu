"""Rol bazlı erişim, güvenlik politikası, oturumlar, görüşme kaydı, köprü güvenlik duvarı, bütünlük ve tehdit analizi."""
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import pytest

from cockpit_ai import bridge, integrity, paths, threats
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CommsError, CommsLog
from cockpit_ai.firewall import Firewall, FirewallConfig, FirewallError
from cockpit_ai.permissions import PERMISSIONS, ROLES, Actor, AuthorizationError
from cockpit_ai.policy import PolicyError, SecurityPolicy, this_station
from cockpit_ai.sessions import SessionRegistry


# ---------------------------------------------------------------- RBAC
def test_admin_has_every_permission_and_roles_are_known():
    assert ROLES["admin"][1] == frozenset(PERMISSIONS)
    for role, (_label, perms) in ROLES.items():
        assert perms <= set(PERMISSIONS), role


def test_cybersecurity_scope_is_limited():
    cyber = Actor("3001", "Siber", "cybersecurity")
    for p in ("security.view", "security.manage", "session.revoke", "accounts.unlock", "records.logins", "audit.view"):
        assert cyber.can(p)
    for p in ("admin.users", "radar.view", "flights.manage", "records.comms", "records.emergency"):
        assert not cyber.can(p)


def test_only_admin_reads_all_comms():
    assert [r for r, (_l, p) in ROLES.items() if "records.comms" in p] == ["admin"]
    assert all("comms.log" in p for _l, p in ROLES.values())


# ---------------------------------------------------------------- politika
def test_policy_validation_and_audit():
    pol = SecurityPolicy()
    pol.max_failed = 2
    with pytest.raises(PolicyError):
        pol.validate()
    pol = SecurityPolicy(max_failed=3, workstation_allowlist=["ops-01", "OPS-01", " "])
    audit = AuditLog()
    diff = pol.save("3001", audit)
    assert "max_failed" in diff and SecurityPolicy.load().workstation_allowlist == ["ops-01"]
    assert audit.read()[-1]["event"] == "POLICY_CHANGE"


def test_policy_off_hours_wraps_midnight():
    pol = SecurityPolicy(off_hours_start=22, off_hours_end=6)
    assert pol.is_off_hours(23) and pol.is_off_hours(3) and not pol.is_off_hours(12)


def test_store_uses_policy_lockout():
    SecurityPolicy(max_failed=3, lock_seconds=120).save("x")
    s = AccountStore()
    s.create("1001", "Kişi", "ops", "582047")
    for _ in range(2):
        with pytest.raises(AccountError):
            s.authenticate("1001", "000001")
    with pytest.raises(AccountError, match="3 hatalı"):
        s.authenticate("1001", "000001")
    assert s.is_locked("1001")


def test_workstation_allowlist_blocks_other_stations():
    s = AccountStore()
    s.create("1001", "Kişi", "ops", "582047")
    SecurityPolicy(workstation_allowlist=["baska-istasyon"]).save("x")
    with pytest.raises(AccountError, match="istasyon"):
        s.authenticate("1001", "582047")
    SecurityPolicy(workstation_allowlist=[this_station()]).save("x")
    assert s.authenticate("1001", "582047").staff_id == "1001"
    ok = [r for r in AuditLog().read() if r["event"] == "LOGIN_OK"][-1]
    assert ok["details"]["host"] == this_station()


def test_pin_expiry_forces_change():
    s = AccountStore()
    s.create("1001", "Kişi", "ops", "582047")
    old = (datetime.now() - timedelta(days=400)).isoformat(timespec="seconds")
    s._txn(lambda: setattr(s.accounts["1001"], "pin_changed", old))
    s.authenticate("1001", "582047")
    assert s.accounts["1001"].must_change_pin
    s.change_pin("1001", "582047", "691358")
    assert not s.accounts["1001"].must_change_pin


def test_unlock_purpose_does_not_count_as_login():
    s = AccountStore()
    s.create("1001", "Kişi", "ops", "582047")
    s.authenticate("1001", "582047", purpose="unlock")
    evs = [r["event"] for r in AuditLog().read()]
    assert "SESSION_UNLOCK" in evs and "LOGIN_OK" not in evs


# ---------------------------------------------------------------- oturumlar
def test_session_lifecycle_and_revoke():
    reg = SessionRegistry()
    a = Actor("1001", "Kişi", "atc")
    sid = reg.open(a)
    assert reg.heartbeat(sid) == "ok" and len(reg.active()) == 1
    assert reg.revoke(sid, "3001", "Şüpheli etkinlik")
    assert reg.heartbeat(sid) == "revoked"
    reg.close(sid, "revoked")
    assert reg.heartbeat(sid) == "unknown"
    evs = [r["event"] for r in AuditLog().read()]
    assert evs[-3:] == ["SESSION_OPEN", "SESSION_REVOKED", "LOGOUT"][-3:]


def test_session_expiry():
    reg = SessionRegistry()
    sid = reg.open(Actor("1001", "Kişi", "atc"))
    data = json.loads(paths.sessions_file().read_text("utf-8"))
    data[sid]["started"] -= 13 * 3600
    paths.sessions_file().write_text(json.dumps(data), "utf-8")
    assert reg.heartbeat(sid, SecurityPolicy(session_max_hours=12)) == "expired"


# ---------------------------------------------------------------- görüşme kaydı
def test_comms_visibility_and_chain():
    log = CommsLog()
    atc = Actor("1002", "Kontrolör", "atc")
    ground = Actor("1003", "Yer", "ground")
    admin = Actor("1000", "Yönetici", "admin")
    log.record(atc, "Telsiz (VHF)", "Gelen", "THY123", "Seviye talebi", "FL360 talep edildi, FL340 verildi.", "thy123")
    log.record(ground, "Telefon", "Giden", "Apron", "Merdiven", "Kapı 204 merdiven talebi.", priority="Öncelikli")
    assert len(log.entries(atc)) == 1 and log.entries(atc)[0]["details"]["flight"] == "THY123"
    assert len(log.entries(admin)) == 2 and len(log.entries(admin, only_own=True)) == 0
    assert log.verify()[0]
    with pytest.raises(CommsError):
        log.record(atc, "Güvercin", "Gelen", "X", "Y", "Z")
    with pytest.raises(AuthorizationError):
        log.entries(Actor("9", "Yok", "nope"))
    # ana denetim kaydına içerik değil yalnızca başvuru yazılır
    rec = [r for r in AuditLog().read() if r["event"] == "COMMS_RECORD"][0]
    assert "summary" not in rec["details"] and len(rec["details"]["ref"]) == 12


# ---------------------------------------------------------------- güvenlik duvarı
def test_firewall_rules():
    FirewallConfig(rate_per_min=10, endpoints={**FirewallConfig().endpoints, "/api/ftl": False}).save("x")
    fw = Firewall()
    assert fw.check("10.0.0.5", "/api/flights")[1] == "ip"
    assert fw.check("127.0.0.1", "/api/ftl")[1] == "endpoint"
    results = [fw.check("127.0.0.1", "/api/flights", now=1000.0 + i)[0] for i in range(11)]
    assert results[:10] == [True] * 10 and results[10] is False
    assert fw.check("127.0.0.1", "/api/flights", now=1100.0)[0]        # pencere kaydı
    cfg = FirewallConfig.load()
    cfg.lockdown = True
    cfg.save("x")
    assert fw.check("127.0.0.1", "/api/flights", now=2000.0)[1] == "lockdown"
    assert fw.check("127.0.0.1", "/api/health", now=2000.0)[0]
    with pytest.raises(FirewallError):
        FirewallConfig(allow_ips=["999.1.1.1"]).validate()
    with pytest.raises(FirewallError):
        FirewallConfig(allow_ips=[]).validate()


@pytest.fixture
def live_bridge():
    srv = bridge.make_server(0)          # token dosyadan okunur
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _get(url, token=None):
    req = urllib.request.Request(url, headers={"X-Bridge-Token": token} if token else {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


def test_bridge_token_rotation_and_lockdown(live_bridge):
    old = bridge.load_token()
    assert _get(live_bridge + "/api/airports", old) == 200
    new = bridge.rotate_token("3001")
    assert new != old and bridge.token_fingerprint(new) != bridge.token_fingerprint(old)
    with pytest.raises(urllib.error.HTTPError) as ei:
        _get(live_bridge + "/api/airports", old)
    assert ei.value.code == 401
    assert _get(live_bridge + "/api/airports", new) == 200
    cfg = FirewallConfig.load()
    cfg.lockdown = True
    cfg.save("3001")
    with pytest.raises(urllib.error.HTTPError) as ei:
        _get(live_bridge + "/api/airports", new)
    assert ei.value.code == 503
    assert _get(live_bridge + "/api/health") == 200
    denied = [r for r in AuditLog().read() if r["event"] == "BRIDGE_DENIED"]
    assert {d["details"]["reason"] for d in denied} == {"token", "lockdown"}


# ---------------------------------------------------------------- bütünlük
def test_integrity_baseline_detects_changes(tmp_path):
    root = tmp_path / "app"
    (root / "gokvatan").mkdir(parents=True)
    (root / "main.py").write_text("print(1)")
    (root / "gokvatan" / "a.py").write_text("x = 1")
    base = tmp_path / "base.json"
    audit = AuditLog()
    assert integrity.save_baseline("3001", audit, root=root, path=base) == 2
    assert integrity.check(root, base).ok
    (root / "gokvatan" / "a.py").write_text("x = 2")
    (root / "gokvatan" / "b.py").write_text("")
    (root / "main.py").unlink()
    rep = integrity.check(root, base, audit=audit, by="3001")
    assert not rep.ok and rep.modified == ["gokvatan/a.py"] and rep.added == ["gokvatan/b.py"] and rep.removed == ["main.py"]
    assert audit.read()[-1]["details"]["ok"] is False


def test_integrity_without_baseline():
    rep = integrity.check(path=paths.integrity_file())
    assert not rep.has_baseline and not rep.ok and rep.total > 20


# ---------------------------------------------------------------- tehdit analizi
def _row(ts, actor, event, **d):
    return {"ts": ts.isoformat(timespec="seconds"), "actor": actor, "event": event, "details": d}


def test_threat_rules():
    now = datetime(2026, 12, 18, 14, 0, 0)
    t = now - timedelta(hours=1)
    rows = [_row(now - timedelta(days=3), "1001", "LOGIN_OK", host="ops-01")]
    rows += [_row(t + timedelta(minutes=i), "1001", "LOGIN_FAIL", reason="pin", host="ops-01") for i in range(4)]
    rows += [_row(t, f"99{i}", "LOGIN_FAIL", reason="unknown", host="x") for i in range(3)]
    rows += [_row(t, "1001", "LOGIN_OK", host="laptop-7")]
    rows += [_row(now.replace(hour=2), "1002", "LOGIN_OK", host="ops-02")]
    rows += [_row(t + timedelta(seconds=i), "bridge", "BRIDGE_DENIED", reason="token") for i in range(6)]
    rows += [_row(t, "1000", "ROLE_CHANGE", staff_id="1004", to="admin")]
    found = threats.analyze(rows, SecurityPolicy(), now=now, chain_ok=False, first_bad=7)
    cats = {f.category: f for f in found}
    assert found[0].severity == "KRİTİK"
    assert cats["Kaba kuvvet şüphesi"].severity == "YÜKSEK"
    assert "Sicil taraması" in cats and "Yeni istasyon" in cats and "Mesai dışı giriş" in cats
    assert cats["Köprü erişim reddi"].severity == "YÜKSEK"
    assert cats["Yetki yükseltme"].subject == "1004"


def test_audit_csv_export(tmp_path):
    a = AuditLog()
    a.write("1001", "LOGIN_OK", {"host": "ops-01"})
    out = tmp_path / "k.csv"
    assert a.export_csv(out) == 1
    assert "LOGIN_OK" in out.read_text("utf-8-sig")
