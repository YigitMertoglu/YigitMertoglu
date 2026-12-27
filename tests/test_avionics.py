from datetime import datetime
from types import SimpleNamespace

import pytest

from avionics import airports, birdstrike, conflict, diversion, fatigue, fuel, geo, health, routing, sim, weather
from avionics.airspace import Zone, check_route, time_to_infringement_min

IST = (41.2753, 28.7519)
ESB = (40.1281, 32.9951)


# ---------------------------------------------------------------- geo
def test_haversine_ist_esb():
    # İstanbul (LTFM)–Ankara (LTAC) büyük daire mesafesi ≈ 205 NM
    assert 200 < geo.haversine_nm(IST, ESB) < 210


def test_destination_roundtrip():
    p = geo.destination(ESB, 290, 120)
    assert geo.haversine_nm(ESB, p) == pytest.approx(120, abs=0.01)
    assert geo.initial_bearing(ESB, p) == pytest.approx(290, abs=0.01)


def test_segment_distance_catches_mid_leg_crossing():
    # Zon merkezi bacağın tam ortasında; köşe noktaları uzakta
    a, b = (39.0, 30.0), (39.0, 36.0)
    mid = (39.0, 33.0)
    # aynı enlemdeki iki nokta arası büyük daire kutba doğru bükülür (~2.3 NM)
    assert geo.segment_distance_nm(mid, a, b) < 3.0
    assert geo.haversine_nm(mid, a) > 100 and geo.haversine_nm(mid, b) > 100


def test_wind_triangle_headwind():
    gs, wca = geo.wind_triangle(course=360, tas_kt=400, wind_dir=360, wind_kt=50)
    assert gs == pytest.approx(350, abs=0.1)
    assert wca == pytest.approx(0, abs=0.01)
    gs2, wca2 = geo.wind_triangle(course=360, tas_kt=400, wind_dir=90, wind_kt=40)
    assert wca2 > 5 and gs2 < 400


# ---------------------------------------------------------------- airspace
def test_route_vertex_only_bug_fixed():
    z = Zone("T-07", 39.45, 33.10, 42)
    route = [(39.45, 30.0), (39.45, 36.5)]   # köşe noktaları sahanın dışında
    chk = check_route(route, [z], 30000)
    assert not chk.clear


def test_zone_vertical_limits():
    z = Zone("Düşük", 39.45, 33.10, 42, floor_ft=0, ceiling_ft=8000)
    route = [(39.45, 30.0), (39.45, 36.5)]
    assert check_route(route, [z], 30000).clear
    assert not check_route(route, [z], 5000).clear


def test_time_to_infringement():
    z = Zone("Z", 40.0, 33.0, 10)
    start = geo.destination((40.0, 33.0), 270, 50)
    res = time_to_infringement_min(start, 90, 480, 30000, [z])
    assert res is not None and res[0] == "Z"
    assert 4 <= res[1] <= 6        # 40 NM / 480 kt = 5 dk


# ---------------------------------------------------------------- conflict
def test_head_on_conflict_gives_ra_and_coordinated_maneuver():
    a = conflict.Track("A", 40.0, 32.0, 30000, 450, 90)
    b_pos = geo.destination((40.0, 32.0), 90, 9)
    b = conflict.Track("B", b_pos[0], b_pos[1], 30400, 450, 270)
    adv = conflict.assess_pair(a, b)
    assert adv.level in ("RA", "TA", "LOSS")
    assert adv.t_cpa_s == pytest.approx(36, abs=4)
    if adv.level == "RA":
        assert {adv.action_a, adv.action_b} == {"CLIMB, CLIMB", "DESCEND, DESCEND"}
        assert adv.action_b == "CLIMB, CLIMB"   # B yüksekte → tırmanır


def test_vertical_separation_clears():
    a = conflict.Track("A", 40.0, 32.0, 30000, 450, 90)
    b = conflict.Track("B", 40.0, 32.1, 34000, 450, 270)
    assert conflict.assess_pair(a, b).level == "CLEAR"


def test_diverging_traffic_clear():
    a = conflict.Track("A", 40.0, 32.0, 30000, 450, 270)
    b = conflict.Track("B", 40.0, 32.3, 30000, 450, 90)
    assert conflict.assess_pair(a, b).level in ("CLEAR", "PROXIMATE")
    assert conflict.assess_pair(a, b).t_cpa_s == 0


# ---------------------------------------------------------------- fuel
def _a320():
    return fuel.AircraftPerf("A320", 2500, 447, 39800, 3300)


