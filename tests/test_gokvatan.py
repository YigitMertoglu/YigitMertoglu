"""gokvatan paketinin arayüzden bağımsız katmanları."""
import pytest

from gokvatan import mapdata, passenger
from gokvatan.config import BUILTIN_FLIGHTS, type_code
from gokvatan.models import DataMgr, OperationLog, airport_validation_message, describe_record
from gokvatan.ops import OpsEngine


def _engine(tmp_path):
    (tmp_path / "cfg").mkdir()
    return OpsEngine(DataMgr(tmp_path / "cfg"), OperationLog(tmp_path / "ops.jsonl"))


def test_datamgr_seeds_builtin_flights(tmp_path):
    d = DataMgr(tmp_path)
    assert len(d.flights) == len(BUILTIN_FLIGHTS)
    assert d.get("TK-1846").model == "Airbus A321neo"
    assert (tmp_path / "flights.json").exists()


def test_airport_validation():
    assert airport_validation_message("IST") is None
    assert "IATA" in airport_validation_message("Muğla")
    assert airport_validation_message("") is not None


def test_type_codes():
    assert type_code("Airbus A321neo") == "A21N"
    assert len(type_code("Bilinmeyen Uçak 9000")) == 4


def test_ops_engine_raises_tcas_alert_for_training_pair(tmp_path):
    ops = _engine(tmp_path)
    t0 = 1_000_000.0
    seen = set()
    for i in range(120):                       # 60 sn gerçek zaman, ×20 simülasyon
        for a in ops.step(0.5, t0 + i * 0.5):
            seen.add(a.level)
    assert seen & {"TA", "RA", "LOSS"}
    assert ops.worst_level("SIM-01") is not None or "RA" in seen
    ctx = ops.cockpit_context()
    assert len(ctx["flights"]) == len(BUILTIN_FLIGHTS)
    assert any(r["action"] == "TCAS_RA" for r in ops.oplog.tail(200))


def test_airspace_alert_for_flight_inside_notam(tmp_path):
    ops = _engine(tmp_path)
    ops.step(0.5, 2_000_000.0)
    assert any(a.level == "AIRSPACE" and a.ident == "HVK-09" for a in ops.alerts.values())


def test_describe_record_is_human_readable():
    row = describe_record({"timestamp": "2026-01-01T10:00:00", "flight_id": "TK-1", "action": "DIVERT",
                           "details": {"from": "IST", "to": "LTAC", "reason": "Motor arızası", "operator": "1001"}})
    assert row[2] == "Divert" and "IST → LTAC" in row[3]


def test_basemap_contains_turkey():
    base = mapdata.load()
    tur = [p for p in base["land"] if p.name == "TUR"]
    assert tur and any(p.bbox[0] < 27 and p.bbox[2] > 44 for p in tur)


@pytest.mark.parametrize("event,km,domestic,delay,expect", [
    ("Rötar", 350, True, 90, 0),
    ("İptal", 350, True, 0, 100),
    ("İptal", 1200, False, 0, 250),
    ("Uçağa alınmama", 2500, False, 0, 400),
    ("İptal", 4000, False, 0, 600),
])
def test_passenger_compensation(event, km, domestic, delay, expect):
    assert passenger.assess(event, km, domestic, delay).compensation_eur == expect


def test_passenger_care_and_refund_thresholds():
    r = passenger.assess("Rötar", 350, True, 130, passengers=10)
    assert r.care_due and not r.refund_right and r.total_eur == 0
    assert passenger.assess("Rötar", 350, True, 310).refund_right
    assert passenger.assess("İptal", 350, True, 0, extraordinary=True).compensation_eur == 0


def test_pdf_report(tmp_path):
    pytest.importorskip("reportlab")
    from gokvatan.reporting import FlightReport
    d = DataMgr(tmp_path)
    f = d.get("TK-1846")
    p = FlightReport().make(f, d.get_model(f.model), {"name": "Test"}, {"incident_type": "Rötar", "delay_min": 20},
                            out_dir=tmp_path)
    assert p.exists() and p.stat().st_size > 2000


def test_version_has_a_single_source():
    """Ürün sürümü tek yerde tanımlı: gokvatan/__init__.py ile pyproject.toml aynı; başka pakette ayrı sürüm dizesi
    yok (sunucu, istemci denetimi ve yedek manifestosu bu değeri kullanır)."""
    import re
    from pathlib import Path

    import gokvatan
    root = Path(__file__).resolve().parent.parent
    declared = re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text("utf-8"), re.M).group(1)
    assert declared == gokvatan.__version__
    others = [str(p.relative_to(root)) for pkg in ("avionics", "cockpit_ai", "gokvatan") for p in (root / pkg).rglob("*.py")
              if p != root / "gokvatan" / "__init__.py" and re.search(r"^__version__\s*=", p.read_text("utf-8"), re.M)]
    assert not others, others
