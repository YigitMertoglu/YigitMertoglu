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
    import gc
    gc.collect()
    gc.collect()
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
            yield (lambda: any(r["event"] == "SERVER_VERIFY" for r in db.all_rows("audit")), "zincir doğrulaması")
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
