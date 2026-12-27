"""Emniyet Yönetim Sistemi: bildirim, anonimlik, risk matrisi, faaliyet, kapanış, göstergeler, PDF."""
from datetime import date, datetime, timedelta

import pytest

from cockpit_ai import notify
from cockpit_ai.accounts import AccountStore
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor, AuthorizationError
from gokvatan import sms

ADMIN = Actor("1001", "Ayşe Yönetici", "admin")
SAFETY = Actor("4001", "Okan Emniyet", "safety")
ATC = Actor("2001", "Kerem Kule", "atc")
GROUND = Actor("2601", "Emre Apron", "ground")


@pytest.fixture
def staff():
    s = AccountStore()
    s.create("1001", "Ayşe Yönetici", "admin", "482915")
    s.create("4001", "Okan Emniyet", "safety", "739164", by="1001")
    s.create("2001", "Kerem Kule", "atc", "615283", by="1001")
    s.create("2601", "Emre Apron", "ground", "927461", by="1001")
    return s


def _report(actor=ATC, anonymous=False, **kw):
    args = dict(occurred=datetime.now() - timedelta(hours=2), location="LTFM pist 35L / B3 bekleme noktası",
                category="Pist ihlali (runway incursion)", title="Araç izinsiz pist emniyet alanına girdi",
                description="Takeoff izni verilmiş TK1846 kalkışı sırasında FOD aracı B3'ten pist emniyet alanına girdi.",
                immediate="Kalkış iptal edildi, araç çıkarıldı.", flight="tk1846", anonymous=anonymous)
    args.update(kw)
    return sms.submit(actor, **args)


def test_risk_matrix_matches_icao():
    assert sms.tolerability("5A") == "intolerable" and sms.tolerability("3A") == "intolerable"
    assert sms.tolerability("3B") == "tolerable" and sms.tolerability("1A") == "tolerable"
    assert sms.tolerability("1E") == "acceptable" and sms.tolerability("2D") == "acceptable"
    cells = [f"{p}{s}" for p in sms.PROBABILITY for s in sms.SEVERITY]
    assert len(cells) == 25
    assert sum(sms.tolerability(c) == "intolerable" for c in cells) == 6
    assert sum(sms.tolerability(c) == "acceptable" for c in cells) == 7
    with pytest.raises(sms.SmsError):
        sms.risk_index(6, "A")


def test_submit_validation_and_visibility(staff):
    with pytest.raises(sms.SmsError):
        _report(category="Yok")
    with pytest.raises(sms.SmsError):
        _report(title=" ")
    with pytest.raises(sms.SmsError):
        _report(occurred=datetime.now() + timedelta(days=1))
    rep = _report()
    assert rep["id"].startswith("EYS-") and rep["flight"] == "TK1846" and rep["reporter_id"] == "2001"
    other = _report(GROUND, title="Apron aracı kanat ucuna yaklaştı", category="Apron / yer operasyonu, araç-uçak teması")
    assert [r["id"] for r in sms.reports(ATC)] == [rep["id"]]               # kendi bildirimi
    assert {r["id"] for r in sms.reports(SAFETY)} == {rep["id"], other["id"]}
    with pytest.raises(AuthorizationError):
        sms.get(ATC, other["id"])
    assert sms.lookup(ATC, other["id"])["status"] == "Yeni"                # numarayla yalnızca durum
    assert "description" not in sms.lookup(ATC, other["id"])
    assert AuditLog(log="sms").verify()[0]


def test_anonymous_report_has_no_identity(staff):
    rep = _report(GROUND, anonymous=True)
    row = AuditLog(log="sms").read()[-1]
    assert row["actor"] == sms.ANON
    flat = str(row)
    assert "2601" not in flat and "Emre" not in flat and "ground" not in flat and "host" not in row["details"]
    assert sms.reports(GROUND) == []                    # anonim bildirim kişiye bağlanmaz
    assert sms.lookup(GROUND, rep["id"])["id"] == rep["id"]
    assert sms.get(SAFETY, rep["id"])["anonymous"] is True
    notify.wait_idle()
    n = [r for r in notify._log().read() if r["event"] == notify.EVENT][-1]["details"]
    assert n["category"] == "sms" and "Emre" not in str(n) and not n["host"]


