#!/usr/bin/env bash
# GÖKVATAN istasyon (istemci) kurulumu — Linux
#
#   sudo ./deploy/linux/install-client.sh                                   # yerel mod
#   sudo ./deploy/linux/install-client.sh --server https://gv-sunucu:8790 \
#        --key <istasyon-anahtarı> --ca /yol/kok.crt                         # merkezi sunucuya bağlı istasyon
#   sudo ./deploy/linux/install-client.sh --uninstall
#
# Yapılanlar:
#   * Program /opt/gokvatan/app altına kopyalanır; sahibi root, kullanıcılar yalnızca okuyup çalıştırabilir.
#   * /opt/gokvatan/venv içinde Python sanal ortamı ve bağımlılıklar (pillow, reportlab).
#   * /usr/local/bin/gokvatan başlatıcısı: Python'u -E -s ile çalıştırır (PYTHONPATH vb. ortam değişkenleri ve
#     kullanıcı site-packages yok sayılır; dışarıdan kod yüklenemez).
#   * Masaüstü menüsü kaydı.
#   * --server verilirse istasyon ayarı bilgisayar geneline yazılır (/etc/gokvatan/station.json); personel
#     uygulamadan değiştiremez.
# Personel verileri (rapor, önbellek) her kullanıcının ~/GOKVATAN klasöründe tutulur.
set -euo pipefail

PREFIX=/opt/gokvatan
PYTHON=""
SERVER=""
KEY=""
CA=""
UNINSTALL=0

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { echo "HATA: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    --server) SERVER="${2%/}"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --ca) CA="$2"; shift 2 ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) usage 0 ;;
    *) echo "Bilinmeyen seçenek: $1" >&2; usage 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "Kurulum yönetici (root) olarak çalıştırılmalı: sudo $0 ..."
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ETC=/etc/gokvatan

if [ "$UNINSTALL" -eq 1 ]; then
  rm -rf "$PREFIX/app" "$PREFIX/venv" /usr/local/bin/gokvatan /usr/share/applications/gokvatan.desktop
  rmdir "$PREFIX" 2>/dev/null || true
  echo "GÖKVATAN kaldırıldı. İstasyon ayarı ($ETC/station.json) ve kullanıcı verileri (~/GOKVATAN) korunur."
  exit 0
fi

[ -f "$SRC/main.py" ] && [ -d "$SRC/gokvatan" ] || die "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($SRC)."

# --- Python 3.11+ ve Tkinter
if [ -z "$PYTHON" ]; then
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      PYTHON="$(command -v "$c")"; break
    fi
  done
fi
[ -n "$PYTHON" ] || die "Python 3.11 veya üzeri bulunamadı (ör. Ubuntu/Debian: apt install python3 python3-venv python3-tk)."
"$PYTHON" -c 'import tkinter' 2>/dev/null || die "Tkinter yok: Ubuntu/Debian 'apt install python3-tk', RHEL 'dnf install python3-tkinter'."
"$PYTHON" -c 'import venv, ensurepip' 2>/dev/null || die "venv yok: Ubuntu/Debian 'apt install python3-venv'."

if [ -n "$SERVER" ]; then
  case "$SERVER" in http://*|https://*) ;; *) die "--server http:// veya https:// ile başlamalı." ;; esac
  [ "${#KEY}" -ge 20 ] || die "--server ile birlikte --key (istasyon anahtarı) verilmeli."
  [ -z "$CA" ] || [ -f "$CA" ] || die "Kök sertifika bulunamadı: $CA"
  case "$SERVER" in http://*) echo "UYARI: Sunucu adresi şifrelenmemiş (http). Yalnızca kapalı test ağında kullanın." ;; esac
fi

echo "Kaynak   : $SRC"
echo "Kurulum  : $PREFIX"
echo "Python   : $PYTHON ($("$PYTHON" -c 'import platform; print(platform.python_version())'))"

