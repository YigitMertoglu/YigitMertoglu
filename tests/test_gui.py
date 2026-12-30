"""Arayüz duman testleri (Tkinter): her rolde tüm modüller ve ana pencereler hatasız açılır; sunucu kipinde
oturum açma ve güvenlik merkezindeki sunucu durumu.

Ekran gerektirir. GOKVATAN_GUI_TESTS=1 ile, bir X ekranında ve AYRI BİR SÜREÇTE çalışır (Linux'ta `xvfb-run -a`):
    GOKVATAN_GUI_TESTS=1 xvfb-run -a python -m pytest tests/test_gui.py
Diğer testlerle aynı oturumda toplanırsa atlanır (conftest.py): Tk nesneleri sunucu testlerinin iş parçacıklarında
toplanırsa süreç çökebilir. Otomatik testte Linux işinde çalışır. Arayüzdeki her yakalanmamış hata (Tk geri
çağırma hatası) testi düşürür.
"""
from __future__ import annotations

import os
import time
import traceback

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("GOKVATAN_GUI_TESTS") != "1",
                                reason="arayüz testleri: GOKVATAN_GUI_TESTS=1 ve ekran gerekir")

PEOPLE = [("1001", "Ayşe Yılmaz", "admin", "740318"), ("3101", "Selin Arslan", "ops", "518204"),
          ("2101", "Kerem Uçar", "captain", "835162"), ("2201", "Deniz Aksoy", "atc", "602915"),
          ("5101", "Burak Demir", "technical", "927351"), ("6101", "Elif Şahin", "ground", "461829"),
          ("4401", "Can Öztürk", "cybersecurity", "395017"), ("7101", "Zeynep Koç", "safety", "284736")]


def drive(root, script, timeout: float = 180.0) -> None:
    """Senaryoyu Tk ana döngüsü içinde yürütür (arka plan iş parçacıkları `after` ile ana döngüye döner; bunun için
    ana döngünün gerçekten çalışıyor olması gerekir).

    script bir üreticidir: `yield saniye` bekler; `yield (koşul, açıklama)` koşul doğru olana kadar bekler.
    """
    state = {"error": None, "done": False}
    gen = script()
    deadline = time.time() + timeout

    def step(cond=None, label="", until=0.0):
        try:
            if time.time() > deadline:
                raise TimeoutError(f"arayüz senaryosu zaman aşımı: {(label() if callable(label) else label) or 'bekleme'}")
            if cond is not None and not cond():
                root.after(30, lambda: step(cond, label))
                return
            if until and time.time() < until:
                root.after(30, lambda: step(None, label, until))
                return
            y = next(gen)
        except StopIteration:
            state["done"] = True
            root.quit()
            return
        except BaseException as ex:                       # noqa: BLE001 - test hatası ana döngü dışına taşınır
            state["error"] = ex
            root.quit()
            return
        if isinstance(y, tuple):
            root.after(10, lambda: step(y[0], y[1]))
        else:
            root.after(10, lambda: step(None, "", time.time() + float(y or 0)))

    root.after(50, step)
    root.mainloop()
    if state["error"] is not None:
        raise state["error"]
    assert state["done"]


def toplevels(root) -> list:
    import tkinter as tk
    out, stack = [], list(root.winfo_children())
    while stack:
        w = stack.pop()
        if isinstance(w, tk.Toplevel):
            out.append(w)
        stack.extend(w.winfo_children())
    return out


def find(root, cls):
    stack = list(root.winfo_children())
    while stack:
        w = stack.pop()
        if isinstance(w, cls):
            return w
        stack.extend(w.winfo_children())
    return None


