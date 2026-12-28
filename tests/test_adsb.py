"""Gerçek gözetim verisi: ADS-B ayrıştırma, iz birleştirme, alıcı bağlantısı, kayıt / kayıttan oynatma ve
operasyon motorunun canlı izlerle çalışması."""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from avionics import adsb
from gokvatan import traffic
from gokvatan.models import DataMgr, OperationLog
from gokvatan.ops import OpsEngine

T0 = 1_798_000_000.0


def _wait(cond, timeout=10.0, what="koşul"):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError(f"zaman aşımı: {what}")


# ------------------------------------------------------------------ ayrıştırma
def test_parse_sbs_message_types_and_flags():
    pos = adsb.parse_sbs("MSG,3,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,35000,,,"
                         "40.12345,32.98765,,,0,0,0,0", T0)
    assert (pos.icao, pos.alt_ft, pos.lat, pos.lon, pos.pos_t, pos.on_ground) == \
        ("4BA9C1", 35000, 40.12345, 32.98765, T0, False)
    ident = adsb.parse_sbs("MSG,1,1,1,4ba9c1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,THY1AB  ,,,,,,,,,,,", T0)
    assert ident.icao == "4BA9C1" and ident.callsign == "THY1AB" and ident.lat is None
    vel = adsb.parse_sbs("MSG,4,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,,452,87,,,-1536,,,,,",
                         T0)
    assert (vel.gs_kt, vel.track_deg, vel.vs_fpm) == (452, 87, -1536)
    sq = adsb.parse_sbs("MSG,6,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,35000,,,,,,7700,"
                        "-1,-1,0,0", T0)
    assert sq.squawk == "7700"
    gnd = adsb.parse_sbs(adsb.sbs_line(2, "4BA9C1", T0, alt_ft=0, lat=40.1, lon=33.0, on_ground=True), T0)
    assert gnd.on_ground is True
    # kayıttan oynatmada zaman satırın kendi üretim zamanıdır
    own = adsb.parse_sbs("MSG,3,1,1,4BA9C1,1,2026/12/28,12:00:05.500,2026/12/28,12:00:05.500,,35000,,,40,33,,,,,,0")
    assert own.t == pytest.approx(adsb._sbs_time("2026/12/28", "12:00:00.000") + 5.5)


@pytest.mark.parametrize("line", [
    "", "MSG", "SEL,,496,2286,4CA4E5,27215,2010/02/19,18:06:07.710,2010/02/19,18:06:07.710,RYR1427",
    "MSG,9,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,,,,,,,,,,,",
    "MSG,3,1,1,XYZ123,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,35000,,,40,33,,,,,,",
    "MSG,3,1,1,4BA9C1,1," + "x" * 600,
])
def test_parse_sbs_rejects_malformed_lines(line):
    assert adsb.parse_sbs(line, T0) is None


def test_parse_sbs_discards_out_of_range_values():
    m = adsb.parse_sbs("MSG,3,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,99999,,,"
                       "95.0,33.0,,1789,,,,", T0)
    assert m.alt_ft is None and m.lat is None and m.lon is None
    assert m.squawk is None                      # 8 ve 9 sekizlik SSR kodunda olamaz
    zero = adsb.parse_sbs("MSG,3,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,1000,,,0,0,,,,,,", T0)
    assert zero.lat is None                      # 0,0 "konum yok" demektir


def test_parse_json_readsb_and_legacy_fields():
    doc = {"now": T0, "aircraft": [
        {"hex": "4ba9c1", "flight": "THY1AB  ", "alt_baro": 35000, "gs": 452.3, "track": 87.1, "baro_rate": -64,
         "squawk": "2341", "emergency": "none", "category": "A3", "lat": 40.1, "lon": 33.2, "seen_pos": 2.0,
         "seen": 0.4},
        {"hex": "4b8000", "alt_baro": "ground", "lat": 40.12, "lon": 32.99, "seen": 1.0},
        {"hex": "~4b8001", "altitude": 12000, "speed": 250, "vert_rate": 1200, "lat": 39.0, "lon": 32.0},
        {"hex": "4b8002", "lat": 39.5, "lon": 32.5, "seen": 120.0},          # alıcı da 2 dakikadır duymuyor
        {"hex": "4b8003", "lat": 39.5, "lon": 32.5, "seen_pos": 300.0, "seen": 1.0},   # konum eski
        {"hex": "4b8004", "emergency": "nordo", "squawk": "7600", "seen": 0.0},
        "bozuk", {"hex": "nothex"}]}
    msgs = {m.icao: m for m in adsb.parse_json(doc)}
    a = msgs["4BA9C1"]
    assert (a.callsign, a.alt_ft, a.gs_kt, a.vs_fpm, a.category, a.emergency) == ("THY1AB", 35000, 452.3, -64, "A3", "")
    assert a.t == pytest.approx(T0 - 0.4) and a.pos_t == pytest.approx(T0 - 2.0)
    g = msgs["4B8000"]
    assert g.on_ground is True and g.alt_ft is None
    old = msgs["~4B8001"]
    assert (old.alt_ft, old.gs_kt, old.vs_fpm) == (12000, 250, 1200)
    assert "4B8002" not in msgs
    assert msgs["4B8003"].lat is None
    assert msgs["4B8004"].emergency == "nordo"
    assert adsb.parse_json([1, 2]) == [] and adsb.parse_json({"aircraft": []}) == []


