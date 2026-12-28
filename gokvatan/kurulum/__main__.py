"""Kurulum ve güncelleme komutları.

  python -m gokvatan.kurulum kur      --hedef KÖK [--kaynak KLASÖR] [--pip PYTHON]
  python -m gokvatan.kurulum guncelle [--hedef KÖK] (--sunucu | --kaynak KLASÖR) [--eski-surume-izin]
  python -m gokvatan.kurulum geri-al  [--hedef KÖK]
  python -m gokvatan.kurulum durum    [--hedef KÖK] [--json]
  python -m gokvatan.kurulum temizle  [--hedef KÖK]
  python -m gokvatan.kurulum manifest [--kaynak KLASÖR]

Kurulu bir istasyonda: <kök>/venv/.../python -E -s <kök>/baslat.pyw --kurulum guncelle --sunucu
(--hedef verilmezse çalışan sürümün kurulum kökü kullanılır). Çıkış kodu: 0 başarılı veya güncel, 1 hata.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .motor import Install, UpdateError, build_manifest, human, install_root_of, pip_installer

SOURCE_ROOT = Path(__file__).resolve().parents[2]          # bu dosyanın bulunduğu program klasörü


def _out(text: str) -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:                                   # pragma: no cover - eski Windows konsolu
        print(text.encode("ascii", "replace").decode(), flush=True)


def _root(arg) -> Path:
    if arg:
        return Path(arg)
    root = install_root_of(SOURCE_ROOT)
    if root is None:
        raise UpdateError("--hedef verilmeli (kurulu bir sürümden çalışmıyor).")
    return root


def _pip(args, root: Path):
    if getattr(args, "pip_yok", False):
        return None
    if getattr(args, "pip", None):
        return pip_installer(args.pip)
    # Kurulumun kendi sanal ortamıyla çalışılıyorsa (sys.prefix = <kök>/venv) bağımlılıklar oraya kurulur.
    # sys.executable'ın çözümlenmiş yolu karşılaştırılmaz: Linux'ta sanal ortamın python'u sistemdekine bağlantıdır.
    venv = (root / "venv").resolve()
    if Path(sys.prefix).resolve() == venv:
        return pip_installer(sys.executable)
    return None


def _source(args):
    from .kaynak import FolderSource, ServerSource
    if getattr(args, "sunucu", False):
        if args.adres:
            return ServerSource(args.adres, args.anahtar or "", args.ca or "")
        return ServerSource.from_station_file(Path(args.istasyon_ayari) if args.istasyon_ayari else None)
    return FolderSource(Path(args.kaynak) if args.kaynak else SOURCE_ROOT)


def _report(res) -> None:
    _out("SONUÇ: " + res.summary())
    if res.requirements_changed:
        _out("Bağımlılık listesi (requirements.txt) değişti.")
    for err in res.prune_errors:
        _out(f"UYARI: eski sürüm şimdi silinemedi, bir sonraki güncellemede yeniden denenecek ({err}).")


def cmd_install(args) -> int:
    root = Path(args.hedef)
    inst = Install(root)
    res = inst.update(_source(args), allow_older=True, pip=_pip(args, root), compile_pyc=not args.derleme_yok,
                      progress=lambda s: _out("  " + s))
    _report(res)
    return 0


def cmd_update(args) -> int:
    root = _root(args.hedef)
    inst = Install(root)
    if inst.current_name() == "":
        raise UpdateError(f"{root} içinde sürümlü kurulum yok; önce kurulum yapılmalı.")
    res = inst.update(_source(args), allow_older=args.eski_surume_izin, pip=_pip(args, root),
                      progress=lambda s: _out("  " + s))
    _report(res)
    return 0


def cmd_rollback(args) -> int:
    res = Install(_root(args.hedef)).rollback()
    _out(f"SONUÇ: {res.from_version} -> {res.to_version} geri alındı; program yeniden açıldığında "
         f"{res.to_version} başlar.")
    return 0


def cmd_status(args) -> int:
    inst = Install(_root(args.hedef))
    cur = inst.current()
    logical, physical = inst.usage()
    data = {"kok": str(inst.root), "etkin": cur.get("surum", ""), "klasor": cur.get("klasor", ""),
            "onceki": cur.get("onceki", ""), "surumler": inst.versions(), "ozet": cur.get("ozet", ""),
            "disk_mantiksal": logical, "disk_fiziksel": physical, "son_islemler": inst.history(5)}
    if args.json:
        _out(json.dumps(data, ensure_ascii=False, indent=1))
        return 0
    _out(f"Kurulum kökü : {data['kok']}")
    _out(f"Etkin sürüm  : {data['etkin'] or '-'} ({data['klasor'] or '-'})")
    _out(f"Önceki sürüm : {data['onceki'] or '-'}")
    _out(f"Sürümler     : {', '.join(data['surumler']) or '-'}")
    _out(f"Disk         : {human(physical)} (sabit bağlantılar bir kez sayıldı; tek tek toplam {human(logical)})")
    for h in data["son_islemler"]:
        _out(f"  {h.get('zaman', '')}  {h.get('islem', '')}  {h.get('eski', '')} -> {h.get('yeni', '')}  "
             f"{h.get('hata', '')}".rstrip())
    return 0


def cmd_prune(args) -> int:
    removed, errors = Install(_root(args.hedef)).prune()
    _out("SONUÇ: silinen " + (", ".join(removed) or "yok"))
    for e in errors:
        _out(f"UYARI: silinemedi ({e})")
    return 0


def cmd_manifest(args) -> int:
    _out(json.dumps(build_manifest(Path(args.kaynak) if args.kaynak else SOURCE_ROOT).to_json(),
                    ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):                     # kurulum betikleri ve sihirbaz UTF-8 okur
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):                     # pragma: no cover - yönlendirilmiş akış
            pass
    ap = argparse.ArgumentParser(prog="python -m gokvatan.kurulum", description="GÖKVATAN kurulum ve güncelleme")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def src_opts(p, server: bool):
        p.add_argument("--kaynak", help="yeni sürümün bulunduğu klasör (varsayılan: bu program klasörü)")
        if server:
            p.add_argument("--sunucu", action="store_true", help="merkezi sunucudan al (istasyon ayarındaki adres)")
            p.add_argument("--istasyon-ayari", help="station.json yolu (varsayılan: bilgisayar geneli ayar)")
            p.add_argument("--adres", help=argparse.SUPPRESS)
            p.add_argument("--anahtar", help=argparse.SUPPRESS)
            p.add_argument("--ca", help=argparse.SUPPRESS)
        p.add_argument("--pip", help="bağımlılıkları bu Python ile kur (varsayılan: kurulumun sanal ortamı)")
        p.add_argument("--pip-yok", action="store_true", help="bağımlılık kurma")

    p = sub.add_parser("kur", help="klasördeki sürümü kurulum köküne kur")
    p.add_argument("--hedef", required=True)
    p.add_argument("--derleme-yok", action="store_true", help="Python dosyalarını önceden derleme")
    src_opts(p, server=False)
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("guncelle", help="yalnızca değişen dosyaları alarak güncelle")
    p.add_argument("--hedef")
    p.add_argument("--eski-surume-izin", action="store_true", help="kaynaktaki sürüm daha eskiyse de kur")
    src_opts(p, server=True)
    p.set_defaults(func=cmd_update)

    for name, func, text in (("geri-al", cmd_rollback, "bir önceki sürüme dön"),
                             ("temizle", cmd_prune, "etkin ve önceki dışındaki sürümleri sil")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--hedef")
        p.set_defaults(func=func)

    p = sub.add_parser("durum", help="kurulu sürümler, disk kullanımı, son işlemler")
    p.add_argument("--hedef")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("manifest", help="bir klasörün dosya listesini yazdır")
    p.add_argument("--kaynak")
    p.set_defaults(func=cmd_manifest)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except UpdateError as ex:
        _out(f"HATA: {ex}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
