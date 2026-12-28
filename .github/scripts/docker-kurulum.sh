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
python3 - "$KEY" <<'PY' && ok "sunucu istasyon güncellemesini dağıtıyor (dosya listesi ve sıkıştırılmış dosya)" || fail "güncelleme dağıtımı çalışmıyor"
import gzip, hashlib, json, sys, urllib.request
key = sys.argv[1]
def get(path):
    req = urllib.request.Request("http://127.0.0.1:8790" + path, headers={"X-Station-Key": key})
    return urllib.request.urlopen(req, timeout=10).read()
m = json.loads(get("/v2/update/manifest"))
files = {f["path"]: f for f in m["files"]}
assert "main.py" in files and "requirements.txt" in files and not any(p.startswith("cockpit_ai/server/") for p in files)
e = files["main.py"]
data = gzip.decompress(get(f"/v2/update/file/{e['sha256']}?gz=1"))
assert hashlib.sha256(data).hexdigest() == e["sha256"] and len(data) == e["size"]
print("güncelleme:", m["version"], len(files), "dosya, özet", m["digest"][:16])
PY
[ "$(docker compose exec -T server id -u)" = 10001 ] && ok "sunucu root olmayan kullanıcıyla çalışıyor" || fail "kapsayıcı root"
if docker compose exec -T server touch /opt/gokvatan/deneme 2>/dev/null; then fail "program klasörü yazılabilir"; fi
ok "kök dosya sistemi salt okunur"