# ------------------------------------------------------------------ iz birleştirme
def _pos(icao, t, lat, lon, alt=30000):
    return adsb.Message(icao, t, "T", alt_ft=alt, lat=lat, lon=lon, pos_t=t)


def test_tracker_merges_messages_into_one_track():
    tr = adsb.Tracker()
    tr.update(adsb.Message("4BA9C1", T0, "SBS1", callsign="THY1AB"))
    tr.update(_pos("4BA9C1", T0 + 1, 40.0, 33.0, 31000))
    tr.update(adsb.Message("4BA9C1", T0 + 1.5, "SBS4", gs_kt=450, track_deg=90, vs_fpm=-800))
    tr.update(adsb.Message("4BA9C1", T0 + 2, "SBS6", squawk="7700"))
    (t,) = tr.snapshot(T0 + 3)
    assert (t.callsign, t.lat, t.alt_ft, t.gs_kt, t.track_deg, t.vs_fpm, t.squawk) == \
        ("THY1AB", 40.0, 31000, 450, 90, -800, "7700")
    assert t.emergency_kind == "general" and t.messages == 4 and not t.coasting(T0 + 3)
    assert t.coasting(T0 + 1 + adsb.COAST_S + 1)
    t.squawk, t.emergency = "7500", "general"
    assert t.emergency_kind == "unlawful"         # en ağır durum öne çıkar


def test_tracker_rejects_impossible_position_jump():
    tr = adsb.Tracker()
    tr.update(_pos("AAAAAA", T0, 40.0, 33.0))
    tr.update(_pos("AAAAAA", T0 + 1, 41.0, 33.0))         # 60 NM / 1 sn: imkânsız (konum çözümleme hatası)
    (t,) = tr.snapshot(T0 + 1)
    assert t.lat == 40.0 and t.rejected == 1 and tr.rejected_positions == 1
    tr.update(_pos("AAAAAA", T0 + 2, 40.002, 33.0))       # makul konum kabul edilir
    assert tr.snapshot(T0 + 2)[0].lat == 40.002
    # art arda tutarlı sıçrama: eski konum hatalıymış, yeni yer kabul edilir
    for k in range(adsb.JUMP_ACCEPT_AFTER):
        tr.update(_pos("AAAAAA", T0 + 3 + k, 38.0, 30.0 + k * 0.001))
    assert tr.snapshot(T0 + 6)[0].lat == 38.0
    # eski (sırası karışmış) konum yeni konumu ezmez
    tr.update(_pos("AAAAAA", T0 + 1.5, 40.0, 33.0))
    assert tr.snapshot(T0 + 6)[0].lat == 38.0


def test_tracker_derives_velocity_prunes_and_limits():
    tr = adsb.Tracker(max_tracks=2)
    tr.update(_pos("AAAAAA", T0, 40.0, 33.0))
    tr.update(_pos("AAAAAA", T0 + 10, 40.0 + 1 / 60, 33.0))   # 1 NM / 10 sn = 360 kt kuzey
    (t,) = tr.snapshot(T0 + 10)
    assert t.gs_kt == pytest.approx(360, rel=0.01) and t.track_deg == pytest.approx(0, abs=0.5)
    tr.update(_pos("BBBBBB", T0, 39.0, 33.0))
    tr.update(_pos("CCCCCC", T0, 38.0, 33.0))                # sınır: üçüncü iz alınmaz
    assert len(tr.tracks) == 2 and tr.dropped_capacity == 1
    assert {x.icao for x in tr.snapshot(T0 + adsb.DROP_S + 5)} == {"AAAAAA"}
    assert tr.snapshot(T0 + 10 + adsb.DROP_S + 1) == []


