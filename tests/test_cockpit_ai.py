import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from cockpit_ai import paths
from cockpit_ai.accounts import MAX_FAILED, AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.engine import CockpitEngine
from cockpit_ai.permissions import Actor, AuthorizationError, require


# ---------------------------------------------------------------- permissions
def test_rbac_least_privilege():
    ground = Actor("2001", "Yer Personeli", "ground")
    assert ground.can("ground.ops") and not ground.can("radar.view")
    with pytest.raises(AuthorizationError):
        require(ground, "flights.manage")
    require(Actor("1", "Yönetici", "admin"), "flights.manage")
    with pytest.raises(AuthorizationError):
        require(None, "radar.view")


# ---------------------------------------------------------------- accounts
def test_pin_is_hashed_and_login_works():
    s = AccountStore()
    s.create("1001", "Ayşe Yılmaz", "captain", "482913")
    raw = paths.accounts_file().read_text("utf-8")
    assert "482913" not in raw                     # düz metin PIN asla diskte olmamalı
    actor = AccountStore().authenticate("1001", "482913")
    assert actor.role == "captain" and actor.role_label == "Kaptan Pilot"


@pytest.mark.parametrize("pin", ["123456", "111111", "12ab56", "12345", "654321"])
def test_weak_pins_rejected(pin):
    with pytest.raises(AccountError):
        AccountStore().create("1002", "Test", "ops", pin)


def test_lockout_after_failed_attempts():
    s = AccountStore()
    s.create("1003", "Test Kişi", "ops", "582047")
    for _ in range(MAX_FAILED - 1):
        with pytest.raises(AccountError, match="Kalan deneme"):
            s.authenticate("1003", "000001")
    with pytest.raises(AccountError, match="kilitlendi"):
        s.authenticate("1003", "000001")
    with pytest.raises(AccountError, match="kilitli"):
        s.authenticate("1003", "582047")       # doğru PIN bile kilitliyken reddedilir
    s.unlock("1003", by="admin")
    assert s.authenticate("1003", "582047").staff_id == "1003"


def test_last_admin_protected():
    s = AccountStore()
    s.create("9000", "Yönetici", "admin", "905173")
    with pytest.raises(AccountError):
        s.set_active("9000", False, by="9000")
    with pytest.raises(AccountError):
        s.delete("9000", by="9000")
    with pytest.raises(AccountError):
        s.set_role("9000", "ops", by="9000")


def test_reset_pin_forces_change():
    s = AccountStore()
    s.create("1004", "Pilot", "captain", "730194")
    s.reset_pin("1004", "618402", by="9000")
    assert s.accounts["1004"].must_change_pin
    s.change_pin("1004", "618402", "947261")
    assert not s.accounts["1004"].must_change_pin
    assert s.authenticate("1004", "947261")


# ---------------------------------------------------------------- audit
def test_audit_chain_detects_tampering():
    log = AuditLog()
    for i in range(5):
        log.write("u", "EVT", {"i": i})
    assert log.verify() == (True, None, 5)
    lines = log.path.read_text("utf-8").splitlines()
    rec = json.loads(lines[2])
    rec["details"]["i"] = 99                    # geçmiş kaydı değiştir
    lines[2] = json.dumps(rec, ensure_ascii=False)
    log.path.write_text("\n".join(lines) + "\n", "utf-8")
    ok, bad, total = log.verify()
    assert not ok and bad == 3 and total == 5


def test_audit_chain_detects_deletion():
    log = AuditLog()
    for i in range(4):
        log.write("u", "EVT", {"i": i})
    lines = log.path.read_text("utf-8").splitlines()
    del lines[1]
    log.path.write_text("\n".join(lines) + "\n", "utf-8")
    assert log.verify()[0] is False


# ---------------------------------------------------------------- engine
CTX = {
    "flights": [{"ident": "TK-1846", "callsign": "TURKISH 1846", "origin": "ADB", "dest": "IST", "lat": 39.6,
                 "lon": 28.6, "alt": 33000, "gs": 440, "phase": "CRUISE", "fob_kg": 5200, "burn_kgh": 2810,
                 "req_rwy_m": 2200, "fuel_status": "NORMAL", "eta_min": 25}],
    "models": {"Airbus A320": {"fuel_kgh": 2500, "speed_kt": 447, "alt_ft": 39800, "range_nm": 3300,
                               "mtype": "Dar Gövde Yolcu"}},
    "advisories": ["A ↔ B: RA ..."],
    "zones": ["NOTAM T-07 / 42 NM / SFC-UNL"],
}


def eng(role):
    return CockpitEngine(Actor("1", "Test", role), lambda: CTX, use_llm=False)