@pytest.fixture
def app(monkeypatch):
    """Ana pencere: açılış animasyonu, ağ (hava durumu) ve yazıcı taraması kapalı; ileti kutuları kaydedilir."""
    try:
        import tkinter as tk
        tk.Tk().destroy()
    except Exception as ex:                                   # ekran yok
        pytest.skip(f"Tk başlatılamadı: {ex}")
    import tkinter.messagebox as mb
    import tkinter.simpledialog as sd

    from gokvatan import ops, printing
    from gokvatan.intro import IntroSettings
    IntroSettings(enabled=False, sound=False).save()
    monkeypatch.setattr(printing, "discover", lambda runner=None: [])
    monkeypatch.setattr(ops.OpsEngine, "load_weather", lambda self: None)
    notes = []
    for name in ("showwarning", "showinfo", "showerror"):
        monkeypatch.setattr(mb, name, lambda *a, _n=name, **k: notes.append((_n, a)))
    for name in ("askyesno", "askokcancel", "askyesnocancel"):
        monkeypatch.setattr(mb, name, lambda *a, **k: False)
    monkeypatch.setattr(sd, "askstring", lambda *a, **k: None)

    created = []
    # Otomatik çöp toplama test boyunca kapalı: toplama hangi iş parçacığında bellek ayrılırken tetiklenirse orada
    # çalışır. Önceki pencerelerin Tk nesneleri testin sunucu iş parçacığında toplanırsa her değişken ana döngüyü
    # bir saniye bekler; sunucu isteği istemcinin 4 sn zaman aşımını geçer (aralıklı hata, 5.3.1'de de vardı).
    # Toplama yalnızca test sonunda, ana iş parçacığında yapılır.
    import gc
    gc.collect()
    gc.disable()

    def make():
        from gokvatan.ui import mainwindow as MW
        mw = MW.MainWindow()
        mw.errors = []
        mw.notes = notes
        mw.root.report_callback_exception = lambda *a: mw.errors.append("".join(traceback.format_exception(*a)))
        mw.root.geometry("1440x880+0+0")
        created.append(mw)
        return mw

    yield make
    for mw in created:
        try:
            if mw.session_id:
                mw._end_session("logout")
            mw.ops.stop()
            # Bekleyen `after` işleri iptal edilir: Tcl olay döngüsü süreç genelidir; kapanan pencerenin işleri
            # sonraki testin ana döngüsünde çalışmaya kalkar ("invalid command name", bgerror) ve onu yavaşlatır.
            for job in mw.root.tk.splitlist(mw.root.tk.call("after", "info")):
                mw.root.after_cancel(job)
            mw.root.destroy()
        except Exception:
            pass
    created.clear()
    # Kapanan pencerelerin Tk nesneleri burada, ana iş parçacığında toplanmalı. Çöp toplayıcı bunları sonradan başka
    # bir iş parçacığında (ör. testin sunucusunda) toplarsa Tkinter her değişken için ana döngüyü bir saniye bekler;
    # Tk yorumlayıcısının kendisi başka iş parçacığında toplanırsa süreç çöker. Uygulamada ana döngü hep çalıştığı
    # ve tek ana pencere olduğu için bu durum yalnızca testlerde ortaya çıkar. Bu yüzden arayüz testleri ayrı bir
    # süreçte çalışır (conftest.py) ve her testin sonunda depo önbelleği bırakılıp çöp toplanır.
    from cockpit_ai.store import reset_store
    reset_store()
    gc.collect()
    gc.collect()
    gc.enable()
    from cockpit_ai import notify
    notify.wait_idle()


def _login_with_dialog(mw, staff_id: str, pin: str):
    """Gerçek giriş penceresi: alanları doldurur, PBKDF2 iş parçacığının bitmesini bekler (alt senaryo)."""
    import cockpit_ai.ui as CUI
    yield (lambda: find(mw.root, CUI.CockpitLogin) is not None, "giriş penceresi")
    dlg = find(mw.root, CUI.CockpitLogin)
    dlg.e_id.insert(0, staff_id)
    dlg.e_pin.insert(0, pin)
    dlg._login()
    yield (lambda: mw.actor is not None and mw.actor.staff_id == staff_id,
           lambda: f"{staff_id} girişi; pencere: {dlg.msg.cget('text') if dlg.winfo_exists() else '-'}; "
                   f"iletiler: {mw.notes[-3:]}")
    yield 0.3


def _switch_user(mw, store, staff_id: str, pin: str) -> None:
    for w in toplevels(mw.root):
        w.destroy()
    mw._on_login(store.authenticate(staff_id, pin))


