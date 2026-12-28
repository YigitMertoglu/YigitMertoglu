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
     --key "$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 43)" --ca "$T/sunucu.crt" --auto-update
P=/opt/gokvatan
VPY=$P/venv/bin/python
VER="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/gokvatan/__init__.py")"
APP="$P/surumler/$VER"
[ "$($VPY -c 'import json,sys; print(json.load(open(sys.argv[1]))["klasor"])' $P/guncel.json)" = "surumler/$VER" ] \
  && ok "etkin sürüm $VER" || fail "guncel.json etkin sürümü göstermiyor"
[ -f "$APP/main.py" ] && [ -f "$APP/manifest.json" ] && [ -f $P/baslat.pyw ] && ok "program sürüm klasörüne kuruldu" || fail "program yok"
[ ! -e "$APP/cockpit_ai/server" ] && ok "istasyonda sunucu kodu yok" || fail "sunucu kodu istasyona kurulmuş"
[ ! -e $P/app ] && ok "eski tek klasörlü yerleşim (app) yok" || fail "app klasörü duruyor"
[ "$(stat -c %U "$APP")" = root ] && [ "$(stat -c %U $P/guncel.json)" = root ] && ok "program root'a ait" || fail "program sahibi root değil"
for f in "$APP/deneme" $P/surumler/deneme $P/deneme; do
  if sudo -u nobody touch "$f" 2>/dev/null; then fail "kullanıcı programı değiştirebiliyor ($f)"; fi
done
if sudo -u nobody sh -c "echo x >> $P/guncel.json" 2>/dev/null; then fail "kullanıcı etkin sürümü değiştirebiliyor"; fi
ok "kullanıcı programı ve etkin sürümü değiştiremiyor"
if sudo -u nobody sh -c 'echo x >> /etc/gokvatan/station.json' 2>/dev/null; then fail "kullanıcı istasyon ayarını değiştirebiliyor"; fi
ok "kullanıcı istasyon ayarını değiştiremiyor"
sudo -u nobody $VPY -E -s -c \
  "import sys; sys.path.insert(0, '$APP'); from cockpit_ai.store import load_station_config as l; c = l(); assert c['mode'] == 'server' and c['managed'], c" \
  && ok "bilgisayar geneli istasyon ayarı okunuyor"
systemctl is-enabled gokvatan-guncelleme.timer >/dev/null && ok "otomatik güncelleme zamanlayıcısı açık" || fail "zamanlayıcı kurulmamış"
gokvatan --client-digest
DIGEST="$(gokvatan --client-digest | grep -oE '[0-9a-f]{64}' | head -1)"
[ -n "$DIGEST" ] || fail "program özeti hesaplanamadı"
[ "$DIGEST" = "$(python3 "$SRC/main.py" --client-digest | grep -oE '[0-9a-f]{64}' | head -1)" ] \
  && ok "kurulan programın özeti depodakiyle aynı" || fail "özet farklı"
echo "$DIGEST" > "${OZET_DOSYASI:-$T/ozet-linux.txt}"

echo "== Fark güncellemesi (yalnızca değişen dosyalar)"
NEXT="$(echo "$VER" | awk -F. '{print $1"."$2"."$3+1}')"
S2="$T/yeni"
mkdir -p "$S2"
(cd "$SRC" && cp -r main.py admin_app.py cockpit_bridge.py requirements.txt gokvatan cockpit_ai avionics deploy "$S2/")
sed -i "s/^__version__ = \".*\"/__version__ = \"$NEXT\"/" "$S2/gokvatan/__init__.py"
echo "# deneme yaması" >> "$S2/avionics/fuel.py"
OUT="$(sudo "$S2/deploy/linux/install-client.sh" --auto-update)"
echo "$OUT" | grep -E '^(SONUÇ|\[)'
echo "$OUT" | grep -q "^SONUÇ: $VER -> $NEXT güncellendi.*alınan 2 dosya" && ok "yalnızca değişen 2 dosya alındı" || fail "fark güncellemesi beklenen gibi değil"
[ "$(stat -c %i "$APP/main.py")" = "$(stat -c %i "$P/surumler/$NEXT/main.py")" ] && [ "$(stat -c %h "$APP/main.py")" -ge 2 ] \
  && ok "değişmeyen dosya diskte bir kez (sabit bağlantı)" || fail "değişmeyen dosya kopyalanmış"
[ "$(stat -c %i "$APP/avionics/fuel.py")" != "$(stat -c %i "$P/surumler/$NEXT/avionics/fuel.py")" ] && ok "değişen dosya ayrı" || fail "değişen dosya bağlanmış"
grep -q '"server"' /etc/gokvatan/station.json && ok "güncelleme istasyon ayarını korudu" || fail "istasyon ayarı bozuldu"
sudo gokvatan --kurulum geri-al
[ "$($VPY -c 'import json,sys; print(json.load(open(sys.argv[1]))["surum"])' $P/guncel.json)" = "$VER" ] && ok "geri alma: $NEXT -> $VER" || fail "geri alma çalışmadı"
gokvatan --kurulum durum
rm -rf "$S2"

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

echo "== İstasyonun sunucudan güncellenmesi"
OUT="$(sudo "$SRC/deploy/linux/install-client.sh" --server https://localhost:8790 --key "$KEY" --ca "$T/sunucu.crt" --auto-update)"
echo "$OUT" | grep '^SONUÇ' | grep -q 'güncel' && ok "kurulumu yeniden çalıştırmak dosya kopyalamadı (program güncel)" || fail "yeniden kurulum dosya kopyaladı"
sudo systemctl start gokvatan-guncelleme.service || { sudo journalctl -u gokvatan-guncelleme --no-pager | tail -30; fail "güncelleme hizmeti başarısız"; }
sudo journalctl -u gokvatan-guncelleme --no-pager | tail -5
tail -1 $P/guncelleme.jsonl
tail -1 $P/guncelleme.jsonl | $VPY -c 'import json,sys; e=json.load(sys.stdin); assert e["islem"]=="denetim" and e["sonuc"]=="guncel" and e["kaynak"].startswith("sunucu"), e' \
  && ok "zamanlayıcının hizmeti sunucudaki sürümü TLS ile denetledi: istasyon güncel" || fail "sunucudan güncelleme denetimi yapılmadı"

echo "== İstasyonu kaldırma (sunucu etkilenmemeli)"
sudo "$SRC/deploy/linux/install-client.sh" --uninstall
[ ! -e /opt/gokvatan ] && [ ! -e /usr/local/bin/gokvatan ] && ok "istasyon kaldırıldı" || fail "istasyon kaldırılamadı"
[ ! -e /etc/systemd/system/gokvatan-guncelleme.timer ] && ok "güncelleme zamanlayıcısı kaldırıldı" || fail "zamanlayıcı kaldı"
sudo systemctl restart gokvatan-server
sleep 3
sudo gokvatan-sunucu --healthcheck && ok "sunucu, istasyon kaldırıldıktan sonra da çalışıyor"
sudo systemctl stop gokvatan-server
sudo journalctl -u gokvatan-server --no-pager | tail -8
