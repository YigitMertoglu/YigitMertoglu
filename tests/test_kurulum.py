"""Kurulum ve fark güncellemesi: sürümlü kurulum, yalnızca değişen dosyaların alınması, sabit bağlantı, geri alma,
eski sürümlerin temizlenmesi, onarım, sunucudan dağıtım, başlatıcı ve komut satırı."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cockpit_ai.client_guard import build_digest
from gokvatan.kurulum import motor
from gokvatan.kurulum.__main__ import main as cli
from gokvatan.kurulum.kaynak import FolderSource, ServerSource
from gokvatan.kurulum.motor import Install, Manifest, UpdateError

REPO = Path(__file__).resolve().parents[1]


def make_source(dst: Path, version: str = "9.0.0", edits: dict | None = None) -> Path:
    """Depodaki istasyon program dosyalarından bir sürüm klasörü (sürüm numarası ve istenen değişikliklerle)."""
    for rel in motor.scan(REPO):
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, p)
    init = dst / "gokvatan" / "__init__.py"
    text = init.read_text("utf-8")
    import re
    init.write_text(re.sub(r'__version__ = "[^"]+"', f'__version__ = "{version}"', text), "utf-8")
    for rel, extra in (edits or {}).items():
        with open(dst / rel, "a", encoding="utf-8") as fh:
            fh.write(extra)
    return dst


def test_manifest_matches_client_digest_and_excludes_server_code():
    m = motor.build_manifest(REPO)
    assert m.digest == build_digest(str(REPO))                     # istemci denetimindeki özetle aynı kural
    assert "main.py" in m.files and "requirements.txt" in m.files and "gokvatan/kurulum/motor.py" in m.files
    assert not [k for k in m.files if k.startswith("cockpit_ai/server/") or "__pycache__" in k or k.endswith(".pyc")]
    assert any(k.endswith(".webp") for k in m.files)               # özete girmeyen varlıklar da dağıtılır
    again = Manifest.from_json(json.loads(json.dumps(m.to_json())))
    assert again.digest == m.digest and again.files == m.files


@pytest.mark.parametrize("bad", [
    {"path": "../evil.py"}, {"path": "/etc/passwd"}, {"path": "gokvatan\\x.py"}, {"path": "C:/x.py"},
    {"path": "cockpit_ai/server/app.py"}, {"path": "gokvatan/__pycache__/x.pyc"}, {"path": "baska/x.py"},
    {"path": "gokvatan/.gizli.py"}, {"sha256": "z" * 64}, {"size": -1}, {"size": 10 ** 9}, {"size": "3"},
])
def test_manifest_rejects_unsafe_entries(bad):
    m = motor.build_manifest(REPO).to_json()
    entry = {"path": "gokvatan/ek.py", "sha256": "a" * 64, "size": 3}
    entry.update(bad)
    m["files"].append(entry)
    m.pop("digest")
    with pytest.raises(UpdateError):
        Manifest.from_json(m)


def test_manifest_rejects_bad_version_digest_and_missing_entry():
    good = motor.build_manifest(REPO).to_json()
    for change in ({"version": "5.5"}, {"version": "x.y.z"}, {"digest": "b" * 64}, {"files": []}):
        with pytest.raises(UpdateError):
            Manifest.from_json({**good, **change})
    no_main = {**good, "files": [f for f in good["files"] if f["path"] != "main.py"], "digest": ""}
    with pytest.raises(UpdateError):
        Manifest.from_json(no_main)
    with pytest.raises(UpdateError):
        motor.build_manifest(REPO / "docs")


def _ino(p: Path):
    st = os.stat(p)
    return st.st_dev, st.st_ino


def test_install_update_reuses_unchanged_files_rollback_and_prune(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.0.0")
    s2 = make_source(tmp_path / "s2", "9.0.1", {"avionics/fuel.py": "\n# yama 1\n"})
    s3 = make_source(tmp_path / "s3", "9.0.2", {"avionics/fuel.py": "\n# yama 2\n", "gokvatan/ops.py": "\n# 2\n"})
    inst = Install(tmp_path / "kok")
    r1 = inst.update(FolderSource(s1), compile_pyc=True)
    n = r1.files
    assert r1.status == "installed" and r1.fetched == n and r1.linked == 0
    assert inst.current_name() == "9.0.0" and (inst.root / "baslat.pyw").is_file()
    _, physical_one = inst.usage()

    r2 = inst.update(FolderSource(s2))
    assert r2.status == "updated" and (r2.from_version, r2.to_version) == ("9.0.0", "9.0.1")
    assert r2.fetched == 2 and r2.linked == n - 2                    # yalnızca fuel.py ve __init__.py alındı
    assert r2.fetched_bytes < 20_000 and "alınan 2 dosya" in r2.summary()
    v1, v2 = inst.versions_dir / "9.0.0", inst.versions_dir / "9.0.1"
    assert _ino(v1 / "main.py") == _ino(v2 / "main.py")             # değişmeyen dosya diskte bir kez
    assert _ino(v1 / "avionics/fuel.py") != _ino(v2 / "avionics/fuel.py")
    logical, physical = inst.usage()
    assert logical > 1.9 * physical_one and physical < 1.2 * physical_one
    cur = inst.current()
    assert cur["surum"] == "9.0.1" and cur["onceki"] == "9.0.0"

    r3 = inst.update(FolderSource(s3))
    assert r3.fetched == 3 and r3.pruned == ["9.0.0"]                # etkin + önceki dışındaki sürüm silindi
    assert inst.versions() == ["9.0.1", "9.0.2"] and not v1.exists()

    rb = inst.rollback()
    assert (rb.from_version, rb.to_version) == ("9.0.2", "9.0.1")
    assert inst.current()["surum"] == "9.0.1" and inst.current()["onceki"] == "9.0.2"
    events = [h["islem"] for h in inst.history()]
    assert events == ["kurulum", "guncelleme", "guncelleme", "geri_al"]


def test_current_older_and_repair(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.1.0")
    old = make_source(tmp_path / "old", "9.0.9")
    inst = Install(tmp_path / "kok")
    inst.update(FolderSource(s1), compile_pyc=False)
    assert inst.update(FolderSource(s1)).status == "current"
    r = inst.update(FolderSource(old))
    assert r.status == "older" and inst.current_name() == "9.1.0" and "eski" in r.summary()
    assert inst.update(FolderSource(old), allow_older=True).status == "updated"
    assert inst.current_name() == "9.0.9"
    inst.update(FolderSource(s1), compile_pyc=False)

    # Etkin sürümde bir dosya (aynı boyutta) değiştirilir: güncelleme denetimi bunu onarır, yerel bozuk dosya
    # yeni sürüme taşınmaz; etkin klasöre dokunulmaz, onarılmış sürüm ayrı klasöre hazırlanır.
    victim = inst.current_dir() / "avionics" / "fuel.py"
    data = victim.read_bytes()
    victim.write_bytes(data[:-1] + (b"#" if data[-1:] != b"#" else b"!"))
    r = inst.update(FolderSource(s1), compile_pyc=False)
    assert r.status == "updated" and r.repaired == 1 and r.fetched == 1
    assert inst.current_name().startswith("9.1.0-") and "onarıldı" in r.summary()
    assert (inst.current_dir() / "avionics" / "fuel.py").read_bytes() == data
    # Fazladan eklenen dosya da uyumsuzluktur
    (inst.current_dir() / "gokvatan" / "ek_kod.py").write_text("x = 1\n", "utf-8")
    assert inst.update(FolderSource(s1), compile_pyc=False).status == "updated"
    assert not (inst.current_dir() / "gokvatan" / "ek_kod.py").exists()


class _BadSource(FolderSource):
    def fetch(self, rel, e):
        data = super().fetch(rel, e)
        return data[:-1] + b"X" if rel == "avionics/fuel.py" else data


def test_failed_update_leaves_active_version_untouched(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.2.0")
    s2 = make_source(tmp_path / "s2", "9.2.1", {"avionics/fuel.py": "\n# değişti\n"})
    inst = Install(tmp_path / "kok")
    inst.update(FolderSource(s1), compile_pyc=False)
    before = inst.pointer.read_text("utf-8")
    with pytest.raises(UpdateError, match="özetle uyuşmuyor"):
        inst.update(_BadSource(s2), compile_pyc=False)
    assert inst.pointer.read_text("utf-8") == before
    assert not [p for p in inst.versions_dir.iterdir() if p.name != "9.2.0"]   # yarım klasör kalmadı
    assert not (inst.root / motor.LOCK).exists()
    assert inst.history()[-1]["islem"] == "hata"


def test_requirements_change_runs_pip_once_and_pip_failure_keeps_old(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.3.0")
    s2 = make_source(tmp_path / "s2", "9.3.1", {"avionics/fuel.py": "\n# 1\n"})
    s3 = make_source(tmp_path / "s3", "9.3.2", {"requirements.txt": "\nyeni-paket>=1\n"})
    calls = []
    inst = Install(tmp_path / "kok")
    inst.update(FolderSource(s1), pip=calls.append, compile_pyc=False)
    assert len(calls) == 1                                               # ilk kurulum
    inst.update(FolderSource(s2), pip=calls.append, compile_pyc=False)
    assert len(calls) == 1                                               # bağımlılık listesi değişmedi

    def failing(_req):
        raise UpdateError("Bağımlılıklar kurulamadı")
    with pytest.raises(UpdateError):
        inst.update(FolderSource(s3), pip=failing, compile_pyc=False)
    assert inst.current_name() == "9.3.1" and not (inst.versions_dir / "9.3.2").exists()
    r = inst.update(FolderSource(s3), pip=calls.append, compile_pyc=False)
    assert r.requirements_changed and len(calls) == 2 and calls[-1].name == "requirements.txt"


def test_lock_and_disk_space(tmp_path, monkeypatch):
    s1 = make_source(tmp_path / "s1", "9.4.0")
    inst = Install(tmp_path / "kok")
    lock = inst._lock()
    with pytest.raises(UpdateError, match="sürüyor"):
        inst.update(FolderSource(s1))
    lock.unlink()
    monkeypatch.setattr(motor.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 1024))
    with pytest.raises(UpdateError, match="disk alanı"):
        inst.update(FolderSource(s1))


def test_legacy_single_folder_install_is_migrated(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.5.0")
    root = tmp_path / "kok"
    shutil.copytree(s1, root / "app")                                    # 5.4 yerleşimi: kök/app
    r = Install(root).update(FolderSource(make_source(tmp_path / "s2", "9.5.1")), compile_pyc=False)
    assert r.linked == r.files - 1 and r.fetched == 1                    # eski kurulumdaki dosyalar kullanıldı
    assert "app" in r.pruned and not (root / "app").exists()


def test_launcher_runs_active_version_and_staged_notice(tmp_path):
    s1 = make_source(tmp_path / "s1", "9.6.0")
    s2 = make_source(tmp_path / "s2", "9.6.1", {"avionics/fuel.py": "\n# 1\n"})
    inst = Install(tmp_path / "kok")
    inst.update(FolderSource(s1), compile_pyc=False)
    inst.update(FolderSource(s2), compile_pyc=False)
    env = {**os.environ, "GOKVATAN_HOME": str(tmp_path / "veri")}

    def digest():
        out = subprocess.run([sys.executable, "-E", "-s", str(inst.root / "baslat.pyw"), "--client-digest"],
                             capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path, timeout=60).stdout
        return next((w for w in out.split() if len(w) == 64), "")
    assert digest() == inst.current_manifest().digest
    inst.rollback()
    assert digest() == inst.current_manifest().digest == motor.build_manifest(s1).digest
    out = subprocess.run([sys.executable, "-E", "-s", str(inst.root / "baslat.pyw"), "--kurulum", "durum"],
                         capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path, timeout=60).stdout
    assert "Etkin sürüm  : 9.6.0" in out and "Önceki sürüm : 9.6.1" in out
    # Çalışan 9.6.0 iken 9.6.1 etkinleştirilirse program yeniden açılınca yeni sürüm başlar
    inst.rollback()
    assert motor.staged_version(inst.versions_dir / "9.6.0", "9.6.0") == "9.6.1"
    assert motor.staged_version(inst.versions_dir / "9.6.1", "9.6.1") == ""
    assert motor.staged_version(REPO, "9.6.0") == "" and motor.install_root_of(REPO) is None
    # Bozuk etkin sürüm kaydında başlatıcı açılmaz; Türkçe mesaj yönlendirilmiş hata akışına (Windows'ta varsayılan
    # kod sayfası Türkçe karakterleri yazamaz) ve hata akışı olmayan pythonw'ye hatasız iletilir. Hata penceresi
    # testte açılmasın diye tkinter yok sayılır.
    (inst.root / "guncel.json").write_text("{}", "utf-8")
    launcher = str(inst.root / "baslat.pyw")
    for stderr_none in (False, True):
        code = ("import sys, runpy; sys.modules['tkinter'] = None; sys.argv = [sys.argv[1]]; "
                + ("sys.stderr = None; " if stderr_none else "") + "runpy.run_path(sys.argv[0], run_name='__main__')")
        r = subprocess.run([sys.executable, "-E", "-s", "-c", code, launcher], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, cwd=tmp_path, timeout=60)
        assert r.returncode == 2, r.stderr
        if stderr_none:
            assert r.stderr == ""
        else:
            assert "Etkin sürüm bilgisi (guncel.json) okunamadı" in r.stderr


def test_cli_commands(tmp_path, capsys):
    s1 = make_source(tmp_path / "s1", "9.7.0")
    s2 = make_source(tmp_path / "s2", "9.7.1", {"avionics/fuel.py": "\n# 1\n"})
    root = str(tmp_path / "kok")
    assert cli(["guncelle", "--hedef", root, "--kaynak", str(s1)]) == 1
    assert "sürümlü kurulum yok" in capsys.readouterr().out
    assert cli(["kur", "--hedef", root, "--kaynak", str(s1), "--pip-yok", "--derleme-yok"]) == 0
    assert "9.7.0 kuruldu" in capsys.readouterr().out
    assert cli(["guncelle", "--hedef", root, "--kaynak", str(s2), "--pip-yok"]) == 0
    out = capsys.readouterr().out
    assert "9.7.0 -> 9.7.1 güncellendi" in out and "alınan 2 dosya" in out
    assert cli(["guncelle", "--hedef", root, "--kaynak", str(s2)]) == 0
    assert "güncel" in capsys.readouterr().out
    assert cli(["durum", "--hedef", root, "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["etkin"] == "9.7.1" and st["surumler"] == ["9.7.0", "9.7.1"] and st["disk_fiziksel"] > 0
    assert cli(["geri-al", "--hedef", root]) == 0 and "geri alındı" in capsys.readouterr().out
    assert cli(["temizle", "--hedef", root]) == 0 and "silinen yok" in capsys.readouterr().out
    assert cli(["manifest", "--kaynak", str(s1)]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == "9.7.0"
    assert cli(["geri-al", "--hedef", str(tmp_path / "yok")]) == 1
    assert cli(["guncelle", "--hedef", root, "--sunucu", "--istasyon-ayari", str(tmp_path / "yok.json")]) == 1
    assert "okunamadı" in capsys.readouterr().out


# ------------------------------------------------------------------ sunucudan dağıtım
@pytest.fixture
def update_server(tmp_path):
    from cockpit_ai.server import ServerDB, ServerThread
    from cockpit_ai.server.updates import UpdateFeed
    src = make_source(tmp_path / "sunucu_surumu", "9.8.1", {"avionics/fuel.py": "\n# sunucudaki sürüm\n"})
    (src / "cockpit_ai" / "server").mkdir(exist_ok=True)
    (src / "cockpit_ai" / "server" / "gizli.py").write_text("SIR = 1\n", "utf-8")   # sunucu kodu dağıtılmaz
    db = ServerDB(tmp_path / "srv" / "gv.db")
    feed = UpdateFeed(root=src, enabled=True)
    srv = ServerThread(db, updates=feed).start()
    yield db, srv.url, src, feed
    srv.stop()
    db.close()


def test_station_updates_from_server_downloading_only_changed_files(tmp_path, update_server):
    db, url, src, feed = update_server
    key = db.add_station("OPS-01")
    inst = Install(tmp_path / "kok")
    inst.update(FolderSource(make_source(tmp_path / "s1", "9.8.0")), compile_pyc=False)
    station = tmp_path / "station.json"
    station.write_text(json.dumps({"mode": "server", "url": url, "key": key, "ca": ""}), "utf-8")
    source = ServerSource.from_station_file(station)
    r = inst.update(source, compile_pyc=False)
    assert r.status == "updated" and r.to_version == "9.8.1" and r.fetched == 2 and r.linked == r.files - 2
    assert inst.current_manifest().digest == motor.build_manifest(src).digest
    assert not (inst.current_dir() / "cockpit_ai" / "server").exists()
    assert inst.update(source, compile_pyc=False).status == "current"
    assert "9.8.1" in feed.summary() and "açık" in feed.summary()

    with pytest.raises(UpdateError, match="401"):
        ServerSource(url, "yanlis-anahtar").manifest()
    import urllib.error
    import urllib.request
    for path in ("/v2/update/file/" + "0" * 64, "/v2/update/file/..%2F..%2Fmain.py"):
        req = urllib.request.Request(url + path, headers={"X-Station-Key": key})
        with pytest.raises(urllib.error.HTTPError) as ex:
            urllib.request.urlopen(req, timeout=5)
        assert ex.value.code == 404
    secret = __import__("hashlib").sha256(b"SIR = 1\n").hexdigest()
    assert feed.file(secret) is None
    raw = urllib.request.urlopen(urllib.request.Request(
        url + "/v2/update/file/" + motor.build_manifest(src).files["main.py"].sha256,
        headers={"X-Station-Key": key}), timeout=5).read()
    assert raw == (src / "main.py").read_bytes()                        # gz olmadan ham içerik

    feed.enabled = False
    with pytest.raises(UpdateError, match="GOKVATAN_UPDATE=off"):
        source.manifest()
    assert "kapalı" in feed.summary()


def test_server_feed_follows_changed_files_and_station_file_errors(tmp_path):
    from cockpit_ai.server.updates import UpdateFeed
    src = make_source(tmp_path / "s", "9.9.0")
    feed = UpdateFeed(root=src, enabled=True)
    sha = feed.manifest()["files"][0]["sha256"]
    assert feed.file(sha) is not None and feed.file("XYZ") is None
    first = feed.manifest()["files"][0]["path"]
    (src / first).write_text("# değişti\n", "utf-8")                     # sunucu yükseltildi: eski özet artık yok
    assert feed.file(sha) is None
    assert feed.manifest()["files"][0]["sha256"] != sha
    assert "dağıtılamıyor" in UpdateFeed(root=tmp_path / "bos", enabled=True).summary()

    st = tmp_path / "st.json"
    st.write_text(json.dumps({"mode": "standalone"}), "utf-8")
    with pytest.raises(UpdateError, match="bağımsız"):
        ServerSource.from_station_file(st)
    with pytest.raises(UpdateError, match="anahtarı"):
        ServerSource("https://ornek-havalimani.local:8790", "")
    with pytest.raises(UpdateError, match="http"):
        ServerSource("ftp://x", "k")
    with pytest.raises(UpdateError, match="ulaşılamıyor"):
        ServerSource("http://127.0.0.1:9", "k" * 30, timeout=2).manifest()


# ------------------------------------------------------------------ sihirbazın kurulum komutları
def test_wizard_builds_script_commands_and_hides_secrets(tmp_path):
    sz = pytest.importorskip("gokvatan.kurulum.sihirbaz")
    p = sz.Plan(kind="istasyon", target=r"C:\Program Files\GOKVATAN", connection="sunucu",
                url="https://gv.ornek-havalimani.local:8790/", key="A" * 30 + "gizli", ca=r"C:\k\kok.crt",
                desktop=False, auto_update=True)
    win = sz.build_command(p, src=Path("C:/kaynak"), windows=True, python=r"C:\Python312\python.exe")
    assert win[:6] == ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(Path("C:/kaynak") / "deploy" / "windows" / "install-client.ps1")]
    for flag, val in (("-InstallDir", p.target), ("-Server", "https://gv.ornek-havalimani.local:8790"),
                      ("-Key", p.key), ("-Ca", p.ca), ("-Python", r"C:\Python312\python.exe")):
        assert win[win.index(flag) + 1] == val
    assert "-AutoUpdate" in win and "-NoDesktopShortcut" in win
    shown = sz.masked(win)
    assert "gizli" not in shown and "-Key ****" in shown and '"C:\\Program Files\\GOKVATAN"' in shown

    p.connection, p.desktop = "bagimsiz", True
    lin = sz.build_command(p, src=tmp_path, windows=False, python="/usr/bin/python3")
    assert lin[:2] == ["bash", str(tmp_path / "deploy" / "linux" / "install-client.sh")]
    assert "--server" not in lin and "--auto-update" not in lin and "-NoDesktopShortcut" not in lin

    srv = sz.Plan(kind="sunucu", target="/opt/gokvatan-sunucu", database="postgresql",
                  db_url="postgresql://gv:parola123@db:5432/gv", cert="/k/s.crt", cert_key="/k/s.key")
    lin = sz.build_command(srv, src=tmp_path, windows=False, python="/usr/bin/python3")
    assert lin[1].endswith("install-server.sh") and lin[lin.index("--key") + 1] == "/k/s.key" and "--start" in lin
    shown = sz.masked(lin)
    assert "parola123" not in shown and "postgresql://gv:****@db" in shown and "/k/s.key" in shown
    win = sz.build_command(srv, src=tmp_path, windows=True, python="py.exe")
    assert win[win.index("-KeyFile") + 1] == "/k/s.key" and win[win.index("-DbUrl") + 1] == srv.db_url
    srv.database, srv.cert, srv.start_service = "sqlite", "", False
    assert not {"-DbUrl", "-Cert", "-Start"} & set(sz.build_command(srv, src=tmp_path, windows=True, python="py"))

    assert sz.default_target("istasyon", windows=False) == "/opt/gokvatan"
    assert sz.default_target("sunucu", windows=True).endswith("GOKVATAN-Sunucu")


def test_wizard_detects_installed_versions(tmp_path):
    sz = pytest.importorskip("gokvatan.kurulum.sihirbaz")
    assert sz.detect(tmp_path / "yok").text() == "kurulu değil"
    legacy = tmp_path / "eski"
    shutil.copytree(make_source(tmp_path / "s0", "5.3.1"), legacy / "app")
    ex = sz.detect(legacy)
    assert (ex.version, ex.layout) == ("5.3.1", "tek_klasor") and "eski yerleşim" in ex.text()
    inst = Install(tmp_path / "yeni")
    inst.update(FolderSource(make_source(tmp_path / "s1", "9.9.1")), compile_pyc=False)
    assert sz.detect(inst.root).version == "9.9.1"
    assert sz.free_space(tmp_path / "olmayan" / "klasor") > 0