def test_every_module_opens_for_every_role(app):
    """Her rol kendi modüllerini görür; her modül sayfası hatasız açılır; yetkisi olmayan modül listede yoktur."""
    from cockpit_ai.accounts import AccountStore
    from cockpit_ai.permissions import ROLES
    store = AccountStore()
    for sid, name, role, pin in PEOPLE:
        store.create(sid, name, role, pin, by="test")
    assert {p[2] for p in PEOPLE} == set(ROLES)
    mw = app()
    seen = {}

    def script():
        yield from _login_with_dialog(mw, "1001", "740318")
        for i, (sid, _name, role, pin) in enumerate(PEOPLE):
            if i:
                mw._end_session("logout")
                yield 0.2
                _switch_user(mw, store, sid, pin)
                yield 0.3
            keys = [m.key for m in mw.modules]
            seen[role] = keys
            for key in keys:
                mw.open_module(key)
                yield 0.15
                assert mw.current == key and key in mw.pages, key

    drive(mw.root, script)
    assert not mw.errors, "\n".join(mw.errors)
    assert "personnel" in seen["admin"] and "personnel" not in seen["atc"]
    assert "security" in seen["cybersecurity"] and "console" not in seen["ground"]
    assert "sms" in seen["safety"]


def test_main_dialogs_and_tools_open(app):
    """Uçuş planı, operasyon, emniyet araçları, görüşme kaydı, asistan, yazıcı, istasyon ve kurum pencereleri."""
    from cockpit_ai.accounts import AccountStore
    from gokvatan.ui import dialogs, printing as uprinting, safety, station
    from gokvatan.ui import intro as uintro
    store = AccountStore()
    store.create("1001", "Ayşe Yılmaz", "admin", "740318", by="test")
    mw = app()
    names = ("FlightPlanDialog", "OperationsWindow", "CockpitAIWindow", "CommsEntryDialog", "CompanyDialog",
             "AboutDialog", "ShortcutsDialog", "PrinterDialog", "IntroSettingsDialog", "StationDialog")

    def script():
        yield from _login_with_dialog(mw, "1001", "740318")
        mw.open_module("console")
        yield 0.3
        mw._new_flight()
        mw._open_operations()
        mw._open_assistant()
        mw._new_comms()
        for cls in (dialogs.CompanyDialog, dialogs.AboutDialog, dialogs.ShortcutsDialog, uprinting.PrinterDialog,
                    uintro.IntroSettingsDialog):
            cls(mw)
        station.StationDialog(mw.root, mw.actor_id, on_saved=lambda: None)
        yield 0.5
        opened = {w.__class__.__name__ for w in toplevels(mw.root)}
        missing = [n for n in names if n not in opened]
        assert not missing, f"açılmayan pencereler: {missing}"
        for w in toplevels(mw.root):
            w.destroy()
        mw.open_module("safety")
        yield 0.3
        panel = find(mw.pages["safety"], safety.SafetyPanel)
        assert panel is not None
        assert {"fuel", "metar", "divert", "traffic", "birds", "ftl", "engine"} <= set(panel.tools)
        for tool in panel.tools.values():
            panel.nb.select(tool)
            for meth in ("run", "refresh"):
                fn = getattr(tool, meth, None)
                if callable(fn):
                    fn()
            yield 0.1

    drive(mw.root, script)
    assert not mw.errors, "\n".join(mw.errors)


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def test_console_layout_small_screen_and_data_blocks(app):
    """QC A-1: 1366×768 ekranda (pencere iç yüksekliği 700 piksel) seçili uçuş düğmeleri pencere içinde kalır.
    QC A-2: yoğun kümede veri blokları birbirine ve başka iz sembollerine binmez; sürüklenen blok yerinde kalır."""
    import random

    from cockpit_ai.accounts import AccountStore
    store = AccountStore()
    store.create("1001", "Ayşe Yılmaz", "admin", "740318", by="test")
    mw = app()
    seen = {}

    def script():
        yield from _login_with_dialog(mw, "1001", "740318")
        mw.open_module("console")
        # Arka planda daha yeni sürüm etkinleştirildi: durum çubuğunda bildirim, operasyon kaydında iz
        from gokvatan.ui import mainwindow as mwmod
        orig = mwmod.staged_version
        mwmod.staged_version = lambda app_dir, running: "9.9.9"
        try:
            mw._check_staged_update()
            assert "9.9.9" in mw.sb["update"].cget("text") and mw.staged_update == "9.9.9"
            assert any(r.get("action") == "GUNCELLEME" for r in mw.ops.oplog.tail(5))
        finally:
            mwmod.staged_version = orig
        mw._check_staged_update()
        assert mw.sb["update"].cget("text") == ""
        root = mw.root
        for w, h in ((1366, 700), (1280, 650)):
            root.geometry(f"{w}x{h}+0+0")
            yield 0.6
            root.update_idletasks()
            for b in (mw.btn_edit, mw.btn_ops, mw.btn_rpt, mw.btn_emg):
                bottom = b.winfo_rooty() + b.winfo_height() - root.winfo_rooty()
                assert b.winfo_ismapped() and bottom <= root.winfo_height(), \
                    f"{w}x{h}: '{b.cget('text')}' düğmesi pencere dışında ({bottom} > {root.winfo_height()})"
        root.geometry("1440x880+0+0")
        yield 0.6
        # Yoğun küme: 10 iz yaklaşık 0,5° × 0,7° içinde
        sc = mw.scope
        rnd = random.Random(7)
        for f in mw.ops.data.flights[:10]:
            f.lat, f.lon = 39.0 + rnd.uniform(-0.25, 0.25), 35.0 + rnd.uniform(-0.35, 0.35)
            mw.ops.sim.state.pop(f.ident, None)
        sc.center_on(39.0, 35.0, 300)
        sc.draw_dynamic()
        w, h = sc.wh
        hits = [(i, x, y, b) for i, x, y, b in sc._hit if b and 0 <= x <= w and 0 <= y <= h]
        boxes = [(i, b) for i, x, y, b in hits]
        bad = [(a[0], b[0]) for k, a in enumerate(boxes) for b in boxes[k + 1:] if _overlap(a[1], b[1])]
        assert not bad, f"üst üste binen veri blokları: {bad}"
        on_sym = [(i, j) for i, b in boxes for j, x, y, _b in hits
                  if j != i and _overlap(b, (x - 4, y - 4, x + 4, y + 4))]
        assert not on_sym, f"başka iz sembolünü örten bloklar: {on_sym}"
        # Konum her çizimde değişmez (titreme yok)
        before = dict(boxes)
        sc.draw_dynamic()
        after = {i: b for i, x, y, b in sc._hit if b}
        assert all(after[i] == b for i, b in before.items()), "veri blokları yeniden çizimde yer değiştirdi"
        # Operatör bir bloğu sürükler: blok bırakıldığı yerde kalır, harita kaymaz
        ident, x, y, b = hits[0]
        center = (sc.clat, sc.clon)
        px, py = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        sc.event_generate("<ButtonPress-1>", x=int(px), y=int(py))
        sc.event_generate("<B1-Motion>", x=int(px) + 30, y=int(py) + 40)
        sc.event_generate("<B1-Motion>", x=int(px) + 60, y=int(py) + 80)
        sc.event_generate("<ButtonRelease-1>", x=int(px) + 60, y=int(py) + 80)
        yield 0.2
        sc.draw_dynamic()
        nb = next(bb for i, _x, _y, bb in sc._hit if i == ident and bb)
        seen["moved"] = (round(nb[0] - b[0]), round(nb[1] - b[1]))
        seen["map_still"] = (sc.clat, sc.clon) == center
        sc.reset_labels()
        assert not sc.label_offsets

    drive(mw.root, script, timeout=90)
    assert not mw.errors, "\n".join(mw.errors)
    assert seen == {"moved": (60, 80), "map_still": True}


