#!/usr/bin/env bash
# GÖKVATAN kurulum sihirbazı (Linux). Çalıştırma: ./kurulum.sh  (yönetici parolası istenir)
#
# Python 3.11+ ve Tkinter gerekir (Ubuntu/Debian: apt install python3 python3-venv python3-tk).
# Sihirbaz yönetici (root) olarak açılır: masaüstünde pkexec ile, yoksa sudo ile.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  MSG="GÖKVATAN için Python 3.11 veya üzeri (Tkinter ile) gerekir.
Ubuntu/Debian: sudo apt install python3 python3-venv python3-tk
RHEL/Rocky:    sudo dnf install python3 python3-tkinter"
  if command -v zenity >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    zenity --error --title="GÖKVATAN Kurulum" --text="$MSG" 2>/dev/null || true
  fi
  echo "$MSG" >&2
  exit 1
fi

if [ "$(id -u)" -eq 0 ]; then
  exec "$PY" -E -s "$DIR/kurulum.pyw"
fi
[ -n "${DISPLAY:-}" ] || { echo "Grafik oturum bulunamadı (DISPLAY yok). Komut satırından kurulum: sudo $DIR/deploy/linux/install-client.sh" >&2; exit 1; }

# Yönetici olarak açılan pencerenin ekrana çizebilmesi için yalnızca root'a, yalnızca bu süre için izin verilir
XA="${XAUTHORITY:-$HOME/.Xauthority}"
GRANTED=0
if command -v xhost >/dev/null 2>&1 && xhost +si:localuser:root >/dev/null 2>&1; then GRANTED=1; fi
cleanup() { [ "$GRANTED" = 1 ] && xhost -si:localuser:root >/dev/null 2>&1 || true; }
trap cleanup EXIT

if command -v pkexec >/dev/null 2>&1; then
  pkexec env DISPLAY="$DISPLAY" XAUTHORITY="$XA" "$PY" -E -s "$DIR/kurulum.pyw"
else
  sudo env DISPLAY="$DISPLAY" XAUTHORITY="$XA" "$PY" -E -s "$DIR/kurulum.pyw"
fi
