"""Dört göz ilkesi: kritik işlemlerde (rol değişikliği, hesap silme, erişim politikası) ikinci yetkili onayı."""
import pytest

from cockpit_ai.accounts import AccountError, AccountStore, CosignRequired
from cockpit_ai.audit import AuditLog
from cockpit_ai.policy import PolicyError, SecurityPolicy

A1 = ("1001", "Ayşe Yılmaz", "admin", "482915")
A2 = ("1002", "Burak Şen", "admin", "739164")
CY = ("4401", "Deniz Ak", "cybersecurity", "602915")
ATC = ("2201", "Mert Kaya", "atc", "284719")


def _people(*people):
    s = AccountStore()
    for sid, name, role, pin in people:
        s.create(sid, name, role, pin, by="test", must_change_pin=False)
    return AccountStore()


def _events(name):
    return [r for r in AuditLog().read() if r["event"] == name]


def test_enabling_requires_two_authorised_people():
    _people(A1, ATC)
    with pytest.raises(PolicyError, match="en az iki"):
        SecurityPolicy(four_eyes=True).save(A1[0], AuditLog())
    _people(CY)                                          # siber güvenlik de politika yetkisine sahip
    SecurityPolicy(four_eyes=True).save(A1[0], AuditLog())    # ilkeyi açmak onay gerektirmez
    assert SecurityPolicy.load().four_eyes


def test_role_change_needs_second_admin():
    s = _people(A1, A2, CY, ATC)
    SecurityPolicy(four_eyes=True).save(A1[0], AuditLog())
    with pytest.raises(CosignRequired):
        s.set_role(ATC[0], "admin", by=A1[0])
    with pytest.raises(AccountError, match="farklı"):
        s.set_role(ATC[0], "admin", by=A1[0], cosign={"staff_id": A1[0], "pin": A1[3]})
    with pytest.raises(AccountError, match="yetkisi yok"):          # siber güvenlik personel yönetemez
        s.set_role(ATC[0], "admin", by=A1[0], cosign={"staff_id": CY[0], "pin": CY[3]})
    with pytest.raises(AccountError, match="PIN hatalı"):
        s.set_role(ATC[0], "admin", by=A1[0], cosign={"staff_id": A2[0], "pin": "000001"})
    assert AccountStore().accounts[ATC[0]].role == "atc"
    s.set_role(ATC[0], "ground", by=A1[0], cosign={"staff_id": A2[0], "pin": A2[3]})
    assert AccountStore().accounts[ATC[0]].role == "ground"
    ev = _events("ROLE_CHANGE")[-1]
    assert ev["actor"] == A1[0] and ev["details"]["approved_by"] == A2[0]
    assert [e["details"]["purpose"] for e in _events("PIN_VERIFY")][-1] == "cosign"


def test_delete_and_policy_change_need_cosign():
    s = _people(A1, A2, CY, ATC)
    SecurityPolicy(four_eyes=True).save(A1[0], AuditLog())
    with pytest.raises(CosignRequired):
        s.delete(ATC[0], by=A1[0])
    s.delete(ATC[0], by=A1[0], cosign={"staff_id": A2[0], "pin": A2[3]})
    assert ATC[0] not in AccountStore().accounts
    assert _events("ACCOUNT_DELETE")[-1]["details"]["approved_by"] == A2[0]
    with pytest.raises(CosignRequired):
        SecurityPolicy(four_eyes=True, max_failed=4).save(CY[0], AuditLog())
    SecurityPolicy(four_eyes=True, max_failed=4).save(CY[0], AuditLog(), cosign={"staff_id": A1[0], "pin": A1[3]})
    ch = _events("POLICY_CHANGE")[-1]
    assert ch["details"]["max_failed"] == "5 -> 4" and ch["details"]["approved_by"] == A1[0]
    with pytest.raises(CosignRequired):                  # ilkeyi kapatmak da onay ister
        SecurityPolicy(four_eyes=False, max_failed=4).save(CY[0], AuditLog())
    SecurityPolicy(four_eyes=False, max_failed=4).save(CY[0], AuditLog(), cosign={"staff_id": A2[0], "pin": A2[3]})
    assert not SecurityPolicy.load().four_eyes
    s.set_role(CY[0], "ops", by=A1[0])                   # ilke kapalı: onay gerekmez
    assert "approved_by" not in _events("ROLE_CHANGE")[-1]["details"]


def test_policy_field_validation():
    with pytest.raises(PolicyError):
        SecurityPolicy(four_eyes="evet").validate()
    assert SecurityPolicy().four_eyes is False