def test_server_mode_login_and_security_center(app, tmp_path):
    """Sunucu kipi: gerçek giriş penceresiyle sunucuya oturum, güvenlik merkezinde sunucu durumu ve zincir
    doğrulaması, tüm sekmeler, oturumu kapatma."""
    from cockpit_ai.accounts import AccountStore
    from cockpit_ai.server import ServerDB, ServerThread
    from cockpit_ai.store import RemoteStore, save_station_config
    db = ServerDB(tmp_path / "sunucu.db")
    srv = ServerThread(db).start()
    try:
        key = db.add_station("TWR-01")
        rs = RemoteStore(srv.url, key, cache_dir=tmp_path / "c0")
        try:
            AccountStore(store=rs).create("1001", "Ayşe Yılmaz", "admin", "740318", by="first-run")
        except Exception as ex:
            raise AssertionError(f"{ex} / {rs.last_error} / {srv.url}") from None
        db.add_station("OPS-01")
        save_station_config({"mode": "server", "url": srv.url, "key": key})
        mw = app()
        result = {}

        def script():
            yield from _login_with_dialog(mw, "1001", "740318")
            mw.open_module("security")
            yield 0.3
            from gokvatan.ui.security import SecurityCenter
            page = find(mw.pages["security"], SecurityCenter)
            assert page is not None and "server" in page.tabs, "sunucu durumu sekmesi yok"
            page.select("server")
            tab = page.tabs["server"]
            # İlk yükleme sürerken yeni istek yok sayılır (sekme meşgul); bitmesini bekle, sonra doğrula.
            yield (lambda: tab.loaded and not tab.busy, "sunucu durumunun ilk yüklemesi")
            tab.load(verify=True)
            yield (lambda: any(r["event"] == "SERVER_VERIFY" for r in db.all_rows("audit")),
                   lambda: f"zincir doğrulaması (meşgul: {tab.busy}, durum: {tab.lbl_time.cget('text')!r}, "
                           f"uyarı: {tab.lbl_warn.cget('text')!r})")
            yield 0.6
            result["stations"] = len(page.tabs["server"].tv_st.get_children())
            for k in list(page.tabs):
                page.select(k)
                yield 0.2
            mw._end_session("logout")
            yield 0.3

        drive(mw.root, script)
        assert not mw.errors, "\n".join(mw.errors)
        assert result["stations"] == 2
        logins = [r for r in db.all_rows("audit") if r["event"] == "LOGIN_OK" and r.get("actor") == "1001"]
        assert logins and logins[-1]["station"] == "TWR-01"
    finally:
        srv.stop()