def test_fuel_plan_components():
    p = fuel.plan(_a320(), 200, 35000, headwind_kt=0, alternate_nm=100)
    assert p.feasible
    assert p.final_reserve == pytest.approx(2500 * 0.75 * 0.5, abs=1)
    assert p.contingency >= 0.05 * p.trip
    assert p.total == pytest.approx(p.taxi + p.trip + p.contingency + p.alternate + p.final_reserve, abs=3)
    assert 25 < p.trip_time_min < 60


def test_headwind_increases_trip_fuel():
    a = fuel.plan(_a320(), 500, 35000, headwind_kt=0)
    b = fuel.plan(_a320(), 500, 35000, headwind_kt=60)
    assert b.trip > a.trip


def test_fuel_monitor_levels():
    perf = _a320()
    assert fuel.monitor(perf, 9000, 100, 450).level == "NORMAL"
    assert fuel.monitor(perf, 1200, 100, 450).level == "MAYDAY_FUEL"


def test_piston_reserve_45_min():
    perf = fuel.AircraftPerf("C172", 30, 110, 12000, 600, engine="piston")
    assert perf.reserve_min == 45


# ---------------------------------------------------------------- weather
def test_parse_metar_full():
    m = weather.parse_metar("METAR LTFM 181350Z 03012G25KT 350V060 9999 -RA FEW030 BKN045 12/04 Q1018 NOSIG")
    assert m.station == "LTFM"
    assert (m.wind_dir, m.wind_kt, m.gust_kt) == (30, 12, 25)
    assert m.wind_var == (350, 60)
    assert m.ceiling_ft == 4500
    assert m.qnh_hpa == 1018
    assert m.temp_c == 12 and m.dew_c == 4
    assert m.category == "VFR"
    assert "-RA" in m.weather


def test_parse_metar_lifr_fog():
    m = weather.parse_metar("LTAC 180550Z 00000KT 0300 FG VV001 M02/M02 Q1027")
    assert m.category == "LIFR"
    assert m.temp_c == -2
    assert any("Sis" in h for h in m.has_hazard)


def test_parse_metar_us_units():
    m = weather.parse_metar("KJFK 181351Z 31015KT 1/2SM BR OVC004 08/07 A2992")
    assert m.visibility_m == pytest.approx(804, abs=2)
    assert m.qnh_hpa == pytest.approx(1013.2, abs=0.2)
    assert m.category == "LIFR"


def test_runway_wind_picks_into_wind_runway():
    m = weather.parse_metar("LTAC 181350Z 21020KT 9999 SCT040 10/02 Q1015")
    rws = weather.runway_winds(m, airports.find("ESB").runway_headings())
    assert rws[0].runway.startswith("21")
    assert rws[0].headwind == pytest.approx(20, abs=0.1)


def test_density_altitude_hot_high():
    da = weather.density_altitude_ft(5763, 1013.25, 30)
    assert da > 8500   # Erzurum yazın: yoğunluk irtifası çok yüksek


# ---------------------------------------------------------------- routing
def test_router_avoids_zone_and_stays_close_to_direct():
    z = Zone("T-07", 39.45, 33.10, 42)
    r = routing.AviationRouter([z], [])
    start, end = (39.45, 30.5), (39.45, 36.0)
    path = r.plan(start, end, 30000, 5.0, 0.0)
    assert len(path) > 2
    assert check_route(path, [z], 30000).clear
    direct = geo.haversine_nm(start, end)
    assert geo.route_length_nm(path) < direct * 1.25


def test_router_direct_when_clear():
    r = routing.AviationRouter([Zone("Uzak", 36.0, 42.0, 20)], [])
    assert r.plan(IST, ESB) == [IST, ESB]


def test_suggest_returns_legacy_dicts():
    z = Zone("T-07", 39.45, 33.10, 42)
    corridors = [("Göç", [(41.45, 28.6), (40.1, 30.1), (38.8, 31.8)])]
    r = routing.AviationRouter([z], corridors)
    opts = r.suggest((39.45, 30.5), (39.45, 36.0), 30000, 450, 270, 40)
    assert 1 <= len(opts) <= 3
    d = opts[0].to_legacy(40, "gokvatan-astar")
    assert {"route", "score", "notes", "length_nm", "wind_kt", "source"} <= d.keys()
    assert opts == sorted(opts, key=lambda o: -o.score)


