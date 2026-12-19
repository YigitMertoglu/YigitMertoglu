"""Vardiya devir teslimi: rol kapsamı, PIN onayı, zincirli kayıt, PDF."""
import pytest

from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.comms import CommsLog
from cockpit_ai.permissions import Actor
from gokvatan import handover
from gokvatan.ops import OpsEngine


@pytest.fixture
def staff():
    s = AccountStore()
    s.create("1001", "Ayşe Yönetici", "admin", "482915")
    s.create("2001", "Kerem Kule", "atc", "739164", by="1001")
    s.create("2002", "Selin Kule", "atc", "615283", by="1001")
    s.create("3001", "Deniz Siber", "cybersecurity", "927461", by="1001")
    return s


def test_snapshot_respects_role(staff):
    atc = Actor("2001", "Kerem Kule", "atc")
    cyber = Actor("3001", "Deniz Siber", "cybersecurity")
    ops = OpsEngine()
    CommsLog().record(atc, "Telsiz (VHF)", "Gelen", "THY1923", "Yakıt durumu", "Minimum yakıt bildirdi", "TK1923", "Acil")
    s1 = handover.snapshot(atc, ops)
    assert {"alerts", "zones", "emergencies", "flights", "comms"} <= set(s1["sections"])
    assert "security" not in s1["sections"]
    assert s1["sections"]["comms"][0]["level"] == "WARNING"
    s2 = handover.snapshot(cyber, ops)
    assert "security" in s2["sections"] and "alerts" not in s2["sections"]


def test_sign_requires_same_role_and_pin(staff, tmp_path):
    atc = Actor("2001", "Kerem Kule", "atc")
    snap = handover.snapshot(atc, OpsEngine())
    with pytest.raises(handover.HandoverError):
        handover.sign(atc, "2001", "739164", snap, accounts=staff)          # kendine devir
    with pytest.raises(handover.HandoverError):
        handover.sign(atc, "2002", "000000", snap, accounts=staff)          # yanlış PIN
    with pytest.raises(handover.HandoverError):
        handover.sign(atc, "3001", "927461", snap, accounts=staff)          # farklı rol
    rec = handover.sign(atc, "2002", "615283", snap, "Pist 05 ILS kalibrasyonu sürüyor.",
                        ["TK1923 için itfaiye hazır bekliyor", ""], accounts=staff)
    assert rec["to_name"] == "Selin Kule" and rec["tasks"] == ["TK1923 için itfaiye hazır bekliyor"]
    assert len(rec["ref"]) == 12
    events = [r["event"] for r in AuditLog().read()]
    assert "HANDOVER_SIGNED" in events and "HANDOVER_REFUSED" in events
    assert AuditLog(log="handover").verify()[0]
    pdf = handover.make_pdf(rec, tmp_path)
    assert pdf.exists() and pdf.read_bytes()[:4] == b"%PDF"


def test_history_visibility_and_period(staff):
    atc = Actor("2001", "Kerem Kule", "atc")
    cyber = Actor("3001", "Deniz Siber", "cybersecurity")
    admin = Actor("1001", "Ayşe Yönetici", "admin")
    handover.sign(atc, "2002", "615283", handover.snapshot(atc), accounts=staff)
    assert len(handover.records(atc)) == 1
    assert handover.records(cyber) == []
    assert len(handover.records(admin)) == 1
    last = handover.last_record("atc")
    assert handover.period_start("atc").isoformat(timespec="seconds") == last["ts"][:19]