def test_reconnect_refreshes_open_page(app, tmp_path):
    """Sunucuya bir an ulaşılamazken açılan sayfa eksik okunur; bağlantı geri gelince açık sayfa kendiliğinden yeniden
    okunmalıdır (QC: Emniyet Yöneticisi girişinde olay listesinin boş açılması)."""
    from datetime import datetime, timedelta

    from cockpit_ai.accounts import AccountStore
    from cockpit_ai.server import ServerDB, ServerThread
    from cockpit_ai.store import RemoteStore, save_station_config
    from gokvatan import sms as S
    db = ServerDB(tmp_path / "sunucu.db")
    srv = ServerThread(db).start()
    try:
        key = db.add_station("OPS-01")
        rs = RemoteStore(srv.url, key, cache_dir=tmp_path / "c0")
        AccountStore(store=rs).create("1001", "Ayşe Yılmaz", "admin", "740318", by="first-run")
        save_station_config({"mode": "server", "url": srv.url, "key": key})
        mw = app()
        seen = {}

        def script():
            from gokvatan.ui.sms import CasesTab
            yield from _login_with_dialog(mw, "1001", "740318")
            S.submit(mw.actor, datetime.now() - timedelta(hours=1), "LTAC", S.CATEGORIES[0], "Deneme bildirimi",
                     "Bağlantı kesintisi testi için örnek olay.")
            store = mw.store.store
            assert isinstance(store, RemoteStore)
            # Kesinti: istemci çevrimdışı kipte, önbellek boş (yeni oturumdaki gibi)
            store._offline_until, store.last_error = time.time() + 3600, "test: sunucuya ulaşılamıyor"
            store._rows.clear()
            store._cursor.clear()
            mw.open_module("sms", "cases")
            yield 0.6
            cases = find(mw.pages["sms"], CasesTab)
            seen["offline"] = len(cases.tv.get_children())
            # Bağlantı geri geldi (arka plandaki eşitleme yoklamasının yaptığı gibi)
            store._offline_until, store.last_error = 0.0, ""
            yield (lambda: len(cases.tv.get_children()) > 0, "bağlantı dönünce olay listesinin yenilenmesi")
            seen["online"] = len(cases.tv.get_children())
            mw._end_session("logout")
            yield 0.3

        drive(mw.root, script, timeout=60)
        assert not mw.errors, "\n".join(mw.errors)
        assert seen == {"offline": 0, "online": 1}
    finally:
        srv.stop()