# ---------------------------------------------------------------- birds / diversion
def test_bird_risk_low_altitude_migration_season():
    corr = [("Boğaz", [(41.2, 29.0), (40.0, 30.0)])]
    hi = birdstrike.point_risk((41.0, 29.2), 300, corr, datetime(2026, 9, 10, 7))
    lo = birdstrike.point_risk((41.0, 29.2), 35000, corr, datetime(2026, 1, 10, 13))
    assert hi.score > lo.score
    assert hi.level in ("YÜKSEK", "ÇOK YÜKSEK")
    assert lo.level == "DÜŞÜK"


def test_diversion_prefers_reachable_long_runway():
    pos = (40.6, 31.5)   # İstanbul–Ankara arası
    opts = diversion.advise(pos, 420, 2800, "Motor arızası", fob_kg=6000, burn_kgh=6000)
    assert opts[0].reachable
    assert opts[0].airport.longest_rwy_m >= 2800
    assert all(o.distance_nm < 600 for o in opts)


def test_diversion_fuel_limits():
    opts = diversion.advise((40.6, 31.5), 420, 2000, fob_kg=100, burn_kgh=2500)
    assert not any(o.reachable for o in opts)


def test_diversion_weather_and_crosswind_lower_the_score():
    """METAR varken: LIFR, oraj ve limit dışı yan rüzgar meydanın puanını düşürür; uygun hava not edilir."""
    pos = (40.6, 31.5)
    base = diversion.advise(pos, 420, 2800, "Motor arızası", fob_kg=6000, burn_kgh=6000, top=100)
    assert base[0].airport.icao == "LTAC"                     # hava bilgisi yokken ilk sıradaki meydan
    bad = weather.parse_metar("LTAC 271250Z 12040G55KT 0300 +TSRA VV002 08/07 Q0995")   # pist 03/21, yan ~40 kt
    good = weather.parse_metar("LTBQ 271250Z 07008KT 9999 FEW040 10/02 Q1018")
    assert bad.category == "LIFR" and bad.has_hazard
    opts = diversion.advise(pos, 420, 2800, "Motor arızası", fob_kg=6000, burn_kgh=6000, top=100,
                            metars={"LTAC": bad, "LTBQ": good})
    by = {o.airport.icao: o for o in opts}
    assert opts[0].airport.icao == "LTBQ"
    assert "LTAC" in by and by["LTAC"].score < {o.airport.icao: o for o in base}["LTAC"].score - 60
    assert any("limit dışı" in n for n in by["LTAC"].notes) and any("Oraj" in n for n in by["LTAC"].notes)
    assert any(n.startswith("VFR, en iyi pist 07") for n in by["LTBQ"].notes)


def test_nearest_airports_filters():
    pos = (40.6, 31.5)
    rows = airports.nearest(pos, 3, min_rwy_m=3000, exclude_military=True)
    assert [a.icao for a, _ in rows][0] == "LTAC"
    assert all(a.longest_rwy_m >= 3000 and not a.military for a, _ in rows)
    assert [d for _, d in rows] == sorted(d for _, d in rows)
    assert any(a.military for a, _ in airports.nearest(pos, 10))


# ---------------------------------------------------------------- fatigue
def test_fdp_table():
    assert fatigue.max_fdp_minutes(datetime(2026, 1, 1, 8, 0), 2) == 13 * 60
    assert fatigue.max_fdp_minutes(datetime(2026, 1, 1, 8, 0), 4) == 12 * 60
    assert fatigue.max_fdp_minutes(datetime(2026, 1, 1, 22, 0), 2) == 11 * 60
    assert fatigue.max_fdp_minutes(datetime(2026, 1, 1, 22, 0), 10) == 9 * 60
    assert fatigue.max_fdp_minutes(datetime(2026, 1, 1, 5, 20), 1) == 12 * 60 + 15


def test_fatigue_rest_violation():
    rep_time = datetime(2026, 3, 2, 6, 0)
    hist = [fatigue.Duty(datetime(2026, 3, 1, 12, 0), datetime(2026, 3, 1, 23, 0), 480, 3)]
    rep = fatigue.assess(rep_time, 600, 2, hist)
    assert not rep.rest_before_ok and not rep.fdp_ok
    assert rep.risk.startswith("YASAK")


def test_fatigue_wocl():
    rep = fatigue.assess(datetime(2026, 3, 2, 23, 0), 8 * 60, 2)
    assert rep.wocl_min == 4 * 60


# ---------------------------------------------------------------- health
def test_health_detects_degradation_and_event():
    s = health.synthetic("ENG1", cycles=150, degrade_per_1000=-25.0, start_margin=30, event_at=100, seed=1)
    rep = health.analyse("ENG1", s)
    assert rep.egt_slope_per_1000 < 0
    assert rep.cycles_to_limit is not None
    assert rep.vib_anomalies
    assert rep.status in ("İZLEMEDE", "ACİL BAKIM")


