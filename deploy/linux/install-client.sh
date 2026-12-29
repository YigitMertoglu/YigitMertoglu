#!/usr/bin/env bash
# GÖKVATAN istasyon (istemci) kurulumu — Linux
#
#   sudo ./deploy/linux/install-client.sh                                   # yerel mod
#   sudo ./deploy/linux/install-client.sh --server https://gv-sunucu:8790 \
#        --key <istasyon-anahtarı> --ca /yol/kok.crt [--auto-update]         # merkezi sunucuya bağlı istasyon
#   sudo ./deploy/linux/install-client.sh --uninstall
#
# Yapılanlar:
#   * Program /opt/gokvatan/surumler/<sürüm> altına kurulur (gokvatan.kurulum motoru); etkin sürüm
#     /opt/gokvatan/guncel.json'dadır. Yeni sürümün klasöründen yeniden çalıştırmak güncellemedir: yalnızca
#     değişen dosyalar kopyalanır, değişmeyenler önceki sürüme sabit bağlantıyla bağlanır; etkin ve bir önceki
#     sürüm dışındakiler silinir. Sahibi root, kullanıcılar yalnızca okuyup çalıştırabilir.
#   * /opt/gokvatan/venv içinde Python sanal ortamı; bağımlılıklar (pillow, reportlab) yalnızca liste
#     değiştiğinde ve önbelleksiz kurulur.
#   * /usr/local/bin/gokvatan başlatıcısı: Python'u -E -s ile çalıştırır (PYTHONPATH vb. ortam değişkenleri ve
#     kullanıcı site-packages yok sayılır; dışarıdan kod yüklenemez).
#   * Masaüstü menüsü kaydı.
#   * --server verilirse istasyon ayarı bilgisayar geneline yazılır (/etc/gokvatan/station.json); personel
#     uygulamadan değiştiremez.
#   * --auto-update: systemd zamanlayıcısı (açılıştan 3 dk sonra ve her gün 03:30) merkezi sunucudaki sürümü
#     denetler, yalnızca değişen dosyaları alır. Açık program etkilenmez; yeniden açıldığında yeni sürüm başlar.
# Personel verileri (rapor, önbellek) her kullanıcının ~/GOKVATAN klasöründe tutulur.
# İlerleme satırları "[adım/toplam] açıklama" biçimindedir (kurulum sihirbazı bunları okur).
set -euo pipefail

PREFIX=/opt/gokvatan
PYTHON=""
SERVER=""
KEY=""
CA=""
UNINSTALL=0
AUTO_UPDATE=0
STEPS=6

usage() { sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { echo "HATA: $*" >&2; exit 1; }
step() { echo "[$1/$STEPS] $2"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    --server) SERVER="${2%/}"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --ca) CA="$2"; shift 2 ;;
    --auto-update) AUTO_UPDATE=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) usage 0 ;;
    *) echo "Bilinmeyen seçenek: $1" >&2; usage 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "Kurulum yönetici (root) olarak çalıştırılmalı: sudo $0 ..."
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ETC=/etc/gokvatan
UNIT_DIR=/etc/systemd/system
SERVICE="$UNIT_DIR/gokvatan-guncelleme.service"
TIMER="$UNIT_DIR/gokvatan-guncelleme.timer"

remove_timer() {
  if [ -e "$TIMER" ] && command -v systemctl >/dev/null 2>&1; then
    systemctl disable --now gokvatan-guncelleme.timer >/dev/null 2>&1 || true
  fi
  if [ -e "$TIMER" ] || [ -e "$SERVICE" ]; then
    rm -f "$TIMER" "$SERVICE"
    command -v systemctl >/dev/null 2>&1 && systemctl daemon-reload >/dev/null 2>&1 || true
  fi
}

if [ "$UNINSTALL" -eq 1 ]; then
  remove_timer
  rm -rf "$PREFIX/surumler" "$PREFIX/app" "$PREFIX/app.yeni" "$PREFIX/venv" "$PREFIX/baslat.pyw" \
         "$PREFIX/guncel.json" "$PREFIX/guncelleme.jsonl" "$PREFIX/gokvatan.png" "$PREFIX/.guncelleme.kilit" \
         /usr/local/bin/gokvatan /usr/share/applications/gokvatan.desktop
  rmdir "$PREFIX" 2>/dev/null || true
  echo "GÖKVATAN kaldırıldı. İstasyon ayarı ($ETC/station.json) ve kullanıcı verileri (~/GOKVATAN) korunur."
  exit 0
fi

[ -f "$SRC/main.py" ] && [ -d "$SRC/gokvatan/kurulum" ] || die "Betik GÖKVATAN klasörünün içinden çalıştırılmalı ($SRC)."

# --- Python 3.11+ ve Tkinter
step 1 "Python denetleniyor"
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
if [ "$AUTO_UPDATE" -eq 1 ] && [ -z "$SERVER" ] && ! grep -q '"server"' "$ETC/station.json" 2>/dev/null; then
  die "--auto-update yalnızca merkezi sunucuya bağlı istasyonda kullanılır (--server ile)."
fi

echo "Kaynak   : $SRC"
echo "Kurulum  : $PREFIX"
echo "Python   : $PYTHON ($("$PYTHON" -c 'import platform; print(platform.python_version())'))"