def test_live_traffic_from_recording(app, tmp_path):
    """5.4: kayıttan oynatılan ADS-B verisi haritada ve trafik listesinde. Planla eşleşen iz plan kimliğiyle, eşleşmeyen
    iz çağrı işaretiyle görünür; 7700 kodu acil durum uyarısı verir; plan işlemleri planı olmayan izde kapalıdır; tüm
    modüller canlı kaynakla açılır; kaynak ayar penceresinden simülasyona dönülür."""
    from avionics import adsb
    from cockpit_ai.accounts import AccountStore
    from gokvatan import traffic
    from gokvatan.models import DataMgr
    from gokvatan.ui import safety, trafficsrc
    store = AccountStore()
    store.create("1001", "Ayşe Yılmaz", "admin", "740318", by="test")
    (tmp_path / "plan").mkdir()
    d = DataMgr(tmp_path / "plan")

    def extra(t, i):
        out = [adsb.sbs_line(3, "4BFFF0", t, alt_ft=17000, lat=39.3 + i * 0.002, lon=34.0),
               adsb.sbs_line(4, "4BFFF0", t, gs_kt=420, track_deg=0, vs_fpm=0)]
        if i % 5 == 0:
            out.append(adsb.sbs_line(1, "4BFFF0", t, callsign="ACL77"))
        if i % 10 == 0:
            out.append(adsb.sbs_line(6, "4BFFF0", t, alt_ft=17000, squawk="7700"))
        return out
    path = tmp_path / "kayit.log"
    traffic.write_synthetic_recording(path, d.flights, d.models, duration_s=90, t0=time.time() - 3600, extra=extra)
    traffic.save_config({"source": "replay", "file": str(path), "speed": 30})
    mw = app()
    seen = {}

    def script():
        assert mw.ops.is_live
        yield from _login_with_dialog(mw, "1001", "740318")
        mw.open_module("console")
        yield (lambda: mw.ops.source.finished and "ACL77" in mw.ops.live, "kaydın oynatılması")
        yield 1.2
        live = mw.ops.live
        seen["planned"] = sum(1 for f in live.values() if f.plan is not None)
        assert mw.tv.exists("ACL77") and mw.tv.exists("TK-1846")
        assert mw.tv.item("ACL77", "values")[2] == "A7700"
        assert any(a.level == "EMERG" and a.ident == "ACL77" for a in mw.ops.alerts.values())
        assert mw.alerts_tv.exists("EM:4BFFF0")
        assert any(i == "ACL77" for i, *_ in mw.scope._hit)
        assert "Kayıttan oynatma" in mw.sb["src"].cget("text")
        mw.select("ACL77")
        assert "eşleşmedi" in mw.det["rt"].cget("text") and "7700" in mw.det["st"].cget("text")
        assert mw.btn_edit.instate(["disabled"]) and not mw.btn_emg.instate(["disabled"])
        mw._edit_selected()
        assert mw.notes and "Uçuş planı yok" in mw.notes[-1][1][0]
        mw._open_safety_dialog("divert", mw._sel_flight())
        yield 0.5
        tool = find(mw.root, safety.DivertTool)
        assert tool is not None and tool.tv.get_children(), "canlı iz için alternatif meydan listesi boş"
        mw.select("TK-1846")
        assert not mw.btn_edit.instate(["disabled"])
        for w in toplevels(mw.root):
            w.destroy()
        for mod in list(mw.modules):
            mw.open_module(mod.key)
            yield 0.15
        mw.open_module("console")
        dlg = trafficsrc.TrafficSourceDialog(mw.root, mw.actor_id, mw._apply_traffic)
        dlg.src.set("sim")
        dlg._sync()
        dlg._save()
        yield 0.6
        assert not mw.ops.is_live and mw.tv.exists("TK-1846") and not mw.tv.exists("ACL77")
        assert "simülasyon" in mw.sb["src"].cget("text")
        assert traffic.load_config()["source"] == "sim"

    drive(mw.root, script, timeout=120)
    assert not mw.errors, "\n".join(mw.errors)
    assert seen["planned"] >= 10