def test_only_manager_assesses_and_intolerable_notifies(staff):
    rep = _report()
    with pytest.raises(AuthorizationError):
        sms.assess(ATC, rep["id"], 4, "B", hazard="Pist ihlali")
    with pytest.raises(sms.SmsError):
        sms.assess(SAFETY, rep["id"], 3, "B", stage="residual")            # önce ilk risk
    with pytest.raises(sms.SmsError):
        sms.assess(SAFETY, rep["id"], 4, "B")                               # tehlike tanımı zorunlu
    a = sms.assess(SAFETY, rep["id"], 4, "B", hazard="Pist emniyet alanına izinsiz araç girişi",
                   factors="B3 stop-bar arızalı; araç telsizi farklı frekansta")
    assert a["index"] == "4B" and a["tolerability"] == "intolerable"
    notify.wait_idle()
    cats = [(r["details"] or {}).get("category") for r in notify._log().read() if r["event"] == notify.EVENT]
    assert "sms_risk" in cats
    assert any(r["event"] == "SMS_RISK" for r in AuditLog().read())


def test_actions_and_close_rules(staff):
    rid = _report()["id"]
    with pytest.raises(sms.SmsError):
        sms.add_action(SAFETY, rid, "Stop-bar onarımı", "2601", date.today() + timedelta(days=7), accounts=staff)
    sms.assess(SAFETY, rid, 4, "B", hazard="Pist ihlali")
    with pytest.raises(sms.SmsError):
        sms.add_action(SAFETY, rid, "Geçmiş tarih", "2601", date.today() - timedelta(days=1), accounts=staff)
    with pytest.raises(sms.SmsError):
        sms.add_action(SAFETY, rid, "Yok personel", "9999", date.today(), accounts=staff)
    a1 = sms.add_action(SAFETY, rid, "B3 stop-bar onarımı ve haftalık kontrol", "2601",
                        date.today() + timedelta(days=7), accounts=staff)
    a2 = sms.add_action(SAFETY, rid, "Apron araç sürücülerine pist güvenliği eğitimi", "2001",
                        date.today() + timedelta(days=14), kind="Önleyici", accounts=staff)
    assert a1["id"] == f"{rid}-F1" and a2["id"] == f"{rid}-F2"
    snap = sms.snapshot()
    assert sms.status(snap, snap.reports[rid]) == sms.ST_ACTION
    with pytest.raises(sms.SmsError):
        sms.close(SAFETY, rid, "erken")
    with pytest.raises(AuthorizationError):
        sms.set_action(ATC, a1["id"], "done", "yaptım")                    # sorumlusu değil
    with pytest.raises(AuthorizationError):
        sms.set_action(GROUND, a1["id"], "cancelled", "gerek yok")         # iptal yalnız yönetici
    with pytest.raises(sms.SmsError):
        sms.set_action(GROUND, a1["id"], "done", "")                       # açıklama zorunlu
    sms.set_action(GROUND, a1["id"], "done", "Stop-bar lambaları değiştirildi, test edildi.")
    sms.set_action(SAFETY, a2["id"], "cancelled", "Eğitim yıllık programa alındı.")
    assert [a["id"] for a in sms.my_actions(GROUND)] == [a1["id"]]
    snap = sms.snapshot()
    assert sms.status(snap, snap.reports[rid]) == sms.ST_ASSESSED          # artık risk eksik
    assert any("artık" in b for b in sms.close_blockers(snap, snap.reports[rid]))
    sms.assess(SAFETY, rid, 2, "B", stage="residual", hazard="Pist ihlali")
    snap = sms.snapshot()
    assert sms.status(snap, snap.reports[rid]) == sms.ST_READY
    assert sms.current_risk(snap.reports[rid])["index"] == "2B"
    sms.add_note(SAFETY, rid, "Kule ve apron kayıtları incelendi.")
    sms.close(SAFETY, rid, "Stop-bar onarıldı; artık risk tolere edilebilir.")
    snap = sms.snapshot()
    rep = snap.reports[rid]
    assert sms.status(snap, rep) == sms.ST_CLOSED and rep["notes"] and len(rep["history"]) >= 7
    with pytest.raises(sms.SmsError):
        sms.assess(SAFETY, rid, 1, "E")
    sms.reopen(SAFETY, rid, "Aynı noktada tekrar ihlal")
    assert sms.snapshot().reports[rid]["state"] == "open"