def test_callsign_key_matches_plan_spelling():
    assert adsb.callsign_key("GÖKBEY 4") == "GOKBEY4"
    assert adsb.callsign_key("tk-1846") == "TK1846"
    assert adsb.callsign_key("ÇOK UZUN ÇAĞRI") == "COKUZUNC"


# ------------------------------------------------------------------ kayıt dosyası
def test_read_records_accepts_own_format_and_plain_sbs():
    lines = [adsb.REC_HEADER, "", "# yorum",
             adsb.format_record(T0, "SBS", "MSG,3,1,1,4BA9C1,1,2026/12/28,12:00:00.000,2026/12/28,12:00:00.000,,"
                                           "35000,,,40,33,,,,,,").rstrip("\n"),
             adsb.format_record(T0 + 1, "JSON", json.dumps({"now": 0, "aircraft": []})).rstrip("\n"),
             "MSG,1,1,1,4BA9C1,1,2026/12/28,12:00:02.000,2026/12/28,12:00:02.000,THY1AB,,,,,,,,,,,",
             "çöp satır", "1.0\tXYZ\tbilinmeyen", "abc\tSBS\tMSG"]
    recs = list(adsb.read_records(lines))
    assert [k for _t, k, _p in recs] == ["SBS", "JSON", "SBS"]
    assert recs[0][0] == T0 and recs[2][0] == adsb._sbs_time("2026/12/28", "12:00:02.000")
    assert adsb.messages_from_record(T0, "JSON", "{bozuk") == []
    assert adsb.messages_from_record(T0, "SBS", recs[0][2])[0].alt_ft == 35000


def _recording(tmp_path, seconds=90, extra=None):
    (tmp_path / "plan").mkdir(exist_ok=True)
    d = DataMgr(tmp_path / "plan")
    path = tmp_path / "kayit.log"
    traffic.write_synthetic_recording(path, d.flights, d.models, duration_s=seconds, t0=T0, extra=extra)
    return path, d


def test_replay_source_plays_recording_on_its_own_clock(tmp_path):
    path, d = _recording(tmp_path, 60)
    src = traffic.ReplaySource(path, speed=60.0).start()
    try:
        _wait(lambda: src.finished, what="kaydın sonuna gelinmesi")
        assert src.records > 0 and not src.error
        snap = src.tracker.snapshot(src.t_end)
        assert len(snap) == len([f for f in d.flights if f.status == "ACTIVE"]) or len(snap) >= 10
        assert T0 <= src.t_end <= T0 + 60
        assert "kayıt bitti" in src.status().text
    finally:
        src.stop()


def test_sbs_source_reads_tcp_feed_records_it_and_reports_loss(tmp_path, monkeypatch):
    monkeypatch.setattr(traffic, "FEED_TIMEOUT_S", 1.0)
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    sent = threading.Event()

    def serve():
        conn, _ = srv.accept()
        now = time.time()
        lines = [adsb.sbs_line(1, "4BA9C1", now, callsign="THY1AB"),
                 adsb.sbs_line(3, "4BA9C1", now, alt_ft=35000, lat=40.1, lon=33.0),
                 adsb.sbs_line(4, "4BA9C1", now, gs_kt=450, track_deg=90, vs_fpm=0), "bozuk satır"]
        conn.sendall(("\r\n".join(lines) + "\r\n").encode())
        sent.set()
        time.sleep(0.3)
        conn.close()
    threading.Thread(target=serve, daemon=True).start()
    rec = traffic.Recorder(tmp_path / "kayitlar")
    src = traffic.SbsSource("127.0.0.1", port, rec).start()
    try:
        _wait(lambda: len(src.tracker.snapshot(time.time())) == 1, what="TCP akışından iz")
        (t,) = src.tracker.snapshot(time.time())
        assert (t.callsign, t.alt_ft, t.gs_kt) == ("THY1AB", 35000, 450)
        assert src.status().ok
        _wait(lambda: src.stale(), timeout=5, what="veri kesintisinin fark edilmesi")
        st = src.status()
        assert not st.ok and "VERİ YOK" in st.text
    finally:
        src.stop()
        srv.close()
    files = list((tmp_path / "kayitlar").glob("gozetim-*.log"))
    assert len(files) == 1
    recs = list(adsb.read_records(files[0].read_text("utf-8").splitlines()))
    assert len(recs) == 4 and all(k == "SBS" for _t, k, _p in recs)   # bozuk satır da ham haliyle kayıtta


