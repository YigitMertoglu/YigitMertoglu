"""E-posta olay bildirimi: kurallar, alıcılar, tekrar engelleme, onay, üst kademeye iletme."""
from datetime import datetime, timedelta

import pytest

from cockpit_ai import notify
from cockpit_ai.accounts import AccountError, AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor

ADMIN = Actor("1001", "Ayşe Yönetici", "admin")
ATC = Actor("2001", "Kerem Kule", "atc")
GROUND = Actor("4001", "Elif Yer", "ground")


class FakeSMTP:
    sent: list = []
    fail = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, user, pw):
        if pw != "gizli":
            raise notify.smtplib.SMTPAuthenticationError(535, b"hata")

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if FakeSMTP.fail:
            raise OSError("bağlantı reddedildi")
        FakeSMTP.sent.append((msg, list(to_addrs)))
        return {}


@pytest.fixture
def setup(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], False
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    notify._recent_keys.clear()
    s = AccountStore()
    s.create("1001", "Ayşe Yönetici", "admin", "482915")
    s.create("2001", "Kerem Kule", "atc", "739164", by="1001")
    s.create("2002", "Selin Kule", "atc", "615283", by="1001")
    s.create("4001", "Elif Yer", "ground", "927461", by="1001")
    s.set_email("1001", "ayse@kurum.gov.tr", "1001")
    s.set_email("2001", "kerem@kurum.gov.tr", "1001")
    notify.save_smtp({"enabled": True, "host": "posta.kurum.gov.tr", "port": 587, "security": "starttls",
                      "user": "gokvatan", "password": "gizli", "sender": "gokvatan@kurum.gov.tr"}, ADMIN)
    return s


def test_email_field_validated_and_masked_in_audit(setup):
    with pytest.raises(AccountError):
        setup.set_email("2002", "gecersiz@", "1001")
    ev = [r for r in AuditLog().read() if r["event"] == "ACCOUNT_EMAIL"][-1]
    assert ev["details"]["email"] == "k***@kurum.gov.tr"
    assert "gizli" not in str(AuditLog().read())          # parola denetim kaydına yazılmaz


def test_emit_sends_to_role_and_dedupes(setup):
    n = notify.emit("fuel", "PC-2214:MAYDAY_FUEL", "PC-2214 MAYDAY FUEL", "Kalan yakıt 1.150 kg", "PC-2214")
    assert n and n["staff"] == ["2001", "2002"]            # ops + atc rolleri; e-postası olan yalnızca 2001
    msg, to = FakeSMTP.sent[-1]
    assert to == ["kerem@kurum.gov.tr"] and msg["Subject"].startswith("[GÖKVATAN ACİL]")
    assert "kerem@" not in msg["To"]                        # alıcılar birbirini görmez
    assert notify.emit("fuel", "PC-2214:MAYDAY_FUEL", "tekrar") is None
    assert len(FakeSMTP.sent) == 1
    rows = AuditLog(log="notify").read()
    assert [r["event"] for r in rows] == ["BILDIRIM", "BILDIRIM_GONDERIM"] and rows[1]["details"]["ok"]
    assert AuditLog(log="notify").verify()[0]


def test_send_failure_is_recorded(setup):
    FakeSMTP.fail = True
    n = notify.emit("traffic", "SIM-01/SIM-02:RA", "TCAS RA SIM-01 / SIM-02")
    st = notify._state(AuditLog(log="notify").read())[n["id"]]
    assert st["sends"][0]["ok"] is False and "reddedildi" in st["sends"][0]["error"]


def test_inbox_visibility_and_ack(setup):
    n = notify.emit("traffic", "X:RA", "TCAS RA")
    assert [x["id"] for x in notify.unacknowledged(ATC)] == [n["id"]]
    assert notify.notifications(GROUND) == []
    assert len(notify.notifications(ADMIN)) == 1            # yönetici tümünü görür
    with pytest.raises(notify.NotifyError):
        notify.acknowledge(GROUND, n["id"])
    notify.acknowledge(ATC, n["id"])
    assert notify.unacknowledged(ATC) == []
    assert notify.notifications(ATC)[0]["acks"][0]["staff_id"] == "2001"


def test_escalation_after_timeout(setup):
    n = notify.emit("emergency", "TK1:ACIL", "TK1 acil durum")
    assert notify.escalate_due() == []                       # süre dolmadı
    later = datetime.now() + timedelta(minutes=6)
    assert notify.escalate_due(later) == [n["id"]]
    assert notify.escalate_due(later) == []                  # bir kez iletilir
    msg, to = FakeSMTP.sent[-1]
    assert to == ["ayse@kurum.gov.tr"] and "ONAYLANMADI" in msg["Subject"]
    assert notify.notifications(ADMIN)[0]["escalated"]["roles"] == ["admin"]
    n2 = notify.emit("emergency", "TK2:ACIL", "TK2 acil durum")
    notify.acknowledge(ATC, n2["id"])
    assert notify.escalate_due(datetime.now() + timedelta(minutes=6)) == []


def test_rules_validation_and_disable(setup):
    rules = notify.load_rules()
    rules["categories"]["airspace"]["enabled"] = False
    rules["categories"]["divert"]["emails"] = ["itfaiye@kurum.gov.tr"]
    with pytest.raises(PermissionError):
        notify.save_rules(rules, ATC)
    notify.save_rules(rules, ADMIN)
    assert notify.emit("airspace", "HVK-09", "Saha ihlali") is None
    notify.emit("divert", "TK-1846", "TK-1846 divert ESB")
    assert "itfaiye@kurum.gov.tr" in FakeSMTP.sent[-1][1]
    bad = notify.load_rules()
    bad["categories"]["divert"]["emails"] = ["yanlis"]
    with pytest.raises(notify.NotifyError):
        notify.save_rules(bad, ADMIN)


def test_smtp_password_kept_and_auth_error(setup):
    notify.save_smtp({"enabled": True, "host": "posta.kurum.gov.tr", "port": 587, "security": "starttls",
                      "user": "gokvatan", "password": "", "sender": "gokvatan@kurum.gov.tr"}, ADMIN)
    assert notify.load_smtp()["password"] == "gizli"
    notify.send_test(ADMIN, "test@kurum.gov.tr")
    notify.save_smtp(dict(notify.load_smtp(), password="yanlis"), ADMIN)
    with pytest.raises(notify.NotifyError, match="parolayı kabul etmedi"):
        notify.send_test(ADMIN, "test@kurum.gov.tr")


def test_post_runs_in_background(setup):
    notify.post("account", "2002", "Hesap kilitlendi: 2002")
    notify.wait_idle()
    assert any(r["event"] == "BILDIRIM" for r in AuditLog(log="notify").read())
