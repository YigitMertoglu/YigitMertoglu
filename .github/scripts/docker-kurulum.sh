#!/usr/bin/env bash
# Otomatik test: docker compose ile sunucu + PostgreSQL; istasyon tanımlama, ilk yönetici, istasyondan oturum.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$SRC"
ok()   { echo "tamam: $*"; }
fail() { echo "HATA: $*"; docker compose logs --tail 60 || true; exit 1; }
trap 'docker compose down -v >/dev/null 2>&1 || true; rm -f .env' EXIT

cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
docker compose up -d --build --wait --wait-timeout 240 || fail "kapsayıcılar sağlıklı duruma gelmedi"
ok "sunucu ve PostgreSQL sağlıklı"
docker compose ps
KEY="$(docker compose exec -T server python gokvatan_server.py --add-station OPS-01 | sed -n 's/^Anahtar *: *//p')"
[ -n "$KEY" ] && ok "istasyon tanımlandı" || fail "istasyon anahtarı alınamadı"
echo "740318" | docker compose exec -T server python gokvatan_server.py --create-admin 1001 --name "Deneme Yönetici" --pin-stdin
GV_URL=http://127.0.0.1:8790 GV_KEY="$KEY" GV_STAFF=1001 GV_PIN=740318 python3 .github/scripts/login_check.py \
  && ok "istasyondan oturum açıldı (PostgreSQL)" || fail "oturum açılamadı"
docker compose exec -T server python gokvatan_server.py --status
[ "$(docker compose exec -T server id -u)" = 10001 ] && ok "sunucu root olmayan kullanıcıyla çalışıyor" || fail "kapsayıcı root"
if docker compose exec -T server touch /opt/gokvatan/deneme 2>/dev/null; then fail "program klasörü yazılabilir"; fi
ok "kök dosya sistemi salt okunur"