def test_json_source_polls_http_and_limits_size(tmp_path, monkeypatch):
    body = {"now": 0, "aircraft": [{"hex": "4ba9c1", "flight": "THY1AB", "alt_baro": 35000, "lat": 40.0,
                                    "lon": 33.0, "gs": 400, "track": 10, "seen": 0, "seen_pos": 0}]}
    hits = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.headers.get("User-Agent"))
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/data/aircraft.json"
    src = traffic.JsonSource(url, 0.2).start()
    try:
        _wait(lambda: len(src.tracker.snapshot(time.time())) == 1, what="HTTP'den iz")
        assert hits[0] == traffic.USER_AGENT and traffic.__version__ in hits[0]
    finally:
        src.stop()
    monkeypatch.setattr(traffic, "MAX_JSON_BYTES", 50)
    big = traffic.JsonSource(url, 0.2).start()
    try:
        _wait(lambda: "çok büyük" in big.error, what="büyük yanıtın reddi")
        assert not big.tracker.tracks
    finally:
        big.stop()
        httpd.shutdown()


# ------------------------------------------------------------------ ayar
def test_traffic_config_roundtrip_validation_and_machine_lock(tmp_path):
    from cockpit_ai import paths
    assert traffic.load_config()["source"] == "sim"
    saved = traffic.save_config({"source": "sbs", "host": "10.0.0.5", "port": "99999", "speed": 500})
    assert saved["port"] == 30003 and saved["speed"] == 60.0
    assert traffic.load_config()["host"] == "10.0.0.5"
    assert traffic.validate({"source": "json", "url": "file:///etc/passwd"})
    assert traffic.validate({"source": "replay", "file": str(tmp_path / "yok.log")})
    assert traffic.validate({"source": "json", "url": "http://10.0.0.5:8080/data/aircraft.json"}) is None
    assert traffic.load_config().get("managed") is None
    paths.machine_traffic_file().parent.mkdir(parents=True, exist_ok=True)
    paths.machine_traffic_file().write_text(json.dumps({"source": "json", "url": "http://alici/a.json"}), "utf-8")
    cfg = traffic.load_config()
    assert cfg["managed"] and cfg["source"] == "json"
    with pytest.raises(traffic.ConfigManaged):
        traffic.save_config({"source": "sim"})
    assert isinstance(traffic.make_source(dict(traffic.DEFAULTS, source="sbs")), traffic.SbsSource)
    assert traffic.make_source(dict(traffic.DEFAULTS)) is None


# ------------------------------------------------------------------ operasyon motoru, canlı izlerle
class ManualSource(traffic.Source):
    """Testte iş parçacığı olmadan beslenen kaynak; saati elle ilerler."""
    kind = "sbs"

    def __init__(self):
        super().__init__(None)
        self.now = T0

    def clock(self):
        return self.now

    def describe(self):
        return "ADS-B test"

    def _run(self):
        self._stop.wait()

    def feed(self, *lines):
        msgs = [adsb.parse_sbs(x, self.now) for x in lines]
        self._feed(self.now, "SBS", lines[-1], msgs)


def _engine(tmp_path):
    (tmp_path / "cfg").mkdir(exist_ok=True)
    return OpsEngine(DataMgr(tmp_path / "cfg"), OperationLog(tmp_path / "ops.jsonl"))


def _ac(icao, t, cs, lat, lon, alt, gs, trk, vs=0, squawk="", gnd=False):
    return [adsb.sbs_line(1, icao, t, callsign=cs),
            adsb.sbs_line(3, icao, t, alt_ft=alt, lat=lat, lon=lon, on_ground=gnd),
            adsb.sbs_line(4, icao, t, gs_kt=gs, track_deg=trk, vs_fpm=vs)] + \
        ([adsb.sbs_line(6, icao, t, alt_ft=alt, squawk=squawk)] if squawk else [])