def test_schedule_page_and_source_dialog(app, tmp_path):
    """5.6: tarife kaynağı ayar penceresinden bağlanır; uçuşlar tarife sayfasında, havadakiler haritada tahmini konumla
    görünür; tarife uçuşunun planı düzenlenemez; yolcu hakları seçilen uçuşla açılır; kaynak kaybolunca uyarı verilir."""
    from cockpit_ai.accounts import AccountStore
    from gokvatan import schedule
    from gokvatan.ui import schedule as uisched
    AccountStore().create("1001", "Ayşe Yılmaz", "admin", "740318", by="test")
    path = tmp_path / "tarife.csv"
    schedule.write_sample(path, "ESB")
    os.utime(path, (time.time() - 60,) * 2)
    mw = app()

    def script():
        yield from _login_with_dialog(mw, "1001", "740318")
        mw.open_module("schedule")
        page = find(mw.root, uisched.ScheduleCenter)
        assert page.empty.winfo_manager() and not page.main.winfo_manager()
        dlg = uisched.ScheduleSourceDialog(mw.root, "1001", mw._schedule_saved)
        dlg.src.set("file")
        dlg._sync()
        dlg.e["home"].insert(0, "ESB")
        dlg.e["file"].insert(0, str(path))
        dlg._test()
        yield (lambda: "48 uçuş" in dlg.lbl.cget("text"), "kaynak sınaması")
        m = uisched.MappingDialog(dlg, dlg.report, {}, lambda _m: None)
        assert "Uçuş No" in m.c["flight"].get()
        m.close()
        dlg._save()
        yield (lambda: mw.ops.schedule is not None and mw.ops.schedule.entries, "tarifenin okunması")
        page.fill(True)
        rows = page.tv.get_children()
        assert page.main.winfo_manager() and len(rows) > 20
        late = next(i for i in rows if "late" in page.tv.item(i, "tags"))
        page.tv.selection_set(late)
        yield 0.3
        page.on_pax()
        assert mw.current == "ground"
        mw.open_module("console")
        yield (lambda: mw.ops.est and mw.tv.get_children(), "tahmini konumlar")
        ident = next(iter(mw.ops.est))
        mw.select(ident)
        assert "taranmıyor" in mw.det["tr"].cget("text")
        mw._edit_selected()
        mw._delete_selected()
        assert mw.ops.data.get(ident) is not None and not [w for w in toplevels(mw.root)]
        for mod in mw.modules:
            mw.open_module(mod.key)
            yield 0.2
        path.unlink()
        mw.ops.schedule.poll()
        yield (lambda: "SCHED" in mw.ops.alerts, "kesinti uyarısı")
        assert not mw.schedule_status()[0]
    drive(mw.root, script)
    assert schedule.load_config()["home"] == "ESB"


