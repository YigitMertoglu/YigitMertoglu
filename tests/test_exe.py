"""Windows kurulum programı (GOKVATAN-Kurulum-<sürüm>.exe): içerik hazırlama aracı ve Inno Setup betiği.

Exe'nin kendisi her gönderimde gerçek Windows'ta derlenip kurulur, güncellenir ve kaldırılır
(.github/scripts/windows-exe.ps1); buradaki testler içeriği hazırlayan aracı ve betiklerin tutarlılığını denetler.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WIN = ROOT / "deploy" / "windows"


def _arac():
    spec = importlib.util.spec_from_file_location("exe_hazirla", WIN / "exe_hazirla.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iss() -> str:
    raw = (WIN / "gokvatan.iss").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "gokvatan.iss UTF-8 (BOM) olmalı: Türkçe metinler"
    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def _sahte_python(kok: Path) -> Path:
    """Windows Python kurulumunun yerleşimi (dosya içerikleri önemsiz)."""
    dosyalar = [
        "python.exe", "pythonw.exe", "python312.dll", "python312.pdb", "LICENSE.txt", "NEWS.txt",
        "DLLs/_tkinter.pyd", "DLLs/_testcapi.pyd", "DLLs/tcl86t.dll",
        "Lib/os.py", "Lib/tkinter/__init__.py", "Lib/venv/__init__.py", "Lib/venv/scripts/nt/venvlauncher.exe",
        "Lib/ensurepip/__init__.py", "Lib/ensurepip/_bundled/pip-24.0-py3-none-any.whl",
        "Lib/test/test_os.py", "Lib/idlelib/idle.py", "Lib/turtledemo/clock.py", "Lib/lib2to3/tests/data/x.py",
        "Lib/site-packages/pip/__init__.py", "Lib/__pycache__/os.cpython-312.pyc",
        "Lib/json/__pycache__/decoder.cpython-312.pyc", "Lib/json/decoder.py",
        "Scripts/pip.exe", "include/Python.h", "libs/python312.lib", "Doc/python.chm", "Tools/x.py",
        "tcl/tcl8.6/init.tcl", "tcl/tk8.6/demos/x.tcl", "tcl/tk8.6/tk.tcl",
    ]
    for rel in dosyalar:
        p = kok / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(rel.encode())
    return kok


def test_payload_program_files_python_runtime_and_mark(tmp_path):
    arac = _arac()
    import gokvatan
    # Program dosyaları: istemci denetimiyle aynı liste + kurulum betiği; sunucu kodu ve önbellek yok
    surum = arac.kaynak_kopyala(ROOT, tmp_path / "kaynak")
    assert surum == gokvatan.__version__
    kopyalanan = {p.relative_to(tmp_path / "kaynak").as_posix() for p in (tmp_path / "kaynak").rglob("*") if p.is_file()}
    for gerekli in ("main.py", "requirements.txt", "gokvatan/__init__.py", "gokvatan/kurulum/motor.py",
                    "deploy/windows/install-client.ps1", "gokvatan/assets/gokvatan_koyu.png"):
        assert gerekli in kopyalanan, gerekli
    assert not any(r.startswith("cockpit_ai/server/") or "__pycache__" in r for r in kopyalanan)
    _, liste = arac.program_dosyalari(ROOT)
    assert kopyalanan == set(liste) | {"deploy/windows/install-client.ps1"}

    # Python çalışma ortamı: testler, IDLE, belgeler, geliştirme dosyaları ve site-packages içeriği çıkarılır
    kaynak = _sahte_python(tmp_path / "py")
    isaret = arac.python_kopyala(kaynak, tmp_path / "python", derle=False)
    hedef = tmp_path / "python"
    for var in ("python.exe", "pythonw.exe", "python312.dll", "DLLs/_tkinter.pyd", "Lib/tkinter/__init__.py",
                "Lib/venv/scripts/nt/venvlauncher.exe", "Lib/ensurepip/_bundled/pip-24.0-py3-none-any.whl",
                "Lib/json/decoder.py", "tcl/tk8.6/tk.tcl", "LICENSE.txt"):
        assert (hedef / var).is_file(), var
    for yok in ("python312.pdb", "NEWS.txt", "DLLs/_testcapi.pyd", "Lib/test", "Lib/idlelib", "Lib/turtledemo",
                "Lib/lib2to3/tests", "Lib/site-packages/pip", "Lib/__pycache__", "Lib/json/__pycache__", "Scripts",
                "include", "libs", "Doc", "Tools", "tcl/tk8.6/demos"):
        assert not (hedef / yok).exists(), yok
    assert (hedef / "Lib" / "site-packages").is_dir()
    assert (hedef / "GOKVATAN-PYTHON.txt").read_text("ascii") == isaret
    # İşaret aynı ortam için sabittir, bir dosya değişince değişir (kurulum programı Python'a gerekirse dokunur)
    assert arac.python_isareti(hedef) == isaret
    (hedef / "Lib" / "json" / "__pycache__").mkdir()
    (hedef / "Lib" / "json" / "__pycache__" / "decoder.cpython-312.pyc").write_bytes(b"x")
    assert arac.python_isareti(hedef) == isaret                # derlenmiş dosyalar işareti değiştirmez
    (hedef / "Lib" / "os.py").write_bytes(b"degisti " * 10)
    assert arac.python_isareti(hedef) != isaret

    # Tkinter'siz Python reddedilir
    (kaynak / "DLLs" / "_tkinter.pyd").unlink()
    with pytest.raises(arac.HazirlamaHatasi, match="_tkinter"):
        arac.python_kopyala(kaynak, tmp_path / "python2", derle=False)


def test_payload_wheels_images_and_command_line(tmp_path, monkeypatch):
    arac = _arac()
    cagrilar = []

    def sahte_run(cmd, **kw):
        cagrilar.append(cmd)
        hedef = Path(cmd[cmd.index("--dest") + 1])
        if "basarisiz" in str(hedef):
            return subprocess.CompletedProcess(cmd, 1, "", "No matching distribution")
        for ad in ("pip-24.0-py3-none-any.whl", "pillow-11.0.0-cp312-cp312-win_amd64.whl"):
            (hedef / ad).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(arac.subprocess, "run", sahte_run)
    paketler = arac.paketleri_indir(ROOT / "requirements.txt", tmp_path / "wheels", "win_amd64", "3.12")
    assert paketler == ["pillow-11.0.0-cp312-cp312-win_amd64.whl", "pip-24.0-py3-none-any.whl"]
    cmd = cagrilar[-1]
    assert "--only-binary=:all:" in cmd and cmd[cmd.index("--platform") + 1] == "win_amd64"
    assert cmd[cmd.index("--abi") + 1] == "cp312" and "pip" in cmd
    with pytest.raises(arac.HazirlamaHatasi, match="indirilemedi"):
        arac.paketleri_indir(ROOT / "requirements.txt", tmp_path / "basarisiz", "", "")

    # Görseller: kurulum penceresinin yan görseli (164:314), köşe simgesi (kare) ve exe simgesi
    from PIL import Image
    uretilen = arac.gorselleri_uret(ROOT / "gokvatan" / "assets", tmp_path / "gorsel", "9.9.9")
    for w, h in arac.BUYUK_BOYUTLAR:
        im = Image.open(tmp_path / "gorsel" / f"sihirbaz-{w}.bmp")
        assert im.size == (w, h) and im.mode == "RGB"
        assert abs(w / h - 164 / 314) < 0.01
    for n in arac.KUCUK_BOYUTLAR:
        assert Image.open(tmp_path / "gorsel" / f"kucuk-{n}.png").size == (n, n)
    ico = Image.open(tmp_path / "gorsel" / "gokvatan.ico")
    assert (256, 256) in ico.info["sizes"] and (16, 16) in ico.info["sizes"]
    assert len(uretilen) == len(arac.BUYUK_BOYUTLAR) + len(arac.KUCUK_BOYUTLAR) + 1

    # Komut satırı: yalnızca istenen adımlar
    assert arac.main(["--cikti", str(tmp_path / "cikti"), "--adimlar", "kaynak,gorsel"]) == 0
    import gokvatan
    assert (tmp_path / "cikti" / "surum.txt").read_text("ascii") == gokvatan.__version__
    assert (tmp_path / "cikti" / "kaynak" / "main.py").is_file()
    assert not (tmp_path / "cikti" / "python").exists()
    with pytest.raises(SystemExit):
        arac.main(["--cikti", str(tmp_path / "x"), "--adimlar", "kaynak,bilinmeyen"])
    assert arac.main(["--cikti", str(tmp_path / "y"), "--adimlar", "python",
                      "--python-kok", str(tmp_path / "olmayan")]) == 1


def test_inno_script_matches_payload_and_install_script():
    iss = _iss()
    arac = _arac()
    # Satır başındaki '#' önişlemci yönergesidir: Pascal karakter sabitleri (#13#10) satır başında olamaz
    for no, satir in enumerate(iss.splitlines(), 1):
        s = satir.strip()
        if s.startswith("#"):
            assert re.match(r"#(ifndef|ifdef|define|error|endif|include)\b", s), f"{no}: {satir}"
    # Görseller exe_hazirla'nın ürettikleriyle aynı adlarda
    for w, _ in arac.BUYUK_BOYUTLAR:
        assert f"sihirbaz-{w}.bmp" in iss
    for n in arac.KUCUK_BOYUTLAR:
        assert f"kucuk-{n}.png" in iss
    assert re.search(r"^AppId=\{\{[0-9A-F-]{36}\}$", iss, re.M)
    assert re.search(r"^AppPublisher=Quinta Software Inc\.$", iss, re.M)
    for satir in ("ArchitecturesAllowed=x64compatible", "PrivilegesRequired=admin", "Uninstallable=no",
                  "CreateUninstallRegKey=no", 'MessagesFile: "compiler:Languages\\Turkish.isl"',
                  "OutputBaseFilename=GOKVATAN-Kurulum-{#AppVersion}"):
        assert satir in iss, satir
    assert "ultra64" not in iss                     # 32 bit derleyicinin belleğini aşar
    # Kurulum programının çağırdığı kurulum betiği bu parametreleri tanır
    ps = (WIN / "install-client.ps1").read_text("utf-8-sig")
    for param in re.findall(r"' -(\w+) '", iss) + ["AutoUpdate", "NoDesktopShortcut"]:
        assert re.search(rf"\[(string|switch)\]\${param}\b", ps), param
    assert "$env:PIP_NO_INDEX = '1'" in ps and "$env:PIP_FIND_LINKS" in ps
    assert "Publisher = 'Quinta Software Inc.'" in ps      # Uygulamalar listesindeki yayıncı
    # Sessiz kurulum parametreleri belgelenmiş ve kodda okunuyor; anahtar komut satırında değil dosyada
    for p in ("SUNUCU", "ANAHTARDOSYASI", "KOKSERTIFIKA", "OTOMATIKGUNCELLEME", "MASAUSTU", "ESKISURUM"):
        assert f"/{p}=" in iss and f"{{param:{p}|" in iss, p
    assert "{param:ANAHTAR|" not in iss
    # Derleyici sürümü sabit, paket özeti denetleniyor
    build = (WIN / "build-exe.ps1").read_text("utf-8-sig")
    assert re.search(r"\$InnoVersion = '6\.\d+\.\d+'", build)
    assert re.search(r"\$InnoSha256 = '[0-9A-F]{64}'", build)
    assert hashlib.sha256(b"").hexdigest() not in build.lower()