def test_engine_metar_decoding():
    out = eng("captain").answer("LTAC 181350Z 21020G35KT 4000 TSRA BKN012CB 08/06 Q1009")
    assert "Kategori: IFR" in out     # 4000 m = 2.5 SM < 3 SM → IFR
    assert "21" in out and "Oraj" in out


def test_engine_fuel_plan():
    out = eng("ops").answer("yakıt A320 ESB IST")
    assert "ICAO yakıt planı" in out and "Final rezerv" in out


def test_engine_divert():
    out = eng("captain").answer("acil TK-1846 motor arızası")
    assert "divert önerileri" in out and "UYGUN" in out


def test_engine_role_enforcement():
    assert "YETKİ YOK" in eng("ground").answer("tcas")
    assert "YETKİ YOK" in eng("technical").answer("yakıt A320 ESB IST")
    assert "YETKİ YOK" in eng("captain").answer("denetim")
    assert "RA" in eng("atc").answer("tcas")


def test_engine_ftl_and_mel():
    out = eng("ops").answer("ftl 06:30 4 sektör 11 saat")
    assert "Azami FDP : 12:00" in out
    assert "120 ardışık" in eng("technical").answer("mel")


def test_engine_audit_summary_for_cyber():
    s = AccountStore()
    s.create("1005", "Kişi", "ops", "582047")
    for _ in range(3):
        with pytest.raises(AccountError):
            s.authenticate("1005", "000002")
    out = eng("cybersecurity").answer("denetim")
    assert "BÜTÜN" in out and "1005: 3" in out


# ---------------------------------------------------------------- bridge
@pytest.fixture
def bridge():
    from cockpit_ai.bridge import make_server
    srv = make_server(0, token="t" * 40)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", "t" * 40
    srv.shutdown()
    srv.server_close()


def _req(url, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"X-Bridge-Token": token} if token else {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, json.loads(r.read())


def test_bridge_health_and_auth(bridge):
    base, tok = bridge
    code, data = _req(base + "/api/health")
    assert code == 200 and data["status"] == "ok"
    with pytest.raises(urllib.error.HTTPError) as ei:
        _req(base + "/api/flights")
    assert ei.value.code == 401
    with pytest.raises(urllib.error.HTTPError):
        _req(base + "/api/flights", token="yanlis")


def test_bridge_live_state_and_tools(bridge):
    base, tok = bridge
    paths.live_state_file().write_text(json.dumps({"ts": time.time(), "flights": [{"ident": "X"}],
                                                   "advisories": ["a"], "models": CTX["models"]}), "utf-8")
    code, data = _req(base + "/api/flights", tok)
    assert data["flights"][0]["ident"] == "X" and data["stale"] is False
    code, plan = _req(base + "/api/fuel-plan", tok, {"model_name": "Airbus A320", "origin": "ESB", "dest": "IST"})
    assert plan["feasible"] and plan["total"] > plan["trip"]
    code, m = _req(base + "/api/metar?raw=LTFM%20181350Z%2003012KT%209999%20FEW030%2012/04%20Q1018", tok)
    assert m["category"] == "VFR" and m["runways"]
    code, div = _req(base + "/api/diversion", tok, {"lat": 40.6, "lon": 31.5, "gs_kt": 420, "required_rwy_m": 2500})
    assert div and div[0]["reachable"]
    code, ftl = _req(base + "/api/ftl", tok, {"report": "06:00", "sectors": 2, "minutes": 600})
    assert ftl["max_fdp_min"] == 780


def test_bridge_rejects_bad_input(bridge):
    """Köprü: 64 KB üstü gövde 413, bozuk JSON 400, eksik alan 400, bilinmeyen uç 404; rota aracı çalışır."""
    base, tok = bridge

    def raw(path, data: bytes):
        req = urllib.request.Request(base + path, data=data, method="POST",
                                     headers={"X-Bridge-Token": tok, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as ex:
            return ex.code

    assert raw("/api/fuel-plan", b'{"x": "' + b"a" * 70_000 + b'"}') == 413
    assert raw("/api/fuel-plan", b"{bozuk") == 400
    assert raw("/api/fuel-plan", json.dumps({"origin": "ESB"}).encode()) == 400        # model yok
    assert raw("/api/fuel-plan", json.dumps({"model_name": "Airbus A320", "origin": "XXX",
                                             "dest": "IST"}).encode()) == 400          # bilinmeyen meydan
    assert raw("/api/ftl", json.dumps({"report": "sabah", "minutes": 600}).encode()) == 400
    assert raw("/api/yok", b"{}") == 404
    code, routes = _req(base + "/api/route", tok, {"start": [39.9, 32.8], "end": [41.0, 28.9], "alt_ft": 30000})
    assert code == 200 and routes
    code, adv = _req(base + "/api/advisories", tok)
    assert code == 200 and "advisories" in adv
