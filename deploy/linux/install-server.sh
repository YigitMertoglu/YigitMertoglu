#!/usr/bin/env bash
# GÖKVATAN merkezi sunucusu kurulumu — Linux (systemd)
#
#   sudo ./deploy/linux/install-server.sh [--db-url postgresql://gokvatan:<parola>@db:5432/gokvatan] \
#        [--cert sunucu.crt --key sunucu.key] [--start]
#
# Yapılanlar:
#   * 'gokvatan' sistem kullanıcısı (oturum açamaz).
#   * Program /opt/gokvatan-sunucu/app, sanal ortam /opt/gokvatan-sunucu/venv (sunucu bağımlılıklarıyla); sahibi
#     root. İstasyon kurulumundan (/opt/gokvatan) ayrıdır; ikisi aynı bilgisayara kurulabilir.
#   * Ayarlar /etc/gokvatan/sunucu.env (yalnızca root ve gokvatan okur; veritabanı parolası burada).
#   * TLS sertifikası /etc/gokvatan/tls altına (anahtar yalnızca gokvatan okur).
#   * Veri klasörü /var/lib/gokvatan (SQLite kullanılıyorsa veritabanı, SMTP ayarı, yedekler).
#   * systemd hizmeti gokvatan-server (sıkılaştırılmış); --start verilirse başlatılır.
# Ardından (gokvatan-sunucu, gokvatan_server.py'yi sunucu kullanıcısı ve ayarlarıyla çalıştırır):
#   sudo gokvatan-sunucu --add-station OPS-01
#   sudo gokvatan-sunucu --create-admin 1001 --name "Ad Soyad"
set -euo pipefail

PREFIX=/opt/gokvatan-sunucu
PYTHON=""
DB_URL=""
CERT=""
KEYFILE=""
START=0

die() { echo "HATA: $*" >&2; exit 1; }
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    --db-url) DB_URL="$2"; shift 2 ;;
    --cert) CERT="$2"; shift 2 ;;
    --key) KEYFILE="$2"; shift 2 ;;
    --start) START=1; shift ;;
    -h|--help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "Bilinmeyen seçenek: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "Kurulum root olarak çalıştırılmalı: sudo $0 ..."
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
[ -f "$SRC/gokvatan_server.py" ] || die "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($SRC)."
[ -z "$CERT$KEYFILE" ] || { [ -f "$CERT" ] && [ -f "$KEYFILE" ]; } || die "--cert ve --key birlikte, var olan dosyalarla verilmeli."

if [ -z "$PYTHON" ]; then
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      PYTHON="$(command -v "$c")"; break
    fi
  done
fi
[ -n "$PYTHON" ] || die "Python 3.11 veya üzeri bulunamadı."
"$PYTHON" -c 'import venv, ensurepip' 2>/dev/null || die "venv yok: Ubuntu/Debian 'apt install python3-venv'."

ETC=/etc/gokvatan
DATA=/var/lib/gokvatan

# --- Kullanıcı
if ! id gokvatan >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin gokvatan
fi

# --- Program (istemcilerle aynı dosyalar: program özeti istemcilerinkiyle aynı olur)
umask 022
mkdir -p "$PREFIX"
NEW="$PREFIX/app.yeni"
rm -rf "$NEW"; mkdir -p "$NEW"
for f in main.py admin_app.py cockpit_bridge.py gokvatan_server.py requirements.txt requirements-server.txt; do
  cp "$SRC/$f" "$NEW/"
done
for d in gokvatan cockpit_ai avionics docs; do
  [ -d "$SRC/$d" ] && cp -r "$SRC/$d" "$NEW/"
done
find "$NEW" -name '__pycache__' -type d -prune -exec rm -rf {} +

[ -x "$PREFIX/venv/bin/python" ] || "$PYTHON" -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$PREFIX/venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$NEW/requirements-server.txt"

rm -rf "$PREFIX/app.eski"
[ -d "$PREFIX/app" ] && mv "$PREFIX/app" "$PREFIX/app.eski"
mv "$NEW" "$PREFIX/app"
rm -rf "$PREFIX/app.eski"
"$PREFIX/venv/bin/python" -m compileall -q "$PREFIX/app" >/dev/null || true
chown -R root:root "$PREFIX"
chmod -R u+rwX,go+rX,go-w "$PREFIX"