# --- Program dosyaları: önce yeni klasöre, sonra yer değiştirme (yarım kurulum kalmaz)
umask 022
mkdir -p "$PREFIX"
NEW="$PREFIX/app.yeni"
rm -rf "$NEW"
mkdir -p "$NEW"
for f in main.py admin_app.py cockpit_bridge.py requirements.txt; do
  cp "$SRC/$f" "$NEW/"
done
for d in gokvatan cockpit_ai avionics; do
  cp -r "$SRC/$d" "$NEW/"
done
find "$NEW" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -rf "$NEW/cockpit_ai/server"            # istasyonda sunucu kodu gerekmez (program özetine de girmez)

# --- Sanal ortam ve bağımlılıklar
if [ ! -x "$PREFIX/venv/bin/python" ]; then
  "$PYTHON" -m venv "$PREFIX/venv"
fi
"$PREFIX/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$PREFIX/venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$NEW/requirements.txt"

rm -rf "$PREFIX/app.eski"
[ -d "$PREFIX/app" ] && mv "$PREFIX/app" "$PREFIX/app.eski"
mv "$NEW" "$PREFIX/app"
rm -rf "$PREFIX/app.eski"

# Önceden derlenmiş bayt kodu (kullanıcılar kurulum klasörüne yazamadığı için önceden üretilir)
"$PREFIX/venv/bin/python" -m compileall -q "$PREFIX/app" >/dev/null || true

chown -R root:root "$PREFIX"
chmod -R u+rwX,go+rX,go-w "$PREFIX"

# --- Başlatıcı ve menü kaydı
cat > /usr/local/bin/gokvatan <<EOF
#!/bin/sh
# GÖKVATAN başlatıcısı (install-client.sh ile kuruldu)
cd "$PREFIX/app" && exec "$PREFIX/venv/bin/python" -E -s main.py "\$@"
EOF
chmod 755 /usr/local/bin/gokvatan

mkdir -p /usr/share/applications
cat > /usr/share/applications/gokvatan.desktop <<EOF
[Desktop Entry]
Type=Application
Name=GÖKVATAN
Comment=Uçuş Operasyon ve Emniyet Sistemi
Exec=/usr/local/bin/gokvatan
Icon=$PREFIX/app/gokvatan/assets/logo_light.png
Terminal=false
Categories=Office;
EOF
chmod 644 /usr/share/applications/gokvatan.desktop

# --- Bilgisayar geneli istasyon ayarı
if [ -n "$SERVER" ]; then
  mkdir -p "$ETC"
  CA_DST=""
  if [ -n "$CA" ]; then
    CA_DST="$ETC/kok.crt"
    install -m 644 -o root -g root "$CA" "$CA_DST"
  fi
  "$PREFIX/venv/bin/python" -E -s - "$ETC/station.json" "$SERVER" "$KEY" "$CA_DST" <<'PY'
import json, os, sys
path, url, key, ca = sys.argv[1:5]
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump({"mode": "server", "url": url, "key": key, "ca": ca}, fh, ensure_ascii=False, indent=1)
os.chmod(tmp, 0o644)
os.replace(tmp, path)
PY
  # yalnızca istasyonun kendi dosyaları: aynı bilgisayardaki sunucu ayarlarına (sunucu.env, tls/) dokunulmaz
  chown root:root "$ETC" "$ETC/station.json"
  chmod 755 "$ETC"
  echo "İstasyon ayarı yazıldı: $ETC/station.json (kullanıcılar değiştiremez)"
fi

echo
cd "$PREFIX/app" && "$PREFIX/venv/bin/python" -E -s main.py --client-digest
echo
echo "Kurulum tamamlandı. Başlatma: gokvatan  (veya uygulama menüsünden GÖKVATAN)"
echo "Siber güvenlik sorumlusu ilk girişte: Güvenlik operasyon merkezi > Program bütünlüğü > Taban çizgisini güncelle."
