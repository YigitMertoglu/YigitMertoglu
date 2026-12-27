"""NOTAM: çözümleme, içe aktarma (N/R/C), saha ve kapanışların uygulamaya yansıması, brifing, gelen klasörü."""
from datetime import datetime, timedelta, timezone

import pytest

from avionics import airports as avair
from avionics import diversion as avdiv
from cockpit_ai import paths
from cockpit_ai.audit import AuditLog
from cockpit_ai.permissions import Actor, AuthorizationError
from gokvatan import config, notam as N
from gokvatan.models import Flight

OPS = Actor("3001", "Selin Harekât", "ops")
ATC = Actor("2001", "Kerem Kule", "atc")
GROUND = Actor("2601", "Emre Apron", "ground")

NOW = N.utcnow().replace(second=0, microsecond=0)        # NOTAM saatleri UTC; uygulama gerçek saati kullanır


def _t(dt: datetime) -> str:
    return dt.strftime("%y%m%d%H%M")


AREA = f"""(A2381/26 NOTAMN
Q) LTAA/QRTCA/IV/BO/W/000/250/3927N03306E025
A) LTAA B) {_t(NOW - timedelta(hours=4))} C) {_t(NOW + timedelta(hours=30))}
D) DAILY 0600-1800
E) TEMPORARY RESTRICTED AREA ACTIVATED DUE TO MILITARY EXERCISE.
F) SFC G) FL250)"""
RWY = f"""A2390/26 NOTAMN
Q) LTBB/QMRLC/IV/NBO/A/000/999/4054N02918E005
A) LTFJ B) {_t(NOW - timedelta(hours=1))} C) {_t(NOW + timedelta(days=2))} EST
E) RWY 06/24 CLOSED DUE TO MAINTENANCE."""
AD = f"""A2391/26 NOTAMR A2390/26
Q) LTBB/QFALC/IV/NBO/A/000/999/4054N02918E005
A) LTFJ B) {_t(NOW - timedelta(hours=1))} C) {_t(NOW + timedelta(days=2))}
E) AD CLOSED DUE TO SNOW REMOVAL."""
ILS = f"""A2400/26 NOTAMN
Q) LTBB/QICAS/I/NBO/A/000/999/4116N02845E005
A) LTFM B) {_t(NOW - timedelta(hours=2))} C) {_t(NOW + timedelta(hours=5))}
E) ILS RWY 35L U/S."""


@pytest.fixture(autouse=True)
def restore_zones():
    yield
    N.apply({})                 # ortak saha listesini özgün hâline döndür


def test_parse_area_notam():
    n = N.parse(AREA)
    assert n.id == "A2381/26" and n.kind == "N" and n.qcode == "QRTCA"
    assert n.subject_text() == "Geçici kısıtlı saha faal"
    assert abs(n.lat - 39.45) < 1e-9 and abs(n.lon - 33.1) < 1e-9 and n.radius_nm == 25
    assert (n.lower_ft, n.upper_ft) == (0, 25_000) and n.limits_text() == "SFC–FL250"
    assert n.is_area and n.schedule == "DAILY 0600-1800"
    assert "MILITARY EXERCISE" in n.text and n.raw.startswith("(A2381/26")
    r = N.parse(RWY)
    assert r.runways() == ["06", "24"] and r.est and r.locations == ["LTFJ"] and not r.is_area
    assert N.parse("B0001/26 NOTAMN\nQ) LTAA/QWMLW/IV/BO/W/000/180/3800N02700E010\nA) LTAA B) 2612270600 "
                   "C) PERM\nE) GUN FIRING\nF) SFC G) 5000FT AMSL").upper_ft == 5000


def test_parse_errors_are_readable():
    with pytest.raises(N.NotamError, match="başlığı"):
        N.parse("bu bir NOTAM değil")
    with pytest.raises(N.NotamError, match="zorunlu"):
        N.parse("A0001/26 NOTAMN\nQ) LTAA/QRTCA/IV/BO/W/000/250/3927N03306E025\nE) metin")
    with pytest.raises(N.NotamError, match="NOTAMR"):
        N.parse("A0002/26 NOTAMR\nA) LTFM B) 2612270600 E) x")
    with pytest.raises(N.NotamError, match="sonra"):
        N.parse("A0003/26 NOTAMN\nA) LTFM B) 2612271200 C) 2612270600\nE) x")
    ok, bad = N.preview(AREA + "\n\nA9999/26 NOTAMN\nA) LTFM B) 26AB\nE) bozuk")
    assert [n.id for n in ok] == ["A2381/26"] and len(bad) == 1


def test_import_replace_cancel_and_duplicates():
    with pytest.raises(AuthorizationError):
        N.import_text(ATC, AREA)
    res = N.import_text(OPS, "\n\n".join([AREA, RWY, ILS]))
    assert res.added == ["A2381/26", "A2390/26", "A2400/26"] and not res.errors
    assert N.import_text(OPS, AREA).duplicates == ["A2381/26"]
    res = N.import_text(OPS, AD)
    assert res.replaced == [("A2391/26", "A2390/26")]
    recs = N.snapshot()
    assert recs["A2390/26"].state(NOW) == "replaced" and recs["A2391/26"].state(NOW) == "active"
    res = N.import_text(OPS, f"A2402/26 NOTAMC A2400/26\nQ) LTBB/QICXX/I/NBO/A/000/999/4116N02845E005\n"
                             f"A) LTFM B) {_t(NOW)}\nE) REF A2400/26 CANCELLED")
    assert res.cancelled == [("A2402/26", "A2400/26")]
    recs = N.snapshot()
    assert recs["A2400/26"].state(NOW) == "cancelled" and recs["A2400/26"].cancelled == "A2402/26"
    assert [n.id for n in N.in_force(recs, NOW)] == ["A2381/26", "A2391/26"]
    assert [r.id for r in N.records(ATC, recs)]
    with pytest.raises(AuthorizationError):
        N.records(GROUND, recs)
    ev = [r["event"] for r in AuditLog().read()]
    assert ev.count("NOTAM_IMPORT") == 3
    assert AuditLog(log="notam").verify()[0]