def test_install_wizard_pages_install_and_failure(tmp_path, monkeypatch):
    """Kurulum sihirbazı: sayfalar, doğrulama, sahte kurulum betiğiyle ilerleme, sonuç ve hata sayfası."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as ex:                                   # ekran yok
        pytest.skip(f"Tk başlatılamadı: {ex}")
    import tkinter.messagebox as mb

    from gokvatan.kurulum import sihirbaz as sz
    monkeypatch.setattr(mb, "askyesno", lambda *a, **k: False)
    monkeypatch.setattr(sz, "launch_installed", lambda plan: launched.append(plan.target))
    launched, runs = [], []

    class FakeRun(sz.ScriptRun):
        def start(self):
            runs.append(self)
            for ln in ("[1/6] Python denetleniyor", "[3/6] Program dosyaları kuruluyor (yalnızca değişenler)",
                       "  Dosyalar hazırlanıyor: 25/50"):
                self.events.put(("line", ln))
            return self

        def end(self, code, lines):
            for ln in lines:
                self.events.put(("line", ln))
            self.events.put(("exit", code))

    w = sz.Wizard(root, runner=FakeRun, admin=True)
    target = tmp_path / "kok"
    gui_state = {}

    def scenario():
        yield 0.1
        assert isinstance(w.page, sz.WelcomePage) and str(w.btn_back.cget("state")) == "disabled"
        w.next()
        assert isinstance(w.page, sz.KindPage)
        w.next()
        folder = w.page
        assert isinstance(folder, sz.FolderPage)
        folder.var.set("goreli/yol")
        w.next()
        assert isinstance(w.page, sz.FolderPage) and "tam yol" in w.error.cget("text")
        folder.var.set(str(target))
        w.next()
        conn = w.page
        assert isinstance(conn, sz.ConnectionPage)
        conn.mode.set("sunucu")
        conn._mode()
        conn.url.set("ftp://x")
        w.next()
        assert isinstance(w.page, sz.ConnectionPage) and "http" in w.error.cget("text")
        conn.url.set("http://127.0.0.1:9")
        conn.key.set("k" * 30)
        conn._test()
        yield (lambda: "Sınanıyor" not in str(conn.result.cget("text")), "bağlantı sınaması")
        assert "ulaşılamıyor" in str(conn.result.cget("text"))
        w.next()
        opts = w.page
        assert isinstance(opts, sz.OptionsPage) and str(opts.chk_auto.cget("state")) == "normal"
        w.next()
        assert isinstance(w.page, sz.SummaryPage) and w.btn_next.cget("text") == "Kur"
        w.next()
        assert isinstance(w.page, sz.InstallPage) and w.installing
        assert str(w.btn_next.cget("state")) == "disabled"
        cmd = runs[-1].cmd
        assert str(target) in cmd and ("-AutoUpdate" in cmd or "--auto-update" in cmd)
        yield (lambda: w.page.step_total == 6, "ilerleme satırları")
        inst = w.page
        assert 0 < float(inst.bar.cget("value")) < 1000 and "Adım 3 / 6" in inst.stage.cget("text")
        w.cancel()                                                   # kurulum sürerken kapatılamaz
        assert "kapatılamaz" in w.error.cget("text")
        runs[-1].end(0, ["SONUÇ: 5.4.0 -> 5.5.0 güncellendi: 50 dosya; alınan 3 dosya", "[6/6] Otomatik güncelleme"])
        yield (lambda: isinstance(w.page, sz.DonePage), "sonuç sayfası")
        done = w.page
        assert done.ok and w.btn_next.cget("text") == "Son" and "alınan 3 dosya" in done.result
        assert str(w.btn_back.cget("state")) == "disabled"
        # Yeniden dene: başarısız kurulum, Geri ile Özet'e dönülür
        done.ok = False
        w.show(w.pages.index(w.page_of(sz.SummaryPage)))
        w.next()
        runs[-1].end(1, ["HATA: Diskte yeterli boş alan yok.", "HATA: Program dosyaları kurulamadı (ayrıntı yukarıda)."])
        yield (lambda: isinstance(w.page, sz.DonePage), "hata sayfası")
        assert not w.page.ok and w.btn_next.cget("text") == "Kapat"
        assert "boş alan" in w.page.error and "ayrıntı yukarıda" not in w.page.error
        assert str(w.btn_back.cget("state")) == "normal"
        w.show_log()
        gui_state["log"] = len(w.page_of(sz.InstallPage).lines)
        w.back()
        assert isinstance(w.page, sz.SummaryPage)
        w.next()
        runs[-1].end(0, ["SONUÇ: Program güncel (5.5.0); dosya alınmadı."])
        yield (lambda: isinstance(w.page, sz.DonePage) and w.page.ok, "ikinci deneme")
        w.next()                                                     # Son: program başlatılır, pencere kapanır
        yield (lambda: closed, "pencere kapandı")

    closed = []
    monkeypatch.setattr(root, "destroy", lambda: closed.append(True))
    drive(root, scenario, timeout=60)
    tk.Tk.destroy(root)
    assert launched == [str(target)] and gui_state["log"] >= 3


def test_install_wizard_server_kind_and_non_admin(tmp_path, monkeypatch):
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as ex:                                   # ekran yok
        pytest.skip(f"Tk başlatılamadı: {ex}")
    from gokvatan.kurulum import sihirbaz as sz
    w = sz.Wizard(root, admin=False)

    def scenario():
        yield 0.05
        w.next()
        assert isinstance(w.page, sz.WelcomePage) and "yönetici" in w.error.cget("text")
        w.admin = True
        w.next()
        kind = w.page
        kind.var.set("sunucu")
        kind._changed()
        assert w.plan.target == sz.default_target("sunucu")
        steps = [p.step for p in w.active()]
        assert "Sunucu ayarları" in steps and "Bağlantı" not in steps and "Seçenekler" not in steps
        w.page_of(sz.FolderPage).var.set(str(tmp_path / "sunucu"))
        w.next()
        w.next()
        sp = w.page
        assert isinstance(sp, sz.ServerPage)
        sp.db.set("postgresql")
        sp.db_url.set("mysql://x")
        w.next()
        assert "PostgreSQL" in w.error.cget("text")
        sp.db.set("sqlite")
        sp.cert.set(str(tmp_path / "yok.crt"))
        w.next()
        assert "birlikte" in w.error.cget("text")
        sp.cert.set("")
        sp.nssm.set(str(tmp_path / "nssm.exe"))
        (tmp_path / "nssm.exe").write_bytes(b"MZ")
        w.next()
        assert isinstance(w.page, sz.SummaryPage), w.error.cget("text")

    drive(root, scenario, timeout=30)
    root.destroy()
