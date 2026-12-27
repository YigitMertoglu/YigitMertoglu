#!/usr/bin/env bash
# Otomatik test: Linux istasyon ve sunucu kurulum betiklerini gerçek bir makinede (systemd ile) dener.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
T="$(mktemp -d)"
ok()   { echo "tamam: $*"; }
fail() { echo "HATA: $*"; exit 1; }

sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-tk openssl >/dev/null

openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout "$T/sunucu.key" -out "$T/sunucu.crt" \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" 2>/dev/null

echo "== İstasyon kurulumu"
sudo "$SRC/deploy/linux/install-client.sh" --server https://localhost:8790 \
     --key "$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 43)" --ca "$T/sunucu.crt"
[ -f /opt/gokvatan/app/main.py ] && ok "program kuruldu" || fail "program yok"
[ ! -e /opt/gokvatan/app/cockpit_ai/server ] && ok "istasyonda sunucu kodu yok" || fail "sunucu kodu istasyona kurulmuş"
[ "$(stat -c %U /opt/gokvatan/app)" = root ] && ok "program root'a ait" || fail "program sahibi root değil"
if sudo -u nobody touch /opt/gokvatan/app/deneme 2>/dev/null; then fail "kullanıcı programı değiştirebiliyor"; fi
ok "kullanıcı programı değiştiremiyor"
if sudo -u nobody sh -c 'echo x >> /etc/gokvatan/station.json' 2>/dev/null; then fail "kullanıcı istasyon ayarını değiştirebiliyor"; fi
ok "kullanıcı istasyon ayarını değiştiremiyor"
sudo -u nobody /opt/gokvatan/venv/bin/python -E -s -c \
  "import sys; sys.path.insert(0, '/opt/gokvatan/app'); from cockpit_ai.store import load_station_config as l; c = l(); assert c['mode'] == 'server' and c['managed'], c" \
  && ok "bilgisayar geneli istasyon ayarı okunuyor"
gokvatan --client-digest
DIGEST="$(gokvatan --client-digest | grep -oE '[0-9a-f]{64}' | head -1)"
[ -n "$DIGEST" ] || fail "program özeti hesaplanamadı"
echo "$DIGEST" > "${OZET_DOSYASI:-$T/ozet-linux.txt}"

echo "== Sunucu kurulumu"
sudo "$SRC/deploy/linux/install-server.sh" --cert "$T/sunucu.crt" --key "$T/sunucu.key"
KEY="$(sudo gokvatan-sunucu --add-station OPS-01 | sed -n 's/^Anahtar *: *//p')"
[ -n "$KEY" ] && ok "istasyon tanımlandı" || fail "istasyon anahtarı alınamadı"
echo "740318" | sudo gokvatan-sunucu --create-admin 1001 --name "Deneme Yönetici" --pin-stdin
sudo systemctl start gokvatan-server
for i in $(seq 1 30); do
  if sudo gokvatan-sunucu --healthcheck >/dev/null 2>&1; then break; fi
  [ "$i" = 30 ] && { sudo journalctl -u gokvatan-server --no-pager | tail -40; fail "hizmet sağlıklı değil"; }
  sleep 2
done
ok "systemd hizmeti çalışıyor ve sağlıklı"
[ "$(ps -o user= -p "$(systemctl show -p MainPID --value gokvatan-server)")" = gokvatan ] \
  && ok "sunucu gokvatan kullanıcısıyla çalışıyor" || fail "sunucu yanlış kullanıcıyla çalışıyor"
GV_URL=https://localhost:8790 GV_KEY="$KEY" GV_CA="$T/sunucu.crt" GV_STAFF=1001 GV_PIN=740318 \
  /opt/gokvatan/venv/bin/python "$SRC/.github/scripts/login_check.py" && ok "istasyondan TLS ile oturum açıldı"
sudo gokvatan-sunucu --status
systemd-analyze security gokvatan-server --no-pager | tail -1

echo "== İstasyonu kaldırma (sunucu etkilenmemeli)"
sudo "$SRC/deploy/linux/install-client.sh" --uninstall
[ ! -e /opt/gokvatan/app ] && [ ! -e /usr/local/bin/gokvatan ] && ok "istasyon kaldırıldı" || fail "istasyon kaldırılamadı"
sudo systemctl restart gokvatan-server
sleep 3
sudo gokvatan-sunucu --healthcheck && ok "sunucu, istasyon kaldırıldıktan sonra da çalışıyor"
sudo systemctl stop gokvatan-server
sudo journalctl -u gokvatan-server --no-pager | tail -8
