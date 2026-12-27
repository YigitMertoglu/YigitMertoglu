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