def test_ops_engine_live_correlation_conflict_emergency_and_feed_loss(tmp_path):
    ops = _engine(tmp_path)
    src = ManualSource()
    ops.set_source(src)
    try:
        t = src.now
        plan = ops.data.get("TK-1846")
        plan_pos = (plan.lat, plan.lon, plan.altitude)
        # Çağrı işareti planla eşleşen iz + karşılıklı yaklaşan iki iz (meydanlardan uzak, Orta Anadolu üzeri)
        src.feed(*_ac("4BA001", t, adsb.callsign_key(plan.callsign), 38.6, 35.0, 33000, 450, 90))
        src.feed(*_ac("4BA002", t, "PGT123", 39.0, 34.0, 35000, 450, 90))
        src.feed(*_ac("4BA003", t, "", 39.0, 34.15, 35000, 450, 270))            # çağrı işaretsiz: ICAO adresiyle
        src.feed(*_ac("4BA004", t, "THY9", 39.5, 36.0, 24000, 300, 180, squawk="7700"))
        src.feed(*_ac("4BA005", t, "THY10", 40.13, 32.99, 3500, 140, 30, vs=-700))   # Esenboğa'ya son yaklaşma
        src.feed(*_ac("4BA006", t, "THY11", 40.131, 32.991, 3400, 140, 210, vs=-700))
        new = ops.step(0.5)
        assert ops.is_live and set(ops.live) == {"TK-1846", "PGT123", "4BA003", "THY9", "THY10", "THY11"}
        lf = ops.live["TK-1846"]
        assert lf.plan is plan and lf.model == plan.model and lf.alt == 33000 and lf.phase == "CRUISE"
        assert (plan.lat, plan.lon, plan.altitude) == plan_pos   # plan değişmez (kalıcı kayda canlı konum yazılmaz)
        assert ops.traffic() == list(ops.live.values()) and ops.get("THY9").squawk == "7700"
        levels = {a.level: a for a in ops.alerts.values()}
        conflict = [a for a in ops.alerts.values() if a.level in ("TA", "RA", "LOSS")]
        assert any(a.ident == "PGT123/4BA003" or a.ident == "4BA003/PGT123" for a in conflict)
        assert all(a.live and a.title.startswith(("STCA", "AYRIM")) for a in conflict)
        assert levels["EMERG"].ident == "THY9" and "7700" in levels["EMERG"].text
        assert not any("THY10" in a.ident for a in conflict)        # meydan yakınında alçak irtifa: bastırılır
        assert {a.level for a in new} >= {"EMERG"}
        assert ops.cockpit_context()["traffic_source"] == "sbs"
        # Veri kesildi: en üstte GÖZETİM VERİSİ YOK; izler bir süre sonra son konum (coast) olur ve taramadan çıkar
        src.now = t + traffic.FEED_TIMEOUT_S + 3
        ops.step(0.5)
        top = ops.sorted_alerts()[0]
        assert top.level == "FEED" and "güncel değil" in top.text
        assert all(lf.coasting for lf in ops.live.values())
        assert not any(a.level in ("TA", "RA", "LOSS") for a in ops.alerts.values())
        src.now = t + adsb.DROP_S + 5
        ops.step(0.5)
        assert ops.live == {}
    finally:
        ops.set_source(None)
    assert not ops.is_live and ops.traffic() is ops.data.flights and src._stop.is_set()


def test_ops_engine_replays_synthetic_recording_with_plan_correlation(tmp_path):
    path, d = _recording(tmp_path, 120)
    ops = _engine(tmp_path)
    src = traffic.ReplaySource(path, speed=60.0)
    ops.set_source(src)
    try:
        _wait(lambda: src.finished, what="kaydın oynatılması")
        ops.step(0.5)
        assert ops.live and all(lf.plan is not None for lf in ops.live.values())
        assert {lf.ident for lf in ops.live.values()} <= {f.ident for f in ops.data.flights}
        assert not any(a.level == "FEED" for a in ops.alerts.values())     # kayıt bitti: kesinti sayılmaz
        assert "kayıt bitti" in ops.source_status()[1]
    finally:
        ops.set_source(None)