def test_acceptable_risk_closes_without_actions_and_reject(staff):
    rid = _report(title="Telsizde kısa süreli parazit", category="İletişim / telsiz")["id"]
    sms.assess(SAFETY, rid, 2, "E", hazard="Kısa süreli telsiz paraziti")
    sms.close(SAFETY, rid, "Tekrarı izlenecek.")
    rid2 = _report(title="Mükerrer bildirim")["id"]
    sms.reject(SAFETY, rid2, f"{rid} ile aynı olay")
    snap = sms.snapshot()
    assert sms.status(snap, snap.reports[rid2]) == sms.ST_REJECTED


def test_overdue_notified_once_per_day(staff):
    rid = _report()["id"]
    sms.assess(SAFETY, rid, 3, "C", hazard="Pist ihlali")
    a = sms.add_action(SAFETY, rid, "Stop-bar onarımı", "2601", date.today(), accounts=staff)
    later = date.today() + timedelta(days=3)
    assert sms.check_overdue(date.today()) == []
    assert sms.check_overdue(later) == [a["id"]]
    notify.wait_idle()
    assert sms.check_overdue(later) == []                                  # aynı gün tekrar yok
    assert sms.is_overdue(sms.snapshot().actions[a["id"]], later)


def test_indicators_and_pdfs(staff, tmp_path):
    r1 = _report()["id"]
    r2 = _report(GROUND, anonymous=True, category="Yabancı madde (FOD)", title="Apron 3'te cıvata")["id"]
    sms.assess(SAFETY, r1, 4, "B", hazard="Pist ihlali")
    sms.assess(SAFETY, r2, 2, "D", hazard="FOD")
    sms.add_action(SAFETY, r1, "Stop-bar onarımı", "2601", date.today() + timedelta(days=5), accounts=staff)
    sms.close(SAFETY, r2, "FOD temizlendi.")
    with pytest.raises(AuthorizationError):
        sms.indicators(ATC)
    ind = sms.indicators(SAFETY)
    assert ind["total"] == 2 and ind["anonymous"] == 1 and ind["open"] == 1
    assert ind["matrix_all"]["4B"] == 1 and ind["matrix_open"] == {"4B": 1}
    assert ind["months"][-1][2] == 2 and len(ind["months"]) == 12
    assert ind["actions_open"] == 1 and ind["assessed_on_time"] == (2, 2)
    p1 = sms.make_report_pdf(SAFETY, r1, tmp_path)
    p2 = sms.make_period_pdf(ADMIN, 12, tmp_path)
    assert p1.read_bytes()[:4] == b"%PDF" and p2.read_bytes()[:4] == b"%PDF"
    with pytest.raises(AuthorizationError):
        sms.make_report_pdf(ATC, r1, tmp_path)


def test_parse_helpers():
    assert sms.parse_dt("19.12.2026 14:30") == datetime(2026, 12, 19, 14, 30)
    assert sms.parse_date("31.12.2026") == date(2026, 12, 31)
    with pytest.raises(sms.SmsError):
        sms.parse_dt("dün")