def test_manual_cancel_requires_reason():
    N.import_text(OPS, AREA)
    with pytest.raises(N.NotamError, match="gerekçe"):
        N.cancel(OPS, "A2381/26", " ")
    N.cancel(OPS, "A2381/26", "NOTAM ofisi telefonla bildirdi")
    rec = N.snapshot()["A2381/26"]
    assert rec.state() == "cancelled" and rec.cancelled == "elle" and "telefon" in rec.cancel_note
    with pytest.raises(N.NotamError, match="zaten"):
        N.cancel(OPS, "A2381/26", "tekrar")


def test_zone_validity_and_schedule_utc():
    n = N.parse("A0100/26 NOTAMN\nQ) LTAA/QRDCA/IV/BO/W/000/250/3927N03306E025\nA) LTAA B) 2612270000 "
                "C) 2612290000\nD) DAILY 0600-1800\nE) DANGER AREA ACTIVE\nF) SFC G) FL250")
    z = N.NotamZone(n)
    assert z.kind == "DANGER" and z.floor_ft == 0 and z.ceiling_ft == 25_000
    assert z.is_active(datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc))              # yürürlükte, gün içi pencere
    assert not z.is_active(datetime(2026, 12, 27, 20, 0, tzinfo=timezone.utc))          # günlük pencere dışı
    assert not z.is_active(datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc))          # B öncesi
    assert not z.is_active(datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc))          # C sonrası


def test_apply_puts_zones_on_map_and_closures_into_divert():
    N.import_text(OPS, "\n\n".join([AREA, RWY, ILS]))
    N.import_text(OPS, AD)
    base = len(N._BASE_ZONES)
    nz, nc = N.apply()
    assert nz == 1 and len(config.ZONES) == base + 1
    assert config.ZONES[-1].name == "A2381/26" and config.ZONE_TITLES["A2381/26"] == "Geçici kısıtlı saha"
    cl = N.current_closures()
    assert cl["LTFJ"].closed and "A2391/26" in cl["LTFJ"].notes[0]
    assert any("ILS" in t for t in cl["LTFM"].notes)
    aps = N.apply_closures(avair.AIRPORTS)
    assert "LTFJ" not in {a.icao for a in aps} and len(aps) == len(avair.AIRPORTS) - 1
    opts = avdiv.advise((40.95, 29.35), 250, 2500, candidates=aps)
    assert all(o.airport.icao != "LTFJ" for o in opts)
    f = Flight("TK-2190", "passenger", "Airbus A321neo", "TURKISH 2190", 39.9, 32.8, 300, 250, 30000, "ESB", "SAW",
               [(40.128, 32.995), (40.9, 29.3)])
    assert "kapalı" in N.flight_warnings([f])["TK-2190"]
    N.apply({})
    assert len(config.ZONES) == base and not N.current_closures()


def test_runway_closure_removes_only_that_runway():
    N.import_text(OPS, RWY)
    N.apply()
    saw = next(a for a in N.apply_closures(avair.AIRPORTS) if a.icao == "LTFJ")
    assert {r[0] for r in saw.runways} == {"04", "22"} and saw.longest_rwy_m == 3500


def test_flight_briefing_and_pdf(tmp_path):
    N.import_text(OPS, "\n\n".join([AREA, RWY, ILS]))
    f = Flight("TK-2190", "passenger", "Airbus A321neo", "TURKISH 2190", 39.9, 32.8, 300, 250, 30000, "ESB", "SAW",
               [(40.128, 32.995), (39.6, 32.6), (40.9, 29.3)])
    b = N.briefing(ATC, f, now=NOW)
    assert [n.id for n in b.arr] == ["A2390/26"] and [n.id for n in b.enroute] == ["A2381/26"] and not b.dep
    with pytest.raises(AuthorizationError):
        N.briefing(GROUND, f, now=NOW)
    pdf = N.briefing_pdf(ATC, f, out_dir=tmp_path, now=NOW)
    assert pdf.exists() and pdf.stat().st_size > 1500 and pdf.name.startswith("GV-PIB-TK-2190")


def test_inbox_folder_is_imported_and_moved():
    inbox = paths.notam_inbox()
    inbox.mkdir(parents=True)
    (inbox / "ais_0001.txt").write_text(AREA + "\n\n" + RWY, encoding="utf-8")
    (inbox / "bozuk.txt").write_text("okunamayan içerik", encoding="utf-8")
    assert N.scan_inbox(ATC) is None                                # yetkisi olmayan istasyon aktarmaz
    res = N.scan_inbox(OPS)
    assert sorted(res.added) == ["A2381/26", "A2390/26"] and len(res.errors) == 1
    assert not list(inbox.glob("*.txt"))
    assert len(list((inbox / "islenen").glob("*ais_0001.txt"))) == 1
    assert len(list((inbox / "hatali").glob("*bozuk.txt"))) == 1
    assert N.snapshot()["A2381/26"].source == "inbox"
    assert N.scan_inbox(OPS) is None


def test_handover_lists_new_and_expiring():
    N.import_text(OPS, "\n\n".join([AREA, ILS]))
    lines = N.handover_lines(datetime.now() - timedelta(hours=1), now=NOW)
    texts = [t for _ts, _ref, t, _lv in lines]
    assert sum(1 for t in texts if t.startswith("Yeni:")) == 2
    assert any(t.startswith("Süresi doluyor") and "ILS" in t for t in texts)
