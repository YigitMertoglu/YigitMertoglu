"""Uçuş tarifesi: dosya / servis okuma, sütun tanıma, kesinti davranışı, uçuş planlarına ve haritaya yansıma."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cockpit_ai import paths
from gokvatan import schedule as S
from gokvatan.models import DataMgr, Flight, OperationLog
from gokvatan.ops import OpsEngine

TR = timezone(timedelta(hours=3))
DAY = date(2026, 12, 30)
CFG = S._clean({"source": "file", "home": "ESB", "file": "x"})


def at(h, m=0, d=DAY):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=TR).timestamp()


def parse(text, cfg=None, enc="utf-8"):
    return S.parse(text.encode(enc), dict(CFG, **(cfg or {})), DAY)


TURKISH = """Günlük uçuş listesi
Tarih;Uçuş No;Yön;Meydan;Planlanan;Tahmini;Gerçekleşen;Uçak Tipi;Kapı;Park;Durum
30.12.2026;GV 101;Gidiş;IST;14:35;15:10;;A21N;104;7;Rötarlı
30.12.2026;GV 102;Geliş;Frankfurt (FRA);13:00;;12:55;738;;3;İndi
30.12.2026;GV 103;Gidiş;LTAI;16:00;;;A320;;;İptal
"""


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GOKVATAN_HOME", str(tmp_path))
    monkeypatch.setenv("GOKVATAN_STATION_FILE", str(tmp_path / "makine" / "station.json"))
    return tmp_path


def feed_with(home, text, **cfg):
    p = home / "tarife.csv"
    p.write_text(text, "utf-8")
    os.utime(p, (time.time() - 60,) * 2)
    f = S.Feed(dict(CFG, file=str(p), **cfg))
    f.poll()
    return f, p


def touch(p, text):
    p.write_text(text, "utf-8")
    os.utime(p, (time.time() - 30,) * 2)


# ------------------------------------------------------------------ okuma
@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig", "cp1254", "utf-16"])
def test_turkish_csv(enc):
    e, rep = parse(TURKISH, enc=enc)
    assert rep.ok == 3 and not rep.errors
    a, b, c = e["GV101-30"], e["GV102-30"], e["GV103-30"]
    assert (a.origin, a.dest, a.std, a.etd, a.gate, a.stand) == ("ESB", "IST", at(14, 35), at(15, 10), "104", "7")
    assert a.delay("ESB") == 35 and a.sta_calc and a.arr - a.dep == a.sta - a.std
    assert (b.origin, b.dest, b.sta, b.ata, b.status) == ("FRA", "ESB", at(13), at(12, 55), "ARRIVED")
    assert (c.dest, c.status) == ("AYT", "CANCELLED")


def test_json_with_nested_fields_and_utc():
    doc = {"meta": {"n": 1}, "data": [{"flight": {"iata": "TK1846", "icao": "THY6RK"}, "flight_status": "active",
           "departure": {"iata": "ADB", "scheduled": "2026-12-30T10:00:00+00:00", "gate": "A3",
                         "actual": "2026-12-30T10:12:00+00:00"},
           "arrival": {"iata": "ESB", "scheduled": "2026-12-30T11:20:00+00:00"}}]}
    e, rep = parse(json.dumps(doc))
    x = e["TK1846-30"]
    assert (x.callsign, x.origin, x.dest, x.status) == ("THY6RK", "ADB", "ESB", "DEPARTED")
    assert x.std == at(13) and x.atd == at(13, 12) and x.sta == at(14, 20)


def test_ambiguous_headers_and_midnight():
    e, _ = parse("Uçuş,Kalkış,Varış,STD,STA,ETA\nGV1,ESB,VAN,23:40,01:10,01:25\n")
    x = e["GV1-30"]
    assert x.origin == "ESB" and x.sta == at(1, 10) + 86400 and x.eta == at(1, 25) + 86400
    e, _ = parse("Flight,From,To,Departure,Arrival\nGV1,ESB,VAN,08:00,09:30\n")
    assert e["GV1-30"].std == at(8) and e["GV1-30"].sta == at(9, 30)
    e, _ = parse("Uçuş;Yön;Meydan;Planlanan;Tahmini\nGV2;D;IST;23:50;00:30\n")
    assert e["GV2-30"].dep_delay == 40


def test_bad_rows_are_skipped_and_reported():
    e, rep = parse(TURKISH + "30.12.2026;;Gidiş;IST;14:35;;;;;;\n30.12.2026;GV 9;Gidiş;IST;25:99;;;;;;\n")
    assert len(e) == 3
    assert rep.errors[0] == (6, "uçuş numarası yok") and rep.errors[1][0] == 7 and "25:99" in rep.errors[1][1]


def test_unusable_sources_are_rejected():
    for text, why in (("", "kaydı yok"), ("a;b\n1;2\n", "Uçuş numarası sütunu"), ("<html></html>", "XML"),
                      ("{bozuk", "JSON"), ("Uçuş No;Yön;Meydan;Saat\nGV1;?;IST;10:00\n", "Hiçbir satır"),
                      ("Uçuş No;Kalkış Meydanı;Varış Meydanı;STD\nGV1;IST;AYT;10:00\n", "ait değil")):
        with pytest.raises(S.ScheduleError, match=why):
            parse(text)
    with pytest.raises(S.ScheduleError, match="Excel"):
        S.parse(b"PK\x03\x04....", CFG)
    good, bad = "GV1;D;IST;10:00\n", "GV2;D;IST;xx\n"
    with pytest.raises(S.ScheduleError, match="kullanılmadı"):
        parse("Uçuş No;Yön;Meydan;Saat\n" + good + bad * 2)


def test_manual_mapping():
    text = "Kod1;K2;K3;K4\nGV1;D;IST;10:00\n"
    with pytest.raises(S.MappingError) as ex:
        parse(text)
    assert ex.value.report.columns == ["Kod1", "K2", "K3", "K4"]
    e, _ = parse(text, {"mapping": {"flight": "Kod1", "direction": "K2", "airport": "K3", "sched": "K4"}})
    assert e["GV1-30"].dest == "IST"


def test_same_flight_number_on_two_days_and_legs():
    e, _ = parse("Uçuş No;Kalkış Meydanı;Varış Meydanı;Tarih;STD\nGV1;ESB;IST;30.12.2026;08:00\n"
                 "GV1;ESB;IST;31.12.2026;08:00\nGV5;ADB;ESB;30.12.2026;08:00\nGV5;ESB;VAN;30.12.2026;11:00\n")
    assert set(e) == {"GV1-30", "GV1-31", "GV5-30-ADBESB", "GV5-30-ESBVAN"}


@pytest.mark.parametrize("text,code", [("İPTAL", "CANCELLED"), ("Cancelled", "CANCELLED"), ("Biniş başladı", "BOARDING"),
                                       ("Son çağrı", "GATE_CLOSED"), ("Landed 14:20", "ARRIVED"), ("Kalktı", "DEPARTED"),
                                       ("Delayed", "DELAYED"), ("On time", "SCHEDULED"), ("Not departed", ""), ("??", "")])
def test_status_words(text, code):
    assert S.parse_status(text) == code


def test_callsign_from_flight_number():
    assert S.derived_callsign("TK0018") == "THY18" and S.derived_callsign("GV101") == "GV101"


# ------------------------------------------------------------------ evre
def test_phase_waits_for_departure_report():
    e, _ = parse("Uçuş No;Yön;Meydan;Planlanan\nGV1;D;IST;10:00\nGV2;A;IST;11:00\n")
    d, a = e["GV1-30"], e["GV2-30"]
    assert S.phase(d, at(10, 20), "ESB", reports=False) == "AIRBORNE"
    assert S.phase(d, at(10, 20), "ESB", reports=True) == "SCHEDULED"      # kaynak kalkış bildiriyor: beklenir
    assert S.status_text(d, at(10, 20), "ESB", False) == "Saati geçti"      # doğrulanmamış kalkış "Kalktı" değildir
    assert S.phase(a, at(11, 30), "ESB", reports=True) == "AIRBORNE"        # iniş bildirilmedi
    assert S.status_text(a, at(10, 50), "ESB", True) == "Bekleniyor"


def test_estimated_position():
    route = [S.place("ESB").pos, S.place("IST").pos]
    mid = S.estimate(route, 0, 3600, 33000, 1800)
    assert mid.phase in ("CRUISE", "CLIMB", "DESCENT") and mid.alt > 5000 and mid.estimated
    assert min(p[0] for p in route) - 1 < mid.lat < max(p[0] for p in route) + 1
    assert S.estimate(route, 0, 3600, 33000, 3600) is None and S.estimate(route, 10, 3600, 33000, 0) is None


# ------------------------------------------------------------------ besleme
def test_feed_keeps_last_good_schedule(home):
    f, p = feed_with(home, TURKISH)
    assert len(f.entries) == 3 and not f.problem()
    touch(p, "")
    assert not f.poll() and len(f.entries) == 3 and "kaydı yok" in f.problem()
    p.unlink()
    f.poll()
    assert "bulunamadı" in f.problem() and len(f.entries) == 3 and not f.status()[0]
    g = S.Feed(f.cfg)                                                       # yeniden açılış: önbellekten, uyarıyla
    assert len(g.entries) == 3 and g.from_cache
    g.poll()
    assert "bulunamadı" in g.problem()
    assert not S.Feed(dict(f.cfg, home="IST")).entries                      # başka kaynağın önbelleği kullanılmaz


def test_feed_waits_for_file_being_written(home):
    f, p = feed_with(home, TURKISH)
    p.write_text(TURKISH.replace("GV 101", "GV 777"), "utf-8")             # az önce yazıldı
    assert not f.poll() and "GV777-30" not in f.entries
    assert f.poll() and "GV777-30" in f.entries


def test_old_file_is_reported(home):
    f, p = feed_with(home, TURKISH, max_age_min=60)
    os.utime(p, (time.time() - 7200,) * 2)
    f.poll()
    assert "yenilenmiyor" in f.problem()


def test_changes_are_listed(home):
    f, p = feed_with(home, TURKISH)
    assert not f.changes
    touch(p, TURKISH.replace("15:10;;A21N;104", "15:45;;A21N;110").replace("İndi", "Divert"))
    f.poll()
    assert sorted(c.kind for c in f.take_events()) == ["DELAY", "DIVERTED", "GATE"]
    touch(p, TURKISH.replace("Rötarlı", "İptal"))
    f.poll()
    assert "CANCELLED" in [c.kind for c in f.take_events()] and not f.take_events()


# ------------------------------------------------------------------ servis
class _Srv(BaseHTTPRequestHandler):
    seen: list = []
    redirect = ""

    def do_GET(self):
        self.seen.append(dict(self.headers))
        if self.path == "/git":
            self.send_response(302)
            self.send_header("Location", self.redirect)
            self.end_headers()
            return
        ok = self.headers.get("X-API-Key") == "gizli-anahtar"
        body = TURKISH.encode() if ok else b""
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture()
def servers():
    out = []
    for _ in range(2):
        h = type("H", (_Srv,), {"seen": []})
        s = HTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        out.append((h, f"http://127.0.0.1:{s.server_port}", s))
    yield out
    for _h, _u, s in out:
        s.shutdown()
        s.server_close()


def test_http_source_and_key(home, servers):
    (h, url, _), (h2, url2, _) = servers
    cfg = S._clean({"source": "http", "home": "LTAC", "url": url + "/t?anahtar=sorgudaki", "header": "X-API-Key",
                    "token": "gizli-anahtar"})
    ok, text, rep, entries = S.probe(cfg)
    assert ok and len(entries) == 3
    ok, text, *_ = S.probe(dict(cfg, token="yanlis"))
    assert not ok and "401" in text and "yanlis" not in text
    h.redirect = url2 + "/t"                                                 # anahtar başka sunucuya taşınmaz
    ok, text, *_ = S.probe(dict(cfg, url=url + "/git"))
    assert not ok and "başka bir adrese" in text and not h2.seen
    assert "sorgudaki" not in S.target_text(cfg)
    f = S.Feed(cfg)
    f.poll()
    assert f.entries and "gizli" not in paths.schedule_cache_file().read_text("utf-8")
    assert f.problem(time.time() + 100) == "" and "yanıt alınamıyor" in f.problem(time.time() + 400)


def test_validation(home):
    v = S.validate
    assert v({"source": "off"}) is None
    base = {"source": "http", "home": "ESB"}
    assert "Meydan" in v(dict(base, home="??", url="https://ornek-havalimani.local/t"))
    assert "https" in v(dict(base, url="http://ornek-havalimani.local/t", token="x"))
    assert "adrese yazılmaz" in v(dict(base, url="https://a:b@ornek-havalimani.local/t"))
    assert "Başlık" in v(dict(base, url="https://ornek-havalimani.local/t", token="x", header="X: y"))
    assert v(dict(base, url="https://ornek-havalimani.local/t", token="x")) is None


def test_machine_config_overrides_station(home):
    S.save_config({"source": "file", "home": "ESB", "file": "a.csv"})
    assert S.load_config()["file"] == "a.csv"
    m = paths.machine_schedule_file()
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"source": "file", "home": "IST", "file": "b.csv"}), "utf-8")
    assert S.load_config()["managed"] and S.load_config()["home"] == "IST"
    with pytest.raises(S.ConfigManaged):
        S.save_config({"source": "off"})
    m.write_text("{", "utf-8")
    assert S.load_config()["invalid"] and S.load_config()["source"] == "off"


# ------------------------------------------------------------------ operasyon motoru
def live_csv(now, **status):
    def hm(t):
        return datetime.fromtimestamp(t, TR).strftime("%d.%m.%Y %H:%M")
    rows = ["Uçuş No;Kalkış Meydanı;Varış Meydanı;STD;STA;ATD;Uçak Tipi;Durum",
            f"TK2100;ESB;IST;{hm(now - 1800)};{hm(now + 1800)};{hm(now - 1800)};A21N;{status.get('a', 'Kalktı')}",
            f"GV2;ESB;AYT;{hm(now + 3600)};{hm(now + 7200)};;A320;{status.get('b', 'Planlandı')}",
            f"GV3;ESB;VAN;{hm(now + 90000)};{hm(now + 95000)};;A320;Planlandı"]
    return "\n".join(rows) + "\n"


def engine(home):
    return OpsEngine(DataMgr(home), OperationLog(home / "op.jsonl"))


def test_schedule_replaces_sample_flights(home):
    now = time.time()
    ops = engine(home)
    n = len(ops.data.flights)
    own = Flight("OZEL-1", "civil", "Airbus A320", "OZEL 1", 39.0, 33.0, 0, 0, 10000, "ESB", "IST",
                 [(40.1, 33.0), (41.2, 28.7)])
    ops.data.add(own)
    f, _ = feed_with(home, live_csv(now))
    ops.set_schedule(f)
    assert [x.ident for x in ops.data.flights][0] == "OZEL-1"               # elle girilen plan kalır, örnekler gider
    assert len(ops.data.flights) == 3                                      # GV3 12 saatten sonra: yalnızca tarife sayfasında
    ops.step(1.0, now)
    air = next(x for x in ops.data.flights if x.schedule and x.schedule.flight == "TK2100")
    assert air.model == "Airbus A321neo" and air.status == "ACTIVE" and ops.state(air.ident).estimated
    assert {x.ident for x in ops.traffic()} == {"OZEL-1", air.ident}
    assert air.ident not in ops.fuel_status and not any(air.ident in (a.a, a.b) for a in ops.advisories)
    ctx = next(c for c in ops.cockpit_context()["flights"] if c["ident"] == air.ident)
    assert ctx["position_estimated"] and ctx["source"] == "schedule"
    json.dumps(ops.cockpit_context())
    saved = json.loads((home / "flights.json").read_text("utf-8"))["flights"]
    assert len(saved) == n + 1                                             # tarife uçuşları plan dosyasına yazılmaz
    ops.set_schedule(None)
    assert len(ops.data.flights) == n + 1 and ops.sim.time_scale == 20.0


def test_station_actions_survive_refresh(home):
    now = time.time()
    ops = engine(home)
    f, p = feed_with(home, live_csv(now))
    ops.set_schedule(f)
    x = next(q for q in ops.data.flights if q.schedule.flight == "TK2100")
    x.route, x.dest, x.incident = [(40.3, 31.0), S.place("AOE").pos], "AOE", "DIVERT IST→AOE"
    ops.data.update(x)
    y = next(q for q in ops.data.flights if q.schedule.flight == "GV2")
    y.status = "DELAYED"
    ops.data.update(y)
    touch(p, live_csv(now) + "\n")
    f.poll()
    ops2 = engine(home)                                                    # program yeniden açılsa da sürer
    ops2.set_schedule(f)
    for o in (ops, ops2):
        o.step(1.0, time.time())
        x = next(q for q in o.data.flights if q.schedule.flight == "TK2100")
        y = next(q for q in o.data.flights if q.schedule.flight == "GV2")
        assert (x.dest, x.incident, y.status) == ("AOE", "DIVERT IST→AOE", "DELAYED")
    touch(p, live_csv(now, b="İptal"))                                    # kaynağın yeni bilgisi üstündür
    f.poll()
    ops.step(1.0, time.time())
    assert next(q for q in ops.data.flights if q.schedule.flight == "GV2").status == "CANCELLED"


def test_stale_schedule_raises_alert(home):
    ops = engine(home)
    f, p = feed_with(home, live_csv(time.time()))
    ops.set_schedule(f)
    ops.step(1.0)
    assert "SCHED" not in ops.alerts
    p.unlink()
    f.poll()
    new = ops.step(1.0)
    assert any(a.level == "SCHED" and "bulunamadı" in a.text for a in new) and ops.traffic()


def test_schedule_matches_surveillance(home):
    from avionics import adsb
    from gokvatan import traffic
    now = time.time()
    ops = engine(home)
    f, _ = feed_with(home, live_csv(now))
    ops.set_schedule(f)

    class Src(traffic.Source):
        kind = "sbs"

        def _run(self):
            pass
    src = Src()
    t = src.clock()
    for line in (adsb.sbs_line(1, "4B1234", t, callsign="THY2100"),
                 adsb.sbs_line(3, "4B1234", t, alt_ft=30000, lat=40.5, lon=31.0, on_ground=False)):
        src._feed(t, "SBS", line, [adsb.parse_sbs(line, t)])
    ops.set_source(src)
    ops.step(1.0)
    lf = next(iter(ops.live.values()))
    assert lf.plan is not None and lf.plan.schedule.flight == "TK2100" and lf.dest == "IST"
    ops.stop()


def test_sample_file_is_readable(home, capsys):
    p = home / "ornek.csv"
    assert S.main(["--ornek", str(p), "--meydan", "ADB"]) == 0
    assert S.main(["--sina", str(p), "--meydan", "ADB"]) == 0
    assert "48 uçuş okundu." in capsys.readouterr().out
    assert "ÖRNEK VERİ" in p.read_text("utf-8-sig")
