"""Kurulum denetimi (otomatik test): kurulan sunucuya istasyon anahtarıyla bağlanır, yöneticiyle oturum açar,
sunucu durumunu ve tüm kayıt zincirlerini denetler.

Ortam değişkenleri: GV_URL, GV_KEY, GV_STAFF, GV_PIN, isteğe bağlı GV_CA (kök sertifika).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_tmp = Path(tempfile.mkdtemp(prefix="gv-denetim-"))
os.environ["GOKVATAN_HOME"] = str(_tmp)                          # bu bilgisayardaki kurulum ayarlarına dokunma
os.environ["GOKVATAN_STATION_FILE"] = str(_tmp / "yok.json")

from cockpit_ai.paths import utf8_stdio  # noqa: E402

utf8_stdio()

from cockpit_ai.accounts import AccountStore  # noqa: E402
from cockpit_ai.store import RemoteStore  # noqa: E402


def main() -> int:
    rs = RemoteStore(os.environ["GV_URL"], os.environ["GV_KEY"], ca=os.environ.get("GV_CA", ""), cache_dir=_tmp / "c")
    actor = AccountStore(store=rs).authenticate(os.environ["GV_STAFF"], os.environ["GV_PIN"])
    print(f"Oturum açıldı: {actor.staff_id} {actor.full_name} ({actor.role})")
    st = rs.call("GET", "/v2/admin/status?verify=true", timeout=120)
    bad = [x["label"] for x in st["logs"] if not x.get("ok")]
    print(f"Sunucu {st['server']['version']}, veritabanı {st['db']['backend']} "
          f"({'erişilebilir' if st['db']['ok'] else 'ERİŞİLEMİYOR'}), istasyon {len(st['stations'])}, "
          f"zincirler {'BOZUK: ' + ', '.join(bad) if bad else 'bütün'}")
    for w in st["warnings"]:
        print(f"Uyarı: {w}")
    return 0 if st["db"]["ok"] and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