# ------------------------------------------------------------------ doğrulama aracı (QC K-1)
def _converging_recording(path):
    """120 sn: karşılıklı yaklaşan iki iz, 30 sn alıcı kesintisi, 7700 kodu, imkânsız konum sıçraması, bozuk satırlar."""
    import math
    lines = [adsb.REC_HEADER]

    def rec(t, line):
        lines.append(adsb.format_record(t, "SBS", line).rstrip("\n"))
    k = 450 / 3600 / 60 / math.cos(math.radians(39.0))           # 450 kt'ta saniyede boylam
    for i in range(120):
        t = T0 + i
        if 40 <= i < 70:
            continue                                               # alıcı kesintisi
        for icao, cs, lon, trk in (("4BA002", "PGT123", 34.0 + k * i, 90), ("4BA003", "", 34.15 - k * i, 270)):
            if cs and i % 5 == 0:
                rec(t, adsb.sbs_line(1, icao, t, callsign=cs))
            rec(t, adsb.sbs_line(3, icao, t, alt_ft=35000, lat=39.0, lon=lon))
            rec(t, adsb.sbs_line(4, icao, t, gs_kt=450, track_deg=trk, vs_fpm=0))
        if i >= 80:
            lat = 39.5 + (1.0 if i == 100 else 0.0) - (i - 80) * 300 / 3600 / 60
            rec(t, adsb.sbs_line(3, "4BA004", t, alt_ft=24000, lat=lat, lon=36.0))
            rec(t, adsb.sbs_line(4, "4BA004", t, gs_kt=300, track_deg=180, vs_fpm=0))
            if i % 5 == 0:
                rec(t, adsb.sbs_line(1, "4BA004", t, callsign="THY9"))
                rec(t, adsb.sbs_line(6, "4BA004", t, alt_ft=24000, squawk="7700"))
    lines.insert(5, "bozuk satır")
    lines.insert(6, f"{T0 + 0.5:.3f}\tSBS\tMSG,9,1,1,4BA002,1,,,,,,,,,,,,,,,,")
    path.write_text("\n".join(lines) + "\n", "utf-8")


def test_surveillance_check_reports_gaps_alerts_and_emergencies(tmp_path, capsys):
    from gokvatan import surveillance_check as sc
    path = tmp_path / "gercek.log"
    _converging_recording(path)
    (tmp_path / "plan").mkdir()
    rep = sc.analyze(path, data=DataMgr(tmp_path / "plan"))
    assert not rep.synthetic and rep.duration_s == pytest.approx(119)
    assert rep.unreadable_lines == 1 and rep.invalid_records == 1
    assert rep.aircraft == 3 and rep.with_callsign == 2 and rep.with_position == 3 and rep.correlated == 0
    assert rep.pos_rate_median == pytest.approx(89 / 119)          # 90 konum / 119 sn (kesinti dahil)
    assert rep.rejected_positions == 1
    assert len(rep.gaps) == 1 and rep.gaps[0][0] == pytest.approx(T0 + 39) and rep.gaps[0][1] == pytest.approx(31)
    levels = {a.level for a in rep.alerts}
    assert "FEED" in levels and "EMERG" in levels
    conflict = [a for a in rep.alerts if a.level in ("TA", "RA", "LOSS") and "PGT123" in a.ident]
    assert conflict and conflict[0].first_t < T0 + 40 and conflict[0].title.startswith(("STCA", "AYRIM"))
    assert [(icao, kind) for _t, icao, _c, _s, kind in rep.emergencies] == [("4BA004", "general")]
    md = rep.to_markdown()
    assert "SENTETİK" not in md and "| Reddedilen konum (fiziksel olarak imkânsız sıçrama) | 1 |" in md
    assert "GENEL ACİL DURUM (7700)" in md
    assert sc.main([str(path), "--md", str(tmp_path / "r.md"), "--csv", str(tmp_path / "u.csv")]) == 0
    assert (tmp_path / "r.md").read_text("utf-8").startswith("# Gözetim kaydı doğrulama raporu")
    raw = (tmp_path / "u.csv").read_bytes()
    assert b"\r\r\n" not in raw                                     # Windows'ta boş satır oluşmaz
    rows = raw.decode("utf-8-sig").splitlines()
    assert rows[0].startswith("baslangic_utc;") and len(rows) == len(rep.alerts) + 1
    assert sc.main([str(tmp_path / "yok.log")]) == 2


def test_surveillance_check_marks_synthetic_recording(tmp_path):
    from gokvatan import surveillance_check as sc
    path, d = _recording(tmp_path, 60)
    rep = sc.analyze(path, data=d)
    assert rep.synthetic and "SENTETİK KAYIT" in rep.to_markdown()
    assert rep.correlated == rep.aircraft and rep.rejected_positions == 0 and not rep.gaps


def test_sample_recording_command(tmp_path, capsys):
    out = tmp_path / "ornek.log"
    assert traffic.main(["--ornek-kayit", str(out), "--sure", "20"]) == 0
    assert "SENTETİK" in capsys.readouterr().out
    recs = list(adsb.read_records(out.read_text("utf-8").splitlines()))
    assert len(recs) > 100 and all(k == "SBS" for _t, k, _p in recs)