# --- Ayarlar
mkdir -p "$ETC" "$DATA"
chown gokvatan:gokvatan "$DATA"; chmod 750 "$DATA"
if [ -n "$CERT" ]; then
  mkdir -p "$ETC/tls"
  install -m 644 -o root -g root "$CERT" "$ETC/tls/sunucu.crt"
  install -m 640 -o root -g gokvatan "$KEYFILE" "$ETC/tls/sunucu.key"
fi
ENVF="$ETC/sunucu.env"
if [ ! -f "$ENVF" ]; then
  cat > "$ENVF" <<EOF
# GÖKVATAN sunucu ayarları (systemd EnvironmentFile). Ayrıntı: docs/SUNUCU_KURULUM.md
GOKVATAN_HOST=0.0.0.0
GOKVATAN_PORT=8790
# PostgreSQL (boş bırakılırsa /var/lib/gokvatan/sunucu altında SQLite)
GOKVATAN_DB_URL=$DB_URL
GOKVATAN_TLS_CERT=$( [ -n "$CERT" ] && echo "$ETC/tls/sunucu.crt" )
GOKVATAN_TLS_KEY=$( [ -n "$CERT" ] && echo "$ETC/tls/sunucu.key" )
GOKVATAN_CLIENT_CHECK=report
GOKVATAN_MIN_CLIENT=
GOKVATAN_CLIENT_DIGESTS=
EOF
  echo "Ayar dosyası oluşturuldu: $ENVF"
else
  echo "Ayar dosyası korunuyor: $ENVF"
  if [ -n "$DB_URL" ]; then
    sed -i "s|^GOKVATAN_DB_URL=.*|GOKVATAN_DB_URL=$DB_URL|" "$ENVF"
  fi
fi
chown root:gokvatan "$ENVF"; chmod 640 "$ENVF"

# --- Yönetim komutu: sunucu kullanıcısı ve ayarlarıyla gokvatan_server.py çalıştırır
cat > /usr/local/sbin/gokvatan-sunucu <<EOF
#!/bin/sh
# GÖKVATAN sunucu yönetim komutu (install-server.sh ile kuruldu). Örnek: gokvatan-sunucu --list-stations
[ "\$(id -u)" -eq 0 ] || { echo "root olarak çalıştırın (sudo)." >&2; exit 1; }
set -a; . "$ENVF"; set +a
export GOKVATAN_HOME="$DATA"
cd "$PREFIX/app" && exec setpriv --reuid=gokvatan --regid=gokvatan --init-groups \\
    "$PREFIX/venv/bin/python" -E -s gokvatan_server.py "\$@"
EOF
chmod 750 /usr/local/sbin/gokvatan-sunucu

# --- systemd
if command -v systemctl >/dev/null 2>&1 && [ -d /etc/systemd/system ]; then
  sed "s|/opt/gokvatan-sunucu|$PREFIX|g" "$SRC/deploy/linux/gokvatan-server.service" > /etc/systemd/system/gokvatan-server.service
  chmod 644 /etc/systemd/system/gokvatan-server.service
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable gokvatan-server >/dev/null
    if [ "$START" -eq 1 ]; then systemctl restart gokvatan-server; fi
  fi
  echo "systemd hizmeti: gokvatan-server ($( [ "$START" -eq 1 ] && echo başlatıldı || echo 'başlatmak için: systemctl start gokvatan-server'))"
else
  echo "systemd bulunamadı; hizmet dosyası kurulmadı ($SRC/deploy/linux/gokvatan-server.service)."
fi

echo
echo "Kurulum tamamlandı. Sıradaki adımlar:"
echo "  sudo gokvatan-sunucu --add-station OPS-01"
echo "  sudo gokvatan-sunucu --create-admin 1001 --name \"Ad Soyad\""
echo "  sudo systemctl start gokvatan-server && sudo gokvatan-sunucu --healthcheck"