# --- Sanal ortam (sürümler arasında ortak)
step 2 "Python sanal ortamı hazırlanıyor"
umask 022
mkdir -p "$PREFIX"
VPY="$PREFIX/venv/bin/python"
if [ ! -x "$VPY" ]; then
  "$PYTHON" -m venv "$PREFIX/venv"
  "$VPY" -m pip install --quiet --no-cache-dir --disable-pip-version-check --upgrade pip
fi

# --- Program dosyaları: yeni sürüm ayrı klasöre hazırlanır, doğrulanır, sonra etkinleştirilir (yarım kurulum
#     kalmaz). Değişmeyen dosyalar kopyalanmaz; bağımlılıklar yalnızca liste değiştiyse kurulur.
step 3 "Program dosyaları kuruluyor (yalnızca değişenler)"
rm -rf "$PREFIX/app.yeni" "$PREFIX/app.eski"         # 5.4 ve öncesinin yarım kalmış klasörleri
(cd "$SRC" && "$VPY" -E -s -m gokvatan.kurulum kur --hedef "$PREFIX" --kaynak "$SRC") \
  || die "Program dosyaları kurulamadı (ayrıntı yukarıda)."
CUR="$PREFIX/$("$VPY" -E -s -c 'import json,sys; print(json.load(open(sys.argv[1]))["klasor"])' "$PREFIX/guncel.json")"

step 4 "İzinler, başlatıcı ve menü kaydı"
chown -R root:root "$PREFIX"
chmod -R u+rwX,go+rX,go-w "$PREFIX"
install -m 644 -o root -g root "$CUR/gokvatan/assets/gokvatan_simge.png" "$PREFIX/gokvatan.png"

cat > /usr/local/bin/gokvatan <<LAUNCH
#!/bin/sh
# GÖKVATAN başlatıcısı (install-client.sh ile kuruldu): etkin sürüm $PREFIX/guncel.json'dadır
cd "$PREFIX" && exec "$VPY" -E -s "$PREFIX/baslat.pyw" "\$@"
LAUNCH
chmod 755 /usr/local/bin/gokvatan

mkdir -p /usr/share/applications
cat > /usr/share/applications/gokvatan.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=GÖKVATAN
Comment=Uçuş Operasyon ve Emniyet Sistemi
Exec=/usr/local/bin/gokvatan
Icon=$PREFIX/gokvatan.png
Terminal=false
Categories=Office;
DESKTOP
chmod 644 /usr/share/applications/gokvatan.desktop

# --- Bilgisayar geneli istasyon ayarı
step 5 "İstasyon ayarı"
if [ -n "$SERVER" ]; then
  mkdir -p "$ETC"
  CA_DST=""
  if [ -n "$CA" ]; then
    CA_DST="$ETC/kok.crt"
    install -m 644 -o root -g root "$CA" "$CA_DST"
  fi
  "$VPY" -E -s - "$ETC/station.json" "$SERVER" "$KEY" "$CA_DST" <<'PY'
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
else
  echo "İstasyon ayarı değiştirilmedi."
fi

# --- Otomatik güncelleme (merkezi sunucudan)
step 6 "Otomatik güncelleme"
if [ "$AUTO_UPDATE" -eq 1 ]; then
  if command -v systemctl >/dev/null 2>&1; then
    cat > "$SERVICE" <<UNIT
[Unit]
Description=GÖKVATAN istasyon güncellemesi (merkezi sunucudan, yalnızca değişen dosyalar)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$VPY -E -s $PREFIX/baslat.pyw --kurulum guncelle --sunucu
Nice=10
IOSchedulingClass=idle
PrivateTmp=true
NoNewPrivileges=true
ProtectHome=true
ProtectSystem=full
ReadWritePaths=$PREFIX
UNIT
    cat > "$TIMER" <<UNIT
[Unit]
Description=GÖKVATAN istasyon güncellemesi zamanlayıcısı

[Timer]
OnBootSec=3min
OnCalendar=*-*-* 03:30
RandomizedDelaySec=20min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
    chmod 644 "$SERVICE" "$TIMER"
    systemctl daemon-reload
    systemctl enable --now gokvatan-guncelleme.timer >/dev/null
    echo "Otomatik güncelleme açık: gokvatan-guncelleme.timer (açılıştan 3 dk sonra ve her gün 03:30)."
  else
    echo "UYARI: systemd yok; otomatik güncelleme kurulmadı. Elle: $VPY -E -s $PREFIX/baslat.pyw --kurulum guncelle --sunucu"
  fi
else
  remove_timer
  echo "Otomatik güncelleme kapalı (güncellemek için bu betik yeni sürümün klasöründen yeniden çalıştırılır)."
fi

echo
"$VPY" -E -s "$PREFIX/baslat.pyw" --kurulum durum --hedef "$PREFIX"
echo
cd "$PREFIX" && "$VPY" -E -s "$PREFIX/baslat.pyw" --client-digest
echo
echo "Kurulum tamamlandı. Başlatma: gokvatan  (veya uygulama menüsünden GÖKVATAN)"
echo "Siber güvenlik sorumlusu ilk girişte: Güvenlik operasyon merkezi > Program bütünlüğü > Taban çizgisini güncelle."