def test_health_normal_engine():
    s = health.synthetic("ENG2", cycles=80, degrade_per_1000=-1.0, start_margin=60, seed=2)
    assert health.analyse("ENG2", s).status == "NORMAL"


# ---------------------------------------------------------------- sim
def test_simulator_progresses_and_lands():
    model = SimpleNamespace(name="A320", fuel_kgh=2500, speed_kt=447, alt_ft=39800, mtype="Dar Gövde Yolcu")
    f = SimpleNamespace(ident="T1", lat=ESB[0], lon=ESB[1], heading=0, speed=0, altitude=35000,
                        route=[ESB, IST], dist_nm=0.0, fuel_kg=0.0, status="ACTIVE")
    s = sim.Simulator(time_scale=60, loop=False)
    st = s.step(f, model, 0.5, 0.0)
    assert st.phase == "CLIMB" and st.vs_fpm > 0
    t = 0.0
    phases = set()
    while st.arrived_at is None and t < 2000:
        t += 0.5
        st = s.step(f, model, 0.5, t)
        phases.add(st.phase)
    assert {"CLIMB", "CRUISE", "DESCENT"} <= phases
    assert st.phase == "LANDED"
    assert geo.haversine_nm((f.lat, f.lon), IST) < 0.5
    assert 0 < st.burned_kg < 2500
    assert f.dist_nm == pytest.approx(geo.haversine_nm(ESB, IST), rel=0.02)


def test_tcas_ra_response_resolves_head_on_conflict():
    """Aynı seviyede karşılıklı iki uçak: RA'ya uyulduğunda CPA'da dikey ayrım oluşmalı."""
    model = SimpleNamespace(name="A320", fuel_kgh=2500, speed_kt=447, alt_ft=39800, mtype="Dar Gövde Yolcu")
    ESB_, ADB_ = (40.128, 32.995), (38.292, 27.157)
    a0, b0 = geo.intermediate(ESB_, ADB_, 0.42), geo.intermediate(ADB_, ESB_, 0.42)
    fa = SimpleNamespace(ident="A", lat=a0[0], lon=a0[1], heading=0, speed=0, altitude=33000, route=[ESB_, ADB_],
                         dist_nm=0.0, fuel_kg=0.0, status="ACTIVE")
    fb = SimpleNamespace(ident="B", lat=b0[0], lon=b0[1], heading=0, speed=0, altitude=33000, route=[ADB_, ESB_],
                         dist_nm=0.0, fuel_kg=0.0, status="ACTIVE")
    s = sim.Simulator(time_scale=4, loop=False)
    pairs, min_range, vsep_at_min = {}, 1e9, None
    t = 0.0
    for _ in range(400):
        t += 0.5
        for f in (fa, fb):
            s.step(f, model, 0.5, t)
        tracks = [conflict.Track(f.ident, f.lat, f.lon, f.altitude, s.state[f.ident].gs_kt, s.ground_track(f),
                                 s.state[f.ident].vs_fpm) for f in (fa, fb)]
        adv = conflict.scan(tracks, "PROXIMATE")
        cur = {(x.a, x.b): x for x in adv}
        for x in adv:
            if x.level in ("RA", "LOSS") and (x.a, x.b) not in pairs:
                pairs[(x.a, x.b)] = (1 if x.action_a.startswith("CLIMB") else -1, 1 if x.action_b.startswith("CLIMB") else -1)
        for p in list(pairs):
            if p not in cur or cur[p].t_cpa_s <= 0:
                del pairs[p]
        senses = {}
        for (ia, ib), (sa, sb) in pairs.items():
            senses[ia], senses[ib] = sa, sb
        for f in (fa, fb):
            s.set_ra(f.ident, senses.get(f.ident, 0))
        rng = geo.haversine_nm((fa.lat, fa.lon), (fb.lat, fb.lon))
        if rng < min_range:
            min_range, vsep_at_min = rng, abs(fa.altitude - fb.altitude)
    assert min_range < 2.0                      # yatayda gerçekten kesiştiler
    assert vsep_at_min >= 600                   # RA sayesinde çarpışma önlendi (TCAS ALIM ~600-700 ft)
    # çatışma bittikten sonra atanmış seviyeye dönüş başlamış olmalı
    assert abs(s.state["A"].ra_offset_ft) < 2500
