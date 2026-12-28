"""GÖKVATAN Windows kurulum programının (GOKVATAN-Kurulum-<sürüm>.exe) içeriğini hazırlar.

build-exe.ps1 çağırır; Inno Setup derleyicisi (gokvatan.iss) bu klasörü pakete koyar:

  <çıktı>/python/    Python çalışma ortamı (Tkinter dahil; testler, belgeler, geliştirme dosyaları çıkarılır)
  <çıktı>/kaynak/    Program dosyaları (istemci denetimiyle aynı dosya listesi) + kurulum betiği
  <çıktı>/wheels/    Bağımlılık paketleri (.whl): kurulum internetsiz yapılır
  <çıktı>/gorsel/    Kurulum penceresi görselleri ve simge
  <çıktı>/surum.txt  Program sürümü

Kullanım (Windows'ta, pakete konacak Python ile):
  python deploy\\windows\\exe_hazirla.py --cikti build\\exe
  python deploy\\windows\\exe_hazirla.py --cikti build\\exe --adimlar kaynak,gorsel   (yalnızca bazı adımlar)
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ADIMLAR = ("kaynak", "python", "paket", "gorsel")

# Python çalışma ortamından çıkarılanlar (kurulu programın ihtiyacı olmayanlar)
PY_UST_HARIC = {"doc", "include", "libs", "scripts", "tools", "share", "news.txt"}
PY_LIB_HARIC = {"idlelib", "turtledemo", "site-packages", "__pycache__"}
PY_TEST_ADLARI = {"test", "tests"}
PY_DLL_HARIC_ONEK = ("_test", "_ctypes_test", "xxlimited")

PANEL = (38, 41, 45)          # gokvatan/ui/theme.py PANEL
METIN = (232, 234, 237)
SOLUK = (150, 156, 163)
VURGU = (58, 110, 163)        # PRIMARY_HI
BUYUK_BOYUTLAR = ((202, 386), (269, 515), (336, 643), (430, 824))
KUCUK_BOYUTLAR = (58, 87, 116)


class HazirlamaHatasi(Exception):
    pass


# ----------------------------------------------------------------------------- program dosyaları
def program_dosyalari(kaynak: Path):
    """İstasyona kurulacak dosyalar: kurulum motorunun dosya listesi (sunucu kodu ve önbellek hariç)."""
    sys.path.insert(0, str(kaynak))
    try:
        from gokvatan.kurulum.motor import build_manifest
    finally:
        sys.path.pop(0)
    manifest = build_manifest(kaynak)
    return manifest.version, sorted(manifest.files)


def kaynak_kopyala(kaynak: Path, hedef: Path) -> str:
    surum, dosyalar = program_dosyalari(kaynak)
    if hedef.exists():
        shutil.rmtree(hedef)
    for rel in dosyalar + ["deploy/windows/install-client.ps1"]:
        src = kaynak / rel
        dst = hedef / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    return surum


# ----------------------------------------------------------------------------- Python çalışma ortamı
def _python_haric(kok: Path):
    def ignore(dizin: str, adlar):
        d = Path(dizin)
        rel = d.relative_to(kok).parts
        dislanan = set()
        for ad in adlar:
            kucuk = ad.lower()
            if not rel and kucuk in PY_UST_HARIC:
                dislanan.add(ad)
            elif rel and rel[0].lower() == "lib":
                if kucuk in PY_TEST_ADLARI and (d / ad).is_dir():
                    dislanan.add(ad)
                elif len(rel) == 1 and kucuk in PY_LIB_HARIC:
                    dislanan.add(ad)
                elif kucuk == "__pycache__":
                    dislanan.add(ad)
            elif rel and rel[0].lower() == "dlls" and kucuk.startswith(PY_DLL_HARIC_ONEK):
                dislanan.add(ad)
            elif rel and rel[0].lower() == "tcl" and kucuk == "demos":
                dislanan.add(ad)
            if kucuk.endswith(".pdb"):
                dislanan.add(ad)
        return dislanan
    return ignore


def python_denetle(kok: Path) -> None:
    gerekli = ["python.exe", "pythonw.exe", "DLLs/_tkinter.pyd", "Lib/tkinter/__init__.py", "Lib/venv/__init__.py",
               "Lib/ensurepip/__init__.py"]
    eksik = [g for g in gerekli if not (kok / g).exists()]
    if not (kok / "tcl").is_dir():
        eksik.append("tcl/")
    if not list((kok / "Lib" / "ensurepip" / "_bundled").glob("pip-*.whl")):
        eksik.append("Lib/ensurepip/_bundled/pip-*.whl")
    if eksik:
        raise HazirlamaHatasi("Python çalışma ortamı eksik (Tkinter ile kurulu Windows Python'u gerekir): "
                              + ", ".join(eksik))


def python_isareti(kok: Path) -> str:
    """Çalışma ortamının kimliği: dosya adları ve boyutlarından (derlenmiş .pyc hariç). Kurulum programı aynı
    işaretli ortam zaten kuruluysa Python dosyalarına dokunmaz."""
    h = hashlib.sha256()
    for f in sorted(p for p in kok.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                    and p.name != "GOKVATAN-PYTHON.txt"):
        h.update(f"{f.relative_to(kok).as_posix()}\0{f.stat().st_size}\n".encode())
    return h.hexdigest()[:16]


def python_kopyala(kok: Path, hedef: Path, derle: bool = True) -> str:
    python_denetle(kok)
    if hedef.exists():
        shutil.rmtree(hedef)
    shutil.copytree(kok, hedef, ignore=_python_haric(kok))
    (hedef / "Lib" / "site-packages").mkdir(exist_ok=True)
    python_denetle(hedef)
    if derle:
        # Kullanıcılar kurulum klasörüne yazamaz: standart kütüphane önceden derlenir. unchecked-hash: .pyc dosya
        # zamanına bakılmadan kullanılır (kurulum programı dosya zamanlarını değiştirse de geçerli kalır).
        r = subprocess.run([str(hedef / "python.exe"), "-E", "-s", "-m", "compileall", "-q", "-j", "0",
                            "--invalidation-mode", "unchecked-hash", str(hedef / "Lib")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise HazirlamaHatasi("Standart kütüphane derlenemedi: " + (r.stdout + r.stderr)[-800:])
    isaret = python_isareti(hedef)
    (hedef / "GOKVATAN-PYTHON.txt").write_text(isaret, encoding="ascii")
    return isaret


# ----------------------------------------------------------------------------- bağımlılık paketleri
def paketleri_indir(gereksinim: Path, hedef: Path, platform: str = "", python_surumu: str = "") -> list:
    if hedef.exists():
        shutil.rmtree(hedef)
    hedef.mkdir(parents=True)
    cmd = [sys.executable, "-m", "pip", "download", "--disable-pip-version-check", "--no-cache-dir",
           "--only-binary=:all:", "--dest", str(hedef), "-r", str(gereksinim), "pip"]
    if platform:
        cmd += ["--platform", platform]
    if python_surumu:
        abi = "cp" + python_surumu.replace(".", "")
        cmd += ["--python-version", python_surumu, "--implementation", "cp", "--abi", abi]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise HazirlamaHatasi("Bağımlılık paketleri indirilemedi: " + (r.stdout + r.stderr)[-800:])
    paketler = sorted(p.name for p in hedef.glob("*.whl"))
    if not any(p.lower().startswith("pip-") for p in paketler):
        raise HazirlamaHatasi("pip paketi indirilemedi.")
    return paketler


# ----------------------------------------------------------------------------- görseller
def _yazitipi(boyut: int, kalin: bool = False):
    from PIL import ImageFont
    adaylar = (["seguisb.ttf", "segoeuib.ttf"] if kalin else []) + ["segoeui.ttf"]
    windir = Path(r"C:\Windows\Fonts")
    yollar = [windir / a for a in adaylar]
    yollar += [Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if kalin else "DejaVuSans.ttf")]
    for yol in yollar:
        if yol.exists():
            return ImageFont.truetype(str(yol), boyut)
    raise HazirlamaHatasi("Türkçe karakterli yazı tipi bulunamadı (Segoe UI / DejaVu Sans).")


def _isaret(logo_yolu: Path):
    """Logonun sol taraftaki 'Q' işareti (kare simge ve küçük görsel için)."""
    from PIL import Image
    im = Image.open(logo_yolu).convert("RGBA")
    alfa = im.split()[3]
    w, h = im.size
    sutun = [sum(1 for y in range(h) if alfa.getpixel((x, y)) > 20) for x in range(w)]
    sag = next((x for x in range(1, w) if sutun[x] == 0 and sutun[x - 1] > 0), w)
    parca = im.crop((0, 0, sag, h))
    return parca.crop(parca.split()[3].getbbox())


def _kareye(im, kenar: int, dolgu: float = 0.0, zemin=None):
    from PIL import Image
    tuval = Image.new("RGBA", (kenar, kenar), zemin or (0, 0, 0, 0))
    ic = int(kenar * (1 - 2 * dolgu))
    oran = min(ic / im.width, ic / im.height)
    kucuk = im.resize((max(1, round(im.width * oran)), max(1, round(im.height * oran))), Image.LANCZOS)
    tuval.alpha_composite(kucuk, ((kenar - kucuk.width) // 2, (kenar - kucuk.height) // 2))
    return tuval


def _buyuk_gorsel(logo, surum: str, w: int, h: int):
    from PIL import Image, ImageDraw
    k = w / 202
    im = Image.new("RGB", (w, h), PANEL)
    d = ImageDraw.Draw(im)
    kenar = round(20 * k)
    lw = w - 2 * kenar
    oran = lw / logo.width
    lg = logo.resize((lw, round(logo.height * oran)), Image.LANCZOS)
    y = round(34 * k)
    im.paste(lg, (kenar, y), lg)
    y += lg.height + round(22 * k)
    d.rectangle((kenar, y, kenar + round(28 * k), y + max(2, round(3 * k))), fill=VURGU)
    y += round(14 * k)
    d.text((kenar, y), "GÖKVATAN", font=_yazitipi(round(19 * k), kalin=True), fill=METIN)
    y += round(30 * k)
    for satir in ("Uçuş Operasyon ve", "Emniyet Sistemi"):
        d.text((kenar, y), satir, font=_yazitipi(round(11 * k)), fill=SOLUK)
        y += round(17 * k)
    d.text((kenar, h - round(34 * k)), "İstasyon kurulumu · sürüm " + surum, font=_yazitipi(round(9.5 * k)),
           fill=SOLUK)
    return im


def gorselleri_uret(varliklar: Path, hedef: Path, surum: str) -> list:
    from PIL import Image
    if hedef.exists():
        shutil.rmtree(hedef)
    hedef.mkdir(parents=True)
    logo = Image.open(varliklar / "logo_dark.png").convert("RGBA")
    logo = logo.crop(logo.split()[3].getbbox())
    isaret = _isaret(varliklar / "logo_dark.png")
    uretilen = []
    for w, h in BUYUK_BOYUTLAR:
        p = hedef / f"sihirbaz-{w}.bmp"
        _buyuk_gorsel(logo, surum, w, h).save(p)
        uretilen.append(p.name)
    for n in KUCUK_BOYUTLAR:
        p = hedef / f"kucuk-{n}.png"
        _kareye(isaret, n, dolgu=0.06).save(p)
        uretilen.append(p.name)
    simge = _kareye(isaret, 256, dolgu=0.14, zemin=PANEL + (255,))
    simge.save(hedef / "gokvatan.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    uretilen.append("gokvatan.ico")
    return uretilen


# ----------------------------------------------------------------------------- komut satırı
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="GÖKVATAN kurulum programının içeriğini hazırlar.")
    p.add_argument("--cikti", required=True, help="hazırlanacak klasör (ör. build\\exe)")
    p.add_argument("--kaynak", default=str(REPO), help="GÖKVATAN kaynak klasörü (varsayılan: bu depo)")
    p.add_argument("--python-kok", default=sys.base_prefix,
                   help="pakete konacak Python (varsayılan: bu betiği çalıştıran Python)")
    p.add_argument("--adimlar", default=",".join(ADIMLAR), help="virgülle: " + ", ".join(ADIMLAR))
    p.add_argument("--paket-platformu", default="", help="ör. win_amd64 (başka platformda hazırlarken)")
    p.add_argument("--paket-python", default="", help="ör. 3.12 (başka Python sürümü için hazırlarken)")
    args = p.parse_args(argv)
    adimlar = [a.strip() for a in args.adimlar.split(",") if a.strip()]
    bilinmeyen = [a for a in adimlar if a not in ADIMLAR]
    if bilinmeyen:
        p.error("bilinmeyen adım: " + ", ".join(bilinmeyen))
    cikti, kaynak = Path(args.cikti).resolve(), Path(args.kaynak).resolve()
    cikti.mkdir(parents=True, exist_ok=True)
    try:
        surum, _ = program_dosyalari(kaynak)
        (cikti / "surum.txt").write_text(surum, encoding="ascii")
        print(f"GÖKVATAN {surum}")
        if "kaynak" in adimlar:
            kaynak_kopyala(kaynak, cikti / "kaynak")
            n = sum(1 for f in (cikti / "kaynak").rglob("*") if f.is_file())
            print(f"  program dosyaları: {n}")
        if "python" in adimlar:
            isaret = python_kopyala(Path(args.python_kok), cikti / "python", derle=sys.platform == "win32")
            n = sum(1 for f in (cikti / "python").rglob("*") if f.is_file())
            print(f"  Python çalışma ortamı: {n} dosya, işaret {isaret} ({args.python_kok})")
        if "paket" in adimlar:
            paketler = paketleri_indir(kaynak / "requirements.txt", cikti / "wheels", args.paket_platformu,
                                       args.paket_python)
            print("  paketler: " + ", ".join(paketler))
        if "gorsel" in adimlar:
            gorselleri_uret(kaynak / "gokvatan" / "assets", cikti / "gorsel", surum)
            print("  görseller hazır")
    except HazirlamaHatasi as ex:
        print(f"HATA: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
